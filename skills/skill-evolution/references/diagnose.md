# Diagnose feedback and decide whether to improve the Skill

Diagnosis is a human-reviewed step. Do not infer a root cause from the report's wording or from frequency alone.

## Cause categories

- `skill_design`: instruction, workflow, example, or trigger gap plausibly caused the outcome.
- `user_input`: required information was missing, contradictory, or outside stated assumptions.
- `external_tool`: an API, connector, website, or dependency failed or changed.
- `model_host`: the Agent/runtime failed to follow otherwise adequate instructions or lacks a required capability.
- `unknown`: evidence cannot support attribution.

Separate observed facts from hypotheses. Reproduce or inspect supplied evidence where possible. Review the Skill's declared purpose and exact live baseline. Do not execute untrusted Skill scripts during static inspection.

## Structured diagnosis CLI

Only observations whose latest triage result is `ready_for_diagnosis` may be diagnosed:

```bash
python scripts/evolution_diagnose.py \
  --skill-id example-skill \
  --observation-id OBS-0123456789ab \
  --cause skill_design \
  --confidence high \
  --fact "The current workflow omits a final verification step" \
  --hypothesis "The missing instruction explains the reproduced omission" \
  --reviewed-evidence "repro:case-17" \
  --recommended-action "Add a bounded final-verification instruction" \
  --reviewer "human-reviewer" \
  --baseline-hash <verified-40-to-128-character-hex-hash>
```

Facts, hypotheses, evidence references, reviewer, and baseline are recorded separately. The evidence reference must have been opened and reviewed by the human; the CLI does not fetch it. The baseline hash must be independently checked against the live source.

A diagnosis is eligible to seed a proposal only when the cause is `skill_design`, confidence is medium or high, at least one reviewed evidence reference exists, and a baseline hash is supplied. Other diagnoses remain useful records but cannot propose a Skill source change. An eligible diagnosis is not itself permission to edit or release.

Records append to `workspace/evolution/diagnoses/<skill-id>.jsonl`. No Skill source is changed.

## Decision

If evidence points to user input, external tools, or model/host execution, recommend the corresponding remediation rather than editing the Skill. If evidence is insufficient, keep cause as `unknown` and request the minimum missing evidence. If a proposed change materially changes the Skill's mission, recommend a distinct Skill through Creator.
