import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills/poteto-mode/scripts/plan.py"
def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)


def steps(*args):
    return json.loads(run(*args, "--json").stdout)["steps"]


class RunState(unittest.TestCase):
    def test_every_opening_item_records_the_run_state_after_the_budget(self):
        for args in (("feature",), ("investigation",), ("babysit",)):
            with self.subTest(args=args):
                lines = run(*args, "--harness", "claude-code").stdout.split("\n")
                at = next(index for index, line in enumerate(lines) if line.startswith("   budget: "))
                self.assertTrue(lines[at + 1].startswith("   run state: attended or unattended"), lines[at + 1])
                for check in ("your brief says so", "`NO_MISTAKES_GATE`", "`.no-mistakes.yaml`", "`git remote get-url no-mistakes`",
                              "references/gated-publish.md in full first", "a playbook that names a branch keeps it"):
                    self.assertIn(check, lines[at + 1])


class HarnessNote(unittest.TestCase):
    NOTE = "plan.py: no --harness given"

    def test_the_run_state_says_what_to_do_when_the_worktree_cannot_be_made(self):
        text = run("bug-fix", "--harness", "codex").stdout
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
            del manifest["gates"][0]["when"]
            (install / "routes.json").write_text(json.dumps(manifest))

            done = subprocess.run(
                [sys.executable, str(script), "feature"],
                cwd=install, capture_output=True, text=True,
            )
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(done.stdout, "")
        self.assertNotIn(self.NOTE, done.stderr)


class StepLoads(unittest.TestCase):
    def test_bug_fix_loads_the_root_cause_principle(self):
        self.assertIn("principle-fix-root-causes", steps("bug-fix")[1]["loads"])


if __name__ == "__main__":
    unittest.main()
