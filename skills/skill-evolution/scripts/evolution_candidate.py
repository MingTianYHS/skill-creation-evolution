#!/usr/bin/env python3
"""Git-Worktree candidate, regression evidence, approval, release, and rollback for Flywheel proposals."""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

from common import append_jsonl, file_manifest, has_symlink_component, is_runtime_data_path, is_within, iter_skill_files, parse_frontmatter, safe_component, sensitive_skill_files, sha256_tree, utc_now, write_json
from evolution_inventory import inventory_skill
from git_ops import (
    GitError, create_branch, create_worktree, discover_repo, get_status, require_clean,
    resolve_managed_path, run_git,
)

ROOT = Path(__file__).resolve().parent.parent
WORKSPACE = ROOT / "workspace" / "evolution"


def proposal_file(proposal_id):
    safe_component(proposal_id, "proposal id")
    return WORKSPACE / "proposals" / (proposal_id + ".json")


def candidate_dir(proposal_id):
    safe_component(proposal_id, "proposal id")
    return WORKSPACE / "candidates" / proposal_id


def load_proposal(proposal_id):
    path = proposal_file(proposal_id)
    if has_symlink_component(path) or not path.is_file() or path.is_symlink():
        raise ValueError("Flywheel proposal not found or unsafe")
    return json.loads(path.read_text(encoding="utf-8")), path


def update_proposal(proposal, path, status, actor, note):
    old = proposal.get("status")
    allowed = {
        "draft": {"accepted", "declined"},
        "accepted": {"candidate_created", "closed"},
        "candidate_created": {"evaluated", "closed"},
        "evaluated": {"approved", "closed"},
        "approved": {"released", "closed"},
        "released": {"closed"},
        "declined": {"closed"},
        "closed": set(),
    }
    if status not in allowed.get(old, set()):
        raise ValueError(f"Invalid proposal transition: {old} -> {status}")
    proposal["status"] = status
    proposal.setdefault("history", []).append({
        "status": status, "previous_status": old, "actor": actor,
        "note": note, "at": utc_now(),
    })
    proposal["updated_at"] = utc_now()
    write_json(path, proposal)




def register_source_event(record, event, actor):
    """Keep a small, append-only source registry beside Evolution's lifecycle records."""
    registry_dir = WORKSPACE / "registry"
    registry_path = registry_dir / "skill-sources.json"
    if has_symlink_component(registry_dir) or has_symlink_component(registry_path):
        raise ValueError("Evolution source registry path is unsafe")
    registry_dir.mkdir(parents=True, exist_ok=True)
    if registry_path.exists():
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
    else:
        registry = {"schema_version": "1.0", "sources": []}
    if not isinstance(registry.get("sources"), list):
        raise ValueError("Evolution source registry has an invalid structure")
    repo = str(Path(record["repository_root"]).resolve())
    relative = record["target_relative_path"]
    source_key = hashlib.sha256((repo + "\0" + relative).encode("utf-8")).hexdigest()
    item = next((x for x in registry["sources"] if x.get("source_key") == source_key), None)
    if item is None:
        item = {
            "source_key": source_key, "skill_id": record["skill_id"],
            "repository_root": repo, "target_relative_path": relative,
            "source_scope": record["source_scope"], "registered_at": utc_now(),
        }
        registry["sources"].append(item)
    elif item.get("skill_id") != record["skill_id"] or item.get("source_scope") != record["source_scope"]:
        raise ValueError("The registered repository path is already associated with a different Skill identity")
    item.update({
        "last_seen_at": utc_now(), "last_baseline_commit": record["base_commit"],
        "last_baseline_tree_hash": record["base_tree_hash"],
        "editing_mode": record.get("editing_mode", "worktree"),
        "candidate_id": record["candidate_id"], "candidate_branch": record["candidate_branch"],
        "candidate_status": record.get("status", "prepared"),
    })
    write_json(registry_path, registry)
    append_jsonl(registry_dir / "events.jsonl", {
        "event_id": "EVT-" + hashlib.sha256((record["candidate_id"] + event + utc_now()).encode("utf-8")).hexdigest()[:12],
        "event": event, "candidate_id": record["candidate_id"], "skill_id": record["skill_id"],
        "source_key": source_key, "repository_root": repo, "target_relative_path": relative,
        "editing_mode": record.get("editing_mode", "worktree"), "branch": record.get("candidate_branch"),
        "commit": record.get("candidate_commit") or record.get("base_commit"),
        "content_hash": record.get("candidate_hash"), "actor": actor, "created_at": utc_now(),
    })


