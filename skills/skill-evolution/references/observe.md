# Observe outcomes and collect feedback

## 1. Evidence-source contract

Use only evidence that is actually available. The current implementation has **no verified passive DSH runtime telemetry integration** and no always-on execution observer. Do not claim that user runs, conversations, tool calls, or outcomes are automatically collected.

| Source class | What can be obtained | Acquisition mode today | What it cannot establish |
|---|---|---|---|
| User feedback | Expected outcome, perceived result, correction, pain point, and consent to investigate | User reports it or supplies a redacted note; Evolution Intake CLI normalizes the report | Objective root cause or complete execution context |
| User-supplied run evidence | Redacted excerpt, run identifier, timestamp, tool error, or reproduction steps | User supplies the artifact/context; request only the minimum needed | Other runs, hidden host state, or events not included |
| Repository/Git state | Current files, commit, diff, branch, dirty state, and history | On-demand read-only inspection with explicit access | Whether a real user run succeeded or users are satisfied |
| Test/evaluation results | Trigger fixtures, behavior fixtures, regression results, validator output | Generated only when relevant tests are deliberately run | Unrepresented real-world contexts or user sentiment |
| Human review | Instruction clarity, safety boundaries, architecture concerns, qualitative findings | Reviewer inspects and records a finding | Runtime behavior not exercised by review |
| Runtime integration | Explicitly instrumented events exposed by a documented, authorized integration | **Not currently verified or assumed** | Anything outside documented event coverage |

Git inspection and test output are not passive observation. There is no basis for claiming the Factory automatically sees every DSH execution.

## 2. Evolution Intake CLI

`scripts/evolution_intake.py` is a **user-initiated, observation-only intake**, not a runtime hook, telemetry collector, LLM classifier, or diagnosis engine.

```bash
# Short natural-language report
python scripts/evolution_intake.py --report "有时会遗漏最后的检查步骤" --skill-id example-skill

# Add expected/actual behavior and a reference to separately stored, redacted evidence
python scripts/evolution_intake.py --report "最终结果遗漏检查步骤" --skill-id example-skill --expected "完成后执行检查" --actual "没有执行检查" --evidence-ref "ticket:123"

# Read report from standard input
echo "输出不符合预期" | python scripts/evolution_intake.py --skill-id example-skill
```

A Skill path may be supplied with `--skill-path`. By default it must be inside the Factory/package root. To inspect an external Skill, supply `--allowed-root` explicitly; the path must be inside that root, contain a regular `SKILL.md`, and not traverse symlinks. The CLI reads frontmatter and Git state only. A clean repository HEAD may be recorded as the inspection baseline; if the repository is dirty, the baseline hash is left null. Identity is never guessed: provide `--skill-id` or an explicit `id`/`skill_id` frontmatter field.

Unknown version/run IDs remain null. Classification is a small keyword heuristic; uncertain reports remain `unclassified`. This is not root-cause analysis. The CLI stores observations in `workspace/evolution/observations/<skill-id>.jsonl`, separate from legacy Factory `workspace/feedback/feedback.jsonl`, and does not modify Skill source.

The CLI masks some credential-like assignments, bearer strings, and URL query values. This is conservative minimization, **not comprehensive privacy/DLP**. Submit only short, already-redacted summaries; never submit full conversations, secrets, credentials, or raw private logs. Evidence references point to separately stored artifacts and do not embed them.

An observation is not a diagnosis, proposal, approval, or instruction to change a Skill. Evidence-incomplete observations may be recorded, but must not independently trigger a proposal.

## 3. Next step: Evidence Triage

After recording an observation, run `python scripts/evolution_triage.py --skill-id <skill-id>`. Triage checks record validity and whether expected behavior, actual behavior, and evidence references are present. It never diagnoses root cause or permits a proposal. Read `references/triage.md` for decision meanings.

## 4. What must be user-provided

The user is authoritative for actual goals, expected behavior, subjective usefulness, missing business constraints, consent to inspect private artifacts, and authorization to modify/publish. Do not infer satisfaction from a technically successful tool call.

## 5. What tests can discover

Tests discover only behavior covered by their fixtures and assertions: trigger boundaries, deterministic script/validator failures, known workflow examples, regressions against prior passing cases, and represented safety/permission boundaries. They cannot establish all real user needs, satisfaction, unseen contexts, or causes of unobserved production failures.

## 6. Classification and privacy

Keep outcome observation separate from root-cause diagnosis. A failed run may result from Skill design, user input, external tools, model/host execution, or unknown causes. Store concise summaries and stable references only. Redaction patterns are not a guarantee; never store secrets, full conversations, or unnecessary private payloads.

## 7. Minimum normalized record

Use `schemas/evolution-observation.schema.json` to capture Skill identity, optional known version/run identifiers, source and capture mode, timestamps, outcome/category, concise summary, expected/actual behavior, evidence references, completeness, and redaction status. An observation is not a diagnosis or change authorization. Frequency is triage evidence, not proof of causation.
