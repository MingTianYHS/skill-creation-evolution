#!/usr/bin/env python3
"""Capture a user-reported Skill observation without changing Skill source."""
import argparse
import json
import re
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

from common import append_jsonl, has_symlink_component, is_within, parse_frontmatter, safe_component, utc_now

ROOT = Path(__file__).resolve().parent.parent
CATEGORY_RULES = [
    ("safety_issue", ("unsafe", "safety", "泄露", "隐私", "危险")),
    ("tool_failure", ("tool error", "api error", "工具报错", "接口失败", "超时")),
    ("instruction_ambiguity", ("ambiguous", "unclear", "不清楚", "歧义", "指令不明确")),
    ("missing_context", ("missing context", "缺少上下文", "信息不足", "缺少信息")),
    ("workflow_friction", ("too many steps", "步骤太多", "繁琐", "重复步骤")),
    ("trigger_issue", ("did not trigger", "没有触发", "误触发", "触发错误")),
    ("regression", ("regression", "回归", "以前可以", "之前正常")),
    ("quality_issue", ("wrong result", "poor quality", "不符合预期", "质量差", "遗漏", "错误结果")),
]

SECRET_ASSIGNMENT = re.compile(
    r"(?i)\b(api[_-]?key|access[_-]?token|refresh[_-]?token|password|passwd|secret)\b(\s*[:=]\s*)([^\s,;]+)"
)
BEARER = re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/=-]+")
URL_RE = re.compile(r"https?://[^\s<>\"']+")


def redact_text(value):
    """Conservative minimization; this is not comprehensive DLP."""
    value = SECRET_ASSIGNMENT.sub(lambda m: m.group(1) + m.group(2) + "[REDACTED]", value)
    value = BEARER.sub(r"\1[REDACTED]", value)
    def clean_url(match):
        raw = match.group(0)
        try:
            parts = urlsplit(raw)
            if not parts.query:
                return raw
            query = [(key, "[REDACTED]") for key, _ in parse_qsl(parts.query, keep_blank_values=True)]
            return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))
        except Exception:
            return "[URL REDACTED]"
    return URL_RE.sub(clean_url, value).strip()


def classify(report):
    lowered = report.lower()
    for category, terms in CATEGORY_RULES:
        if any(term in lowered for term in terms):
            return category
    return "unclassified"


def infer_outcome(report):
    lowered = report.lower()
    if any(term in lowered for term in ("failed", "failure", "error", "失败", "报错")):
        return "failure"
    if any(term in lowered for term in ("partially", "partial", "部分", "有时")):
        return "partial"
    return "observation"


def validate_observation(record):
    """Dependency-free semantic checks for the Flywheel observation contract."""
    required = ("schema_version", "observation_id", "skill_id", "source_type", "capture_mode",
                "observed_at", "recorded_at", "outcome", "category", "summary",
                "evidence_completeness", "redacted")
    missing = [key for key in required if key not in record]
    if missing:
        raise ValueError("Missing required observation fields: " + ", ".join(missing))
    if record["schema_version"] != "1.0" or record["redacted"] is not True:
        raise ValueError("Unsupported schema version or redaction flag")
    verifies_release = record.get("verifies_release")
    if verifies_release is not None and (
        not isinstance(verifies_release, str)
        or not re.fullmatch(r"REL-[a-f0-9]{12}", verifies_release)
    ):
        raise ValueError("Invalid verifies_release")
    enums = {
        "source_type": {"user_feedback", "user_supplied_run_evidence", "repository_inspection", "test_evaluation", "human_review", "runtime_integration"},
        "capture_mode": {"user_provided", "tool_generated", "integration"},
        "outcome": {"success", "partial", "failure", "observation", "unknown"},
        "category": {x for x in ("instruction_ambiguity missing_context tool_failure quality_issue safety_issue trigger_issue missing_capability workflow_friction regression false_positive false_negative other unclassified").split()},
        "evidence_completeness": {"complete", "partial", "insufficient"},
    }
    for key, allowed in enums.items():
        if record[key] not in allowed:
            raise ValueError("Invalid " + key)
    expected_modes = {
        "runtime_integration": {"integration"},
        "user_feedback": {"user_provided"},
        "user_supplied_run_evidence": {"user_provided"},
        "repository_inspection": {"tool_generated", "user_provided"},
        "test_evaluation": {"tool_generated", "user_provided"},
        "human_review": {"tool_generated", "user_provided"},
    }
    if record["capture_mode"] not in expected_modes[record["source_type"]]:
        raise ValueError("capture_mode conflicts with source_type")
    for key in ("observed_at", "recorded_at"):
        value = record.get(key)
        if key == "observed_at" and value is None:
            continue
        if not isinstance(value, str):
            raise ValueError("Invalid " + key)
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("Invalid date-time: " + key) from exc
        if parsed.tzinfo is None:
            raise ValueError("Date-time must include a timezone: " + key)
    for key, limit in (("summary", 500), ("expected_behavior", 500), ("actual_behavior", 500), ("notes", 500), ("source_reference", 500)):
        value = record.get(key)
        if value is not None and (not isinstance(value, str) or len(value) > limit):
            raise ValueError("Invalid " + key)
    return record