def require_tracked_skill_files(repository, content):
    """Ensure every regular Skill file is represented in the Git index."""
    paths = [item.relative_to(repository).as_posix() for item in iter_skill_files(content, exclude_runtime_data=True)]
    if not paths:
        raise ValueError("Skill candidate contains no files")
    run_git(repository, ["ls-files", "--error-unmatch", "--", *paths])


def load_candidate(proposal_id):
    folder = candidate_dir(proposal_id)
    path = folder / "candidate.json"
    if has_symlink_component(folder) or has_symlink_component(path) or not path.is_file() or path.is_symlink():
        raise ValueError("Flywheel candidate not found or unsafe")
    record = json.loads(path.read_text(encoding="utf-8"))
    repository = Path(record["repository_root"]).resolve(strict=True)
    if discover_repo(repository).root != repository:
        raise ValueError("Recorded repository root is no longer a Git repository root")
    relative = record.get("target_relative_path")
    if relative == ".":
        repository_content = repository
    else:
        relative_path = PurePosixPath(relative) if isinstance(relative, str) else PurePosixPath("/")
        if relative_path.is_absolute() or "\\" in relative or ":" in relative or not relative_path.parts or any(part in {"..", ".", ".git"} for part in relative_path.parts):
            raise ValueError("Candidate target path is not a safe repository-relative path")
        repository_content = repository.joinpath(*relative_path.parts)
        if not is_within(repository_content, repository):
            raise ValueError("Candidate target path escapes its repository")
    mode = record.get("editing_mode", "worktree")
    if mode == "worktree":
        worktree = Path(record["candidate_worktree"])
        temp_root = Path(tempfile.gettempdir()) / "skill-evolution-worktrees"
        if has_symlink_component(worktree) or not is_within(worktree, temp_root) or not worktree.is_dir():
            raise ValueError("Candidate Worktree is outside the managed temporary root or is unsafe")
        if discover_repo(worktree).common_git_dir != discover_repo(repository).common_git_dir:
            raise ValueError("Candidate Worktree no longer belongs to the recorded source repository")
        expected_content = worktree if relative == "." else worktree.joinpath(*PurePosixPath(relative).parts)
    elif mode == "in_place":
        if record.get("candidate_worktree") is not None:
            raise ValueError("In-place candidate must not masquerade as a separate Worktree")
        status = get_status(repository)
        if status.branch != record.get("candidate_branch"):
            raise ValueError("Switch to the recorded in-place candidate branch before inspecting or editing it")
        expected_content = repository_content
    else:
        raise ValueError("Candidate has an unsupported editing mode")
    if Path(record["candidate_content"]).resolve() != expected_content.resolve():
        raise ValueError("Candidate content path does not match its recorded Skill scope")
    if has_symlink_component(expected_content) or not expected_content.is_dir():
        raise ValueError("Candidate content path is missing or unsafe")
    return folder, record, path
def _normalized_manifest(root):
    entries = {}
    for path in iter_skill_files(root, exclude_runtime_data=True):
        relative = path.relative_to(root).as_posix()
        data = path.read_bytes().replace(b"\r\n", b"\n")
        entries[relative] = hashlib.sha256(data).hexdigest()
    return entries


def _manifests_differ_only_by_line_endings(source, content):
    return _normalized_manifest(source) == _normalized_manifest(content)


def _differing_manifest_paths(base_manifest, candidate_manifest):
    base = {item["path"]: item.get("sha256") for item in base_manifest}
    candidate = {item["path"]: item.get("sha256") for item in candidate_manifest}
    return sorted(path for path in set(base) | set(candidate) if base.get(path) != candidate.get(path))


def _discard_candidate_artifacts(repo, editing_mode, worktree, branch, base_branch):
    """Best-effort cleanup for a candidate that was created but never registered."""
    if worktree is not None:
        try:
            run_git(repo, ["worktree", "remove", "--force", str(worktree)])
        except (GitError, OSError):
            pass
    if editing_mode == "in_place":
        try:
            current = run_git(repo, ["branch", "--show-current"]).stdout.strip()
            if current == branch:
                run_git(repo, ["switch", base_branch])
        except (GitError, OSError):
            pass
    try:
        run_git(repo, ["branch", "-D", branch])
    except (GitError, OSError):
        pass


