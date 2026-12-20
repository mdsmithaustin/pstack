import filecmp
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile

RECIPE = Path(__file__).resolve().parent / "integrations/gate.py"
WRAPPER = RECIPE.parents[2] / "skills/poteto-mode/scripts/no-mistakes.py"
MEDIA = os.environ.get("PSTACK_GATE_MEDIA", "")
COBRA = Path("github.com/spf13/cobra/@v/v1.10.2.zip")


class OfflineGate(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.output = self.root / "output"

    def recipe(self, *args, cwd=None, **env):
        return subprocess.run([sys.executable, "-IB", RECIPE, *args, "--output", self.output],
                              cwd=cwd, env=os.environ | env, capture_output=True, text=True)

    def test_preserves_existing_output(self):
        self.output.mkdir()
        result = self.recipe("build", "--inputs", self.root / "missing")
        self.assertEqual(result.returncode, 2)
        self.assertTrue(self.output.is_dir())

    def test_rejects_partial_collection_before_fetch(self):
        for option in ("--archive", "--proxy"):
            with self.subTest(option=option):
                result = self.recipe("collect", option, self.root, PATH=str(self.root))
                self.assertEqual(result.returncode, 2)
                self.assertIn("--archive and --proxy together", result.stderr)
                self.assertFalse(self.output.exists())

    def test_rejects_other_go_patch_before_fetch(self):
        go = self.root / "go"
        go.write_text("#!/bin/sh\nprintf 'go1.25.1\\nlinux\\namd64\\n'\n")
        go.chmod(0o755)
        result = self.recipe("collect", PATH=str(self.root))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("go1.25.1", result.stderr)
        self.assertFalse(self.output.exists())

    def test_build_rejects_substituted_archive(self):
        inputs = self.root / "inputs"
        inputs.mkdir()
        (inputs / "no-mistakes.tar.gz").write_bytes(b"substitute")
        result = self.recipe("build", "--inputs", inputs)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("source digest", result.stderr)
        self.assertFalse(self.output.exists())

    def media(self):
        if not MEDIA:
            self.skipTest("Set PSTACK_GATE_MEDIA to the retained archives")
        proxy = self.root / "proxy"
        with tarfile.open(Path(MEDIA) / "modules.tar.gz") as modules:
            modules.extractall(proxy, filter="data")
        return ("collect", "--archive", Path(MEDIA).absolute() / "no-mistakes.tar.gz", "--proxy", proxy)

    def test_modified_module_fails_collection(self):
        args = self.media()
        with zipfile.ZipFile(self.root / "proxy" / COBRA, "a") as module:
            module.writestr("github.com/spf13/cobra@v1.10.2/extra.txt", "changed")
        result = self.recipe(*args)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("checksum mismatch", result.stderr)
        self.assertFalse(self.output.exists())

    def test_missing_cobra_with_warm_cache(self):
        result = self.recipe(*self.media())
        self.assertEqual(result.returncode, 0, result.stderr)
        inputs = self.output.rename(self.root / "inputs")
        cache = self.root / "modules"
        shutil.copytree(inputs / "proxy", cache / "cache/download")
        (inputs / "proxy" / COBRA).unlink()
        args = ("build", "--inputs", inputs)
        result = self.recipe(*args)
        self.assertIn("inventory mismatch", result.stderr)
        self.assertNotEqual(result.returncode, 0)
        manifest = inputs / "inventory.json"
        record = json.loads(manifest.read_bytes())
        del record["files"][f"proxy/{COBRA}"]
        manifest.write_text(json.dumps(record))
        result = self.recipe(*args, GOMODCACHE=str(cache), GOPROXY=(self.root / "proxy").as_uri(),
                             GOPRIVATE="*", GONOPROXY="*", GOFLAGS="-mod=mod")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(inputs / "proxy" / COBRA), result.stderr)
        self.assertFalse(self.output.exists())

    def test_rebuild_with_legacy_id(self):
        args = self.media()
        tools = self.root / "bin"
        tools.mkdir()
        go = shutil.which("go")
        if go is None:
            self.fail("The retained-media rehearsal requires Go 1.25.0 on PATH")
        (tools / "go").symlink_to(Path(go).absolute())
        fallback = self.root / "go"
        fallback.write_text("#!/bin/sh\nexit 1\n")
        fallback.chmod(0o755)
        path = os.pathsep.join(("./bin", str(self.root), os.environ["PATH"]))
        result = self.recipe(*args, cwd=self.root, PATH=path)
        self.assertEqual(result.returncode, 0, result.stderr)
        inputs = self.output.rename(self.root / "inputs")
        archive = (inputs / "no-mistakes.tar.gz").read_bytes()
        self.assertEqual(archive, (Path(MEDIA) / "no-mistakes.tar.gz").read_bytes())
        env = dict(PATH=os.environ["PATH"], HOME=str(self.root), XDG_CACHE_HOME=str(self.root))
        status = subprocess.check_output([sys.executable, "-IB", WRAPPER, "build-status"],
                                         cwd=self.root, env=env)
        key = json.loads(status)["private_build"]["key"]
        result = self.recipe("build", "--inputs", inputs, cwd=self.root, PATH=path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.output / "build-id").read_text().strip(), key)
        self.assertTrue((self.output / "LICENSE").read_bytes())
        binary = self.output / "pstack-gatekeeper"
        self.assertTrue(os.access(binary, os.X_OK))
        metadata = subprocess.check_output(["go", "version", "-m", binary], text=True,
                                           env=os.environ | {"GOTOOLCHAIN": "local"})
        self.assertIn("go1.25.0", metadata)
        self.assertIn("CGO_ENABLED=0", metadata)

        managed = self.root / "pstack-nm"
        managed.mkdir()
        executable = shutil.copy2(binary, managed / "no-mistakes")
        stamp = managed / "build"
        stamp.write_text("wrong")
        command = [executable, "export", "--help"]
        rejected = subprocess.run(command, cwd=managed, env=env, capture_output=True, text=True)
        self.assertEqual(rejected.returncode, 2)
        self.assertIn("wrong managed build", rejected.stderr)
        stamp.write_text(key)
        accepted = subprocess.run(command, cwd=managed, env=env, capture_output=True, text=True)
        self.assertEqual(accepted.returncode, 0, accepted.stderr)

        self.check_branch_inventory(binary, key)

    def check_branch_inventory(self, binary, key):
        root = self.root.resolve()
        cache = root / "pstack" / "no-mistakes" / key
        cache.mkdir(parents=True)
        shutil.copy2(binary, cache / "no-mistakes")
        shutil.copyfile(binary.with_name("LICENSE"), cache / "LICENSE")
        checkout = root / "project"
        checkout.mkdir()
        env = dict(PATH=os.environ["PATH"], HOME=str(root), XDG_CACHE_HOME=str(root),
                   XDG_STATE_HOME=str(root / "state"), GIT_ALLOW_PROTOCOL="", GIT_CONFIG_NOSYSTEM="1",
                   GIT_CONFIG_GLOBAL=os.devnull, NO_MISTAKES_TELEMETRY="0")

        def run(*args, **extra):
            return subprocess.check_output(args, cwd=checkout, text=True, env=env | extra)

        def wrapper(*args):
            return json.loads(run(sys.executable, "-IB", WRAPPER, *args))

        def change(action):
            preview = wrapper(action)
            self.assertEqual(preview["status"], "preview")
            wrapper(action, "--accept", preview["digest"])

        run("git", "init", "-q", "-b", "main")
        run("git", "-c", "user.name=fixture", "-c", "user.email=fixture",
            "commit", "-qm", "base", "--allow-empty")
        run("git", "remote", "add", "origin", str(root / "offline.git"))
        run("git", "update-ref", "refs/remotes/origin/main", "HEAD")
        run("git", "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        change("activate")
        self.addCleanup(change, "deactivate")
        info = wrapper("readiness")
        self.assertEqual(info["status"], "managed")
        self.assertEqual(info["build"], key)
        self.assertTrue(filecmp.cmp(binary, info["binary"], shallow=False))
        inventory = run(info["binary"], "axi", "status", "--branch", "main", **info["environment"])
        gate = runpy.run_path(str(WRAPPER))
        self.assertEqual(gate["snapshot"](inventory), {})
        scope = inventory.split("\ninventory_complete:", 1)[0]
        self.assertEqual(gate["field"](scope, "  branch"), "main")
        self.assertEqual(gate["field"](scope, "  repository_id"), Path(info["gate"]).stem)
