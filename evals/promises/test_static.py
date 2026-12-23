import hashlib
import json
import re
import subprocess
import unittest
from pathlib import Path

from live import gated_skills

ROOT = Path(__file__).resolve().parents[2]
GUIDE = ROOT / "docs" / "guide"
SKILLS = ROOT / "skills"
POTETO = SKILLS / "poteto-mode" / "SKILL.md"
PLAYBOOKS = SKILLS / "poteto-mode" / "playbooks"
PRINCIPLE_RULES = {
    "principle-laziness-protocol": ("removes demonstrated complexity, even if the diff grows",),
    "principle-explain-the-number": ("rule out each one with evidence",),
    "principle-foundational-thinking": ("choose structures that match the dominant paths",),
    "principle-redesign-from-first-principles": (
        "ask what you would build if the new requirement had been there from day one.",
        "If the current design handles it cleanly, keep that design.",
    ),
    "principle-attack-the-premise": ("Find an observation that would come out differently if the premise were false",),
    "principle-subtract-before-you-add": (
        "remove complexity first, then build.",
        "Leave the code you change easier for the next person or agent to understand and modify.",
        "Keep cleanup within scope and verify that it preserves behavior.",
        "Leave clean code and unrelated work alone.",
    ),
    "principle-minimize-reader-load": ("Collapse layers that only forward",),
    "principle-outcome-oriented-execution": ("Converge on the target architecture",),
    "principle-experience-first": ("When implementation convenience conflicts with user delight, choose delight.",),
    "principle-exhaust-the-design-space": (
        "Sketch two or three genuinely different approaches and compare them before committing to an unfamiliar design.",
        "Reuse existing sketches or an architecture comparison when they answer the same question.",
        "Build a prototype when the decision depends on something a sketch cannot show",
    ),
    "principle-build-the-lever": (
        "Use an existing command, check, or skill when it does the job.",
        "Build a small tool when the work it saves or the risk it removes justifies the cost of building and maintaining it.",
        "Verify a new script on one known example before applying it widely.",
        "Run it again to check that repeating it is safe.",
        "Preserve expensive work where the next person or agent can find it.",
    ),
    "principle-model-the-domain": ("Encode the real domain in a data structure instead of scattering it across conditionals.",),
    "principle-boundary-discipline": ("Validate, narrow types, and handle errors where data crosses a system boundary",),
    "principle-type-system-discipline": ("Make the compiler reject impossible states, mismatched primitives, and unhandled variants",),
    "principle-make-operations-idempotent": ("however many times it runs and wherever the previous run stopped",),
    "principle-migrate-callers-then-delete-legacy-apis": ("remove the old API in the same refactor wave",),
    "principle-separate-before-serializing-shared-state": ("Default to giving each actor its own file, key, branch, or state directory",),
    "principle-prove-it-works": ("Verify every output by checking the real thing directly",),
    "principle-fix-root-causes": ("the first place the system did something it should not do",),
    "principle-sequence-verifiable-units": ("do not advance until the current one is green",),
    "principle-test-behavior-not-implementation": ("Keep a test that catches the first edit and survives the second",),
    "principle-guard-the-context-window": ("Route verbose outputs, screenshots, and large documents to subagents",),
    "principle-never-block-on-the-human": ("Make reasonable decisions, proceed, and let the human course-correct after the fact",),
    "principle-encode-lessons-in-structure": (
        "When an instruction or correction repeats, look for a common cause.",
        "Add enforcement only when the cost or risk of another miss justifies maintaining it.",
    ),
}