def prepare_candidate(*, proposal_id, repository, skill_path, source_scope, accepted_by,
                      editing_mode="worktree", acknowledge_live_checkout=False):
    if source_scope not in {"user", "project"}:
        raise ValueError("source_scope must be user or project")
    if editing_mode not in {"worktree", "in_place"}:
        raise ValueError("editing_mode must be worktree or in_place")
    if editing_mode == "in_place" and not acknowledge_live_checkout:
        raise ValueError("in_place mode requires explicit --acknowledge-live-checkout because it changes the checked-out Skill directory")
    proposal, proposal_path = load_proposal(proposal_id)
    if proposal.get("status") != "draft":
        raise ValueError("Only a draft proposal can be explicitly accepted for candidate creation")
    if not accepted_by.strip():
        raise ValueError("accepted_by is required")
    raw_repo = Path(repository).expanduser()
    if has_symlink_component(raw_repo):
        raise ValueError("Repository path contains a symlink")
    repo = raw_repo.resolve(strict=True)
    info = discover_repo(repo)
    if info.root != repo:
        raise ValueError("--repo must be the Git repository root")
    require_clean(repo)
    status = get_status(repo)
    if status.branch == "(detached)":
        raise ValueError("Cannot create a candidate from detached HEAD")
    if status.head != proposal.get("baseline_hash"):
        raise ValueError("Live repository HEAD differs from proposal baseline; re-triage and re-diagnose against the current source")
    if source_scope == "user":
        if skill_path not in (".", ""):
            raise ValueError("Standalone user Skill repositories must use --skill-path .")
        relative = "."
    else:
        relative = resolve_managed_path(repo, Path(skill_path), allow_repo_root=False)
        parts = PurePosixPath(relative).parts
        if len(parts) != 3 or parts[:2] != (".agents", "skills") or parts[2] != proposal["skill_id"]:
            raise ValueError("Project Skill path must be the direct .agents/skills/<skill-id> directory")
    source = repo if relative == "." else repo.joinpath(*PurePosixPath(relative).parts)
    if not source.is_dir() or source.is_symlink() or not (source / "SKILL.md").is_file():
        raise ValueError("Skill source must be a real directory containing SKILL.md")
    if has_symlink_component(source / "SKILL.md"):
        raise ValueError("Skill SKILL.md path contains a symlink")
    metadata = parse_frontmatter((source / "SKILL.md").read_text(encoding="utf-8"))
    declared_id = metadata.get("id") or metadata.get("skill_id")
    if declared_id and declared_id != proposal.get("skill_id"):
        raise ValueError("Skill identity in SKILL.md does not match the proposal identity")
    # Inventory the complete source tree before creating a branch or Worktree.
    # Non-protected ignored files would be absent from a Git Worktree and must
    # never disappear silently or be force-added.
    source_inventory = inventory_skill(source, repository=repo, skill_path=relative)
    unresolved_ignored = [
        item["path"] for item in source_inventory["files"]
        if item["git_status"] == "ignored" and item["diagnosis"] != "protected"
    ]
    if unresolved_ignored:
        sample = ", ".join(unresolved_ignored[:20])
        more = f" (and {len(unresolved_ignored) - 20} more)" if len(unresolved_ignored) > 20 else ""
        raise ValueError(
            "Git-ignored files exist inside the Skill source and are not runtime-protected: "
            + sample + more
            + ". Review and explicitly resolve their classification or Git tracking before candidate creation. "
              "Evolution will not silently omit them or force-add them."
        )
    validate_candidate_tree(source)
    if editing_mode == "in_place":
        require_tracked_skill_files(repo, source)
    source_hash = sha256_tree(source, exclude_runtime_data=True)
    base_manifest = file_manifest(source, exclude_runtime_data=True)
    folder = candidate_dir(proposal_id)
    if has_symlink_component(folder) or folder.exists():
        raise ValueError("Candidate record already exists for this proposal")
    branch = f"sf/evolution/{proposal['skill_id']}/{proposal_id}"
    worktree = None
    created = False
    try:
        if editing_mode == "worktree":
            repo_key = hashlib.sha256(str(repo).casefold().encode("utf-8")).hexdigest()[:16]
            worktree = Path(tempfile.gettempdir()) / "skill-evolution-worktrees" / repo_key / proposal_id
            create_worktree(repo, worktree, branch, status.head)
            created = True
            content = worktree if relative == "." else worktree.joinpath(*PurePosixPath(relative).parts)
            worktree_value = str(worktree)
        else:
            # The existing checkout is switched to a new branch at the exact baseline.
            # The contents remain unchanged until the operator edits this branch.
            create_branch(repo, branch, status.head)
            created = True
            content = source
            worktree_value = None
        candidate_manifest = file_manifest(content, exclude_runtime_data=True)
        if candidate_manifest != base_manifest:
            if _manifests_differ_only_by_line_endings(source, content):
                raise ValueError(
                    "Candidate files differ from the source only by line endings (LF/CRLF). "
                    "Git likely converted line endings during checkout because core.autocrlf is enabled. "
                    "Add a .gitattributes file containing '* text=auto eol=lf' to the Skill repository, "
                    "or set 'git config core.autocrlf false' for it, then retry. "
                    "The candidate worktree and branch were removed."
                )
            differing = _differing_manifest_paths(base_manifest, candidate_manifest)
            detail = ", ".join(differing[:10]) if differing else "see source and candidate manifests"
            raise ValueError(
                "Candidate file manifest differs from the source baseline after protected runtime data "
                "is excluded. Differing paths: " + detail + ". "
                "The candidate worktree and branch were removed."
            )
    except Exception:
        if created or (worktree is not None and Path(worktree).exists()):
            _discard_candidate_artifacts(repo, editing_mode, worktree, branch, status.branch)
        raise
    write_json(folder / "source-inventory.json", source_inventory)
    record = {
        "schema_version": "1.2", "candidate_id": proposal_id,
        "proposal_id": proposal_id, "skill_id": proposal["skill_id"],
        "repository_root": str(repo), "source_scope": source_scope,
        "target_relative_path": relative, "base_branch": status.branch,
        "base_commit": status.head, "base_tree_hash": source_hash,
        "base_manifest": base_manifest, "candidate_manifest": candidate_manifest,
        "protected_paths": source_inventory["protected_paths"],
        "source_inventory_path": str(folder / "source-inventory.json"),
        "candidate_branch": branch, "editing_mode": editing_mode,
        "candidate_worktree": worktree_value,
        "candidate_content": str(content),
        "candidate_hash": sha256_tree(content, exclude_runtime_data=True),
        "status": "prepared", "created_at": utc_now(),
    }
    try:
        write_json(folder / "candidate.json", record)
        update_proposal(proposal, proposal_path, "accepted", accepted_by, "Explicit user acceptance recorded for exact proposal")
        proposal["candidate_id"] = proposal_id
        proposal["candidate_branch"] = branch
        proposal["candidate_base_commit"] = status.head
        proposal["candidate_editing_mode"] = editing_mode
        update_proposal(proposal, proposal_path, "candidate_created", accepted_by,
                        f"{editing_mode} candidate prepared from the verified baseline")
        register_source_event(record, "candidate_prepared", accepted_by)
    except Exception:
        # Do not silently delete a branch or Worktree after partial registration; preserve it for explicit recovery.
        raise
    return record
