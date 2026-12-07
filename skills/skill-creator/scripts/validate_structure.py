#!/usr/bin/env python3
"""Validate required Skill entry metadata without imposing a fixed support-directory layout."""
import argparse
import os
import re
from pathlib import Path


PROTECTED_DIRS = {
    "workspace", "runtime", "logs", "cache", "tmp", "temp", "__pycache__",
    ".pytest_cache", ".venv", "venv", "secrets", "credentials", ".ssh",
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skill", required=True)
    ap.add_argument("--distributable", action="store_true",
                    help="Apply distributable metadata and symlink checks; supporting directories remain optional")
    args = ap.parse_args()
    raw_root = Path(args.skill).expanduser()
    if raw_root.is_symlink() or not raw_root.is_dir():
        ap.error("skill path must be a real directory")
    root = raw_root.resolve()
    main_file = root / "SKILL.md"
    errors, warnings = [], []
    if not main_file.is_file() or main_file.is_symlink():
        errors.append("Missing top-level SKILL.md")
    else:
        text = main_file.read_text(encoding="utf-8", errors="replace")
        if not text.startswith("---\n") and not text.startswith("---\r\n"):
            errors.append("SKILL.md must begin with YAML frontmatter")
        else:
            parts = text.split("---", 2)
            front = parts[1] if len(parts) > 1 else ""
            for key in ("name:", "description:"):
                if not re.search(rf"(?m)^{re.escape(key)}\s*\S", front):
                    errors.append(f"Frontmatter missing non-empty {key[:-1]}")
            if args.distributable:
                name = re.search(r"(?m)^name:\s*([a-z0-9-]+)\s*$", front)
                if not name:
                    errors.append("Distributable Skill name must be lowercase kebab-case")
                elif name.group(1) != root.name:
                    errors.append("Distributable Skill name must match its directory name")
        if len(text.splitlines()) > 500:
            warnings.append("SKILL.md exceeds 500 lines (review heuristic, not a hard limit)")

    # Inspect all ordinary/custom support paths for symlinks. Git metadata and protected
    # local/runtime state are pruned so structural validation does not walk user data.
    for current, dirs, files in os.walk(root, topdown=True, followlinks=False):
        current_path = Path(current)
        kept_dirs = []
        for name in dirs:
            nested = current_path / name
            if nested.is_symlink():
                errors.append(f"Skill contains a symlink: {nested.relative_to(root)}")
                continue
            if name == ".git" or name.casefold() in PROTECTED_DIRS:
                continue
            kept_dirs.append(name)
        dirs[:] = kept_dirs
        for name in files:
            nested = current_path / name
            if nested.is_symlink():
                errors.append(f"Skill contains a symlink: {nested.relative_to(root)}")

    for warning in warnings:
        print(f"WARNING: {warning}")
    for error in errors:
        print(f"ERROR: {error}")
    if errors:
        raise SystemExit(1)
    print("Structure validation passed.")


if __name__ == "__main__":
    main()
