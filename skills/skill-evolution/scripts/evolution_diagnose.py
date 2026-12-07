#!/usr/bin/env python3
"""Record a human-reviewed Flywheel diagnosis for a triage-ready observation."""
import argparse
import json
import re
import sys
import uuid
from pathlib import Path

from common import append_jsonl, has_symlink_component, safe_component, utc_now

ROOT = Path(__file__).resolve().parent.parent
CAUSES = {"skill_design", "user_input", "external_tool", "model_host", "unknown"}
CONFIDENCE = {"low", "medium", "high"}


def load_jsonl(path):
    if has_symlink_component(path) or not path.is_file() or path.is_symlink():
        raise ValueError(f"Required Flywheel record file not found or unsafe: {path}")
    rows = []
    with path.open("r", encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"Malformed JSONL at {path}:{number}") from exc
    return rows


def build_diagnosis(*, skill_id, observation_id, cause, confidence, facts,
                    hypotheses, reviewed_evidence, recommended_action, reviewer,
                    baseline_hash, workspace=ROOT / "workspace" / "evolution"):
    safe_component(skill_id, "skill id")
    safe_component(observation_id, "observation id")
    if cause not in CAUSES:
        raise ValueError("Invalid diagnosis cause")
    if confidence not in CONFIDENCE:
        raise ValueError("Invalid confidence")
    if not facts or not any(x.strip() for x in facts):
        raise ValueError("At least one observed fact is required")
    if not reviewed_evidence or not any(x.strip() for x in reviewed_evidence):
        raise ValueError("At least one evidence reference must be reviewed by a human")
    if not recommended_action.strip() or not reviewer.strip():
        raise ValueError("recommended action and reviewer are required")
    if baseline_hash and not re.fullmatch(r"[a-fA-F0-9]{32,128}", baseline_hash):
        raise ValueError("Invalid baseline hash")
    observations = load_jsonl(workspace / "observations" / f"{skill_id}.jsonl")
    observation = next((x for x in observations if x.get("observation_id") == observation_id), None)
    if observation is None:
        raise ValueError("Observation not found for this Skill")
    triages = load_jsonl(workspace / "triage" / f"{skill_id}.jsonl")
    triage = next((x for x in reversed(triages) if x.get("observation_id") == observation_id), None)
    if not triage or triage.get("decision") != "ready_for_diagnosis":
        raise ValueError("Observation has no ready_for_diagnosis triage record")
    if observation.get("skill_id") != skill_id:
        raise ValueError("Observation Skill identity mismatch")
    if observation.get("baseline_hash") and baseline_hash and observation["baseline_hash"] != baseline_hash:
        raise ValueError("Reviewed baseline hash differs from the observation baseline")
    normalized_facts = [x.strip() for x in facts if x.strip()]
    normalized_hypotheses = [x.strip() for x in hypotheses if x.strip()]
    evidence = [x.strip() for x in reviewed_evidence if x.strip()]
    eligible = bool(cause == "skill_design" and confidence in {"medium", "high"} and baseline_hash and evidence)
    return {
        "schema_version": "1.0",
        "diagnosis_id": "DIA-" + uuid.uuid4().hex[:12],
        "skill_id": skill_id,
        "observation_id": observation_id,
        "triage_id": triage.get("triage_id"),
        "cause": cause,
        "confidence": confidence,
        "facts": normalized_facts,
        "hypotheses": normalized_hypotheses,
        "reviewed_evidence_references": evidence,
        "recommended_action": recommended_action.strip(),
        "reviewer": reviewer.strip(),
        "baseline_hash": baseline_hash or None,
        "proposal_eligible": eligible,
        "eligibility_note": (
            "Human-reviewed Skill-level diagnosis with baseline; proposal drafting may proceed."
            if eligible else
            "Not eligible for a Skill change proposal: requires skill_design cause, medium/high confidence, reviewed evidence, and verified baseline hash."
        ),
        "created_at": utc_now(),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skill-id", required=True)
    parser.add_argument("--observation-id", required=True)
    parser.add_argument("--cause", required=True, choices=sorted(CAUSES))
    parser.add_argument("--confidence", required=True, choices=sorted(CONFIDENCE))
    parser.add_argument("--fact", action="append", default=[])
    parser.add_argument("--hypothesis", action="append", default=[])
    parser.add_argument("--reviewed-evidence", action="append", default=[])
    parser.add_argument("--recommended-action", required=True)
    parser.add_argument("--reviewer", required=True)
    parser.add_argument("--baseline-hash", default="")
    args = parser.parse_args(argv)
    try:
        record = build_diagnosis(
            skill_id=args.skill_id, observation_id=args.observation_id,
            cause=args.cause, confidence=args.confidence, facts=args.fact,
            hypotheses=args.hypothesis, reviewed_evidence=args.reviewed_evidence,
            recommended_action=args.recommended_action, reviewer=args.reviewer,
            baseline_hash=args.baseline_hash or None,
        )
        target = ROOT / "workspace" / "evolution" / "diagnoses" / (record["skill_id"] + ".jsonl")
        if has_symlink_component(target):
            raise ValueError("Diagnosis output path contains a symlink")
        append_jsonl(target, record)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(record, ensure_ascii=False, indent=2))
    print("Stored diagnosis: " + str(target))


if __name__ == "__main__":
    main()