def validate_candidate_tree(content):
    forbidden_runtime_dirs = {"workspace", "runtime", "logs", "cache", "tmp", "temp", "__pycache__", ".pytest_cache", ".venv", "venv"}
    # Runtime and local state remain visible in the source inventory but are
    # excluded from candidate manifests and release operations.
    for item in iter_skill_files(content, exclude_runtime_data=True):
        if any(part in forbidden_runtime_dirs for part in item.relative_to(content).parts):
            raise ValueError(f"Runtime/workspace data must not enter a Skill candidate: {item.relative_to(content)}")
    sensitive = sensitive_skill_files(content)
    if sensitive:
        raise ValueError("Credential-like paths are prohibited in a Skill candidate: " + ", ".join(sensitive))



def inspect_candidate(proposal_id):
    folder, record, path = load_candidate(proposal_id)
    content = Path(record["candidate_content"])
    validate_candidate_tree(content)
    actual = sha256_tree(content, exclude_runtime_data=True)
    manifest = file_manifest(content, exclude_runtime_data=True)
    repo = Path(record["repository_root"]) if record.get("editing_mode") == "in_place" else Path(record["candidate_worktree"])
    status = get_status(repo)
    base = record["base_commit"]
    return {
        "candidate_id": proposal_id, "editing_mode": record.get("editing_mode", "worktree"),
        "candidate_hash": actual, "hash_matches_record": actual == record.get("candidate_hash"),
        "candidate_manifest": manifest,
        "protected_paths": record.get("protected_paths", []),
        "branch": status.branch, "head": status.head, "dirty": status.dirty,
        "diff_stat": run_git(repo, ["diff", base, "--stat"]).stdout.strip(),
        "untracked": run_git(repo, ["ls-files", "--others", "--exclude-standard"]).stdout.splitlines(),
        "candidate_content": str(content),
    }

