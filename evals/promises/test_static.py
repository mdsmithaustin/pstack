import hashlib
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "docs" / "guide"
SKILLS = ROOT / "skills"
POTETO = SKILLS / "poteto-mode" / "SKILL.md"
PLAYBOOKS = SKILLS / "poteto-mode" / "playbooks"
MORE_PLAYBOOKS = SKILLS / "poteto-mode" / "references" / "playbooks.md"
PRINCIPLES = SKILLS / "poteto-mode" / "references" / "principles.md"

_spec = importlib.util.spec_from_file_location("skill_listing", SKILLS / "setup-pstack" / "scripts" / "skill-listing.py")
skill_listing = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(skill_listing)

PLAYBOOK_FILES = [
    "authoring-a-skill",
    "autonomous-run",
    "autopilot-full",
    "autopilot-stack",
    "babysit",
    "bug-fix",
    "code-review",
    "eval",
    "feature",
    "hillclimb",
    "investigation",
    "multi-phase-plan",
    "opening-a-pr",
    "pause-safely",
    "perf-issue",
    "prototype",
    "refactoring",
    "research",
    "runtime-forensics",
    "session-pickup",
    "shipping",
    "trace-forensics",
    "visual-parity",
    "worktree-cleanup",
]

PRINCIPLE_RULES = {
    "principle-laziness-protocol": "Bias toward deletion and the smallest change that solves the problem.",
    "principle-explain-the-number": "Find what limits it, and rule out that it measured something other than the work you think.",
    "principle-foundational-thinking": "choosing core types and data structures",
    "principle-redesign-from-first-principles": "foundational assumption from the start",
    "principle-attack-the-premise": "test it directly",
    "principle-subtract-before-you-add": "then build on the simpler base",
    "principle-minimize-reader-load": "collapse one-caller wrappers",
    "principle-outcome-oriented-execution": "Converge on the target architecture",
    "principle-experience-first": "Choose user delight over implementation convenience",
    "principle-exhaust-the-design-space": "Build 2-3 competing prototypes",
    "principle-build-the-lever": "The tool is the artifact a reviewer can rerun.",
    "principle-model-the-domain": "Encode the real domain in a data structure instead of scattering it across conditionals.",
    "principle-boundary-discipline": "trust internal types",
    "principle-type-system-discipline": "Make illegal states unrepresentable",
    "principle-make-operations-idempotent": "Converge to the same end state",
    "principle-migrate-callers-then-delete-legacy-apis": "delete the old API in the same wave",
    "principle-separate-before-serializing-shared-state": "Eliminate the sharing first",
    "principle-prove-it-works": "Verify against the real artifact",
    "principle-fix-root-causes": "Trace each symptom back to the first place the system went wrong",
    "principle-sequence-verifiable-units": "check each before the next",
    "principle-test-behavior-not-implementation": "Assert what the code's users can observe",
    "principle-guard-the-context-window": "Route bulk to subagents",
    "principle-never-block-on-the-human": "Proceed, then present.",
    "principle-encode-lessons-in-structure": "Encode the rule as a lint, metadata flag, runtime check, or script",
}

GUIDE_SLASH_SKILLS = {
    "how", "why", "poteto-teach", "recall", "architect", "arena", "swarm", "interrogate",
    "poteto-tdd", "deslop", "unslop", "no-comments", "blast-radius", "create-verification-skill",
    "maintain-verification-skill", "documentation-impact", "show-me-your-work", "figure-it-out",
    "automate-me", "reflect", "technical-writing", "bro", "setup-pstack", "poteto-mode",
    "poteto-help", "typescript-best-practices", "benchmark-checklist", "correct", "no-prose", "make-bot-ui",
    "ketchup", "ketchup-video", "in-your-own-words", "sharpen", "reframe", "create-formal-verification-skill",
    "maintain-formal-verification-skill", "statechart",
}
GUIDE_LINKED_SKILLS = GUIDE_SLASH_SKILLS | set(PRINCIPLE_RULES) | {"pr-recap", "pstack-harness"}
GUIDE_SLASH_NON_SKILLS = {"loop": "loop-is-harness-facility-not-pstack"}

ROUTER_ROUTES = {
    "Code or history question": "Investigation",
    "External or domain evidence": "Research",
    "Defect": "Bug fix",
    "New behavior": "Feature",
    "Structure only": "Refactoring",
    "Someone else's PR or diff": "Code review",
    "Measured slowness": "Perf issue",
    "Program-scale execution or no match": "figure-it-out",
}


def read(path):
    return path.read_text(encoding="utf-8")


