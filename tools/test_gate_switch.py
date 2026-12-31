"""Attended gate switch in both directions: skill procedure and wrapper responses at each step."""
import os
from pathlib import Path
import shutil
import sqlite3
import unittest

import test_managed_gate

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "skills/setup-pstack/references/managed-no-mistakes.md"
GATEKEEPER = ROOT / "skills/gatekeeper/SKILL.md"
SETUP = ROOT / "skills/setup-pstack/SKILL.md"
OFFERS = ROOT / "skills/poteto-mode/references/wrapper-offers.md"


def section():
    return REFERENCE.read_text().split("## Switch gates\n", 1)[1]


class Procedure(unittest.TestCase):
    def test_one_attended_procedure_reached_only_by_explicit_switch(self):
        """AM-1 "Proceed on with the simplified attended migration workflow in both directions through the existing skills."
        AM-21 "Obtain confirmation." Both skills reach the same section, offers stay planning-only, never unattended."""
        anchor = "references/managed-no-mistakes.md#switch-gates"
        self.assertIn("explicit request to switch gates", SETUP.read_text())
        self.assertIn(anchor, SETUP.read_text())
        gatekeeper = GATEKEEPER.read_text()
        self.assertIn("explicit request to switch", gatekeeper)
        self.assertIn("`<installed skills root>/setup-pstack/references/managed-no-mistakes.md`", gatekeeper)
        self.assertNotIn("](../setup-pstack/", gatekeeper)
        self.assertIn("steps 1 to 3 of [Switch gates](../../setup-pstack/" + anchor, OFFERS.read_text())
        self.assertIn("An offer never switches.", OFFERS.read_text())
        self.assertIn("in either direction", section())
        self.assertIn("Never switch inside a gate, sandbox, delegated task or unattended run.", section())

    def test_inspect_confirm_and_switch(self):
        """AM-3 "Confirm the repository is idle."
        AM-4 "Preview the switch and explain the loss of daemon history."
        AM-5 "Obtain confirmation."
        AM-9 "Never transfer review credit."
        AM-12 "Stop before removing a gate if any work could be lost, a run is still active, or ownership is uncertain."
        """
        inspect, rest = section().split("%ask once")
        confirm, operations = rest.split("5. **", 1)
        for check in ('"$stock" runs --limit 0', '"$stock" axi status --branch', "worktree list --porcelain",
                      "refs/heads refs/remotes/origin",
                      "daemon history does not carry over", "Review credit never transfers", "Stop here for planning"):
            self.assertIn(check, inspect)
        self.assertNotIn('"$stock" eject', inspect)
        self.assertNotIn("--accept", inspect)
        self.assertIn("decline or silence", confirm)
        self.assertIn("Repeat steps 1 and 2", confirm)
        self.assertLess(operations.index('"$stock" eject'), operations.index("activate --accept"))
        self.assertLess(operations.index("deactivate --accept"), operations.index('"$stock" init --skip-user-skill'))
        self.assertIn("stop or uninstall the stock daemon", operations)
        self.assertNotIn("stop --force", section())

    def test_recovery_depends_on_observed_owner(self):
        """AM-8 "If something fails, stop and explain how to recover."
        AM-14 "Verify the handoff and recovery after interruption before enabling a live switch."
        """
        recovery = section().split("If any step fails, stop.", 1)[1]
        for condition in ("old gate remains", "none is registered", "new gate is present", "disagreement"):
            self.assertIn(condition, recovery)
        self.assertIn("its own preview and confirmation", recovery)


@unittest.skipUnless(os.name == "posix", "Local registration uses the POSIX daemon lock")
class RoundTrip(unittest.TestCase):
    def setUp(self):
        f = test_managed_gate.ManagedGate()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.f = f
        bin_dir = f.root / "bin"
        bin_dir.mkdir()
        (bin_dir / "no-mistakes").touch(mode=0o700)
        f.env["PATH"] = str(bin_dir) + os.pathsep + f.env["PATH"]
        self.main = f.repo
        self.linked = f.root / "linked"
        f.git("worktree", "add", "-qb", "feature", str(self.linked))

    def stock_init(self, name):
        gate = self.f.root / ".no-mistakes/repos" / name
        self.f.git("init", "--bare", "-q", str(gate))
        for hook in ("pre-receive", "post-receive"):
            (gate / "hooks" / hook).touch(mode=0o700)
        self.f.git("remote", "add", "no-mistakes", str(gate))
        return gate

    def stock_eject(self, gate):
        self.f.git("remote", "remove", "no-mistakes")
        shutil.rmtree(gate)

    def owners(self):
        """AM-7 "Verify ownership across linked worktrees." Both checkouts name one owner."""
        seen = []
        for checkout in (self.main, self.linked):
            self.f.repo = checkout
            info = self.f.call("readiness")
            seen.append((info["status"], info.get("gate")))
        self.f.repo = self.main
        self.assertEqual(seen[0], seen[1])
        return seen[0]

    def test_switch_to_managed_and_back_to_stock(self):
        """AM-6 "Remove the existing gate and activate the replacement." AM-18, AM-19 in both directions."""
        f = self.f
        gate = self.stock_init("original.git")
        self.assertEqual(self.owners(), ("upstream", str(gate)))
        before = f.config.read_bytes()
        self.assertEqual(f.call("activate", code=2)["route"], "hold")
        self.assertEqual(f.config.read_bytes(), before)
        self.stock_eject(gate)
        self.assertEqual(self.owners()[0], "off")
        f.change("activate")
        status, owner = self.owners()
        self.assertEqual((status, Path(owner).parents[1]), ("managed", f.owner()))
        self.assertEqual(f.call("activate")["status"], "unchanged")

        db = sqlite3.connect(f.owner() / "state.sqlite")
        self.addCleanup(db.close)
        db.execute("INSERT INTO runs VALUES (1,'feature','running',0,NULL,'start','edit',NULL,NULL)")
        db.commit()
        routes = f.config.read_bytes()
        self.assertIn("run 1 on 'feature'", f.call("deactivate", code=2)["reason"])
        self.assertEqual(f.config.read_bytes(), routes)
        db.execute("DELETE FROM runs")
        db.commit()
        preview = f.call("deactivate")
        f.git("config", "test.changed", "yes")
        f.call("deactivate", "--accept", preview["digest"], code=2)
        self.assertEqual(self.owners()[0], "managed")
        f.git("config", "--unset", "test.changed")
        self.assertEqual(f.change("deactivate")["status"], "off")
        self.assertEqual(self.owners()[0], "off")
        fresh = self.stock_init("fresh.git")
        self.assertEqual(self.owners(), ("upstream", str(fresh)))


if __name__ == "__main__":
    unittest.main()
