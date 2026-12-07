# Draft a bounded improvement proposal

Only a human-reviewed diagnosis marked `proposal_eligible: true` may seed a Skill change proposal.

## Usage

```bash
python scripts/evolution_proposal.py \
  --skill-id example-skill \
  --diagnosis-id DIA-0123456789ab \
  --title "Clarify final verification" \
  --problem "The final verification step is omitted in reproduced cases" \
  --scope "Change only the final verification workflow" \
  --recommendation "Add an explicit final verification instruction" \
  --acceptance "The final verification step is present in the output" \
  --regression "Existing successful task paths remain unchanged" \
  --risk "May add one step to short tasks" \
  --rollback "Discard candidate and restore the approved baseline" \
  --author "human-reviewer"
```

The result is a `draft` with `approval: null`. It records the observation and diagnosis, reviewed evidence references, exact baseline hash, bounded change scope, measurable acceptance criteria, regression tests, risks, and rollback plan. Before saving, `evolution_proposal.py` loads `schemas/evolution-proposal.schema.json` and validates the complete record against that contract; update the schema when the record shape changes rather than duplicating its field rules in the script. It is stored in `workspace/evolution/proposals/<proposal-id>.json`.

Draft creation is not acceptance. The user must explicitly accept the proposal before Candidate work. This CLI does not create a Candidate, edit Skill source, approve, or release.
