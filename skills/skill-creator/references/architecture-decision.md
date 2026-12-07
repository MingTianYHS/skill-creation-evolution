# Creator architecture decision

Apply the shared standard in `references/skill-architecture-standard.md`. This reference turns it into a concrete design decision, not a checklist to complete after implementation.

## Decision sequence

### 1. Validate the need and mission
- Identify the repeatable user task, intended users, desired outcome, frequency, and stable domain rules.
- Separate the durable task pattern from one-off context, user preferences, and incidental examples.
- State explicit inclusions, exclusions, assumptions, and failure cost.
- If the task is not repeatable or a Skill would add more overhead than value, recommend not creating one.

### 2. Design activation boundaries
- Write a concise metadata description that names the task family and distinctive activation conditions.
- Create positive, negative, and boundary prompts before drafting the main instructions.
- Check overlap with existing Skills and host-native capabilities.
- Define routing for ambiguous or overlapping requests. Do not depend on a single keyword or hidden phrase.

### 3. Choose one Skill or several
Assess domain cohesion, workflow coupling, shared context, trigger overlap, ownership, permissions, release lifecycle, and independent installation needs.

Prefer one Skill with modular workflows when intent, context, owner, permission model, and lifecycle are cohesive. Split only when boundaries materially differ (for example, separate activation intent, owners, risk/permission boundaries, or independent release cadence). A bundle is a distribution convenience, not a reason to invent a third Skill.

### 4. Allocate work to the right layer

| Concern | Put it in | Decision rule |
|---|---|---|
| Intent, ambiguity, planning, semantic judgment, explanation | `SKILL.md` or workflow reference | Requires context-sensitive reasoning |
| Essential mission, triggers, critical decisions, safety boundaries | `SKILL.md` | Needed on almost every activation |
| Detailed rules, examples, specialist procedures | `references/` | Needed only for a subset of tasks; load progressively |
| Parsing, hashing, validation, deterministic transforms | `scripts/` | Same inputs should produce predictable outputs |
| External side effects and APIs | Explicit tool/connector | Permissions and effects must be visible and bounded |
| Record contracts | `schemas/` | Machine-readable validation or interchange is needed |
| Quality evidence | `tests/` or `evals/` | Script tests and Agent behavior tests are distinct |

Do not write a script to imitate semantic judgment with brittle heuristics. Do not put a long reference manual in `SKILL.md`. Do not add a dependency when a small, tested standard-library implementation is sufficient.

### 5. Design the package
- Keep `SKILL.md` concise and executable as an entry point.
- Add only references that have a distinct purpose and explicit loading conditions.
- Add scripts only for deterministic operations; specify inputs, outputs, error behavior, side effects, and tests.
- Keep every required runtime file inside the Skill directory. Do not assume sibling packages or repository-root files exist after standalone installation.
- Record OS, runtime, dependency, path, shell, permission, and host assumptions.

### 6. Define evidence before implementation
Plan:
- **L1 Static:** metadata, structure, local links, schemas, syntax.
- **L2 Deterministic:** unit/integration tests for scripts and validators.
- **L3 Agent behavior:** positive/negative/boundary routing and representative task behavior.
- **L4 Live host:** installation, discovery, activation, permissions, and end-to-end execution in the actual Agent.

State what each test proves. Static checks do not prove Agent behavior; fixture tests do not prove live DSH compatibility.

## Required decision record

Record:
- need, users, mission, triggers, exclusions, and assumptions;
- alternatives (no Skill / one Skill / multiple Skills) and rationale;
- selected directory tree and responsibilities;
- Prompt / reference / script / tool allocation;
- reference loading map;
- permissions, dependencies, environment, and failure handling;
- positive, negative, boundary, and behavior test plan;
- known limitations and unverified runtime assumptions.

Use the shared vocabulary in `references/skill-architecture-standard.md`. Do not silently skip a decision because the answer appears obvious; mark it as not applicable with a reason.


## File-purpose and candidate isolation gate

Before implementation, every planned file must have all four fields in the architecture decision record: relative path, distinct purpose, actual consumer/loader/invocation path, and validation method. A file is not justified merely because its directory is conventional or a template exists.

Create a schema only when a machine-readable contract is consumed by a real validator, importer, script, or external integration. The named consumer must actually load and validate against that schema. Do not duplicate the same enum/required-field rules in a second hard-coded validator. If no actual consumer exists, do not create the schema or remove it from the proposed package.

All draft files must be written under a new isolated candidate/staging directory, never directly into the final Skill destination. Do not create the destination or write even an initial SKILL.md there before explicit approval of the exact candidate hash and destination. If the target exists, stop; do not merge over or replace its contents.