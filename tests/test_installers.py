"""Deterministic regression tests for the bundled installers."""

import hashlib
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CREATOR = ROOT / "skills" / "skill-creator"
EVOLUTION = ROOT / "skills" / "skill-evolution"

# Do not create __pycache__ inside the canonical Skill sources during tests.
sys.dont_write_bytecode = True


def load_module(name, path):
    directory = str(path.parent)
    sys.path.insert(0, directory)
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(directory)


creator_installer = load_module(
    "test_installer_creator", CREATOR / "scripts" / "install_skill_creator.py"
)
evolution_installer = load_module(
    "test_installer_evolution", EVOLUTION / "scripts" / "install_skill_evolution.py"
)


def digest(path):
    sha = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


class InstallerTests(unittest.TestCase):
    def install_both(self, root):
        creator_installer.install_package(str(CREATOR), str(root))
        evolution_installer.install_package(str(EVOLUTION), str(root))

    def test_install_both_skills_with_matching_contents(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "skills"
            self.install_both(root)

            for source, name in ((CREATOR, "skill-creator"), (EVOLUTION, "skill-evolution")):
                installed = root / name
                manifest = json.loads(
                    (installed / "PACKAGE-MANIFEST.json").read_text(encoding="utf-8")
                )
                self.assertEqual(manifest["package_id"], name)
                self.assertTrue(manifest["files"])
                for item in manifest["files"]:
                    source_file = source / item["path"]
                    installed_file = installed / item["path"]
                    self.assertTrue(installed_file.is_file(), item["path"])
                    self.assertEqual(
                        digest(installed_file), digest(source_file), item["path"]
                    )

    def test_second_install_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "skills"
            creator_installer.install_package(str(CREATOR), str(root))
            with self.assertRaisesRegex(ValueError, "refusing to overwrite"):
                creator_installer.install_package(str(CREATOR), str(root))

    def test_manifest_detects_tampering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "skills"
            creator_installer.install_package(str(CREATOR), str(root))
            target = root / "skill-creator" / "SKILL.md"
            target.write_text(
                target.read_text(encoding="utf-8") + "\n", encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "hash-mismatched"):
                creator_installer.verify_package(root / "skill-creator")

    def test_creator_installer_requires_handoff_validator(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "skill-creator"
            shutil.copytree(CREATOR, source)
            (source / "scripts" / "validate_handoff.py").unlink()
            with self.assertRaisesRegex(ValueError, "validate_handoff.py"):
                creator_installer.verify_package(source)

    def test_evolution_installer_requires_inventory_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "skill-evolution"
            shutil.copytree(EVOLUTION, source)
            (source / "scripts" / "evolution_inventory.py").unlink()
            with self.assertRaisesRegex(ValueError, "evolution_inventory.py"):
                evolution_installer.verify_package(source)


if __name__ == "__main__":
    unittest.main()
