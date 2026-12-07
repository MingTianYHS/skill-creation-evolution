#!/usr/bin/env python3
"""Run and record real-host trigger probes for a Skill.

Subcommands:

  init   Write a starter probe set for a new Skill.
  run    Execute every probe on a headless host and record what was loaded.
  check  Validate the recorded observations and print the trigger-evidence table.

A trigger check is only evidence when something actually ran. ``check`` enforces
that rule: a probe without an observation is not a pass, a probe that names the
Skill under test is not a probe, and ``live_runtime`` may only be recorded from a
fresh-context host run that left a tool-call trace.

Probe file (object form, written by ``init``)::

    {"skill": "meeting-notes", "tier": "A",
     "cases": [{"id": "P1", "kind": "should_trigger",
                "prompt": "...", "expected_skill": "meeting-notes"}]}

A bare list of cases is also accepted; the tier checks only run for the object
form. ``expected_skill`` is the Skill that should be loaded, or ``"none"``.

Observations file (written by ``run``)::

    {"schema_version": "1.0", "generated_at": "...",
     "host": {"kind": "dsh-headless", "version": "0.2.3", "catalog": "real"},
     "prompt_set": {"path": "...", "sha256": "..."},
     "observations": [{"id": "P1", "observed_skill": "meeting-notes",
                       "evidence": "skill:meeting-notes",
                       "evidence_class": "live_runtime", "context": "fresh",
                       "runs": 1, "trigger_rate": 1.0, "duration_s": 6.2}]}

The headless adapter is optional. When no supported host is present, ``run``
exits with code 3 and a reason; record ``not_run`` with that reason in the
delivery note instead of claiming a live check.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

SCHEMA_VERSION = "1.0"
EVIDENCE_CLASSES = ("live_runtime", "human_review", "self_assessment")
CONTEXTS = ("fresh", "same_session", "unknown")
NO_SKILL = "none"
PLACEHOLDER_CHARS = ("<", ">")
MIN_PROMPT_CHARS = 6

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_USAGE = 2
EXIT_NO_HOST = 3


class ProbeError(RuntimeError):
    """A user-facing failure: bad input, bad evidence, or an unusable host."""


# ---------------------------------------------------------------------------
# Small shared helpers
# ---------------------------------------------------------------------------


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ProbeError(f"file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ProbeError(f"invalid JSON in {path}: {exc}") from exc


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_cases(path: Path) -> dict:
    """Normalize both accepted case-file shapes into one structure."""
    document = _read_json(path)
    if isinstance(document, list):
        cases, skill, tier = document, None, None
    elif isinstance(document, dict):
        cases = document.get("cases")
        skill = document.get("skill")
        tier = document.get("tier")
        if not isinstance(cases, list):
            raise ProbeError(f"{path}: object form needs a 'cases' list")
    else:
        raise ProbeError(f"{path}: expected a case list or an object with 'cases'")
    if not cases:
        raise ProbeError(f"{path}: no cases")

    seen: set[str] = set()
    for index, case in enumerate(cases):
        if not isinstance(case, dict):
            raise ProbeError(f"{path}: case {index} is not an object")
        for field in ("id", "prompt", "expected_skill"):
            value = case.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ProbeError(f"{path}: case {index} needs a non-empty '{field}'")
        if case["id"] in seen:
            raise ProbeError(f"{path}: duplicate case id {case['id']!r}")
        seen.add(case["id"])

    return {
        "path": path,
        "skill": skill.strip() if isinstance(skill, str) and skill.strip() else None,
        "tier": tier.strip() if isinstance(tier, str) and tier.strip() else None,
        "cases": cases,
        "sha256": _sha256(path),
    }


def _load_observations(path: Path) -> dict:
    document = _read_json(path)
    if not isinstance(document, dict):
        raise ProbeError(f"{path}: expected an observations object")
    version = document.get("schema_version")
    if version != SCHEMA_VERSION:
        raise ProbeError(
            f"{path}: unsupported schema_version {version!r} (expected {SCHEMA_VERSION})"
        )
    if not isinstance(document.get("observations"), list):
        raise ProbeError(f"{path}: 'observations' must be a list")
    return document


def _has_placeholder(text: str) -> bool:
    return any(char in text for char in PLACEHOLDER_CHARS)


def _names_skill(prompt: str, skill: str) -> bool:
    """True when a prompt leaks the exact Skill it is supposed to test."""
    if not skill or skill == NO_SKILL:
        return False
    return skill.lower() in prompt.lower()


def _frontmatter_name(text: str) -> str | None:
    if not text.startswith("---"):
        return None
    header = text.split("\n---", 1)[0]
    for line in header.splitlines():
        if line.strip().startswith("name:"):
            return line.split(":", 1)[1].strip().strip('"').strip("'")
    return None


# ---------------------------------------------------------------------------
# init
# ---------------------------------------------------------------------------


def cmd_init(args) -> int:
    target = Path(args.out)
    if target.exists() and not args.force:
        raise ProbeError(f"{target} already exists; pass --force to replace it")
    document = {
        "skill": args.skill,
        "tier": args.tier,
        "cases": [
            {
                "id": "P1",
                "kind": "should_trigger",
                "prompt": "<one realistic user request, in the user's own words, that should load this Skill>",
                "expected_skill": args.skill,
            },
            {
                "id": "P2",
                "kind": "near_miss",
                "prompt": "<one realistic request that shares vocabulary but must not load this Skill>",
                "expected_skill": NO_SKILL,
            },
        ],
    }
    _write_json(target, document)
    print(f"wrote {target}")
    print("Replace both <...> placeholders, then run:")
    print(f"  python scripts/trigger_probe.py run --cases {target} --catalog candidate --skill-path <candidate>")
    return EXIT_OK


# ---------------------------------------------------------------------------
# Headless host adapter (optional; the checker works without it)
# ---------------------------------------------------------------------------

_SESSION_ENV_KEYS = {
    "DSH_SESSION_ID",
    "DSH_WEB_URL",
    "DSH_PROFILE",
    "DSH_PROFILE_DIR",
    "DSH_AGENTS_HOME",
    "CLAUDECODE",
}


class HeadlessHost:
    """One-shot headless DSH run: fresh process, isolated home, scratch cwd."""

    kind = "dsh-headless"

    def __init__(self, prefix: list[str], env_extra: dict[str, str], how: str):
        self.prefix = prefix
        self.env_extra = env_extra
        self.how = how
        self.version: str | None = None

    @classmethod
    def locate(cls) -> "HeadlessHost":
        executable = shutil.which("dsh")
        if executable:
            host = cls([executable], {}, f"dsh on PATH ({executable})")
        else:
            node = os.environ.get("DSH_NODE_EXECUTABLE")
            install = os.environ.get("DSH_INSTALL_DIR")
            if not (node and install):
                raise ProbeError(
                    "no headless host found: put `dsh` on PATH, or run inside a DSH "
                    "session (DSH_NODE_EXECUTABLE and DSH_INSTALL_DIR are set) to use "
                    "the desktop launcher"
                )
            bin_js = Path(install) / "lib" / "bin.js"
            host = cls(
                [node, str(bin_js)],
                {"ELECTRON_RUN_AS_NODE": "1"},
                f"desktop launcher ({bin_js})",
            )
        host.version = host._read_version()
        return host

    def _read_version(self) -> str | None:
        try:
            completed = subprocess.run(
                [*self.prefix, "-V"],
                capture_output=True,
                text=True,
                timeout=60,
                env={**os.environ, **self.env_extra},
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if completed.returncode != 0:
            return None
        lines = (completed.stdout or completed.stderr or "").strip().splitlines()
        return lines[0].strip() if lines else None

    @staticmethod
    def dsh_home() -> Path:
        configured = os.environ.get("DSH_HOME")
        return Path(configured) if configured else Path.home() / ".dsh"

    @staticmethod
    def real_agents_home() -> Path:
        configured = os.environ.get("TRIGGER_PROBE_AGENTS_HOME")
        return Path(configured) if configured else Path.home() / ".agents"

    @staticmethod
    def _dotenv_values(home: Path) -> dict[str, str]:
        values: dict[str, str] = {}
        env_file = home / ".env"
        if not env_file.is_file():
            return values
        for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
        return values

    def prepare_home(self, root: Path) -> Path:
        """Copy routing configuration into an isolated DSH home (no secrets copied)."""
        home = root / "home"
        (home / "profiles").mkdir(parents=True, exist_ok=True)
        real = self.dsh_home()
        settings = real / "settings.yaml"
        if settings.is_file():
            shutil.copy2(settings, home / "settings.yaml")
        profile = real / "profiles" / "headless"
        if profile.is_dir():
            shutil.copytree(profile, home / "profiles" / "headless")
        return home

    def child_env(
        self, home: Path, agents_home: Path, *, isolate_user_home: bool = False
    ) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if k not in _SESSION_ENV_KEYS}
        env.update(self.env_extra)
        env["DSH_HOME"] = str(home)
        env["DSH_AGENTS_HOME"] = str(agents_home)
        env["DSH_TELEMETRY_DISABLED"] = "1"
        if isolate_user_home:
            # The host may also read ~/.agents; a scratch user profile keeps the
            # candidate catalog free of every installed Skill.
            user_home = home.parent / "user"
            user_home.mkdir(parents=True, exist_ok=True)
            env["USERPROFILE"] = str(user_home)
            env["HOME"] = str(user_home)
        env.update(self._dotenv_values(self.dsh_home()))
        return env

    def probe(
        self,
        prompt: str,
        *,
        workspace: Path,
        agents_home: Path,
        timeout: float,
        isolate_user_home: bool = False,
    ) -> dict:
        """Run one fresh-context probe; return the first activation it observed."""
        home = self.prepare_home(workspace)
        workdir = workspace / "work"
        workdir.mkdir(parents=True, exist_ok=True)
        stderr_path = workspace / "stderr.log"
        started = time.time()
        outcome = {
            "observed_skill": NO_SKILL,
            "evidence": "",
            "status": "completed",
            "errors": [],
            "tool_calls": [],
            "duration_s": 0.0,
        }
        command = [
            *self.prefix,
            "--profile",
            "headless",
            "--json",
            "--permission-mode",
            "read-only",
            "--approval-policy",
            "never",
            "-",
        ]
        with open(stderr_path, "w", encoding="utf-8", errors="replace") as stderr_handle:
            try:
                proc = subprocess.Popen(
                    command,
                    cwd=str(workdir),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=stderr_handle,
                    env=self.child_env(
                        home, agents_home, isolate_user_home=isolate_user_home
                    ),
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )
            except OSError as exc:
                outcome["status"] = "error"
                outcome["errors"].append(f"spawn failed: {exc}")
                outcome["duration_s"] = round(time.time() - started, 1)
                return outcome

            timed_out = threading.Event()

            def kill_on_timeout() -> None:
                timed_out.set()
                _kill_tree(proc)

            watchdog = threading.Timer(max(1.0, timeout), kill_on_timeout)
            watchdog.daemon = True
            watchdog.start()
            settled = False
            try:
                assert proc.stdin is not None
                proc.stdin.write(prompt)
                proc.stdin.close()
            except OSError as exc:
                outcome["errors"].append(f"stdin write failed: {exc}")
            try:
                assert proc.stdout is not None
                for line in proc.stdout:
                    activation = _activation(line)
                    if activation is not None:
                        outcome["observed_skill"], outcome["evidence"] = activation
                        break
                    tool = _tool_name(line)
                    if tool and tool not in ("skill",):
                        outcome["tool_calls"].append(tool)
                        del outcome["tool_calls"][8:]
                    if _is_final(line):
                        settled = True
                        break
            finally:
                watchdog.cancel()
                _kill_tree(proc)
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    outcome["errors"].append("child did not exit after kill")

        if timed_out.is_set():
            outcome["status"] = "timeout"
            outcome["evidence"] = outcome["evidence"] or (
                f"no-activation-before-timeout:{timeout:g}s"
            )
            outcome["errors"].append(f"no activation within {timeout:g}s")
        elif not outcome["evidence"]:
            tools = ",".join(outcome["tool_calls"]) or "no-tool-call"
            outcome["evidence"] = f"no-skill-call:tools={tools}"
            if not settled and proc.returncode not in (0, None):
                outcome["status"] = "error"
                tail = _read_tail(stderr_path)
                if tail:
                    outcome["errors"].append(tail)
        outcome["duration_s"] = round(time.time() - started, 1)
        return outcome


def _kill_tree(proc: subprocess.Popen) -> None:
    """Stop the probe process and anything it spawned, without leaking pipes."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=20,
            )
        except (OSError, subprocess.SubprocessError):
            pass
    if proc.poll() is None:
        try:
            proc.kill()
        except OSError:
            pass


