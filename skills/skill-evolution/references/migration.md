# Migrate records from a legacy installation

Older Skill Feedback Flywheel prototypes stored their records under `workspace/flywheel/`. Skill Evolution stores new records under `workspace/evolution/`.

The migration utility is included with the standalone Skill Evolution package:

```bash
# Preview only; no files are copied
python scripts/migrate_evolution_workspace.py \
  --source "<old-workspace>/flywheel" \
  --destination "<new-workspace>/evolution"

# Copy only after reviewing the preview
python scripts/migrate_evolution_workspace.py \
  --source "<old-workspace>/flywheel" \
  --destination "<new-workspace>/evolution" \
  --apply
```

The utility:
- inventories regular files and computes SHA-256 hashes before copying
- refuses symlinks, overlapping paths, and an existing destination
- copies file bytes without parsing or rewriting JSONL records
- verifies the destination inventory and hashes after copying
- leaves the legacy source untouched and never merges into an existing target

Run this on a backup or a closed/stable workspace. The migration does not merge Factory legacy records from `workspace/feedback/` or `workspace/analysis/`; those stores have separate compatibility and ownership rules. The old package identifier `skill-feedback-flywheel` is retained only to recognize legacy installations; it is not a current Skill name.
