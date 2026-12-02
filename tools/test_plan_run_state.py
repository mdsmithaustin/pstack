import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills/poteto-mode/scripts/plan.py"
EVIDENCE = {"consequence": "no data or auth path", "reach": "one caller by grep", "uncertainty": "spec has an example",
            "complexity": "two commits on file", "reversibility": "one revert undoes it"}


def facts(**levels):
    merged = {**{name: f"low:{text}" for name, text in EVIDENCE.items()}, **levels}
    return [part for name, value in merged.items() for part in (f"--{name}", value)]


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)


def steps(*args):
    return json.loads(run(*args, "--json").stdout)["steps"]


class RunState(unittest.TestCase):
    def test_every_opening_item_records_the_run_state_after_the_budget(self):
        for args in (("feature",), ("feature", *facts()), ("investigation",), ("babysit",)):
            with self.subTest(args=args[:1], facts=len(args) > 1):
                lines = run(*args, "--harness", "claude-code").stdout.split("\n")
                at = next(index for index, line in enumerate(lines) if line.startswith("   budget: "))
                self.assertTrue(lines[at + 1].startswith("   run state: attended or unattended"), lines[at + 1])
                for check in ("your brief says so", "`NO_MISTAKES_GATE`", "`.no-mistakes.yaml`", "`git remote get-url no-mistakes`",
                              "references/gated-publish.md in full first", "a playbook that names a branch keeps it"):
                    self.assertIn(check, lines[at + 1])


class HarnessNote(unittest.TestCase):
    NOTE = "plan.py: no --harness given"

    def test_the_run_state_says_what_to_do_when_the_worktree_cannot_be_made(self):
        text = run("bug-fix", *facts(), "--harness", "codex").stdout
        self.assertIn("If `git worktree add` fails and the checkout holds no unrelated changes, branch off trunk there.", text)

    def test_a_plan_without_a_harness_says_so_on_stderr_only(self):
        for args in (("investigation",), ("investigation", "--step", "1")):
            with self.subTest(args=args):
                done = run(*args)
                self.assertEqual(done.returncode, 0)
                self.assertIn(self.NOTE, done.stderr)
                self.assertNotIn(self.NOTE, done.stdout)

    def test_a_named_harness_json_output_or_a_usage_error_prints_no_note(self):
        for args in (("investigation", "--harness", "other"), ("investigation", "--json"), ("nope",)):
            with self.subTest(args=args):
                self.assertNotIn(self.NOTE, run(*args).stderr)

    def test_a_full_plan_that_cannot_render_prints_no_harness_note(self):
        mode = SCRIPT.parent.parent
        with tempfile.TemporaryDirectory() as directory:
            install = Path(directory)
            script = install / "scripts" / "plan.py"
            script.parent.mkdir()
            shutil.copyfile(SCRIPT, script)
            playbook = install / "playbooks" / "feature.md"
            playbook.parent.mkdir()
            shutil.copyfile(mode / "playbooks" / playbook.name, playbook)
            manifest = json.loads((mode / "routes.json").read_text())
            del manifest["playbooks"]["feature"]["lightweight_worklist"][0]["covers"]
            (install / "routes.json").write_text(json.dumps(manifest))

            done = subprocess.run(
                [sys.executable, str(script), "feature", *facts()],
                cwd=install, capture_output=True, text=True,
            )
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(done.stdout, "")
        self.assertNotIn(self.NOTE, done.stderr)


class LowEvidence(unittest.TestCase):
    def test_one_named_word_beside_filler_counts_as_unknown(self):
        for thin in ("checked banana", "verified parser", "tested it ok", "parser.py", "src/cli.py", "cli.py:42", "no-data-path"):
            with self.subTest(evidence=thin):
                done = json.loads(run("bug-fix", *facts(consequence=f"low:{thin}"), "--json").stdout)
                self.assertEqual(done["facts"]["consequence"]["level"], "unknown")
                self.assertEqual(done["route"], "standard")

    def test_two_named_words_stay_low(self):
        done = json.loads(run("bug-fix", *facts(consequence="low:checked parser callers"), "--json").stdout)
        self.assertEqual(done["route"], "lightweight")


class RouteText(unittest.TestCase):
    def test_the_lightweight_banner_names_what_routes_still_requires_before_a_push(self):
        text = run("feature", "--step", "9", "--route", "lightweight", "--harness", "claude-code").stdout
        self.assertIn("references/routes.md still requires the `deslop` trigger. For a PR, it also requires the skills Opening a PR names", text)

    def test_bug_fix_loads_the_root_cause_principle_off_the_lightweight_route(self):
        self.assertIn("principle-fix-root-causes", steps("bug-fix", *facts(reach="material:12 callers"))[1]["loads"])
        self.assertEqual(steps("bug-fix", *facts())[1]["loads"], [])


if __name__ == "__main__":
    unittest.main()
