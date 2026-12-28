from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent

GENERATED = (
    "skills-lock.json",
    ".audit/run/decisions.tsv",
    ".audit/run/brief.md",
    ".audit/run/plan.md",
    ".audit/run/research.md",
    ".audit/run/workshop/design.json",
    ".audit/run/review.md",
    "decisions.tsv",
    "children.tsv",
    ".claude/scheduled_tasks.lock",
    ".claude/scheduled_tasks.json",
    ".claude/routines/.state/run.json",
    ".claude/worktrees/run/source.py",
    ".claude/checkpoints/checkpoint.json",
    ".claude/mailbox/message.json",
    ".claude/agent-registry.json",
    ".claude/agent-memory-local",
    ".claude/first-run",
    ".claude/assistant-daemon-state.json",
    "fixtures/project/.claude/mailbox/message.json",
)

MAINTAINED = (
    ".agents/pstack-models.md",
    ".agents/automations/benny.md",
    ".claude/settings.json",
    ".claude/agents/reviewer.md",
    ".skill-ci.toml",
    "docs/research/methodology.md",
    "docs/guide/migration-plan.md",
    "examples/decisions.tsv",
    "examples/children.tsv",
    "examples/skills-lock.json",
    "examples/.agents/skills/SKILL.md",
    "agent/source.py",
    "skills/unslop/SKILL.md",
    "tools/check.py",
)


