"""Regression tests for candidate preparation diagnostics and cleanup."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVOLUTION_SCRIPTS = ROOT / "skills" / "skill-evolution" / "scripts"

# Do not create __pycache__ inside the canonical Skill sources during tests.
sys.dont_write_bytecode = True
sys.path.insert(0, str(EVOLUTION_SCRIPTS))

import evolution_candidate  # noqa: E402


class CandidatePreparationTests(unittest.TestCase):
    def test_line_ending_only_difference_is_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source"
            candidate = Path(tmp) / "candidate"
            source.mkdir()
            candidate.mkdir()
            (source / "SKILL.md").write_bytes(b"line one\nline two\n")
            (candidate / "SKILL.md").write_bytes(b"line one\r\nline two\r\n")

            self.assertTrue(
                evolution_candidate._manifests_differ_only_by_line_endings(source, candidate)
            )

            (candidate / "SKILL.md").write_bytes(b"changed content\n")
            self.assertFalse(
                evolution_candidate._manifests_differ_only_by_line_endings(source, candidate)
            )

    def test_differing_manifest_paths_are_reported(self):
        base = [
            {"path": "SKILL.md", "sha256": "a" * 64},
            {"path": "references/format.md", "sha256": "b" * 64},
        ]
        candidate = [
            {"path": "SKILL.md", "sha256": "c" * 64},
            {"path": "references/format.md", "sha256": "b" * 64},
        ]
        self.assertEqual(
            evolution_candidate._differing_manifest_paths(base, candidate), ["SKILL.md"]
        )

    def test_failed_preparation_cleanup_removes_worktree_and_branch(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], check=True, capture_output=True, text=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.invalid"], check=True)
            (repo / "SKILL.md").write_text("---\nname: demo\ndescription: demo\n---\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "baseline"], check=True, capture_output=True, text=True)

            worktree = Path(tmp) / "candidate-worktree"
            branch = "sf/evolution/demo/FPR-test"
            subprocess.run(
                ["git", "-C", str(repo), "worktree", "add", "-b", branch, str(worktree), "HEAD"],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertTrue(worktree.exists())

            evolution_candidate._discard_candidate_artifacts(
                repo, "worktree", worktree, branch, "main"
            )

            self.assertFalse(worktree.exists())
            branches = subprocess.run(
                ["git", "-C", str(repo), "branch", "--list", branch],
                check=True,
                capture_output=True,
                text=True,
            ).stdout
            self.assertEqual(branches.strip(), "")


if __name__ == "__main__":
    unittest.main()
