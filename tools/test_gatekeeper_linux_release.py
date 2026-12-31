import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import check_gate_upgrade as upgrade
import rebase_integrations as build

SCRIPT = Path(__file__).resolve().parents[1] / "skills/poteto-mode/scripts/no-mistakes.py"


def load(path=SCRIPT):
    spec = importlib.util.spec_from_file_location("nm_linux_release", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gate = load()
LINUX = gate.CONTRACT["targets"]["linux-amd64"]
LINUX_KEY, RELEASE_KEY = LINUX["source_key"], LINUX["key"]
URL = gate.RELEASE + "/pstack-gatekeeper-linux-amd64"


class LinuxRelease(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.cache = self.root / "cache/pstack/no-mistakes"
        self.release = b"pinned linux release"
        self.local = self.root / "pstack-gatekeeper-linux-amd64"
        self.local.write_bytes(self.release)
        self.on("Linux", "x86_64", gate)
        self.enterContext(patch.dict(LINUX["binary"], sha256=hashlib.sha256(self.release).hexdigest()))
        self.binary = self.cache / RELEASE_KEY / "no-mistakes"

    def on(self, system, machine, module):
        self.enterContext(patch.dict(os.environ, XDG_CACHE_HOME=str(self.root / "cache")))
        self.enterContext(patch.object(module.platform, "system", return_value=system))
        self.enterContext(patch.object(module.platform, "machine", return_value=machine))

    def serve(self, body):
        def curl(argv, **_):
            self.assertEqual(argv[-1], URL)
            Path(argv[argv.index("-o") + 1]).write_bytes(body)
        return patch.object(gate.subprocess, "run", side_effect=curl)

    def test_linux_release_has_its_own_key_beside_the_local_build(self):
        """GK-6 "Linux release — Follow the existing managed Mac pilot." and GK-9 "Release naming — Give future
        Gatekeeper releases their own versions, independent of PStack skill commits." """
        self.assertEqual(gate.runtime().name, LINUX_KEY)
        self.assertNotEqual(RELEASE_KEY, LINUX_KEY)
        self.assertRegex(URL, r"/releases/download/gatekeeper-v\d+\.\d+\.\d+/pstack-gatekeeper-linux-amd64$")
        status = gate.build_status()
        self.assertEqual((status["key"], status["release"], status["cached"]), (RELEASE_KEY, True, False))

    def test_cold_download_once_then_reuse_without_touching_the_local_build(self):
        """GK-6 "Linux release — Follow the existing managed Mac pilot." """
        local = self.cache / LINUX_KEY / "no-mistakes"
        local.parent.mkdir(parents=True)
        local.write_bytes(b"local build")
        local.chmod(0o700)
        with self.serve(self.release) as run, patch.object(gate, "prepare") as source:
            self.assertEqual(gate.install(), self.binary)
            self.assertEqual(gate.install(), self.binary)
            self.assertEqual(run.call_count, 1)
            source.assert_not_called()
        self.assertEqual(self.binary.read_bytes(), self.release)
        self.assertEqual(self.binary.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.binary.with_name("LICENSE").read_bytes(), (gate.DATA / "LICENSE").read_bytes())
        notices = self.binary.with_name("THIRD-PARTY-NOTICES.txt")
        self.assertEqual(hashlib.sha256(notices.read_bytes()).hexdigest(), LINUX["notices"]["sha256"])
        self.assertEqual(local.read_bytes(), b"local build")
        self.assertTrue(gate.build_status()["cached"])

    def test_failed_or_invalid_release_leaves_no_install_or_source_fallback(self):
        """GK-6 "Linux release — Follow the existing managed Mac pilot." """
        failure = gate.subprocess.CalledProcessError(22, "curl")
        with patch.object(gate, "prepare") as source:
            with self.serve(b"other"), self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                gate.install()
            with (patch.object(gate.subprocess, "run", side_effect=failure),
                  self.assertRaisesRegex(ValueError, "download failed.*--prebuilt")):
                gate.install()
            self.local.write_bytes(b"other")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                gate.install(self.local)
            source.assert_not_called()
        self.assertFalse(self.binary.parent.exists())

    def test_prebuilt_installs_offline(self):
        """GK-5 "Verify installation, upgrades and rollback without upstream NoMistakes access." """
        with patch.object(gate.subprocess, "run") as run:
            self.assertEqual(gate.install(self.local), self.binary)
            run.assert_not_called()
        self.assertEqual(self.binary.read_bytes(), self.release)

    def test_lifecycle_uses_the_release_binary(self):
        """GK-5 "Verify installation, upgrades and rollback without upstream NoMistakes access." """
        self.addCleanup(os.umask, os.umask(0o077))
        for action in ("activate", "upgrade", "rollback", "deactivate"):
            with (self.subTest(action=action), patch.object(sys, "argv", ["no-mistakes.py", action]),
                  patch.object(gate, "managed") as adapter, patch("builtins.print")):
                adapter.return_value.switch.return_value = {}
                self.assertEqual(gate.main(), 0)
                self.assertEqual(adapter.return_value.switch.call_args.args[4], self.binary)

    def test_existing_local_generation_is_offered_an_upgrade_only(self):
        """GK-8 "Skill compatibility checks — Keep the existing checks." and GK-10 "You should be able to update
        a PStack skill without rebuilding, reinstalling or reactivating Gatekeeper." """
        build = dict(gate.build_status(), tools=dict(git=True), cached=True)
        with patch.object(gate, "optional_git", return_value=None), patch.dict(os.environ, {}, clear=True):
            self.assertEqual(gate.wrapper_offer(build, dict(status="managed", build=LINUX_KEY)), "upgrade")
            self.assertIsNone(gate.wrapper_offer(build, dict(status="managed", build=RELEASE_KEY)))

    def test_skill_edits_keep_the_key_and_new_release_data_selects_the_next_build(self):
        """GK-1 "Prove that changing skills and their Python integration leaves the existing Mac executable
        usable." and GK-10 "You should be able to update a PStack skill without rebuilding, reinstalling or
        reactivating Gatekeeper." """
        copy = self.root / "skill" / SCRIPT.name
        shutil.copytree(SCRIPT.with_suffix(""), copy.with_suffix(""))
        copy.write_text(SCRIPT.read_text() + "\nCHANGED = True\n")
        (copy.with_suffix("") / "managed.py").write_text((SCRIPT.with_suffix("") / "managed.py").read_text() + "\n# changed\n")
        changed = load(copy)
        for system, machine, key in (("Darwin", "arm64", gate.CONTRACT["targets"]["darwin-arm64"]["key"]), ("Linux", "x86_64", RELEASE_KEY)):
            with self.subTest(system=system):
                self.on(system, machine, changed)
                self.assertEqual(changed.build_status()["key"], key)
                self.assertTrue(changed.build_status()["release"])
        manifest = copy.with_suffix("") / "gatekeeper.json"
        release = json.loads(manifest.read_bytes())
        release["version"] = "2.0.0"
        release["targets"]["linux-amd64"]["key"] = "b" * 24
        manifest.write_text(json.dumps(release))
        changed = load(copy)
        self.assertEqual(changed.build_status()["key"], "b" * 24)
        self.assertIn("/gatekeeper-v2.0.0/", changed.release()[1])
        del release["targets"]["linux-amd64"]
        manifest.write_text(json.dumps(release))
        changed = load(copy)
        with patch.object(changed, "prepare", return_value=Path("built")) as source:
            self.assertFalse(changed.build_status()["release"])
            self.assertEqual(changed.install(), Path("built"))
            source.assert_called_once_with()

    def test_other_platforms_build_from_the_retained_source(self):
        """GK-7 "Other platforms — Preserve current support using our retained source." """
        self.on("Linux", "s390x", gate)
        self.assertFalse(gate.build_status()["release"])
        with patch.object(gate, "prepare", return_value=Path("built")) as source:
            self.assertEqual(gate.install(), Path("built"))
            source.assert_called_once_with()
            with self.assertRaisesRegex(ValueError, "matching skill"):
                gate.install(self.local)
        with patch.object(gate.subprocess, "run") as run:
            gate.download(self.root)
            self.assertIn("-fsSL", run.call_args.args[0])
            self.assertRegex(run.call_args.args[0][-1], r"/pstack-builds/releases/download/.*/no-mistakes-" + gate.REV[:8])
            gate.download(self.root, "patch")
            self.assertEqual(run.call_args.args[0][-1], gate.RELEASE + "/anyharness.patch")

    def test_source_build_rejects_a_substituted_patch_before_apply(self):
        self.on("Linux", "aarch64", gate)
        changes = self.root / "anyharness.patch"
        changes.write_bytes(b"substituted")
        with (patch.object(gate, "unpack", return_value=self.root),
              patch.object(gate.subprocess, "run") as run,
              self.assertRaisesRegex(ValueError, "patch SHA-256 mismatch")):
            gate.prepare(self.local, changes)
        run.assert_not_called()
        self.assertFalse(gate.runtime().exists())

    def test_disposable_trial_plans_the_prepared_release(self):
        """GK-6 "Linux release — Follow the existing managed Mac pilot." """
        home = self.root / "pstack-nm-trial"
        trial = home / "repos/trial.git"
        trial.mkdir(parents=True)
        local = self.cache / LINUX_KEY / "no-mistakes"
        local.parent.mkdir(parents=True)
        local.write_bytes(b"local build")
        local.chmod(0o700)
        role = dict(agent="codex", model="m", effort="high")
        models = dict(reviewer=role, builder=role, prose=role, same_model=False)
        info = dict(root=str(self.root), gate=str(trial), head="h", branch="topic", status="trial", policy=None)
        args = argparse.Namespace(endpoint="trial", harness="codex", builder="feature", reuse_docs=False,
                                  coordinate=None, accept=None)
        with patch.dict(os.environ, NM_HOME=str(home)), patch.object(gate.subprocess, "run") as run:
            self.assertFalse(gate.private_plan(args, info, models)["prepared"])
            run.assert_not_called()
            gate.install(self.local)
            args.accept = gate.private_plan(args, info, models)["digest"]
            self.assertEqual(gate.private_plan(args, info, models)["binary"], str(self.binary))
            self.assertEqual(run.call_args.args[0][:2], [self.binary, "pstack-check"])

    def test_active_generation_plans_its_own_binary(self):
        """Current behavior at e102c0e91: a managed plan runs the active generation's binary."""
        home = self.root / "nm/generation"
        active = home / "repos/project.git"
        active.mkdir(parents=True)
        (home / "no-mistakes").write_bytes(b"active")
        (home.parent / "manifest.json").write_text("{}")
        role = dict(agent="codex", model="m", effort="high")
        models = dict(reviewer=role, builder=role, prose=role, same_model=False)
        info = dict(root=str(self.root), gate=str(active), head="h", branch="topic", status="managed", policy=None,
                    build=LINUX_KEY, generation="g", publication={})
        args = argparse.Namespace(endpoint="push", harness="codex", builder="feature", reuse_docs=False,
                                  coordinate=None, accept=None)
        with patch.object(gate.subprocess, "run"):
            args.accept = gate.private_plan(args, info, models)["digest"]
            self.assertEqual(gate.private_plan(args, info, models)["binary"], str(home / "no-mistakes"))


ARM = gate.CONTRACT["targets"]["linux-arm64"]
ARM_URL = gate.RELEASE + "/pstack-gatekeeper-linux-arm64"


class LinuxArm64Release(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.cache = self.root / "cache/pstack/no-mistakes"
        self.release = b"pinned linux arm64 release"
        self.enterContext(patch.dict(ARM["binary"], sha256=hashlib.sha256(self.release).hexdigest()))
        self.binary = self.cache / ARM["key"] / "no-mistakes"

    def on(self, system, machine, module=gate):
        self.enterContext(patch.dict(os.environ, XDG_CACHE_HOME=str(self.root / "cache")))
        self.enterContext(patch.object(module.platform, "system", return_value=system))
        self.enterContext(patch.object(module.platform, "machine", return_value=machine))

    def serve(self, body):
        def curl(argv, **_):
            self.assertEqual(argv[-1], ARM_URL)
            Path(argv[argv.index("-o") + 1]).write_bytes(body)
        return patch.object(gate.subprocess, "run", side_effect=curl)

    def test_both_linux_arm64_names_download_once_then_reuse_offline(self):
        """GL-1 "Automatic platform selection by the existing skill." """
        for machine in ("aarch64", "arm64"):
            with self.subTest(machine=machine):
                shutil.rmtree(self.root / "cache", ignore_errors=True)
                self.on("Linux", machine)
                status = gate.build_status()
                self.assertEqual((status["key"], status["release"], status["cached"]), (ARM["key"], True, False))
                with self.serve(self.release) as run, patch.object(gate, "prepare") as source:
                    self.assertEqual(gate.install(), self.binary)
                    self.assertEqual(run.call_count, 1)
                    source.assert_not_called()
                with patch.object(gate.subprocess, "run") as run, patch.object(gate, "prepare") as source:
                    self.assertEqual(gate.install(), self.binary)
                    run.assert_not_called()
                    source.assert_not_called()
                self.assertEqual(self.binary.read_bytes(), self.release)
                notices = self.binary.with_name("THIRD-PARTY-NOTICES.txt")
                self.assertEqual(hashlib.sha256(notices.read_bytes()).hexdigest(), ARM["notices"]["sha256"])
                self.assertEqual(os.listdir(self.cache), [ARM["key"]])
                self.assertTrue(gate.build_status()["cached"])

    def test_linux_arm64_mismatch_installs_nothing_and_never_builds_source(self):
        """GL-1 "Automatic platform selection by the existing skill." """
        self.on("Linux", "aarch64")
        local = self.root / "pstack-gatekeeper-linux-arm64"
        local.write_bytes(b"other")
        with patch.object(gate, "prepare") as source:
            with self.serve(b"other"), self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                gate.install()
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                gate.install(local)
            source.assert_not_called()
        self.assertFalse(self.binary.parent.exists())

    def test_three_release_targets_and_source_elsewhere(self):
        """GL-2 "I would support macOS ARM64, Linux ARM64 and Linux x86-64 for now." """
        self.assertEqual(set(gate.CONTRACT["targets"]), {"darwin-arm64", "linux-amd64", "linux-arm64"})
        for system, machine, name in (("Darwin", "arm64", "darwin-arm64"), ("Linux", "x86_64", "linux-amd64"),
                                      ("Linux", "aarch64", "linux-arm64"), ("Linux", "arm64", "linux-arm64")):
            with self.subTest(system=system, machine=machine):
                self.on(system, machine)
                url = gate.release()[1]
                self.assertTrue(url.endswith("/pstack-gatekeeper-" + name))
                self.assertEqual(gate.build_status()["key"], gate.CONTRACT["targets"][name]["key"])
        for system, machine in (("Linux", "s390x"), ("Darwin", "x86_64"), ("Windows", "AMD64")):
            with self.subTest(system=system, machine=machine):
                self.on(system, machine)
                self.assertFalse(gate.build_status()["release"])

    def test_skill_text_edit_keeps_the_linux_arm64_cache(self):
        """GL-3 "There should be no separate ARM implementation and no new skill coupling." """
        copy = self.root / "skill" / SCRIPT.name
        shutil.copytree(SCRIPT.with_suffix(""), copy.with_suffix(""))
        copy.write_text(SCRIPT.read_text() + "\nCHANGED = True\n")
        (copy.parent / "SKILL.md").write_text("changed skill text\n")
        self.on("Linux", "aarch64")
        with self.serve(self.release):
            gate.install()
        changed = load(copy)
        self.on("Linux", "aarch64", changed)
        self.assertEqual(changed.build_status()["key"], ARM["key"])
        with patch.object(changed.subprocess, "run") as run, patch.object(changed, "prepare") as source:
            self.assertEqual(changed.install(), self.binary)
            run.assert_not_called()
            source.assert_not_called()
        self.assertEqual(os.listdir(self.cache), [ARM["key"]])

    def test_preparing_in_a_disposable_home_leaves_other_state_unchanged(self):
        """GL-4 "Keep my live registration unchanged and leave Workshop to the other conversation." """
        self.enterContext(patch.dict(os.environ, HOME=str(self.root / "home"), XDG_STATE_HOME=str(self.root / "state")))
        managed = gate.managed()
        state = managed.location(dict(main=str(self.root / "project")))
        self.assertTrue(state.is_relative_to(self.root / "state"))
        registration = managed.generation(state, "abcd1234").parent / "manifest.json"
        registration.parent.mkdir(parents=True)
        registration.write_text('{"revision": "live"}')
        other = self.cache / LINUX_KEY / "no-mistakes"
        other.parent.mkdir(parents=True)
        other.write_bytes(b"other build")
        before = {path: path.read_bytes() for path in (registration, other)}
        self.on("Linux", "aarch64")
        with self.serve(self.release):
            gate.install()
        self.assertEqual({path: path.read_bytes() for path in before}, before)
        self.assertEqual(sorted(os.listdir(self.cache)), sorted([ARM["key"], LINUX_KEY]))


FAKE = """from pathlib import Path
REV = "{rev}"
SHA256 = "{sha}"
LOG = Path(__file__).with_suffix(".log")


def runtime():
    return Path("{local}")


def note(step):
    with LOG.open("a") as log:
        log.write(step)


def prepare(archive):
    note("prepare ")


def install():
    note("install ")
"""
RELEASE = """

def release():
    return Path("{build}"), None, None
"""


class UpgradeCheck(unittest.TestCase):
    """GK-5 "Verify installation, upgrades and rollback without upstream NoMistakes access." """

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.enterContext(patch.object(build, "retained_source", return_value=self.root / "retained.tar.gz"))
        self.trip = self.enterContext(patch.object(upgrade, "round_trip"))
        self.enterContext(patch("builtins.print"))

    def wrapper(self, name, local, release=None, rev="a" * 40, sha="source"):
        path = self.root / (name + ".py")
        path.write_text(FAKE.format(rev=rev, sha=sha, local=local) + (RELEASE.format(build=release) if release else ""))
        path.with_suffix(".log").touch()
        return path

    def check(self, prior, candidate):
        with patch.object(upgrade, "base_wrapper", return_value=prior):
            result = upgrade.check(self.root, "b" * 40, candidate)
        if self.trip.called:
            for install in self.trip.call_args.kwargs["releases"]:
                install()
        return result, prior.with_suffix(".log").read_text(), candidate.with_suffix(".log").read_text()

    def test_source_build_to_this_linux_release_is_a_change(self):
        prior = self.wrapper("prior", LINUX_KEY, rev=gate.REV, sha=gate.SHA256)
        with (patch.object(gate.platform, "system", return_value="Linux"),
              patch.object(gate.platform, "machine", return_value="x86_64"),
              patch.dict(os.environ, XDG_CACHE_HOME=str(self.root / "cache")),
              patch.object(upgrade, "base_wrapper", return_value=prior)):
            result = upgrade.check(self.root, "b" * 40, SCRIPT)
        self.assertEqual((result["status"], result["previous_build"], result["candidate_build"]),
                         ("passed", LINUX_KEY, RELEASE_KEY))
        self.assertEqual(self.trip.call_args.args[2:], ((gate.REV, LINUX_KEY), (gate.REV, RELEASE_KEY)))
        self.assertEqual([install.__name__ for install in self.trip.call_args.kwargs["releases"]], ["install"])
        self.assertEqual(prior.with_suffix(".log").read_text(), "prepare ")

    def test_old_wrapper_keeps_its_source_build_and_the_candidate_installs_its_release(self):
        result, prior, candidate = self.check(self.wrapper("prior", "local"), self.wrapper("candidate", "local", "pinned"))
        self.assertEqual((result["previous_build"], result["candidate_build"]), ("local", "pinned"))
        self.assertEqual((prior, candidate), ("prepare ", "install "))

    def test_release_to_a_later_source_build_installs_the_prior_release(self):
        result, prior, candidate = self.check(self.wrapper("prior", "local", "pinned"), self.wrapper("candidate", "later", "later"))
        self.assertEqual((result["previous_build"], result["candidate_build"]), ("pinned", "later"))
        self.assertEqual((prior, candidate), ("prepare install ", ""))

    def test_release_to_a_later_release_installs_both(self):
        _, prior, candidate = self.check(self.wrapper("prior", "local", "pinned"), self.wrapper("candidate", "later", "next"))
        self.assertEqual((prior, candidate), ("prepare install ", "install "))

    def test_same_managed_build_skips_the_round_trip(self):
        result, prior, _ = self.check(self.wrapper("prior", "local", "pinned"), self.wrapper("candidate", "other", "pinned"))
        self.assertEqual((result["status"], prior), ("unchanged", ""))
        self.trip.assert_not_called()


class RoundTripReleases(unittest.TestCase):
    def test_round_trip_installs_the_named_releases_first(self):
        """GK-5 "Verify installation, upgrades and rollback without upstream NoMistakes access." """
        with self.assertRaisesRegex(RuntimeError, "installed"):
            upgrade.round_trip(None, None, None, None, releases=[Mock(side_effect=RuntimeError("installed"))])


if __name__ == "__main__":
    unittest.main()
