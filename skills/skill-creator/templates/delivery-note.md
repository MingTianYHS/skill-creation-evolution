# Delivery note — <skill-name>

- Installed at: <path, or "not installed — staging only">
- Exact description: <verbatim frontmatter description>
- Gate tier: <A | B | C> — <one-line reason>

## Validators

- `validate_skill.py`: <result>
- `validate_structure.py --distributable`: <result>
- `validate_references.py`: <result>

## Trigger check

- Host: <host kind and version, or "none — not_run">
- Probes: <path to trigger-probes.json>
- Observations: <path> — generated <timestamp>

| Probe | Expected | Observed | Evidence class | Result |
|---|---|---|---|---|
| <id> | <skill or none> | <skill, none, or not observed> | live_runtime / human_review / not_run | pass / mismatch / not_run |

Copy the table `scripts/trigger_probe.py check` prints. Any `not_run` row needs its reason under **Not run**.

## Cases

| Criterion | Expected | Observed | Evidence class |
|---|---|---|---|
| <criterion> | <expected> | <observed> | static / fixture / human_review / live_runtime |

## Not run

- <check> — <reason> (or "none")

## Known limitations

- <limitation>

## Feedback route

When this Skill misfires, tell Skill Evolution: what you asked, what it did, and what you wanted.
