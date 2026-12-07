# Evidence triage

Evidence Triage is a deterministic gate between observation intake and root-cause diagnosis. It does not use an LLM, open external evidence references, infer a cause, create a proposal, or modify a Skill.

## Usage

```bash
# Triage every observation for one Skill
python scripts/evolution_triage.py --skill-id example-skill

# Triage one observation from that Skill's JSONL stream
python scripts/evolution_triage.py --skill-id example-skill --observation-id OBS-0123456789ab

# Explicit input path, still constrained to workspace/evolution/observations
python scripts/evolution_triage.py --input workspace/evolution/observations/example-skill.jsonl
```

Results append to `workspace/evolution/triage/<skill-id>.jsonl`. Malformed rows without a usable identity are written to `intake-errors.jsonl`. Input and output paths are checked against their respective Evolution directories and symlink traversal is rejected.

## Decisions

| Decision | Meaning | Next action |
|---|---|---|
| `invalid_observation` | Record violates required fields, types, enum/source-capture rules, or allowed properties | Correct or re-submit the observation |
| `request_more_evidence` | Expected behavior, actual behavior, or an evidence reference is missing | Ask the reporter for the missing minimum context |
| `ready_for_diagnosis` | Skill identity, expected behavior, actual behavior, and at least one evidence reference exist | A human/diagnosis workflow may inspect evidence and verify the live baseline |

A reference is only a pointer; this CLI does not fetch or verify the referenced artifact. Missing version/run identifiers and missing baseline hashes are warnings, not invented values. Diagnosis must independently verify the current source and baseline before proposing edits.

**No triage result permits a proposal or release.** `proposal_allowed` is always false. Ready for diagnosis means only that there is enough structured context to begin a read-only investigation, not that the Skill caused the problem.

## Evidence provenance

The observation's `source_type` and `capture_mode` are retained separately. User feedback is not independent runtime evidence; test output supports only the tested fixtures; repository inspection is not a record of a user run; and runtime integration provenance is not verified by this tool. Do not treat repeated reports as proof of causation.