def normalize(text):
    return " ".join(text.split())


def section(text, heading, next_level="## "):
    start = text.index(heading)
    rest = text[start + len(heading):]
    end = rest.find("\n" + next_level)
    return rest if end < 0 else rest[:end]


def poteto_playbook_bullets():
    body = section(read(POTETO), "\n## Playbooks\n") + "\n" + read(MORE_PLAYBOOKS)
    return re.findall(r"^- \*\*(.+?)\.\*\* .*?`playbooks/([a-z-]+)\.md`", body, flags=re.M)


def guide_text():
    return "\n".join(read(p) for p in sorted(GUIDE.glob("*.md")))


def spell_number(n):
    ones = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
            "sixteen seventeen eighteen nineteen").split()
    tens = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()
    if n < 20:
        return ones[n]
    return tens[n // 10] + (f"-{ones[n % 10]}" if n % 10 else "")


def stated_playbook_counts(text):
    by_word = {spell_number(n): n for n in range(1, 100)}
    counts = {by_word[word] for word in re.findall(r"\b([a-z]+(?:-[a-z]+)?) playbooks\b", text) if word in by_word}
    return counts | {int(digits) for digits in re.findall(r"\b(\d+) playbooks\b", text)}


def first_mermaid_block(path):
    text = read(path)
    start = text.index("```mermaid")
    end = text.index("```", start + 10)
    return text[start:end]


class TestStaticPromises(unittest.TestCase):
    def test_twenty_five_playbooks(self):
        bullets = poteto_playbook_bullets()
        self.assertEqual(sorted(f for _, f in bullets), PLAYBOOK_FILES)
        on_disk = sorted(p.stem for p in PLAYBOOKS.glob("*.md"))
        self.assertEqual(on_disk, PLAYBOOK_FILES)
        self.assertEqual(len(list(PLAYBOOKS.iterdir())), len(on_disk))
        for doc in (ROOT / "README.md", GUIDE / "02-poteto-mode.md"):
            self.assertEqual(stated_playbook_counts(read(doc)), {len(on_disk)}, doc.name)

    def test_a_stated_playbook_count_reads_digits_and_words(self):
        self.assertEqual(stated_playbook_counts("it comes with twenty-five playbooks, not 24 playbooks"), {25, 24})
        self.assertEqual(stated_playbook_counts("one playbooks, 7 playbooks"), {1, 7})

    def test_principle_count_matches_shipped_skills(self):
        on_disk = sorted(p.parent.name for p in SKILLS.glob("principle-*/SKILL.md"))
        stated = {int(n) for n in re.findall(r"(?:ships|The) (\d+) (?:principles|names)", guide_text())}
        self.assertEqual(stated, {len(on_disk)})
        self.assertEqual(on_disk, sorted(PRINCIPLE_RULES))
        self.assertIn("[principles](references/principles.md)", section(read(POTETO), "\n## Principles\n"))
        index = read(PRINCIPLES)
        listed = sorted(set(re.findall(r"\(\*\*(principle-[a-z-]+)\*\*\)", index)))
        self.assertEqual(listed, on_disk)

    def test_claude_listing_follows_codex_policy(self):
        policy_off = {p.parents[1].name for p in SKILLS.glob("*/agents/openai.yaml")
                      if re.search(r"^\s+allow_implicit_invocation:\s*false\s*$", read(p), re.M)}
        flagged = {p.parent.name for p in SKILLS.glob("*/SKILL.md")
                   if re.search(r"^disable-model-invocation:", read(p).split("\n---", 1)[0], re.M)}
        with tempfile.TemporaryDirectory() as home:
            settings = Path(home) / "settings.json"
            done = subprocess.run([sys.executable, str(SKILLS / "setup-pstack/scripts/skill-listing.py"), "install",
                                   "--settings", str(settings), "--skills-root", str(SKILLS)], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)
            overrides = json.loads(settings.read_text())["skillOverrides"]
        self.assertEqual({name for name, value in overrides.items() if value == "name-only"}, policy_off)
        self.assertGreater(len(policy_off), 0)
        self.assertEqual(flagged, set())

    def test_poteto_help_lists_every_ungated_skill(self):
        row = next(line for line in read(SKILLS / "poteto-help" / "SKILL.md").splitlines()
                   if line.startswith("| A skill didn't load on its own |"))
        listed = set(re.findall(r"`/([a-z0-9-]+)`", row.split(" load from the user's words")[0]))
        ungated = set(skill_listing.skill_dirs(SKILLS)) - set(skill_listing.managed_skills(SKILLS))
        self.assertEqual(listed, ungated - {"pstack-harness"})

    def test_principle_leaf_summaries_match(self):
        page = read(GUIDE / "08-principles.md")
        links = re.findall(r"\[[^\]]+\]\(\.\./\.\./skills/(principle-[a-z-]+)/SKILL\.md\)", page)
        self.assertEqual(sorted(links), sorted(PRINCIPLE_RULES))
        for name, rule in PRINCIPLE_RULES.items():
            leaf = SKILLS / name / "SKILL.md"
            self.assertTrue(leaf.is_file(), name)
            self.assertIn(rule, normalize(read(leaf)), name)

    def test_principle_promise_owners_are_the_pinned_leaves(self):
        pid = "principle-leaf-summaries-match"
        promise = json.loads(read(ROOT / "evals" / "promises" / "ledger.json"))["promises"][pid]
        fix = (
            f"upstream added or removed a principle, so edit promise {pid} in evals/promises/ledger.json: "
            f"set its owners to one skills/<name>/SKILL.md per PRINCIPLE_RULES key and its claim to "
            f"'Each of the {len(PRINCIPLE_RULES)} principle links'"
        )
        self.assertEqual(
            sorted(promise["owners"]),
            sorted(f"skills/{name}/SKILL.md" for name in PRINCIPLE_RULES),
            f"{pid} lists owners {promise['owners']}; {fix}",
        )
        self.assertIn(
            f"Each of the {len(PRINCIPLE_RULES)} principle links",
            promise["claim"],
            f"{pid} lists owners {promise['owners']} and claims {promise['claim']!r}; {fix}",
        )

    def test_readme_has_a_row_for_every_non_principle_skill(self):
        rows = re.findall(r"^\| \[`/([a-z0-9-]+)`\]\(\./skills/\1/SKILL\.md\) \|", read(ROOT / "README.md"), flags=re.M)
        shipped = sorted(p.parent.name for p in SKILLS.glob("*/SKILL.md") if not p.parent.name.startswith("principle-"))
        self.assertEqual(sorted(rows), shipped, "README.md's 'all skills' table needs one row per non-principle skill directory")

    def test_playbook_directory_complete(self):
        text = guide_text()
        self.assertIn("(../../skills/poteto-mode/playbooks/)", text)
        self.assertTrue(PLAYBOOKS.is_dir())
        linked = sorted(set(re.findall(r"skills/poteto-mode/playbooks/([a-z-]+)\.md", text)))
        self.assertEqual(linked, PLAYBOOK_FILES)
        for name in linked:
            self.assertTrue((PLAYBOOKS / f"{name}.md").is_file(), name)

    def test_guide_named_skills_exist(self):
        text = guide_text()
        slashed = set(re.findall(r"`/([a-z][a-z0-9-]*)`", text))
        self.assertEqual(slashed - set(GUIDE_SLASH_NON_SKILLS), GUIDE_SLASH_SKILLS)
        linked = set(re.findall(r"\.\./\.\./skills/([a-z0-9-]+)/SKILL\.md", text))
        self.assertEqual(linked, GUIDE_LINKED_SKILLS)
        for name in GUIDE_LINKED_SKILLS:
            self.assertTrue((SKILLS / name / "SKILL.md").is_file(), name)
        for name in GUIDE_SLASH_NON_SKILLS:
            self.assertFalse((SKILLS / name).exists(), name)

    def test_router_diagram_routes_match_selector(self):
        block = first_mermaid_block(GUIDE / "02-poteto-mode.md")
        routes = dict(re.findall(r"D -->\|([^|]+)\| [A-Z]+\[([^\]]+)\]", block))
        self.assertEqual(routes, ROUTER_ROUTES)
        self.assertIn("B --> C[Read the Principles section]", block)
        skill = read(POTETO)
        self.assertIn("The Principles section below grounds every trigger.", skill)
        selector = {name for name, _ in poteto_playbook_bullets()}
        for target in ROUTER_ROUTES.values():
            if target == "figure-it-out":
                self.assertIn("Call the Skill tool with `figure-it-out` whenever no bundled playbook fits.", skill)
            else:
                self.assertIn(target, selector)

    def test_every_overlay_applies_at_its_case_skills(self):
        for case_file in sorted((ROOT / "evals" / "promises" / "cases").glob("*/case.json")):
            case = json.loads(case_file.read_text(encoding="utf-8"))
            texts = {}
            for overlay in case.get("skill_overlays", []):
                with self.subTest(case=case_file.parent.name, file=overlay["file"]):
                    rev = case.get("skills_at", "HEAD")
                    if overlay["file"] not in texts:
                        texts[overlay["file"]] = subprocess.run(
                            ["git", "-C", str(ROOT), "show", f"{rev}:skills/{overlay['file']}"],
                            check=True, capture_output=True, text=True).stdout
                    self.assertEqual(texts[overlay["file"]].count(overlay["old"]), 1,
                                     "pin the case with skills_at at the commit its overlay was written against")
                    texts[overlay["file"]] = texts[overlay["file"]].replace(overlay["old"], overlay["new"])
                    if "sha256" in overlay:
                        self.assertEqual(hashlib.sha256(texts[overlay["file"]].encode()).hexdigest(), overlay["sha256"])

    def test_feature_map_example_shipped(self):
        example = SKILLS / "create-verification-skill" / "references" / "feature-map-example"
        self.assertIn("[`references/feature-map-example/`](references/feature-map-example/)",
                      read(SKILLS / "create-verification-skill" / "SKILL.md"))
        readme = read(example / "README.md")
        features = sorted(p.name for p in example.glob("*.md") if p.name != "README.md")
        self.assertEqual(features, ["create-note.md", "search.md"])
        for name in features:
            self.assertIn(f"(./{name})", readme)
            headings = re.findall(r"^## (.+)$", read(example / name), flags=re.M)
            self.assertEqual(headings[0], "Sub-features", name)
            self.assertEqual(headings[1], "How to get to it (user POV)", name)
            self.assertTrue(headings[2].startswith("Driving it with "), name)
            self.assertEqual(headings[3], "Gotchas", name)
            self.assertEqual(len(headings), 4, name)

    def test_verification_skill_has_five_sections(self):
        text = read(SKILLS / "create-verification-skill" / "SKILL.md")
        generate = section(text, "\n## 2. Generate the skill\n")
        labels = re.findall(r"^- \*\*([A-Za-z]+):\*\*", generate, flags=re.M)
        self.assertEqual(labels, ["Launch", "Doctor", "Drive", "Evidence", "Cleanup", "Helpers"])
        self.assertIn("Write `.agents/skills/verify-<app>/SKILL.md`", text)
        self.assertIn("Create `.agents/skills/verify-<app>/features/README.md`", text)

    def test_loop_is_harness_facility_not_pstack(self):
        self.assertFalse((SKILLS / "loop").exists())
        self.assertIn("not a pstack skill", read(PLAYBOOKS / "autonomous-run.md"))

    def test_research_playbook_bundled(self):
        self.assertFalse((SKILLS / "research").exists())
        self.assertTrue((PLAYBOOKS / "research.md").is_file())
        self.assertIn("`playbooks/research.md`", read(MORE_PLAYBOOKS))
        self.assertIn("[more playbooks](references/playbooks.md)", read(POTETO))

    def test_comment_sicko_keep_list(self):
        agent = read(ROOT / "agents" / "comment-sicko.md")
        body = agent.split("---\n", 2)[2]
        roles = json.loads(read(SKILLS / "pstack-harness" / "references" / "subagents" / "roles.json"))
        role = next(r for r in roles["roles"] if r["id"] == "comment-sicko")
        self.assertEqual(role["body"], body)
        self.assertEqual(role["source_sha256"], hashlib.sha256(agent.encode("utf-8")).hexdigest())
        keeps = re.findall(r"^- (.+)$", section(agent, "Only these exceptions get to crawl away.\n", "\n"), flags=re.M)
        self.assertEqual(len(keeps), 5)


class TestCiCoverage(unittest.TestCase):
    def test_an_ubuntu_job_runs_the_worktree_audit_promise_and_fails_when_it_skips(self):
        text = (ROOT / ".github" / "workflows" / "lint.yml").read_text(encoding="utf-8")
        jobs = re.split(r"^  (?=[\w-]+:\n    )", text.split("\njobs:\n", 1)[1], flags=re.M)
        ubuntu = [j for j in jobs if re.search(r"^    runs-on: ubuntu-[\w.-]+$", j, re.M)]
        runner = [j for j in ubuntu if "test_scripts.WorktreeAuditPromises" in j]
        self.assertEqual(len(runner), 1, "no Ubuntu job runs test_scripts.WorktreeAuditPromises")
        self.assertIn("test_worktree_cleanup_classifies_worktrees", runner[0])
        self.assertIn("grep -q", runner[0])
        self.assertIn(r"\.\.\. ok$", runner[0])
        self.assertIn("pipefail", runner[0])


if __name__ == "__main__":
    unittest.main()