def _parse_event(line: str) -> dict | None:
    line = line.strip()
    if not line:
        return None
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        return None
    return event if isinstance(event, dict) else None


def _tool_name(line: str) -> str | None:
    event = _parse_event(line)
    if event is None or event.get("type") != "tool_call":
        return None
    tool = event.get("tool")
    if not tool:
        return None
    if tool == "read":
        payload = event.get("input") or {}
        path = str(payload.get("file_path") or payload.get("path") or "").replace("\\", "/")
        if path.endswith("/SKILL.md"):
            return f"read:{path.rsplit('/', 2)[-2]}"
    return str(tool)


def _is_final(line: str) -> bool:
    """The turn's answer settles routing: nothing loads after it."""
    event = _parse_event(line)
    return event is not None and event.get("type") == "final"


def _activation(line: str) -> tuple[str, str] | None:
    """Map one host event to (loaded Skill, evidence) when the host loads one.

    Only the host's skill-loading call counts. Reading a SKILL.md directly is
    recorded as a tool call: it shows file access, not that the description
    routed the request.
    """
    event = _parse_event(line)
    if event is None or event.get("type") != "tool_call" or event.get("tool") != "skill":
        return None
    payload = event.get("input") or {}
    name = str(payload.get("name") or "").strip()
    return (name, f"skill:{name}") if name else None


