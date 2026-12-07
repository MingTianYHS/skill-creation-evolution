# Skill Evolution source, package, and install

The canonical, self-contained Skill Evolution source directory is `skills/skill-evolution/`. It includes `SKILL.md`, references, the operator guide, Evolution CLIs, Git/validation support scripts, schemas, and its installer. GitHub users can browse or clone that directory without building a ZIP first.

## Direct install from a repository checkout

```bash
python skills/skill-evolution/scripts/install_skill_evolution.py --source skills/skill-evolution
```

The default destination is `~/.agents/skills/skill-evolution`; use `--skills-root` to select another Skills root. The installer computes and verifies the source inventory, rejects symlinks, writes an installed SHA-256 manifest, verifies the copy, and refuses to overwrite an existing installation.

## Optional ZIP distribution

Run from the repository root:

```bash
python scripts/package_skill_evolution.py
```

Default outputs are `dist/skill-evolution/` and `dist/skill-evolution.zip`. The builder copies the canonical source unchanged, adds a manifest containing each file's SHA-256, and archives it. It does not inject dependencies from the repository root or include Workspace data, credentials, or user feedback records. ZIP is a convenience, not a prerequisite for using the canonical source.

## Included tools

- `scripts/evolution_intake.py`
- `scripts/evolution_triage.py`
- `scripts/evolution_diagnose.py`
- `scripts/evolution_proposal.py`
- `scripts/evolution_candidate.py`

The package includes `USER_GUIDE.md` with the end-to-end operating procedure. It does not include a passive DSH telemetry connector or claim automatic runtime observation.

## Legacy workspace migration

The Skill includes `scripts/migrate_evolution_workspace.py` to copy records from an older installation's `workspace/flywheel/` directory into a new `workspace/evolution/` directory.

Run a dry-run first:

```bash
python scripts/migrate_evolution_workspace.py --source "<old-workspace>/flywheel" --destination "<new-workspace>/evolution"
```

Review the listed files, sizes, and SHA-256 hashes. Then repeat with `--apply`. Migration is copy-only: it preserves JSONL bytes, IDs, timestamps, and evidence references; it does not delete or rewrite the source, merge into an existing destination, or overwrite data. Back up sensitive workspace records before proceeding.
