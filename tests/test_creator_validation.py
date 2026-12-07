"""Verify that Skill Creator is independently validatable after installation."""

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CREATOR = ROOT / "skills" / "skill-creator"
SCRIPTS = CREATOR / "scripts"
SHARED = ("common.py", "validate_skill.py", "validate_structure.py", "validate_references.py")


class CreatorValidationTests(unittest.TestCase):
    def test_creator_package_includes_shared_validators(self):
        for name in SHARED:
            self.assertTrue((SCRIPTS / name).is_file(), name)

    def test_creator_package_includes_delivery_note(self):
        self.assertTrue((CREATOR / "templates" / "delivery-note.md").is_file())

    def test_creator_validators_accept_creator_package(self):
        commands = [
            [sys.executable, str(SCRIPTS / "validate_skill.py"), "--skill", str(CREATOR)],
            [
                sys.executable,
                str(SCRIPTS / "validate_structure.py"),
                "--skill",
                str(CREATOR),
                "--distributable",
            ],
            [sys.executable, str(SCRIPTS / "validate_references.py"), "--skill", str(CREATOR)],
        ]
        for command in commands:
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
