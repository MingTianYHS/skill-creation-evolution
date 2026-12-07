# Skill Evolution — end-to-end operator guide

This guide describes the current executable prototype from a user report through an approved local Git release. It is a manual, human-in-the-loop workflow. It does not collect passive DSH telemetry.

## 0. Prerequisites and source ownership

- Python 3.10+ and Git are available.
- Run commands from the Skill Evolution directory (the directory containing this guide and `SKILL.md`). In a repository checkout, this is `skills/skill-evolution/`; after direct installation, it is the installed `skill-evolution/` directory.
- The target Skill repository is accessible and the intended source path is known.
- The source repository is clean before candidate preparation.
- Keep the target Skill repository on stable line endings. If Git converts LF/CRLF during candidate checkout, `prepare` fails with a line-ending diagnostic and removes the candidate Worktree and branch. Add a `.gitattributes` containing `* text=auto eol=lf`, or set `core.autocrlf=false` for that repository, then retry.
- You have authority to inspect the evidence and change the target Skill.
- For a standalone user Skill, use its own Git repository and `--source-scope user`.
- For a project Skill, use its parent repository and direct `.agents/skills/<skill-id>` path with `--source-scope project`. Do not create a nested Git repository.

No DSH runtime hook is assumed. The reporter supplies the event description, expected behavior, actual behavior, and any evidence references. Do not submit full conversations, secrets, credentials, or raw private logs.

## 1. Intake: turn a report into an Observation

```bash
python scripts/evolution_intake.py \
  --report "有时会遗漏最后的检查步骤" \
  --skill-id example-skill \
  --expected "完成任务后执行最终检查" \
  --actual "任务结束前没有执行最终检查" \
  --evidence-ref "repro:case-17" \
  --version-id "1.2.0" \
  --run-id "run-2026-017"
```

Omit unknown version/run identifiers; they remain null. If you provide `--skill-path` outside this Factory/package directory, also provide `--allowed-root` as the explicit authorized root containing that Skill. The CLI performs bounded, read-only frontmatter and Git inspection within that root. The CLI does not guess an identity. It stores `workspace/evolution/observations/<skill-id>.jsonl`.

## 2. Triage: decide whether evidence is ready for diagnosis

```bash
python scripts/evolution_triage.py --skill-id example-skill
```

- `invalid_observation`: fix or re-submit the malformed record.
- `request_more_evidence`: supply missing expected behavior, actual behavior, or a reference.
- `ready_for_diagnosis`: begin a read-only, human-reviewed investigation.

A reference is only a pointer; Triage does not fetch it. `ready_for_diagnosis` is not a finding that the Skill caused the problem.

## 3. Diagnosis: human review, facts versus hypotheses

Inspect the referenced evidence yourself. Verify the exact live repository baseline:

```bash
git -C /path/to/skill-repository status --porcelain
git -C /path/to/skill-repository rev-parse HEAD
```

The status command should produce no changes. Record the exact 40–128 character commit hash. Then:

```bash
python scripts/evolution_diagnose.py \
  --skill-id example-skill \
  --observation-id OBS-<id-from-intake> \
  --cause skill_design \
  --confidence high \
  --fact "The current workflow does not require a final verification step" \
  --hypothesis "The missing instruction explains the reproduced omission" \
  --reviewed-evidence "repro:case-17" \
  --recommended-action "Add a bounded final-verification instruction" \
  --reviewer "reviewer-id" \
  --baseline-hash <verified-git-commit>
```

Use cause `user_input`, `external_tool`, `model_host`, or `unknown` when appropriate. Only `skill_design` with medium/high confidence, human-reviewed evidence, and a baseline hash is proposal-eligible. Diagnosis records append to `workspace/evolution/diagnoses/<skill-id>.jsonl`.

## 4. Proposal: define a small, testable change

```bash
python scripts/evolution_proposal.py \
  --skill-id example-skill \
  --diagnosis-id DIA-<id-from-diagnosis> \
  --title "Clarify final verification" \
  --problem "The final verification step is omitted in reproduced cases" \
  --scope "Change only the final verification workflow" \
  --recommendation "Add an explicit final verification instruction" \
  --acceptance "The final verification step is present in applicable outputs" \
  --regression "Previously passing task paths retain their expected outputs" \
  --risk "May add a step to tasks that do not need final verification" \
  --rollback "Discard the candidate and restore the approved baseline" \
  --author "reviewer-id"
```

The output is a draft in `workspace/evolution/proposals/<proposal-id>.json`. Review its scope, risks, acceptance criteria, regression cases, evidence, and baseline. Drafting is not acceptance.

## 5. Candidate: choose the Git editing mode

For a standalone Skill repository:

```bash
python scripts/evolution_candidate.py prepare \
  --proposal-id FPR-<proposal-id> \
  --repo /path/to/skill-repository \
  --skill-path . \
  --source-scope user \
  --accept-proposal \
  --accepted-by "authorized-user"
```

For a project Skill, use the parent repository path and:

```bash
--skill-path .agents/skills/example-skill --source-scope project
```

The current repository HEAD must exactly match the proposal's baseline commit and the source worktree must be clean. **Worktree mode is the default**: the CLI creates another working directory attached to the same Git repository and leaves the active checkout unchanged. Edit only the reported `candidate_content` path. This is a real Git Worktree, not a copied repository or independently maintained Skill package.

