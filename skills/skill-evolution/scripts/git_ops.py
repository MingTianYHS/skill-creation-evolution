#!/usr/bin/env python3
"""Shared, fail-closed Git operations for Skill Factory lifecycle tooling."""
from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from shutil import which
from typing import Sequence


class GitError(RuntimeError):
    """A Git command or repository invariant failed."""


@dataclass(frozen=True)
class GitResult:
    command: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str


@dataclass(frozen=True)
class GitRepoInfo:
    root: Path
    git_dir: Path
    worktree: Path
    common_git_dir: Path | None = None


@dataclass(frozen=True)
class GitStatus:
    branch: str
    head: str
    dirty: bool
    staged: bool
    untracked: bool
    tracked_dirty: bool
    upstream: str | None
    ahead: int
    behind: int


def _git_executable() -> str:
    executable = which("git")
    if not executable:
        raise GitError("Git executable was not found; install Git and ensure it is on PATH")
    return executable


def run_git(repo: Path, args: Sequence[str], *, timeout: int = 60) -> GitResult:
    """Run Git without a shell and with a bounded execution time."""
    root = Path(repo).expanduser().resolve()
    if not root.is_dir():
        raise GitError(f"Repository path is not a directory: {root}")
    if timeout <= 0:
        raise ValueError("timeout must be positive")
    command = (_git_executable(), "-C", str(root), *map(str, args))
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    # Prevent ambient repository/index overrides from redirecting commands.
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX"):
        env.pop(key, None)
    try:
        completed = subprocess.run(
            command, cwd=root, text=True, capture_output=True,
            timeout=timeout, env=env, shell=False
        )
    except subprocess.TimeoutExpired as exc:
        raise GitError(f"Git command timed out after {timeout}s: git {' '.join(args)}") from exc
    except OSError as exc:
        raise GitError(f"Unable to execute Git: {exc}") from exc
    result = GitResult(tuple(command[3:]), completed.returncode,
                       completed.stdout, completed.stderr)
    if completed.returncode:
        detail = (completed.stderr or completed.stdout).strip()[-4000:]
        raise GitError(
            f"Git command failed ({completed.returncode}): git {' '.join(args)}\n{detail}"
        )
    return result


def discover_repo(path: Path) -> GitRepoInfo:
    target = Path(path).expanduser().resolve()
    if not target.exists():
        raise GitError(f"Path does not exist: {target}")
    cwd = target if target.is_dir() else target.parent
    root = Path(run_git(cwd, ["rev-parse", "--show-toplevel"]).stdout.strip()).resolve()
    git_dir = Path(run_git(root, ["rev-parse", "--absolute-git-dir"]).stdout.strip()).resolve()
    common_raw = Path(run_git(root, ["rev-parse", "--git-common-dir"]).stdout.strip())
    common_git_dir = (root / common_raw).resolve() if not common_raw.is_absolute() else common_raw.resolve()
    return GitRepoInfo(root=root, git_dir=git_dir, worktree=root, common_git_dir=common_git_dir)


def same_repository(first: Path, second: Path) -> bool:
    """Return whether paths belong to the same Git common directory (including Worktrees)."""
    try:
        a = discover_repo(first)
        b = discover_repo(second)
        return a.common_git_dir == b.common_git_dir
    except GitError:
        return False


def get_status(repo: Path) -> GitStatus:
    branch = run_git(repo, ["branch", "--show-current"]).stdout.strip() or "(detached)"
    head = run_git(repo, ["rev-parse", "HEAD"]).stdout.strip()
    porcelain = run_git(repo, ["status", "--porcelain=v1", "--untracked-files=all"]).stdout
    lines = porcelain.splitlines()
    staged = any(line[0] not in " ?" for line in lines)
    untracked = any(line.startswith("??") for line in lines)
    tracked_dirty = any(line.startswith("??") is False for line in lines)
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX"):
        env.pop(key, None)
    try:
        upstream_result = subprocess.run(
            [_git_executable(), "-C", str(Path(repo).resolve()), "rev-parse",
             "--abbrev-ref", "--symbolic-full-name", "@{upstream}"],
            text=True, capture_output=True, timeout=15, shell=False, env=env
        )
        upstream = upstream_result.stdout.strip() if upstream_result.returncode == 0 else None
    except subprocess.TimeoutExpired as exc:
        raise GitError("Timed out while reading the repository upstream") from exc
    ahead = behind = 0
    if upstream:
        counts = run_git(repo, ["rev-list", "--left-right", "--count",
                                f"HEAD...{upstream}"]).stdout.split()
        if len(counts) == 2:
            ahead, behind = map(int, counts)
    return GitStatus(branch, head, bool(lines), staged, untracked,
                     tracked_dirty, upstream, ahead, behind)