def _read_tail(path: Path, limit: int = 300) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""
    if not text:
        return ""
    return text.splitlines()[-1][:limit]


def _build_catalog(
    root: Path, mode: str, skill_path: Path | None, host: HeadlessHost,
    expected_names: set[str] | None = None,
) -> tuple[Path, dict]:
    """Return (agents home, catalog metadata) for the probes."""
    if mode == "real":
        home = host.real_agents_home()
        if not home.is_dir():
            raise ProbeError(f"real catalog not found: {home}")
        digests = {}
        for name in sorted((expected_names or set()) - {NO_SKILL}):
            skill_md = home / "skills" / name / "SKILL.md"
            digests[name] = _sha256(skill_md) if skill_md.is_file() else None
        return home, {"catalog_path": str(home), "expected_skill_sha256": digests}

    if skill_path is None:
        raise ProbeError("--catalog candidate needs --skill-path")
    skill_md = Path(skill_path) / "SKILL.md"
    if not skill_md.is_file():
        raise ProbeError(f"candidate has no SKILL.md: {skill_md}")
    name = _frontmatter_name(skill_md.read_text(encoding="utf-8", errors="replace"))
    if not name:
        raise ProbeError(f"{skill_md} has no frontmatter name")
    home = root / "agents"
    shutil.copytree(
        Path(skill_path),
        home / "skills" / name,
        ignore=shutil.ignore_patterns("__pycache__", ".git", "*.pyc", ".pytest_cache"),
    )
    return home, {
        "candidate_name": name,
        "candidate_sha256": _sha256(skill_md),
        "catalog_size": 1,
    }