An optional in-place mode edits the checked-out Skill directory on a newly created candidate branch. Use it only when no running Agent/DSH session may read the Skill during editing. It requires explicit acknowledgment:

```bash
python scripts/evolution_candidate.py prepare \
  --proposal-id FPR-<proposal-id> \
  --repo /path/to/skill-repository \
  --skill-path . \
  --source-scope user \
  --accept-proposal \
  --accepted-by "authorized-user" \
  --editing-mode in_place \
  --acknowledge-live-checkout
```

For a project Skill, use its parent repository and exact `.agents/skills/<skill-id>` path. This command switches the current checkout to the new candidate branch; the files are unchanged until you edit them. After evaluation succeeds, commit **only the authorized Skill path** in exactly one commit:

```bash
# Project Skill:
git -C /path/to/project add -- .agents/skills/example-skill
git -C /path/to/project commit -m "Evolve example-skill"

# Standalone Skill repository:
git -C /path/to/skill-repository add -- .
git -C /path/to/skill-repository commit -m "Evolve skill"
```

In-place approval rejects a dirty tree, changes outside the authorized Skill path, or more than one candidate commit. That single commit keeps the release atomic and makes rollback a complete revert.

Inspect the candidate:

```bash
python scripts/evolution_candidate.py inspect --proposal-id FPR-<proposal-id>
```

## 6. Regression: evaluate and record evidence

```bash
python scripts/evolution_candidate.py evaluate \
  --proposal-id FPR-<proposal-id> \
  --acceptance-evidence "Executed acceptance case A; final verification was present" \
  --regression-evidence "Executed regression case B; prior behavior remained intact"
```

The CLI runs metadata, structure, and local-reference validators with timeouts. The acceptance/regression evidence strings are human attestations; this command does not execute arbitrary Skill scripts or project-specific tests. Run those tests separately in a suitably isolated environment and report exactly what was run. Static checks and human notes do not prove live DSH behavior.

## 7. Approval: bind a human decision to the exact hash

```bash
python scripts/evolution_candidate.py approve \
  --proposal-id FPR-<proposal-id> \
  --approved-by "authorized-approver" \
  --allowed-root /path/to/approved/repository-root
```

The approval binds candidate hash, repository, destination, base commit/branch, and allowed roots. In-place approval also binds the candidate commit. Review the printed approval record. Any candidate or source change invalidates the approval.

## 8. Release and rollback

```bash
python scripts/evolution_candidate.py release --proposal-id FPR-<proposal-id>
python scripts/evolution_candidate.py rollback --release-id REL-<release-id>
```

In Worktree mode, release creates a Git release commit and fast-forwards the original local branch after rechecking the exact approval, clean repository state, destination, and hashes. In in-place mode, release fast-forwards the original branch to the already-approved, single candidate commit, but only when the original branch still points to the recorded baseline. It does **not** automatically push to a remote. Use your repository's normal reviewed push/PR process if remote publication is required. Rollback creates a guarded Git revert and refuses to overwrite subsequent changes; it also does not push remotely.

## 9. Observe outcomes and start the next cycle

After a real use, submit a new Observation with `evolution_intake.py`, linking the released version and run identifier only when known. Triage it and compare the outcome against the proposal's acceptance criteria. Do not claim improvement solely because static tests passed or a release succeeded.

## 10. Verify the release

When an observation is about a specific release, record the release id:

```bash
python scripts/evolution_intake.py \
  --report "The totals row now appears in the exported report" \
  --skill-id example-skill \
  --verifies-release REL-0123456789ab \
  --expected "Totals row is present" \
  --actual "Totals row was present" \
  --evidence-ref "run:post-release-001"
```

List released versions that have no matching verification observation:

```bash
python scripts/evolution_verify.py pending
```

A release is not closed by static checks or by the release itself. Inspect the verification observation: `outcome: success` means verified, `failure` means a regression, and `partial` / `observation` means still open.

## Data locations

| Record | Path |
|---|---|
| Observations | `workspace/evolution/observations/<skill-id>.jsonl` |
| Triage | `workspace/evolution/triage/<skill-id>.jsonl` |
| Diagnoses | `workspace/evolution/diagnoses/<skill-id>.jsonl` |
| Proposals | `workspace/evolution/proposals/<proposal-id>.json` |
| Candidates / evaluations / approvals | `workspace/evolution/candidates/<proposal-id>/` |
| Registered Git Skill sources and lifecycle events | `workspace/evolution/registry/skill-sources.json`, `events.jsonl` |
| Releases | `workspace/evolution/releases/<release-id>.json` |

These are Evolution-owned records and remain separate from legacy Factory `workspace/feedback` and `workspace/analysis` stores.

## Stop conditions

Stop and request review if Skill identity or ownership is unclear, evidence contains secrets/private data, the live baseline changed, the repository is dirty, a path crosses a symlink or allowed-root boundary, the candidate changes the Skill's mission, static checks fail, or approval no longer matches the candidate hash. For in-place mode, also stop when a live Agent may read the checkout, changes extend beyond the Skill path, or the candidate is not exactly one commit. Never force-push, force-reset, or bypass approval.
