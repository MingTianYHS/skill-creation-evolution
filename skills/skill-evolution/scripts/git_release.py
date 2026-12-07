#!/usr/bin/env python3
"""Git-native release and revert primitives for managed Skills."""
import json
import shutil
import uuid
from pathlib import Path, PurePosixPath

from common import sha256_tree, file_manifest, iter_skill_files, is_runtime_data_path, utc_now, write_json, append_jsonl, has_symlink_component
from git_ops import (
    GitError, discover_repo, get_status, require_clean, resolve_managed_path,
    create_worktree, reject_ignored_paths, stage_paths, run_git, create_commit, merge_ff,
    revert_commit,
)


def _existing_ancestor(path: Path) -> Path:
    current = path
    while not current.exists() and current != current.parent:
        current = current.parent
    if not current.is_dir():
        raise GitError(f"No existing directory ancestor for target: {path}")
    return current


def _repo_type(repo_root: Path, destination: Path, relative: str,
               skill_id: str, scope: str = "") -> str:
    is_repo_root = destination.resolve() == repo_root.resolve()
    parts = PurePosixPath(relative).parts
    if skill_id == "skill-factory" and is_repo_root:
        return "factory_repo"
    if scope == "project":
        if is_repo_root:
            raise GitError("Project Skills must remain parent-managed; nested Skill repositories are prohibited")
        if len(parts) >= 3 and parts[:2] == (".agents", "skills"):
            return "project_parent_repo"
        raise GitError("Project Skill Git releases must target a direct Skill under .agents/skills")
    if scope == "user":
        if is_repo_root:
            return "user_skill_repo"
        raise GitError("User Skills inside a parent repository cannot be initialized or released as nested repositories")
    if is_repo_root:
        return "user_skill_repo"
    if len(parts) >= 3 and parts[:2] == (".agents", "skills"):
        return "project_parent_repo"
    raise GitError(
        "Git target is neither a standalone Skill repository nor a project Skill under .agents/skills"
    )


def approve_candidate(*, repository: Path, destination: Path, allowed_roots,
                      candidate_hash: str, candidate_id: str, skill_id: str,
                      approved_by: str, evaluation: dict, manifest: dict,
                      expected_current_hash: str = "") -> dict:
    if evaluation.get("status") != "passed" or evaluation.get("candidate_hash") != candidate_hash:
        raise GitError("Git release approval requires a passing evaluation for the exact candidate hash")
    repo_root = Path(repository).expanduser().resolve()
    raw_dest = Path(destination).expanduser()
    if has_symlink_component(raw_dest):
        raise GitError("Destination path contains a symlink component")
    dest = raw_dest.resolve()
    allowed_roots = [Path(root).expanduser().resolve() for root in allowed_roots]
    if not any(_is_within(dest, root) for root in allowed_roots):
        raise GitError("Destination is outside all explicitly allowed roots")
    if dest.exists() and not dest.is_dir():
        raise GitError("Existing Git release destination must be a directory")
    info = discover_repo(_existing_ancestor(dest))
    if info.root != repo_root:
        raise GitError(f"Destination resolves to {info.root}, not the requested repository {repo_root}")
    if dest == repo_root:
        relative = "."
    else:
        relative = resolve_managed_path(repo_root, dest)
    source_scope = manifest.get("source_scope") or (manifest.get("source") or {}).get("scope") or ""
    repo_type = _repo_type(repo_root, dest, relative, skill_id, source_scope)
    require_clean(repo_root)
    exclude_runtime_data = bool(manifest.get("exclude_runtime_data", False))
    current_hash = sha256_tree(dest, exclude_runtime_data=exclude_runtime_data) if dest.is_dir() else "absent"
    expected = expected_current_hash or manifest.get("base_hash", "")
    if current_hash != expected:
        raise GitError(
            f"Destination baseline mismatch: candidate expects {expected or '(unspecified)'}, observed {current_hash}"
        )
    status = get_status(repo_root)
    if status.branch == "(detached)":
        raise GitError("Cannot approve a release from a detached HEAD; switch to the intended release branch")
    return {
        "schema_version": "2.1",
        "approval_id": "APR-" + uuid.uuid4().hex[:12],
        "asset_id": manifest.get("asset_id"),
        "skill_id": skill_id,
        "candidate_id": candidate_id,
        "candidate_hash": candidate_hash,
        "candidate_manifest": manifest.get("candidate_manifest"),
        "exclude_runtime_data": exclude_runtime_data,
        "repository_root": str(repo_root),
        "repository_type": repo_type,
        "source_scope": source_scope,
        "allowed_roots": [str(root) for root in allowed_roots],
        "destination": str(dest),
        "target_relative_path": relative,
        "base_commit": status.head,
        "base_branch": status.branch,
        "expected_worktree_state": "clean",
        "expected_current_hash": current_hash,
        "approved_by": approved_by,
        "static_review_accepted": evaluation.get("static_review_accepted", False),
        "review_note": evaluation.get("review_note"),
        "approved_at": utc_now(),
        "status": "approved",
    }


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _copy_candidate_into_worktree(
    source: Path, target: Path, *, repository_root: Path,
    exclude_runtime_data: bool = False,
) -> None:
    if not exclude_runtime_data:
        if target.resolve() == repository_root.resolve():
            for child in list(target.iterdir()):
                if child.name == ".git":
                    continue
                if child.is_symlink():
                    raise GitError(f"Unexpected symlink in release worktree: {child}")
                if child.is_dir():
                    shutil.rmtree(child)
                else:
                    child.unlink()
            for child in source.iterdir():
                if child.name == ".git":
                    continue
                if child.is_symlink():
                    raise GitError(f"Candidate contains a symlink: {child}")
                destination = target / child.name
                if child.is_dir():
                    shutil.copytree(child, destination, ignore=shutil.ignore_patterns(".git"))
                else:
                    shutil.copy2(child, destination)
            return
        if target.exists():
            if target.is_symlink() or not target.is_dir():
                raise GitError(f"Release target is not a real directory: {target}")
            shutil.rmtree(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, target, ignore=shutil.ignore_patterns(".git"))
        return

    # Preserve protected local/runtime data already present in the release Worktree.
    # Replace only files that belong to the approved, non-protected Skill manifest.
    if target.exists() and (target.is_symlink() or not target.is_dir()):
        raise GitError(f"Release target is not a real directory: {target}")
    target.mkdir(parents=True, exist_ok=True)
    for existing in iter_skill_files(target, exclude_runtime_data=True):
        existing.unlink()
    import os
    for current, dirs, _ in os.walk(target, topdown=False, followlinks=False):
        current_path = Path(current)
        for name in dirs:
            child = current_path / name
            relative = child.relative_to(target).as_posix()
            if name == ".git" or is_runtime_data_path(relative) or child.is_symlink():
                continue
            try:
                child.rmdir()
            except OSError:
                pass
    for item in iter_skill_files(source, exclude_runtime_data=True):
        relative = item.relative_to(source)
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, destination)


