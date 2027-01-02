import hashlib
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
CLIENT = runpy.run_path(str(ROOT / build.WRAPPER))
PIN = CLIENT["REV"]
RELEASE = CLIENT["RELEASE"]
SOURCE = RELEASE + "/" + CLIENT["CONTRACT"]["source"]["name"]
PATCH = RELEASE + "/" + CLIENT["CONTRACT"]["patch"]["name"]
CURL = """import json, os, shutil, sys
url = sys.argv[-1]
with open(os.environ["SHIM_LOG"], "a") as log:
    log.write("curl " + url + "\\n")
fixtures = json.loads(os.environ["SHIM_FIXTURES"])
if url not in fixtures:
    sys.exit(22)
shutil.copyfile(fixtures[url], sys.argv[sys.argv.index("-o") + 1])
"""
WRAPPER = """
def unpack(archive, work):
    source = work / ("no-mistakes-" + REV)
    source.mkdir()
    (source / "pipeline").write_bytes(archive.read_bytes())
    return source


def prepare(archive, patch):
    verified(patch.read_bytes(), CONTRACT["patch"])
    built = DATA / "built"
    built.mkdir()
    (built / "LICENSE").write_bytes((DATA / "LICENSE").read_bytes())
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

    def write_gate(self):
        wrapper = self.root / build.WRAPPER
        folder = wrapper.with_suffix("")
        folder.mkdir(parents=True)
        wrapper.write_text((ROOT / build.WRAPPER).read_text() + WRAPPER)
        (folder / "LICENSE").write_text("MIT")
        changes = b"--- a/pipeline\n+++ b/pipeline\n@@ -1,0 +2 @@\n+private\n"
        contract = json.loads((ROOT / build.WRAPPER.with_suffix("") / "gatekeeper.json").read_bytes())
        contract["patch"]["sha256"] = hashlib.sha256(changes).hexdigest()
        (folder / "gatekeeper.json").write_text(json.dumps(contract))
        self.serve(SOURCE, b"one\ntwo\n")
        self.serve(PATCH, changes)
        return folder

    def test_current_pin_has_a_retained_copy(self):
        self.assertRegex(SOURCE, r"^https://github.com/mdsmithaustin/pstack-builds/releases/download/"
                                 r"gatekeeper-v\d+\.\d+\.\d+/no-mistakes-" + PIN[:8] + r"\.tar\.gz$")

    def test_pinned_gate_builds_from_the_retained_source(self):
        folder = self.write_gate()
        self.assertEqual(build.gate(self.root, "", "")["revision"], PIN)
        self.assertEqual((folder / "built/source").read_bytes(), b"one\ntwo\n")
        self.assertEqual(self.calls(), ["curl " + SOURCE, "curl " + PATCH])

    def test_unretained_legacy_pin_fails_without_a_download(self):
        with self.assertRaisesRegex(ValueError, "No retained no-mistakes source"):
            build.retained_source({"REV": "f" * 40}, self.root)
        self.assertEqual(self.calls(), [])

    def test_pinned_patch_failure_never_falls_back_to_upstream(self):
        folder = self.write_gate()
        self.serve(PATCH, b"substitute")
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            build.gate(self.root, "", "")
        self.assertEqual(self.calls(), ["curl " + SOURCE, "curl " + PATCH])
        self.assertFalse((folder / "built").exists())

    def test_explicit_trial_replays_the_patch_from_the_retained_source(self):
        folder = self.write_gate()
        revision = PIN[:8] + "e" * 32
        url = "https://codeload.github.com/kunchenguid/no-mistakes/tar.gz/" + revision
        self.serve(url, b"upstream\none\ntwo\n")
        self.assertEqual(build.gate(self.root, revision, "b" * 64)["revision"], revision)
        self.assertEqual((self.tmp / f"no-mistakes-{PIN}/pipeline").read_text(), "one\nprivate\ntwo\n")
        self.assertEqual((self.tmp / f"no-mistakes-{revision}/pipeline").read_text(), "upstream\none\nprivate\ntwo\n")
        self.assertEqual((folder / "built/source").read_text(), "upstream\none\ntwo\n")
        self.assertEqual(self.calls(), ["curl " + SOURCE, "curl " + PATCH, "curl " + url])

    def test_upgrade_check_builds_the_base_from_the_retained_source(self):
        wrapper = ROOT / build.WRAPPER
        # A base that predates the contract keeps its own revision after the current pin moves.
        legacy = runpy.run_path(str(ROOT / "tests/tools/integrations/gatekeeper/no-mistakes.py.fixture"))["REV"]
        url = ("https://github.com/mdsmithaustin/pstack-builds/releases/download/"
               "gatekeeper-macos-arm64-f640bc52f/no-mistakes-91d52d7b.tar.gz")
        prior = self.tmp / "base.py"
        prior.write_text(f'from pathlib import Path\nREV = "{legacy}"\nSHA256 = "legacy"\n'
                         'def runtime():\n    return Path("base-build")\n'
                         'def prepare(archive):\n    Path(__file__).with_name("built").write_bytes(archive.read_bytes())\n')
        self.serve(url, b"retained source")
        with patch.object(upgrade, "base_wrapper", return_value=prior), patch.object(upgrade, "round_trip") as trip:
            self.assertEqual(upgrade.check(ROOT, "a" * 40, wrapper)["status"], "passed")
        trip.assert_called_once()
        self.assertEqual(prior.with_name("built").read_bytes(), b"retained source")
        self.assertEqual(self.calls(), ["curl " + url])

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
