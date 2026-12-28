import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from urllib.parse import unquote, urlsplit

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

    def test_storage_branch_inherits_independently_of_local_switch(self):
        key = "test.evidence.store_in_repo"
        default = self.inspect("config", "show")["effective"][key]
        self.assertEqual(default["destination"], "origin pstack-gatekeeper/evidence")
        trial = self.repo.parent / "pstack-gatekeeper-trial"
        trial.mkdir()
        self.env["PSTACK_GATEKEEPER_HOME"] = str(trial)
        (trial / "config.yaml").write_text("test: {evidence: {store_in_repo: false, branch: local/logs}}\n")
        local = self.inspect("config", "show")["effective"][key]
        self.assertEqual(local["destination"], "origin local/logs")
        (self.repo / ".pstack-gatekeeper.yaml").write_text("test: {evidence: {branch: team/logs}}\n")
        self.revision()
        detail = self.inspect("config", "explain", key)
        self.assertEqual(detail["effective"][key], {
            "value": False, "source": "config.yaml", "scope": "local", "destination": "origin team/logs"})
        self.assertRegex(detail["guidance"], r"test\.evidence\.branch.*default_commit.*local_config.*pstack-gatekeeper/evidence")

    def test_evidence_audiences_and_run_privacy(self):
        """The guide's sharing rules distinguish branch readers, host uploads and omitted intent."""
        storage = self.inspect("config", "explain", "test.evidence.store_in_repo")
        self.assertIn("publishing logs and files to repository readers", storage["guidance"])
        self.assertIn("requires a supported GitHub URL", storage["guidance"])
        self.assertIn("PR can include inline text even with both uploads off", storage["guidance"])
        media = self.inspect("config", "explain", "test.evidence.attach_media")
        self.assertRegex(media["guidance"], r"uploads supported media to the host.*even with branch storage off")
        trial = self.repo.parent / "pstack-gatekeeper-trial"
        trial.mkdir()
        self.env["PSTACK_GATEKEEPER_HOME"] = str(trial)
        (trial / "config.yaml").write_text("intent: {publish_intent: true}\n")
        (self.repo / ".pstack-gatekeeper.yaml").write_text("pr: {publish_intent: true}\n")
        self.revision()
        settings = self.inspect("config", "show")["effective"]
        for key in ("intent.publish_intent", "pr.publish_intent"):
            self.assertIs(settings[key]["value"], True)
        run = self.inspect("config", "explain", "publish_intent")
        self.assertIs(run["effective"]["publish_intent"]["value"], False)
        self.assertEqual(run["effective"]["publish_intent"]["scope"], "run")
        self.assertIn("omits task instructions even when both permissions are true", run["guidance"])

    def test_option_effects_match_the_policy_guide(self):
        """The guide's sharing and execution rules distinguish otherwise swappable explanations."""
        effects = {
            "intent.publish_intent": ("withhold private instructions from the PR writer",
                                      "Review and Test still use the instructions"),
            "pr.publish_intent": ("omit the Intent section across clones", "local and run choices"),
            "pr.appendix": ("minimal for a short risk summary", "collapsed mode hides detail",
                            "full mode shows testing and history inline"),
            "pr.template": ("repository-relative file", "missing file can block PR creation",
                            "empty path uses ordinary formatting"),
            "protected_paths": ("pauses the whole automatic commit", "including unrelated edits"),
            "commands.lint": ("shell command in the validation worktree", "Preview discovery never runs it",
                              "agent checks without a fixed command"),
            "ci.rebase_behind": ("rebase a green but behind branch after two stable polls",
                                 "validate and push", "costs a repair attempt"),
            "ci.carry_review_on_replay": ("proven unchanged replay", "never triggers a rebase",
                                          "resumes at Test", "Review after a changed patch"),
        }
        for key, consequences in effects.items():
            with self.subTest(key=key):
                guidance = self.inspect("config", "explain", key)["guidance"]
                for consequence in consequences:
                    self.assertIn(consequence, guidance)

    def test_settings_without_a_standard_main_checkout(self):
        """Unregistered Git layouts support offline settings with a verifiable origin."""
        root = self.repo.parent
        separate, bare, linked = root / "separate", root / "admin.git", root / "linked"
        child = self.repo / "child"
        self.env["GIT_ALLOW_PROTOCOL"] = "file"
        self.run_command("git", "clone", "-q", "--separate-git-dir", root / "metadata", self.repo, separate)
        self.run_command("git", "clone", "-q", "--bare", self.repo, bare)
        self.run_command("git", "-C", bare, "worktree", "add", "-q", linked, "main")
        sibling = root / "sibling"
        self.run_command("git", "-C", bare, "worktree", "add", "-qb", "topic", sibling)
        self.run_command("git", "submodule", "add", "-q", self.repo, "child")
        self.env["GIT_ALLOW_PROTOCOL"] = ""
        key = "ci.rebase_behind"
        for self.repo in (separate, child, sibling, linked):
            with self.subTest(checkout=self.repo):
                for args in (("show",), ("explain", key)):
                    result = self.inspect("config", *args)
                    self.assertEqual(result["status"], "off")
                    self.assertIsNone(result["owner"])
                    self.assertIn(key, result["effective"])
                    self.assertNotIn("Cannot verify origin publication routing", result["holds"])
        override = root / "topic.config"
        self.run_command("git", "config", "--file", override, "remote.origin.pushurl", str(root / "other"))
        self.run_command("git", "config", "includeIf.onbranch:topic.path", str(override))
        self.assertIn("Cannot verify origin publication routing", self.inspect("config", "show")["holds"])

    def test_recover_keeps_its_own_next_step(self):
        recovery = self.inspect("recover")
        self.assertEqual(recovery["status"], "off")
        self.assertIn("No registration to recover", recovery["next"])
        self.assertNotIn("help", recovery)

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


