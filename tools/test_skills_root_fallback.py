"""Shipped commands that name PSTACK_SKILLS_ROOT still run when it is unset, by falling back to the owning skill's base directory."""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / "skills"
FALLBACK = re.compile(r"\$\{\{?PSTACK_SKILLS_ROOT:-(<([^>]+)>/\.\.)\}\}?(/[^\"\s`\\]*)")
SHIPPED = {".md", ".json", ".py", ".ts", ".sh"}


def shipped_files():
    return [path for path in sorted(SKILLS.rglob("*"))
            if path.is_file() and path.suffix in SHIPPED and "node_modules" not in path.parts]


def fallbacks():
    """Each fallback as (file, owning skill, default word, placeholder, path after the root)."""
    found = []
    for path in shipped_files():
        owner = path.relative_to(SKILLS).parts[0]
        found += [(path, owner, *match) for match in FALLBACK.findall(path.read_text(encoding="utf-8"))]
    return found


def env(**values):
    return {name: value for name, value in os.environ.items() if not name.startswith("PSTACK_")} | values


def expand(word, tail, **values):
    """What /bin/sh makes of the fallback as written, before an agent fills the placeholder."""
    return subprocess.run(["/bin/sh", "-c", f'printf %s "${{PSTACK_SKILLS_ROOT:-{word}}}{tail}"'],
                          capture_output=True, text=True, env=env(**values))


class SkillsRootFallback(unittest.TestCase):
    def test_no_shipped_command_requires_the_root(self):
        required = [path.relative_to(ROOT).as_posix() for path in shipped_files()
                    if "PSTACK_SKILLS_ROOT:?" in path.read_text(encoding="utf-8")]
        self.assertEqual(required, [])

    def test_each_fallback_names_the_skill_that_owns_the_file(self):
        written = sum(path.read_text(encoding="utf-8").count("PSTACK_SKILLS_ROOT:-") for path in shipped_files())
        self.assertGreater(written, 20)
        self.assertEqual(len(fallbacks()), written)
        for path, owner, _, base, _ in fallbacks():
            with self.subTest(file=path.relative_to(ROOT).as_posix(), base=base):
                self.assertEqual(base, f"{owner} base directory")

    def test_each_fallback_runs_as_written_when_the_root_is_set(self):
        for path, _, word, _, tail in fallbacks():
            with self.subTest(file=path.relative_to(ROOT).as_posix(), tail=tail):
                done = expand(word, tail, PSTACK_SKILLS_ROOT="/installed")
                self.assertEqual((done.returncode, done.stderr), (0, ""))
                self.assertEqual(done.stdout, "/installed" + tail)

    def test_each_filled_fallback_names_a_file_with_the_root_unset(self):
        for path, owner, _, _, tail in fallbacks():
            if "{" in tail:
                continue
            with self.subTest(file=path.relative_to(ROOT).as_posix(), tail=tail):
                done = expand(f"{SKILLS / owner}/..", tail)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertTrue(Path(done.stdout).is_file(), done.stdout)

    def test_the_persona_brief_runs_from_another_directory_with_the_root_unset(self):
        doc = (SKILLS / "pstack-harness/references/named-roles.md").read_text(encoding="utf-8")
        command = next(line for line in re.findall(r"```sh\n(.*?)\n```", doc, re.DOTALL) if "subagents.py\" brief" in line)
        with tempfile.TemporaryDirectory() as tmp:
            installed = Path(tmp) / "installed skills"
            installed.symlink_to(SKILLS, target_is_directory=True)
            elsewhere = Path(tmp) / "elsewhere"
            elsewhere.mkdir()
            filled = command.replace("<pstack-harness base directory>", str(installed / "pstack-harness"))
            required = filled.replace("${PSTACK_SKILLS_ROOT:-" + str(installed / "pstack-harness") + "/..}", "${PSTACK_SKILLS_ROOT:?}")
            done = subprocess.run(["/bin/sh", "-c", filled], capture_output=True, text=True, cwd=elsewhere, env=env())
            old = subprocess.run(["/bin/sh", "-c", required], capture_output=True, text=True, cwd=elsewhere, env=env())
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Comment Sicko", done.stdout)
        self.assertNotEqual(old.returncode, 0)
        self.assertIn("PSTACK_SKILLS_ROOT", old.stderr)


if __name__ == "__main__":
    unittest.main()
