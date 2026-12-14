import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UNUSED = ROOT / "tools/unused-skills.py"


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


unused = load(UNUSED, "unused_skills")


class Mentions(unittest.TestCase):
    def test_code_bold_slash_and_path_forms_count(self):
        for text in ("Call the Skill tool with `how`.", "the **how** skill", "run /how first", "run $how first", "see ../how/SKILL.md", '"how",'):
            with self.subTest(text=text):
                self.assertTrue(unused.mentions("how", text))

    def test_plain_words_and_longer_names_do_not_count(self):
        for text in ("how does this work", "`how-to`", "/however", "$however", "showhow/"):
            with self.subTest(text=text):
                self.assertFalse(unused.mentions("how", text))


class UnusedSkills(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        for name in ("alpha", "beta", "gamma"):
            (self.root / "skills" / name).mkdir(parents=True)
            (self.root / "skills" / name / "SKILL.md").write_text(f"# {name}\n")
        (self.root / "agents").mkdir()
        (self.root / "evals/promises").mkdir(parents=True)
        (self.root / "evals/promises/ledger.json").write_text(json.dumps(
            {"promises": {"p": {"owners": ["skills/gamma/SKILL.md"]}}}))
        (self.root / "skills/beta/SKILL.md").write_text("Call the Skill tool with `alpha`.\n")

    def rows(self):
        return unused.report(self.root)

    def test_a_skill_another_skill_loads_is_in_use(self):
        row = self.rows()["alpha"]
        self.assertEqual((row["loaded_by"], row["candidate"], row["index_only"]), (1, False, False))

    def test_a_skill_nothing_loads_or_promises_is_a_candidate(self):
        self.assertTrue(self.rows()["beta"]["candidate"])

    def test_a_promised_skill_nothing_loads_is_index_only(self):
        row = self.rows()["gamma"]
        self.assertEqual((row["candidate"], row["index_only"], row["promises"]), (False, True, 1))

    def test_a_corpus_keeps_a_skill_off_the_candidate_list(self):
        (self.root / "evals/beta").mkdir()
        self.assertFalse(self.rows()["beta"]["candidate"])

    def test_the_report_never_fails_the_build(self):
        done = subprocess.run([sys.executable, str(UNUSED), "--root", str(self.root)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0)
        self.assertIn("beta: candidate", done.stdout)
        self.assertIn("gamma: index only", done.stdout)
        self.assertIn("This report gates nothing.", done.stdout)


if __name__ == "__main__":
    unittest.main()
