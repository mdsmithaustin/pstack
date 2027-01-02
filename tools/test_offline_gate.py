import filecmp
import hashlib
import io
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
from types import SimpleNamespace
from unittest.mock import patch
import zipfile

RECIPE = Path(__file__).resolve().parent / "integrations/gate.py"
PACKAGER = RECIPE.parent / "gatekeeper/package-gatekeeper.py"
WRAPPER = RECIPE.parents[2] / "skills/poteto-mode/scripts/no-mistakes.py"
SOURCE_BUILD = RECIPE.parents[1] / "source_build.py"
MEDIA = os.environ.get("PSTACK_GATE_MEDIA", "")
PILOT_PATCH = "e3ff70a7b2a22ed1e162ad214b686944add4f139b1e9d5ff8deb85ed21e57ccf"
COBRA = Path("github.com/spf13/cobra/@v/v1.10.2.zip")


class OfflineGate(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(dir="/tmp"))
        self.retain_fixture = False

        def cleanup():
            if not self.retain_fixture:
                shutil.rmtree(self.root)

        self.addCleanup(cleanup)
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
        go.write_text("#!/bin/sh\nprintf 'go1.27.6\\nlinux\\namd64\\n'\n")
        go.chmod(0o755)
        result = self.recipe("collect", PATH=str(self.root))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("go1.27.6", result.stderr)
        self.assertFalse(self.output.exists())

    def test_build_rejects_substituted_archive(self):
        inputs = self.root / "inputs"
        inputs.mkdir()
        (inputs / "no-mistakes.tar.gz").write_bytes(b"substitute")
        result = self.recipe("build", "--inputs", inputs)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("source digest", result.stderr)
        self.assertFalse(self.output.exists())

    def media(self, folder="."):
        if not MEDIA:
            self.skipTest("Set PSTACK_GATE_MEDIA to the retained archives")
        media = Path(MEDIA).absolute() / folder
        proxy = self.root / folder / "proxy"
        with tarfile.open(media / "modules.tar.gz") as modules:
            modules.extractall(proxy, filter="data")
        return ("collect", "--archive", media / "no-mistakes.tar.gz", "--proxy", proxy)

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
            self.fail("The retained-media rehearsal requires Go 1.27.5 on PATH")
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
        status = subprocess.check_output([sys.executable, "-IB", SOURCE_BUILD, WRAPPER, "build-status"],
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
        self.assertIn("go1.27.5", metadata)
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
            return json.loads(run(sys.executable, "-IB", SOURCE_BUILD, WRAPPER, *args))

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
        self.assert_initial_inventory(inventory, Path(info["gate"]))

    def assert_initial_inventory(self, inventory, gate):
        reader = runpy.run_path(str(WRAPPER))
        self.assertEqual(reader["snapshot"](inventory), {})
        scope = inventory.split("\ninventory_complete:", 1)[0]
        self.assertEqual(reader["field"](scope, "  branch"), "main")
        self.assertEqual(reader["field"](scope, "  repository_id"), gate.stem)

    def test_package_rejects_unsafe_inventory_before_hashing(self):
        inputs = self.root / "inputs"
        inputs.mkdir()
        inventory = inputs / "inventory.json"
        target = self.root / "target"
        target.touch()
        for kind in ("symlink", "hardlink", "fifo"):
            with self.subTest(kind=kind):
                if kind == "symlink":
                    inventory.symlink_to(target)
                elif kind == "hardlink":
                    inventory.hardlink_to(target)
                else:
                    os.mkfifo(inventory)
                result = subprocess.run([sys.executable, "-IB", PACKAGER,
                                         "--inputs", inputs, "--output", self.output.resolve(),
                                         "--inventory-sha256", "0" * 64], timeout=10, capture_output=True, text=True)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("regular inventory.json", result.stderr)
                self.assertFalse(self.output.exists())
                inventory.unlink()

    def test_package_rejects_foreign_engine_target(self):
        inputs = self.root / "inputs"
        inputs.mkdir()
        (inputs / "inventory.json").write_bytes(b"{}")
        script = PACKAGER
        args = [str(script), "--inputs", str(inputs), "--output", str(self.output.resolve()),
                "--inventory-sha256", hashlib.sha256(b"{}").hexdigest()]

        def build(command, **kwargs):
            engine = command[-1]
            engine.mkdir()
            (engine / "build-id").write_text(engine.name + "\n")
            (engine / "pstack-gatekeeper").touch(mode=0o700)

        system, arch = ("darwin", "amd64") if os.uname().sysname == "Darwin" else ("linux", "arm64")
        metadata = json.dumps({"Settings": [{"Key": "GOOS", "Value": system}, {"Key": "GOARCH", "Value": arch}]})
        with (patch.object(sys, "argv", args), patch("subprocess.run", side_effect=build),
              patch("subprocess.check_output", return_value=metadata), patch("sys.stderr", new_callable=io.StringIO) as stderr):
            with self.assertRaises(SystemExit) as rejected:
                runpy.run_path(str(script))["main"]()
            self.assertEqual(rejected.exception.code, 2)
            self.assertIn("engine target", stderr.getvalue())
        self.assertFalse(self.output.exists())

    def test_local_package(self):
        """G2-9 Package the Python lifecycle launcher beside its verified private engine.
        G2-10 Give each packaged command a `--version` response with the product name, distribution version, build ID and upstream revision.
        G2-11 Version, status and recovery work before activation and after skill removal.
        G2-12 Refuse removal that would strand an active checkout.
        G2-13 Reject changed receipts, mismatched targets and unsafe paths.
        G2-15 Install the launcher in the package's `bin/` directory and resolve the matching engine from its verified receipt.
        """
        result = self.recipe(*self.media())
        self.assertEqual(result.returncode, 0, result.stderr)
        inputs = self.output.rename(self.root / "inputs")
        package = self.root.resolve() / "package"
        install = [sys.executable, "-IB", PACKAGER,
                   "--inputs", inputs, "--output", package, "--inventory-sha256"]
        bad = subprocess.run([*install, "0" * 64], capture_output=True, text=True)
        self.assertEqual(bad.returncode, 2, bad.stderr)
        self.assertIn("inventory digest", bad.stderr)
        self.assertFalse(package.exists())
        digest = hashlib.sha256((inputs / "inventory.json").read_bytes()).hexdigest()
        subprocess.run([*install, digest], check=True)
        launcher = package / "bin/pstack-gatekeeper"
        receipt = package / "receipt.json"
        original = receipt.read_bytes()
        record = json.loads(original)
        key = record["build"]
        engine = package / "libexec" / key / launcher.name
        root = self.root.resolve()
        checkout = root / "project"
        checkout.mkdir()
        marker = root / "invoked"
        decoy = root / launcher.name
        decoy.write_text('#!/bin/sh\ntouch "$HOME/invoked"\nexit 1\n')
        decoy.chmod(0o700)
        env = dict(HOME=str(root), PATH=str(root) + os.pathsep + os.environ["PATH"],
                   XDG_STATE_HOME=str(root / "s"), XDG_CACHE_HOME=str(root / "cache"),
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_ALLOW_PROTOCOL="")

        def run(*args, cwd=checkout):
            return subprocess.check_output(args, cwd=cwd, env=env, text=True)

        def inspect(*args, cwd=checkout, code=0, timeout=None, **extra):
            result = subprocess.run([launcher, *args], cwd=cwd, env=env | extra, capture_output=True, text=True,
                                    timeout=timeout)
            self.assertEqual(result.returncode, code, result.stdout + result.stderr)
            value = json.loads(result.stdout)
            if code:
                self.assertEqual(value["route"], "hold")
            return value

        version = run(launcher, "--version", cwd=root)
        for field in ("PStack Gatekeeper", "0.0.0-local", key, runpy.run_path(str(WRAPPER))["REV"]):
            self.assertIn(field, version)
        run("git", "init", "-qb", "main")
        run("git", "-c", "user.name=fixture", "-c", "user.email=fixture",
            "commit", "-qm", "base", "--allow-empty")
        run("git", "remote", "add", "origin", str(root / "offline.git"))
        run("git", "update-ref", "refs/remotes/origin/main", "HEAD")
        run("git", "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        self.assertEqual(inspect("check-removal", cwd=root)["status"], "empty")
        self.assertEqual(inspect("check-removal")["status"], "empty")
        config = checkout / ".git/config"
        before = config.read_bytes()
        self.assertEqual(inspect("recover")["status"], "off")
        self.assertEqual(config.read_bytes(), before)
        cache = root / "cache/pstack/no-mistakes" / key
        cache.mkdir(parents=True)
        shutil.copy2(engine, cache / "no-mistakes")
        shutil.copyfile(engine.with_name("LICENSE"), cache / "LICENSE")
        activate = [sys.executable, "-IB", SOURCE_BUILD, WRAPPER, "activate"]
        preview = json.loads(run(*activate))
        first = json.loads(run(*activate, "--accept", preview["digest"]))
        self.assertEqual(first["status"], "managed")
        first_url = run("git", "remote", "get-url", "no-mistakes").strip()
        active = config.read_bytes()
        linked = root / "linked"
        run("git", "worktree", "add", "-qb", "topic", linked)
        shortcut = root / "skills/gatekeeper"
        shutil.copytree(WRAPPER.parents[2] / "gatekeeper", shortcut)
        status = inspect("status", cwd=linked)
        self.assertEqual(status["owner"], "pstack-gatekeeper")
        shutil.rmtree(shortcut)
        self.assertEqual(inspect("status", cwd=linked), status)
        self.assertEqual(run(launcher, "--version", cwd=root), version)
        manifest = next((root / "s").rglob("manifest.json"))
        current = manifest.read_bytes()
        older = json.loads(current)
        older["revision"] = "a409f1eb5702f7a714c64d5e323349fdfbc24fd7"
        manifest.write_text(json.dumps(older))
        self.assertEqual(inspect("status", cwd=linked)["status"], "managed")
        manifest.write_bytes(current)
        self.assertIn("rollback", inspect("recover", cwd=linked)["next"])
        for folder in (root, linked):
            self.assertIn("Active", inspect("check-removal", cwd=folder, code=2)["reason"])
        alternate = root / "empty-state"
        env["XDG_STATE_HOME"] = str(alternate)
        other = root / "other"
        run("git", "init", "-q", other)
        saved_config = config.rename(root / "saved-config")
        try:
            os.mkfifo(config)
            for folder in (checkout, linked):
                inspect("status", cwd=folder, code=2, timeout=5)
            config.unlink()
            for kind in ("missing", "dangling", "linked"):
                if kind == "dangling":
                    config.symlink_to(root / "missing-config")
                elif kind == "linked":
                    config.symlink_to(saved_config)
                for folder in (checkout, linked):
                    for command in ("check-removal", "status", "recover", "rollback", "deactivate"):
                        inspect(command, cwd=folder, code=2)
                config.unlink(missing_ok=True)
        finally:
            saved_config.replace(config)
        for folder in (checkout, linked):
            self.assertIn("routing", inspect("check-removal", cwd=folder, code=2)["reason"])
            inspect("check-removal", cwd=folder, code=2, GIT_CONFIG=os.devnull)
            inspect("check-removal", cwd=folder, code=2, GIT_DIR=str(other / ".git"))
            nested = folder / "nested"
            nested.mkdir()
            inspect("check-removal", cwd=nested, code=2, GIT_CEILING_DIRECTORIES=str(folder))
            head = Path(run("git", "rev-parse", "--absolute-git-dir", cwd=folder).strip()) / "HEAD"
            saved_head = head.rename(head.with_name("saved-HEAD"))
            try:
                for location in (folder, nested):
                    inspect("check-removal", cwd=location, code=2)
                head.write_text("invalid HEAD\n")
                inspect("check-removal", cwd=nested, code=2)
            finally:
                saved_head.replace(head)
        run("git", "init", "-q", root)
        saved_head = (checkout / ".git/HEAD").rename(root / "saved-HEAD")
        try:
            inspect("check-removal", cwd=checkout / "nested", code=2)
        finally:
            saved_head.replace(checkout / ".git/HEAD")
        self.assertFalse(alternate.exists())
        self.assertEqual(config.read_bytes(), active)
        env["XDG_STATE_HOME"] = str(root / "s")
        rollback = inspect("rollback")
        self.assertEqual(rollback["status"], "preview")
        plan = inspect("deactivate")
        self.assertEqual(plan["status"], "preview")
        child = checkout / "nested"
        run("git", "init", "-q", child)
        child_config = child / ".git/config"
        original_child = child_config.read_bytes()
        self.assertEqual(inspect("status", cwd=child)["status"], "off")
        commands = [("status",), ("recover",), ("rollback",), ("deactivate",),
                    ("rollback", "--accept", rollback["digest"]), ("deactivate", "--accept", plan["digest"])]
        registration = manifest.parent.parent / "registered"
        run("git", "config", "extensions.worktreeConfig", "true")
        shared_config = config.read_bytes()
        approvals = {action: inspect(action)["digest"] for action in ("rollback", "deactivate")}
        local_config = Path(run("git", "rev-parse", "--absolute-git-dir", cwd=linked).strip()) / "config.worktree"
        local_target = root / "local-settings"
        for folder, path in ((checkout, config.with_name("config.worktree")), (linked, local_config)):
            path.symlink_to(local_target)
            for dangling in (True, False):
                if not dangling:
                    local_target.touch()
                for action in ("status", "recover", "rollback", "deactivate"):
                    inspect(action, cwd=folder, code=2)
                if folder == checkout:
                    for action in ("status", "recover"):
                        inspect(action, cwd=linked, code=2)
                    refusal = inspect("check-removal", cwd=linked, code=2, XDG_STATE_HOME=str(alternate))
                    self.assertIn("Git configuration", refusal["reason"])
                inspect("deactivate", "--accept", approvals["deactivate"], code=2)
                self.assertEqual(config.read_bytes(), shared_config)
            path.unlink()
            local_target.unlink()
        main_config = config.with_name("config.worktree")
        os.mkfifo(main_config)
        for action in ("status", "recover"):
            inspect(action, cwd=linked, code=2, timeout=5)
        main_config.unlink()
        origin = run("git", "remote", "get-url", "origin").strip()
        for setting, value in (("remote.no-mistakes.url", str(other)), ("remote.no-mistakes.pushurl", str(other)),
                               ("url.other.pushInsteadOf", first_url), ("remote.origin.url", str(other)),
                               ("remote.origin.pushurl", str(other)), ("url.other.insteadOf", origin),
                               ("url.other.pushInsteadOf", origin)):
            run("git", "config", "--worktree", setting, value, cwd=linked)
            local = local_config.read_bytes()
            for folder in (checkout, linked):
                for command in ("status", "recover"):
                    conflict = inspect(command, cwd=folder)
                    self.assertEqual(conflict["status"], "conflict")
                    self.assertIsNone(conflict["owner"])
                    self.assertNotIn("Preview rollback", conflict.get("next", ""))
            for action, digest in approvals.items():
                inspect(action, code=2)
                inspect(action, "--accept", digest, code=2)
            self.assertEqual(config.read_bytes(), shared_config)
            self.assertEqual(local_config.read_bytes(), local)
            local_config.unlink()
        config.write_bytes(active)
        saved_registration = registration.rename(root / "saved-registration")
        try:
            for command in ("status", "recover"):
                conflict = inspect(command, cwd=linked)
                self.assertEqual(conflict["status"], "conflict")
                self.assertIsNone(conflict["owner"])
            for command in commands[2:]:
                inspect(*command, cwd=linked, code=2)
            self.assertEqual(config.read_bytes(), active)
        finally:
            saved_registration.replace(registration)
        hook = Path(first_url) / "hooks/pre-receive"
        original_hook = hook.read_bytes()
        try:
            hook.write_bytes(b"changed")
            for command in commands:
                inspection = command[0] in ("status", "recover")
                result = inspect(*command, cwd=linked, code=0 if inspection else 2)
                if inspection:
                    self.assertEqual(result["status"], "conflict")
                    self.assertIsNone(result["owner"])
                self.assertIn("Stop publication", result["reason"])
                self.assertNotIn("restore", result["reason"])
                if command[0] == "recover":
                    self.assertNotIn("restore", result["next"])
            self.assertEqual(config.read_bytes(), active)
        finally:
            hook.write_bytes(original_hook)
        copied = root / "copied linked"
        shutil.copytree(linked, copied)
        self.assertEqual(inspect("deactivate", cwd=linked)["status"], "preview")
        for command in commands:
            inspect(*command, cwd=copied / "nested", code=2)
            inspect(*command, cwd=child, code=2, GIT_DIR=str(checkout / ".git"), GIT_WORK_TREE=str(checkout))
            inspect(*command, cwd=linked, code=2, GIT_CONFIG=os.devnull)
        self.assertEqual(inspect("status", cwd=linked), status)
        self.assertEqual(config.read_bytes(), active)
        (child / ".git/HEAD").unlink()
        for command in commands:
            inspect(*command, cwd=child, code=2)
        self.assertEqual(inspect("recover", cwd=child, NO_MISTAKES_GATE="1")["status"], "outer-run")
        self.assertEqual(child_config.read_bytes(), original_child)
        self.assertEqual(config.read_bytes(), active)
        inspect("deactivate", "--accept", "stale", code=2)
        self.assertEqual(config.read_bytes(), active)
        self.assertEqual(inspect("deactivate", "--accept", plan["digest"])["status"], "off")
        self.assertEqual(config.read_bytes(), before)
        preview = json.loads(run(*activate))
        second = json.loads(run(*activate, "--accept", preview["digest"]))
        self.assertNotEqual(second["generation"], first["generation"])
        self.assertNotEqual(run("git", "remote", "get-url", "no-mistakes").strip(), first_url)
        second_manifest = manifest.parent.parent / second["generation"] / "manifest.json"
        record2 = json.loads(second_manifest.read_bytes())
        record2["previous"] = first["generation"]
        second_manifest.write_text(json.dumps(record2))
        unmodified = config.read_bytes()
        run("git", "config", "extensions.worktreeConfig", "true")
        approved = inspect("rollback")["digest"]
        deactivate = inspect("deactivate")["digest"]
        shared_config = config.read_bytes()
        override = root / "conditional-origin"
        run("git", "config", "--file", override, "url.other.pushInsteadOf", origin)
        run("git", "config", "--worktree", f"includeIf.hasconfig:remote.*.url:{first_url}.path",
            override, cwd=linked)
        local = local_config.read_bytes()
        self.assertEqual(run("git", "remote", "get-url", "--push", "origin", cwd=linked).strip(), origin)
        self.assertEqual(run("git", "-c", f"remote.no-mistakes.url={first_url}", "remote", "get-url",
                             "--push", "origin", cwd=linked).strip(), "other")
        for action, approval in (("rollback", approved), ("deactivate", deactivate)):
            for args in ((), ("--accept", approval)):
                refusal = inspect(action, *args, code=2)
                self.assertIn("conditional", refusal["reason"])
                self.assertEqual(config.read_bytes(), shared_config)
                self.assertEqual(local_config.read_bytes(), local)
                self.assertTrue(registration.is_file())
        local_config.unlink()
        for rule in ("insteadOf", "pushInsteadOf"):
            run("git", "config", "--worktree", "url.other." + rule, first_url, cwd=linked)
            local = local_config.read_bytes()
            inspect("rollback", code=2)
            inspect("rollback", "--accept", approved, code=2)
            self.assertEqual(config.read_bytes(), shared_config)
            self.assertEqual(local_config.read_bytes(), local)
            local_config.unlink()
        config.write_bytes(unmodified)
        rollback = inspect("rollback", cwd=linked)
        second_config = config.read_bytes()
        active_url = run("git", "remote", "get-url", "no-mistakes").strip()
        for url in (active_url, first_url):
            bare_config = Path(url) / "config"
            saved = bare_config.rename(root / "saved-bare-config")
            try:
                for kind in ("symlink", "fifo"):
                    if kind == "symlink":
                        bare_config.symlink_to(saved)
                    else:
                        os.mkfifo(bare_config)
                    if url == active_url:
                        for command in ("status", "recover"):
                            conflict = inspect(command, cwd=linked, timeout=5)
                            self.assertEqual(conflict["status"], "conflict")
                            self.assertIsNone(conflict["owner"])
                        inspect("deactivate", code=2, timeout=5)
                    inspect("rollback", cwd=linked, code=2, timeout=5)
                    inspect("rollback", "--accept", rollback["digest"], cwd=linked, code=2, timeout=5)
                    self.assertEqual(config.read_bytes(), second_config)
                    bare_config.unlink()
            finally:
                saved.replace(bare_config)
        unrelated = root / "operator-file"
        unrelated.write_bytes(b"private data")
        registration.rename(saved_registration)
        registration.hardlink_to(unrelated)
        os.utime(unrelated, (1000000000, 1000000000))
        original_stat = unrelated.stat()
        try:
            for command in ("status", "recover", "rollback", "deactivate"):
                inspect(command, cwd=linked, code=2)
            inspect("rollback", "--accept", rollback["digest"], cwd=linked, code=2)
            self.assertEqual(config.read_bytes(), second_config)
            self.assertEqual(unrelated.stat().st_mtime_ns, original_stat.st_mtime_ns)
            self.assertEqual(unrelated.stat().st_atime_ns, original_stat.st_atime_ns)
            self.assertEqual(unrelated.read_bytes(), b"private data")
        finally:
            saved_registration.replace(registration)
        restored = inspect("rollback", "--accept", rollback["digest"], cwd=linked)
        self.assertEqual(restored["status"], "managed")
        self.assertEqual(restored["generation"], first["generation"])
        self.assertEqual(run("git", "remote", "get-url", "no-mistakes").strip(), first_url)
        plan = inspect("deactivate")
        self.assertEqual(inspect("deactivate", "--accept", plan["digest"])["status"], "off")
        self.assertEqual(config.read_bytes(), before)
        self.assertIn("Retained", inspect("check-removal", cwd=root, code=2)["reason"])
        for subdir in (".", "nested"):
            result = inspect("check-removal", cwd=linked / subdir, XDG_STATE_HOME=str(alternate))
            self.assertEqual(result["status"], "empty")
            inspect("check-removal", cwd=copied / subdir, code=2, XDG_STATE_HOME=str(alternate))
        run("git", "config", "extensions.worktreeConfig", "true")
        local_config.symlink_to(local_target)
        inspect("check-removal", cwd=linked, code=2, XDG_STATE_HOME=str(alternate))
        inspect("check-removal", cwd=checkout, code=2, XDG_STATE_HOME=str(alternate))
        local_config.unlink()
        for owner, sibling in ((linked, checkout), (checkout, linked)):
            run("git", "config", "--worktree", "remote.no-mistakes.url", first_url, cwd=owner)
            inspect("check-removal", cwd=sibling, code=2, XDG_STATE_HOME=str(alternate))
            self.assertEqual(run("git", "remote", "get-url", "no-mistakes", cwd=owner).strip(), first_url)
            run("git", "config", "--worktree", "--unset", "remote.no-mistakes.url", cwd=owner)
            self.assertEqual(inspect("check-removal", cwd=sibling, XDG_STATE_HOME=str(alternate))["status"], "empty")

        record["target"] = ["Other", "unsupported"]
        receipt.write_text(json.dumps(record))
        source = launcher.read_bytes()
        launcher.write_bytes(source.replace(hashlib.sha256(original).hexdigest().encode(),
                                            hashlib.sha256(receipt.read_bytes()).hexdigest().encode()))
        self.assertIn("architecture", inspect("--version", code=2)["reason"])
        launcher.write_bytes(source)
        receipt.write_bytes(original)
        saved = engine.rename(root / "saved")
        engine.symlink_to(saved)
        inspect("status", code=2)
        engine.unlink()
        shutil.copy2(decoy, engine)
        inspect("status", code=2)
        forged = json.loads(original)
        forged["files"][str(engine.relative_to(package))] = hashlib.sha256(engine.read_bytes()).hexdigest()
        receipt.write_text(json.dumps(forged))
        inspect("status", code=2)
        receipt.write_bytes(original)
        saved.replace(engine)
        (package / "libexec/no-mistakes.py").write_text(f"open({str(marker)!r}, 'w').close()")
        inspect("status", code=2)
        self.assertFalse(marker.exists())

    @unittest.skipUnless(MEDIA, "Set PSTACK_GATE_MEDIA to the retained archives")
    def test_verifier_settings(self):
        """EX-1 "Yes, keep the two products’ settings separate" """
        source = runpy.run_path(str(WRAPPER))["unpack"](Path(MEDIA) / "no-mistakes.tar.gz", self.root)
        verifier = ".github/actions/require-no-mistakes/verify.py"
        stock = runpy.run_path(str(source / verifier))["exemption_reason"]
        subprocess.run(["git", "apply", "--no-index", "--unidiff-zero", "--include=" + verifier,
                        RECIPE.parent / "gatekeeper/publication.patch"], cwd=source, check=True)
        isolated = runpy.run_path(str(source / verifier))["exemption_reason"]
        for setting, value, author in (("AUTHORS", "alice", "alice"), ("BOT_AUTHORS", "true", "ci[bot]"),
                                       ("HEAD_BRANCHES", "topic", "bob")):
            facts = SimpleNamespace(author=author, head_ref="topic")
            for prefix in ("NM_", "PSTACK_GATEKEEPER_"):
                key = prefix + "EXEMPT_" + setting
                with self.subTest(key=key), patch.dict(os.environ, {key: value}, clear=True):
                    self.assertEqual(bool(stock(facts)), prefix == "NM_")
                    self.assertEqual(bool(isolated(facts)), prefix == "PSTACK_GATEKEEPER_")

    @unittest.skipUnless(MEDIA, "Set PSTACK_GATE_MEDIA to the retained archives")
    def test_trial_verifier_guidance(self):
        source = runpy.run_path(str(WRAPPER))["unpack"](Path(MEDIA) / "no-mistakes.tar.gz", self.root)
        verifier = ".github/actions/require-no-mistakes/verify.py"
        subprocess.run(["git", "apply", "--no-index", "--unidiff-zero", "--include=" + verifier,
                        RECIPE.parent / "gatekeeper/publication.patch"], cwd=source, check=True)
        signature = "Updates from [git push pstack-gatekeeper](https://github.com/mdsmithaustin/pstack)"
        marker = signature + '\n<!-- pstack-gatekeeper-pipeline-attestation:v1 '
        for body, reason in (
            ("", "signature"),
            (signature, "missing structured"),
            (marker + '{"head_sha":"old","steps":[]} -->', "does not match"),
            (marker + '{"head_sha":"current","steps":[]} -->', "review (missing)"),
        ):
            with self.subTest(reason=reason):
                result = subprocess.run(
                    [sys.executable, "-IB", source / verifier], capture_output=True, text=True,
                    env={"PR_BODY": body, "PR_HEAD_SHA": "current", "PR_AUTHOR": "fixture"},
                )
                self.assertEqual(result.returncode, 1)
                self.assertIn(reason, result.stderr)
                self.assertIn("PStack Gatekeeper", result.stderr)
                self.assertIn("private trial cannot publish", result.stderr)
                self.assertIn("operator review", result.stderr)
                self.assertNotIn("git push", result.stderr)

    def test_isolated_delivery(self):
        """
        G3-1 "| CLI and skills | `pstack-gatekeeper`, `/gatekeeper`, `$gatekeeper`. Keep `/setup-pstack` for setup. |"
        G3-2 "| Team policy and local remote | `.pstack-gatekeeper.yaml` and `pstack-gatekeeper`. A policy can require a gate. Only approved local registration selects an owner. |"
        G3-3 "| Git preference and environment | `pstack.gatekeeperOffer` and `PSTACK_GATEKEEPER_*`. Detect nested runs and sandbox restrictions before filtering inherited variables. |"
        G3-4 "| State and cache | Use `pstack/gatekeeper/` under separate state and cache roots. Key private state by Git common directory and generation. Check socket path limits. |"
        G3-6 "| Generated records | Give checks, PR ownership markers, attestations and evidence markers distinct identities. Verify readers before enabling writers. Preserve existing PR text and evidence or refuse an ambiguous update. |"
        G3-7 "- [ ] **Change** Move new engine readers and writers to the [new names](#what-changes-for-an-operator). Cover hooks, the daemon, nested calls, recovery, evidence, generated commits and PR ownership. Remove embedded upstream skill installation and refresh paths."
        G3-9 "- [ ] **Unit** Round-trip every generated name. Check hook targets, environment isolation, socket length, marker ownership, attestation consumers and the existing trial installation guard."
        G3-10 "- [ ] **Live** Build the patched engine. Run against a local origin with both products installed. Exercise evidence publication against a local double, recovery and a PR update. Compare refs, tags, comments, logs and upstream files. Preserve author text and foreign evidence."
        G3-11 "- [ ] **Performance** Time a local hook delivery with simulated providers against the previous engine on identical commits. Apply the shared budget."
        G3-12 "Retain the original source archive at `91d52d7b96068808cfc2f49c872b81957028a3fc`, its SHA-256, license, patch, prior versions and the unmodified comparison binaries. Include Go 1.25.0, Python, Git and the module proxy verified against `go.sum`. Use fresh caches, `GOTOOLCHAIN=local`, `GOWORK=off`, read-only module files, native target and CGO disabled. Run the [offline recipe](../tools/integrations/gate.md) against local archives. Require a passing `TestPstack` in all eight packages and the expected IPC identifier. Archive the launcher, help, engine, license and full build receipt. Verify the branch inventory on the installed package."
        """
        args = self.media()
        previous, prior = self.retained_pilot()
        result = self.recipe(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        inputs = self.output.rename(self.root / "inputs")
        result = self.recipe("candidate", "--inputs", inputs)
        self.assertEqual(result.returncode, 0, result.stderr)
        pilot = self.output.resolve()
        pkg = self.root.resolve() / "package"
        digest = hashlib.sha256((inputs / "inventory.json").read_bytes()).hexdigest()
        subprocess.run(
            [
                sys.executable,
                "-IB",
                PACKAGER,
                "--isolated",
                "--inputs",
                inputs,
                "--inventory-sha256",
                digest,
                "--output",
                pkg,
            ],
            check=True,
        )
        pkg = pkg.rename(self.root.resolve() / "installed")
        receipt = json.loads((pkg / "receipt.json").read_text())
        self.assertEqual(receipt["schema"], 2)
        build = json.loads((pkg / "libexec" / receipt["build"] / "build.json").read_bytes())
        fixtures = RECIPE.parents[2] / "tests/tools/integrations/gatekeeper/fixtures.patch"
        self.assertEqual(build["isolation"]["fixtures.patch"], hashlib.sha256(fixtures.read_bytes()).hexdigest())
        self.assertFalse(list(pkg.rglob("*.patch")))
        version = subprocess.check_output([pkg / "bin/pstack-gatekeeper", "--version"], text=True, cwd=self.root)
        self.assertIn("PStack Gatekeeper", version)
        self.assertIn(receipt["build"], version)
        self.check_delivery(pkg, pilot, receipt)
        upgrade = runpy.run_path(str(RECIPE.parents[1] / "check_gate_upgrade.py"))
        upgrade["isolated_round_trip"](previous, prior, pkg)

    def retained_pilot(self):
        media = Path(MEDIA).absolute() / "pilot"
        previous = self.retained_source()
        published = (media / "anyharness.patch").read_bytes()
        self.assertEqual(hashlib.sha256(published).hexdigest(), PILOT_PATCH)
        (previous / WRAPPER.relative_to(RECIPE.parents[2]).with_suffix("") / "anyharness.patch").write_bytes(published)
        recipe = previous / "tools/integrations/gate.py"
        inputs, prior = (self.root.resolve() / name for name in ("pilot-inputs", "prior-pilot"))
        env = os.environ | {"PATH": str(media / "go/bin") + os.pathsep + os.environ["PATH"]}
        for args in ((*self.media("pilot"), "--output", inputs), ("candidate", "--inputs", inputs, "--output", prior)):
            subprocess.run([sys.executable, "-IB", recipe, *args], env=env, check=True)
        return previous, prior

    def test_retained_pilot_source_matches_its_digest(self):
        self.retained_source()

    def retained_source(self):
        root = RECIPE.parents[2]
        previous = self.root.resolve() / "a98f8f81c25bc42e41f1c761d3c417e08dd4e790"
        fixtures = root / "tests/tools/integrations/gatekeeper"
        digest = hashlib.sha256()
        for path in (WRAPPER, WRAPPER.with_suffix("") / "managed.py", WRAPPER.with_suffix("") / "anyharness.patch",
                     WRAPPER.with_suffix("") / "LICENSE", RECIPE, RECIPE.with_name("candidate-wrapper.patch"),
                     RECIPE.with_name("gatekeeper.patch")):
            if path.name == "anyharness.patch":
                digest.update(bytes.fromhex(PILOT_PATCH))
                continue
            target = previous / path.relative_to(root)
            target.parent.mkdir(parents=True, exist_ok=True)
            source = path if path.name == "LICENSE" else fixtures / (path.name + ".fixture")
            shutil.copyfile(source, target)
            digest.update(hashlib.sha256(target.read_bytes()).digest())
        self.assertEqual(digest.hexdigest(), "cc8112532fc56281c02e885e0788e12266ea2996a186adefc152a1308b029af6")
        shutil.copyfile(fixtures / "check_gate_upgrade.py.fixture", previous / "tools/check_gate_upgrade.py")
        return previous

    def check_delivery(self, pkg, pilot, receipt):
        import sqlite3
        import statistics
        import time
        from contextlib import ExitStack, closing

        with ExitStack() as cleanup:
            root = self.root.resolve() / "delivery"
            root.mkdir(mode=0o700)
            env = dict(
                HOME=str(root),
                PATH=os.environ["PATH"],
                GIT_ALLOW_PROTOCOL="file",
                GIT_CONFIG_NOSYSTEM="1",
                GIT_CONFIG_GLOBAL=os.devnull,
                NO_MISTAKES_TELEMETRY="0",
                PSTACK_GATEKEEPER_TELEMETRY="0",
            )

            def run(*args, cwd=root, settings=env, expect=None):
                p = subprocess.run(args, cwd=cwd, env=settings, text=True, capture_output=True, timeout=45)
                if expect:
                    self.assertNotEqual(p.returncode, 0)
                    self.assertIn(expect, p.stderr)
                elif p.returncode:
                    raise RuntimeError((p.args, p.stdout, p.stderr))
                return p.stdout.strip()

            launcher = pkg / "bin/pstack-gatekeeper"

            def stop(binary, home, settings, checkout):
                try:
                    if os.path.lexists(home / "socket"):
                        run(binary, "daemon", "stop", cwd=checkout, settings=settings)
                    self.assertFalse(os.path.lexists(home / "socket"))
                except BaseException as error:
                    self.retain_fixture = True
                    error.add_note(f"Retained daemon fixture at {self.root}")
                    raise

            def removal_held(folder, trial_settings):
                refusal = subprocess.run([launcher, "check-removal"], cwd=folder, env=trial_settings,
                                         capture_output=True, text=True, timeout=15)
                self.assertEqual(refusal.returncode, 2, refusal.stdout)
                response = json.loads(refusal.stdout)
                self.assertEqual(response["route"], "hold")
                self.assertIn("trial", response["reason"])

            origin = root / "origin.git"
            run("git", "init", "--bare", "-b", "main", origin)
            seed = root / "seed"
            run("git", "clone", origin, seed)
            policy_log = root / "policy.log"
            for team in ("no-mistakes", "pstack-gatekeeper"):
                (seed / ("." + team + ".yaml")).write_text(
                    "commands:\n"
                    f"  test: 'test -s fixture.txt && echo {team} test >> {policy_log}'\n"
                    f"  lint: 'test -s fixture.txt && echo {team} lint >> {policy_log}'\n"
                )
            run("git", "add", ".", cwd=seed)
            run("git", "config", "user.name", "fixture", cwd=seed)
            run("git", "config", "user.email", "fixture@example.org", cwd=seed)
            run("git", "commit", "-qm", "base", cwd=seed)
            run("git", "push", "origin", "main", cwd=seed)
            sentinel = root / ".agents/skills/no-mistakes/SKILL.md"
            sentinel.parent.mkdir(parents=True)
            sentinel.write_bytes(b"operator edit")
            hooks = []
            for name, folder, prefix, remote in [
                ("pilot", pilot, "NM_", "no-mistakes"),
                ("isolated", pkg / "libexec" / receipt["build"], "PSTACK_GATEKEEPER_", "pstack-gatekeeper"),
            ]:
                binary = folder / "pstack-gatekeeper"
                checkout = root / name
                run("git", "clone", origin, checkout)
                run("git", "config", "user.name", "fixture", cwd=checkout)
                run("git", "config", "user.email", "fixture@example.org", cwd=checkout)
                home = root / ("pstack-nm-trial" if name == "pilot" else "pstack-gatekeeper-trial")
                home.mkdir(mode=0o700)
                settings = env | {prefix + "HOME": str(home), prefix + "TEST_START_DAEMON": "1"}
                agent = root / (name + "-claude")
                agent.write_text(
                    """#!/bin/sh
    cat >/dev/null
    test "$(cat fixture.txt)" = "test fixture" || exit 1
    printf '%s %s %s\\n' "${NO_MISTAKES_GATE:-absent}" "${PSTACK_GATEKEEPER_GATE:-absent}" "${NM_HOME:-absent}" >> """
                    + str(root / (name + ".events"))
                    + """
    echo '{"type":"result","subtype":"success","result":"ok","structured_output":{"findings":[],"summary":"Read fixture.txt","tested":["cat fixture.txt"],"testing_summary":"Read test fixture","artifacts":[{"label":"cat fixture.txt","content":"test fixture"}],"scenarios":[{"name":"read fixture","live":true,"result":"pass","evidence":"cat fixture.txt","reason":""}],"verdict":"go","risk_level":"low","risk_rationale":"fixture","risk_scope":"source-or-external","reviewed_paths":["fixture.txt"]}}'
    """
                )
                agent.chmod(0o700)
                (home / "config.yaml").write_text(f"agent: claude\nagent_path_override:\n  claude: {agent}\n")
                if name == "isolated":
                    settings["NM_HOME"] = str(root / "pstack-nm-trial")
                    shell = root / "login-shell"
                    shell.write_text(
                        '#!/bin/sh\nexport NM_HOME="$HOME/pstack-nm-trial" NO_MISTAKES_GATE=1\n'
                        'touch "$HOME/login-read"\nexec /bin/sh "$@"\n'
                    )
                    shell.chmod(0o700)
                    settings["SHELL"] = str(shell)
                    for pilot_offer, isolated_offer, expected in (("false", "true", "prepare"), ("true", "false", None)):
                        run("git", "config", "pstack.noMistakesOffer", pilot_offer, cwd=checkout)
                        run("git", "config", "pstack.gatekeeperOffer", isolated_offer, cwd=checkout)
                        result = run(
                            sys.executable, "-IB", "-c",
                            "import json, runpy, sys; offer = runpy.run_path(sys.argv[1])['wrapper_offer']; "
                            "print(json.dumps(offer(dict(tools=dict(git=True), cached=False), dict(status='off'))))",
                            pkg / "libexec/no-mistakes.py", cwd=checkout, settings=settings,
                        )
                        self.assertEqual(json.loads(result), expected)
                        self.assertIsNone(json.loads(run(launcher, "status", cwd=checkout, settings=settings))["offer"])
                    key = hashlib.sha256(os.fsencode(checkout / ".git")).hexdigest()[:16]
                    linked = root / "linked"
                    run("git", "worktree", "add", "--detach", linked, cwd=checkout)
                    unregistered = root / ".pstack-gatekeeper/repos/example.git"
                    run("git", "init", "--bare", unregistered)
                    for hook in ("pre-receive", "post-receive"):
                        path = unregistered / "hooks" / hook
                        path.write_text("#!/bin/sh\nexit 0\n")
                        path.chmod(0o700)
                    run("git", "remote", "add", remote, unregistered, cwd=checkout)
                    before = (checkout / ".git/config").read_bytes()
                    for unowned in (env, env | {"PSTACK_GATEKEEPER_HOME": str(unregistered.parent.parent)}):
                        for folder in (checkout, linked):
                            for command in ("status", "recover"):
                                info = json.loads(run(launcher, command, cwd=folder, settings=unowned))
                                self.assertEqual(info["status"], "conflict")
                                self.assertIsNone(info["owner"])
                                if command == "recover":
                                    self.assertEqual(info["next"], info["reason"])
                            for command in ("rollback", "deactivate", "check-removal"):
                                refusal = subprocess.run([launcher, command], cwd=folder, env=unowned,
                                                         capture_output=True, text=True, timeout=15)
                                self.assertEqual(refusal.returncode, 2, refusal.stdout)
                                self.assertEqual(json.loads(refusal.stdout)["route"], "hold")
                    self.assertEqual((checkout / ".git/config").read_bytes(), before)
                    run("git", "remote", "remove", remote, cwd=checkout)
                    for owner in ("nm", "gatekeeper"):
                        marker = root / ".local/state/pstack" / owner / key / "registered"
                        marker.parent.mkdir(parents=True, mode=0o700)
                        marker.write_bytes(b"retained")
                        before = (checkout / ".git/config").read_bytes()
                        for folder in (checkout, linked):
                            for command in ("status", "recover"):
                                info = json.loads(run(launcher, command, cwd=folder, settings=settings))
                                self.assertEqual(info["status"], "conflict")
                            run(binary, "init", "--skip-user-skill", cwd=folder, settings=settings,
                                expect="registration already occupied")
                        self.assertEqual((checkout / ".git/config").read_bytes(), before)
                        self.assertEqual(marker.read_bytes(), b"retained")
                        self.assertFalse((home / "state.sqlite").exists())
                        self.assertFalse((home / "repos").exists())
                        marker.unlink()
                    for folder in (checkout, linked):
                        self.assertEqual(json.loads(run(launcher, "check-removal", cwd=folder, settings=settings))["status"], "empty")
                    alias = root / ("a" * 85)
                    alias.symlink_to(root, target_is_directory=True)
                    run(binary, "init", "--skip-user-skill", cwd=checkout,
                        settings=settings | {"PSTACK_GATEKEEPER_HOME": str(alias / home.name)},
                        expect="socket path too long")
                    self.assertFalse((home / "state.sqlite").exists())
                    self.assertFalse((home / "repos").exists())
                    run(binary, "init", cwd=checkout, settings=settings, expect="requires --skip-user-skill")
                    for conflict in ("no-mistakes", "pstack-gatekeeper"):
                        run("git", "remote", "add", conflict, str(origin), cwd=checkout)
                        before = (checkout / ".git/config").read_bytes()
                        run(
                            binary,
                            "init",
                            "--skip-user-skill",
                            cwd=checkout,
                            settings=settings,
                            expect="already occupied",
                        )
                        self.assertEqual((checkout / ".git/config").read_bytes(), before)
                        run("git", "remote", "remove", conflict, cwd=checkout)

                cleanup.callback(stop, binary, home, settings, checkout)
                run(binary, "init", "--skip-user-skill", cwd=checkout, settings=settings)
                self.assertTrue((home / "socket").is_socket())
                gate = Path(run("git", "remote", "get-url", remote, cwd=checkout))
                self.assertEqual(gate.parent, home / "repos")
                self.assertEqual(sentinel.read_bytes(), b"operator edit")
                for hook in ["pre-receive", "post-receive"]:
                    self.assertTrue(os.access(gate / "hooks" / hook, os.X_OK))
                self.assertIn("running", run(binary, "daemon", "status", cwd=checkout, settings=settings))
                if name == "isolated":
                    self.assertEqual(
                        json.loads(run(launcher, "status", cwd=checkout, settings=settings))["status"], "trial"
                    )
                    for folder in (checkout, linked):
                        for command in ("status", "recover"):
                            info = json.loads(run(launcher, command, cwd=folder, settings=settings))
                            self.assertEqual(info["status"], "trial")
                        removal_held(folder, settings)

                    def trial_conflict(folder):
                        config = folder / ".git/config"
                        before = config.read_bytes()
                        head = run("git", "rev-parse", "HEAD", cwd=folder)
                        for command in ("status", "recover"):
                            info = json.loads(run(launcher, command, cwd=folder, settings=settings))
                            self.assertEqual(info["status"], "conflict")
                            self.assertIsNone(info["owner"])
                            if command == "recover":
                                self.assertEqual(info["next"], info["reason"])
                            self.assertEqual(config.read_bytes(), before)
                            self.assertEqual(run("git", "rev-parse", "HEAD", cwd=folder), head)

                    alias = root / "linked.sqlite"
                    alias.hardlink_to(home / "state.sqlite")
                    try:
                        trial_conflict(checkout)
                    finally:
                        alias.unlink()

                    pilot_gate = Path(run("git", "remote", "get-url", "no-mistakes", cwd=root / "pilot"))
                    for relative in ("objects", "objects/pack", "objects/info", "refs", "refs/heads", "refs/tags",
                                     "refs/pstack-gatekeeper", "logs", "reftable", "packed-refs",
                                     "refs/heads/shared", "refs/tags/shared"):
                        path = gate / relative
                        saved = path.rename(home / "saved-storage") if path.exists() else None
                        try:
                            if relative in ("packed-refs", "refs/heads/shared", "refs/tags/shared"):
                                path.hardlink_to(pilot_gate / "HEAD")
                            else:
                                target = "refs" if relative in ("refs/pstack-gatekeeper", "logs", "reftable") else relative
                                path.symlink_to(pilot_gate / target, target_is_directory=True)
                            trial_conflict(checkout)
                        finally:
                            path.unlink(missing_ok=True)
                            if saved:
                                saved.rename(path)
                    alternates = gate / "objects/info/alternates"
                    alternates.write_text(str(pilot_gate / "objects") + "\n")
                    try:
                        trial_conflict(checkout)
                    finally:
                        alternates.unlink()
                    oid = run("git", "hash-object", "-w", "HEAD", cwd=gate)
                    shared = root / "linked-object"
                    shared.hardlink_to(gate / "objects" / oid[:2] / oid[2:])
                    try:
                        trial_conflict(checkout)
                    finally:
                        shared.unlink()
                    for command in ("status", "recover"):
                        self.assertEqual(json.loads(run(launcher, command, cwd=checkout, settings=settings))["status"], "trial")
                    for hook_name in ("pre-receive", "post-receive"):
                        hook = gate / "hooks" / hook_name
                        original = hook.read_bytes()
                        replacement = (pilot_gate / "hooks" / hook_name).read_bytes()
                        hook.write_bytes(replacement)
                        trial_conflict(checkout)
                        self.assertEqual(hook.read_bytes(), replacement)
                        hook.write_bytes(b'#!/bin/sh\ntouch "$HOME/hook-ran"\nexit 0\n' + original)
                        trial_conflict(checkout)
                        self.assertFalse((root / "hook-ran").exists())
                        hook.write_bytes(original)
                    run("git", "config", "--worktree", "core.hooksPath", pilot_gate / "hooks", cwd=gate)
                    trial_conflict(checkout)
                    run("git", "config", "--worktree", "core.hooksPath", gate / "hooks", cwd=gate)
                    foreign = root / "foreign"
                    run("git", "clone", origin, foreign)
                    run("git", "remote", "add", remote, gate, cwd=foreign)
                    trial_conflict(foreign)
                    for folder in (checkout, gate):
                        run("git", "remote", "set-url", "origin", foreign, cwd=folder)
                        trial_conflict(checkout)
                        run("git", "remote", "set-url", "origin", origin, cwd=folder)
                        run("git", "remote", "set-url", "--push", "origin", foreign, cwd=folder)
                        trial_conflict(checkout)
                        run("git", "config", "--unset", "remote.origin.pushurl", cwd=folder)
                    for folder in (checkout, gate):
                        run("git", "remote", "set-url", "origin", foreign, cwd=folder)
                    trial_conflict(checkout)
                    for folder in (checkout, gate):
                        run("git", "remote", "set-url", "origin", origin, cwd=folder)
                    other_gate = gate.with_name("abcdef012345.git")
                    shutil.copytree(gate, other_gate)
                    run("git", "remote", "set-url", remote, other_gate, cwd=checkout)
                    trial_conflict(checkout)
                    run("git", "remote", "set-url", remote, gate, cwd=checkout)
                    run("git", "worktree", "remove", linked, cwd=checkout)
                    self.assertEqual(
                        json.loads(
                            run(launcher, "recover", cwd=checkout, settings=settings | {"NO_MISTAKES_GATE": "1"})
                        )["status"],
                        "outer-run",
                    )
                    inventory = run(binary, "axi", "status", "--branch", "main", cwd=checkout, settings=settings)
                    self.assert_initial_inventory(inventory, gate)
                    long = root / ("x" * 85) / home.name
                    long.mkdir(parents=True)
                    short = root / "short"
                    short.symlink_to(long.parent, target_is_directory=True)
                    run(binary, "daemon", "status", cwd=checkout,
                        settings=settings | {"PSTACK_GATEKEEPER_HOME": str(short / home.name)},
                        expect="socket path too long")
                    run(
                        binary,
                        "daemon",
                        "status",
                        cwd=checkout,
                        settings=settings | {"PSTACK_GATEKEEPER_HOME": str(long)},
                        expect="socket path too long",
                    )
                    stop(binary, home, settings, checkout)
                    run(binary, "daemon", "start", cwd=checkout, settings=settings)
                    self.assertTrue((home / "socket").is_socket())

                hooks.append((name, remote, checkout, settings, home, binary))
            (seed / "fixture.txt").write_text("test fixture\n")
            run("git", "add", "fixture.txt", cwd=seed)
            run("git", "commit", "-qm", "fixture", cwd=seed)
            head = run("git", "rev-parse", "HEAD", cwd=seed)
            for _, _, checkout, _, _, _ in hooks:
                run("git", "fetch", seed, head, cwd=checkout)
            samples = {name: [] for name, *_ in hooks}
            for index in range(6):
                for name, remote, checkout, settings, home, binary in hooks:
                    branch = f"fixture-{index}"
                    policy_log.write_text("")
                    if not index:
                        real = binary.rename(binary.with_suffix(".real"))
                        trace = root / (name + ".hooks")
                        binary.write_text(
                            '#!/bin/sh\nprintf "%s %s %s\\n" "$0" "$1" "$2" >> "$HOME/' + trace.name
                            + '"\nexec "$0.real" "$@"\n'
                        )
                        binary.chmod(0o700)
                    start = time.monotonic_ns()
                    p = subprocess.run(
                        [
                            "git",
                            "push",
                            "-o",
                            remote + ".skip=push,pr,ci",
                            "-o",
                            remote + ".intent=Rml4dHVyZQ==",
                            remote,
                            head + ":refs/heads/" + branch,
                        ],
                        cwd=checkout,
                        env=settings,
                        text=True,
                        capture_output=True,
                        timeout=40,
                    )
                    elapsed = (time.monotonic_ns() - start) / 1e6

                    if not index:
                        real.replace(binary)
                        self.assertEqual(trace.read_text().splitlines(),
                                         [f"{binary} daemon admit-push", f"{binary} daemon notify-push"])
                    self.assertEqual(p.returncode, 0, p.stderr)
                    self.assertIn("Pipeline started", p.stderr)
                    with closing(sqlite3.connect(f"file:{home}/state.sqlite?mode=ro", uri=True)) as db:
                        for _ in range(100):
                            row = db.execute(
                                "select id,head_sha,status,error from runs where branch in (?,?)",
                                (branch, "refs/heads/" + branch),
                            ).fetchone()
                            if row and row[2] not in ("pending", "running"):
                                break
                            time.sleep(0.1)

                        if not row or row[2] != "completed":
                            self.fail(f"{name} run incomplete: {row}")
                        self.assertEqual(row[1], head)
                        steps = dict(db.execute("select step_name,status from step_results where run_id=?", (row[0],)))
                        for step in ("intent", "rebase", "review", "test", "document", "lint"):
                            self.assertEqual(steps[step], "completed")
                        for step in ("push", "pr", "ci"):
                            self.assertEqual(steps[step], "skipped")
                    self.assertCountEqual(policy_log.read_text().splitlines(), [f"{remote} test", f"{remote} lint"])
                    if index:
                        samples[name].append(elapsed)
            for name, remote, checkout, settings, home, binary in hooks:
                events = (root / (name + ".events")).read_text().splitlines()
                self.assertGreaterEqual(len(events), 6)
                expected = "absent 1 absent" if name == "isolated" else f"1 absent {root / 'pstack-nm-trial'}"
                if name == "isolated":
                    self.assertTrue((root / "login-read").is_file())
                self.assertEqual(set(events), {expected})
                if name == "isolated":
                    gate = Path(run("git", "remote", "get-url", remote, cwd=checkout))
                    retained = [gate / "hooks" / hook for hook in ("pre-receive", "post-receive")]
                    identities = [hook.stat() for hook in retained]
                    run("git", "remote", "remove", remote, cwd=checkout)
                    self.assertNotIn(remote, run("git", "remote", cwd=checkout).splitlines())
                    self.assertIn("running", run(binary, "daemon", "status", cwd=checkout, settings=settings))
                    for hook, identity in zip(retained, identities):
                        self.assertTrue(os.path.samestat(hook.stat(), identity))
                        self.assertTrue(os.access(hook, os.X_OK))
                    empty = root / "empty" / home.name
                    empty.mkdir(parents=True, mode=0o700)
                    control = settings | {"PSTACK_GATEKEEPER_HOME": str(empty)}
                    for folder in (checkout, root):
                        self.assertEqual(json.loads(run(launcher, "check-removal", cwd=folder, settings=control))["status"], "empty")
                        removal_held(folder, settings)
                    stop(binary, home, settings, checkout)
                    removal_held(checkout, settings)
                    database = home / "state.sqlite"
                    files = [checkout / ".git/config", gate / "config", gate / "config.worktree", *retained]
                    before = [path.read_bytes() for path in files]
                    saved = database.rename(home / "saved.sqlite")
                    try:
                        run(binary, "init", "--skip-user-skill", cwd=checkout, settings=settings,
                            expect="repository already occupied")
                        self.assertFalse(database.exists())
                        self.assertEqual([path.read_bytes() for path in files], before)
                        for hook, identity in zip(retained, identities):
                            self.assertTrue(os.path.samestat(hook.stat(), identity))
                    finally:
                        saved.rename(database)

                    def registration():
                        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
                            return db.execute("SELECT * FROM repos WHERE id = ?", (gate.stem,)).fetchall()

                    registered = registration()
                    self.assertEqual(len(registered), 1)
                    saved_gate = gate.rename(home / "saved.git")
                    try:
                        run(binary, "init", "--skip-user-skill", cwd=checkout, settings=settings,
                            expect="registration already occupied")
                        self.assertFalse(os.path.lexists(gate))
                        self.assertEqual((checkout / ".git/config").read_bytes(), before[0])
                        self.assertTrue(registration() == registered, "Trial registration changed")
                    finally:
                        saved_gate.rename(gate)
            self.assertEqual(sentinel.read_bytes(), b"operator edit")
            print(samples)
            old, new = map(statistics.median, samples.values())
            limit = max(old * 1.2, old + 100)
            print(head, "medians", old, new, "limit", limit)
            self.assertLessEqual(new, limit)