def require_clean(repo: Path, *, allow_untracked: bool = False) -> None:
    status = get_status(repo)
    if status.staged or status.tracked_dirty or (status.untracked and not allow_untracked):
        raise GitError("Working tree has changes; commit, stash, or review them before this operation")


def resolve_managed_path(repo: Path, target: Path, *, allow_repo_root: bool = False) -> str:
    root = Path(repo).expanduser().resolve()
    candidate = Path(target).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve(strict=False)
    try:
        relative = resolved.relative_to(root)
    except ValueError as exc:
        raise GitError(f"Managed path is outside repository: {target}") from exc
    if not relative.parts:
        if allow_repo_root:
            return "."
        raise GitError(f"Unsafe managed path: {target}")
    if any(part in (".git", "..") for part in relative.parts):
        raise GitError(f"Unsafe managed path: {target}")
    probe = candidate
    while probe != root and root in probe.parents:
        if probe.exists() and probe.is_symlink():
            raise GitError(f"Managed path contains a symlink: {probe}")
        probe = probe.parent
    return relative.as_posix()


def create_branch(repo: Path, branch: str, base: str = "HEAD") -> None:
    if not branch or branch.startswith("-"):
        raise GitError("Invalid branch name")
    run_git(repo, ["check-ref-format", "--branch", branch])
    run_git(repo, ["switch", "-c", branch, base])


def create_worktree(repo: Path, path: Path, branch: str, base: str = "HEAD") -> None:
    destination = Path(path).expanduser().resolve()
    if destination.exists():
        raise GitError(f"Worktree destination already exists: {destination}")
    if not branch or branch.startswith("-"):
        raise GitError("Invalid worktree branch name")
    run_git(repo, ["check-ref-format", "--branch", branch])
    destination.parent.mkdir(parents=True, exist_ok=True)
    run_git(repo, ["worktree", "add", "-b", branch, str(destination), base])


def reject_ignored_paths(repo: Path, paths: Sequence[str]) -> None:
    """Reject candidate files excluded by Git ignore rules; never force-add secrets."""
    import subprocess
    executable = _git_executable()
    root = Path(repo).expanduser().resolve()
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
                "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX"):
        env.pop(key, None)
    for path in paths:
        safe = resolve_managed_path(root, Path(path), allow_repo_root=False)
        try:
            tracked = subprocess.run(
                [executable, "-C", str(root), "ls-files", "--error-unmatch", "--", safe],
                cwd=root, text=True, capture_output=True, timeout=15, shell=False, env=env,
            )
        except subprocess.TimeoutExpired as exc:
            raise GitError(f"Timed out checking Git tracking state for {safe}") from exc
        if tracked.returncode == 0:
            # Existing tracked files remain publishable even if a later ignore rule matches them.
            continue
        if tracked.returncode != 1:
            raise GitError(f"Unable to evaluate Git tracking state for {safe}: {tracked.stderr.strip()}")
        try:
            result = subprocess.run(
                [executable, "-C", str(root), "check-ignore", "--no-index", "-q", "--", safe],
                cwd=root, text=True, capture_output=True, timeout=15, shell=False, env=env,
            )
        except subprocess.TimeoutExpired as exc:
            raise GitError(f"Timed out checking Git ignore rules for {safe}") from exc
        if result.returncode == 0:
            raise GitError(f"Candidate contains a Git-ignored file; refusing to force-add it: {safe}")
        if result.returncode != 1:
            raise GitError(f"Unable to evaluate Git ignore rules for {safe}: {result.stderr.strip()}")


def stage_paths(repo: Path, paths: Sequence[str], *, allow_repo_root: bool = False) -> None:
    if not paths:
        raise GitError("At least one explicit path is required for staging")
    safe = [resolve_managed_path(repo, Path(path), allow_repo_root=allow_repo_root) for path in paths]
    run_git(repo, ["add", "-A", "--", *safe])


def create_commit(repo: Path, message: str) -> str:
    if not message.strip():
        raise GitError("Commit message must not be empty")
    run_git(repo, ["commit", "-m", message])
    return run_git(repo, ["rev-parse", "HEAD"]).stdout.strip()


def merge_ff(repo: Path, branch: str) -> str:
    require_clean(repo)
    run_git(repo, ["merge", "--ff-only", branch])
    return run_git(repo, ["rev-parse", "HEAD"]).stdout.strip()


def revert_commit(repo: Path, commit: str, message: str | None = None) -> str:
    try:
        if message:
            run_git(repo, ["revert", "--no-commit", commit])
            run_git(repo, ["commit", "-m", message])
        else:
            run_git(repo, ["revert", "--no-edit", commit])
    except GitError:
        # Do not leave the user's repository stuck in a half-completed revert.
        try:
            run_git(repo, ["revert", "--abort"])
        except GitError:
            pass
        raise
    return run_git(repo, ["rev-parse", "HEAD"]).stdout.strip()