# ---------------------------------------------------------------------------
# run
# ---------------------------------------------------------------------------


def _majority(seen: list[str]) -> str:
    counts: dict[str, int] = {}
    for name in seen:
        counts[name] = counts.get(name, 0) + 1
    if not counts:
        return NO_SKILL
    top = max(counts.values())
    leaders = [name for name, count in counts.items() if count == top]
    return leaders[0] if len(leaders) == 1 else "inconsistent"


def cmd_run(args) -> int:
    case_file = Path(args.cases)
    cases = _load_cases(case_file)
    out_path = Path(args.out) if args.out else case_file.parent / "trigger-observations.json"
    runs = max(1, int(args.runs))

    try:
        host = HeadlessHost.locate()
    except ProbeError as exc:
        print(f"not_run: {exc}", file=sys.stderr)
        print(
            "Record `not_run` with this reason in the delivery note; do not claim a "
            "live trigger check.",
            file=sys.stderr,
        )
        return EXIT_NO_HOST

    workspace_root = Path(tempfile.mkdtemp(prefix="trigger-probe-"))
    try:
        agents_home, catalog_meta = _build_catalog(
            workspace_root,
            args.catalog,
            args.skill_path and Path(args.skill_path),
            host,
            {case["expected_skill"] for case in cases["cases"]},
        )
        observations = []
        total = len(cases["cases"])
        stalls = 0
        for index, case in enumerate(cases["cases"], start=1):
            seen: list[str] = []
            evidence = ""
            tools: list[str] = []
            duration = 0.0
            status = "completed"
            errors: list[str] = []
            for run_index in range(runs):
                outcome = host.probe(
                    case["prompt"],
                    workspace=workspace_root / f"{case['id']}-{run_index}",
                    agents_home=agents_home,
                    timeout=args.timeout,
                    isolate_user_home=args.catalog == "candidate",
                )
                duration += float(outcome.get("duration_s") or 0.0)
                if outcome["status"] != "completed" and args.retry > 0:
                    print(
                        f"      {case['id']}: {outcome['status']} after "
                        f"{outcome['duration_s']:.1f}s, retrying"
                    )
                    sys.stdout.flush()
                    for attempt in range(args.retry):
                        outcome = host.probe(
                            case["prompt"],
                            workspace=workspace_root
                            / f"{case['id']}-{run_index}-retry{attempt + 1}",
                            agents_home=agents_home,
                            timeout=args.timeout,
                            isolate_user_home=args.catalog == "candidate",
                        )
                        duration += float(outcome.get("duration_s") or 0.0)
                        if outcome["status"] == "completed":
                            break
                status = outcome["status"] if status == "completed" else status
                errors.extend(outcome.get("errors") or [])
                evidence = evidence or outcome["evidence"]
                tools = tools or list(outcome.get("tool_calls") or [])
                if outcome["status"] == "completed":
                    seen.append(outcome["observed_skill"])
                    stalls = 0
                else:
                    stalls += 1
                if stalls >= args.max_timeouts:
                    raise ProbeError(
                        f"{case['id']}: {stalls} probes stalled in a row; the host "
                        "looks unhealthy, so no evidence was written. Re-run when it "
                        "recovers."
                    )
            completed = len(seen)
            hits = sum(1 for name in seen if name == case["expected_skill"])
            observed = _majority(seen) if completed else "unknown"
            observations.append(
                {
                    "id": case["id"],
                    "observed_skill": observed,
                    "evidence": evidence,
                    "evidence_class": "live_runtime",
                    "context": "fresh",
                    "runs": runs,
                    "completed_runs": completed,
                    "trigger_rate": round(hits / completed, 3) if completed else 0.0,
                    "status": status if completed == runs else "incomplete",
                    "tool_calls": tools,
                    "duration_s": round(duration, 1),
                    "errors": errors[:5],
                }
            )
            mark = "OK  " if hits == completed == runs else "MISS"
            print(
                f"[{index}/{total}] {mark} {case['id']}: expected {case['expected_skill']!r}, "
                f"observed {observed!r} ({duration / max(runs, 1):.1f}s)"
            )
            sys.stdout.flush()

        settings = host.dsh_home() / "settings.yaml"
        _write_json(
            out_path,
            {
                "schema_version": SCHEMA_VERSION,
                "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "host": {
                    "kind": host.kind,
                    "version": host.version,
                    "launcher": host.how,
                    "catalog": args.catalog,
                    **catalog_meta,
                    "settings_sha256": _sha256(settings) if settings.is_file() else None,
                },
                "prompt_set": {"path": str(case_file), "sha256": cases["sha256"]},
                "observations": observations,
            },
        )
        print(f"wrote {out_path}")
        return EXIT_OK
    finally:
        if args.keep_workspace:
            print(f"workspace kept: {workspace_root}")
        else:
            shutil.rmtree(workspace_root, ignore_errors=True)


