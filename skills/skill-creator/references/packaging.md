# Skill Creator source and install

The canonical, self-contained Skill Creator source directory is `skills/skill-creator/`. It includes the entrypoint, references, delivery-note template, shared validators, the trigger probe, and the installer. GitHub users can browse or clone that directory without running a build first.

## Direct install from a repository checkout

```bash
python skills/skill-creator/scripts/install_skill_creator.py --source skills/skill-creator
```

The default destination is `~/.agents/skills/skill-creator`; use `--skills-root` to select another Skills root. The installer hashes and validates every source file, rejects symlinks, writes an installed manifest, verifies the copy, and refuses to overwrite an existing installation.

## Packaging scope

This distribution repository provides direct installation from the canonical source only. A ZIP or package builder is not included here. Do not claim a built artifact that was not produced and verified from this source.

Creator is a finite creation process. Installing it does not install Skill Evolution or create a shared Workspace.