def publish_candidate(*, repository: Path, candidate_content: Path, approval_path: Path,
                      approval: dict, skill_id: str, candidate_id: str,
                      candidate_hash: str, workspace_root: Path) -> dict:
    repo_root = Path(repository).expanduser().resolve()
    if approval.get("repository_root") != str(repo_root):
        raise GitError("Approval repository does not match the requested repository")
    if approval.get("skill_id") != skill_id or approval.get("candidate_id") != candidate_id:
        raise GitError("Approval Skill/candidate identity does not match the requested release")
    if approval.get("candidate_hash") != candidate_hash:
        raise GitError("Candidate hash differs from the approved hash")
    if approval.get("status") != "approved":
        raise GitError("Approval is not in approved state")
    exclude_runtime_data = bool(approval.get("exclude_runtime_data", False))
    candidate_manifest = file_manifest(candidate_content, exclude_runtime_data=exclude_runtime_data)
    if sha256_tree(candidate_content, exclude_runtime_data=exclude_runtime_data) != candidate_hash:
        raise GitError("Candidate content changed after approval")
    expected_manifest = approval.get("candidate_manifest")
    if expected_manifest is not None and expected_manifest != candidate_manifest:
        raise GitError("Candidate file manifest differs from the approved manifest")
    status = get_status(repo_root)
    if status.branch == "(detached)":
        raise GitError("Cannot promote into a detached HEAD")
    if status.head != approval.get("base_commit") or status.branch != approval.get("base_branch"):
        raise GitError("Repository branch or HEAD changed after approval; re-evaluate and approve again")
    require_clean(repo_root)
    relative = approval.get("target_relative_path")
    if not isinstance(relative, str) or not relative:
        raise GitError("Approval has no valid managed target path")
    resolved_relative = resolve_managed_path(
        repo_root, Path(relative), allow_repo_root=(relative == ".")
    )
    if resolved_relative != relative:
        raise GitError("Approval target path is not in canonical repository-relative form")
    destination = repo_root if relative == "." else repo_root.joinpath(*PurePosixPath(relative).parts)
    if approval.get("destination") != str(destination):
        raise GitError("Approval destination no longer matches its repository-relative target")
    allowed_roots = [Path(x).resolve() for x in approval.get("allowed_roots", [])]
    if not allowed_roots or not any(_is_within(destination, root) for root in allowed_roots):
        raise GitError("Approved destination is outside its recorded allowed roots")
    if _repo_type(repo_root, destination, relative, skill_id, approval.get("source_scope", "")) != approval.get("repository_type"):
        raise GitError("Approval repository ownership classification changed")
    release_id = "REL-" + uuid.uuid4().hex[:12]
    branch = f"sf/release/{skill_id}/{candidate_id}/{release_id.lower()}"
    run_git(repo_root, ["check-ref-format", "--branch", branch])
    worktree_root = Path(workspace_root).expanduser().resolve() / "releases" / "worktrees"
    worktree = worktree_root / release_id
    create_worktree(repo_root, worktree, branch, approval["base_commit"])
    target = worktree if relative == "." else worktree.joinpath(*PurePosixPath(relative).parts)
    try:
        candidate_source = Path(candidate_content).resolve()
        candidate_paths = []
        for item in iter_skill_files(candidate_source, exclude_runtime_data=exclude_runtime_data):
            item_relative = item.relative_to(candidate_source).as_posix()
            candidate_paths.append(item_relative if relative == "." else f"{relative}/{item_relative}")
            parts = PurePosixPath(item_relative).parts
            name = item.name
            if name in {".env", "id_rsa", "id_ed25519", "known_hosts", "authorized_keys", "credentials.json", "secrets.json"}:
                raise GitError(f"Sensitive candidate file is not allowed in a Git release: {item_relative}")
            if name.endswith((".pem", ".key", ".p12", ".pfx", ".token")):
                raise GitError(f"Sensitive candidate file is not allowed in a Git release: {item_relative}")
            if name.startswith(".env.") and name != ".env.example":
                raise GitError(f"Environment secret file is not allowed in a Git release: {item_relative}")
            if any(part in {"secrets", "credentials", ".ssh"} for part in parts):
                raise GitError(f"Sensitive candidate directory is not allowed in a Git release: {item_relative}")
        # Check the baseline ignore rules before candidate replacement can remove
        # or modify the repository's .gitignore files.
        reject_ignored_paths(worktree, candidate_paths)
        _copy_candidate_into_worktree(
            candidate_source, target, repository_root=worktree,
            exclude_runtime_data=exclude_runtime_data,
        )
        reject_ignored_paths(worktree, candidate_paths)
        stage_paths(worktree, [relative], allow_repo_root=(relative == "."))
        staged = run_git(worktree, ["diff", "--cached", "--name-only"]).stdout.splitlines()
        if not staged:
            raise GitError("Candidate produces no Git changes; refusing an empty release")
        if relative != "." and any(not (name == relative or name.startswith(relative.rstrip("/") + "/")) for name in staged):
            raise GitError("Staged diff escaped the approved Skill path")
        commit = create_commit(worktree, f"Release Skill {skill_id} candidate {candidate_id}")
        actual = sha256_tree(target, exclude_runtime_data=exclude_runtime_data)
        published_manifest = file_manifest(target, exclude_runtime_data=exclude_runtime_data)
        if actual != candidate_hash:
            raise GitError("Post-commit target hash differs from the approved candidate hash")
        if expected_manifest is not None and published_manifest != expected_manifest:
            raise GitError("Published Skill file manifest differs from the approved candidate manifest")
        if get_status(repo_root).head != approval["base_commit"]:
            raise GitError("Release branch moved after approval; refusing promotion")
        require_clean(repo_root)
        record_path = Path(workspace_root) / "releases" / f"{release_id}.json"
        record = {
            "schema_version": "2.1", "release_id": release_id, "skill_id": skill_id,
            "candidate_id": candidate_id, "approval_id": approval["approval_id"],
            "repository_root": str(repo_root), "repository_type": approval["repository_type"],
            "target_relative_path": relative, "base_commit": approval["base_commit"],
            "base_branch": approval["base_branch"],
            "release_commit": commit, "release_branch": branch,
            "candidate_hash": candidate_hash,
            "candidate_manifest": candidate_manifest,
            "published_manifest": published_manifest,
            "exclude_runtime_data": exclude_runtime_data,
            "approved_by": approval["approved_by"],
            "released_at": utc_now(), "status": "promoting",
        }
        write_json(record_path, record)
        try:
            merged = merge_ff(repo_root, branch)
            if merged != commit:
                raise GitError("Promoted HEAD does not equal the approved release commit")
            published_target = repo_root if relative == "." else repo_root.joinpath(*PurePosixPath(relative).parts)
            final_manifest = file_manifest(published_target, exclude_runtime_data=exclude_runtime_data)
            final_hash = sha256_tree(published_target, exclude_runtime_data=exclude_runtime_data)
            if final_hash != candidate_hash or (expected_manifest is not None and final_manifest != expected_manifest):
                raise GitError("Promoted destination manifest differs from the exact approved candidate")
            record["published_manifest"] = final_manifest
            record["published_hash"] = final_hash
        except Exception as exc:
            record["status"] = "blocked"
            record["blocked_reason"] = str(exc)
            write_json(record_path, record)
            raise
        record["status"] = "released"
        record["promoted_head"] = merged
        write_json(record_path, record)
        approval["status"] = "consumed"
        approval["consumed_at"] = utc_now()
        write_json(approval_path, approval)
        _update_managed_records(workspace_root, skill_id, candidate_content, candidate_hash,
                                release_id, record, rollback=False)
        write_json(record_path, record)
        try:
            run_git(repo_root, ["worktree", "remove", str(worktree)])
        except GitError:
            record["worktree_cleanup_required"] = str(worktree)
            write_json(record_path, record)
        return record
    except Exception:
        # Keep the registered worktree for diagnosis; never force-remove uncommitted work.
        raise


