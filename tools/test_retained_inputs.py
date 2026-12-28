import inspect
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import check_gate_upgrade as upgrade
import rebase_integrations as build

ROOT = Path(__file__).resolve().parents[1]
PIN = runpy.run_path(str(ROOT / build.WRAPPER))["REV"]
LOCK = ROOT / build.WORKSHOP / "package-lock.json"
REGISTRY = "https://registry.npmjs.org/lavish-axi/-/lavish-axi-9.9.9.tgz"
RETAINED = "https://retained.invalid/lavish-axi-9.9.9.tgz"
FIXTURE_LOCK = json.dumps({"packages": {
    "node_modules/lavish-axi": {"version": "9.9.9", "resolved": REGISTRY, "integrity": "sha512-lavish"},
    "node_modules/@openuidev/react-lang": {"version": "8.8.8", "integrity": "sha512-openui"}}}, indent=2) + "\n"
CURL = """import json, os, shutil, sys
url = sys.argv[-1]
with open(os.environ["SHIM_LOG"], "a") as log:
    log.write("curl " + url + "\\n")
fixtures = json.loads(os.environ["SHIM_FIXTURES"])
if url not in fixtures:
    sys.exit(22)
shutil.copyfile(fixtures[url], sys.argv[sys.argv.index("-o") + 1])
"""
NPM = """import json, os, sys
with open(os.environ["SHIM_LOCK"]) as file:
    resolved = json.load(file)["packages"]["node_modules/lavish-axi"]["resolved"]
with open(os.environ["SHIM_LOG"], "a") as log:
    log.write(" ".join(["npm", *sys.argv[1:], resolved]) + "\\n")
if sys.argv[1] == "install":
    with open("package-lock.json") as file:
        lock = json.load(file)
    for spec in sys.argv[2:]:
        if not spec.startswith("-"):
            name, _, version = spec.rpartition("@")
            lock["packages"]["node_modules/" + name]["version"] = version
    with open("package-lock.json", "w") as file:
        json.dump(lock, file)
"""
WRAPPER = """from pathlib import Path
REV = "{rev}"
SHA256 = "{sha}"
PATCH = Path(__file__).resolve().with_suffix("") / "anyharness.patch"


def download(work):
    archive = work / "upstream.txt"
    archive.write_text("upstream\\none\\ntwo\\n")
    return archive


def unpack(archive, work):
    source = work / ("no-mistakes-" + REV)
    source.mkdir()
    (source / "pipeline").write_bytes(archive.read_bytes())
    return source


def prepare(archive=None):
    built = PATCH.with_name("built")
    built.mkdir()
    (built / "LICENSE").write_bytes(PATCH.with_name("LICENSE").read_bytes())
    (built / "source").write_bytes(archive.read_bytes())
    return built / "no-mistakes"
"""


