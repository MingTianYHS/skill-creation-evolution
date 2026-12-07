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
| **A (default)** | Personal, read-only, no bundled scripts, judgment/format output | Three validators pass; exact description; one realistic should-trigger and one near-miss should-not-trigger prompt; one smoke case with a named criterion, or `not_run` plus a reason |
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

Present the complete diff and wait for explicit approval. Never auto-publish.


## Completeness and dead-file review

Compare the actual candidate tree with the architecture decision's file plan. For every file, confirm a concrete purpose, consumer/loader/invocation path, and validation result. Flag orphaned references, uninvoked scripts, unused schemas, unreferenced assets, duplicate rules, generated files with no consumer, and tests that are not part of any test command. Remove only with an explicit candidate revision and re-run the affected checks.

The candidate must be staged outside the final installation destination. Before approval, verify that the final destination has not been created or modified by the creation workflow. Approval must bind the exact candidate content manifest/hash and destination. After approval, publish only to an absent destination and verify the delivered manifest.