def rollback_release(*, release_path: Path, workspace_root: Path) -> dict:
    release_path = Path(release_path)
    release = json.loads(release_path.read_text(encoding="utf-8"))
    if release.get("status") != "released":
        raise GitError("Release is not in a rollback-eligible state")
    repo_root = Path(release["repository_root"]).resolve()
    require_clean(repo_root)
    current = get_status(repo_root)
    if current.branch != release.get("base_branch"):
        raise GitError("Switch to the original release branch before rollback")
    commit = release["release_commit"]
    run_git(repo_root, ["merge-base", "--is-ancestor", commit, "HEAD"])
    revert_sha = revert_commit(
        repo_root, commit,
        f"Revert Skill release {release['release_id']}: {release['skill_id']}"
    )
    release["status"] = "rolled_back"
    release["revert_commit"] = revert_sha
    release["rolled_back_at"] = utc_now()
    write_json(release_path, release)
    _update_managed_records(workspace_root, release["skill_id"], None, None,
                            release["release_id"], release, rollback=True)
    return release


def _update_managed_records(workspace_root: Path, skill_id: str, candidate_content,
                            candidate_hash, release_id: str, release: dict, *, rollback: bool):
    workspace = Path(workspace_root)
    manifest_path = workspace / "managed" / skill_id / "manifest.json"
    if manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if rollback:
            manifest["current_version_id"] = release.get("previous_version_id", "baseline")
            manifest["content_hash"] = release.get("previous_managed_hash", manifest.get("content_hash"))
            manifest["current_version_hash"] = manifest["content_hash"]
            manifest["last_rollback_id"] = release_id
        else:
            previous = manifest.get("current_version_id") or "baseline"
            version_id = "rel-" + release_id[4:].lower()
            version_dir = workspace / "managed" / skill_id / "versions" / version_id
            version_content = version_dir / "content"
            version_content.parent.mkdir(parents=True, exist_ok=True)
            if release.get("exclude_runtime_data", False):
                version_content.mkdir(parents=True, exist_ok=False)
                for item in iter_skill_files(candidate_content, exclude_runtime_data=True):
                    relative = item.relative_to(candidate_content)
                    destination = version_content / relative
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item, destination)
            else:
                shutil.copytree(candidate_content, version_content, ignore=shutil.ignore_patterns(".git"))
            write_json(version_dir / "version.json", {
                "schema_version": "2.1", "skill_id": skill_id, "version_id": version_id,
                "parent_version_id": previous, "content_hash": candidate_hash,
                "source_release_id": release_id, "release_commit": release["release_commit"],
                "created_at": utc_now(),
                "files": sorted(p.relative_to(version_content).as_posix()
                                for p in version_content.rglob("*") if p.is_file()),
            })
            release["previous_version_id"] = previous
            release["new_version_id"] = version_id
            release["previous_managed_hash"] = manifest.get("content_hash")
            manifest["current_version_id"] = version_id
            manifest["content_hash"] = candidate_hash
            manifest["current_version_hash"] = candidate_hash
            manifest["last_release_id"] = release_id
        manifest["updated_at"] = utc_now()
        write_json(manifest_path, manifest)
    registry_path = workspace / "registry" / "skills.json"
    if registry_path.is_file():
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
        item = next((x for x in registry.get("skills", []) if x.get("skill_id") == skill_id), None)
        if item:
            if rollback:
                item["status"] = "managed"
                item["current_version_id"] = release.get("previous_version_id")
                item["current_version_hash"] = release.get("previous_managed_hash")
            else:
                item["status"] = "released"
                item["current_version_id"] = release.get("new_version_id")
                item["current_version_hash"] = candidate_hash
            item["updated_at"] = utc_now()
            write_json(registry_path, registry)
    append_jsonl(workspace / "registry" / "events.jsonl", {
        "event_id": "EVT-" + uuid.uuid4().hex[:12], "skill_id": skill_id,
        "event": "rollback" if rollback else "release", "release_id": release_id,
        "commit": release.get("revert_commit") if rollback else release.get("release_commit"),
        "content_hash": release.get("candidate_hash"), "actor": "user", "created_at": utc_now(),
    })
