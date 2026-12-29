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
CURL = """import json, os, shutil, sys
url = sys.argv[-1]
with open(os.environ["SHIM_LOG"], "a") as log:
    log.write("curl " + url + "\\n")
fixtures = json.loads(os.environ["SHIM_FIXTURES"])
if url not in fixtures:
    sys.exit(22)
shutil.copyfile(fixtures[url], sys.argv[sys.argv.index("-o") + 1])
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
        curl = shims / "curl"
        curl.write_text(f"#!{sys.executable}\n{CURL}")
        curl.chmod(0o755)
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

    def test_current_pin_has_a_retained_copy(self):
        self.assertIn(PIN, build.SOURCES)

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


if __name__ == "__main__":
    unittest.main()
