# Trigger evidence

`routing-cases.json` holds the routing probes for this repository's two meta-Skills. `trigger-observations.json` holds the last recorded host run of those probes. The pair is what turns "the descriptions look right" into a checked claim.

## What the cases cover

| Intent | Count | What it checks |
|---|---|---|
| `create` | 4 | a new reusable Skill request reaches `skill-creator` |
| `evolve` | 3 | changing an existing Skill reaches `skill-evolution` |
| `other` | 3 | ordinary requests reach the Skill that owns them, not a meta-Skill |
| `boundary` | 2 | a named existing Skill still routes to maintenance; a new mission stays with creation |

Every case carries a `prompt`, the `expected_skill` the host should load, and a `rationale`. A probe that names the Skill it expects never counts: `check` rejects it, because activation would be explained by the name, not by the description.

## Running the probes

```bash
python skills/skill-creator/scripts/trigger_probe.py run \
  --cases evals/routing-cases.json --catalog real --runs 2 \
  --out evals/trigger-observations.json
python skills/skill-creator/scripts/trigger_probe.py check \
  --cases evals/routing-cases.json --observations evals/trigger-observations.json --strict
```

`run` needs a DSH install: `dsh` on `PATH`, or `DSH_NODE_EXECUTABLE` + `DSH_INSTALL_DIR` inside a DSH session. It starts one headless one-shot per probe with a scratch `DSH_HOME`, the installed catalog as `DSH_AGENTS_HOME`, telemetry disabled, and an empty working directory, then kills the child as soon as the turn settles.

Cost is one model call per probe: roughly 6-10 s for a probe that loads a Skill, up to ~40 s for one that must finish its answer first. Twelve cases at `--runs 2` take about five minutes.

## Reading the evidence

- `observed_skill` is the Skill the host actually loaded, or `none`.
- `evidence` is the trace: `skill:<name>` for a load, `no-skill-call:tools=…` for a completed turn that loaded nothing.
- `evidence_class: live_runtime` and `context: fresh` mean the observation came from a new process with no conversation history. `check` rejects a `live_runtime` claim without both.
- `host.expected_skill_sha256` pins the `SKILL.md` of every Skill the probes expect, so the record names the descriptions that were in force. Re-run after installing a changed copy, or the evidence describes something else.
- `prompt_set.sha256` binds the record to `routing-cases.json`; editing a prompt without re-running makes `check` fail.

A mismatch is a finding, not a formatting problem: either the description needs fixing or the case is wrong. `check` reports mismatches and only fails on them with `--strict`; CI runs `check` without `--strict` because it cannot re-run a probe, but it does fail on missing, stale, or unusable evidence.

Each probe gets one of three results:

- `pass` — every run loaded the expected Skill.
- `flaky` — some runs matched and some did not, so the route is not verified yet; collect more runs before relying on it.
- `mismatch` — no run loaded the expected Skill.

## Limits

- One host and one model. A different provider or model can route differently.
- Two runs is a signal, not a measurement. Flaky probes need more runs before a conclusion.
- The probes measure activation, not output quality. Behavior cases belong in the delivery note's `Cases` table.
- `--catalog real` reads the installed copy under `~/.agents`, not this checkout. Install from the repository before recording evidence.
