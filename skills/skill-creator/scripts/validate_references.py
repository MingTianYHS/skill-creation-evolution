#!/usr/bin/env python3
"""Validate local Markdown links and backticked support paths; never executes Skill content."""
import argparse
import re
from pathlib import Path
from urllib.parse import unquote

LINK_RE = re.compile(r'!?\[[^\]]*\]\(([^)]+)\)|<((?:\.\.?/)[^>]+)>')
CODE_RE = re.compile(r'`([^`\n]+)`')
FENCE_PREFIX = "```"
SUPPORT_PREFIXES = ("references/", "scripts/", "schemas/", "templates/", "assets/")
INVALID_CODE_CHARS = set("<>*{}[]()|`$")


def _resolve_relative(base, root, target):
    resolved = (base / target).resolve()
    try:
        resolved.relative_to(root)
    except ValueError:
        return None
    return resolved


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skill", required=True, help="Skill directory containing SKILL.md")
    args = ap.parse_args()
    root = Path(args.skill).resolve()
    if not root.is_dir():
        ap.error("skill directory does not exist")

    errors = []
    markdown_checked = 0
    support_checked = 0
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
            markdown_checked += 1
            resolved = _resolve_relative(md.parent, root, target)
            if resolved is None:
                errors.append(f"{md.relative_to(root)}: link escapes Skill root: {target}")
                continue
            if not resolved.exists():
                errors.append(f"{md.relative_to(root)}: missing reference: {target}")

        in_fence = False
        for line in text.splitlines():
            if line.strip().startswith(FENCE_PREFIX):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            for match in CODE_RE.finditer(line):
                target = match.group(1).strip()
                if not target.startswith(SUPPORT_PREFIXES):
                    continue
                target = target.split("#", 1)[0].rstrip(".,;:")
                if not target or "\\" in target or " " in target:
                    continue
                if target.endswith("/"):
                    # A bare directory mention states a layout convention; the
                    # files inside it are validated wherever they are referenced.
                    continue
                if any(char in INVALID_CODE_CHARS for char in target):
                    continue
                if target.startswith(("/", "~")) or "://" in target:
                    continue
                support_checked += 1
                resolved = _resolve_relative(root, root, target)
                if resolved is None:
                    errors.append(f"{md.relative_to(root)}: support path escapes Skill root: {target}")
                    continue
                if not resolved.exists():
                    errors.append(f"{md.relative_to(root)}: missing support path: {target}")

    print(f"Checked {markdown_checked} local Markdown references and {support_checked} backticked support paths.")
    if errors:
        print("\n".join(f"ERROR: {error}" for error in errors))
        raise SystemExit(1)
    print("Reference validation passed.")


if __name__ == "__main__":
    main()