def evaluate_candidate(proposal_id, acceptance_evidence, regression_evidence):
    folder, record, path = load_candidate(proposal_id)
    content = Path(record["candidate_content"])
    repo = Path(record["repository_root"]) if record.get("editing_mode") == "in_place" else Path(record["candidate_worktree"])
    if not content.is_dir() or has_symlink_component(content):
        raise ValueError("Candidate content path is missing or unsafe")
    acceptance_evidence = [x.strip() for x in acceptance_evidence if x.strip()]
    regression_evidence = [x.strip() for x in regression_evidence if x.strip()]
    if not acceptance_evidence or not regression_evidence:
        raise ValueError("Provide non-empty acceptance and regression evidence; describe the actual checks performed")
    commands = [
        ("skill_metadata", [sys.executable, str(ROOT / "scripts/validate_skill.py"), "--skill", str(content)]),
        ("skill_structure", [sys.executable, str(ROOT / "scripts/validate_structure.py"), "--skill", str(content)]),
        ("local_references", [sys.executable, str(ROOT / "scripts/validate_references.py"), "--skill", str(content)]),
    ]
    checks = []
    for name, command in commands:
        try:
            result = subprocess.run(command, cwd=ROOT, text=True, capture_output=True,
                                    timeout=120, shell=False)
            checks.append({"name": name, "passed": result.returncode == 0,
                           "returncode": result.returncode, "stdout": result.stdout[-6000:],
                           "stderr": result.stderr[-6000:]})
        except subprocess.TimeoutExpired:
            checks.append({"name": name, "passed": False, "timed_out": True, "timeout_seconds": 120})
    digest = sha256_tree(content, exclude_runtime_data=True)
    candidate_manifest = file_manifest(content, exclude_runtime_data=True)
    candidate_inventory = inventory_skill(
        content, repository=repo, skill_path=record["target_relative_path"]
    )
    inventory_path = folder / "candidate-inventory.json"
    write_json(inventory_path, candidate_inventory)
    unresolved_ignored = [
        item["path"] for item in candidate_inventory["files"]
        if item["git_status"] == "ignored" and item["diagnosis"] != "protected"
    ]
    if unresolved_ignored:
        checks.append({
            "name": "git_ignored_files", "passed": False,
            "message": "Candidate contains non-protected Git-ignored files that would not be safely publishable",
            "paths": unresolved_ignored[:50],
        })
    status = "passed" if all(x["passed"] for x in checks) else "failed"
    evaluation = {
        "schema_version": "1.0", "evaluation_id": "FWE-" + proposal_id,
        "proposal_id": proposal_id, "skill_id": record["skill_id"],
        "candidate_hash": digest, "candidate_manifest": candidate_manifest,
        "inventory_path": str(inventory_path),
        "protected_paths": record.get("protected_paths", []),
        "status": status, "checks": checks,
        "acceptance_evidence": acceptance_evidence,
        "regression_evidence": regression_evidence,
        "evidence_mode": "human_supplied_attestation",
        "limitations": [
            "The listed acceptance and regression evidence is supplied by the human operator and is not executed or independently verified by this CLI.",
            "Static validators do not prove live DSH Agent triggering or runtime behavior.",
            "Candidate scripts are not executed by these validators.",
        ],
        "created_at": utc_now(),
    }
    write_json(folder / "evaluation.json", evaluation)
    record["candidate_hash"] = digest
    record["candidate_manifest"] = candidate_manifest
    record["candidate_inventory_path"] = str(inventory_path)
    record["status"] = "evaluated" if status == "passed" else "evaluation_failed"
    record["evaluated_at"] = utc_now()
    write_json(path, record)
    proposal, proposal_path = load_proposal(proposal_id)
    if status == "passed":
        update_proposal(proposal, proposal_path, "evaluated", "operator", "Static validation passed and human evidence references recorded")
    return evaluation
