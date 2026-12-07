"""Keep the shared validator copies byte-identical across the two Skill packages."""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CREATOR_SCRIPTS = ROOT / "skills" / "skill-creator" / "scripts"
EVOLUTION_SCRIPTS = ROOT / "skills" / "skill-evolution" / "scripts"
SHARED = ("common.py", "validate_skill.py", "validate_structure.py", "validate_references.py")


class ScriptParityTests(unittest.TestCase):
    def test_shared_script_copies_are_identical(self):
        for name in SHARED:
            creator = (CREATOR_SCRIPTS / name).read_bytes()
            evolution = (EVOLUTION_SCRIPTS / name).read_bytes()
            self.assertEqual(creator, evolution, name)


if __name__ == "__main__":
    unittest.main()
