"""Plan receipts: what plan.py leaves for the grader, and how the grader finds it in the lead's tool results."""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLAN = ROOT / "skills" / "poteto-mode" / "scripts" / "plan.py"
MANIFEST = json.loads((PLAN.parents[1] / "routes.json").read_text(encoding="utf-8"))
ENV = "PSTACK_PLAN_RECEIPTS"
EVIDENCE = {"consequence": "text path untouched, read __main__.py", "reach": "one entry point, found by grep",
            "uncertainty": "the request states the flag and output", "complexity": "git log shows one commit on the file",
            "reversibility": "additive flag, a revert restores it"}
LEVELS = {"lightweight": {}, "standard": {"reach": "material:three callers"},
          "intensive": {"consequence": "material:writes the store", "uncertainty": "unknown"}}


def facts(route):
    levels = {name: f"low:{text}" for name, text in EVIDENCE.items()} | LEVELS[route]
    return [part for name, value in levels.items() for part in (f"--{name}", value)]


def run_plan(args, receipts=None, cwd=None):
    env = {key: value for key, value in os.environ.items() if key != ENV}
    if receipts is not None:
        env[ENV] = str(receipts)
    return subprocess.run([sys.executable, str(PLAN), *args], capture_output=True, text=True, env=env, cwd=cwd)


def first_step(playbook):
    text = (PLAN.parents[1] / "playbooks" / f"{playbook}.md").read_text(encoding="utf-8")
    return next((m.group(1) for m in re.finditer(r"^(\d+)\. ", text, re.M)), None)


def printing_calls(project):
    """One argv per kind of call that prints a plan or a step: every playbook and route, --json, pending, and --step."""
    calls = []
    for playbook, entry in sorted(MANIFEST["playbooks"].items()):
        base, step = [playbook, "--project", str(project)], first_step(playbook)
        if entry.get("tiered"):
            for route in MANIFEST["routes"]:
                calls += [[*base, "--harness", "claude-code", *facts(route)], [*base, "--json", *facts(route)],
                          [playbook, "--step", step, "--route", route, "--harness", "codex"]]
            calls += [[*base, "--harness", "hermes"], [*base, "--json"]]
        else:
            calls += [[*base, "--harness", "claude-code"], [*base, "--json"], *([[playbook, "--step", step]] if step else [])]
    return calls


USAGE_ERRORS = [["feature", "--consequence", "high"], ["feature", "--consequence", "low:x", "--consequence", "low:y"],
                ["feature", "--route", "standard"], ["feature", "--step", "1", "--json"], ["no-such-playbook"],
                ["feature", "--step", "1"], ["feature", "--step", "99", "--route", "standard"], ["feature", "--bogus"],
                ["feature", *facts("standard"), "--raise-to", "lightweight", "--reason", "smaller"],
                ["babysit", "--reach", "low:one caller found by grep"], []]


def receipts_in(directory):
    return sorted(path for path in Path(directory).iterdir() if not path.name.startswith("."))


class PlanScriptLeavesReceipts(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        self.project = self.tmp / "project"
        self.project.mkdir()
        self.receipts = self.tmp / "plan-receipts"
        self.receipts.mkdir()

    def test_the_variable_never_changes_what_a_call_prints_or_its_status(self):
        for args in [*printing_calls(self.project), ["feature", "--help"], *USAGE_ERRORS]:
            with self.subTest(args=args):
                unset, receipted = run_plan(args), run_plan(args, self.receipts)
                self.assertEqual((receipted.stdout, receipted.stderr, receipted.returncode),
                                 (unset.stdout, unset.stderr, unset.returncode))

    def test_each_printing_call_leaves_one_receipt_of_what_it_printed(self):
        for args in printing_calls(self.project):
            with self.subTest(args=args):
                before = set(receipts_in(self.receipts))
                done = run_plan(args, self.receipts)
                self.assertIn(done.returncode, (0, 3), done.stderr)
                [path] = set(receipts_in(self.receipts)) - before
                receipt = json.loads(path.read_text(encoding="utf-8"))
                step = int(args[args.index("--step") + 1]) if "--step" in args else None
                plan = None if step else json.loads(run_plan([*args, "--json"] if "--json" not in args else args).stdout)
                self.assertEqual(receipt, {
                    "schema": 1, "id": path.stem, "wall_ns": receipt["wall_ns"], "pid": receipt["pid"],
                    "kind": "step" if step else "plan", "playbook": args[0], "step": step,
                    "route": args[args.index("--route") + 1] if "--route" in args else plan["route"] if plan else None,
                    "json": "--json" in args, "exit": done.returncode, "stdout": done.stdout.removesuffix("\n"),
                    "stdout_sha256": hashlib.sha256(done.stdout.removesuffix("\n").encode()).hexdigest()})
                self.assertRegex(path.name, rf"^{receipt['wall_ns']:020d}-{receipt['pid']}-[0-9a-f]{{8}}\.json$")

    def test_help_and_usage_errors_leave_no_receipt(self):
        for args in [["feature", "--help"], ["-h"], *USAGE_ERRORS]:
            with self.subTest(args=args):
                self.assertFalse(run_plan(args, self.receipts).stdout.startswith(("playbook: ", "{")))
                self.assertEqual(receipts_in(self.receipts), [])
        self.assertEqual(list(self.receipts.iterdir()), [])

    def test_an_unset_empty_or_missing_directory_writes_nothing_and_says_nothing(self):
        args = ["feature", "--harness", "claude-code", "--project", str(self.project), *facts("standard")]
        expected = run_plan(args)
        for value in ("", str(self.tmp / "absent")):
            with self.subTest(value=value):
                done = run_plan(args, value)
                self.assertEqual((done.stdout, done.stderr, done.returncode), (expected.stdout, expected.stderr, expected.returncode))
        self.assertFalse((self.tmp / "absent").exists())
        self.assertEqual(receipts_in(self.receipts), [])

    def test_fifty_parallel_calls_leave_fifty_valid_receipts(self):
        args = ["feature", "--harness", "claude-code", "--project", str(self.project), *facts("lightweight")]
        with ThreadPoolExecutor(max_workers=50) as pool:
            done = list(pool.map(lambda _: run_plan(args, self.receipts), range(50)))
        self.assertEqual({d.returncode for d in done}, {0})
        found = [json.loads(path.read_text(encoding="utf-8")) for path in receipts_in(self.receipts)]
        self.assertEqual(len(found), 50)
        self.assertEqual(len({r["id"] for r in found}), 50)
        self.assertEqual({r["stdout"] + "\n" for r in found}, {d.stdout for d in done})
        self.assertEqual(sorted(path.name for path in self.receipts.iterdir() if path.name.startswith(".")), [])

    @unittest.skipIf(os.geteuid() == 0, "root writes through directory permissions")
    def test_an_unwritable_directory_gives_one_notice_and_the_same_output_and_status(self):
        args = ["feature", "--harness", "claude-code", "--project", str(self.project)]
        expected = run_plan(args)
        self.receipts.chmod(0o500)
        self.addCleanup(self.receipts.chmod, 0o700)
        done = run_plan(args, self.receipts)
        self.assertEqual((done.stdout, done.returncode), (expected.stdout, expected.returncode))
        self.assertEqual(done.stderr, expected.stderr + "plan.py: receipt not written: Permission denied\n")
        self.assertEqual(list(self.receipts.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