def approve_candidate(proposal_id, approved_by, allowed_roots):
    folder, record, path = load_candidate(proposal_id)
    proposal, proposal_path = load_proposal(proposal_id)
    evaluation_path = folder / "evaluation.json"
    if proposal.get("status") != "evaluated" or not evaluation_path.is_file():
        raise ValueError("Proposal must be evaluated before approval")
    evaluation = json.loads(evaluation_path.read_text(encoding="utf-8"))
    content = Path(record["candidate_content"])
    validate_candidate_tree(content)
    digest = sha256_tree(content, exclude_runtime_data=True)
    current_manifest = file_manifest(content, exclude_runtime_data=True)
    if evaluation.get("candidate_manifest") is not None and evaluation.get("candidate_manifest") != current_manifest:
        raise ValueError("Evaluation file manifest does not match the current candidate tree")
    if evaluation.get("status") != "passed" or evaluation.get("candidate_hash") != digest:
        raise ValueError("Evaluation does not pass for the exact current candidate hash")
    repository = Path(record["repository_root"])
    destination = repository if record["target_relative_path"] == "." else repository.joinpath(*PurePosixPath(record["target_relative_path"]).parts)
    if record.get("editing_mode") == "in_place":
        status = get_status(repository)
        if status.branch != record["candidate_branch"]:
            raise ValueError("In-place approval must run on the recorded candidate branch")
        require_clean(repository)
        require_tracked_skill_files(repository, content)
        if status.head == record["base_commit"]:
            raise ValueError("Commit the evaluated Skill changes on the candidate branch before approval")
        run_git(repository, ["merge-base", "--is-ancestor", record["base_commit"], status.head])
        commit_count = int(run_git(repository, ["rev-list", "--count", f"{record['base_commit']}..{status.head}"]).stdout.strip())
        if commit_count != 1:
            raise ValueError("In-place candidate must be sealed in exactly one commit so rollback can revert the complete change")
        changed = run_git(repository, ["diff", "--name-only", f"{record['base_commit']}..{status.head}"]).stdout.splitlines()
        prefix = record["target_relative_path"].rstrip("/") + "/"
        outside = [name for name in changed if record["target_relative_path"] != "." and name != record["target_relative_path"] and not name.startswith(prefix)]
        protected_changes = [name for name in changed if is_runtime_data_path(name)]
        if protected_changes:
            raise ValueError(
                "Candidate commit modifies protected runtime/local-state paths: "
                + ", ".join(protected_changes[:20])
            )
        if not changed or outside:
            raise ValueError("Candidate branch must contain changes only within the authorized Skill path")
        if not approved_by.strip():
            raise ValueError("approved_by is required")
        allowed = [Path(x).expanduser().resolve() for x in allowed_roots]
        if not allowed or not any(is_within(destination, root) for root in allowed):
            raise ValueError("Destination is outside all explicitly allowed roots")
        approval = {
            "schema_version": "1.1", "approval_mode": "in_place",
            "approval_id": "APR-" + hashlib.sha256((proposal_id + digest + status.head).encode("utf-8")).hexdigest()[:12],
            "skill_id": record["skill_id"], "candidate_id": proposal_id,
            "candidate_hash": digest, "candidate_manifest": current_manifest,
            "exclude_runtime_data": True, "repository_root": str(repository),
            "destination": str(destination), "target_relative_path": record["target_relative_path"],
            "allowed_roots": [str(x) for x in allowed], "source_scope": record["source_scope"],
            "base_commit": record["base_commit"], "base_branch": record["base_branch"],
            "candidate_commit": status.head, "candidate_branch": status.branch,
            "approved_by": approved_by, "approved_at": utc_now(), "status": "approved",
        }
    else:
        from git_release import approve_candidate as git_approve
        manifest = {
            "asset_id": record["skill_id"], "source_scope": record["source_scope"],
            "base_hash": record["base_tree_hash"],
            "candidate_manifest": current_manifest,
            "exclude_runtime_data": True,
        }
        approval = git_approve(
            repository=repository, destination=destination,
            allowed_roots=[Path(x) for x in allowed_roots], candidate_hash=digest,
            candidate_id=proposal_id, skill_id=record["skill_id"],
            approved_by=approved_by, evaluation=evaluation, manifest=manifest,
            expected_current_hash=record["base_tree_hash"],
        )
    write_json(folder / "approval.json", approval)
    record["status"] = "approved"
    record["candidate_hash"] = digest
    record["candidate_manifest"] = current_manifest
    if record.get("editing_mode") == "in_place":
        record["candidate_commit"] = approval["candidate_commit"]
    record["approved_at"] = utc_now()
    write_json(path, record)
    update_proposal(proposal, proposal_path, "approved", approved_by,
                    "Approval bound to exact candidate hash, commit, and destination")
    register_source_event(record, "candidate_approved", approved_by)
    return approval

