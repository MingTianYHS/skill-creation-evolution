# Validate and review a new Skill

Run the bundled validators against the candidate:

```bash
python scripts/validate_skill.py --skill <candidate>
python scripts/validate_structure.py --skill <candidate> --distributable
python scripts/validate_references.py --skill <candidate>
```

Reference validation covers Markdown links and backticked support paths under `references/`, `scripts/`, and `schemas/`. Script syntax and unit tests still need to be run separately where applicable.

## Evaluation gate

Choose the smallest tier that matches the risk, and record the tier and a one-line reason in the architecture decision before drafting. A candidate is not deliverable until its tier's evidence is recorded in `templates/delivery-note.md`.

| Tier | When | Required evidence |
|---|---|---|
| **A (default)** | Personal, read-only, no bundled scripts, judgment/format output | Three validators pass; exact description; one should-trigger and one near-miss probe, executed and recorded per [Trigger check](#trigger-check); one smoke case with a named criterion, or `not_run` plus a reason |
| **B** | Bundled scripts, side effects, or deterministic output | A, plus executed script/behavior cases whose expected result was stated before the run |
| **C** | High-risk, production, contested routing, or publish/delete/message | B, plus a no-Skill (new Skill) or previous-version baseline on the same cases, and a rollback trigger |

Escalate to C on any of: an irreversible or external side effect; overlap with an installed Skill or an observed misroute; output that feeds another Skill or automation; a real-use failure or Evolution record; replacement of a workflow the user depends on; the user calls it production. De-escalate only for personal, reversible, `experimental`-labelled Skills, and never below B when bundled scripts are present.

Disclosure rule: every check that was not run is written as `not_run` with a reason; never report an unrun check as passed. A Tier A note should fit one short review pass; if it needs more than three behavior cases, that belongs in an Evolution regression suite, not in the creation gate.

Evaluate separately:
- trigger precision with positive, negative, and boundary prompts
- representative behavior for each major workflow
- security, permissions, and untrusted-input handling
- error handling and output quality

Report the exact candidate hash, test-set version, results, failures, evidence class, and limitations. Distinguish static checks, fixtures, human review, and live Agent tests. A passing static check is not proof of runtime behavior.

## Trigger check

A description asserts how the host will route; only a run shows whether it does. Pick the strongest layer the host allows and record which layer you used.

| Layer | What it shows | How |
|---|---|---|
| static | the description exists, states the mission, and names the exclusions | `validate_skill.py` |
| recorded | a fresh-context agent loaded this Skill for a should-trigger prompt and did not load it for a near-miss | `scripts/trigger_probe.py run` then `check` |
| unavailable | nothing ran | `not_run` plus the reason |

Write the probes in the user's own words. A probe that names this Skill, quotes its files, or continues the drafting conversation proves nothing, and `scripts/trigger_probe.py check` rejects those.

```bash
python scripts/trigger_probe.py init --skill <name> --out <staging>/trigger-probes.json
python scripts/trigger_probe.py run --cases <staging>/trigger-probes.json \
  --catalog candidate --skill-path <candidate> --out <staging>/trigger-observations.json
python scripts/trigger_probe.py check --cases <staging>/trigger-probes.json \
  --observations <staging>/trigger-observations.json --strict
```

- `--catalog candidate` runs the draft inside a catalog that contains only it, so a near-miss expecting no Skill is meaningful before approval.
- `--catalog real` runs the installed catalog. Use it for boundary probes that expect another Skill, and re-run after installation to confirm the delivered copy still routes.
- `--runs 3` reports a trigger rate instead of a single sample; a single sample is a signal, not a measurement.
- Exit code 3 from `run` means no supported headless host was found. Record that as `not_run` with the reason; do not describe the probes as checked.
- `check --strict` fails on a mismatch as well as on missing or unusable evidence. Paste the table it prints into the delivery note.

Without a headless host, observations may be recorded by hand with `evidence_class` `human_review` or `self_assessment` and `context` `same_session`; those are reported as weaker evidence and never satisfy a live check.

## Completeness and dead-file review

Compare the actual candidate tree with the architecture decision's file plan. For every file, confirm a concrete purpose, consumer/loader/invocation path, and validation result. Flag orphaned references, uninvoked scripts, unused schemas, unreferenced assets, duplicate rules, generated files with no consumer, and tests that are not part of any test command. Remove only with an explicit candidate revision and re-run the affected checks.

The candidate must be staged outside the final installation destination and outside this Skill's own package. Before approval, verify that the final destination has not been created or modified by the creation workflow. Approval must bind the exact candidate content manifest/hash and destination. After approval, publish only to an absent destination and verify the delivered manifest.
