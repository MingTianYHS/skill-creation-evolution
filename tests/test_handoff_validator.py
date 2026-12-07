"""Deterministic checks for the bundled Skill Creator Handoff validator."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VALIDATOR = ROOT / "skills" / "skill-creator" / "scripts" / "validate_handoff.py"


def valid_handoff():
    return {
        "schema_version": "1.0",
        "handoff_id": "HOF-CI-001",
        "skill_id": "example-skill",
        "name": "Example Skill",
        "initial_version": "1.0.0",
        "source_scope": "user",
        "source_path": "C:/Users/test/.agents/skills/example-skill",
        "baseline_hash": "a" * 64,
        "purpose": "Perform a repeatable example task.",
        "expected_behaviors": ["Produce a structured result."],
        "validation_evidence": [
            {
                "test": "positive trigger fixture",
                "outcome": "passed",
                "evidence_class": "fixture",
            }
        ],
        "known_limitations": ["Live host validation has not been run."],
        "created_at": "2026-12-06T12:00:00Z",
    }


class HandoffValidatorTests(unittest.TestCase):
    def run_validator(self, payload):
        with tempfile.TemporaryDirectory() as tmp:
            handoff = Path(tmp) / "handoff.json"
            handoff.write_text(json.dumps(payload), encoding="utf-8")
            return subprocess.run(
                [sys.executable, str(VALIDATOR), "--handoff", str(handoff)],
                capture_output=True,
                text=True,
            )

    def test_valid_record_is_accepted(self):
        result = self.run_validator(valid_handoff())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_missing_required_property_is_rejected(self):
        payload = valid_handoff()
        del payload["purpose"]
        result = self.run_validator(payload)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("purpose", result.stderr + result.stdout)

    def test_unknown_property_is_rejected(self):
        payload = valid_handoff()
        payload["unexpected_field"] = "not part of the contract"
        result = self.run_validator(payload)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unexpected_field", result.stderr + result.stdout)


if __name__ == "__main__":
    unittest.main()
