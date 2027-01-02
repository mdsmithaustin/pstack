"""Lifecycle tests with a local staging fixture. No pipeline, network, or system service."""
from contextlib import closing, contextmanager
import hashlib
from itertools import product
import json
import os
from pathlib import Path
import runpy
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "skills/poteto-mode/scripts/no-mistakes.py"


@unittest.skipUnless(os.name == "posix", "Local registration uses the POSIX daemon lock")
class ManagedGate(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.repo = self.root / "test project"
        self.repo.mkdir()
        self.state = self.root / "s"
        self.env = {k: v for k, v in os.environ.items() if k not in ("PSTACK_GATEKEEPER_GATE", "PSTACK_GATEKEEPER_HOME")
                    and not k.startswith(("GIT_", "NM_", "NO_MISTAKES", "SANDBOX_"))}
        self.env.update(HOME=str(self.root), XDG_STATE_HOME=str(self.state), XDG_CACHE_HOME=str(self.root / "cache"),
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="")
        self.git("init", "-qb", "main")
        self.git("-c", "user.name=test", "-c", "user.email=fixture", "commit", "--allow-empty", "-qm", "base")
        self.git("remote", "add", "origin", str(self.root / "target.git"))
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        self.config = self.repo / ".git/config"
        self.wrapper = self.root / SCRIPT.name
        shutil.copy(SCRIPT, self.wrapper)
        shutil.copytree(SCRIPT.with_suffix(""), self.wrapper.with_suffix(""))
        self.install()

    def git(self, *cmd):
        return subprocess.check_output(["git", *cmd], cwd=self.repo, env=self.env, text=True).strip()

    def install(self):
        with patch.dict(os.environ, self.env):
            binary = runpy.run_path(str(self.wrapper))["release"]()[0] / "no-mistakes"
        binary.parent.mkdir(parents=True)
        binary.with_name("LICENSE").write_text("fixture")
        # The stand-in answers for its own two tables. Gatekeeper's Go tests cover the real custody rules.
        binary.write_text("#!" + sys.executable + "\n" + """import hashlib, json, os, pathlib, sqlite3, subprocess, sys
if sys.argv[1] == 'pstack-check':
    sys.exit(0)
if sys.argv[1] == 'pstack-custody':
    home = pathlib.Path(sys.argv[2])
    with (home/'custody.log').open('a') as log:
        log.write(sys.argv[0] + chr(10))
    db = sqlite3.connect((home/'state.sqlite').as_uri() + '?mode=ro', uri=True)
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='later'").fetchone():
        sys.exit('unrecognized gate database: a later version added it')
    repo, main, origin = db.execute('SELECT id, working_path, upstream_url FROM repos').fetchone()
    held = db.execute("SELECT id, branch FROM runs WHERE status='running'").fetchone()
    print(json.dumps(dict(schema=1, repository=repo, main=main, origin_sha256=hashlib.sha256(origin.encode()).hexdigest(),
                          held='run %s on "%s"' % held if held else '')))
    sys.exit(0)
assert sys.argv[1] == 'pstack-stage'
home = pathlib.Path(os.environ['NM_HOME'])
main = os.getcwd()
repo = hashlib.sha256(main.encode()).hexdigest()[:12]
bare = home/'repos'/(repo+'.git')
subprocess.run(['git','init','-q','--bare',bare],check=True)
for key,value in [('receive.advertisePushOptions','true'),('core.hooksPath',str(bare/'hooks'))]:
    subprocess.run(['git','--git-dir',bare,'config',key,value],check=True)
(bare/'hooks').mkdir(exist_ok=True)
for name in ('hooks/pre-receive','hooks/post-receive'):
    (bare/name).touch(mode=0o700)
db = sqlite3.connect(home/'state.sqlite')
db.execute('CREATE TABLE repos(id,working_path,upstream_url)')
db.execute('CREATE TABLE runs(id,branch,status,push_active,custody_returned_at,submitted_head_sha,head_sha,last_pushed_sha,terminal_head_verified_at)')
origin = subprocess.check_output(['git','remote','get-url','origin'],text=True).strip()
subprocess.run(['git','--git-dir',bare,'remote','add','origin',origin],check=True)
db.execute('INSERT INTO repos VALUES (?,?,?)',(repo,main,origin))
db.commit()
""")
        binary.chmod(0o700)
        self.binary = binary

    def call(self, *args, code=0):
        p = subprocess.run([sys.executable, "-IB", self.wrapper, *args], cwd=self.repo, env=self.env,
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, code, (p.stdout, p.stderr))
        return json.loads(p.stdout)

    def change(self, action):
        preview = self.call(action)
        self.assertEqual(preview["status"], "preview")
        return self.call(action, "--accept", preview["digest"])

    def owner(self):
        return Path(self.git("remote", "get-url", "no-mistakes")).parents[1]

    def next_build(self):
        path = self.wrapper.with_suffix("") / "gatekeeper.json"
        release = json.loads(path.read_bytes())
        release["patch"]["sha256"] = os.urandom(32).hex()
        for pin in release["targets"].values():
            pin["key"] = os.urandom(12).hex()
        path.write_text(json.dumps(release))
        self.install()

    def test_upgrade_rollback_and_deactivate_across_linked_worktrees(self):
        before = self.config.read_bytes()
        self.assertEqual(self.call("activate")["status"], "preview")
        self.assertFalse(self.state.exists())
        self.assertEqual(before, self.config.read_bytes())
        first = self.change("activate")
        owned = self.owner()
        client = runpy.run_path(str(self.wrapper))
        if client["target"]():
            self.assertEqual((owned / "THIRD-PARTY-NOTICES.txt").read_bytes(), client["notices"]())
        self.assertEqual(self.call("activate")["status"], "unchanged")
        self.assertEqual(self.call("upgrade")["status"], "unchanged")
        self.binary.unlink()
        linked = self.root / "linked"
        self.git("worktree", "add", "-qb", "feature", str(linked))
        self.repo = linked
        self.assertEqual(self.call("readiness")["generation"], first["generation"])
        self.next_build()
        self.change("upgrade")
        second = self.owner()
        self.assertNotEqual(owned, second)
        self.assertEqual(self.change("rollback")["generation"], first["generation"])
        self.assertEqual(self.owner(), owned)
        self.assertEqual(self.change("deactivate")["status"], "off")
        self.assertTrue(second.is_dir() and owned.is_dir())
        self.assertEqual(before, self.config.read_bytes())

    def test_offer_tracks_patched_build_and_honors_decline(self):
        first = self.change("activate")
        self.assertIsNone(self.call("readiness")["offer"])
        self.next_build()
        changed = self.call("readiness")
        self.assertEqual(changed["offer"], "upgrade")
        self.assertEqual(changed["generation"], first["generation"])
        self.git("config", "--local", "pstack.noMistakesOffer", "false")
        self.next_build()
        self.assertIsNone(self.call("readiness")["offer"])
        self.assertEqual(self.call("upgrade")["status"], "preview")

    def test_origin_and_tracking_upstream_across_the_managed_lifecycle(self):
        origin = "https://github.com/mdsmithaustin/pstack.git"
        upstream = "https://github.com/cursor/plugins.git"
        self.git("remote", "set-url", "origin", origin)
        self.git("remote", "add", "upstream", upstream)
        self.git("remote", "add", "mirror", "https://example.invalid/mirror.git")
        before = self.config.read_bytes()
        target = {"push": origin, "pr": origin}
        self.assertEqual(self.call("readiness")["offer"], "activate")
        for action in ("activate", "upgrade"):
            if action == "upgrade":
                self.next_build()
                self.assertEqual(self.call("readiness")["offer"], "upgrade")
            preview = self.call(action)
            self.assertEqual(preview["publication"], target)
            self.assertEqual(preview["branch"], "main")
            self.call(action, "--accept", preview["digest"])
            info = self.call("readiness")
            self.assertEqual(info["publication"], target)
            self.assertEqual(self.git("--git-dir", info["gate"], "remote", "get-url", "--push", "origin"), origin)
            with closing(sqlite3.connect(self.owner() / "state.sqlite")) as db:
                self.assertEqual(db.execute("SELECT upstream_url FROM repos").fetchall(), [(origin,)])
            plan = self.call("plan", "--endpoint", "pr", "--harness", "codex", "--builder", "feature",
                             "--parent", "test@high")
            self.assertEqual(plan["publication"], target)
            self.assertEqual(self.git("remote", "get-url", "upstream"), upstream)
        self.change("rollback")
        self.change("deactivate")
        self.assertEqual(before, self.config.read_bytes())

    def test_split_or_changed_origin_with_tracking_remote_never_switches(self):
        self.git("remote", "add", "upstream", "https://example.invalid/parent.git")
        preview = self.call("activate")
        self.git("remote", "set-url", "--push", "origin", "https://example.invalid/push.git")
        self.call("activate", "--accept", preview["digest"], code=2)
        self.assertIsNone(self.call("readiness")["offer"])
        self.git("config", "--unset", "remote.origin.pushurl")
        self.git("remote", "set-url", "origin", "https://example.invalid/changed.git")
        self.call("activate", "--accept", preview["digest"], code=2)
        self.assertNotIn("no-mistakes", self.git("remote").splitlines())
        self.assertFalse(self.state.exists())

    def test_conflicting_main_worktree_push_url_blocks_linked_activation(self):
        self.git("config", "extensions.worktreeConfig", "true")
        linked = self.root / "linked"
        self.git("worktree", "add", "-qb", "feature", str(linked))
        self.git("config", "--worktree", "remote.origin.pushurl", "https://example.invalid/other.git")
        self.repo = linked
        self.assertEqual(self.git("remote", "get-url", "--push", "origin"), str(self.root / "target.git"))
        self.assertIsNone(self.call("readiness")["offer"])
        self.call("activate", code=2)
        self.assertFalse(self.state.exists())

    def test_preserve_foreign_remote_and_global_home(self):
        upstream = self.root / ".no-mistakes/repos/stock.git"
        self.git("init", "--bare", "-q", str(upstream))
        for name in ("pre-receive", "post-receive"):
            (upstream / "hooks" / name).touch(mode=0o700)
        self.git("remote", "add", "no-mistakes", str(upstream))
        self.assertEqual(self.call("readiness")["status"], "upstream")
        before = self.config.read_bytes()
        for op in ("activate", "upgrade", "rollback", "deactivate"):
            self.call(op, code=2)
        self.assertFalse(self.state.exists())
        self.assertEqual(before, self.config.read_bytes())

    def test_transition_waits_for_operator_retirement_then_activates_in_place(self):
        gate = self.root / ".no-mistakes/repos/original.git"
        self.git("init", "--bare", "-q", str(gate))
        for name in ("pre-receive", "post-receive"):
            (gate / "hooks" / name).touch(mode=0o700)
        self.git("remote", "add", "no-mistakes", str(gate))
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        (bin_dir / "no-mistakes").touch(mode=0o700)
        self.env["PATH"] = str(bin_dir) + os.pathsep + self.env["PATH"]
        main = self.repo
        self.git("worktree", "add", "-qb", "feature", str(self.root / "linked"))
        self.repo = self.root / "linked"
        self.assertEqual(self.call("readiness")["offer"], "transition")
        self.call("activate", code=2)
        self.assertEqual(self.git("remote", "get-url", "no-mistakes"), str(gate))
        # Simulate completed operator retirement in the fixture.
        self.git("remote", "remove", "no-mistakes")
        self.assertEqual(self.call("readiness")["offer"], "activate")
        result = self.change("activate")
        self.assertEqual(result["status"], "managed")
        self.repo = main
        current = self.call("readiness")
        self.assertEqual(current["generation"], result["generation"])
        self.assertIsNone(current["offer"])
        self.assertTrue(gate.is_dir())

    def test_stale_confirmation_and_git_lock_preserved(self):
        digest = self.call("activate")["digest"]
        self.git("config", "test.keep", "mine")
        self.call("activate", "--accept", digest, code=2)
        before = self.config.read_bytes()
        lock = self.config.with_suffix(".lock")
        lock.write_text("other")
        self.call("activate", "--accept", self.call("activate")["digest"], code=2)
        self.assertEqual(lock.read_text(), "other")
        self.assertFalse(list(self.state.rglob("pstack-nm")))
        self.assertEqual(self.config.read_bytes(), before)

    def test_managed_plan_uses_active_pin_and_held_custody_blocks_switch(self):
        self.change("activate")
        self.env["NM_HOME"] = str(self.root / ".no-mistakes")
        args = ("plan", "--endpoint", "pr", "--harness", "codex", "--builder", "feature", "--parent", "test@high")
        plan = self.call(*args)
        self.assertNotIn("arguments", plan)
        accepted = self.call(*args, "--accept", plan["digest"])
        self.assertEqual(accepted["environment"], {"NM_HOME": str(self.owner())})
        self.assertIn("--pstack-profiles", accepted["arguments"])
        self.assertNotIn("--reviewer", accepted["arguments"])
        self.call(*args, "--reviewer", "codex/test@low", code=2)
        before = self.config.read_bytes()
        import fcntl
        with (self.owner() / "daemon.lock").open() as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.call("rollback", code=2)
        db = sqlite3.connect(self.owner() / "state.sqlite")
        self.addCleanup(db.close)
        db.execute("INSERT INTO runs VALUES (1,'topic','running',0,NULL,'start','edit',NULL,NULL)")
        db.commit()
        self.assertIn('Resolve custody for run 1 on "topic"', self.call("deactivate", code=2)["reason"])
        self.assertEqual(before, self.config.read_bytes())

    def test_switch_stops_when_the_engine_cannot_answer(self):
        """Matt: "Gatekeeper owns its schema/migration compatibility check and pstack no longer keeps the
        reviewed-layout list in managed.py." An unknown answer must never read as an idle gate."""
        self.change("activate")
        preview = self.call("rollback")
        before = self.config.read_bytes()
        db = sqlite3.connect(self.owner() / "state.sqlite")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE later(id)")
        db.commit()
        result = self.call("rollback", "--accept", preview["digest"], code=2)
        self.assertIn("a later version added it", result["reason"])
        db.execute("DROP TABLE later")
        for change, reason in (("UPDATE repos SET working_path='/other'", "does not match this checkout"),
                               ("UPDATE repos SET upstream_url='/other'", "does not match this checkout")):
            saved = db.execute("SELECT * FROM repos").fetchone()
            db.execute(change)
            db.commit()
            self.assertIn(reason, self.call("rollback", code=2)["reason"])
            db.execute("UPDATE repos SET id=?, working_path=?, upstream_url=?", saved)
            db.commit()
        idle = dict(schema=1, held="", repository=Path(self.git("remote", "get-url", "no-mistakes")).stem,
                    main=str(self.repo), origin_sha256=hashlib.sha256(str(self.root / "target.git").encode()).hexdigest())
        with self.engine_reports(json.dumps(idle)):
            self.assertEqual(self.call("rollback")["status"], "preview")
        conflicts = dict(schema=2, held="run 7", repository="other", main="/other", origin_sha256="0" * 64)
        reports = ["", "[]", json.dumps({k: v for k, v in idle.items() if k != "held"})]
        reports += [json.dumps(idle | change) for change in (
            dict(schema=2), dict(schema=True), dict(held=None), dict(repository="other"))]
        reports += [f'{{{json.dumps(name)}: {json.dumps(value)}, {json.dumps(idle)[1:]}' for name, value in conflicts.items()]
        for report in reports:
            with self.subTest(report=report), self.engine_reports(report):
                self.assertEqual(self.call("rollback", code=2)["route"], "hold")
        self.assertEqual(self.config.read_bytes(), before)
        self.assertEqual(self.change("rollback")["status"], "off")

    @contextmanager
    def engine_reports(self, text):
        """Replace the registered engine's custody answer and keep its receipt valid."""
        engine, record = self.owner() / "no-mistakes", self.owner().parent / "manifest.json"
        saved = engine.read_bytes(), record.read_bytes()
        engine.write_text(f"#!{sys.executable}\nprint({text!r})\n")
        manifest = json.loads(saved[1])
        manifest["files"]["no-mistakes"] = hashlib.sha256(engine.read_bytes()).hexdigest()
        record.write_text(json.dumps(manifest))
        try:
            yield
        finally:
            engine.write_bytes(saved[0])
            record.write_bytes(saved[1])

    def legacy(self, home):
        """Make a generation look like one staged before Gatekeeper 0.2.0."""
        record = home.parent / "manifest.json"
        manifest = json.loads(record.read_text())
        del manifest["custody"]
        engine = home / "no-mistakes"
        engine.write_text("#!/bin/sh\necho 'use the pstack wrapper to manage this gate' >&2\nexit 2\n")
        manifest["files"]["no-mistakes"] = hashlib.sha256(engine.read_bytes()).hexdigest()
        record.write_text(json.dumps(manifest))
        (home / "custody.log").unlink()

    def test_newer_engine_answers_for_an_earlier_gate(self):
        """Gates from 0.1.x have no custody command. They must still upgrade, roll back and deactivate."""
        self.change("activate")
        first = self.owner()
        self.legacy(first)
        self.next_build()
        self.change("upgrade")
        second = self.owner()
        self.assertEqual(set((first / "custody.log").read_text().split()), {str(self.binary)})
        (first / "custody.log").unlink()
        shutil.rmtree(self.root / "cache")
        self.change("rollback")
        self.assertEqual(self.owner(), first)
        self.assertEqual(set((first / "custody.log").read_text().split()), {str(second / "no-mistakes")})
        reason = self.call("deactivate", code=2)["reason"]
        self.assertIn("Prepare the pinned build", reason)
        self.install()
        self.assertEqual(self.change("deactivate")["status"], "off")

    def test_invalid_pinned_build_never_answers_for_an_earlier_gate(self):
        self.change("activate")
        home = self.owner()
        self.legacy(home)
        digest = self.call("deactivate")["digest"]
        (home / "custody.log").unlink()
        before = self.config.read_bytes()
        folder, saved = self.binary.parent, self.root / "saved"

        def link(path):
            path.rename(saved)
            path.symlink_to(saved)

        def restore(path):
            path.unlink()
            saved.rename(path)

        for name, spoil, repair in (
                ("linked executable", lambda: link(self.binary), lambda: restore(self.binary)),
                ("linked folder", lambda: link(folder), lambda: restore(folder)),
                ("not executable", lambda: self.binary.chmod(0o600), lambda: self.binary.chmod(0o700))):
            spoil()
            for args in ((), ("--accept", digest)):
                with self.subTest(name=name, args=args):
                    self.assertIn("Prepare the pinned build", self.call("deactivate", *args, code=2)["reason"])
                    self.assertFalse((home / "custody.log").exists())
                    self.assertEqual(self.config.read_bytes(), before)
            repair()
        self.assertEqual(self.call("deactivate", "--accept", digest)["status"], "off")

    def test_receipt_cannot_select_a_hook_as_the_custody_engine(self):
        self.change("activate")
        home, marker = self.owner(), self.root / "hook-ran"
        hook = Path(self.git("remote", "get-url", "no-mistakes")) / "hooks/pre-receive"
        hook.write_text(f"#!/bin/sh\ntouch '{marker}'\n")
        record = home.parent / "manifest.json"
        manifest = json.loads(record.read_text())
        name = str(hook.relative_to(home))
        manifest["files"][name] = hashlib.sha256(hook.read_bytes()).hexdigest()
        manifest["custody"] = name
        record.write_text(json.dumps(manifest))
        (home / "custody.log").unlink()
        self.assertEqual(self.call("deactivate")["status"], "preview")
        self.assertFalse(marker.exists())
        self.assertEqual(set((home / "custody.log").read_text().split()), {str(self.binary)})

    def test_branch_settings_in_the_gate_do_not_block_removal(self):
        self.change("activate")
        gate = self.git("remote", "get-url", "no-mistakes")
        self.git("--git-dir", gate, "config", "branch.topic.merge", "refs/heads/main")
        self.assertEqual(self.change("rollback")["status"], "off")

    def test_broken_registration_never_routes_to_host(self):
        self.change("activate")
        gate = Path(self.git("remote", "get-url", "no-mistakes"))
        (gate / "hooks/pre-receive").write_text("changed")
        self.assertEqual(self.call("readiness")["status"], "conflict")
        self.call("plan", "--endpoint", "pr", code=2)
        self.git("remote", "remove", "no-mistakes")
        self.assertEqual(self.call("readiness")["status"], "conflict")

    def test_failed_stage_preserves_prior_gate(self):
        self.change("activate")
        self.next_build()
        self.binary.write_text("#!/bin/sh\nexit 1\n")
        before = self.config.read_bytes()
        self.call("upgrade", "--accept", self.call("upgrade")["digest"], code=2)
        self.assertEqual(before, self.config.read_bytes())
        self.assertEqual(self.call("readiness")["status"], "managed")

    def test_short_id_collision_rejects_changed_binary_and_license(self):
        self.change("activate")
        original = self.config.read_bytes()
        for file in (self.binary, self.binary.with_name("LICENSE")):
            with self.subTest(file=file.name):
                data = file.read_bytes()
                file.write_bytes(data + b"changed")
                self.assertIn("different", self.call("upgrade", code=2)["reason"])
                self.assertEqual(self.config.read_bytes(), original)
                file.write_bytes(data)

    def test_upgrade_binds_license_and_requires_prepared_files(self):
        self.change("activate")
        original = self.config.read_bytes()
        self.next_build()
        preview = self.call("upgrade")
        self.binary.with_name("LICENSE").write_text("changed")
        self.assertIn("stale", self.call("upgrade", "--accept", preview["digest"], code=2)["reason"])
        self.binary.unlink()
        self.assertIn("Prepare", self.call("upgrade", code=2)["reason"])
        self.assertEqual(self.config.read_bytes(), original)

    def test_rollback_rejects_changed_previous_generation(self):
        self.change("activate")
        first = self.owner()
        self.next_build()
        self.change("upgrade")
        original = self.config.read_bytes()
        approval = self.call("rollback")["digest"]
        for path in (first / "no-mistakes", first / "config.yaml", *first.glob("repos/*/hooks/*-receive")):
            with self.subTest(path=path.name):
                data = path.read_bytes()
                path.write_bytes(data + b"changed")
                self.assertIn("changed", self.call("rollback", "--accept", approval, code=2)["reason"])
                self.assertEqual(self.config.read_bytes(), original)
                path.write_bytes(data)
        with closing(sqlite3.connect(first / "state.sqlite")) as db:
            db.execute("INSERT INTO runs VALUES (3,'other','running',0,NULL,NULL,'start',NULL,NULL)")
            db.commit()
            self.assertIn("custody", self.call("rollback", code=2)["reason"])
            db.execute("CREATE TABLE later(id)")
            db.commit()
            self.assertIn("a later version", self.call("rollback", code=2)["reason"])
        self.assertEqual(self.config.read_bytes(), original)

    def isolated_launcher(self):
        package = self.root / "package"
        engine = package / "libexec" / ("a" * 24)
        engine.mkdir(parents=True)
        (engine / "build.json").write_text('{"version":"fixture"}')
        shutil.copy(self.binary.with_name("LICENSE"), engine)
        binary = engine / "pstack-gatekeeper"
        binary.write_text(self.binary.read_text().replace("NM_HOME", "PSTACK_GATEKEEPER_HOME").replace(
            "if sys.argv[1] == 'pstack-check':",
            """import shlex
command = shlex.quote(sys.argv[0])
if command == sys.argv[0]:
    command = "'" + command + "'"
def hook(name):
    return (name + " PSTACK_GATEKEEPER_BIN=" + command).encode()
if sys.argv[1] == 'pstack-hook-scripts':
    assert pathlib.Path(sys.argv[0]).parents[1].name == 'libexec'
    sys.stdout.buffer.write(hook('pre-receive') + b'\\0' + hook('post-receive'))
    sys.exit(0)
if sys.argv[1] == 'pstack-policy':
    print('{"tree_errors":[],"requirements":[]}')
    sys.exit(0)
if sys.argv[1] == 'pstack-check':""") + """
for name in ('pre-receive', 'post-receive'):
    (bare / 'hooks' / name).write_bytes(hook(name))
""")
        binary.chmod(0o700)
        pack = runpy.run_path(str(Path(__file__).parent / "integrations/gatekeeper/package-gatekeeper.py"))["package"]
        with patch.dict(pack.__globals__, SCRIPTS=self.wrapper.parent):
            pack(package, engine, runpy.run_path(str(self.wrapper))["REV"], "0" * 64,
                 (os.uname().sysname, os.uname().machine))
        return package / "bin/pstack-gatekeeper"

    def test_only_local_pilots_can_switch(self):
        self.git("remote", "set-url", "origin", "https://example.invalid/project")
        self.change("activate")
        original = self.config.read_bytes()
        self.wrapper = self.isolated_launcher()
        self.assertIn("absolute local pilot origin", self.call("upgrade", code=2)["reason"])
        self.assertEqual(self.config.read_bytes(), original)
        self.assertFalse((self.state / "pstack/gatekeeper").exists())

    def test_pilot_switch_interruption_and_rollback_routes(self):
        self.change("activate")
        pilot = self.wrapper
        gate = self.git("remote", "get-url", "no-mistakes")
        linked = self.root / "linked"
        self.git("worktree", "add", "-qb", "topic", linked)
        self.git("config", "extensions.worktreeConfig", "true")
        self.wrapper = self.isolated_launcher()
        original = self.config.read_bytes()

        def interrupt(action, point):
            approval = self.call(action)["digest"]
            script = """
import os, pathlib, runpy, sys
point = sys.argv.pop(1)
sys.argv.pop(0)
replace = os.replace
touch = pathlib.Path.touch
fsync = os.fsync
def sync(fd):
    fsync(fd)
    lock = pathlib.Path(".git/config.lock")
    if point == "competing" and lock.exists() and os.path.samestat(os.fstat(fd), lock.stat()):
        lock.unlink()
        lock.write_bytes(b"another writer")
os.fsync = sync
def mark(path, *args, **kwargs):
    if path.name == "registered" and point == "marker":
        sys.exit(86)
    touch(path, *args, **kwargs)
def swap(src, dst):
    if point == "before":
        sys.exit(86)
    replace(src, dst)
    os._exit(86)
pathlib.Path.touch = mark
os.replace = swap
runpy.run_path(sys.argv[0], run_name="__main__")
"""
            result = subprocess.run([sys.executable, "-IB", "-c", script, point, self.wrapper, action,
                                     "--accept", approval], cwd=self.repo, env=self.env, capture_output=True)
            if point == "competing":
                self.assertEqual(result.returncode, 2, (result.stdout, result.stderr))
                lock = self.config.with_name("config.lock")
                self.assertEqual(lock.read_bytes(), b"another writer")
                lock.unlink()
            else:
                self.assertEqual(result.returncode, 86, (result.stdout, result.stderr))

        for point in ("marker", "before", "competing"):
            interrupt("upgrade", point)
            self.assertEqual(self.config.read_bytes(), original)
        interrupt("upgrade", "after")
        isolated = self.config.read_bytes()
        guidance = self.call("recover")["next"]
        self.assertIn("rollback", guidance)
        self.assertNotIn("deactivate", guidance)
        marker = Path(self.git("remote", "get-url", "pstack-gatekeeper")).parents[2] / "registered"
        marker.rename(marker.with_name("saved"))
        self.call("rollback", code=2)
        self.assertEqual(self.config.read_bytes(), isolated)
        marker.with_name("saved").rename(marker)
        approval = self.call("rollback")["digest"]
        key = "url.other.pushInsteadOf"
        self.git("-C", linked, "config", "--worktree", key, gate)
        for args in ((), ("--accept", approval)):
            self.assertIn("rewrite", self.call("rollback", *args, code=2)["reason"])
            self.assertEqual(self.config.read_bytes(), isolated)
        self.git("-C", linked, "config", "--worktree", "--unset", key)
        interrupt("rollback", "competing")
        interrupt("rollback", "before")
        self.assertEqual(self.config.read_bytes(), isolated)
        interrupt("rollback", "after")
        self.assertEqual(self.config.read_bytes(), original)
        self.wrapper = pilot
        self.assertEqual(self.call("readiness")["gate"], gate)

    def test_pilot_switch_refuses_lossy_git_edits(self):
        self.change("activate")
        self.wrapper = self.isolated_launcher()
        for action, remote in (("upgrade", "no-mistakes"), ("rollback", "pstack-gatekeeper")):
            gate = self.git("remote", "get-url", remote).encode()
            original = self.config.read_bytes()
            annotated = original.replace(gate, gate + b" # keep this registration comment")
            self.config.write_bytes(annotated)
            self.assertEqual(self.git("remote", "get-url", remote).encode(), gate)
            self.assertIn("restore the exact configuration", self.call(action, code=2)["reason"])
            self.assertEqual(self.config.read_bytes(), annotated)
            self.config.write_bytes(original)
            self.change(action)

    def test_pilot_switch_rechecks_linked_routes_before_replacement(self):
        self.change("activate")
        linked = self.root / "linked"
        self.git("worktree", "add", "-qb", "topic", linked)
        self.git("config", "extensions.worktreeConfig", "true")
        self.wrapper = self.isolated_launcher()
        original = self.config.read_bytes()
        script = """
import os, pathlib, runpy, subprocess, sys
linked, key, url = sys.argv[1:4]
del sys.argv[:4]
fsync = os.fsync
def sync(fd):
    fsync(fd)
    lock = pathlib.Path(".git/config.lock")
    if lock.exists() and os.path.samestat(os.fstat(fd), lock.stat()):
        subprocess.run(["git", "-C", linked, "config", "--worktree", key, url], check=True)
os.fsync = sync
runpy.run_path(sys.argv[0], run_name="__main__")
"""
        for action in ("upgrade", "rollback"):
            plan = self.call(action)
            before = self.config.read_bytes()
            for key in ("url.other.pushInsteadOf", "url.other.insteadOf"):
                with self.subTest(action=action, key=key):
                    result = subprocess.run([sys.executable, "-IB", "-c", script, linked, key, plan["target_gate"],
                                             self.wrapper, action, "--accept", plan["digest"]],
                                            cwd=self.repo, env=self.env, capture_output=True)
                    self.assertEqual(result.returncode, 2, (result.stdout, result.stderr))
                    self.assertIn("rewrite", json.loads(result.stdout)["reason"])
                    self.assertEqual(self.config.read_bytes(), before)
                    self.assertEqual(self.git("-C", linked, "config", "--worktree", key), plan["target_gate"])
                    self.assertIn("rewrite", self.call(action, code=2)["reason"])
                    self.git("-C", linked, "config", "--worktree", "--unset", key)
            terminate = """
import os, runpy, signal, sys
point = sys.argv.pop(1)
sys.argv.pop(0)
replace = os.replace
def swap(src, dst):
    if point == "after":
        replace(src, dst)
    os.kill(os.getpid(), signal.SIGTERM)
os.replace = swap
runpy.run_path(sys.argv[0], run_name="__main__")
"""
            for point in ("before", "after"):
                result = subprocess.run([sys.executable, "-IB", "-c", terminate, point, self.wrapper, action,
                                         "--accept", plan["digest"]], cwd=self.repo, env=self.env, capture_output=True)
                self.assertEqual(result.returncode, 2, (result.stdout, result.stderr))
                self.assertFalse(self.config.with_name("config.lock").exists())
                if point == "before":
                    self.assertEqual(self.config.read_bytes(), before)
                    plan = self.call(action)
                else:
                    remote = plan["target_remote"].split(".")[1]
                    self.assertEqual(self.git("remote", "get-url", remote), plan["target_gate"])
        self.assertEqual(self.config.read_bytes(), original)

    def test_pilot_switch_rechecks_generations_before_replacement(self):
        self.change("activate")
        self.wrapper = self.isolated_launcher()
        original = self.config.read_bytes()
        script = """
import os, pathlib, runpy, subprocess, sys
gate = pathlib.Path(sys.argv[1])
change = sys.argv[2]
del sys.argv[:3]
fsync = os.fsync
def sync(fd):
    fsync(fd)
    lock = pathlib.Path(".git/config.lock")
    if lock.exists() and os.path.samestat(os.fstat(fd), lock.stat()):
        if change == "pushurl":
            subprocess.run(["git", "-C", gate, "config", "remote.origin.pushurl", "/other.git"], check=True)
        else:
            path = gate.parents[2] / "manifest.json" if change == "receipt" else gate / "hooks" / change
            path.write_bytes(path.read_bytes() + b" ")
os.fsync = sync
runpy.run_path(sys.argv[0], run_name="__main__")
"""
        for action in ("upgrade", "rollback"):
            before = self.config.read_bytes()
            for side, change, reason in (
                ("target", "pushurl", "push destination"),
                ("target", "pre-receive", "installed files changed"),
                ("target", "post-receive", "installed files changed"),
                ("target", "receipt", "Target receipt changed"),
                ("current", "receipt", "Gate registration changed"),
            ):
                with self.subTest(action=action, side=side, change=change):
                    plan = self.call(action)
                    gate = Path(plan[side + "_gate"])
                    path = gate / "config" if change == "pushurl" else gate / "hooks" / change
                    if change == "receipt":
                        path = gate.parents[2] / "manifest.json"
                    saved = path.read_bytes() if path.exists() else None
                    result = subprocess.run([sys.executable, "-IB", "-c", script, gate, change, self.wrapper,
                                             action, "--accept", plan["digest"]], cwd=self.repo, env=self.env,
                                            capture_output=True)
                    self.assertEqual(result.returncode, 2, (result.stdout, result.stderr))
                    self.assertIn(reason, json.loads(result.stdout)["reason"])
                    self.assertEqual(self.config.read_bytes(), before)
                    if change == "pushurl":
                        self.assertEqual(self.git("-C", gate, "config", "remote.origin.pushurl"), "/other.git")
                    else:
                        self.assertTrue(path.read_bytes().endswith(b" "))
                    if saved is not None:
                        path.write_bytes(saved)
            self.change(action)
        self.assertEqual(self.config.read_bytes(), original)

    def test_upgrade_refuses_staged_file_and_default_branch_changes(self):
        self.change("activate")
        pilot = self.wrapper
        original = self.config.read_bytes()
        gate = self.git("remote", "get-url", "no-mistakes")
        self.git("update-ref", "refs/remotes/origin/trunk", "HEAD")
        launcher = self.isolated_launcher()
        self.wrapper = launcher
        plan = self.call("upgrade")
        script = """
import os, pathlib, runpy, subprocess, sys
change = sys.argv.pop(1)
sys.argv.pop(0)
run = subprocess.run
fsync = os.fsync
def stage(args, **kwargs):
    result = run(args, **kwargs)
    if args[1] == "pstack-stage" and change != "branch":
        path = pathlib.Path(args[0]).with_name(change)
        path.write_bytes(path.read_bytes() + b" ")
    return result
def sync(fd):
    fsync(fd)
    lock = pathlib.Path(".git/config.lock")
    if change == "branch" and lock.exists() and os.path.samestat(os.fstat(fd), lock.stat()):
        run(["git", "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/trunk"], check=True)
subprocess.run = stage
os.fsync = sync
runpy.run_path(sys.argv[0], run_name="__main__")
"""
        for change in ("pstack-gatekeeper", "LICENSE", "config.yaml", "build", "branch"):
            with self.subTest(change=change):
                result = subprocess.run([sys.executable, "-IB", "-c", script, change, launcher,
                                         "upgrade", "--accept", plan["digest"]], cwd=self.repo, env=self.env,
                                        capture_output=True)
                self.assertEqual(result.returncode, 2, (result.stdout, result.stderr))
                reason = json.loads(result.stdout)["reason"]
                if change == "branch":
                    self.assertIn("origin/HEAD branch changed", reason)
                    self.assertEqual(self.git("symbolic-ref", "refs/remotes/origin/HEAD"), "refs/remotes/origin/trunk")
                else:
                    self.assertIn("Staged file differs from the approved preview: " + change, reason)
                self.assertEqual(self.config.read_bytes(), original)
                self.assertFalse(Path(plan["target_gate"]).parents[2].exists())
                self.wrapper = pilot
                self.assertEqual(self.call("readiness")["gate"], gate)
        self.wrapper = launcher
        self.assertEqual(self.call("upgrade")["branch"], "trunk")
        self.change("upgrade")
        self.change("rollback")
        self.assertEqual(self.config.read_bytes(), original)

    def test_upgrade_rejects_changed_hooks_before_receipt(self):
        self.change("activate")
        pilot = self.owner()
        original = self.config.read_bytes()
        history = (pilot / "state.sqlite").read_bytes()
        launcher = self.isolated_launcher()
        script = """
import pathlib, runpy, subprocess, sys
hook = pathlib.Path(sys.argv.pop(1))
sys.argv.pop(0)
run = subprocess.run
def stage(args, **kwargs):
    result = run(args, **kwargs)
    if args[1] == "pstack-stage":
        hook.write_bytes(hook.read_bytes() + b"changed")
    return result
subprocess.run = stage
runpy.run_path(sys.argv[0], run_name="__main__")
"""
        self.wrapper = launcher
        plan = self.call("upgrade")
        target = Path(plan["target_gate"])
        for name in ("pre-receive", "post-receive"):
            with self.subTest(hook=name):
                hook = target / "hooks" / name
                result = subprocess.run([sys.executable, "-IB", "-c", script, hook, launcher,
                                         "upgrade", "--accept", plan["digest"]], cwd=self.repo, env=self.env,
                                        capture_output=True)
                self.assertEqual(result.returncode, 2, (result.stdout, result.stderr))
                reason = json.loads(result.stdout)["reason"]
                self.assertIn("Staged file differs from the approved preview", reason)
                self.assertIn("hooks/" + name, reason)
                self.assertFalse(target.parents[2].exists())
                self.assertEqual(self.config.read_bytes(), original)
                self.assertEqual(self.owner(), pilot)
                self.assertEqual((pilot / "state.sqlite").read_bytes(), history)
        self.change("upgrade")
        self.change("rollback")
        self.assertEqual(self.config.read_bytes(), original)
        self.assertEqual((pilot / "state.sqlite").read_bytes(), history)

    def test_upgrade_quotes_package_and_staged_hook_paths(self):
        self.env["XDG_STATE_HOME"] = str(self.root / "s' x")
        self.change("activate")
        original = self.config.read_bytes()
        launcher = self.isolated_launcher()
        package = launcher.parents[1].rename(self.root / "operator's package")
        self.wrapper = package / "bin" / launcher.name
        self.change("upgrade")
        gate = Path(self.git("remote", "get-url", "pstack-gatekeeper"))
        for name in ("pre-receive", "post-receive"):
            script = (gate / "hooks" / name).read_text()
            command = script.split(" PSTACK_GATEKEEPER_BIN=", 1)[1]
            quoted = subprocess.check_output(["sh", "-c", "printf %s " + command], env=self.env, text=True)
            self.assertEqual(quoted, str(gate.parents[1] / "pstack-gatekeeper"))
        self.change("rollback")
        self.assertEqual(self.config.read_bytes(), original)

    def test_matching_pilot_needs_no_cached_default(self):
        self.change("activate")
        self.git("symbolic-ref", "--delete", "refs/remotes/origin/HEAD")
        previous = self.config.read_bytes()
        self.assertEqual(self.call("upgrade")["status"], "unchanged")
        self.next_build()
        self.assertIn("origin/HEAD", self.call("upgrade", code=2)["reason"])
        self.assertEqual(previous, self.config.read_bytes())

    def test_transition_refuses_remote_selectors_across_worktrees(self):
        self.change("activate")
        linked = self.root / "linked"
        self.git("worktree", "add", "-qb", "topic", linked)
        self.git("config", "extensions.worktreeConfig", "true")
        self.wrapper = self.isolated_launcher()
        for action, source in (("upgrade", "no-mistakes"), ("rollback", "pstack-gatekeeper")):
            preview = self.call(action)
            keys = ("branch.main.remote", "branch.topic.pushRemote", "remote.pushDefault")
            scopes = ("--local", "--worktree")
            remotes = ("no-mistakes", "pstack-gatekeeper")
            routing = self.git("-C", linked, "remote", "-v")
            self.assertIn(source, self.git("-C", linked, "remote").splitlines())
            for key, scope, selected in product(keys, scopes, remotes):
                with self.subTest(action=action, key=key, scope=scope, selected=selected):
                    self.git("-C", linked, "config", scope, key, selected)
                    previous = self.config.read_bytes()
                    for args in ((), ("--accept", preview["digest"])):
                        self.assertIn(f"still selects {selected}", self.call(action, *args, code=2)["reason"])
                        self.assertEqual(previous, self.config.read_bytes())
                        self.assertEqual(selected, self.git("-C", linked, "config", key))
                        self.assertEqual(routing, self.git("-C", linked, "remote", "-v"))
                    self.git("-C", linked, "config", scope, "--unset", key)
            self.change(action)

    def test_transition_holds_both_worktree_locks_through_replacement(self):
        self.change("activate")
        linked = self.root / "linked"
        self.git("worktree", "add", "-qb", "topic", linked)
        self.git("config", "extensions.worktreeConfig", "true")
        self.wrapper = self.isolated_launcher()
        script = """
import os, runpy, subprocess, sys
linked = sys.argv.pop(1)
sys.argv.pop(0)
replace = os.replace
def switch(src, dst):
    for folder in (".", linked):
        result = subprocess.run(["git", "-C", folder, "config", "--worktree", "remote.pushDefault", "origin"],
                                capture_output=True, timeout=10)
        if result.returncode and b"config.worktree" in result.stderr:
            print("writer blocked", file=sys.stderr)
    replace(src, dst)
os.replace = switch
runpy.run_path(sys.argv[0], run_name="__main__")
"""
        for action in ("upgrade", "rollback"):
            approval = self.call(action)["digest"]
            lock = Path(self.git("-C", linked, "rev-parse", "--absolute-git-dir")) / "config.worktree.lock"
            lock.write_text("other writer")
            previous = self.config.read_bytes()
            self.assertIn("lock every Git worktree", self.call(action, "--accept", approval, code=2)["reason"])
            self.assertEqual(lock.read_text(), "other writer")
            self.assertEqual(self.config.read_bytes(), previous)
            lock.unlink()
            result = subprocess.run([sys.executable, "-IB", "-c", script, linked, self.wrapper, action,
                                     "--accept", approval], cwd=self.repo, env=self.env,
                                    text=True, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(result.stderr.count("writer blocked"), 2)
            for folder in (linked, self.repo):
                self.git("-C", folder, "config", "--worktree", "test.writable", "true")

    def test_switch_writer_exit_releases_only_its_worktree_locks(self):
        self.change("activate")
        linked = self.root / "linked"
        self.git("worktree", "add", "-qb", "topic", linked)
        self.git("config", "extensions.worktreeConfig", "true")
        self.wrapper = self.isolated_launcher()
        script = """
import os, runpy, subprocess, sys
mode = sys.argv.pop(1)
sys.argv.pop(0)
popen = subprocess.Popen
def launch(command, **kwargs):
    if mode == "failed" and kwargs.get("stdin") == subprocess.PIPE and command[0] == sys.executable:
        command = [sys.executable, "-IB", "-c", "raise SystemExit(1)"]
    return popen(command, **kwargs)
subprocess.Popen = launch
replace = os.replace
def swap(src, dst):
    replace(src, dst)
    with open("other.pid", "w") as pid:
        process = popen([sys.executable, "-IB", "-c", "import time; time.sleep(15)"],
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=False)
        print(process.pid, file=pid)
    os._exit(86)
os.replace = swap
runpy.run_path(sys.argv[0], run_name="__main__")
"""
        for action in ("upgrade", "rollback"):
            before = self.config.read_bytes()
            approval = self.call(action)["digest"]
            for mode in ("failed", "exit"):
                result = subprocess.run([sys.executable, "-IB", "-c", script, mode, self.wrapper, action,
                                         "--accept", approval], cwd=self.repo, env=self.env,
                                        text=True, capture_output=True, timeout=30)
                if mode == "failed":
                    self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                    self.assertIn("lock every Git worktree", json.loads(result.stdout)["reason"])
                    self.assertEqual(self.config.read_bytes(), before)
                else:
                    self.assertEqual(result.returncode, 86, result.stdout + result.stderr)
                    self.assertNotEqual(self.config.read_bytes(), before)
                    for folder in (self.repo, linked):
                        self.git("-C", folder, "config", "--worktree", "test.next", action)
                    os.kill(int((self.repo / "other.pid").read_text()), 0)