# ---------------------------------------------------------------------------
# check
# ---------------------------------------------------------------------------


def review(cases: dict, document: dict) -> dict:
    """Validate one observations document against its prompt set."""
    errors: list[str] = []
    mismatches: list[str] = []
    flaky: list[str] = []
    unverified: list[str] = []
    rows: list[dict] = []

    prompt_set = document.get("prompt_set") or {}
    recorded_hash = prompt_set.get("sha256")
    if recorded_hash != cases["sha256"]:
        errors.append(
            "observations were recorded for a different prompt set "
            f"({recorded_hash or 'missing'} != {cases['sha256']}); re-run the probes"
        )
    host = document.get("host") or {}
    if not str(host.get("kind") or "").strip():
        errors.append("observations are missing host.kind")

    by_id: dict[str, dict] = {}
    for entry in document["observations"]:
        if not isinstance(entry, dict) or not str(entry.get("id") or "").strip():
            errors.append("observation without an id")
            continue
        probe_id = str(entry["id"])
        if probe_id in by_id:
            errors.append(f"duplicate observation for {probe_id!r}")
            continue
        by_id[probe_id] = entry
    expected_ids = {case["id"] for case in cases["cases"]}
    for probe_id in sorted(set(by_id) - expected_ids):
        errors.append(f"observation for unknown probe {probe_id!r}")

    for case in cases["cases"]:
        probe_id = case["id"]
        expected = case["expected_skill"]
        prompt = case["prompt"]
        row = {
            "id": probe_id,
            "expected": expected,
            "observed": None,
            "evidence_class": None,
            "result": "no observation",
        }
        if len(prompt.strip()) < MIN_PROMPT_CHARS:
            errors.append(f"{probe_id}: prompt is too short to be a realistic request")
        if _has_placeholder(prompt):
            errors.append(f"{probe_id}: prompt still contains a placeholder")
        if _names_skill(prompt, expected):
            errors.append(
                f"{probe_id}: prompt names {expected!r}, so activation would prove nothing"
            )
        entry = by_id.get(probe_id)
        if entry is None:
            errors.append(f"{probe_id}: no observation recorded")
            rows.append(row)
            continue

        observed = entry.get("observed_skill")
        if not isinstance(observed, str) or not observed.strip():
            errors.append(f"{probe_id}: observation needs a non-empty observed_skill")
            rows.append(row)
            continue
        evidence_class = entry.get("evidence_class")
        context = entry.get("context")
        if evidence_class not in EVIDENCE_CLASSES:
            errors.append(
                f"{probe_id}: evidence_class {evidence_class!r} is not one of {EVIDENCE_CLASSES}"
            )
        if context not in CONTEXTS:
            errors.append(f"{probe_id}: context {context!r} is not one of {CONTEXTS}")
        if evidence_class == "live_runtime":
            if context != "fresh":
                errors.append(
                    f"{probe_id}: live_runtime needs a fresh context, got {context!r}"
                )
            if not str(entry.get("evidence") or "").strip():
                errors.append(f"{probe_id}: live_runtime needs a recorded trace")
        status = entry.get("status", "completed")
        runs = entry.get("runs")
        if not isinstance(runs, int) or runs < 1:
            errors.append(f"{probe_id}: runs must be a positive integer")
            runs = 1
        completed_runs = entry.get("completed_runs", runs if status == "completed" else 0)
        if not isinstance(completed_runs, int) or not 0 <= completed_runs <= runs:
            errors.append(f"{probe_id}: completed_runs must be between 0 and runs")
            completed_runs = 0
        rate = entry.get("trigger_rate")
        if isinstance(rate, (int, float)) and not 0.0 <= float(rate) <= 1.0:
            errors.append(f"{probe_id}: trigger_rate must be between 0 and 1")

        if status != "completed" or completed_runs == 0:
            result = "not verified"
            unverified.append(
                f"{probe_id}: status {status!r} with {completed_runs}/{runs} completed "
                "runs; record not_run for this probe until it completes"
            )
        elif isinstance(rate, (int, float)) and runs > 1:
            if float(rate) >= 1.0:
                result = "pass"
            elif float(rate) > 0.0:
                result = "flaky"
            else:
                result = "mismatch"
        else:
            result = "pass" if observed == expected else "mismatch"
        row.update(observed=observed, evidence_class=evidence_class, result=result)
        if result == "mismatch":
            mismatches.append(
                f"{probe_id}: expected {expected!r}, observed {observed!r}"
            )
        elif result == "flaky":
            flaky.append(
                f"{probe_id}: expected {expected!r}, matched {float(rate):.0%} of "
                f"{completed_runs} runs; collect more runs before calling this route verified"
            )
        rows.append(row)

    if cases["skill"] and cases["tier"]:
        positives = [c for c in cases["cases"] if c["expected_skill"] == cases["skill"]]
        negatives = [c for c in cases["cases"] if c["expected_skill"] != cases["skill"]]
        if not positives:
            errors.append(
                f"tier {cases['tier']} needs a probe that expects {cases['skill']!r}"
            )
        if not negatives:
            errors.append(
                f"tier {cases['tier']} needs a near-miss probe expecting another Skill "
                "or no Skill"
            )

    return {
        "errors": errors,
        "mismatches": mismatches,
        "flaky": flaky,
        "unverified": unverified,
        "rows": rows,
    }