def release_candidate(proposal_id):
    folder, record, path = load_candidate(proposal_id)
    proposal, proposal_path = load_proposal(proposal_id)
    approval_path = folder / "approval.json"
    if proposal.get("status") != "approved" or not approval_path.is_file():
        raise ValueError("Explicit hash-bound approval is required before release")
    approval = json.loads(approval_path.read_text(encoding="utf-8"))
    if record.get("editing_mode") == "in_place":
        repository = Path(record["repository_root"])
        destination = repository if record["target_relative_path"] == "." else repository.joinpath(*PurePosixPath(record["target_relative_path"]).parts)
        if (
            approval.get("approval_mode") != "in_place"
            or approval.get("status") != "approved"
            or approval.get("repository_root") != str(repository)
            or approval.get("skill_id") != record["skill_id"]
            or approval.get("candidate_id") != proposal_id
            or approval.get("destination") != str(destination)
            or approval.get("target_relative_path") != record["target_relative_path"]
            or approval.get("base_commit") != record["base_commit"]
            or approval.get("base_branch") != record["base_branch"]
            or approval.get("candidate_branch") != record["candidate_branch"]
            or approval.get("candidate_hash") != record["candidate_hash"]
        ):
            raise ValueError("In-place approval does not match this candidate identity, commit scope, or destination")
        allowed_roots = [Path(x).resolve() for x in approval.get("allowed_roots", [])]
        if not allowed_roots or not any(is_within(destination, root) for root in allowed_roots):
            raise ValueError("Approved in-place destination is outside its recorded allowed roots")
        status = get_status(repository)
        if status.branch != approval.get("candidate_branch") or status.head != approval.get("candidate_commit"):
            raise ValueError("In-place candidate branch or commit changed after approval")
        require_clean(repository)
        content = Path(record["candidate_content"])
        require_tracked_skill_files(repository, content)
        current_manifest = file_manifest(content, exclude_runtime_data=True)
        if (
            sha256_tree(content, exclude_runtime_data=True) != approval.get("candidate_hash")
            or (approval.get("candidate_manifest") is not None
                and current_manifest != approval.get("candidate_manifest"))
        ):
            raise ValueError("In-place Skill file manifest changed after approval")
        base_ref = run_git(repository, ["rev-parse", f"refs/heads/{approval['base_branch']}"]).stdout.strip()
        if base_ref != approval["base_commit"]:
            raise ValueError("Release branch moved after approval; re-evaluate and approve again")
        run_git(repository, ["switch", approval["base_branch"]])
        if get_status(repository).head != approval["base_commit"]:
            raise ValueError("Release branch HEAD differs from the approved baseline")
        run_git(repository, ["merge", "--ff-only", approval["candidate_branch"]])
        released_head = get_status(repository).head
        if released_head != approval["candidate_commit"]:
            raise ValueError("Fast-forward did not produce the approved candidate commit")
        destination = repository if record["target_relative_path"] == "." else repository.joinpath(*PurePosixPath(record["target_relative_path"]).parts)
        published_manifest = file_manifest(destination, exclude_runtime_data=True)
        if (
            sha256_tree(destination, exclude_runtime_data=True) != approval["candidate_hash"]
            or (approval.get("candidate_manifest") is not None
                and published_manifest != approval.get("candidate_manifest"))
        ):
            raise ValueError("Published Skill file manifest differs from the approved candidate")
        release_id = "REL-" + hashlib.sha256((proposal_id + released_head).encode("utf-8")).hexdigest()[:12]
        result = {
            "schema_version": "1.1", "release_id": release_id,
            "skill_id": record["skill_id"], "candidate_id": proposal_id,
            "repository_root": str(repository), "target_relative_path": record["target_relative_path"],
            "source_scope": record["source_scope"], "editing_mode": "in_place",
            "base_branch": approval["base_branch"], "base_commit": approval["base_commit"],
            "release_commit": released_head, "candidate_hash": approval["candidate_hash"],
            "candidate_manifest": current_manifest, "published_manifest": published_manifest,
            "exclude_runtime_data": True,
            "protected_paths": record.get("protected_paths", []),
            "status": "released", "approved_by": approval["approved_by"],
            "released_at": utc_now(),
        }
        from git_release import _update_managed_records
        _update_managed_records(
            WORKSPACE, record["skill_id"], content, approval["candidate_hash"],
            release_id, result, rollback=False
        )
        write_json(WORKSPACE / "releases" / (release_id + ".json"), result)
        approval["status"] = "consumed"
        approval["consumed_at"] = utc_now()
        write_json(approval_path, approval)
        record["status"] = "released"
        record["release_id"] = release_id
        record["released_at"] = utc_now()
        write_json(path, record)
        update_proposal(proposal, proposal_path, "released", approval.get("approved_by", "operator"),
                        "Fast-forwarded approved in-place candidate branch")
        register_source_event(record, "candidate_released", approval.get("approved_by", "operator"))
        return result
    from git_release import publish_candidate
    result = publish_candidate(
        repository=Path(record["repository_root"]),
        candidate_content=Path(record["candidate_content"]),
        approval_path=approval_path, approval=approval,
        skill_id=record["skill_id"], candidate_id=proposal_id,
        candidate_hash=record["candidate_hash"], workspace_root=WORKSPACE,
    )
    record["status"] = "released"
    record["release_id"] = result["release_id"]
    record["released_at"] = utc_now()
    write_json(path, record)
    update_proposal(proposal, proposal_path, "released", approval.get("approved_by", "operator"), "Published approved exact candidate")
    register_source_event(record, "candidate_released", approval.get("approved_by", "operator"))
    return result

