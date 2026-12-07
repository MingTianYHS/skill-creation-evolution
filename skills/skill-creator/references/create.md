# Create a new Skill

1. **Capture the need.** Record the user's goal, intended users, task context, expected outcome, repeat frequency, positive and negative triggers, inputs, outputs, quality criteria, constraints, permissions, data sensitivity, and failure cost.
2. **Clarify only blockers.** Ask one focused question when a missing fact prevents a sound architecture or safety decision. Record assumptions for non-blocking gaps.
3. **Validate reusability.** Separate stable repeatable steps from incidental details. If no reusable pattern exists, recommend not creating a Skill.
4. **Define the mission boundary.** State purpose, in-scope tasks, exclusions, ownership, and expected maintenance lifecycle. This becomes the preservation boundary for future Evolution.
5. **Complete the architecture decision before drafting.** Follow architecture-decision.md and the shared skill-architecture-standard.md. Decide trigger boundaries, cohesion, one-vs-many Skills, Prompt/reference/script/tool allocation, dependencies, and environment.
6. **Design the package.** Specify the complete directory tree and every planned file before writing. For each file, record its path, distinct purpose, actual consumer/loader/invocation path, and validation method. Do not add a file solely to populate a conventional directory.
7. **Define verification before implementation.** Create positive, negative, boundary, and representative behavior cases. Separate L1 static, L2 deterministic, L3 Agent-behavior, and L4 live-host evidence.
8. **Create an isolated candidate.** Write the draft to a new, unique staging directory outside both this Skill's package and the final Skill destination — for example `<os temp>/skill-candidates/<name>-<id>/` or a path the user chooses. Do not create, populate, or modify the final Skill destination before approval. Never overwrite an existing candidate or existing Skill; stop and choose a new ID/path with the user's agreement.
9. **Draft the minimum useful package.** Write a focused SKILL.md; add only necessary references, scripts, schemas, tests/evals, and assets. Keep semantic judgment in instructions and deterministic operations in tested scripts.
10. **Validate the result.** Check metadata, structure, local references, actual schema consumers, script syntax/tests, trigger selection, representative behavior, and safety assumptions as applicable.
11. **Review and deliver.** Present the architecture rationale, planned-vs-actual tree, file purpose/consumer/validation table, candidate diff, exact candidate hash, evidence classes, failures, risks, limitations, dependencies, destination, and rollback plan. Wait for explicit approval of that exact candidate hash and destination before any write to the final destination.
12. **Verify delivery.** After approval, publish without overwriting existing user data, verify every delivered file and its hash against the approved candidate manifest, and report only evidence actually observed.

Never use this workflow to modify the source Skill used as a reference. For ongoing maintenance of an existing Skill, route to Skill Evolution.
