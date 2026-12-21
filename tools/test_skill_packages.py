import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
POTETO = "tests/skills/poteto-mode/scripts"
RECAP = "tests/skills/pr-recap"


class SkillPackages(unittest.TestCase):
    def test_runtime_manifests(self):
        """D-1: And you are correct skill directories should only include scripts the skill uses at run time."""
        for directory in ("skills/poteto-mode/scripts", "skills/pr-recap/scripts/sketch"):
            with self.subTest(directory=directory):
                package = json.loads((ROOT / directory / "package.json").read_text())
                self.assertFalse(package.get("devDependencies"))
                self.assertTrue({"test", "typecheck"}.isdisjoint(package.get("scripts", {})))
                self.assertTrue((ROOT / directory / "bun.lock").is_file())

    def test_developer_commands(self):
        """D-2: Tools and other scrips should be in tools or other places that are not installed with npx skills"""
        workflow = (ROOT / ".github/workflows/lint.yml").read_text()
        gate = (ROOT / "tools/gate-check.sh").read_text()
        for directory, command in ((POTETO, "test"), (POTETO, "typecheck"), (RECAP, "test")):
            with self.subTest(directory=directory, command=command):
                scripts = json.loads((ROOT / directory / "package.json").read_text())["scripts"]
                self.assertIn(f"working-directory: {directory}\n        run: bun run {command}\n", workflow)
                self.assertIn(f" {directory} bun run {command}\n", gate)
                if command == "test":
                    self.assertEqual(scripts[command], "bun test ./")
                else:
                    self.assertEqual(scripts[command], "tsc --project tsconfig.source.json --noEmit --strict"
                                                       " && tsc --project tsconfig.json --noEmit --strict")
