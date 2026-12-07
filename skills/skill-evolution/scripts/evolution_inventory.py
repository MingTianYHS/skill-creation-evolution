#!/usr/bin/env python3
"""Inventory every regular file in a Skill tree without executing its contents."""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path, PurePosixPath

from common import is_runtime_data_path, sha256_file, utc_now, write_json, iter_skill_files
from git_ops import GitError, discover_repo


SENSITIVE_DIRS = {"secrets", "credentials", ".ssh"}
SENSITIVE_NAMES = {
    ".env", "id_rsa", "id_ed25519", "known_hosts", "authorized_keys",
    "credentials.json", "secrets.json",
}
SENSITIVE_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".token")


def _protection_reason(relative: str):
    parts = PurePosixPath(relative).parts
    if is_runtime_data_path(relative):
        return "runtime_or_local_state"
    if any(part.casefold() in SENSITIVE_DIRS for part in parts):
        return "sensitive_directory"
    name = parts[-1].casefold() if parts else ""
    if name in SENSITIVE_NAMES or name.endswith(SENSITIVE_SUFFIXES):
        return "credential_like_file"
    if name.startswith(".env.") and name != ".env.example":
        return "environment_secret_file"
    return None


def _git_state(repository: Path, repository_relative: str) -> str:
    git_path = PurePosixPath(repository_relative).as_posix()
    tracked = subprocess.run(
        ["git", "-C", str(repository), "ls-files", "--error-unmatch", "--", git_path],
        text=True, capture_output=True, timeout=15, shell=False,
    )
    if tracked.returncode == 0:
        return "tracked"
    if tracked.returncode != 1:
        raise GitError(f"Unable to inspect Git tracking state for {git_path}: {tracked.stderr.strip()}")
    ignored = subprocess.run(
        ["git", "-C", str(repository), "check-ignore", "--no-index", "-q", "--", git_path],
        text=True, capture_output=True, timeout=15, shell=False,
    )
    if ignored.returncode == 0:
        return "ignored"
    if ignored.returncode == 1:
        return "untracked"
    raise GitError(f"Unable to inspect Git ignore state for {git_path}: {ignored.stderr.strip()}")


def inventory_skill(root, *, repository=None, skill_path="."):
    """Inventory hidden/custom/unknown-extension and binary files as well as ordinary text files.

    Contents are never executed. Binary and unsupported-encoding files are represented by
    size, mode and SHA-256 only. The function does not modify the source tree.
    """
    raw_root = Path(root).expanduser()
    if raw_root.is_symlink() or not raw_root.is_dir():
        raise ValueError(f"Skill inventory root must be a real directory: {raw_root}")
    skill_root = raw_root.resolve()
    repo_root = None
    prefix = ""
    if repository is not None:
        repo_root = Path(repository).expanduser().resolve(strict=True)
        info = discover_repo(repo_root)
        if info.root != repo_root:
            raise ValueError("--repo must be the Git repository root")
        if skill_path not in ("", "."):
            relative = PurePosixPath(str(skill_path).replace("\\", "/"))
            if relative.is_absolute() or any(part in {"", ".", "..", ".git"} for part in relative.parts):
                raise ValueError("--skill-path must be a safe repository-relative path")
            prefix = relative.as_posix()
            expected = repo_root.joinpath(*relative.parts).resolve()
            if expected != skill_root:
                raise ValueError("--skill-path does not resolve to the supplied Skill directory")
    else:
        try:
            info = discover_repo(skill_root)
            repo_root = info.root
            relative = skill_root.relative_to(repo_root)
            prefix = "." if not relative.parts else relative.as_posix()
        except GitError:
            repo_root = None

    files = []
    for item in iter_skill_files(skill_root, exclude_runtime_data=False):
        relative = item.relative_to(skill_root).as_posix()
        protection = _protection_reason(relative)
        git_path = relative if prefix in ("", ".") else f"{prefix}/{relative}"
        git_state = _git_state(repo_root, git_path) if repo_root else "not_checked"
        size = item.stat().st_size
        with item.open("rb") as stream:
            sample = stream.read(8192)
        text_like = b"\x00" not in sample
        if text_like:
            try:
                sample.decode("utf-8")
            except UnicodeDecodeError:
                text_like = False
        files.append({
            "path": relative,
            "size": size,
            "sha256": sha256_file(item),
            "content_kind": "text" if text_like else "binary",
            "git_status": git_state,
            "diagnosis": "protected" if protection else None,
            "protection_reason": protection,
        })
    files.sort(key=lambda entry: entry["path"].casefold())
    counts = {}
    for entry in files:
        status = entry["git_status"]
        counts[status] = counts.get(status, 0) + 1
    protected = [entry["path"] for entry in files if entry["diagnosis"] == "protected"]
    return {
        "schema_version": "1.0",
        "generated_at": utc_now(),
        "skill_root": str(skill_root),
        "repository_root": str(repo_root) if repo_root else None,
        "skill_path": prefix or None,
        "summary": {
            "file_count": len(files),
            "text_files": sum(x["content_kind"] == "text" for x in files),
            "binary_files": sum(x["content_kind"] == "binary" for x in files),
            "git_status_counts": counts,
            "protected_count": len(protected),
        },
        "protected_paths": protected,
        "files": files,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skill", required=True, help="Skill root directory")
    parser.add_argument("--repo", help="Optional Git repository root")
    parser.add_argument("--skill-path", default=".", help="Skill path relative to --repo")
    parser.add_argument("--output", help="Optional JSON output path outside the Skill source tree")
    args = parser.parse_args(argv)
    result = inventory_skill(args.skill, repository=args.repo, skill_path=args.skill_path)
    if args.output:
        output = Path(args.output).expanduser().resolve()
        root = Path(args.skill).expanduser().resolve()
        try:
            output.relative_to(root)
        except ValueError:
            pass
        else:
            parser.error("--output must be outside the Skill source tree")
        write_json(output, result)
        print(json.dumps({"output": str(output), "summary": result["summary"]}, ensure_ascii=False, indent=2))
    else:
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
