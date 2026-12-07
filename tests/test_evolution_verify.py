"""Regression tests for release verification records and the pending query."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVOLUTION_SCRIPTS = ROOT / "skills" / "skill-evolution" / "scripts"
sys.dont_write_bytecode = True
sys.path.insert(0, str(EVOLUTION_SCRIPTS))

import evolution_intake  # noqa: E402
import evolution_triage  # noqa: E402
import evolution_verify  # noqa: E402


class ReleaseVerificationTests(unittest.TestCase):
    def test_pending_lists_only_unverified_released_skills(self):
        releases = [
            {"release_id": "REL-aaaaaaaaaaaa", "skill_id": "demo", "status": "released", "released_at": "2026-12-01T00:00:00Z"},
            {"release_id": "REL-bbbbbbbbbbbb", "skill_id": "demo", "status": "released", "released_at": "2026-12-02T00:00:00Z"},
            {"release_id": "REL-cccccccccccc", "skill_id": "demo", "status": "rolled_back", "released_at": "2026-12-03T00:00:00Z"},
        ]
        observations = [
            {"skill_id": "demo", "verifies_release": "REL-bbbbbbbbbbbb"},
            {"skill_id": "other", "verifies_release": "REL-aaaaaaaaaaaa"},
        ]

        pending = evolution_verify.pending_releases(releases, observations)
        self.assertEqual([item["release_id"] for item in pending], ["REL-aaaaaaaaaaaa"])

    def test_intake_records_a_release_verification(self):
        record = evolution_intake.build_observation(
            "The totals row now appears in the exported report",
            skill_id="demo",
            expected="Totals row is present",
            actual="Totals row was present",
            evidence_refs=["run:post-release-001"],
            version_id="1.0.0",
            run_id="run-001",
            verifies_release="REL-aaaaaaaaaaaa",
        )
        self.assertEqual(record["verifies_release"], "REL-aaaaaaaaaaaa")
        self.assertEqual(evolution_triage.validate_observation(record), [])

    def test_intake_rejects_malformed_release_id(self):
        with self.assertRaisesRegex(ValueError, "verifies_release"):
            evolution_intake.build_observation(
                "The totals row now appears",
                skill_id="demo",
                expected="Totals row is present",
                actual="Totals row was present",
                evidence_refs=["run:post-release-001"],
                version_id="1.0.0",
                run_id="run-001",
                verifies_release="REL-not-a-release",
            )

    def test_cli_accepts_pending_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            (workspace / "releases").mkdir()
            (workspace / "observations").mkdir()
            (workspace / "releases" / "release.json").write_text(
                json.dumps(
                    {
                        "release_id": "REL-aaaaaaaaaaaa",
                        "skill_id": "demo",
                        "status": "released",
                        "released_at": "2026-12-01T00:00:00Z",
                    }
                ),
                encoding="utf-8",
            )
            buffer = io.StringIO()
            with contextlib.redirect_stdout(buffer):
                code = evolution_verify.main(["pending", "--workspace", tmp])
            self.assertEqual(code, 0)
            self.assertIn("Pending release verification: 1", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