GUIDE_SLASH_SKILLS = {
    "how", "why", "poteto-teach", "recall", "architect", "arena", "swarm", "interrogate",
    "poteto-tdd", "deslop", "unslop", "no-comments", "blast-radius", "create-verification-skill",
    "maintain-verification-skill", "documentation-impact", "show-me-your-work", "figure-it-out",
    "automate-me", "reflect", "technical-writing", "bro", "setup-pstack", "poteto-mode",
    "poteto-help", "typescript-best-practices", "benchmark-checklist", "correct", "no-prose",
    "ketchup", "ketchup-video", "in-your-own-words", "sharpen", "reframe", "create-formal-verification-skill",
    "maintain-formal-verification-skill", "statechart",
}
GUIDE_LINKED_SKILLS = GUIDE_SLASH_SKILLS | set(PRINCIPLE_RULES) | {"pr-recap", "anyharness"}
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
    body = section(read(POTETO), "\n## Playbooks\n")
    return re.findall(r"\[[^\]]+\]\(playbooks/([a-z-]+)\.md\)", body)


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
        self.assertEqual(len(bullets), 24)
        self.assertIn("Opening a PR", read(POTETO))
        on_disk = sorted(p.stem for p in PLAYBOOKS.glob("*.md"))
        self.assertEqual(sorted([*bullets, "opening-a-pr"]), on_disk)
        self.assertEqual(len(list(PLAYBOOKS.iterdir())), len(on_disk))
        for doc in (ROOT / "README.md", GUIDE / "02-poteto-mode.md"):
            with self.subTest(doc=doc.name):
                self.assertEqual(stated_playbook_counts(read(doc)), {len(on_disk)})

    def test_a_stated_playbook_count_reads_digits_and_words(self):
        self.assertEqual(stated_playbook_counts("it comes with twenty-five playbooks, not 24 playbooks"), {25, 24})
        self.assertEqual(stated_playbook_counts("one playbooks, 7 playbooks"), {1, 7})

    def test_principle_count_matches_shipped_skills(self):
        on_disk = sorted(p.parent.name for p in SKILLS.glob("principle-*/SKILL.md"))
        stated = {int(n) for n in re.findall(r"(?:ships|The) (\d+) (?:principles|names)", guide_text())}
        self.assertEqual(stated, {len(on_disk)})
        self.assertEqual(on_disk, sorted(PRINCIPLE_RULES))
        listed = sorted(set(re.findall(r"\$(principle-[a-z-]+)", section(read(POTETO), "\n## Principles\n"))))
        self.assertEqual(listed, on_disk)

    def test_claude_flags_follow_codex_policy(self):
        policy_off = {p.parents[1].name for p in SKILLS.glob("*/agents/openai.yaml")
                      if re.search(r"^\s+allow_implicit_invocation:\s*false\s*$", read(p), re.M)}
        self.assertGreater(len(policy_off), 0)
        flagged = {p.parent.name for p in SKILLS.glob("*/SKILL.md")
                   if "disable-model-invocation: true" in read(p).split("\n---", 1)[0].splitlines()}
        self.assertEqual(flagged, policy_off)
        self.assertEqual(set(gated_skills(SKILLS)), policy_off)

    def test_poteto_help_lists_every_ungated_skill(self):
        row = next(line for line in read(SKILLS / "poteto-help" / "SKILL.md").splitlines()
                   if line.startswith("| A skill didn't load on its own |"))
        listed = re.findall(r"`/([a-z0-9-]+)`", row.split("|")[2])
        ungated = {p.parent.name for p in SKILLS.glob("*/SKILL.md")} - set(gated_skills(SKILLS))
        self.assertCountEqual(listed, ungated)

    def test_help_names_the_shipped_models_file(self):
        help_text = read(SKILLS / "poteto-help" / "SKILL.md")
        example, = (SKILLS / "anyharness" / "examples").glob("*-models.md")
        self.assertEqual(set(re.findall(r"[\w-]+-models\.md", help_text)), {example.name})

    def test_principle_leaf_summaries_match(self):
        page = read(GUIDE / "08-principles.md")
        links = re.findall(r"\[[^\]]+\]\(\.\./\.\./skills/(principle-[a-z-]+)/SKILL\.md\)", page)
        self.assertEqual(sorted(links), sorted(PRINCIPLE_RULES))
        for name, rules in PRINCIPLE_RULES.items():
            leaf = SKILLS / name / "SKILL.md"
            self.assertTrue(leaf.is_file(), name)
            body = normalize(read(leaf).partition("\n---\n")[2])
            for rule in rules:
                self.assertIn(rule, body, name)

    def test_context_guard_applies_before_bulk_enters_the_thread(self):
        trigger = "Before large reads, long outputs or delegation, and as context fills,"
        self.assertIn(f"{trigger} $principle-guard-the-context-window", read(POTETO))
        guard = read(SKILLS / "principle-guard-the-context-window" / "SKILL.md")
        self.assertIn(trigger, guard.partition("\n---\n")[2])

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
        shipped = sorted(p.stem for p in PLAYBOOKS.glob("*.md"))
        owners = json.loads(read(ROOT / "evals/promises/ledger.json"))["promises"]["playbook-directory-complete"]["owners"]
        self.assertEqual(sorted(owners), [f"skills/poteto-mode/playbooks/{name}.md" for name in shipped])
        self.assertEqual(linked, shipped)

    def test_guide_named_skills_exist(self):
        text = guide_text()
        slashed = set(re.findall(r"`/([a-z][a-z0-9-]*)`", text))
        self.assertEqual(slashed - set(GUIDE_SLASH_NON_SKILLS), GUIDE_SLASH_SKILLS)
        linked = set(re.findall(r"\.\./\.\./skills/([a-z0-9-]+)/SKILL\.md", text))
        for name in GUIDE_LINKED_SKILLS:
            self.assertTrue((SKILLS / name / "SKILL.md").is_file(), name)
        for name in GUIDE_SLASH_NON_SKILLS:
            self.assertFalse((SKILLS / name).exists(), name)
        self.assertEqual(linked, GUIDE_LINKED_SKILLS)

    def test_router_diagram_routes_match_selector(self):
        block = first_mermaid_block(GUIDE / "02-poteto-mode.md")
        routes = dict(re.findall(r"D -->\|([^|]+)\| [A-Z]+\[([^\]]+)\]", block))
        self.assertEqual(routes, ROUTER_ROUTES)
        self.assertIn("B --> D{Match the task}", block)
        self.assertIn("B -.-> C[Load principles when they apply]", block)
        skill = read(POTETO)
        self.assertIn("then match the task to a playbook or figure-it-out", skill)
        self.assertIn("Load each principle's skill when its condition is, or becomes, true.", skill)
        selector = set(poteto_playbook_bullets())
        for target in ROUTER_ROUTES.values():
            if target == "figure-it-out":
                self.assertIn("When no bundled playbook fits, use $figure-it-out.", skill)
            else:
                self.assertIn(target.lower().replace(" ", "-"), selector)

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
        self.assertIn("Pick the wake mechanism, which is a %loop.", read(PLAYBOOKS / "autonomous-run.md"))
        self.assertIn("`%loop` is a prompt", read(SKILLS / "anyharness/references/harness-adapter.md"))

    def test_research_playbook_bundled(self):
        self.assertFalse((SKILLS / "research").exists())
        self.assertTrue((PLAYBOOKS / "research.md").is_file())
        self.assertIn("[research](playbooks/research.md)", read(POTETO))

    def test_comment_sicko_keep_list(self):
        agent = read(ROOT / "agents" / "comment-sicko.md")
        body = agent.split("---\n", 2)[2]
        roles = json.loads(read(SKILLS / "poteto-mode" / "references" / "subagents" / "roles.json"))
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
