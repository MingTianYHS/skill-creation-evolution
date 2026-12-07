#!/usr/bin/env python3
"""Evidence-gate Flywheel observations; this tool does not diagnose or edit Skills."""
import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from common import append_jsonl, has_symlink_component, is_within, safe_component, utc_now

ROOT = Path(__file__).resolve().parent.parent
OBSERVATION_KEYS = {
    "schema_version", "observation_id", "skill_id", "skill_name", "version_id",
    "baseline_hash", "run_id", "source_type", "capture_mode", "source_reference",
    "observed_at", "recorded_at", "outcome", "category", "summary",
    "expected_behavior", "actual_behavior", "evidence_references",
    "evidence_completeness", "redacted", "notes", "verifies_release",
}
ENUMS = {
    "source_type": {"user_feedback", "user_supplied_run_evidence", "repository_inspection", "test_evaluation", "human_review", "runtime_integration"},
    "capture_mode": {"user_provided", "tool_generated", "integration"},
    "outcome": {"success", "partial", "failure", "observation", "unknown"},
    "category": {"instruction_ambiguity", "missing_context", "tool_failure", "quality_issue", "safety_issue", "trigger_issue", "missing_capability", "workflow_friction", "regression", "false_positive", "false_negative", "other", "unclassified"},
    "evidence_completeness": {"complete", "partial", "insufficient"},
}
CAPTURE_RULES = {
    "user_feedback": {"user_provided"},
    "user_supplied_run_evidence": {"user_provided"},
    "repository_inspection": {"tool_generated", "user_provided"},
    "test_evaluation": {"tool_generated", "user_provided"},
    "human_review": {"tool_generated", "user_provided"},
    "runtime_integration": {"integration"},
}


def validate_observation(record):
    issues = []
    if not isinstance(record, dict):
        return ["record must be a JSON object"]
    unknown = sorted(set(record) - OBSERVATION_KEYS)
    missing = sorted({"schema_version", "observation_id", "skill_id", "source_type", "capture_mode",
                      "observed_at", "recorded_at", "outcome", "category", "summary",
                      "evidence_completeness", "redacted"} - set(record))
    if unknown:
        issues.append("unknown fields: " + ", ".join(unknown))
    if missing:
        issues.append("missing required fields: " + ", ".join(missing))
    if issues:
        return issues
    if record["schema_version"] != "1.0":
        issues.append("unsupported schema_version")
    for key in ("observation_id", "skill_id", "summary"):
        if not isinstance(record[key], str) or not record[key].strip():
            issues.append(key + " must be a non-empty string")
    if isinstance(record.get("skill_id"), str) and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", record["skill_id"]):
        issues.append("invalid skill_id path component")
    for key, allowed in ENUMS.items():
        if not isinstance(record[key], str) or record[key] not in allowed:
            issues.append("invalid " + key)
    source_type = record.get("source_type")
    capture_mode = record.get("capture_mode")
    if isinstance(source_type, str) and source_type in CAPTURE_RULES:
        if not isinstance(capture_mode, str) or capture_mode not in CAPTURE_RULES[source_type]:
            issues.append("capture_mode conflicts with source_type")
    if record["redacted"] is not True:
        issues.append("redacted must be true")
    for key, limit in (("skill_name", 200), ("version_id", 200), ("run_id", 200),
                       ("source_reference", 500), ("expected_behavior", 500),
                       ("actual_behavior", 500), ("notes", 500)):
        value = record.get(key)
        if value is not None and (not isinstance(value, str) or len(value) > limit):
            issues.append("invalid " + key)
    baseline = record.get("baseline_hash")
    if baseline is not None and (not isinstance(baseline, str) or not re.fullmatch(r"[a-fA-F0-9]{32,128}", baseline)):
        issues.append("invalid baseline_hash")
    verifies_release = record.get("verifies_release")
    if verifies_release is not None and (
        not isinstance(verifies_release, str)
        or not re.fullmatch(r"REL-[a-f0-9]{12}", verifies_release)
    ):
        issues.append("invalid verifies_release")
    for key in ("observed_at", "recorded_at"):
        value = record.get(key)
        if key == "observed_at" and value is None:
            continue
        if not isinstance(value, str):
            issues.append("invalid " + key)
            continue
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                issues.append("date-time must include a timezone: " + key)
        except ValueError:
            issues.append("invalid date-time: " + key)
    refs = record.get("evidence_references", [])
    if not isinstance(refs, list) or any(not isinstance(x, str) or not x.strip() or len(x) > 500 for x in refs):
        issues.append("invalid evidence_references")
    for key in ("summary", "expected_behavior", "actual_behavior", "source_reference", "notes"):
        value = record.get(key)
        if value is not None and isinstance(value, str) and len(value) > 500:
            issues.append(key + " exceeds 500 characters")
    return issues


