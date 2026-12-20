"""Verify the inventory CLI against an isolated copy of tracked inputs."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools/integrations/inventory.py"
GATE = "pstack-gatekeeper"
WORKSHOP = "pstack-workshop"
PATCH = "skills/poteto-mode/scripts/no-mistakes/anyharness.patch"
WRAPPER = "skills/poteto-mode/scripts/no-mistakes.py"
WORKSHOP_LOCK = "skills/workshop/scripts/workshop/package-lock.json"
GATE_META = "skills/poteto-mode/scripts/no-mistakes/build-inputs.json"
WORKSHOP_META = "skills/workshop/scripts/build-inputs.json"


def cli(root, *args):
    return subprocess.run([sys.executable, str(SCRIPT), "--root", str(root), *args], capture_output=True)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class InventoryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.template = Path(cls.temp.name) / "template"
        result = cli(ROOT)
        if result.returncode:
            raise RuntimeError(result.stderr.decode())
        cls.baseline = json.loads(result.stdout)
        paths = {GATE_META, WORKSHOP_META, "README.md"}
        for component in cls.baseline["components"].values():
            paths.update(component["inputs"]["files"])
            paths.update(component["evidence"]["files"])
        for name in paths:
            destination = cls.template / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, destination)
        subprocess.run(["git", "init", "-q", str(cls.template)], check=True)
        subprocess.run(["git", "add", "."], cwd=cls.template, check=True)

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name) / "checkout"
        shutil.copytree(self.template, self.root)

    def read(self):
        result = cli(self.root)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        return json.loads(result.stdout)["components"]

    def assert_recipe_changes(self, component):
        old = self.baseline["components"]
        new = self.read()
        unaffected = WORKSHOP if component == GATE else GATE
        self.assertNotEqual(old[component]["recipe_sha256"], new[component]["recipe_sha256"])
        self.assertEqual(old[unaffected]["recipe_sha256"], new[unaffected]["recipe_sha256"])

    def mutate(self, name, original, replacement):
        path = self.root / name
        text = path.read_text()
        self.assertIn(original, text)
        path.write_text(text.replace(original, replacement, 1))

    def test_canonical_repeat_and_content(self):
        first = cli(self.root)
        second = cli(self.root)
        self.assertEqual(first.returncode, 0, first.stderr.decode())
        self.assertEqual(first.stdout, second.stdout)
        self.assertEqual(json.loads(first.stdout), self.baseline)
        components = self.read()
        for key, component in components.items():
            inputs = component["inputs"]
            self.assertEqual(inputs["component"], key)
            self.assertEqual(component["recipe_sha256"], digest(inputs))
            for path, expected in inputs["files"].items():
                self.assertFalse(Path(path).is_absolute())
                self.assertEqual(expected, hashlib.sha256((self.root / path).read_bytes()).hexdigest())
            self.assertEqual(set(component["targets"]), {"linux-amd64", "darwin-arm64"})
            for record in component["targets"].values():
                for mode, identity in record["identities"].items():
                    expected = digest({"schema_version": 1, "recipe_sha256": component["recipe_sha256"],
                                       "target": record["target"], "build_mode": mode})
                    self.assertEqual(identity, {"input_sha256": expected, "build_id": expected[:24]})
                self.assertNotEqual(record["identities"]["local"], record["identities"]["prebuilt"])
                self.assertTrue(record["unresolved"])
        self.assertIn(PATCH, components[GATE]["inputs"]["files"])
        self.assertIn(WORKSHOP_LOCK, components[WORKSHOP]["inputs"]["files"])
        for path in (WORKSHOP_LOCK, "tests/workshop/package-lock.json"):
            packages = json.loads((self.root / path).read_text())["packages"]
            expected = {name: {"version": value["version"], "url": value["resolved"], "integrity": value["integrity"]}
                        for name, value in packages.items() if name}
            self.assertEqual(components[WORKSHOP]["evidence"]["npm_tarballs"][path], expected)

    def test_patch_changes_gate_recipe(self):
        with (self.root / PATCH).open("a") as output:
            output.write("\n")
        self.assert_recipe_changes(GATE)

    def test_recipe_changes_workshop(self):
        with (self.root / "skills/workshop/scripts/workshop/build.mjs").open("a") as output:
            output.write("\n")
        self.assert_recipe_changes(WORKSHOP)

    def test_toolchain_changes_gate_recipe(self):
        version = self.baseline["components"][GATE]["inputs"]["toolchain"]["go"]
        self.mutate(".github/workflows/integration-build.yml", f'go-version: "{version}"',
                    f'go-version: "{version.rsplit(".", 1)[0]}.99999"')
        self.assert_recipe_changes(GATE)

    def test_lock_changes_workshop_recipe(self):
        with (self.root / WORKSHOP_LOCK).open("a") as output:
            output.write("\n")
        self.assert_recipe_changes(WORKSHOP)

    def test_promotion_and_untracked_outputs_do_not_change_inventory(self):
        with (self.root / "README.md").open("a") as output:
            output.write("\nmore documentation\n")
        for path in (GATE_META, WORKSHOP_META):
            (self.root / path).write_text("{}")
        release = self.root / "skills/poteto-mode/scripts/no-mistakes/releases.json"
        release.write_text("{}")
        subprocess.run(["git", "add", str(release)], cwd=self.root, check=True)
        (self.root / "skills/workshop/scripts/workshop/untracked.mjs").write_text("unexpected cache file")
        self.assertEqual(self.read(), self.baseline["components"])
        failure = cli(self.root, "--check")
        self.assertNotEqual(failure.returncode, 0)
        self.assertIn(b"Stale", failure.stderr)
        self.assertEqual(cli(self.root, "--write").returncode, 0)
        self.assertEqual(cli(self.root, "--check").returncode, 0)

    def test_shipped_document_changes_workshop_recipe(self):
        with (self.root / "skills/workshop/references/grilling.md").open("a") as output:
            output.write("\n")
        self.assert_recipe_changes(WORKSHOP)

    def test_invalid_pins_and_lock_fail_closed(self):
        revision = self.baseline["components"][GATE]["inputs"]["source"]["revision"]
        self.mutate(WRAPPER, f'REV = "{revision}"', 'REV = "main"')
        self.assertNotEqual(cli(self.root).returncode, 0)
        shutil.copyfile(self.template / WRAPPER, self.root / WRAPPER)
        lock = self.root / WORKSHOP_LOCK
        data = json.loads(lock.read_text())
        data["packages"]["node_modules/lavish-axi"]["integrity"] = "sha512-wrong"
        lock.write_text(json.dumps(data))
        self.assertNotEqual(cli(self.root).returncode, 0)

    def test_missing_pin_and_ambiguous_target_fail(self):
        version = self.baseline["components"][GATE]["inputs"]["toolchain"]["go"]
        self.mutate(".github/workflows/integration-build.yml", f'go-version: "{version}"', 'go-version: "latest"')
        self.assertNotEqual(cli(self.root).returncode, 0)
        shutil.copyfile(self.template / ".github/workflows/integration-build.yml",
                        self.root / ".github/workflows/integration-build.yml")
        path = self.root / "tools/integrations/toolchain-lock.json"
        data = json.loads(path.read_text())
        data["targets"]["linux-x86_64"] = data["targets"].pop("linux-amd64")
        path.write_text(json.dumps(data))
        self.assertNotEqual(cli(self.root).returncode, 0)


if __name__ == "__main__":
    unittest.main()