def inspect_skill(skill_path, repo_root):
    raw = Path(skill_path).expanduser()
    if has_symlink_component(raw):
        raise ValueError("Skill path or one of its ancestors is a symlink")
    path = raw.resolve(strict=True)
    raw_root = Path(repo_root).expanduser()
    if has_symlink_component(raw_root):
        raise ValueError("Allowed Skill root or an ancestor is a symlink")
    root = raw_root.resolve(strict=True)
    if not is_within(path, root) or not path.is_dir():
        raise ValueError("Skill path must be an existing directory inside the repository root")
    skill_file = path / "SKILL.md"
    if skill_file.is_symlink() or not skill_file.is_file():
        raise ValueError("Skill path must contain a regular SKILL.md file")
    metadata = parse_frontmatter(skill_file.read_text(encoding="utf-8"))
    git_root = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "--show-toplevel"],
        capture_output=True, text=True, timeout=10, check=True
    ).stdout.strip()
    git_root_path = Path(git_root).resolve()
    if not is_within(path, git_root_path):
        raise ValueError("Skill path is outside its Git repository")
    dirty = bool(subprocess.run(
        ["git", "-C", str(path), "status", "--porcelain"],
        capture_output=True, text=True, timeout=10, check=True
    ).stdout.strip())
    head = subprocess.run(
        ["git", "-C", str(path), "rev-parse", "HEAD"],
        capture_output=True, text=True, timeout=10, check=True
    ).stdout.strip()
    return {
        "skill_name": metadata.get("name") or path.name,
        "skill_id": metadata.get("id") or metadata.get("skill_id"),
        "baseline_hash": head if not dirty else None,
        "dirty": dirty,
        "source_reference": path.relative_to(root).as_posix(),
    }


