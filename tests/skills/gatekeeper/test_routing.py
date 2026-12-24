import hashlib
import os
import re
import runpy
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import unittest
from unittest.mock import patch

from tools import test_gate_readiness, test_managed_gate
from tools.integrations import inventory

ROOT = Path(__file__).resolve().parents[3]
MODE = ROOT / "skills/poteto-mode"


class Routing(unittest.TestCase):
    def setUp(self):
        self.fixture = test_gate_readiness.Readiness()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.fixture.env["XDG_STATE_HOME"] = str(self.fixture.home / "state")

    def test_launcher_selection(self):
        """G7-1 "Use the launcher for owner checks in every caller."
        G7-11 "Missing components must never trigger an automatic fallback to the other gate."
        G7-12 "Keep the new skill route opt-in until its launcher is available."
        """
        f = self.fixture
        f.install_launcher()
        config = f.repo / ".git/config"
        before = config.read_bytes()
        args = ("--launcher", str(f.launcher))
        result = f.call("readiness", *args)
        self.assertEqual(result["launcher"], str(f.launcher))
        self.assertEqual(result["worktrees"], [str(f.repo)])
        self.assertEqual(result["status"], "off")
        self.assertNotIn("launcher", f.call("readiness"))
        self.assertEqual(f.call("readiness", *args, "--brief-gated")["status"], "required")
        plan = f.call("plan", "--endpoint", "pr", *args, code=2)
        self.assertEqual(plan["route"], "hold")
        self.assertEqual(plan["launcher"], result["launcher"])
        self.assertEqual(plan["worktrees"], result["worktrees"])
        receipt = f.launcher.parents[1] / "receipt.json"
        receipt.write_text("{}")
        self.assertIn("receipt", f.call("readiness", *args, code=2)["reason"])
        f.launcher.unlink()
        self.assertIn("launcher", f.call("readiness", *args, code=2)["reason"])
        self.assertFalse(f.marker.exists())
        self.assertEqual(config.read_bytes(), before)

    def test_owner_and_competing_routes(self):
        """G7-7 "Route independent upstream installations only after verified identification."
        """
        f = self.fixture
        f.gate()
        self.assertEqual(f.call("readiness")["upstream_binary"], str(f.stock))
        other = f.home / "pstack-gatekeeper"
        f.stock.rename(other)
        f.stock.symlink_to(other)
        self.assertFalse(f.call("readiness")["upstream_cli"])
        self.assertEqual(f.call("plan", "--endpoint", "pr", "--reviewer", "codex/example@high", code=2)["route"], "hold")
        linked = f.home / "other"
        f.git("config", "extensions.worktreeConfig", "true")
        f.git("worktree", "add", "-qb", "other", str(linked))
        f.git("-C", str(linked), "config", "--worktree", "remote.pstack-gatekeeper.url", str(f.home / "trial"))
        self.assertEqual(f.call("readiness")["status"], "conflict")
        self.assertEqual(f.call("plan", "--endpoint", "pr", code=2)["route"], "hold")
        self.assertFalse(f.marker.exists())

    def test_upstream_plan_requires_the_confirmed_invocation_path(self):
        """G7-7 A different PATH selection must receive no help or inventory requests."""
        f = self.fixture
        f.gate()
        trusted = f.call("readiness")["upstream_binary"]
        other = f.home / "other"
        other.mkdir()
        shutil.copy2(f.stock, other)
        for endpoint in ("push", "pr"):
            args = ("plan", "--endpoint", endpoint, "--reviewer", "codex/example@high")
            for confirmation in ((), ("--upstream-binary", "no-mistakes")):
                self.assertIn("--upstream-binary", f.call(*args, *confirmation, code=2)["reason"])
            with patch.dict(f.env, PATH=str(other) + os.pathsep + f.env["PATH"]):
                for legacy in (False, True):
                    hold = f.call(*args, "--upstream-binary", trusted, legacy=legacy, code=2)
                    self.assertIn("--upstream-binary", hold["reason"])
                f.call(*args, "--upstream-binary", trusted, "--accept", "guess", code=2)
        self.assertFalse(f.marker.exists())

    def test_renamed_isolated_trial_cannot_become_upstream(self):
        """G7-11 An isolated trial stays protected even when only NM_HOME points to it."""
        f = self.fixture
        main, linked = f.repo, f.home / "linked"
        f.git("worktree", "add", "-qb", "linked", linked)
        home = f.gate("pstack-gatekeeper-trial").parent.parent
        alias = home.with_name(home.name.upper())
        if not alias.exists():
            alias.symlink_to(home, target_is_directory=True)
        f.install_launcher()
        for f.repo, path in ((main, home), (linked, alias)):
            f.env["NM_HOME"] = str(path)
            info = f.call("readiness")
            self.assertEqual(info["status"], "conflict")
            self.assertNotIn("upstream_binary", info)
            if path == home:
                self.assertIn("unset NM_HOME", info["reason"])
            for command in ("status", "recover"):
                self.assertEqual(f.status(command)["status"], "conflict")
            for endpoint in ("push", "pr"):
                hold = f.call("plan", "--endpoint", endpoint, "--reviewer", "codex/example@high",
                              "--upstream-binary", str(f.stock), code=2)
                self.assertEqual(hold["route"], "hold")
                self.assertEqual(hold["reason"], info["reason"])
        self.assertFalse(f.marker.exists())

    def test_upstream_shim_keeps_its_invocation_name(self):
        """G7-7 A dispatcher selects the installed command by its invocation name."""
        f = self.fixture
        f.gate()
        f.git("remote", "set-url", "origin", str(f.home / "target.git"))
        dispatcher = f.home / "dispatcher"
        f.stock.rename(dispatcher)
        dispatcher.write_text('#!/bin/sh\nprintf "%s" "$0" > "$HOME/invoked"\nexit 1\n')
        f.stock.symlink_to(dispatcher)
        self.assertEqual(f.call("readiness")["upstream_binary"], str(f.stock))
        plan = f.call("plan", "--endpoint", "pr", "--reviewer", "codex/example@high",
                      "--upstream-binary", str(f.stock))
        self.assertEqual(plan["route"], "pstack")
        self.assertEqual(f.marker.read_text(), str(f.stock))

    def test_hard_linked_executable_is_never_upstream(self):
        """G7-7 A PATH entry sharing a checkout or pilot executable cannot be probed as independent."""
        f = self.fixture
        f.gate()
        f.git("remote", "set-url", "origin", f.home / "target.git")
        sibling = f.home / "sibling"
        f.git("worktree", "add", "-qb", "sibling", sibling)
        private = f.home / "pstack-nm"
        private.mkdir()
        for owner in (sibling, private):
            with self.subTest(owner=owner):
                alias = owner / "no-mistakes"
                if owner == private:
                    dispatcher = f.stock.rename(f.home / "dispatcher")
                    f.stock.symlink_to(dispatcher)
                alias.hardlink_to(f.stock.resolve())
                result = f.call("readiness")
                self.assertFalse(result["upstream_cli"])
                self.assertNotIn("upstream_binary", result)
                self.assertIsNone(result["offer"])
                for endpoint in ("push", "pr"):
                    plan = f.call("plan", "--endpoint", endpoint, "--reviewer", "codex/example@high", code=2)
                    self.assertIn("outside this project", plan["reason"])
                self.assertFalse(f.marker.exists())
                alias.unlink()
        self.assertEqual(f.call("readiness")["upstream_binary"], str(f.stock))

    def test_reserved_executable_aliases_are_not_upstream(self):
        """G7-7 Only distinct installations may supply the upstream command."""
        f = self.fixture
        f.gate()
        f.git("remote", "set-url", "origin", f.home / "target.git")
        source = f.stock.rename(f.home / "source")
        for name in ("pstack-gatekeeper", "pstack-nm/no-mistakes", "pstack/no-mistakes/build/no-mistakes"):
            with self.subTest(name=name):
                reserved = f.home / name
                reserved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(source, reserved)
                alias = f.home / name.upper()
                if not alias.exists():
                    alias.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy(source, alias)
                f.stock.symlink_to(alias)
                result = f.call("readiness")
                if alias.samefile(reserved):
                    self.assertFalse(result["upstream_cli"])
                    self.assertNotIn("upstream_binary", result)
                    for endpoint in ("push", "pr"):
                        hold = f.call("plan", "--endpoint", endpoint, "--reviewer", "codex/example@high", code=2)
                        self.assertIn("outside this project", hold["reason"])
                else:
                    self.assertEqual(result["upstream_binary"], str(f.stock))
                self.assertFalse(f.marker.exists())
                f.stock.unlink()

    def test_sibling_executable_is_never_upstream(self):
        """G7-7 A sibling checkout cannot supply the independent upstream CLI."""
        f = self.fixture
        f.gate()
        f.git("remote", "set-url", "origin", str(f.home / "target.git"))
        main = f.repo
        sibling = f.home / "sibling"
        f.git("worktree", "add", "-qb", "sibling", str(sibling))
        binary = sibling / "no-mistakes"
        f.stock.rename(binary)
        f.stock.symlink_to(binary)
        for f.repo in (main, sibling):
            result = f.call("readiness")
            self.assertFalse(result["upstream_cli"])
            self.assertNotIn("upstream_binary", result)
            self.assertIsNone(result["offer"])
            for endpoint in ("push", "pr"):
                plan = f.call("plan", "--endpoint", endpoint, "--reviewer", "codex/example@high", code=2)
                self.assertIn("outside this project", plan["reason"])
            self.assertFalse(f.marker.exists())

    def test_checkout_alias_cannot_supply_upstream(self):
        """G7-7 A PATH alias of a linked checkout still belongs to the project."""
        f = self.fixture
        f.gate()
        sibling = f.home / "Sibling"
        f.git("worktree", "add", "-qb", "other", str(sibling))
        f.stock.rename(sibling / "no-mistakes")
        alias = f.home / "sibling"
        if not alias.exists():
            alias.symlink_to(sibling, target_is_directory=True)
        self.assertTrue(alias.samefile(sibling))
        f.env["PATH"] = str(alias) + os.pathsep + f.env["PATH"]
        self.assertFalse(f.call("readiness")["upstream_cli"])
        plan = f.call("plan", "--endpoint", "pr", "--reviewer", "codex/example@high", code=2)
        self.assertIn("outside this project", plan["reason"])
        self.assertFalse(f.marker.exists())

    def test_removed_trial_remote_holds_default_routes(self):
        """G7-11 A retained trial must never fall back to ordinary publication."""
        f = self.fixture
        home = f.home / "pstack-gatekeeper-trial"
        f.env["PSTACK_GATEKEEPER_HOME"] = str(home)
        gate = home / "repos" / (hashlib.sha256(os.fsencode(f.repo)).hexdigest()[:12] + ".git")
        f.git("init", "-q", "--bare", str(gate))
        f.git("remote", "add", "pstack-gatekeeper", str(gate))
        f.git("remote", "remove", "pstack-gatekeeper")
        linked = f.home / "linked"
        f.git("worktree", "add", "-qb", "linked", str(linked))
        config = f.repo / ".git/config"
        before = config.read_bytes()
        for f.repo in (f.repo, linked):
            result = f.call("readiness")
            self.assertEqual(result["status"], "conflict")
            self.assertIn("--launcher", result["reason"])
            for args in (("activate",), ("plan", "--endpoint", "push"), ("plan", "--endpoint", "pr")):
                hold = f.call(*args, code=2)
                self.assertEqual(hold["route"], "hold")
                self.assertIn("--launcher", hold["reason"])
        f.env["NM_HOME"] = f.env.pop("PSTACK_GATEKEEPER_HOME")
        self.assertIn("unset NM_HOME", f.call("readiness")["reason"])
        self.assertIn("--launcher", f.call("readiness")["reason"])
        self.assertIn("--launcher", f.call("plan", "--endpoint", "pr", code=2)["reason"])
        self.assertEqual(config.read_bytes(), before)
        self.assertFalse(f.marker.exists())

    def test_trial_home_identity_survives_remote_removal(self):
        """G7-11 A different spelling cannot release a trial or claim a distinct installation."""
        f = self.fixture
        home = f.home / "pstack-nm-trial"
        home.mkdir()
        alias = f.home / "PStack-NM-Trial"
        gate = f.gate(alias.name)
        f.env["NM_HOME"] = str(alias)
        trial = home.samefile(alias)
        self.assertEqual(f.call("readiness")["status"], "trial" if trial else "upstream")
        if trial:
            self.assertIn("pstack-nm-trial", f.call("readiness")["reason"])
            args = ("plan", "--endpoint", "trial", "--harness", "codex", "--builder", "feature", "--parent", "test@high")
            for flags in ((), ("--accept", "0" * 64)):
                self.assertIn("Set NM_HOME", f.call(*args, *flags, code=2)["reason"])
            f.env["NM_HOME"] = str(home)
            self.assertEqual(f.call("readiness")["status"], "trial")
            self.assertEqual(f.call(*args)["route"], "trial")
            f.env["NM_HOME"] = str(alias)
            self.assertIn("cannot publish", f.call("plan", "--endpoint", "pr", code=2)["reason"])
        f.git("remote", "remove", "no-mistakes")
        gate.rename(gate.with_name(hashlib.sha256(os.fsencode(f.repo)).hexdigest()[:12] + ".git"))
        self.assertEqual(f.call("readiness")["status"], "conflict" if trial else "off")
        if trial:
            self.assertIn("legacy trial", f.call("plan", "--endpoint", "pr", code=2)["reason"])
        self.assertFalse(f.marker.exists())

    def test_retained_trial_follows_checkout_identity(self):
        """A case-only rename preserves the publication hold only for the registered checkout."""
        f = test_managed_gate.ManagedGate()
        self.addCleanup(f.doCleanups)
        f.setUp()
        wrapper, launcher = f.wrapper, f.isolated_launcher()
        old = f.repo
        key = hashlib.sha256(os.fsencode(old)).hexdigest()[:12]
        homes = (("NM_HOME", f.root / "pstack-nm-trial", "no-mistakes"),
                 ("PSTACK_GATEKEEPER_HOME", f.root / "pstack-gatekeeper-trial", "pstack-gatekeeper"))
        for _, home, remote in homes:
            gate = home / "repos" / (key + ".git")
            gate.mkdir(parents=True)
            f.git("remote", "add", remote, gate)
            with sqlite3.connect(home / "state.sqlite") as db:
                db.execute("CREATE TABLE repos(id, working_path, upstream_url)")
                db.execute("INSERT INTO repos VALUES (?, ?, '')", (key, str(old)))
            db.close()
            f.git("remote", "remove", remote)
        f.repo = old.rename(old.with_name(old.name.upper()))
        old.mkdir(exist_ok=True)
        related = old.samefile(f.repo)
        for key_name, home, _ in homes:
            f.env[key_name] = str(home)
            database = home / "state.sqlite"
            before = database.read_bytes()
            f.wrapper = wrapper
            self.assertEqual(f.call("readiness")["status"], "conflict" if related else "off")
            for endpoint in ("push", "pr"):
                plan = f.call("plan", "--endpoint", endpoint, code=2 if related else 0)
                self.assertEqual(plan["route"], "hold" if related else "pstack")
            f.wrapper = launcher
            result = f.call("recover")
            self.assertEqual(result["status"], "conflict" if related else "off")
            if related:
                self.assertIn("trial remote", result["next"])
            self.assertEqual(database.read_bytes(), before)
            del f.env[key_name]

    def test_legacy_trial_survives_remote_removal(self):
        """G7-11 A missing legacy remote does not release a trial checkout."""
        f = self.fixture
        main = f.repo
        linked = f.home / "linked"
        f.git("worktree", "add", "-qb", "linked", linked)
        home = f.home / "pstack-nm-trial"
        f.env["NM_HOME"] = str(home)
        gate = f.gate(home.name)
        key = hashlib.sha256(os.fsencode(main)).hexdigest()[:12]
        gate = gate.rename(gate.with_name(key + ".git"))
        f.git("remote", "set-url", "no-mistakes", gate)
        database = home / "state.sqlite"
        with sqlite3.connect(database) as db:
            db.execute("CREATE TABLE repos(id, working_path, upstream_url)")
            db.execute("INSERT INTO repos VALUES (?, ?, '')", (key, str(main)))
        db.close()
        for f.repo in (main, linked):
            self.assertEqual(f.call("readiness")["status"], "trial")
        f.git("remote", "remove", "no-mistakes")
        config = main / ".git/config"
        before = config.read_bytes()
        for storage in ("both", "database"):
            if storage == "database":
                gate.rename(home / "saved.git")
            for f.repo in (main, linked):
                with self.subTest(storage=storage, repo=f.repo):
                    self.assertEqual(f.call("readiness")["status"], "conflict")
                    for args in (("activate",), ("plan", "--endpoint", "push"), ("plan", "--endpoint", "pr")):
                        hold = f.call(*args, code=2)
                        self.assertEqual(hold["route"], "hold")
                        self.assertIn("legacy trial", hold["reason"])
        self.assertEqual(config.read_bytes(), before)
        self.assertFalse(f.marker.exists())
        with sqlite3.connect(database) as db:
            db.execute("UPDATE repos SET id = 'other', working_path = ?", (str(f.home / "other"),))
        db.close()
        self.assertEqual(f.call("readiness")["status"], "off")

    def test_isolated_trial_requires_verified_registration(self):
        """The packaged inspection contract requires a matching origin even through a home alias."""
        f = test_managed_gate.ManagedGate()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.wrapper = f.isolated_launcher()
        home = f.root / "pstack-gatekeeper-trial"
        home.mkdir()
        f.env["PSTACK_GATEKEEPER_HOME"] = str(home)
        engine, = (f.wrapper.parents[1] / "libexec").glob("*/pstack-gatekeeper")
        subprocess.run([engine, "pstack-stage"], env=f.env, cwd=f.repo, check=True)
        gate, = (home / "repos").iterdir()
        f.git("remote", "add", "pstack-gatekeeper", gate)
        database = home / "state.sqlite"
        before = f.config.read_bytes(), database.read_bytes()
        with patch.dict(f.env, NM_HOME=str(home)):
            for command in ("status", "recover"):
                result = f.call(command)
                self.assertEqual(result["status"], "conflict")
                guidance = result["next"] if command == "recover" else result["reason"]
                self.assertIn("unset NM_HOME", guidance)
                self.assertIn("PSTACK_GATEKEEPER_HOME", guidance)
            with patch.dict(f.env):
                del f.env["NM_HOME"]
                for command in ("status", "recover"):
                    self.assertEqual(f.call(command)["status"], "trial")
            self.assertEqual(f.env["NM_HOME"], str(home))
        self.assertEqual((f.config.read_bytes(), database.read_bytes()), before)
        f.git("remote", "set-url", "origin", f.root / "different.git")
        alias = f.root / home.name.upper()
        for command in ("status", "recover"):
            self.assertEqual(f.call(command)["status"], "conflict")
        if alias.exists():
            self.assertTrue(alias.samefile(home))
            f.env["PSTACK_GATEKEEPER_HOME"] = str(alias)
            for command in ("status", "recover"):
                result = f.call(command, code=2)
                self.assertEqual(result["route"], "hold")
                self.assertIn("exact name pstack-gatekeeper-trial", result["reason"])

    def test_isolated_recovery_checks_both_trial_homes_across_worktrees(self):
        """G7-1 A sibling registration survives remote removal without claiming unrelated clones."""
        f = test_managed_gate.ManagedGate()
        self.addCleanup(f.doCleanups)
        f.setUp()
        main, linked = f.repo, f.root / "linked"
        f.git("worktree", "add", "-qb", "linked", linked)
        f.wrapper = f.isolated_launcher()
        before = f.config.read_bytes()
        for key, name in (("NM_HOME", "pstack-nm-trial"), ("PSTACK_GATEKEEPER_HOME", "pstack-gatekeeper-trial")):
            home = f.root / name
            home.mkdir()
            f.env[key] = str(home)
            with sqlite3.connect(home / "state.sqlite") as db:
                db.execute("CREATE TABLE repos(id, working_path, upstream_url)")
                db.execute("INSERT INTO repos VALUES ('other', ?, '')", (str(f.root / "other"),))
                db.commit()
                self.assertEqual(f.call("recover")["status"], "off")
                db.execute("UPDATE repos SET working_path = ?", (str(linked),))
            db.close()
            for f.repo in (main, linked):
                for command in ("status", "recover"):
                    result = f.call(command)
                    self.assertEqual(result["status"], "conflict")
                    self.assertIn("trial remote", result["reason"])
                    self.assertIn("Do not switch gates", result["reason"])
            alias = f.root / name.upper()
            if alias.exists():
                self.assertTrue(alias.samefile(home))
                f.env[key] = str(alias)
                self.assertIn("trial remote", f.call("recover")["next"])
                if key == "PSTACK_GATEKEEPER_HOME":
                    self.assertIn("exact name pstack-gatekeeper-trial", f.call("config", "show", code=2)["reason"])
            del f.env[key]
            if key == "PSTACK_GATEKEEPER_HOME":
                with patch.dict(f.env, NM_HOME=str(home)):
                    for command in ("status", "recover"):
                        self.assertIn("isolated trial remote", f.call(command)["reason"])
        self.assertEqual(f.config.read_bytes(), before)

    def test_private_state_checks_existing_ancestors_by_identity(self):
        """G7-10 An uncreated state directory must remain outside every checkout."""
        f = test_managed_gate.ManagedGate()
        self.addCleanup(f.doCleanups)
        f.setUp()
        sibling, alias = f.root / "State", f.root / "state"
        f.git("worktree", "add", "-qb", "linked", sibling)
        f.env["XDG_STATE_HOME"] = str(alias / "new")
        before = f.config.read_bytes()
        if alias.exists():
            self.assertTrue(alias.samefile(sibling))
            self.assertIn("outside the checkout", f.call("activate", code=2)["reason"])
        else:
            self.assertEqual(f.call("activate")["status"], "preview")
        self.assertFalse((alias / "new").exists())
        self.assertEqual(f.config.read_bytes(), before)

    def test_private_state_cannot_be_staged_in_a_sibling(self):
        """G7-10 Preview and acceptance must keep private state outside every checkout."""
        f = test_managed_gate.ManagedGate()
        self.addCleanup(f.doCleanups)
        f.setUp()
        main = f.repo
        preview = f.call("activate")
        f.git("worktree", "add", "-qb", "linked", f.state)
        before = f.config.read_bytes()
        for f.repo in (main, f.state):
            for args in ((), ("--accept", preview["digest"])):
                self.assertIn("outside the checkout", f.call("activate", *args, code=2)["reason"])
        self.assertEqual(f.config.read_bytes(), before)
        self.assertFalse((f.state / "pstack").exists())

    def test_pilot_refuses_rewritten_destination_before_switching(self):
        """G7-1 A sibling rewrite must leave the original remote and registration intact."""
        f = test_managed_gate.ManagedGate()
        self.addCleanup(f.doCleanups)
        f.setUp()
        linked = f.root / "linked"
        f.git("config", "extensions.worktreeConfig", "true")
        f.git("worktree", "add", "-qb", "linked", linked)
        for action in ("activate", "upgrade"):
            if action == "upgrade":
                f.change("activate")
                f.next_build()
            original = f.config.read_bytes()
            for rule in ("insteadOf", "pushInsteadOf"):
                with self.subTest(action=action, rule=rule):
                    key = "url.other." + rule
                    if action == "upgrade":
                        current = f.git("remote", "get-url", "no-mistakes")
                        f.git("-C", linked, "config", "--worktree", f"url.{current}.{rule}", current)
                    f.git("-C", linked, "config", "--worktree", key, f.state)
                    preview = f.call(action)
                    marker = Path(preview["state"]) / "registered"
                    result = f.call(action, "--accept", preview["digest"], code=2)
                    self.assertIn("rewrite", result["reason"])
                    self.assertEqual(f.config.read_bytes(), original)
                    self.assertEqual(marker.exists(), action == "upgrade")
                    self.assertEqual(f.call("readiness")["status"], "managed" if action == "upgrade" else "off")
                    f.git("-C", linked, "config", "--worktree", "--unset", key)
                    if action == "upgrade":
                        f.git("-C", linked, "config", "--worktree", "--unset", f"url.{current}.{rule}")

    def test_conditional_include_blocks_lifecycle_changes(self):
        """G7-1 A rollback target can enable a sibling's origin rewrite only after the switch."""
        f = test_managed_gate.ManagedGate()
        self.addCleanup(f.doCleanups)
        f.setUp()
        linked = f.root / "linked"
        f.git("config", "extensions.worktreeConfig", "true")
        f.git("worktree", "add", "-qb", "topic", linked)
        override = f.root / "rewrite"
        f.git("config", "--file", override, "url.other.pushInsteadOf", f.git("remote", "get-url", "origin"))
        target = f.root / "future.git"
        for action in ("activate", "upgrade", "rollback", "deactivate"):
            if action == "upgrade":
                f.change("activate")
                f.next_build()
            if action == "rollback":
                target = f.git("remote", "get-url", "no-mistakes")
                f.change("upgrade")
            preview = f.call(action)
            marker = Path(preview["state"]) / "registered"
            original = f.config.read_bytes()
            key = f"includeIf.hasconfig:remote.*.url:{target}.path"
            f.git("-C", linked, "config", "--worktree", key, override)
            for args in ((), ("--accept", preview["digest"])):
                with self.subTest(action=action, acceptance=bool(args)):
                    self.assertIn("conditional Git include", f.call(action, *args, code=2)["reason"])
                    self.assertEqual(f.config.read_bytes(), original)
                    self.assertEqual(marker.exists(), action != "activate")
            f.git("-C", linked, "config", "--worktree", "--unset", key)

    def test_policy_and_nested_runs(self):
        """G7-11 "Missing components must never trigger an automatic fallback to the other gate."
        """
        f = self.fixture
        policy = f.repo / ".pstack-gatekeeper.yaml"
        policy.write_text("{}")
        f.git("add", policy.name)
        f.git("-c", "user.name=test", "-c", "user.email=fixture", "commit", "-qm", "require gate")
        self.assertEqual(f.call("readiness")["route"], "hold")
        f.git("update-ref", "refs/remotes/origin/main", "HEAD")
        f.git("checkout", "-q", "HEAD~1")
        self.assertEqual(f.call("readiness")["route"], "hold")
        self.assertEqual(f.call("plan", "--endpoint", "pr", code=2)["route"], "hold")
        launcher = f.home / "pstack-gatekeeper"
        shutil.copy2(f.stock, launcher)
        for key, status in (("PSTACK_GATEKEEPER_GATE", "outer-run"), ("NO_MISTAKES_GATE", "outer-run"),
                            ("SANDBOX_NAME", "host")):
            with patch.dict(f.env, {key: "1"}):
                result = f.call("readiness", "--launcher", str(launcher))
                self.assertEqual(result["status"], status)
                self.assertNotIn("launcher", result)
                self.assertFalse(f.marker.exists())
        f.env["PSTACK_GATEKEEPER_GATE"] = "1"
        self.assertEqual(f.call("readiness", "--launcher", "/missing")["status"], "outer-run")
        self.assertEqual(f.call("plan", "--endpoint", "pr")["route"], "outer-run")

    def test_repair(self):
        """G7-13 "Check selective installs, copies, symlinks, missing dependencies, edited skills and incompatible references."
        """
        for linked in (False, True):
            with self.subTest(linked=linked):
                root = self.fixture.home / str(linked)
                checker = root / "gatekeeper/scripts/check-references.py"
                checker.parent.mkdir(parents=True)
                shutil.copyfile(ROOT / "skills/gatekeeper/scripts/check-references.py", checker)
                reference = root / "poteto-mode/references/gated-publish.md"
                if linked:
                    target = root / "shared"
                    target.mkdir()
                    reference.parents[1].symlink_to(target)
                reference.parent.mkdir(parents=True)
                for data in (None, b"local edits"):
                    if data:
                        reference.write_bytes(data)
                    result = subprocess.run([sys.executable, "-IB", checker], capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("restore", result.stderr)
                    self.assertEqual(reference.read_bytes() if reference.exists() else None, data)

    def test_pilot(self):
        """G7-10 "Keep the installed default path working throughout the pilot."
        G7-9 "Poteto Mode still works without the shortcut."
        """
        f = test_managed_gate.ManagedGate()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.change("activate")
        f.env["PATH"] = str(self.fixture.home) + os.pathsep + f.env["PATH"]
        result = f.call("readiness")
        self.assertEqual(result["binary"], str(f.owner() / "no-mistakes"))
        self.assertNotIn("upstream_binary", result)
        self.assertEqual(f.call("rollback")["status"], "preview")
        self.assertFalse((f.root / "invoked").exists())

    def test_packaged_pilot_rechecks_ownership_before_recovery(self):
        """G7-1 A competing sibling remote invalidates even a previously approved pilot change."""
        f = test_managed_gate.ManagedGate()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.change("activate")
        main = f.repo
        linked = f.root / "linked"
        f.git("config", "extensions.worktreeConfig", "true")
        f.git("worktree", "add", "-qb", "linked", linked)
        package = f.root / "pilot"
        engine = package / "libexec/fixture"
        engine.mkdir(parents=True)
        shutil.copy(f.binary, engine / "pstack-gatekeeper")
        pack = runpy.run_path(str(test_gate_readiness.BUILD / "package-gatekeeper.py"))["package"]
        with patch.dict(pack.__globals__, SCRIPTS=f.wrapper.parent):
            pack(package, engine, "fixture", "0" * 64, (os.uname().sysname, os.uname().machine))
        launcher = package / "bin/pstack-gatekeeper"
        with patch.object(f, "wrapper", launcher):
            self.assertEqual(f.call("status")["owner"], "pstack-gatekeeper")
            self.assertEqual(f.call("recover")["status"], "managed")
            approvals = {action: f.call(action)["digest"] for action in ("rollback", "deactivate")}
        f.git("-C", linked, "config", "--worktree", "remote.pstack-gatekeeper.url", str(f.root / "trial"))
        before = f.config.read_bytes()
        marker = f.owner().parents[1] / "registered"
        for f.repo in (main, linked):
            result = f.call("readiness")
            self.assertEqual(result["status"], "conflict")
            self.assertEqual(f.call("plan", "--endpoint", "pr", code=2)["route"], "hold")
            with patch.object(f, "wrapper", launcher):
                for command in ("status", "recover"):
                    conflict = f.call(command)
                    self.assertEqual(conflict["status"], "conflict")
                    self.assertIsNone(conflict["owner"])
                    self.assertIn("--launcher", conflict["reason"])
                    self.assertIn("trusted absolute PStack Gatekeeper path", conflict["reason"])
                    self.assertIn("Do not switch gates", conflict["reason"])
                    self.assertEqual(conflict["reason"], result["reason"])
                    self.assertCountEqual(conflict["worktrees"], [str(main), str(linked)])
                    if command == "recover":
                        self.assertEqual(conflict["next"], result["reason"])
                for action, digest in approvals.items():
                    for args in ((), ("--accept", digest)):
                        hold = f.call(action, *args, code=2)
                        self.assertIn(result["reason"], hold["reason"])
            self.assertEqual(f.config.read_bytes(), before)
            self.assertTrue(marker.is_file())

    def test_separate_git_directory_with_linked_checkout(self):
        """G7-9 Unknown main paths require recovery until Git can identify the checkout."""
        f = self.fixture
        main, linked = f.home / "main", f.home / "linked"
        f.git("clone", "-q", "--separate-git-dir", f.home / "metadata", f.repo, main)
        f.git("-C", main, "worktree", "add", "-qb", "topic", linked)
        f.repo = linked
        for args in (("readiness",), ("plan", "--endpoint", "pr")):
            hold = f.call(*args, code=2)
            self.assertIn("main checkout", hold["reason"])
            self.assertIn("core.worktree", hold["reason"])
        f.git("config", "core.worktree", main)
        f.install_launcher()
        for f.repo in (main, linked):
            for result in (f.call("readiness"), f.status(), f.status("recover")):
                self.assertEqual(result["status"], "off")
                self.assertCountEqual(result["worktrees"], [str(main), str(linked)])
            self.assertEqual(f.call("plan", "--endpoint", "pr")["route"], "pstack")

    def test_separate_git_directory_and_submodule_routing(self):
        """G7-9 Git metadata alone is neither a checkout nor a managed activation target."""
        f = self.fixture
        separate = f.home / "separate"
        f.git("clone", "-q", "--separate-git-dir", f.home / "metadata", f.repo, separate)
        f.git("-c", "protocol.file.allow=always", "submodule", "add", "-q", f.repo, "child")
        child, linked = f.repo / "child", f.home / "linked"
        f.git("-C", child, "worktree", "add", "-qb", "topic", linked)
        f.install_launcher()
        for f.repo in (separate, child, linked):
            roots = [str(separate)] if f.repo == separate else [str(child), str(linked)]
            with self.subTest(checkout=f.repo):
                for info in (f.call("readiness"), f.status(), f.status("recover")):
                    self.assertEqual(info["status"], "off")
                    self.assertCountEqual(info["worktrees"], roots)
                self.assertEqual(f.call("readiness", "--brief-gated")["status"], "required")
                for endpoint in ("push", "pr"):
                    self.assertEqual(f.call("plan", "--endpoint", endpoint)["route"], "pstack")
                self.assertIn("main checkout", f.call("activate", code=2)["reason"])
        override = f.home / "topic.config"
        f.git("config", "--file", override, "remote.no-mistakes.url", str(f.home / "other"))
        f.git("config", "includeIf.onbranch:topic.path", override)
        for f.repo in (child, linked):
            self.assertEqual(f.call("readiness")["status"], "conflict")
            self.assertEqual(f.call("plan", "--endpoint", "pr", code=2)["route"], "hold")

    def test_bare_backed_worktrees_keep_ordinary_routing(self):
        """G7-9 Only actual checkouts participate in routing, including every bare-backed sibling."""
        f = self.fixture
        bare = f.home / "admin.git"
        f.git("clone", "--bare", "-q", f.repo, bare)
        first, second = f.home / "first", f.home / "second"
        f.git("-C", bare, "worktree", "add", "-q", first, "main")
        f.git("-C", bare, "worktree", "add", "-qb", "topic", second)
        f.install_launcher()
        for f.repo in (first, second):
            result = f.call("readiness")
            self.assertEqual(result["status"], "off")
            self.assertIsNone(result["main"])
            self.assertEqual(f.call("readiness", "--brief-gated")["status"], "required")
            for endpoint in ("push", "pr"):
                self.assertEqual(f.call("plan", "--endpoint", endpoint)["route"], "pstack")
            for info in (result, f.status(), f.status("recover")):
                self.assertEqual(info["status"], "off")
                self.assertCountEqual(info["worktrees"], [str(first), str(second)])
            self.assertIn("main checkout", f.call("activate", code=2)["reason"])
        override = f.home / "topic.config"
        f.git("config", "--file", override, "remote.no-mistakes.url", str(f.home / "other"))
        f.git("config", "includeIf.onbranch:topic.path", override)
        for f.repo in (first, second):
            for info in (f.call("readiness"), f.status(), f.status("recover")):
                self.assertEqual(info["status"], "conflict")
                self.assertIn("worktrees", info["reason"])
            self.assertEqual(f.call("plan", "--endpoint", "pr", code=2)["route"], "hold")

    def test_trial_home_only_blocks_related_or_unverifiable_ownership(self):
        """G7-10 A separate trial must leave a registered pilot usable."""
        f = test_managed_gate.ManagedGate()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.change("activate")
        home = f.root / "pstack-gatekeeper-trial"
        home.mkdir()
        f.env["PSTACK_GATEKEEPER_HOME"] = str(home)
        main = f.repo
        linked = f.root / "linked"
        f.git("worktree", "add", "-qb", "linked", str(linked))
        args = ("plan", "--endpoint", "pr", "--harness", "codex", "--builder", "feature", "--parent", "test@high")
        database = home / "state.sqlite"
        for state in ("empty", "unrelated", "retained", "unreadable"):
            with self.subTest(state=state):
                if state == "unrelated":
                    with sqlite3.connect(database) as db:
                        db.execute("CREATE TABLE repos(id, working_path, upstream_url)")
                        db.execute("INSERT INTO repos VALUES ('other', ?, '')", (str(f.root / "other"),))
                    db.close()
                elif state == "retained":
                    with sqlite3.connect(database) as db:
                        db.execute("UPDATE repos SET working_path = ?", (str(main),))
                    db.close()
                elif state == "unreadable":
                    database.write_bytes(b"invalid database")
                for f.repo in (main, linked):
                    result = f.call("readiness")
                    if state in ("empty", "unrelated"):
                        self.assertEqual(result["status"], "managed")
                        self.assertEqual(f.call(*args)["route"], "managed")
                        self.assertEqual(f.call("rollback")["status"], "preview")
                    else:
                        self.assertEqual(result["status"], "conflict")
                        self.assertIn("--launcher", result["reason"])
                        for command in (args, ("rollback",)):
                            self.assertIn("--launcher", f.call(*command, code=2)["reason"])

    def test_interrupted_activation_cannot_authorize_publication(self):
        """G7-1 A valid generation without its registration marker is insufficient."""
        f = test_managed_gate.ManagedGate()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.change("activate")
        marker = f.owner().parents[1] / "registered"
        args = ("plan", "--endpoint", "push", "--harness", "codex", "--builder", "feature", "--parent", "test@high")
        digest = f.call(*args)["digest"]
        saved = marker.rename(marker.with_name("saved"))
        for state in ("missing", "symlink", "hardlink"):
            with self.subTest(state=state):
                if state == "symlink":
                    marker.symlink_to(saved)
                elif state == "hardlink":
                    marker.unlink()
                    marker.hardlink_to(saved)
                self.assertEqual(f.call("readiness")["status"], "conflict")
                for command in ((*args, "--accept", digest), ("rollback",)):
                    hold = f.call(*command, code=2)
                    self.assertEqual(hold["route"], "hold")
                    self.assertIn("registration", hold["reason"])

    def test_pilot_rechecks_sibling_destination_before_acceptance(self):
        """G7-1 All worktrees must agree on the registered publication destination."""
        f = test_managed_gate.ManagedGate()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.change("activate")
        main = f.repo
        sibling = f.root / "sibling"
        f.git("config", "extensions.worktreeConfig", "true")
        f.git("worktree", "add", "-qb", "sibling", str(sibling))
        args = ("plan", "--endpoint", "pr", "--harness", "codex", "--builder", "feature", "--parent", "test@high")
        digest = f.call(*args)["digest"]
        f.git("-C", str(sibling), "config", "--worktree", "remote.origin.pushurl", str(f.root / "other.git"))
        for f.repo in (main, sibling):
            result = f.call("readiness")
            self.assertEqual(result["status"], "conflict")
            self.assertIn("origin", result["reason"])
            for command in (args, (*args, "--accept", digest), ("rollback",)):
                hold = f.call(*command, code=2)
                self.assertEqual(hold["route"], "hold")
                self.assertIn("origin", hold["reason"])

    def test_shared_rules(self):
        """G7-2 and G7-8 The shortcut checks the installed publication procedure and preserves edits."""
        f = self.fixture
        skills = f.home / "skills"
        mode = shutil.copytree(MODE, skills / "poteto-mode")
        checker = skills / "gatekeeper/scripts/check-references.py"
        with patch.object(test_gate_readiness, "SCRIPTS", mode / "scripts"):
            self.assertEqual(f.call("plan", "--endpoint", "pr")["route"], "pstack")
            shutil.copytree(ROOT / "skills/gatekeeper", checker.parents[1])
            subprocess.run([sys.executable, "-IB", checker], check=True, capture_output=True)
            f.install_launcher()
            args = ("--launcher", str(f.launcher))
            self.assertEqual(f.call("readiness", *args)["route"], "hold")
            self.assertEqual(f.call("plan", "--endpoint", "pr", *args, code=2)["route"], "hold")
            for name in ("gated-publish.md", "usage-limit-recovery.md"):
                reference = mode / "references" / name
                original = reference.read_bytes()
                reference.write_bytes(b"local edits")
                result = subprocess.run([sys.executable, "-IB", checker], capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(name, result.stderr)
                self.assertIn("restore matching Gatekeeper and Poteto Mode", result.stderr)
                self.assertEqual(reference.read_bytes(), b"local edits")
                reference.write_bytes(original)
        help_text = subprocess.check_output([sys.executable, MODE / "scripts/gate-exception.py", "--help"], text=True)
        self.assertNotIn("no-mistakes", help_text)

    def test_manual_sync_stops_before_publication(self):
        """G7-6 Only the scheduled sync receives the draft publication grant."""
        with patch.object(inventory, "CI", ".github/workflows/upstream-sync.yml"):
            workflow = inventory.decode_workflow(ROOT)
        self.assertEqual(set(workflow["on"]), {"workflow_dispatch"})
        agent, = (step for step in workflow["jobs"]["sync"]["steps"]
                  if step.get("uses", "").partition("@")[0] == "anthropics/claude-code-action")
        outputs = {"recorded": "a" * 40, "latest": "b" * 40}
        rendered = re.sub(r"\$\{\{\s*steps\.gate\.outputs\.(\w+)\s*\}\}",
                          lambda match: outputs[match[1]], agent["with"]["prompt"])
        prompt = " ".join(rendered.split())
        self.assertNotIn("${{", prompt)
        self.assertIn("Recorded upstream commit: " + outputs["recorded"], prompt)
        self.assertIn("Latest upstream commit touching pstack/: " + outputs["latest"], prompt)
        self.assertIn("no PStack Gatekeeper registration", prompt)
        self.assertIn("stop before pushing or opening a PR", prompt)
        self.assertIn("Report publication as blocked", prompt)
        self.assertNotIn("authorizes bypassing", prompt)
