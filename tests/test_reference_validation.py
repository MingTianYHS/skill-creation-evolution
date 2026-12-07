"""Checks that reference validation covers backticked support paths, not only Markdown links."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VALIDATOR = ROOT / "skills" / "skill-evolution" / "scripts" / "validate_references.py"


def run_validator(skill):
    return subprocess.run(
        [sys.executable, str(VALIDATOR), "--skill", str(skill)],
        capture_output=True,
        text=True,
    )


class ReferenceValidationTests(unittest.TestCase):
    def test_missing_backticked_support_path_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            skill = Path(tmp) / "demo-skill"
            (skill / "references").mkdir(parents=True)
            (skill / "SKILL.md").write_text(
                "---\nname: demo-skill\ndescription: demo\n---\n\nSee `references/missing.md`.\n",
                encoding="utf-8",
            )

            result = run_validator(skill)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("missing support path", result.stdout + result.stderr)

    def test_existing_backticked_support_path_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            skill = Path(tmp) / "demo-skill"
            (skill / "references").mkdir(parents=True)
            (skill / "references" / "present.md").write_text("# Present\n", encoding="utf-8")
            (skill / "SKILL.md").write_text(
                "---\nname: demo-skill\ndescription: demo\n---\n\nSee `references/present.md`.\n",
                encoding="utf-8",
            )

            result = run_validator(skill)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_fenced_code_backticked_path_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            skill = Path(tmp) / "demo-skill"
            (skill / "references").mkdir(parents=True)
            (skill / "SKILL.md").write_text(
                "---\nname: demo-skill\ndescription: demo\n---\n\n"
                "```bash\nsee `references/missing.md`\n```\n",
                encoding="utf-8",
            )

            result = run_validator(skill)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
