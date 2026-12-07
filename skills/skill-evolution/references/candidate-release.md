# Candidate, regression, approval, release, and rollback

The Evolution candidate lifecycle supports two Git-native editing modes and is separate from the Factory's own self-maintenance lifecycle. **Worktree is the default and safer mode**; in-place branch editing is opt-in and changes the checked-out Skill directory.

**Important:** A Git Worktree is not a copied repository or a separate candidate package. It is another working directory attached to the same Git repository and shares its object database and history. The Skill files inside that Worktree are the actual tracked Skill files on the candidate branch. Edit those files directly. The active checkout remains unchanged until approved promotion.

## 1. Accept a proposal and prepare the Git Worktree

For a standalone user Skill repository:

```bash
python scripts/evolution_candidate.py prepare \
  --proposal-id FPR-0123456789ab \
  --repo /path/to/skill-repository \
  --skill-path . \
  --source-scope user \
  --accept-proposal \
  --accepted-by "your-reviewer-id"
```

For a project Skill directly under `.agents/skills/<skill-id>` in its parent repository, use `--source-scope project` and that exact relative path.

The source repository must be clean, non-detached, and at the exact Git commit recorded by the proposal baseline. Project Skills remain parent-repository-managed; no nested Git repository is created. Candidate files live in a Git Worktree under the system temporary directory. The Worktree branch is created from the verified baseline; the live source checkout is not edited.

If the candidate Worktree differs from the source only by line endings, `prepare` reports a CRLF/LF diagnostic and removes the candidate Worktree and branch. Normalize the target repository with `.gitattributes` (`* text=auto eol=lf`) or `core.autocrlf=false` before retrying. A failed `prepare` never leaves an unregistered Worktree or branch behind.

## 2. Optional: prepare an in-place branch

Use this only when the operator explicitly accepts that the checked-out Skill directory will be edited and no running Agent/DSH session may read it during the change. It does not create another worktree.

```bash
python scripts/evolution_candidate.py prepare \
  --proposal-id FPR-0123456789ab \
  --repo /path/to/skill-repository \
  --skill-path . \
  --source-scope user \
  --accept-proposal \
  --accepted-by "your-reviewer-id" \
  --editing-mode in_place \
  --acknowledge-live-checkout
```

For a project Skill, use the parent repository and its exact `.agents/skills/<skill-id>` path. The command verifies the clean exact baseline, creates a candidate branch, and switches the current checkout to it. The working files initially remain unchanged. Edit only the authorized Skill path. The `--acknowledge-live-checkout` flag is mandatory because a live Agent reading this checkout could observe edits before release.

After evaluation succeeds, seal all changes in **one commit** and stage only the Skill path:

```bash
# Project Skill:
git -C /path/to/project add -- .agents/skills/example-skill
git -C /path/to/project commit -m "Evolve example-skill"

# Standalone Skill repository:
git -C /path/to/skill-repository add -- .
git -C /path/to/skill-repository commit -m "Evolve skill"
```

Approval rejects a dirty working tree, commits outside the authorized Skill path, or more than one candidate commit. One candidate commit makes the release atomic and allows a complete single-commit revert.

## 3. Edit the Skill itself and inspect the diff

Open the reported `candidate_content` directory and edit the Skill's real files there: `SKILL.md`, `references/`, `scripts/`, schemas, tests, and other authorized Skill files.

```bash
python scripts/evolution_candidate.py inspect --proposal-id FPR-0123456789ab
```

The inspect result reports the candidate branch/HEAD, current tree hash, tracked diff summary, and untracked files. Do not copy the Skill to another manually maintained directory. Keep all changes within the authorized Skill path.

## 4. Evaluate

```bash
python scripts/evolution_candidate.py evaluate \
  --proposal-id FPR-0123456789ab \
  --acceptance-evidence "Ran acceptance case A; expected final check observed" \
  --regression-evidence "Ran regression case B; previous behavior preserved"
```

Evaluation runs metadata, structure, and local-reference validators with timeouts. It also requires human-supplied acceptance and regression evidence. Those evidence descriptions are attestations, not independently executed test results; run any project-specific tests in an appropriately isolated environment and record exactly what was run. Untrusted Skill scripts are not executed by the static validators.

## 5. Approve the exact candidate

```bash
python scripts/evolution_candidate.py approve \
  --proposal-id FPR-0123456789ab \
  --approved-by "authorized-reviewer" \
  --allowed-root /path/to/approved/skills
```

Approval requires a passing evaluation for the exact current candidate hash and binds the repository, destination, base commit/branch, and allowed roots. The allowed root must contain the intended Skill destination. Any source change after approval invalidates the candidate hash.

## 6. Publish and rollback

```bash
python scripts/evolution_candidate.py release --proposal-id FPR-0123456789ab

python scripts/evolution_candidate.py rollback --release-id REL-0123456789ab
```

For Worktree mode, release rechecks repository cleanliness, branch/HEAD, candidate hash, destination, and approval, then promotes through the Git-native release Worktree. For in-place mode, it switches back to the recorded base branch and fast-forwards it to the approved single candidate commit only if the base branch has not moved. Rollback creates a Git revert and refuses unsafe states. Never force-push or force-reset.

## 7. Close the release with a verification observation

A release is not closed when the Git commit lands. After the next real use, record an observation with `--verifies-release REL-...`; `python scripts/evolution_verify.py pending` lists released versions that still lack one. Inspect the verification observation's `outcome` and `actual_behavior`: `success` is verified, `failure` is a regression, and `partial` / `observation` is still open. Static checks and the release itself are not verification.

## Important limits

- Worktree mode is the default and leaves the active checkout unchanged during editing. In-place mode is supported but opt-in; it requires an explicit acknowledgment and must not be used while a live Agent may read the checked-out Skill.
- A release operation changes the explicitly authorized target repository. Review the approval record and destination before running it.
- Approval and release are separate commands; neither happens automatically.
- Static validators plus human evidence notes do not prove live Agent behavior.
- If the live source moved after proposal creation, stop and re-intake/re-diagnose rather than rebasing the proposal silently.
- Factory self-maintenance remains a separate protected workflow.
