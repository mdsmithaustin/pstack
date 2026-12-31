"""Verify the inventory CLI against an isolated copy of tracked inputs."""
import base64
import hashlib
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = "tools/integrations/inventory.py"
GATE = "pstack-gatekeeper"
CONTRACT = "skills/poteto-mode/scripts/no-mistakes/gatekeeper.json"
WRAPPER = "skills/poteto-mode/scripts/no-mistakes.py"
PREPARATION_FILES = {
    GATE: (WRAPPER, "skills/poteto-mode/scripts/no-mistakes/managed.py", "skills/poteto-mode/scripts/no-mistakes/LICENSE"),
}
TEST_LOCK = "tests/workshop/package-lock.json"
TOOLCHAIN = "tools/integrations/toolchain-lock.json"
PARSER_DIR = "tools/integrations/pyyaml/"
GATE_META = "skills/poteto-mode/scripts/no-mistakes/build-inputs.json"


def cli(root, *args):
    return subprocess.run([sys.executable, str(root / SCRIPT), *args], capture_output=True)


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
        tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")
        cls.parser_files = {name for name in tracked if name.startswith(PARSER_DIR)}
        cls.personas = {"agents/poteto-agent.md", "agents/comment-sicko.md"}
        cls.figma = {name for name in tracked if name.startswith("skills/poteto-mode/scripts/figma/")}
        cls.figma.add("skills/poteto-mode/scripts/figma.mjs")
        paths = {GATE_META, "CONTRIBUTING.md", SCRIPT} | cls.personas | cls.figma
        for files in PREPARATION_FILES.values():
            paths.update(files)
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

    def assert_rejected(self, message):
        result = cli(self.root)
        self.assertEqual(result.returncode, 1)
        self.assertIn(message, result.stderr)

    def assert_recipe_changes(self, component):
        old = self.baseline["components"]
        new = self.read()
        self.assertNotEqual(old[component]["recipe_sha256"], new[component]["recipe_sha256"])
        for target in ("linux-amd64", "linux-arm64", "darwin-arm64"):
            for mode in ("local", "prebuilt"):
                before = old[component]["targets"][target]["identities"][mode]
                after = new[component]["targets"][target]["identities"][mode]
                self.assertNotEqual(before["input_sha256"], after["input_sha256"])
                self.assertNotEqual(before["build_id"], after["build_id"])

    def mutate(self, name, original, replacement):
        path = self.root / name
        text = path.read_text()
        self.assertIn(original, text)
        path.write_text(text.replace(original, replacement, 1))

    def test_inventory_and_regenerated_sources_match_upstream_pins(self):
        wrapper = runpy.run_path(str(self.root / WRAPPER))
        sources = {
            GATE: {"revision": wrapper["REV"], "sha256": wrapper["SHA256"],
                   "url": wrapper["RELEASE"] + "/" + wrapper["CONTRACT"]["source"]["name"]},
        }
        components = self.read()
        path = GATE_META
        (self.root / path).unlink()
        result = cli(self.root, "--write")
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        key, path = GATE, GATE_META
        self.assertEqual(components[key]["inputs"]["source"], sources[key])
        metadata = json.loads((self.root / path).read_text())
        self.assertEqual(metadata["inputs"]["source"], sources[key])

    def assert_component_metadata(self, key, record):
        products = {
            GATE: {"name": "PStack Gatekeeper", "upstream": "kunchenguid/no-mistakes"},
        }
        runtimes = {GATE: {"python": ">=3.14"}}
        toolchains = {
            GATE: {"go": "1.27.5", "retained_go": "go1.27.5", "python": "3.14"},
        }
        self.assertEqual(record["product"], products[key])
        inputs = record["inputs"]
        self.assertIs(type(inputs["schema_version"]), int)
        self.assertEqual(inputs["schema_version"], 1)
        self.assertEqual(inputs["toolchain"], toolchains[key])
        self.assertIs(type(inputs["packaging_revision"]), int)
        self.assertEqual(inputs["packaging_revision"], 1)
        self.assertEqual(inputs["runtime"], runtimes[key])
        for path in PREPARATION_FILES[key]:
            self.assertEqual(inputs["files"][path], hashlib.sha256((self.root / path).read_bytes()).hexdigest())
        gaps = json.loads((self.root / TOOLCHAIN).read_text())["unresolved"]
        expected = sorted(gaps["common"] + gaps[key])
        self.assertEqual(record["targets"]["linux-amd64"]["unresolved"], expected)
        self.assertEqual(record["targets"]["linux-arm64"]["unresolved"], expected + ["OS baseline"])
        self.assertEqual(record["targets"]["darwin-arm64"]["unresolved"], expected + ["OS baseline"])

    def test_canonical_repeat_and_content(self):
        first = cli(self.root)
        second = cli(self.root)
        self.assertEqual(first.returncode, 0, first.stderr.decode())
        self.assertEqual(first.stdout, second.stdout)
        inventory = json.loads(first.stdout)
        self.assertEqual(inventory, self.baseline)
        self.assertIs(type(inventory["schema_version"]), int)
        self.assertEqual(inventory["schema_version"], 1)
        canonical = json.dumps(self.baseline, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        self.assertEqual(first.stdout, canonical.encode("utf-8") + b"\n")
        components = self.read()
        self.assertEqual(components[GATE]["evidence"]["tools"], {"skills": "1.11.0", "node": "26.13.1"})
        for key, component in components.items():
            self.assert_component_metadata(key, component)
            inputs = component["inputs"]
            self.assertEqual(inputs["component"], key)
            self.assertEqual(component["recipe_sha256"], digest(inputs))
            for path, expected in inputs["files"].items():
                self.assertFalse(Path(path).is_absolute())
                self.assertEqual(expected, hashlib.sha256((self.root / path).read_bytes()).hexdigest())
            platforms = {
                "linux-amd64": {"os": "linux", "arch": "amd64", "baseline": "ubuntu-24.04"},
                "linux-arm64": {"os": "linux", "arch": "arm64", "baseline": None},
                "darwin-arm64": {"os": "darwin", "arch": "arm64", "baseline": None},
            }
            self.assertEqual(set(component["targets"]), set(platforms))
            for name, target in platforms.items():
                record = component["targets"][name]
                self.assertEqual(record["target"], target)
                self.assertEqual(set(record["identities"]), {"local", "prebuilt"})
                for mode, identity in record["identities"].items():
                    expected = digest({"schema_version": 1, "recipe_sha256": component["recipe_sha256"],
                                       "target": target, "build_mode": mode})
                    self.assertEqual(identity, {"input_sha256": expected, "build_id": expected[:24]})
                self.assertNotEqual(record["identities"]["local"], record["identities"]["prebuilt"])
                self.assertTrue(record["unresolved"])
        self.assertIn(CONTRACT, components[GATE]["inputs"]["files"])
        self.assertFalse(self.figma.difference(components[GATE]["evidence"]["files"]))
        path = TEST_LOCK
        packages = json.loads((self.root / path).read_text())["packages"]
        expected = {name: {"version": value["version"], "url": value["resolved"], "integrity": value["integrity"]}
                    for name, value in packages.items() if name}
        self.assertEqual(components[GATE]["evidence"]["npm_tarballs"][path], expected)

    def test_generator_is_only_evidence(self):
        with (self.root / SCRIPT).open("a") as output:
            output.write("\n")
        for key, component in self.read().items():
            original = self.baseline["components"][key]
            self.assertEqual(component["inputs"], original["inputs"])
            self.assertEqual(component["targets"], original["targets"])
            files = component["evidence"]["files"]
            self.assertFalse(self.personas.difference(files))
            self.assertNotEqual(files[SCRIPT], original["evidence"]["files"][SCRIPT])
        self.assertEqual(cli(self.root, "--check").returncode, 0)

    def test_checkout_override_is_rejected(self):
        self.assertEqual(cli(self.root, "--root", str(ROOT)).returncode, 2)

    def test_missing_direct_declarations_with_surviving_tarballs(self):
        path, group, name = TEST_LOCK, "devDependencies", "playwright"
        with self.subTest(name=name):
            manifest = Path(path).with_name("package.json")
            data = json.loads((self.template / manifest).read_text())
            lock = json.loads((self.template / path).read_text())
            del data[group][name]
            del lock["packages"][""][group][name]
            (self.root / manifest).write_text(json.dumps(data))
            (self.root / path).write_text(json.dumps(lock))
            self.assert_rejected(b"Missing direct pins")
            for file in (manifest, path):
                shutil.copyfile(self.template / file, self.root / file)

    def test_null_direct_pin_without_locked_package(self):
        path, group, name = TEST_LOCK, "devDependencies", "playwright"
        with self.subTest(path=path):
            manifest = Path(path).with_name("package.json")
            data = json.loads((self.template / manifest).read_text())
            lock = json.loads((self.template / path).read_text())
            data[group][name] = lock["packages"][""][group][name] = None
            del lock["packages"]["node_modules/" + name]
            del lock["packages"]["node_modules/playwright-core"]
            (self.root / manifest).write_text(json.dumps(data))
            (self.root / path).write_text(json.dumps(lock))
            self.assert_rejected(b"Expected exact locked version")
            for file in (manifest, path):
                shutil.copyfile(self.template / file, self.root / file)

    def test_independent_optional_root_pins(self):
        path, name = TEST_LOCK, "playwright-core"
        manifest = Path(path).with_name("package.json")
        data = json.loads((self.template / manifest).read_text())
        lock = json.loads((self.template / path).read_text())
        packages = lock["packages"]
        version = packages["node_modules/" + name]["version"]
        for pin in (None, "latest", "^" + version, "99.0.0", version):
            with self.subTest(path=path, pin=pin):
                data["optionalDependencies"] = packages[""]["optionalDependencies"] = {name: pin}
                (self.root / manifest).write_text(json.dumps(data))
                (self.root / path).write_text(json.dumps(lock))
                if pin == version:
                    self.read()
                else:
                    self.assert_rejected(b"Expected exact locked version")
        del packages[""]["optionalDependencies"]
        (self.root / path).write_text(json.dumps(lock))
        self.assert_rejected(b"Manifest and lock disagree")
        data["optionalDependencies"] = packages[""]["optionalDependencies"] = {"absent-package": "1.0.0"}
        (self.root / manifest).write_text(json.dumps(data))
        (self.root / path).write_text(json.dumps(lock))
        self.assert_rejected(b"Expected exact locked version")
        for file in (manifest, path):
            shutil.copyfile(self.template / file, self.root / file)

    def test_runner_engines_match_reviewed_node_versions(self):
        reviewed = {"node": ">=24.11.0"}
        path = TEST_LOCK
        manifest_path = Path(path).with_name("package.json")
        manifest = json.loads((self.template / manifest_path).read_text())
        lock = json.loads((self.template / path).read_text())
        root = lock["packages"][""]
        manifest["engines"] = root["engines"] = reviewed
        (self.root / manifest_path).write_text(json.dumps(manifest))
        (self.root / path).write_text(json.dumps(lock))
        self.read()

        del manifest["engines"], root["engines"]
        valid = {"engines": reviewed}
        invalid = [
            ({}, valid), (valid, {}), ({"engines": {}}, valid),
            (valid, {"engines": {"node": ">=20"}}),
            (valid, {"engines": {**reviewed, "npm": ">=10"}}),
        ]
        for value in (None, {}, [], {"node": None}, {"node": "*"}, {"node": ">=20"}):
            invalid.append(({"engines": value}, {"engines": value}))
        for declared, locked in invalid:
            with self.subTest(path=path, declared=declared, locked=locked):
                (self.root / manifest_path).write_text(json.dumps(manifest | declared))
                lock["packages"][""] = root | locked
                (self.root / path).write_text(json.dumps(lock))
                for mode in ("--write", "--check"):
                    result = cli(self.root, mode)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(b"engines", result.stderr)
                    self.assertEqual((self.root / GATE_META).read_bytes(), (self.template / GATE_META).read_bytes())
        for file in (manifest_path, path):
            shutil.copyfile(self.template / file, self.root / file)

    def test_root_pin_groups_require_exact_locked_versions_and_agree(self):
        absent = object()
        path, dependency = TEST_LOCK, "playwright-core"
        manifest_path = Path(path).with_name("package.json")
        original_lock = json.loads((self.template / path).read_text())
        version = original_lock["packages"]["node_modules/" + dependency]["version"]
        for group in ("dependencies", "devDependencies", "optionalDependencies", "peerDependencies"):
            for name, manifest_pin, lock_pin, message in (
                    ("left-pad", "latest", "latest", b"Expected exact locked version"),
                    ("left-pad", "1.3.0", "1.3.0", b"Expected exact locked version"),
                    (dependency, None, None, b"Expected exact locked version"),
                    (dependency, "^" + version, "^" + version, b"Expected exact locked version"),
                    (dependency, "99.0.0", "99.0.0", b"Expected exact locked version"),
                    (dependency, version, absent, b"Manifest and lock disagree"),
                    (dependency, absent, version, b"Manifest and lock disagree"),
                    (dependency, version, "99.0.0", b"Manifest and lock disagree"),
                    (dependency, version, version, None)):
                with self.subTest(path=path, group=group, name=name,
                                  manifest="<absent>" if manifest_pin is absent else manifest_pin,
                                  locked="<absent>" if lock_pin is absent else lock_pin):
                    manifest = json.loads((self.template / manifest_path).read_text())
                    lock = json.loads((self.template / path).read_text())
                    if manifest_pin is not absent:
                        manifest.setdefault(group, {})[name] = manifest_pin
                    if lock_pin is not absent:
                        lock["packages"][""].setdefault(group, {})[name] = lock_pin
                    (self.root / manifest_path).write_text(json.dumps(manifest))
                    (self.root / path).write_text(json.dumps(lock))
                    if message is None:
                        self.read()
                    else:
                        self.assert_rejected(message)
        for file in (manifest_path, path):
            shutil.copyfile(self.template / file, self.root / file)

    def test_unlocked_root_peers_block_metadata_and_optional_override(self):
        path, dependency = TEST_LOCK, "playwright-core"
        manifest_path = Path(path).with_name("package.json")
        data = json.loads((self.template / manifest_path).read_text())
        lock = json.loads((self.template / path).read_text())
        root = lock["packages"][""]
        data["peerDependencies"] = root["peerDependencies"] = {"left-pad": "latest"}
        (self.root / manifest_path).write_text(json.dumps(data))
        (self.root / path).write_text(json.dumps(lock))
        for mode in ("--write", "--check"):
            with self.subTest(path=path, mode=mode):
                result = cli(self.root, mode)
                self.assertEqual(result.returncode, 1)
                self.assertIn(b"Expected exact locked version: left-pad", result.stderr)
                self.assertEqual((self.root / GATE_META).read_bytes(), (self.template / GATE_META).read_bytes())
        metadata = GATE_META
        shutil.copyfile(self.template / metadata, self.root / metadata)
        pin = lock["packages"]["node_modules/" + dependency]["version"]
        data["peerDependencies"] = root["peerDependencies"] = {dependency: pin}
        data["optionalDependencies"] = root["optionalDependencies"] = {dependency: pin}
        (self.root / manifest_path).write_text(json.dumps(data))
        (self.root / path).write_text(json.dumps(lock))
        with self.subTest(path=path, conflict=True):
            self.assert_rejected(b"Optional declarations override direct pins")
        for file in (manifest_path, path):
            shutil.copyfile(self.template / file, self.root / file)

    def test_root_peer_metadata_agrees_without_waiving_pins(self):
        path, dependency = TEST_LOCK, "playwright-core"
        manifest_path = Path(path).with_name("package.json")
        manifest = json.loads((self.template / manifest_path).read_text())
        lock = json.loads((self.template / path).read_text())
        root = lock["packages"][""]
        version = lock["packages"]["node_modules/" + dependency]["version"]
        manifest["peerDependencies"] = root["peerDependencies"] = {dependency: version}
        manifest["peerDependenciesMeta"] = {dependency: {"optional": True}}
        (self.root / manifest_path).write_text(json.dumps(manifest))
        (self.root / path).write_text(json.dumps(lock))
        with self.subTest(path=path, agreement=False):
            self.assert_rejected(b"Manifest and lock disagree")
        for declared, locked in ((True, 1), (1, True), (False, 0), (0, False), (False, False), (True, True)):
            with self.subTest(path=path, declared=declared, locked=locked):
                manifest["peerDependenciesMeta"] = {dependency: {"optional": declared}}
                root["peerDependenciesMeta"] = {dependency: {"optional": locked}}
                (self.root / manifest_path).write_text(json.dumps(manifest))
                (self.root / path).write_text(json.dumps(lock))
                if declared is locked:
                    self.read()
                else:
                    self.assert_rejected(b"Manifest and lock disagree")
        manifest["peerDependencies"] = root["peerDependencies"] = {"left-pad": "1.3.0"}
        manifest["peerDependenciesMeta"] = root["peerDependenciesMeta"] = {"left-pad": {"optional": True}}
        (self.root / manifest_path).write_text(json.dumps(manifest))
        (self.root / path).write_text(json.dumps(lock))
        with self.subTest(path=path, absent_optional_peer=True):
            self.assert_rejected(b"Expected exact locked version: left-pad")
        for file in (manifest_path, path):
            shutil.copyfile(self.template / file, self.root / file)

    def test_optional_root_peers_preserve_required_platform_paths(self):
        """R56 reproduced when an optional Linux esbuild peer was required on Darwin."""
        binaries = {}
        for suffix, platform, cpu in (("linux-x64", "linux", "x64"), ("darwin-arm64", "darwin", "arm64")):
            binaries["node_modules/@esbuild/" + suffix] = {
                "version": "1.0.0", "os": [platform], "cpu": [cpu],
                "resolved": f"https://registry.npmjs.org/@esbuild/{suffix}/-/{suffix}-1.0.0.tgz",
                "integrity": "sha512-" + base64.b64encode(hashlib.sha512(suffix.encode()).digest()).decode(),
            }
        path = TEST_LOCK
        manifest_path = Path(path).with_name("package.json")
        for name in ("@esbuild/linux-x64", "@esbuild/darwin-arm64"):
            key = "node_modules/" + name
            version = binaries[key]["version"]
            for optional, group in ((True, None), (False, None), (True, "dependencies"), (True, "devDependencies")):
                with self.subTest(path=path, peer=name, optional=optional, group=group):
                    manifest = json.loads((self.template / manifest_path).read_text())
                    lock = json.loads((self.template / path).read_text())
                    lock["packages"][key] = binaries[key]
                    for root in (manifest, lock["packages"][""]):
                        root["peerDependencies"] = {name: version}
                        root["peerDependenciesMeta"] = {name: {"optional": optional}}
                        if group:
                            root.setdefault(group, {})[name] = version
                    (self.root / manifest_path).write_text(json.dumps(manifest))
                    (self.root / path).write_text(json.dumps(lock))
                    if optional and group is None:
                        tarballs = self.read()[GATE]["evidence"]["npm_tarballs"]
                        self.assertEqual(tarballs[path][key]["version"], version)
                    else:
                        self.assert_rejected(f"Incompatible platform for {key}".encode())
        for file in (manifest_path, path):
            shutil.copyfile(self.template / file, self.root / file)

    def test_optional_dependencies_and_required_platforms(self):
        """R-1 "Reject floating refs, ambiguous targets and unverified inputs." """
        path, name = TEST_LOCK, "playwright-core"
        lock = self.root / path
        original = lock.read_bytes()
        for change in ({"optionalDependencies": {"left-pad": "latest"}},
                       {"optionalDependencies": {name: "99.0.0"}},
                       {"os": ["linux"]}, {"os": ["!linux"]},
                       {"cpu": ["x64"]}, {"cpu": "arm64"}, {"libc": ["musl"]}):
            data = json.loads(original)
            data["packages"]["node_modules/" + name].update(change)
            lock.write_text(json.dumps(data))
            for args in ((), ("--write",), ("--check",)):
                with self.subTest(path=path, change=change, args=args):
                    result = cli(self.root, *args)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(name.encode(), result.stderr)
                    self.assertEqual((self.root / GATE_META).read_bytes(), (self.template / GATE_META).read_bytes())
        data = json.loads(original)
        data["packages"]["node_modules/" + name].update(os=["linux", "darwin"], cpu=["!ia32"])
        lock.write_text(json.dumps(data))
        self.read()
        lock.write_bytes(original)

    def test_platform_requirements_follow_dependency_paths(self):
        """R-1 "Reject floating refs, ambiguous targets and unverified inputs." """
        lock = self.root / TEST_LOCK
        manifest = lock.with_name("package.json")
        data = json.loads(lock.read_text())
        packages = data["packages"]
        packages["node_modules/playwright-core"].update(optional=True, os=["linux"])
        lock.write_text(json.dumps(data))
        self.assert_rejected(b"playwright-core")
        playwright = packages["node_modules/playwright"]
        playwright["optionalDependencies"] = playwright.pop("dependencies")
        lock.write_text(json.dumps(data))
        self.read()
        manifest.write_text(json.dumps(json.loads(manifest.read_text()) | {"os": ["linux"]}))
        self.assert_rejected(b"root")

    def test_integration_imports_and_invocation_policy_are_evidence_only(self):
        """At 2c6b7afa these files could change without affecting the inventory."""
        original = self.baseline["components"]
        for path, owners in (("tools/check_external_pins.py", (GATE,)),
                             ("tools/skill-scan/scan.py", (GATE,)),
                             ("skills/gatekeeper/agents/openai.yaml", (GATE,))):
            with self.subTest(path=path):
                source = self.root / path
                contents = source.read_bytes()
                source.write_bytes(contents + b"\n")
                components = self.read()
                for owner in owners:
                    files = components[owner]["evidence"]["files"]
                    self.assertEqual(files[path], hashlib.sha256(source.read_bytes()).hexdigest())
                    files[path] = original[owner]["evidence"]["files"][path]
                self.assertEqual(components, original)
                source.write_bytes(contents)

    def test_missing_transitive_packages(self):
        path, name = TEST_LOCK, "playwright-core"
        with self.subTest(name=name):
            data = json.loads((self.template / path).read_text())
            del data["packages"]["node_modules/" + name]
            (self.root / path).write_text(json.dumps(data))
            dependency = name.rpartition("node_modules/")[2]
            self.assert_rejected(f"Unresolved {dependency}".encode())
            shutil.copyfile(self.template / path, self.root / path)

    def test_competing_npm_shrinkwrap_blocks_inventory(self):
        path, dependency = TEST_LOCK, "playwright-core"
        shrinkwrap = (self.root / path).with_name("npm-shrinkwrap.json")
        lock = json.loads((self.root / path).read_text())
        del lock["packages"]["node_modules/" + dependency]
        shrinkwrap.write_text(json.dumps(lock))
        subprocess.run(["git", "add", shrinkwrap], cwd=self.root, check=True)
        metadata = GATE_META
        (self.root / metadata).write_bytes(b"unchanged")
        for args in ((), ("--check",), ("--write",)):
            with self.subTest(path=path, args=args):
                result = cli(self.root, *args)
                self.assertEqual(result.returncode, 1)
                self.assertIn(str(shrinkwrap.relative_to(self.root)).encode(), result.stderr)
                self.assertEqual((self.root / GATE_META).read_bytes(), b"unchanged")
        subprocess.run(["git", "rm", "-q", "-f", shrinkwrap], cwd=self.root, check=True)

    def test_npm_inputs_must_be_tracked(self):
        directory = "tests/workshop"
        for filename in ("package.json", "package-lock.json"):
            path = f"{directory}/{filename}"
            with self.subTest(path=path):
                subprocess.run(["git", "rm", "--cached", path], cwd=self.root, check=True, capture_output=True)
                self.assertTrue((self.root / path).is_file())
                self.assert_rejected(b"Missing tracked inputs")
                subprocess.run(["git", "add", path], cwd=self.root, check=True)

    def test_gatekeeper_packaging_changes_only_gatekeeper_identities(self):
        """R-7: Changing a patch, build recipe, toolchain or lock changes the affected input digest."""
        for name, old, new in (("package-gatekeeper.py", "0.0.0-local", "0.0.1-local"),
                               ("bin/pstack-gatekeeper", "Choose one command", "Select one command")):
            with self.subTest(name=name):
                path = f"tools/integrations/gatekeeper/{name}"
                self.mutate(path, old, new)
                try:
                    self.assert_recipe_changes(GATE)
                    self.assertEqual(cli(self.root, "--check").returncode, 1)
                finally:
                    shutil.copyfile(self.template / path, self.root / path)

    def test_candidate_patches_change_gatekeeper_identities(self):
        """R-7: Changing a patch, build recipe, toolchain or lock changes the affected input digest."""
        paths = ("tools/integrations/candidate-wrapper.patch", "tools/integrations/gatekeeper.patch")
        before = self.read()
        for name in paths:
            with self.subTest(name=name):
                path = self.root / name
                contents = path.read_bytes()
                path.write_bytes(contents + b"\n")
                current = self.read()
                self.assertEqual(current[GATE]["inputs"]["files"][name], hashlib.sha256(path.read_bytes()).hexdigest())
                self.assertNotEqual(current[GATE]["targets"], before[GATE]["targets"])
                path.unlink()
                self.assert_rejected(name.encode())
                path.write_bytes(contents)

    def test_gatekeeper_build_inputs_are_required(self):
        """L-2 "Tools and other scrips should be in tools or other places that are not installed with npx skills"
        """
        build = Path("tools/integrations/gatekeeper")
        isolation = [build / name for name in ("isolate.py", "publication.patch", "storage.patch", "wrapper.patch")]
        isolation.append("tests" / build / "fixtures.patch")
        for name in (*isolation, build / "package-gatekeeper.py", build / "bin/pstack-gatekeeper"):
            with self.subTest(name=name):
                path = self.root / name
                contents = path.read_bytes()
                if name in isolation:
                    path.write_bytes(contents + b"\n")
                    self.assert_recipe_changes(GATE)
                path.unlink()
                self.assert_rejected(bytes(name))
                path.write_bytes(contents)

    def test_missing_candidate_patches_block_all_modes(self):
        for name in ("candidate-wrapper.patch", "gatekeeper.patch"):
            path = self.root / "tools/integrations" / name
            contents = path.read_bytes()
            path.unlink()
            for args in ((), ("--check",), ("--write",)):
                with self.subTest(name=name, args=args):
                    result = cli(self.root, *args)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(name.encode(), result.stderr)
                    self.assertEqual((self.root / GATE_META).read_bytes(), (self.template / GATE_META).read_bytes())
            path.write_bytes(contents)

    def test_unrelated_workflow_scalars(self):
        '''I8-1 "Preserve the scalar text and check both examples across all modes."'''
        workflow = self.root / ".github/workflows/integration-build.yml"
        original = workflow.read_text()
        workflow.write_text(original + "      - run: 3.10\n        env: {VERSION: 3.10}\n")
        decode_workflow = runpy.run_path(str(self.root / SCRIPT))["decode_workflow"]
        decoded = decode_workflow(self.root)
        self.assertEqual(decoded["jobs"]["verify"]["steps"][-1], {"run": "3.10", "env": {"VERSION": "3.10"}})
        dated = {"run": "echo test", "env": {"START_DATE": "2026-01-01"}}
        for step, expected in (
                ("true", {"run": "true"}), ("'true'", {"run": "true"}), ("1.25", {"run": "1.25"}),
                ("echo test\n        env:\n          START_DATE: 2026-01-01", dated),
                ("echo test\n        env:\n          START_DATE: '2026-01-01'", dated)):
            workflow.write_text(original + f"      - run: {step}\n")
            with self.subTest(step=step):
                self.assertEqual(decode_workflow(self.root)["jobs"]["verify"]["steps"][-1], expected)
            for args in ((), ("--check",), ("--write",)):
                with self.subTest(step=step, args=args):
                    result = cli(self.root, *args)
                    self.assertEqual(result.returncode, 0, result.stderr.decode())
                    if not args:
                        components = json.loads(result.stdout)["components"]
                        for name, baseline in self.baseline["components"].items():
                            self.assertEqual(components[name]["targets"], baseline["targets"])
                    self.assertEqual((self.root / GATE_META).read_bytes(), (self.template / GATE_META).read_bytes())

    def test_workflow_pin_checks_with_plain_scalars(self):
        '''I8-2 "Keep the existing duplicate-key and required-pin checks."'''
        workflow = self.root / ".github/workflows/integration-build.yml"
        original = workflow.read_text() + "      - run: true\n"
        pin = 'python-version: "3.14"'
        for content, error in (
                (original.replace(pin, "python-version: 3.14"), b"Expected one pin for python-version"),
                (original.replace(pin, pin + "\n          " + pin), b"Expected one pin per workflow key"),
                (original + "      - uses: vendor/action@main\n", b"Expected full commit for vendor/action")):
            workflow.write_text(content)
            for args in ((), ("--check",), ("--write",)):
                with self.subTest(error=error, args=args):
                    result = cli(self.root, *args)
                    self.assertEqual(result.returncode, 1, result.stderr.decode())
                    self.assertIn(error, result.stderr)
                    self.assertEqual((self.root / GATE_META).read_bytes(), (self.template / GATE_META).read_bytes())

    def test_inventory_test_prerequisites(self):
        self.assertIs(self.baseline["components"][GATE]["evidence"]["test_prerequisites_documented"], True,
                      "The test tier must name Git and Python and link to the inventory prerequisites")
        link = "[inventory prerequisites](tools/integrations/README.md)"
        for text, expected in (
                (f"The test tier needs Git and Python. See {link}.", True),
                (f"<!-- The test tier --> needs Git and Python. See {link}.", False),
                (f"The test tier needs <!-- Git and Python. --> See {link}.", False),
                (f"The test tier needs Git and Python. <!-- See {link}. -->", False),
                (f"The test tier needs Python. <!-- Install Git.\nSee {link}. -->", False)):
            with self.subTest(text=text):
                (self.root / "CONTRIBUTING.md").write_text(text)
                components = self.read()
                self.assertIs(components[GATE]["evidence"]["test_prerequisites_documented"], expected)

    def test_inventory_needs_only_git_and_python(self):
        '''Y-1 "My recommendation is to remove Ruby and use a pinned Python YAML library with explicit duplicate-key rejection and scalar handling."'''
        with tempfile.TemporaryDirectory() as tools:
            (Path(tools) / "git").symlink_to(shutil.which("git"))
            for args in ((), ("--write",), ("--check",)):
                with self.subTest(args=args):
                    result = subprocess.run([sys.executable, "-IBS", str(self.root / SCRIPT), *args],
                                            env={"PATH": tools}, capture_output=True)
                    self.assertEqual(result.returncode, 0, result.stderr.decode())
                    if not args:
                        self.assertEqual(json.loads(result.stdout), self.baseline)
                    self.assertEqual((self.root / GATE_META).read_bytes(), (self.template / GATE_META).read_bytes())

    def test_contributor_prerequisites_only_change_shared_evidence(self):
        """At 669abb6d removing a test prerequisite or its link left both evidence maps unchanged."""
        guide = self.root / "CONTRIBUTING.md"
        paragraph = "For the test\ntier install Git and Python.\nSee [setup](tools/integrations/README.md)."
        guide.write_text(paragraph)
        self.assertEqual(self.read(), self.baseline["components"])
        for missing in ("Git", "Python", "tools/integrations/README.md", "test\ntier"):
            with self.subTest(missing=missing):
                guide.write_text(paragraph.replace(missing, "other"))
                components = self.read()
                name = GATE
                evidence = components[name]["evidence"]
                self.assertIs(evidence["test_prerequisites_documented"], False)
                evidence["test_prerequisites_documented"] = True
                self.assertEqual(components, self.baseline["components"])
                for mode in ("--check", "--write"):
                    result = cli(self.root, mode)
                    self.assertEqual(result.returncode, 0, result.stderr.decode())
                    self.assertEqual((self.root / GATE_META).read_bytes(), (self.template / GATE_META).read_bytes())

    def test_distinct_workflow_job_ids_preserve_both_action_pins(self):
        workflow = self.root / ".github/workflows/integration-build.yml"
        original = workflow.read_text()
        pinned = "a" * 40
        for first, second in (("on", "yes"), ("yes", "on"), ("off", "no"), ("no", "off")):
            for ref in ("main", pinned):
                workflow.write_text(original +
                                    f"  {first}: {{uses: vendor/repo/.github/workflows/first.yml@{ref}}}\n"
                                    f"  {second}: {{uses: vendor/repo/.github/workflows/second.yml@{pinned}}}\n")
                for args in ((), ("--check",), ("--write",)):
                    with self.subTest(first=first, second=second, ref=ref, args=args):
                        result = cli(self.root, *args)
                        if ref == pinned:
                            self.assertEqual(result.returncode, 0, result.stderr.decode())
                        else:
                            self.assertEqual(result.returncode, 1)
                            self.assertIn(b"Expected full commit for vendor/repo/.github/workflows/first.yml", result.stderr)
                        self.assertEqual((self.root / GATE_META).read_bytes(), (self.template / GATE_META).read_bytes())

    def test_decoded_workflow_actions_in_all_modes(self):
        workflow = self.root / ".github/workflows/integration-build.yml"
        original = workflow.read_text()
        for addition, expected in (
                (r'      - "us\u0065s": vendor/action@main', 1),
                (r'  extra: {"us\u0065s": vendor/repo/.github/workflows/build.yml@main}', 1),
                (r'      - "us\u0065s": vendor/action@' + "a" * 40, 0),
                ("      # {uses: vendor/action@main}", 0),
                ("      - run: 'echo {uses: vendor/action@main}'", 0),
                ("      - run: |\n          echo example\n          uses: vendor/action@main", 0)):
            workflow.write_text(original + addition + "\n")
            for args in ((), ("--check",), ("--write",)):
                with self.subTest(addition=addition, args=args):
                    result = cli(self.root, *args)
                    self.assertEqual(result.returncode, expected, result.stderr.decode())
                    if expected:
                        self.assertIn(b"Expected full commit", result.stderr)
                    self.assertEqual((self.root / GATE_META).read_bytes(), (self.template / GATE_META).read_bytes())

    def test_added_workflow_action_requires_full_commit(self):
        """R-8: Reject floating refs, ambiguous targets and unverified inputs."""
        workflow = self.root / ".github/workflows/integration-build.yml"
        original = workflow.read_text()
        record = self.root / GATE_META
        before = record.read_bytes()
        for step in ("- uses: vendor/action@main", '- name: Extra\n        uses: "vendor/action@v1"',
                     "- {uses: vendor/action@latest}", "- 'uses': vendor/action"):
            with self.subTest(step=step):
                workflow.write_text(original + f"      {step}\n")
                for args in ((), ("--write",), ("--check",)):
                    result = cli(self.root, *args)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(b"Expected full commit", result.stderr)
                    self.assertEqual(record.read_bytes(), before)
        workflow.write_text(original + "      - uses: vendor/action@" + "a" * 40 + "\n"
                            "      - run: 'echo {uses: sample}'\n"
                            "      - run: |\n          cat <<EOF\n          uses: vendor/action@main\n          EOF\n")
        self.assertEqual(cli(self.root, "--check").returncode, 0)

    def test_check_rejects_floating_action_refs(self):
        workflow = self.root / ".github/workflows/integration-build.yml"
        original = workflow.read_text()
        for action in ("checkout", "setup-python", "setup-go", "setup-node", "upload-artifact"):
            with self.subTest(action=action):
                prefix = f"actions/{action}@"
                ref = original.split(prefix, 1)[1].split()[0]
                workflow.write_text(original.replace(prefix + ref, prefix + "main", 1))
                result = cli(self.root, "--check")
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"Expected full commit for actions/{action}".encode(), result.stderr)

    def test_selective_installer_requires_matching_exact_probe_pin(self):
        workflow = self.root / ".github/workflows/integration-build.yml"
        original = workflow.read_text()
        package = "--package=skills@1.11.0"
        for replacement in ("", "--package=skills", "--package=skills@latest", "--package=skills@1.11.1"):
            workflow.write_text(original.replace(package, replacement))
            for args in ((), ("--check",), ("--write",)):
                with self.subTest(replacement=replacement, args=args):
                    result = cli(self.root, *args)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(b"Inventory failed", result.stderr)
        workflow.write_text(original.replace(package, "--package=skills@1.11.1"))
        probe = "tools/probe-subagent-install.py"
        self.mutate(probe, "skills@1.11.0", "skills@1.11.1")
        components = self.read()
        self.assertEqual(components[GATE]["evidence"]["tools"]["skills"], "1.11.1")
        self.mutate(probe, "skills@1.11.1", "skills@latest")
        workflow.write_text(original.replace(package, "--package=skills@latest"))
        self.assert_rejected(b"Invalid pin")

    def test_optional_declarations_cannot_replace_direct_pins(self):
        path, dependency = TEST_LOCK, "playwright"
        manifest_path = Path(path).with_name("package.json")
        for location in ("manifest", "lock", "both"):
            with self.subTest(dependency=dependency, location=location):
                manifest = json.loads((self.template / manifest_path).read_text())
                lock = json.loads((self.template / path).read_text())
                if location != "lock":
                    manifest["optionalDependencies"] = {dependency: "latest"}
                if location != "manifest":
                    lock["packages"][""]["optionalDependencies"] = {dependency: "latest"}
                (self.root / manifest_path).write_text(json.dumps(manifest))
                (self.root / path).write_text(json.dumps(lock))
                self.assert_rejected(b"Optional declarations override direct pins")
        for file in (manifest_path, path):
            shutil.copyfile(self.template / file, self.root / file)

    def test_setup_versions_only_come_from_the_matching_step(self):
        workflow = self.root / ".github/workflows/integration-build.yml"
        original = workflow.read_text()
        for tool, version in (("python", "3.14"), ("go", "1.27.5"), ("node", "26.13.1")):
            key = f"{tool}-version"
            pin = f'          {key}: "{version}"'
            escaped = f'          "{tool}-v\\u0065rsion": "{version}"'
            examples = (f"      # {{{key}: latest}}\n"
                        f"      - run: |\n          echo '{{{key}: latest}}'\n"
                        f"      - uses: vendor/action@{'a' * 40}\n        with: {{{key}: latest}}\n")
            for replacement, expected in (
                    (pin, 0), (escaped, 0), ("", 1), (f"          {key}: latest", 1),
                    (escaped + "\n" + pin, 1), (pin + f"\n          {key}-file: versions", 1)):
                workflow.write_text(original.replace(pin, replacement) + examples)
                for args in ((), ("--check",), ("--write",)):
                    with self.subTest(tool=tool, replacement=replacement, args=args):
                        result = cli(self.root, *args)
                        self.assertEqual(result.returncode, expected, result.stderr.decode())
                        if expected:
                            self.assertIn(b"Expected one pin", result.stderr)
                        self.assertEqual((self.root / GATE_META).read_bytes(), (self.template / GATE_META).read_bytes())

    def test_required_actions_ignore_owner_and_repository_case(self):
        workflow = self.root / ".github/workflows/integration-build.yml"
        original = workflow.read_text()
        for action in ("checkout", "upload-artifact", "setup-python", "setup-go", "setup-node"):
            name = f"actions/{action}"
            mixed = f"Actions/{action.capitalize()}"
            duplicate = f"      - uses: {mixed}@{'a' * 40}\n"
            if action.startswith("setup-"):
                duplicate += f"        with: {{{action.removeprefix('setup-')}-version: latest}}\n"
            for content, expected in ((original.replace(name + "@", mixed + "@"), 0),
                                      (original + duplicate, 1)):
                workflow.write_text(content)
                for args in ((), ("--check",), ("--write",)):
                    with self.subTest(action=action, duplicate=bool(expected), args=args):
                        result = cli(self.root, *args)
                        self.assertEqual(result.returncode, expected, result.stderr.decode())
                        if expected:
                            self.assertIn(f"Expected one pin for {name}".encode(), result.stderr)
                        self.assertEqual((self.root / GATE_META).read_bytes(), (self.template / GATE_META).read_bytes())

    def test_duplicate_setup_versions(self):
        workflow = self.root / ".github/workflows/integration-build.yml"
        original = workflow.read_text()
        for tool in ("python", "go", "node"):
            key = f"          {tool}-version:"
            pin = next(line for line in original.splitlines() if line.startswith(key))
            with self.subTest(tool=tool, duplicate="input"):
                workflow.write_text(original.replace(pin, f'{pin}\n{key} "latest"', 1))
                self.assert_rejected(b"Expected one pin")
            with self.subTest(tool=tool, duplicate="action"):
                workflow.write_text(original + f"\n      - uses: actions/setup-{tool}@v1\n        with:\n{key} unknown\n")
                self.assert_rejected(b"Expected one pin")

    def test_registry_tarballs_match_lock_paths(self):
        path, name, replacement = TEST_LOCK, "playwright-core", "playwright"
        with self.subTest(name=name):
            data = json.loads((self.template / path).read_text())
            packages = data["packages"]
            entry = packages["node_modules/" + name]
            other = packages["node_modules/" + replacement]
            for field in ("resolved", "integrity"):
                entry[field], other[field] = other[field], entry[field]
            (self.root / path).write_text(json.dumps(data))
            self.assert_rejected(b"Expected exact registry tarball")
            shutil.copyfile(self.template / path, self.root / path)

    def test_archive_digests_identify_one_url(self):
        path, name, source, other = TEST_LOCK, "playwright-core", TEST_LOCK, "playwright"
        with self.subTest(path=path, name=name):
            lock = json.loads((self.template / path).read_text())
            donor = json.loads((self.template / source).read_text())["packages"]["node_modules/" + other]
            lock["packages"]["node_modules/" + name]["integrity"] = donor["integrity"]
            (self.root / path).write_text(json.dumps(lock))
            self.assert_rejected(b"Conflicting lock entries")
            shutil.copyfile(self.template / path, self.root / path)

        alternate = "sha512-" + base64.b64encode(hashlib.sha512(b"other archive").digest()).decode("ascii")
        path, source, name, duplicate = TEST_LOCK, TEST_LOCK, "playwright-core", "playwright/node_modules/playwright-core"
        with self.subTest(path=path, duplicate=duplicate):
            lock = json.loads((self.template / path).read_text())
            entry = json.loads((self.template / source).read_text())["packages"]["node_modules/" + name]
            lock["packages"]["node_modules/" + duplicate] = entry
            (self.root / path).write_text(json.dumps(lock))
            self.read()
            entry["integrity"] = alternate
            (self.root / path).write_text(json.dumps(lock))
            self.assert_rejected(b"Conflicting lock entries")
            shutil.copyfile(self.template / path, self.root / path)

    def test_optional_peers_are_checked_when_installed(self):
        data = json.loads((self.template / TEST_LOCK).read_text())
        packages = data["packages"]
        self.assertNotIn("node_modules/react-native", packages)
        packages["node_modules/playwright"]["peerDependencies"] = {"react-native": "^1.0.0"}
        packages["node_modules/playwright"]["peerDependenciesMeta"] = {"react-native": {"optional": True}}
        (self.root / TEST_LOCK).write_text(json.dumps(data))
        self.read()
        packages["node_modules/playwright-core"]["peerDependencies"] = {"playwright": "^2.0.0"}
        (self.root / TEST_LOCK).write_text(json.dumps(data))
        self.assert_rejected(b"Unresolved playwright")

    def test_shared_installer_evidence(self):
        paths = (
            "tools/probe-subagent-install.py", "agents/poteto-agent.md", "agents/comment-sicko.md",
            "skills/poteto-mode/scripts/operator-request.py", "skills/poteto-mode/scripts/subagents.py",
            "skills/poteto-mode/references/subagents/roles.json", "skills/poteto-mode/scripts/gate-review.py",
            "skills/poteto-mode/references/subagents/effort-delegate.md",
            "skills/poteto-mode/scripts/no-mistakes.py", "skills/poteto-mode/scripts/no-mistakes/managed.py",
            "skills/poteto-mode/scripts/figma.mjs", "skills/workshop/scripts/workshop.mjs",
        )
        for path in paths:
            with (self.root / path).open("a") as output:
                output.write("\n")
        components = self.read()
        key = GATE
        files = components[key]["evidence"]["files"]
        for path in paths:
            self.assertEqual(files[path], hashlib.sha256((self.root / path).read_bytes()).hexdigest())

    def test_installer_discovers_only_root_skills(self):
        direct = "skills/example/SKILL.md"
        nested = "automations/benny/skills/example/SKILL.md"
        for path in (direct, nested):
            (self.root / path).parent.mkdir(parents=True)
            (self.root / path).write_text("Example skill\n")
        subprocess.run(["git", "add", direct, nested], cwd=self.root, check=True)
        for component in self.read().values():
            files = component["evidence"]["files"]
            self.assertIn(direct, files)
            self.assertNotIn(nested, files)

    def test_toolchain_schema_requires_integer_one(self):
        path = self.root / TOOLCHAIN
        lock = json.loads(path.read_text())
        for version in (True, False, 1.0, "1", None, 0, 2):
            lock["schema_version"] = version
            path.write_text(json.dumps(lock))
            for args in ((), ("--check",), ("--write",)):
                with self.subTest(version=version, args=args):
                    result = cli(self.root, *args)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(b"Unsupported toolchain lock schema", result.stderr)

    def test_duplicate_toolchain_keys(self):
        path = self.root / TOOLCHAIN
        data = json.loads(path.read_text())
        for key in ("linux-amd64", "linux-arm64", "darwin-arm64", "pstack-gatekeeper"):
            with self.subTest(key=key):
                original = json.dumps(data)
                token = json.dumps(key) + ":"
                path.write_text(original.replace(token, token + ' null, ' + token, 1))
                self.assert_rejected(b"Duplicate key")

    def test_platform_cannot_declare_node_abi(self):
        for name in ("linux-amd64", "linux-arm64", "darwin-arm64"):
            for abi in ("146", "147"):
                with self.subTest(target=name, abi=abi):
                    data = json.loads((self.template / TOOLCHAIN).read_text())
                    data["targets"][name]["node_abi"] = abi
                    (self.root / TOOLCHAIN).write_text(json.dumps(data))
                    self.assert_rejected(b"Unsupported or ambiguous target")

    def test_floating_baselines(self):
        for name, baseline in (("linux-amd64", None), ("linux-amd64", "ubuntu-latest"),
                               ("linux-arm64", "ubuntu-latest"), ("darwin-arm64", "macos-latest")):
            with self.subTest(name=name, baseline=baseline):
                data = json.loads((self.template / TOOLCHAIN).read_text())
                data["targets"][name]["baseline"] = baseline
                (self.root / TOOLCHAIN).write_text(json.dumps(data))
                self.assert_rejected(b"Unreviewed OS baseline")

    def test_check_requires_reviewed_runner(self):
        workflow = ".github/workflows/integration-build.yml"
        for runner in ("ubuntu-latest", "ubuntu-22.04"):
            with self.subTest(runner=runner):
                self.mutate(workflow, "runs-on: ubuntu-24.04", f"runs-on: {runner}")
                result = cli(self.root, "--check")
                self.assertEqual(result.returncode, 1)
                self.assertIn(b"Unreviewed OS baseline", result.stderr)
                shutil.copyfile(self.template / workflow, self.root / workflow)

    def test_rebase_script_changes_the_gate_recipe(self):
        with (self.root / "tools/rebase_integrations.py").open("a") as output:
            output.write("\n")
        components = self.read()
        self.assertNotEqual(components[GATE]["recipe_sha256"], self.baseline["components"][GATE]["recipe_sha256"])

    def test_retained_gate_recipe_changes_gate_identities(self):
        path = "tools/integrations/gate.py"
        original = self.baseline["components"]
        self.assertEqual(original[GATE]["inputs"]["toolchain"]["retained_go"], "go1.27.5")
        for before, after, expected in (
                ('GO = "go1.27.5"', 'GO = "go1.27.6"', "go1.27.6"),
                ('CGO_ENABLED="0"', 'CGO_ENABLED="1"', "go1.27.5")):
            with self.subTest(change=after):
                shutil.copyfile(self.template / path, self.root / path)
                self.mutate(path, before, after)
                components = self.read()
                gate = components[GATE]
                self.assertEqual(gate["inputs"]["toolchain"]["retained_go"], expected)
                self.assertEqual(gate["inputs"]["files"][path], hashlib.sha256((self.root / path).read_bytes()).hexdigest())
                self.assertNotEqual(gate["recipe_sha256"], original[GATE]["recipe_sha256"])
                for target, record in original[GATE]["targets"].items():
                    for mode, identity in record["identities"].items():
                        updated = gate["targets"][target]["identities"][mode]
                        self.assertNotEqual(updated["input_sha256"], identity["input_sha256"])
                        self.assertNotEqual(updated["build_id"], identity["build_id"])

    def test_retained_gate_requires_exact_go(self):
        path = "tools/integrations/gate.py"
        for replacement in ("", 'GO = "latest"', 'GO = "go1.27"', 'GO = "1.27.5"'):
            with self.subTest(replacement=replacement):
                shutil.copyfile(self.template / path, self.root / path)
                self.mutate(path, 'GO = "go1.27.5"', replacement)
                self.assert_rejected(b"Invalid pin in tools/integrations/gate.py: GO")

    def test_offline_gate_tests_only_change_gate_evidence(self):
        path = "tools/test_offline_gate.py"
        with (self.root / path).open("a") as output:
            output.write("\n")
        components = self.read()
        digest = hashlib.sha256((self.root / path).read_bytes()).hexdigest()
        files = components[GATE]["evidence"]["files"]
        self.assertEqual(files[path], digest)
        original = self.baseline["components"]
        self.assertNotEqual(files[path], original[GATE]["evidence"]["files"][path])
        files[path] = original[GATE]["evidence"]["files"][path]
        self.assertEqual(components, original)

    def test_gatekeeper_reference_pins_must_match_tracked_bytes(self):
        checker = "skills/gatekeeper/scripts/check-references.py"
        source = (self.root / checker).read_text()
        original = self.baseline["components"]
        for name in ("gated-publish.md", "usage-limit-recovery.md"):
            path = f"skills/poteto-mode/references/{name}"
            contents = (self.root / path).read_bytes()
            digest = hashlib.sha256(contents).hexdigest()
            entry = f'"{name}": "{digest}",'
            for replacement in ("", entry.replace(digest, "latest"), entry.replace(digest, "0" * 64)):
                (self.root / checker).write_text(source.replace(entry, replacement))
                for args in ((), ("--check",), ("--write",)):
                    with self.subTest(name=name, replacement=replacement, args=args):
                        result = cli(self.root, *args)
                        self.assertEqual(result.returncode, 1)
                        self.assertIn(b"Gatekeeper reference SHA-256", result.stderr)

            (self.root / checker).write_text(source)
            (self.root / path).write_bytes(contents + b"\n")
            self.assert_rejected(b"Gatekeeper reference SHA-256")
            self.mutate(checker, digest, hashlib.sha256(contents + b"\n").hexdigest())
            components = self.read()
            for changed in (checker, path):
                files = components[GATE]["evidence"]["files"]
                self.assertEqual(files[changed], hashlib.sha256((self.root / changed).read_bytes()).hexdigest())
                files[changed] = original[GATE]["evidence"]["files"][changed]
            self.assertEqual(components, original)
            (self.root / path).write_bytes(contents)
            (self.root / checker).write_text(source)

    def test_candidate_verification_only_changes_gate_evidence(self):
        for name in ("tools/test_gatekeeper_candidate.py", "tools/integrations/gate.md"):
            with self.subTest(name=name):
                path = self.root / name
                contents = path.read_bytes()
                path.write_bytes(contents + b"\n")
                components = self.read()
                files = components[GATE]["evidence"]["files"]
                self.assertEqual(files[name], hashlib.sha256(path.read_bytes()).hexdigest())
                files[name] = self.baseline["components"][GATE]["evidence"]["files"][name]
                self.assertEqual(components, self.baseline["components"])
                self.assertEqual(cli(self.root, "--check").returncode, 0)
                path.write_bytes(contents)

    def test_verification_sources_only_change_expected_evidence(self):
        original = self.baseline["components"]
        for path, owners in (
                ("tools/test_integration_inventory.py", (GATE,)),
                ("tools/test_rebase_integrations.py", (GATE,)),
                ("tools/test_integration_ci.py", (GATE,)),
                ("toolchain.json", (GATE,)),
                ("tools/check_gate_upgrade.py", (GATE,)),
                (".no-mistakes.yaml", (GATE,)),
                (".github/pull_request_template.md", (GATE,)),
                ("tools/test_gate_readiness.py", (GATE,)),
                ("tools/test_gate_review.py", (GATE,)),
                ("README.md", (GATE,)),
                ("tests/skills/gatekeeper/test_install.py", (GATE,)),
                ("skills/gatekeeper/scripts/check-references.py", (GATE,)),
                ("tools/test_managed_gate.py", (GATE,)),
                ("tools/test_no_mistakes_wrapper.py", (GATE,)),
                ("tests/workshop/prebuilt.mjs", (GATE,))):
            with self.subTest(path=path):
                for owner in owners:
                    self.assertIn(path, original[owner]["evidence"]["files"])
                source = self.root / path
                contents = source.read_bytes()
                source.write_bytes(contents + b"\n")
                components = self.read()
                source.write_bytes(contents)
                for owner in owners:
                    files = components[owner]["evidence"]["files"]
                    self.assertEqual(files[path], hashlib.sha256(contents + b"\n").hexdigest())
                    self.assertNotEqual(files[path], original[owner]["evidence"]["files"][path])
                    files[path] = original[owner]["evidence"]["files"][path]
                self.assertEqual(components, original)

    def test_preparation_files_change_owning_recipe_and_identities(self):
        for owner, files in PREPARATION_FILES.items():
            for path in files:
                with self.subTest(owner=owner, path=path):
                    source = self.root / path
                    contents = source.read_bytes()
                    source.write_bytes(contents + b"\n")
                    try:
                        self.assert_recipe_changes(owner)
                    finally:
                        source.write_bytes(contents)

    def test_patch_changes_gate_recipe(self):
        path = self.root / CONTRACT
        pin = json.loads(path.read_bytes())
        pin["patch"]["sha256"] = "0" * 64
        path.write_text(json.dumps(pin))
        self.assert_recipe_changes(GATE)

    def test_toolchain_changes_gate_recipe(self):
        version = self.baseline["components"][GATE]["inputs"]["toolchain"]["go"]
        self.mutate(".github/workflows/integration-build.yml", f'go-version: "{version}"',
                    f'go-version: "{version.rsplit(".", 1)[0]}.99999"')
        self.assert_recipe_changes(GATE)

    def test_promotion_and_untracked_outputs_do_not_change_inventory(self):
        with (self.root / "CONTRIBUTING.md").open("a") as output:
            output.write("\nmore documentation\n")
        release = self.root / "skills/poteto-mode/scripts/no-mistakes/releases.json"
        release.write_text("{}")
        subprocess.run(["git", "add", str(release)], cwd=self.root, check=True)
        (self.root / "skills/workshop/scripts/untracked.mjs").write_text("unexpected cache file")
        self.assertEqual(self.read(), self.baseline["components"])

    def test_workflow_parser_is_shared_verification_evidence(self):
        """Y-3 "Tools and other scrips should be in tools or other places that are not installed with npx skills" """
        components = self.read()
        sources = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                   for name in self.parser_files}
        self.assertIn(PARSER_DIR + "LICENSE", sources)
        self.assertTrue(any(name.endswith(".py") for name in sources))
        gap = "Ruby and Psych YAML parser versions and download digests"
        key, path = GATE, GATE_META
        for record in (components[key], json.loads((self.root / path).read_bytes())):
            for target in ("linux-amd64", "linux-arm64", "darwin-arm64"):
                self.assertNotIn(gap, record["targets"][target]["unresolved"])
        self.assertTrue(sources.keys().isdisjoint(components[key]["inputs"]["files"]))
        files = components[key]["evidence"]["files"]
        self.assertEqual({name: value for name, value in files.items() if name.startswith(PARSER_DIR)}, sources)

    def test_workflow_parser_requires_tracked_files(self):
        for name in ("scanner.py", "__init__.py", "LICENSE"):
            path = PARSER_DIR + name
            subprocess.run(["git", "rm", "--cached", "-q", path], cwd=self.root, check=True)
            self.assertTrue((self.root / path).is_file())
            for args in ((), ("--check",), ("--write",)):
                with self.subTest(path=path, args=args):
                    result = cli(self.root, *args)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(b"Missing tracked inputs", result.stderr)
                    self.assertIn(path.encode(), result.stderr)
            subprocess.run(["git", "add", path], cwd=self.root, check=True)

    def test_shared_toolchain_gaps(self):
        for component in self.read().values():
            for record in component["targets"].values():
                for gap in ("curl version and download digest", "jq version and download digest",
                            "Node target download digests", "npm version and download digest"):
                    self.assertEqual(record["unresolved"].count(gap), 1, gap)

    def test_metadata_rejects_links_before_accessing_the_record(self):
        path = GATE_META
        for ancestor in (False, True):
            with self.subTest(path=path, ancestor=ancestor):
                destination = self.root / path
                link = destination.parent if ancestor else destination
                target = self.root.parent / "linked"
                link.rename(target)
                link.symlink_to(target, target_is_directory=ancestor)
                linked_record = target / destination.name if ancestor else target
                result = cli(self.root, "--check")
                self.assertEqual(result.returncode, 1)
                self.assertIn(b"Invalid metadata destination", result.stderr)
                linked_record.write_bytes(b"linked target")
                result = cli(self.root, "--write")
                self.assertEqual(result.returncode, 1)
                self.assertIn(b"Invalid metadata destination", result.stderr)
                self.assertEqual(linked_record.read_bytes(), b"linked target")
                link.unlink()
                target.rename(link)
                shutil.copyfile(self.template / path, self.root / path)

    def test_metadata_drift_and_regeneration(self):
        record = self.baseline["components"][GATE].copy()
        del record["evidence"]
        expected = json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode() + b"\n"
        path = self.root / GATE_META
        path.write_bytes(b"{}")
        self.assertEqual(self.read(), self.baseline["components"])
        failure = cli(self.root, "--check")
        self.assertNotEqual(failure.returncode, 0)
        self.assertIn(f"Stale {GATE_META}".encode(), failure.stderr)
        self.assertEqual(path.read_bytes(), b"{}")
        self.assertEqual(cli(self.root, "--write").returncode, 0)
        self.assertEqual(path.read_bytes(), expected)
        self.assert_component_metadata(GATE, json.loads(path.read_bytes()))
        self.assertEqual(cli(self.root, "--check").returncode, 0)

    def test_invalid_pins_and_lock_fail_closed(self):
        revision = self.baseline["components"][GATE]["inputs"]["source"]["revision"]
        self.mutate(CONTRACT, revision, "main")
        self.assertNotEqual(cli(self.root).returncode, 0)
        shutil.copyfile(self.template / CONTRACT, self.root / CONTRACT)
        lock = self.root / TEST_LOCK
        data = json.loads(lock.read_text())
        data["packages"]["node_modules/playwright"]["integrity"] = "sha512-wrong"
        lock.write_text(json.dumps(data))
        self.assertNotEqual(cli(self.root).returncode, 0)

    def test_missing_pin_and_ambiguous_target_fail(self):
        version = self.baseline["components"][GATE]["inputs"]["toolchain"]["go"]
        self.mutate(".github/workflows/integration-build.yml", f'go-version: "{version}"', 'go-version: "latest"')
        self.assertNotEqual(cli(self.root).returncode, 0)
        shutil.copyfile(self.template / ".github/workflows/integration-build.yml",
                        self.root / ".github/workflows/integration-build.yml")
        path = self.root / TOOLCHAIN
        data = json.loads(path.read_text())
        data["targets"]["linux-x86_64"] = data["targets"].pop("linux-amd64")
        path.write_text(json.dumps(data))
        self.assertNotEqual(cli(self.root).returncode, 0)


if __name__ == "__main__":
    unittest.main()