class GeneratedArtifactsStayOutOfGit(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.directory.cleanup)
        self.repo = Path(self.directory.name)
        subprocess.run(["git", "init", "--template=", "-q", str(self.repo)], check=True)
        shutil.copyfile(ROOT / ".gitignore", self.repo / ".gitignore")

    def test_generated_files_are_ignored_and_maintained_files_are_trackable(self) -> None:
        for paths, expected in ((GENERATED, 0), (MAINTAINED, 1)):
            for path in paths:
                with self.subTest(path=path):
                    target = self.repo / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text("fixture\n", encoding="utf-8")
                    result = subprocess.run(
                        ["git", "-c", "core.excludesFile=/dev/null", "check-ignore",
                         "--no-index", "-q", path],
                        cwd=self.repo, capture_output=True,
                    )
                    self.assertEqual(result.returncode, expected, result.stderr.decode())

        inventory = subprocess.run(
            ["git", "-c", "core.excludesFile=/dev/null", "ls-files", "--others",
             "--exclude-standard", "-z"],
            cwd=self.repo, check=True, capture_output=True, text=True,
        ).stdout.rstrip("\0").split("\0")
        self.assertEqual(sorted(inventory), sorted((".gitignore", *MAINTAINED)))

    def test_local_exclusions_in_a_project_without_shared_rules(self) -> None:
        (self.repo / ".gitignore").unlink()
        for rule, pattern in ((".git/info/exclude", "/.audit/"), (".audit/.gitignore", "*")):
            with self.subTest(rule=rule):
                exclude = self.repo / rule
                exclude.parent.mkdir(parents=True, exist_ok=True)
                exclude.write_text(pattern + "\n")
                brief = self.repo / ".audit/export/brief.md"
                brief.parent.mkdir(parents=True, exist_ok=True)
                brief.write_text("Revision 3")
                subprocess.run(["git", "-c", "core.excludesFile=/dev/null", "check-ignore",
                                "-q", ".audit/export/brief.md"], cwd=self.repo, check=True)
                subprocess.run(["git", "-c", "core.excludesFile=/dev/null", "add", "-A"],
                               cwd=self.repo, check=True)
                self.assertEqual(subprocess.check_output(["git", "ls-files"], cwd=self.repo), b"")
                exclude.unlink()

    def test_private_handoff_between_worktrees_without_a_remote(self) -> None:
        def git(cwd, *args):
            return subprocess.check_output(
                ["git", "-c", "core.excludesFile=/dev/null", "-c", "commit.gpgSign=false",
                 "-c", "user.name=Fixture", "-c", "user.email=fixture", *args],
                cwd=cwd, text=True,
            )

        git(self.repo, "add", ".gitignore")
        git(self.repo, "commit", "-qm", "Ignore task records")
        owner = self.repo / "owner"
        git(self.repo, "worktree", "add", "-q", "--detach", owner)
        brief = Path(".audit/export/brief.md")
        source = self.repo / brief
        source.parent.mkdir(parents=True)
        accepted = "Accepted revision 3. Export headers even for zero rows."
        source.write_text(accepted)
        self.assertFalse((owner / brief).exists())
        (owner / brief).parent.mkdir(parents=True)
        shutil.copyfile(source, owner / brief)
        self.assertEqual((owner / brief).read_text(), accepted)
        self.assertEqual(git(owner, "check-ignore", str(brief)).strip(), str(brief))
        subprocess.run(
            ["bash", ROOT / "skills/show-me-your-work/scripts/log.sh",
             brief.parent / "decisions.tsv", "review", "keep headers", "empty exports",
             brief, "confirmed"],
            cwd=owner, check=True,
        )
        self.assertTrue((owner / brief.parent / "decisions.tsv").is_file())
        (owner / "README.md").write_text("Empty exports include headers.")
        git(owner, "add", "-A")
        self.assertEqual(git(owner, "diff", "--cached", "--name-only"), "README.md\n")

    def test_maintained_skills_are_inventoried_and_staged(self) -> None:
        for path in (
            ".agents/skills/author-mode/SKILL.md",
            ".agents/skills/author-mode/policy.md",
            ".agents/skills/author-mode/agents/openai.yaml",
            ".agents/skills/verify-app/SKILL.md",
            ".agents/skills/verify-app/features/README.md",
            ".agents/skills/verify-app/features/login.md",
            ".agents/skills/how/SKILL.md",
            ".agents/skills/principle-prove-it-works/SKILL.md",
            ".claude/skills/author-mode/SKILL.md",
            ".claude/skills/author-mode/policy.md",
            ".claude/skills/author-mode/agents/openai.yaml",
            ".claude/skills/verify-app/SKILL.md",
            ".claude/skills/verify-app/features/README.md",
            ".claude/skills/verify-app/features/login.md",
            ".claude/skills/how/SKILL.md",
            ".claude/skills/principle-prove-it-works/SKILL.md",
        ):
            target = self.repo / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("maintained fixture\n", encoding="utf-8")

        (self.repo / ".agents/skills/discovery").symlink_to("how", target_is_directory=True)
        (self.repo / ".claude/skills/discovery").symlink_to(
            "../../.agents/skills/how", target_is_directory=True,
        )

        expected = sorted((
            ".gitignore",
            ".agents/skills/author-mode/SKILL.md",
            ".agents/skills/author-mode/policy.md",
            ".agents/skills/author-mode/agents/openai.yaml",
            ".agents/skills/verify-app/SKILL.md",
            ".agents/skills/verify-app/features/README.md",
            ".agents/skills/verify-app/features/login.md",
            ".agents/skills/how/SKILL.md",
            ".agents/skills/principle-prove-it-works/SKILL.md",
            ".agents/skills/discovery",
            ".claude/skills/author-mode/SKILL.md",
            ".claude/skills/author-mode/policy.md",
            ".claude/skills/author-mode/agents/openai.yaml",
            ".claude/skills/verify-app/SKILL.md",
            ".claude/skills/verify-app/features/README.md",
            ".claude/skills/verify-app/features/login.md",
            ".claude/skills/how/SKILL.md",
            ".claude/skills/principle-prove-it-works/SKILL.md",
            ".claude/skills/discovery",
        ))
        inventory = subprocess.run(
            ["git", "-c", "core.excludesFile=/dev/null", "ls-files", "--others",
             "--exclude-standard", "-z"],
            cwd=self.repo, check=True, capture_output=True, text=True,
        ).stdout.rstrip("\0").split("\0")
        with self.subTest(operation="inventory"):
            self.assertEqual(sorted(inventory), expected)

        subprocess.run(
            ["git", "-c", "core.excludesFile=/dev/null", "add", "."],
            cwd=self.repo, check=True, capture_output=True,
        )
        staged = subprocess.run(
            ["git", "ls-files", "--cached", "-z"],
            cwd=self.repo, check=True, capture_output=True, text=True,
        ).stdout.rstrip("\0").split("\0")
        with self.subTest(operation="staging"):
            self.assertEqual(sorted(staged), expected)


if __name__ == "__main__":
    unittest.main()