def navigation(page):
    script = """
        const links = [], headings = [];
        const html = Bun.markdown.html(await Bun.stdin.text(), {headings: {ids: true}});
        new HTMLRewriter()
            .on("a[href]", {element(a) { links.push(a.getAttribute("href")); }})
            .on("[id]", {element(h) {
                if (/^h[1-6]$/.test(h.tagName)) headings.push(h.getAttribute("id"));
            }})
            .transform(html);
        console.log(JSON.stringify([links, headings]));
    """
    return json.loads(subprocess.check_output(
        ["bun", "-e", script], input=page.read_text(), text=True, timeout=15))


class GuideLinks(unittest.TestCase):
    def test_rendered_setup_and_trial_navigation(self):
        """Only rendered links and headings count toward the guide's navigation contract."""
        build = ROOT / "docs/integration-build.md"
        pages = (ROOT / "README.md", build, ROOT / "docs/guide/01-setup.md")
        rendered = {page: navigation(page) for page in pages}
        for page, (links, _) in rendered.items():
            with self.subTest(page=page):
                destinations = [(page.parent / link).resolve(strict=True) for link in links if link.endswith("gatekeeper.md")]
                self.assertIn(GUIDE, destinations)

        links, _ = navigation(GUIDE)
        _, build_headings = rendered[build]
        for anchor in ("build-and-use-the-local-gatekeeper-package", "manage-a-private-gate",
                       "rehearse-activation-and-team-policy-separately", "inspect-and-recover-a-checkout-offline"):
            with self.subTest(anchor=anchor):
                self.assertIn(f"integration-build.md#{anchor}", links)
                self.assertIn(anchor, build_headings)

    def test_guide_links(self):
        links, _ = navigation(GUIDE)
        for link in links:
            url = urlsplit(link)
            if url.scheme or url.netloc:
                continue
            with self.subTest(link=link):
                target = GUIDE.parent / unquote(url.path) if url.path else GUIDE
                self.assertTrue(target.resolve().is_relative_to(ROOT))
                self.assertTrue(target.is_file())
                if url.fragment:
                    _, headings = navigation(target)
                    self.assertIn(unquote(url.fragment), headings)