def cmd_check(args) -> int:
    case_file = Path(args.cases)
    observations_path = Path(args.observations)
    cases = _load_cases(case_file)
    document = _load_observations(observations_path)
    report = review(cases, document)
    rows = report["rows"]
    host = document.get("host") or {}
    live = sum(1 for row in rows if row["evidence_class"] == "live_runtime")
    passed = sum(1 for row in rows if row["result"] == "pass")

    if args.json:
        print(
            json.dumps(
                {
                    "prompt_set": str(case_file),
                    "observations": str(observations_path),
                    "host": host,
                    "generated_at": document.get("generated_at"),
                    "cases": len(cases["cases"]),
                    "live_runtime": live,
                    "passed": passed,
                    **report,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"prompt set:   {case_file} ({len(cases['cases'])} probes)")
        print(
            f"observations: {observations_path} "
            f"({document.get('generated_at') or '?'})"
        )
        print(
            f"host:         {host.get('kind') or '?'} {host.get('version') or ''} "
            f"catalog={host.get('catalog') or '?'}"
        )
        print(f"evidence:     live_runtime {live}/{len(rows)}")
        print(
            f"result:       {passed}/{len(rows)} probes passed"
            + (f", {len(report['flaky'])} flaky" if report["flaky"] else "")
            + (f", {len(report['mismatches'])} mismatched" if report["mismatches"] else "")
            + (f", {len(report['unverified'])} unverified" if report["unverified"] else "")
        )
        if rows:
            print()
            print("| Probe | Expected | Observed | Evidence class | Result |")
            print("|---|---|---|---|---|")
            for row in rows:
                print(
                    f"| {row['id']} | {row['expected']} | {row['observed'] or 'not observed'} "
                    f"| {row['evidence_class'] or '-'} | {row['result']} |"
                )
        for problem in report["errors"]:
            print(f"error: {problem}", file=sys.stderr)
        for problem in report["mismatches"]:
            print(f"mismatch: {problem}", file=sys.stderr)
        for problem in report["flaky"]:
            print(f"flaky: {problem}", file=sys.stderr)
        for problem in report["unverified"]:
            print(f"unverified: {problem}", file=sys.stderr)

    if report["errors"]:
        return EXIT_INVALID
    if args.strict and (report["mismatches"] or report["flaky"] or report["unverified"]):
        return EXIT_INVALID
    return EXIT_OK


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Record and check real-host trigger probes for a Skill."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="write a starter probe set")
    init.add_argument("--skill", required=True, help="Skill under test")
    init.add_argument("--out", default="trigger-probes.json")
    init.add_argument("--tier", default="A", choices=["A", "B", "C"])
    init.add_argument("--force", action="store_true", help="replace an existing file")
    init.set_defaults(func=cmd_init)

    run = sub.add_parser("run", help="execute probes on a headless host")
    run.add_argument("--cases", required=True)
    run.add_argument("--out", default=None)
    run.add_argument(
        "--catalog",
        default="real",
        choices=["real", "candidate"],
        help="real = installed catalog; candidate = only the drafted Skill",
    )
    run.add_argument(
        "--skill-path", default=None, help="candidate Skill directory for --catalog candidate"
    )
    run.add_argument("--runs", type=int, default=1, help="runs per probe (default 1)")
    run.add_argument(
        "--retry",
        type=int,
        default=1,
        help="retries for a probe whose run stalls or errors (default 1)",
    )
    run.add_argument(
        "--max-timeouts",
        type=int,
        default=3,
        help="abort when this many probes stall in a row (default 3)",
    )
    run.add_argument("--timeout", type=float, default=75.0, help="seconds per probe")
    run.add_argument("--keep-workspace", action="store_true")
    run.set_defaults(func=cmd_run)

    check = sub.add_parser("check", help="validate recorded observations")
    check.add_argument("--cases", required=True)
    check.add_argument("--observations", required=True)
    check.add_argument("--json", action="store_true")
    check.add_argument(
        "--strict", action="store_true", help="exit 1 when a probe mismatches"
    )
    check.set_defaults(func=cmd_check)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except ProbeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())
