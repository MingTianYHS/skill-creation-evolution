#!/usr/bin/env python3
"""Create a bounded draft proposal from an eligible human-reviewed diagnosis."""
import argparse
import json
import uuid
from pathlib import Path

from common import has_symlink_component, safe_component, utc_now, validate_json_schema, write_json

ROOT = Path(__file__).resolve().parent.parent


def create_proposal(*, skill_id, diagnosis_id, title, problem, scope, recommendation,
                    acceptance, regression, risk, rollback, author,
                    workspace=ROOT / "workspace" / "evolution", proposal_id=None):
    safe_component(skill_id, "skill id")
    safe_component(diagnosis_id, "diagnosis id")
    proposal_id = proposal_id or "FPR-" + uuid.uuid4().hex[:12]
    safe_component(proposal_id, "proposal id")
    path = workspace / "diagnoses" / f"{skill_id}.jsonl"
    if has_symlink_component(path) or not path.is_file() or path.is_symlink():
        raise ValueError("Diagnosis record file is missing or unsafe")
    diagnosis = None
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                item = json.loads(line)
                if item.get("diagnosis_id") == diagnosis_id:
                    diagnosis = item
    if diagnosis is None:
        raise ValueError("Diagnosis not found")
    if diagnosis.get("skill_id") != skill_id or diagnosis.get("proposal_eligible") is not True:
        raise ValueError("Diagnosis is not eligible for a Skill change proposal")
    if not diagnosis.get("baseline_hash"):
        raise ValueError("Diagnosis has no verified baseline hash")
    def normalized_text(value):
        return value.strip() if isinstance(value, str) else value

    def normalized_items(values):
        if not isinstance(values, (list, tuple)):
            return values
        return [
            item.strip() if isinstance(item, str) else item
            for item in values
            if not (isinstance(item, str) and not item.strip())
        ]

    record = {
        "schema_version": "1.0",
        "proposal_id": proposal_id,
        "skill_id": skill_id,
        "observation_id": diagnosis["observation_id"],
        "diagnosis_id": diagnosis_id,
        "status": "draft",
        "title": normalized_text(title),
        "problem_statement": normalized_text(problem),
        "change_scope": normalized_text(scope),
        "recommendation": normalized_text(recommendation),
        "cause": diagnosis["cause"],
        "confidence": diagnosis["confidence"],
        "facts": diagnosis["facts"],
        "hypotheses": diagnosis["hypotheses"],
        "evidence_references": diagnosis["reviewed_evidence_references"],
        "baseline_hash": diagnosis["baseline_hash"],
        "acceptance_criteria": normalized_items(acceptance),
        "regression_tests": normalized_items(regression),
        "risk": normalized_text(risk),
        "rollback_plan": normalized_text(rollback),
        "author": normalized_text(author),
        "approval": None,
        "created_at": utc_now(),
        "history": [{"status": "draft", "actor": normalized_text(author), "at": utc_now()}],
    }
    validate_json_schema(record, ROOT / "schemas" / "evolution-proposal.schema.json")
    return record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skill-id", required=True)
    parser.add_argument("--diagnosis-id", required=True)
    parser.add_argument("--proposal-id")
    parser.add_argument("--title", required=True)
    parser.add_argument("--problem", required=True)
    parser.add_argument("--scope", required=True)
    parser.add_argument("--recommendation", required=True)
    parser.add_argument("--acceptance", action="append", default=[])
    parser.add_argument("--regression", action="append", default=[])
    parser.add_argument("--risk", required=True)
    parser.add_argument("--rollback", required=True)
    parser.add_argument("--author", required=True)
    args = parser.parse_args(argv)
    try:
        record = create_proposal(
            skill_id=args.skill_id, diagnosis_id=args.diagnosis_id,
            proposal_id=args.proposal_id, title=args.title, problem=args.problem,
            scope=args.scope, recommendation=args.recommendation,
            acceptance=args.acceptance, regression=args.regression,
            risk=args.risk, rollback=args.rollback, author=args.author,
        )
        target = ROOT / "workspace" / "evolution" / "proposals" / (record["proposal_id"] + ".json")
        if has_symlink_component(target):
            raise ValueError("Proposal output path contains a symlink")
        write_json(target, record)
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    print(json.dumps(record, ensure_ascii=False, indent=2))
    print("Stored proposal: " + str(target))


if __name__ == "__main__":
    main()
