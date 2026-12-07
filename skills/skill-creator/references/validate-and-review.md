# Validate and review a new Skill

Run the bundled validators against the candidate:

```bash
python scripts/validate_skill.py --skill <candidate>
python scripts/validate_structure.py --skill <candidate> --distributable
python scripts/validate_references.py --skill <candidate>
```

Reference validation covers Markdown links and backticked support paths under `references/`, `scripts/`, and `schemas/`. Script syntax and unit tests still need to be run separately where applicable.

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