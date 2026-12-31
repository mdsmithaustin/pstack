"""Attended gate switch in both directions: wrapper responses at each step."""
import os
from pathlib import Path
import shutil
import sqlite3
import unittest

import test_managed_gate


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