def build_observation(report, *, skill_id=None, skill_path=None, expected=None, actual=None,
                      evidence_refs=None, observed_at=None, version_id=None, run_id=None,
                      verifies_release=None, repo_root=ROOT):
    if not report or not report.strip():
        raise ValueError("A non-empty user report is required")
    report = redact_text(report.strip())
    if len(report) > 500:
        raise ValueError("Report must be <=500 characters after redaction; submit a concise summary")
    context = {}
    if skill_path:
        context = inspect_skill(skill_path, repo_root)
    if skill_id and context.get("skill_id") and skill_id != context.get("skill_id"):
        raise ValueError("Explicit Skill ID conflicts with the ID in SKILL.md frontmatter")
    resolved_id = skill_id or context.get("skill_id")
    if not resolved_id:
        raise ValueError("Skill identity is missing. Supply --skill-id or a Skill path with an explicit id/skill_id in SKILL.md frontmatter.")
    resolved_id = safe_component(resolved_id, "skill id")
    expected_clean = redact_text(expected.strip()) if expected and expected.strip() else None
    actual_clean = redact_text(actual.strip()) if actual and actual.strip() else None
    refs = [redact_text(x.strip()) for x in (evidence_refs or []) if x.strip()]
    if any(len(x) > 500 for x in refs):
        raise ValueError("Each evidence reference must be <=500 characters")
    missing = []
    if not expected_clean: missing.append("expected_behavior")
    if not actual_clean: missing.append("actual_behavior")
    if not version_id: missing.append("version_id")
    if not run_id: missing.append("run_id")
    if not context and not skill_id: missing.append("skill_identity_source")
    if not refs: missing.append("evidence_reference")
    completeness = "complete" if not missing else ("partial" if len(missing) <= 2 else "insufficient")
    notes = "Missing context: " + ", ".join(missing) if missing else None
    if context.get("dirty"):
        notes = ((notes + "; ") if notes else "") + "Repository was dirty; baseline_hash intentionally omitted."
    record = {
        "schema_version": "1.0",
        "observation_id": "OBS-" + uuid.uuid4().hex[:12],
        "skill_id": resolved_id,
        "skill_name": context.get("skill_name"),
        "version_id": version_id or None,
        "baseline_hash": context.get("baseline_hash"),
        "run_id": run_id or None,
        "source_type": "user_feedback",
        "capture_mode": "user_provided",
        "source_reference": context.get("source_reference"),
        "observed_at": observed_at or None,
        "recorded_at": utc_now(),
        "outcome": infer_outcome(report),
        "category": classify(report),
        "summary": report,
        "expected_behavior": expected_clean,
        "actual_behavior": actual_clean,
        "evidence_references": refs,
        "evidence_completeness": completeness,
        "redacted": True,
        "notes": notes,
    }
    if verifies_release:
        record["verifies_release"] = verifies_release
    return validate_observation(record)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", help="Short natural-language report; omit to read stdin")
    parser.add_argument("--skill-id")
    parser.add_argument("--skill-path")
    parser.add_argument("--allowed-root", help="Explicit root that contains the supplied Skill path; defaults to this Factory/package root")
    parser.add_argument("--expected")
    parser.add_argument("--actual")
    parser.add_argument("--evidence-ref", action="append", default=[])
    parser.add_argument("--observed-at")
    parser.add_argument("--version-id")
    parser.add_argument("--run-id")
    parser.add_argument("--verifies-release", help="Optional release id (REL-...) that this real-use observation verifies")
    parser.add_argument("--output-root", default=str(ROOT / "workspace" / "evolution" / "observations"))
    args = parser.parse_args(argv)
    report = args.report
    if report is None and not sys.stdin.isatty():
        report = sys.stdin.read()
    try:
        record = build_observation(
            report or "", skill_id=args.skill_id, skill_path=args.skill_path,
            expected=args.expected, actual=args.actual, evidence_refs=args.evidence_ref,
            observed_at=args.observed_at, version_id=args.version_id, run_id=args.run_id,
            verifies_release=args.verifies_release,
            repo_root=Path(args.allowed_root).expanduser().resolve(strict=True) if args.allowed_root else ROOT,
        )
        output_root = Path(args.output_root).expanduser()
        if has_symlink_component(output_root):
            raise ValueError("Observation output path or one of its ancestors is a symlink")
        output_root = output_root.resolve()
        if not is_within(output_root, ROOT / "workspace" / "evolution" / "observations"):
            raise ValueError("Output must remain inside repository workspace/evolution")
        destination = output_root / (record["skill_id"] + ".jsonl")
        if has_symlink_component(destination):
            raise ValueError("Observation output file or an ancestor is a symlink")
        append_jsonl(destination, record)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    print(json.dumps(record, ensure_ascii=False, indent=2))
    print("Stored observation: " + str(destination))


if __name__ == "__main__":
    main()