def rollback_release(release_id):
    safe_component(release_id, "release id")
    release_path = WORKSPACE / "releases" / (release_id + ".json")
    if not release_path.is_file() or release_path.is_symlink():
        raise ValueError("Flywheel release record not found or unsafe")
    from git_release import rollback_release as git_rollback
    result = git_rollback(release_path=release_path, workspace_root=WORKSPACE)
    proposal_id = result.get("candidate_id")
    if proposal_id:
        proposal, proposal_path = load_proposal(proposal_id)
        if proposal.get("status") == "released":
            update_proposal(proposal, proposal_path, "closed", "operator", "Release was rolled back")
        candidate_path = candidate_dir(proposal_id) / "candidate.json"
        if candidate_path.is_file() and not candidate_path.is_symlink():
            record = json.loads(candidate_path.read_text(encoding="utf-8"))
            record["status"] = "rolled_back"
            record["rolled_back_at"] = utc_now()
            write_json(candidate_path, record)
            register_source_event(record, "candidate_rolled_back", "operator")
    return result
def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare")
    prep.add_argument("--proposal-id", required=True); prep.add_argument("--repo", required=True)
    prep.add_argument("--skill-path", required=True); prep.add_argument("--source-scope", choices=["user", "project"], required=True)
    prep.add_argument("--accept-proposal", action="store_true", required=True)
    prep.add_argument("--accepted-by", required=True)
    prep.add_argument("--editing-mode", choices=["worktree", "in_place"], default="worktree")
    prep.add_argument("--acknowledge-live-checkout", action="store_true")
    ins = sub.add_parser("inspect"); ins.add_argument("--proposal-id", required=True)
    ev = sub.add_parser("evaluate"); ev.add_argument("--proposal-id", required=True)
    ev.add_argument("--acceptance-evidence", action="append", required=True)
    ev.add_argument("--regression-evidence", action="append", required=True)
    appr = sub.add_parser("approve"); appr.add_argument("--proposal-id", required=True)
    appr.add_argument("--approved-by", required=True); appr.add_argument("--allowed-root", action="append", required=True)
    rel = sub.add_parser("release"); rel.add_argument("--proposal-id", required=True)
    rb = sub.add_parser("rollback"); rb.add_argument("--release-id", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            result = prepare_candidate(proposal_id=args.proposal_id, repository=args.repo,
                                       skill_path=args.skill_path, source_scope=args.source_scope,
                                       accepted_by=args.accepted_by, editing_mode=args.editing_mode,
                                       acknowledge_live_checkout=args.acknowledge_live_checkout)
        elif args.command == "inspect":
            result = inspect_candidate(args.proposal_id)
        elif args.command == "evaluate":
            result = evaluate_candidate(args.proposal_id, args.acceptance_evidence, args.regression_evidence)
        elif args.command == "approve":
            result = approve_candidate(args.proposal_id, args.approved_by, args.allowed_root)
        elif args.command == "release":
            result = release_candidate(args.proposal_id)
        else:
            result = rollback_release(args.release_id)
    except (ValueError, OSError, GitError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
