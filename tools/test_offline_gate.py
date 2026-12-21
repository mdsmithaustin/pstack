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
from unittest.mock import patch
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
                result = subprocess.run([sys.executable, "-IB", WRAPPER.with_name("package-gatekeeper.py"),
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
        script = WRAPPER.with_name("package-gatekeeper.py")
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
        install = [sys.executable, "-IB", WRAPPER.with_name("package-gatekeeper.py"),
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
        activate = [sys.executable, "-IB", WRAPPER, "activate"]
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
