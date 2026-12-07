#!/usr/bin/env python3
"""Validate local Markdown links within a Skill directory; never executes Skill content."""
import argparse
import re
from pathlib import Path
from urllib.parse import unquote

LINK_RE = re.compile(r'!?\[[^\]]*\]\(([^)]+)\)|<((?:\.\.?/)[^>]+)>')

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skill", required=True, help="Skill directory containing SKILL.md")
    args = ap.parse_args()
    root = Path(args.skill).resolve()
    if not root.is_dir():
        ap.error("skill directory does not exist")
    errors, checked = [], 0
    for md in root.rglob("*.md"):
        relative_parts = md.relative_to(root).parts
        if "workspace" in relative_parts or ".git" in relative_parts or any(part.startswith(".") for part in relative_parts):
            continue
        text = md.read_text(encoding="utf-8", errors="replace")
        for match in LINK_RE.finditer(text):
            target = (match.group(1) or match.group(2) or "").strip()
            target = target.split("#", 1)[0].split("?", 1)[0]
            if not target or target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            target = unquote(target)
            checked += 1
            resolved = (md.parent / target).resolve()
            try:
                resolved.relative_to(root)
            except ValueError:
                errors.append(f"{md.relative_to(root)}: link escapes Skill root: {target}")
                continue
            if not resolved.exists():
                errors.append(f"{md.relative_to(root)}: missing reference: {target}")
    print(f"Checked {checked} local Markdown references.")
    if errors:
        print("\\n".join(f"ERROR: {e}" for e in errors))
        raise SystemExit(1)
    print("Reference validation passed.")

if __name__ == "__main__":
    main()