class RetainedInputs(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        self.root = self.tmp / "build"
        shims = self.tmp / "shims"
        shims.mkdir()
        for name, script in (("curl", CURL), ("npm", NPM)):
            (shims / name).write_text(f"#!{sys.executable}\n{script}")
            (shims / name).chmod(0o755)
        (shims / "mise").write_text('#!/bin/sh\nshift 2\nexec "$@"\n')
        (shims / "mise").chmod(0o755)
        self.log = self.tmp / "calls.log"
        self.log.touch()
        self.fixtures = {}
        env = patch.dict(os.environ, PATH=str(shims) + os.pathsep + os.environ["PATH"], SHIM_LOG=str(self.log))
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("GITHUB_ACTIONS", None)

    def serve(self, url, data):
        fixture = self.tmp / f"fixture-{len(self.fixtures)}"
        fixture.write_bytes(data)
        self.fixtures[url] = str(fixture)
        os.environ["SHIM_FIXTURES"] = json.dumps(self.fixtures)

    def calls(self):
        return self.log.read_text().splitlines()

    def write_gate(self, rev):
        wrapper = self.root / build.WRAPPER
        wrapper.with_suffix("").mkdir(parents=True)
        wrapper.write_text(WRAPPER.format(rev=rev, sha="a" * 64))
        (wrapper.with_suffix("") / "LICENSE").write_text("MIT")
        patch_file = wrapper.with_suffix("") / "anyharness.patch"
        patch_file.write_text("--- a/pipeline\n+++ b/pipeline\n@@ -1,0 +2 @@\n+private\n")
        return wrapper.with_suffix("")

    def write_workshop(self, gate_exit=0, edit=""):
        folder = self.root / build.WORKSHOP
        folder.mkdir(parents=True)
        (folder / "package.json").write_text(json.dumps(
            {"dependencies": {"lavish-axi": "9.9.9", "@openuidev/react-lang": "8.8.8"}}))
        (folder / "NOTICE.txt").write_text("lavish-axi@9.9.9\n@openuidev/react-lang@8.8.8\n")
        (folder / "bridge.mjs").write_text("if (version !== '9.9.9') throw Error()\n")
        lock = folder / "package-lock.json"
        lock.write_bytes(FIXTURE_LOCK.encode())
        os.environ["SHIM_LOCK"] = str(lock)
        gate = self.root / "tests/workshop/journeys/gate.sh"
        gate.parent.mkdir(parents=True)
        gate.write_text('''printf 'gate %s\\n' "$(grep -o 'https://[^"]*/lavish-axi-[0-9.]*[.]tgz' "$SHIM_LOCK")" >> "$SHIM_LOG"\n'''
                        f"{edit}\nexit {gate_exit}\n")
        retained = patch.object(build, "LAVISH", {"9.9.9": RETAINED})
        retained.start()
        self.addCleanup(retained.stop)
        return lock

    def test_current_pins_have_retained_copies(self):
        self.assertIn(PIN, build.SOURCES)
        self.assertIn(json.loads(LOCK.read_text())["packages"]["node_modules/lavish-axi"]["version"], build.LAVISH)

    def test_pinned_gate_builds_from_the_retained_source(self):
        folder = self.write_gate(PIN)
        self.serve(build.SOURCES[PIN], b"one\ntwo\n")
        self.assertEqual(build.gate(self.root, "", "")["revision"], PIN)
        self.assertEqual((folder / "built/source").read_bytes(), b"one\ntwo\n")
        self.assertEqual(self.calls(), ["curl " + build.SOURCES[PIN]])

    def test_unretained_gate_pin_fails_without_a_download(self):
        self.write_gate("f" * 40)
        with self.assertRaisesRegex(ValueError, "No retained no-mistakes source"):
            build.gate(self.root, "", "")
        self.assertEqual(self.calls(), [])

    def test_explicit_trial_replays_the_patch_from_the_retained_source(self):
        folder = self.write_gate(PIN)
        self.serve(build.SOURCES[PIN], b"one\ntwo\n")
        revision = "e" * 40
        self.assertEqual(build.gate(self.root, revision, "b" * 64)["revision"], revision)
        self.assertEqual((self.tmp / f"no-mistakes-{PIN}/pipeline").read_text(), "one\nprivate\ntwo\n")
        self.assertEqual((self.tmp / f"no-mistakes-{revision}/pipeline").read_text(), "upstream\none\nprivate\ntwo\n")
        self.assertEqual((folder / "built/source").read_text(), "upstream\none\ntwo\n")
        self.assertEqual(self.calls(), ["curl " + build.SOURCES[PIN]])

    def test_upgrade_check_builds_the_base_from_the_retained_source(self):
        wrapper = ROOT / build.WRAPPER
        candidate = runpy.run_path(str(wrapper))
        prior = self.tmp / "base.py"
        prior.write_text(f'from pathlib import Path\nREV = "{PIN}"\nSHA256 = "{candidate["SHA256"]}"\n'
                         'def runtime():\n    return Path("base-build")\n'
                         'def prepare(archive):\n    Path(__file__).with_name("built").write_bytes(archive.read_bytes())\n')
        self.serve(build.SOURCES[PIN], b"retained source")
        with patch.object(upgrade, "base_wrapper", return_value=prior), patch.object(upgrade, "round_trip") as trip:
            self.assertEqual(upgrade.check(ROOT, "a" * 40, wrapper)["status"], "passed")
        trip.assert_called_once()
        self.assertEqual(prior.with_name("built").read_bytes(), b"retained source")
        self.assertEqual(self.calls(), ["curl " + build.SOURCES[PIN]])

    def test_retained_gate_url_is_a_recipe_input(self):
        metadata = json.loads((ROOT / build.WRAPPER.with_suffix("") / "build-inputs.json").read_text())
        source = Path(inspect.getsourcefile(build.retained_source)).relative_to(ROOT).as_posix()
        self.assertIn(source, metadata["inputs"]["files"])

    def test_upgrade_check_rejects_a_base_without_the_wrapper(self):
        repo = self.tmp / "repo"
        repo.mkdir()
        git = lambda *args: subprocess.check_output(["git", *args], cwd=repo, text=True).strip()
        git("init", "-q")
        git("-c", "user.name=fixture", "-c", "user.email=fixture", "commit", "-q", "--allow-empty", "-m", "base")
        previous = self.tmp / "previous"
        with self.assertRaisesRegex(ValueError, "no Gatekeeper wrapper"):
            upgrade.base_wrapper(repo, git("rev-parse", "HEAD"), previous)
        self.assertFalse(previous.exists())

    def test_ci_build_takes_pinned_lavish_from_the_retained_copy_and_restores_the_lock(self):
        lock = self.write_workshop()
        os.environ["GITHUB_ACTIONS"] = "true"
        self.assertEqual(build.workshop(self.root, "", "")["lavish-axi"]["version"], "9.9.9")
        self.assertEqual(self.calls(), ["gate " + RETAINED, "npm test " + RETAINED])
        self.assertEqual(lock.read_bytes(), FIXTURE_LOCK.encode())

    def test_failed_ci_tests_restore_the_lock(self):
        lock = self.write_workshop(gate_exit=3)
        os.environ["GITHUB_ACTIONS"] = "true"
        with self.assertRaises(subprocess.CalledProcessError):
            build.workshop(self.root, "", "")
        self.assertEqual(self.calls(), ["gate " + RETAINED])
        self.assertEqual(lock.read_bytes(), FIXTURE_LOCK.encode())

    def test_lock_drift_during_tests_stays_visible(self):
        crlf = ('python3 -c "import os, pathlib; p = pathlib.Path(os.environ[\'SHIM_LOCK\']); '
                'p.write_bytes(p.read_bytes().replace(bytes([10]), bytes([13, 10])))"')
        drifts = (('''printf ' ' >> "$SHIM_LOCK"''', FIXTURE_LOCK.encode() + b" "),
                  (crlf, FIXTURE_LOCK.encode().replace(b"\n", b"\r\n")))
        for ci in ("true", ""):
            for edit, expected in drifts:
                with self.subTest(ci=ci, edit=edit):
                    shutil.rmtree(self.root, ignore_errors=True)
                    lock = self.write_workshop(edit=edit)
                    os.environ["GITHUB_ACTIONS"] = ci
                    build.workshop(self.root, "", "")
                    self.assertEqual(lock.read_bytes(), expected)

    def test_unretained_lavish_pin_fails_before_tests(self):
        lock = self.write_workshop()
        lock.write_text(FIXTURE_LOCK.replace('"version": "9.9.9"', '"version": "9.9.8"'))
        original = lock.read_bytes()
        os.environ["GITHUB_ACTIONS"] = "true"
        with self.assertRaisesRegex(ValueError, "No retained lavish-axi 9.9.8"):
            build.workshop(self.root, "", "")
        self.assertEqual(self.calls(), [])
        self.assertEqual(lock.read_bytes(), original)

    def test_local_build_keeps_the_stock_lock_for_the_mac_release_match(self):
        lock = self.write_workshop()
        build.workshop(self.root, "", "")
        self.assertEqual(self.calls(), ["gate " + REGISTRY, "npm test " + REGISTRY])
        self.assertEqual(lock.read_bytes(), FIXTURE_LOCK.encode())

    def test_explicit_lavish_trial_keeps_the_registry_route(self):
        self.write_workshop()
        os.environ["GITHUB_ACTIONS"] = "true"
        self.assertEqual(build.workshop(self.root, "9.9.10", "")["lavish-axi"]["version"], "9.9.10")
        self.assertFalse([call for call in self.calls() if RETAINED in call])
        self.assertEqual(self.calls()[-1].split()[:2], ["npm", "test"])

if __name__ == "__main__":
    unittest.main()
