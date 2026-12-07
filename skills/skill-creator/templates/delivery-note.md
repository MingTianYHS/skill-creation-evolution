# Delivery note — <skill-name>

- Installed at: <path, or "not installed — staging only">
- Exact description: <verbatim frontmatter description>
- Gate tier: <A | B | C> — <one-line reason>

## Validators

- `validate_skill.py`: <result>
- `validate_structure.py --distributable`: <result>
- `validate_references.py`: <result>

## Trigger check

- Should trigger: <1–3 realistic prompts>
- Near miss (should not trigger): <1 realistic prompt that shares keywords but needs another skill or no skill>
- Live activation checked: <yes/no — if no, write not_run and why>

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
