"""Deterministic checks for the bundled trigger probe; no host is required."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "skills" / "skill-creator" / "scripts" / "trigger_probe.py"
ROUTING_CASES = ROOT / "evals" / "routing-cases.json"
ROUTING_OBSERVATIONS = ROOT / "evals" / "trigger-observations.json"

PROBE_ONE = "把每次周会的讨论整理成可以直接发出的会议纪要和待办"
PROBE_TWO = "把这份季度财报的数据做成柱状图"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TriggerProbeTests(unittest.TestCase):
    def run_probe(self, *args, env=None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(PROBE), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )

    def write_json(self, path: Path, payload) -> Path:
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def case_file(self, root: Path, **overrides) -> Path:
        document = {
            "skill": "meeting-notes",
            "tier": "A",
            "cases": [
                {
                    "id": "P1",
                    "kind": "should_trigger",
                    "prompt": PROBE_ONE,
                    "expected_skill": "meeting-notes",
                },
                {"id": "P2", "kind": "near_miss", "prompt": PROBE_TWO, "expected_skill": "none"},
            ],
        }
        document.update(overrides.get("document", {}))
        if "cases" in overrides:
            document["cases"] = overrides["cases"]
        return self.write_json(root / "probes.json", document)

    def observations(self, root: Path, cases: Path, entries, **overrides) -> Path:
        document = {
            "schema_version": "1.0",
            "generated_at": "2026-01-01T00:00:00+00:00",
            "host": {"kind": "dsh-headless", "version": "test", "catalog": "candidate"},
            "prompt_set": {"path": str(cases), "sha256": digest(cases)},
            "observations": entries,
        }
        document.update(overrides)
        return self.write_json(root / "observations.json", document)

    @staticmethod
    def entry(probe_id: str, observed: str, **overrides) -> dict:
        payload = {
            "id": probe_id,
            "observed_skill": observed,
            "evidence": f"skill:{observed}" if observed != "none" else "no-skill-call:tools=pwsh",
            "evidence_class": "live_runtime",
            "context": "fresh",
            "runs": 1,
            "trigger_rate": 1.0,
            "status": "completed",
        }
        payload.update(overrides)
        return payload

    def clean_pair(self, root: Path):
        cases = self.case_file(root)
        observations = self.observations(
            root,
            cases,
            [self.entry("P1", "meeting-notes"), self.entry("P2", "none")],
        )
        return cases, observations

    # -- init -------------------------------------------------------------
    def test_init_writes_an_object_form_with_placeholders(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "probes.json"
            result = self.run_probe("init", "--skill", "meeting-notes", "--out", str(target))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            document = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(document["skill"], "meeting-notes")
            self.assertEqual(document["tier"], "A")
            self.assertEqual([case["id"] for case in document["cases"]], ["P1", "P2"])
            self.assertIn("<", document["cases"][0]["prompt"])

    def test_init_refuses_to_replace_without_force(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "probes.json"
            self.run_probe("init", "--skill", "meeting-notes", "--out", str(target))
            result = self.run_probe("init", "--skill", "meeting-notes", "--out", str(target))
            self.assertEqual(result.returncode, 2)
            self.assertIn("already exists", result.stderr)

    # -- evidence rules ---------------------------------------------------
    def test_clean_evidence_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases, observations = self.clean_pair(root)
            result = self.run_probe(
                "check", "--cases", str(cases), "--observations", str(observations)
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("2/2 probes passed", result.stdout)

    def test_placeholders_and_short_prompts_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases = self.case_file(
                root,
                cases=[
                    {
                        "id": "P1",
                        "kind": "should_trigger",
                        "prompt": "<fill me in>",
                        "expected_skill": "meeting-notes",
                    },
                    {"id": "P2", "kind": "near_miss", "prompt": "go", "expected_skill": "none"},
                ],
            )
            observations = self.observations(
                root, cases, [self.entry("P1", "meeting-notes"), self.entry("P2", "none")]
            )
            result = self.run_probe(
                "check", "--cases", str(cases), "--observations", str(observations)
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("placeholder", result.stderr)
            self.assertIn("too short", result.stderr)

    def test_prompt_that_names_the_skill_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases = self.case_file(
                root,
                cases=[
                    {
                        "id": "P1",
                        "kind": "should_trigger",
                        "prompt": "用 meeting-notes 整理这份周会记录",
                        "expected_skill": "meeting-notes",
                    },
                    {"id": "P2", "kind": "near_miss", "prompt": PROBE_TWO, "expected_skill": "none"},
                ],
            )
            observations = self.observations(
                root, cases, [self.entry("P1", "meeting-notes"), self.entry("P2", "none")]
            )
            result = self.run_probe(
                "check", "--cases", str(cases), "--observations", str(observations)
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("names 'meeting-notes'", result.stderr)

    def test_missing_and_unknown_observations_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases = self.case_file(root)
            observations = self.observations(
                root,
                cases,
                [self.entry("P1", "meeting-notes"), self.entry("P9", "none")],
            )
            result = self.run_probe(
                "check", "--cases", str(cases), "--observations", str(observations)
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("P2: no observation recorded", result.stderr)
            self.assertIn("unknown probe 'P9'", result.stderr)

    def test_live_runtime_requires_fresh_context_and_a_trace(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases = self.case_file(root)
            observations = self.observations(
                root,
                cases,
                [
                    self.entry("P1", "meeting-notes", evidence="", context="same_session"),
                    self.entry("P2", "none"),
                ],
            )
            result = self.run_probe(
                "check", "--cases", str(cases), "--observations", str(observations)
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("needs a fresh context", result.stderr)
            self.assertIn("needs a recorded trace", result.stderr)

    def test_incomplete_run_is_reported_unverified(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases = self.case_file(root)
            observations = self.observations(
                root,
                cases,
                [
                    self.entry(
                        "P1",
                        "unknown",
                        status="incomplete",
                        completed_runs=0,
                        trigger_rate=0.0,
                    ),
                    self.entry("P2", "none"),
                ],
            )
            lenient = self.run_probe(
                "check", "--cases", str(cases), "--observations", str(observations)
            )
            self.assertEqual(lenient.returncode, 0, lenient.stdout + lenient.stderr)
            self.assertIn("unverified: P1", lenient.stderr)
            self.assertIn("1 unverified", lenient.stdout)

            strict = self.run_probe(
                "check", "--cases", str(cases), "--observations", str(observations), "--strict"
            )
            self.assertEqual(strict.returncode, 1)

    def test_stale_prompt_set_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases, observations = self.clean_pair(root)
            payload = json.loads(observations.read_text(encoding="utf-8"))
            payload["prompt_set"]["sha256"] = "0" * 64
            observations.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            result = self.run_probe(
                "check", "--cases", str(cases), "--observations", str(observations)
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("different prompt set", result.stderr)

    def test_mismatch_fails_only_in_strict_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases = self.case_file(root)
            observations = self.observations(
                root,
                cases,
                [self.entry("P1", "meeting-notes"), self.entry("P2", "meeting-notes")],
            )
            lenient = self.run_probe(
                "check", "--cases", str(cases), "--observations", str(observations)
            )
            self.assertEqual(lenient.returncode, 0)
            self.assertIn("mismatch: P2", lenient.stderr)

            strict = self.run_probe(
                "check", "--cases", str(cases), "--observations", str(observations), "--strict"
            )
            self.assertEqual(strict.returncode, 1)

    def test_partial_trigger_rate_is_reported_as_flaky(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases = self.case_file(root)
            observations = self.observations(
                root,
                cases,
                [
                    self.entry(
                        "P1", "inconsistent", runs=2, trigger_rate=0.5
                    ),
                    self.entry("P2", "none", runs=2, trigger_rate=1.0),
                ],
            )
            lenient = self.run_probe(
                "check", "--cases", str(cases), "--observations", str(observations)
            )
            self.assertEqual(lenient.returncode, 0)
            self.assertIn("flaky: P1", lenient.stderr)
            self.assertIn("1 flaky", lenient.stdout)

            strict = self.run_probe(
                "check", "--cases", str(cases), "--observations", str(observations), "--strict"
            )
            self.assertEqual(strict.returncode, 1)

    def test_tier_needs_a_positive_and_a_near_miss(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases = self.case_file(root, document={"tier": "B"})
            payload = json.loads(cases.read_text(encoding="utf-8"))
            payload["cases"] = payload["cases"][:1]
            cases = self.write_json(root / "probes.json", payload)
            observations = self.observations(root, cases, [self.entry("P1", "meeting-notes")])
            result = self.run_probe(
                "check", "--cases", str(cases), "--observations", str(observations)
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("near-miss probe", result.stderr)

    def test_repository_routing_evidence_is_internally_consistent(self):
        self.assertTrue(ROUTING_CASES.is_file())
        self.assertTrue(ROUTING_OBSERVATIONS.is_file())
        result = self.run_probe(
            "check",
            "--cases",
            str(ROUTING_CASES),
            "--observations",
            str(ROUTING_OBSERVATIONS),
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("live_runtime 12/12", result.stdout)

    # -- host discovery ---------------------------------------------------
    def test_run_without_a_host_records_not_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases = self.case_file(root)
            env = {
                key: value
                for key, value in os.environ.items()
                if not key.startswith("DSH_")
            }
            env["PATH"] = str(root / "empty-bin")
            result = self.run_probe(
                "run",
                "--cases",
                str(cases),
                "--catalog",
                "candidate",
                "--skill-path",
                str(root),
                env=env,
            )
            self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
            self.assertIn("not_run", result.stderr)


if __name__ == "__main__":
    unittest.main()