def assess(record):
    """Return a conservative triage decision, never a root-cause conclusion."""
    issues = validate_observation(record)
    if issues:
        return {
            "decision": "invalid_observation",
            "evidence_level": "unusable",
            "reasons": issues,
            "missing_context": [],
            "verification_required": [],
            "proposal_allowed": False,
        }
    missing = []
    verification = []
    if not record.get("expected_behavior"):
        missing.append("expected_behavior")
    if not record.get("actual_behavior"):
        missing.append("actual_behavior")
    if not record.get("evidence_references"):
        missing.append("evidence_reference")
    if not record.get("baseline_hash"):
        verification.append("verify_current_skill_identity_and_baseline")
    if not record.get("version_id"):
        verification.append("version_id_not_provided")
    if not record.get("run_id"):
        verification.append("run_id_not_provided")
    if record.get("source_type") == "runtime_integration":
        verification.append("runtime_integration_provenance_not_verified_by_this_tool")
    if record.get("source_type") == "user_feedback":
        verification.append("user_report_is_not_independent_runtime_or_test_evidence")
    if missing:
        decision = "request_more_evidence"
        level = "insufficient" if len(missing) >= 2 else "partial"
        reasons = ["Required diagnostic context is missing; no root cause or change proposal may be inferred."]
    else:
        decision = "ready_for_diagnosis"
        level = "user_asserted_with_references"
        reasons = [
            "Identity and expected/actual behavior are present, with at least one evidence reference.",
            "Evidence references are pointers only; the referenced material has not been opened or independently verified.",
            "This decision permits diagnosis only, not an improvement proposal, source edit, approval, or release.",
        ]
    return {
        "decision": decision,
        "evidence_level": level,
        "reasons": reasons,
        "missing_context": missing,
        "verification_required": verification,
        "proposal_allowed": False,
    }


def triage_line(raw, line_number):
    try:
        record = json.loads(raw)
    except json.JSONDecodeError as exc:
        return {
            "schema_version": "1.0", "triage_id": f"TRI-L{line_number}",
            "observation_id": None, "skill_id": None, "source_type": None,
            "capture_mode": None, "decision": "invalid_observation",
            "evidence_level": "unusable", "reasons": [f"invalid JSON: {exc.msg}"],
            "missing_context": [], "verification_required": [],
            "proposal_allowed": False, "triaged_at": utc_now(),
        }
    result = assess(record)
    observation_id = record.get("observation_id") if isinstance(record.get("observation_id"), str) else None
    skill_id = record.get("skill_id") if isinstance(record.get("skill_id"), str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", record.get("skill_id")) else None
    source_type = record.get("source_type") if isinstance(record.get("source_type"), str) else None
    capture_mode = record.get("capture_mode") if isinstance(record.get("capture_mode"), str) else None
    return {
        "schema_version": "1.0",
        "triage_id": f"TRI-{observation_id or 'UNKNOWN'}-L{line_number}",
        "observation_id": observation_id,
        "skill_id": skill_id,
        "source_type": source_type,
        "capture_mode": capture_mode,
        **result,
        "triaged_at": utc_now(),
    }


def process_file(input_path, output_root, *, observation_id=None, repo_root=ROOT):
    root = Path(repo_root).resolve(strict=True)
    raw_input = Path(input_path).expanduser()
    if has_symlink_component(raw_input):
        raise ValueError("Input path or an ancestor is a symlink")
    source = raw_input.resolve(strict=True)
    allowed_input = root / "workspace" / "evolution" / "observations"
    if not is_within(source, allowed_input) or not source.is_file():
        raise ValueError("Input must be a regular file inside workspace/evolution/observations")
    raw_output = Path(output_root).expanduser()
    if has_symlink_component(raw_output):
        raise ValueError("Output path or an ancestor is a symlink")
    destination_root = raw_output.resolve()
    if not is_within(destination_root, root / "workspace" / "evolution" / "triage"):
        raise ValueError("Output must remain inside workspace/evolution/triage")
    records = []
    with source.open("r", encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            result = triage_line(line, number)
            if observation_id and result.get("observation_id") != observation_id:
                continue
            records.append(result)
    if observation_id and not records:
        raise ValueError("Requested observation_id was not found in the input file")
    for record in records:
        if record.get("skill_id"):
            safe_component(record["skill_id"], "skill id")
    # One output stream per Skill; malformed rows without an identity go to intake-errors.jsonl.
    grouped = {}
    for record in records:
        name = record["skill_id"] if record.get("skill_id") else "intake-errors"
        grouped.setdefault(name, []).append(record)
    for name, batch in grouped.items():
        destination = destination_root / (name + ".jsonl")
        if has_symlink_component(destination):
            raise ValueError("Triage output file or an ancestor is a symlink")
        for item in batch:
            append_jsonl(destination, item)
    return records


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skill-id", help="Read workspace/evolution/observations/<skill-id>.jsonl")
    parser.add_argument("--input", help="Explicit observation JSONL path within the Flywheel observations directory")
    parser.add_argument("--observation-id", help="Triage only this observation")
    parser.add_argument("--output-root", default=str(ROOT / "workspace" / "evolution" / "triage"))
    args = parser.parse_args(argv)
    try:
        if args.input:
            source = Path(args.input)
        elif args.skill_id:
            source = ROOT / "workspace" / "evolution" / "observations" / (safe_component(args.skill_id, "skill id") + ".jsonl")
        else:
            parser.error("provide --skill-id or --input")
        records = process_file(source, args.output_root, observation_id=args.observation_id)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(records, ensure_ascii=False, indent=2))
    print(f"Stored {len(records)} triage record(s) under {args.output_root}")


if __name__ == "__main__":
    main()
