# Skill Creator source, package, and install

The canonical, self-contained Skill Creator source directory is `skills/skill-creator/`. It includes the entrypoint, references, Handoff schema, and installer. GitHub users can browse or clone that directory without running a build first.

## Direct install from a repository checkout

```bash
python skills/skill-creator/scripts/install_skill_creator.py --source skills/skill-creator
```

The default destination is `~/.agents/skills/skill-creator`; use `--skills-root` to select another Skills root. The installer hashes and validates every source file, rejects symlinks, writes an installed manifest, verifies the copy, and refuses to overwrite an existing installation.

## Optional ZIP distribution

Run from the repository root:

```bash
python scripts/package_skill_creator.py
```

This copies the canonical source unchanged, adds a SHA-256 manifest, and creates `dist/skill-creator/` plus `dist/skill-creator.zip`. The builder does not inject files from other source directories. ZIP is a convenience, not a prerequisite for using the canonical source.

Creator is a finite creation process. Installing it does not install Skill Evolution or create a shared Workspace.
