import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
GUIDE = ROOT / "docs/gatekeeper.md"


class OfflineHelp(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.launcher = Path(os.environ["PSTACK_GATEKEEPER_LAUNCHER"]).resolve()
        self.env = dict(PATH=os.environ["PATH"], HOME=str(root), XDG_STATE_HOME=str(root),
                        GIT_CONFIG_NOSYSTEM="1", GIT_ALLOW_PROTOCOL="")
        self.reference = subprocess.check_output([self.launcher, "config", "explain", "--help"],
                                                 cwd=root, env=self.env, text=True, timeout=15)
        self.repo = root / "repo"
        self.repo.mkdir()
        self.run_command("git", "init", "-b", "main")
        self.run_command("git", "remote", "add", "origin", "https://github.com/example/project.git")
        self.revision()

    def run_command(self, *args, body=None):
        return subprocess.check_output(args, env=self.env, cwd=self.repo, input=body, text=True, timeout=15)

    def revision(self):
        self.run_command("git", "add", ".")
        self.run_command("git", "-c", "user.name=Trial", "-c", "user.email=fixture",
                         "commit", "--allow-empty", "-m", "Team settings")
        self.run_command("git", "update-ref", "refs/remotes/origin/main", "HEAD")
        self.run_command("git", "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")

    def inspect(self, *args):
        try:
            return json.loads(self.run_command(self.launcher, *args))
        except subprocess.CalledProcessError as error:
            self.fail(error.output)

    def test_option_links_and_sources(self):
        before = (self.repo / ".git/config").read_bytes()
        show = self.inspect("config", "show")
        self.assertEqual(self.inspect("status")["help"], "config show")
        draft = self.inspect("draft")
        for preview in (self.inspect("activate"), draft):
            self.assertEqual(preview["current_settings"], show["effective"])
            self.assertEqual(preview["help"], show["help"])
        self.assertEqual(before, (self.repo / ".git/config").read_bytes())
        self.assertEqual(self.run_command("git", "status", "--porcelain"), "")
        guide = GUIDE.read_text()
        defaults = {name: json.loads(value) for name, value in re.findall(r'^\| `([\w.]+)` \| `([^`]+)`', guide, re.M)}
        self.assertEqual(defaults, {name: opt["value"] for name, opt in show["effective"].items()})
        self.check_help(show, defaults)
        example, = re.findall(r"^```yaml\n(.*?)^```$", guide, re.M | re.S)
        receipt = json.loads((self.launcher.parents[1] / "receipt.json").read_text())
        engine = self.launcher.parents[1] / "libexec" / receipt["build"] / "pstack-gatekeeper"
        body = "".join(line[1:] for line in draft["diff"].splitlines(True)
                       if line.startswith("+") and not line.startswith("+++"))
        self.assertEqual(json.loads(self.run_command(engine, "pstack-check-draft", body=example)),
                         json.loads(self.run_command(engine, "pstack-check-draft", body=body)))
        trial = self.repo.parent / "pstack-gatekeeper-trial"
        trial.mkdir()
        self.env["PSTACK_GATEKEEPER_HOME"] = str(trial)
        (trial / "config.yaml").write_text("ci: {rebase_behind: true}\npr: {appendix: full}\n")
        custom = self.inspect("config", "show")
        self.assertEqual(self.inspect("draft")["current_settings"], custom["effective"])
        self.assertEqual(custom["effective"]["ci.rebase_behind"],
                         {"value": True, "source": "config.yaml", "scope": "local"})
        (self.repo / ".pstack-gatekeeper.yaml").write_text(example)
        self.revision()
        applied = self.inspect("config", "show")
        self.assertEqual(applied["effective"]["pr.appendix"],
                         {"value": "minimal", "source": ".pstack-gatekeeper.yaml", "scope": "team"})
        self.assertEqual(applied["effective"]["ci.rebase_behind"], custom["effective"]["ci.rebase_behind"])
        self.check_help(applied, defaults)

    def check_help(self, show, defaults):
        self.assertEqual(set(show["help"]), set(defaults))
        for name, command in show["help"].items():
            with self.subTest(name=name):
                self.assertEqual(command, f"config explain {name}")
                detail = self.inspect(*command.split())
                self.assertEqual(detail["effective"], {name: show["effective"][name]})
                self.assertEqual(detail["fallback"], defaults[name])
                self.assertTrue(detail["guidance"])
                self.assertIn(f"{name} (fallback {json.dumps(defaults[name])})\n{detail['guidance']}", self.reference)


class GuideLinks(unittest.TestCase):
    def test_guide_links(self):
        for page in ("README.md", "docs/integration-build.md", "docs/guide/01-setup.md"):
            path = ROOT / page
            links = re.findall(r"\]\(([^)]*gatekeeper\.md)\)", path.read_text())
            self.assertIn(GUIDE, [(path.parent / link).resolve(strict=True) for link in links])
        for link in re.findall(r"\]\(([^)]+)\)", GUIDE.read_text()):
            file, anchor = link.split("#")
            headings = re.findall(r"^#+ (.*)$", (GUIDE.parent / file).read_text(), re.M)
            self.assertIn(anchor, [title.lower().replace(" ", "-") for title in headings])
