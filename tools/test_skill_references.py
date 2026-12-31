import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import skill_advisories as review

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("skill_references", ROOT / "tools" / "skill-references.py")
skill_references = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(skill_references)


def tracked_repo(tmp, files):
    root = Path(tmp)
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    subprocess.run(["git", "init", "-q", tmp], check=True)
    subprocess.run(["git", "-C", tmp, "add", "."], check=True)
    return root


class SkillReferenceSpelling(unittest.TestCase):
    def test_model_facing_text_does_not_call_slash_commands(self):
        self.assertEqual(skill_references.violations(), [], "use a $name token")

    def test_skill_and_spawn_tokens_resolve(self):
        self.assertEqual(skill_references.unresolved_tokens(), [])

    def test_typed_language_principle_does_not_load_typescript(self):
        def invokes(name):
            body = (ROOT / "skills" / name / "SKILL.md").read_text()
            return {m["skill"] for _, line in skill_references.body_lines(body)
                    for m in skill_references.REFERENCE.finditer(line) if m["skill"]}

        self.assertIn("principle-type-system-discipline", invokes("typescript-best-practices"))
        self.assertNotIn("typescript-best-practices", invokes("principle-type-system-discipline"))

    def test_tokens_resolve_only_in_prose(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tracked_repo(tmp, {
                "agents/reviewer.md": "Read only.",
                "automations/pack/skills/job/SKILL.md": "$demo then $absent\n",
                "skills/demo/SKILL.md": "$demo @default@routine @reviewer@role @codex:reviewer@role\n"
                                        "$missing @typo@role @codex:typo@role\n"
                                        "`$literal` `@literal@role`\n```sh\n$variable\n```\n"
                                        "Use /demo.\n",
            })
            self.assertEqual(skill_references.unresolved_tokens(root), [
                "automations/pack/skills/job/SKILL.md:1: $absent",
                "skills/demo/SKILL.md:2: $missing", "skills/demo/SKILL.md:2: @typo@role",
                "skills/demo/SKILL.md:2: @codex:typo@role",
            ])
            self.assertEqual(skill_references.violations(root), ["skills/demo/SKILL.md:7: /demo"])

    def test_only_held_help_text_mentions_retired_harness(self):
        for path in skill_references.model_facing_files(ROOT):
            if path != ROOT / "skills/poteto-help/SKILL.md":
                self.assertNotIn("pstack-harness", path.read_text(), str(path))

    def test_model_facing_text_avoids_legacy_skill_loads(self):
        self.assertEqual(skill_references.legacy_loads(), [], "use a $name token")

    def test_model_facing_text_does_not_load_skills_by_plain_name(self):
        self.assertEqual(skill_references.plain_loads(), [], "use a $name token")

    def test_plain_loads_are_found_and_incidental_words_are_not(self):
        names = ("swarm", "deslop", "arena", "how", "why", "workshop", "anyharness", "correct", "poteto-tdd", "principle-laziness-protocol",
                 "principle-model-the-domain")
        caught = ["Run Deslop on the diff.", "Every brief requires deslop once.",
                  "Pick it, per the Laziness Protocol.", "Follow principle-laziness-protocol.", "Use poteto-tdd here.",
                  "Use the why skill on it.", "Invoke the `how` skill.",
                  "Running deslop first helps.", "Run why on it.", "Use the how and why skills.",
                  "Do not wait, run deslop.", "Step 4 runs a full swarm once.", "Run another full swarm.",
                  "Apply pstack's `deslop` to it.", "Never merge before you run deslop.", "Do not merge unless you run deslop.",
                  "Don't forget to run deslop.",
                  "Use `why` when the report looks like a regression or touches defensive code.",
                  "Run the pull request text and all Slack updates through pstack's `deslop` skill.",
                  "Use how to trace the path from the reported action to the observed result.",
                  "When the report touches defensive code, use why.", "Also run why, then report.", "Use how for the trace.",
                  "If the user hasn’t settled or delegated the choice → use workshop in conversation to ask.",
                  "Use workshop on that brief.", "For a visual prototype, use workshop to return a walkthrough.",
                  "Then run anyharness on every full setup.", "Use `correct` on this repo.", "Use the `correct` skill.",
                  "Run the notes through `correct`.",
                  "Fan-out → swarm. Contested design, or no approval yet.", "The task has not been reviewed → deslop once on the whole diff.",
                  "Motives → why.", "Load the **principle-model-the-domain** skill to choose its organizing structure.",
                  "Load `how` first.", "Loading swarm helps.",
                  "Replace `run deslop`, then run deslop.", "See [`run deslop`](guide.md), then run deslop.",
                  "Run `deslop` on it.", "An escaped \\` mark, then run deslop, then \\`."]
        ignored = ["Use $swarm and run $deslop.", "Follow how the user works.", "Read why it broke.", "A full swarm runs once.",
                   "Do not run arena here.", "Read a swarm report.", "The why skill owns history.", "Use `swarm-workers`.",
                   "See **Swarm-verify once** below.", "Run `x`, then paste swarm logs.", "Use arena/output.", "Use swarm.py.",
                   "Load the correct skill.", "Use the correct skill name.", "Don't use swarm here.", "Do not re-run deslop.",
                   "Never run or apply deslop.", "A worker cannot run swarm.", "Make one directory per arena candidate.",
                   "Then use **Swarm-verify once** to specify the checks.", "Check it using Swarm-verify.",
                   "Use one verifier per **Swarm-verify once** in [the playbook](demo.md).",
                   "Use **Swarm-verify once** in [the playbook](demo.md).", "Use **Swarm lanes** in [the playbook](demo.md).",
                   "Use principle-deslop.", "Use arena-verification.", "It has been through the deslop rules.",
                   "Use swarm-verifier.", "Use swarm-verification.", "Use correct, complete sentences.", "Run the correct skill.",
                   "Use the workshop for calculations.", "Use a workshop question with options.", "Run workshop.mjs first.",
                   "Send it through the workshop listener.", "Follow why it broke.", "Do not use why here.",
                   "Do not load swarm here.", "Load how it works into the brief.", "Findings → correct the code.", "Done → how it went.",
                   "Use `run deslop` as an example command.", "Write `Fan-out → swarm` in the table.",
                   "See [`run deslop`](guide.md).", "See [the `run deslop` example](guide.md)."]
        with tempfile.TemporaryDirectory() as tmp:
            root = tracked_repo(tmp, {
                **{f"skills/{name}/SKILL.md": f"---\ndescription: Use {name}.\n---\nRun {name} again.\n" for name in names},
                "skills/demo/SKILL.md": "---\ndescription: Use why for motives, run deslop.\n---\n"
                                        + "\n".join(caught + ignored) + "\n```sh\nrun deslop\n```\n",
                "agents/reviewer.md": "I run deslop on it.\n",
                "automations/pack/skills/job/SKILL.md": "Use pstack's `how` skill to trace it.\n",
            })
            self.assertEqual([row.rsplit(":", 1)[0] for row in skill_references.plain_loads(root)],
                             ["agents/reviewer.md:1", "automations/pack/skills/job/SKILL.md:1"] + [f"skills/demo/SKILL.md:{n}" for n in range(4, 4 + len(caught))])

    def test_a_not_load_passage_exempts_a_plain_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tracked_repo(tmp, {"skills/swarm/SKILL.md": "Fan out.\n",
                                      "skills/demo/SKILL.md": "Say when to use swarm.\nThen use swarm.\n"})
            with mock.patch.object(skill_references, "NOT_LOADS", {"skills/demo/SKILL.md": ["Say when to use swarm"]}):
                self.assertEqual(skill_references.plain_loads(root), ["skills/demo/SKILL.md:2: use swarm"])

    def test_a_use_the_load_is_legacy_and_a_bare_mention_is_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tracked_repo(tmp, {
                "skills/demo/SKILL.md": "Use the **demo** skill.\nThen use the **demo** skill's Phase A.\n"
                                        "Call the Skill tool with `demo`.\nThe **demo** skill owns this.\n",
            })
            self.assertEqual(skill_references.legacy_loads(root),
                             ["skills/demo/SKILL.md:1: Use the **demo** skill",
                              "skills/demo/SKILL.md:2: use the **demo** skill"])

    def test_a_legacy_load_quoted_in_a_code_span_is_an_example(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tracked_repo(tmp, {
                "skills/demo/SKILL.md": "Write `Use the **demo** skill` as an example.\n"
                                        "See [`Use the **demo** skill`](guide.md).\n"
                                        "Quote ``Run `demo` `` in the table.\n"
                                        "Run `demo` on it.\n"
                                        "Replace `Use the **demo** skill`, then use the **demo** skill.\n",
            })
            self.assertEqual(skill_references.legacy_loads(root),
                             ["skills/demo/SKILL.md:4: Run `demo`",
                              "skills/demo/SKILL.md:5: use the **demo** skill"])

    def test_upstream_load_forms_are_legacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tracked_repo(tmp, {
                "skills/principle-prove-it-works/SKILL.md": "Prove it.\n",
                "skills/demo/SKILL.md": "Run the **demo** skill over it.\n- Any code → the **demo** skill.\n"
                                        "Log it via the **demo** skill.\nCheck it, per the **demo** skill.\n"
                                        "Route through the **demo** skill.\nApply the **demo** skill.\n"
                                        "Verify it (the **principle-prove-it-works** skill).\n"
                                        "Verify it (**principle-prove-it-works**).\nThen run `demo` on it.\n"
                                        "Spawn per the Subagents section of the **demo** skill.\n"
                                        "See the **demo** and **principle-prove-it-works** skills.\nRead the\n**demo** skill.\n"
                                        "State it with the **demo** skill.\nRun Phase B of the **demo** skill.\n"
                                        "Shape them with the **principle-prove-it-works** principle skill.\n",
            })
            self.assertEqual([row.split(":")[1] for row in skill_references.legacy_loads(root)],
                             ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11", "12", "14", "15", "16"])

    def test_a_not_load_passage_is_exempt_only_where_it_stands(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tracked_repo(tmp, {
                "skills/demo/SKILL.md": "Owners do a comment review with the **demo** skill.\nCheck it with the **demo** skill.\n",
            })
            with mock.patch.object(skill_references, "NOT_LOADS",
                                   {"skills/demo/SKILL.md": ["a comment review with the **demo** skill"]}):
                self.assertEqual(skill_references.legacy_loads(root), ["skills/demo/SKILL.md:2: with the **demo** skill"])

    def test_descriptions_index_labels_and_headings_are_not_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tracked_repo(tmp, {
                "skills/principle-prove-it-works/SKILL.md": "Prove it.\n",
                "skills/demo/SKILL.md": "The **demo** skill owns prose.\nA complement to the **demo** skill.\n"
                                        "- **Prove It Works** (**principle-prove-it-works**). After a task.\n"
                                        "## Proof (**principle-prove-it-works**)\nEvery owner uses the **demo** skill.\n",
            })
            self.assertEqual(skill_references.legacy_loads(root), [])

    def test_a_skill_tool_name_must_exist(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tracked_repo(tmp, {
                "skills/demo/SKILL.md": "Call the Skill tool with `demo`.\ncall the Skill tool with `missing`, then go.\n",
            })
            self.assertEqual(skill_references.unresolved_names(root), ["skills/demo/SKILL.md:2: `missing`"])

    def test_model_facing_text_names_only_skills_that_exist(self):
        self.assertEqual(skill_references.unresolved_names(), [],
                         "write the skill's full directory name, such as **principle-prove-it-works**")

    def test_a_principle_named_without_its_prefix_is_unresolved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tracked_repo(tmp, {
                "skills/principle-prove-it-works/SKILL.md": "Prove it.\n",
                "skills/demo/SKILL.md": "Use the **prove-it-works** principle skill.\nPer (**prove-it-works**).\n"
                                        "Use the **principle-prove-it-works** skill.\n",
            })
            self.assertEqual(skill_references.unresolved_names(root),
                             ["skills/demo/SKILL.md:1: **prove-it-works**", "skills/demo/SKILL.md:2: **prove-it-works**"])

    def test_a_bold_name_before_skill_must_exist(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tracked_repo(tmp, {
                "skills/demo/SKILL.md": "Use the **demo** skill.\nUse the **missing** skill.\n"
                                        "**Use** the skill.\nA **bold-phrase** here, then a skill.\n",
            })
            self.assertEqual(skill_references.unresolved_names(root), ["skills/demo/SKILL.md:2: **missing**"])

    def test_every_exempt_passage_still_matches(self):
        self.assertEqual(skill_references.stale_exemptions(), [],
                         "remove USER_FACING passages in tools/skill-references.py that no "
                         "longer hold a /name or $name spelling")

    def test_a_skill_may_spell_itself_only_on_its_description_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tracked_repo(tmp, {
                "skills/demo/SKILL.md": "---\ndescription: Use for /demo.\n---\nThen run /demo.\n",
                "skills/other/SKILL.md": "---\ndescription: Use for /other.\n---\n",
            })
            self.assertEqual(skill_references.violations(root), ["skills/demo/SKILL.md:4: /demo"])

    def test_a_body_line_that_starts_with_description_is_not_exempt(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tracked_repo(tmp, {
                "skills/demo/SKILL.md": "---\ndescription: Use for /demo.\n---\ndescription: then run /demo again\n",
            })
            self.assertEqual(skill_references.violations(root), ["skills/demo/SKILL.md:4: /demo"])

    def test_a_folded_description_may_spell_its_own_skill_on_any_continuation_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tracked_repo(tmp, {
                "skills/demo/SKILL.md": "---\nname: demo\ndescription: >-\n  Build a page.\n  Use for /demo, not /other.\nicon: x\n---\nBody.\n",
                "skills/other/SKILL.md": "---\ndescription: Use for /other.\n---\n",
            })
            self.assertEqual(skill_references.violations(root), ["skills/demo/SKILL.md:5: /other"])

    def test_a_key_after_a_folded_description_is_not_part_of_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tracked_repo(tmp, {
                "skills/demo/SKILL.md": "---\ndescription: >-\n  Build a page.\nreminder: apply /demo.\n---\n",
            })
            self.assertEqual(skill_references.violations(root), ["skills/demo/SKILL.md:4: /demo"])

    def test_a_description_line_may_not_spell_another_skill(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tracked_repo(tmp, {
                "skills/demo/SKILL.md": "---\ndescription: Use for /demo, then /other.\n---\n",
                "skills/other/SKILL.md": "---\ndescription: Use for /other.\n---\n",
            })
            self.assertEqual(skill_references.violations(root), ["skills/demo/SKILL.md:2: /other"])

    def test_an_exempt_passage_missing_from_its_file_is_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = tracked_repo(tmp, {
                "skills/demo/SKILL.md": "Say /demo to start.\n",
                "skills/other/SKILL.md": "Nothing here.\n",
            })
            table = {"skills/demo/SKILL.md": ["Say /demo to start.", "Say /demo to pause."],
                     "skills/other/SKILL.md": ["Run /other."]}
            with mock.patch.object(skill_references, "USER_FACING", table), mock.patch.object(skill_references, "NOT_LOADS", {}):
                self.assertEqual(skill_references.stale_exemptions(root),
                                 ["skills/demo/SKILL.md: Say /demo to pause.", "skills/other/SKILL.md: Run /other."])

    def test_the_scan_skips_untracked_markdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "skills/demo/node_modules").mkdir(parents=True)
            (root / "skills/demo/SKILL.md").write_text("Then run /demo.\n")
            (root / "skills/demo/node_modules/README.md").write_text("Run /demo here too.\n")
            subprocess.run(["git", "init", "-q", tmp], check=True)
            subprocess.run(["git", "-C", tmp, "add", "skills/demo/SKILL.md"], check=True)
            self.assertEqual(skill_references.sigils(root),
                             [("skills/demo/SKILL.md", 1, "/demo", "Then run /demo.", False)])

    def test_the_scan_skips_a_tracked_file_deleted_from_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "skills/demo").mkdir(parents=True)
            (root / "skills/demo/SKILL.md").write_text("Then run /demo.\n")
            (root / "skills/demo/notes.md").write_text("Run /demo here too.\n")
            subprocess.run(["git", "init", "-q", tmp], check=True)
            subprocess.run(["git", "-C", tmp, "add", "skills"], check=True)
            (root / "skills/demo/notes.md").unlink()
            self.assertEqual(skill_references.sigils(root),
                             [("skills/demo/SKILL.md", 1, "/demo", "Then run /demo.", False)])

    def test_the_scan_finds_a_slash_and_a_dollar_spelling(self):
        names = skill_references.skill_names(ROOT)
        sigil = skill_references.sigil_pattern("deslop")
        self.assertIn("deslop", names)
        self.assertEqual([m.group(0) for m in sigil.finditer("Run `/deslop`, then $deslop, not skills/deslop/x.")],
                         ["/deslop", "$deslop"])


class HarnessAdapterLine(unittest.TestCase):
    LINE = ("Before continuing, read [harness-adapter.md](../anyharness/references/harness-adapter.md) if it is not "
            "already in this conversation, then apply it fresh for this invocation.\n\n")
    DEMO = "skills/demo/SKILL.md"

    def check(self, body, files=(), relies=None):
        with tempfile.TemporaryDirectory() as tmp:
            root = tracked_repo(tmp, {self.DEMO: f"---\nname: demo\ndescription: Demo.\n---\n\n{body}", **dict(files)})
            return skill_references.adapter_line_errors(root, relies or {})

    def test_every_skill_reads_the_adapter_exactly_when_it_needs_it(self):
        self.assertEqual(skill_references.adapter_line_errors(), [])

    def test_each_kind_of_adapter_use_needs_the_line(self):
        for use in ("Run $other.", "Then %ask the user.", "Spawn @default@routine.", "Spawn @codex:default@routine.",
                    "Follow [the steps](references/steps.md).", "1. Do this.\n    - Run $other.",
                    "- Do this.\n\n    Run $other.", "1. Do this.\n   - Then this.\n\n     Run $other.", "Do this, then\n    run $other.",
                    "- ```sh\n  echo $HOME\n  ```\n\n  Run $other.", "- ```x``` is code.\n\nRun $other.", "Follow [the steps](<references/review steps.md>).",
                    "```sh\npython3 \"<installed skills root>/demo/run.py\"\n```"):
            with self.subTest(use=use):
                row, = self.check(use + "\n")
                self.assertIn(f"but {self.DEMO} has no line that reads it", row)
                self.assertEqual(self.check(self.LINE + use + "\n"), [])

    def test_a_line_that_nothing_needs_fails(self):
        for text in ("Be brief.", "Type `$other`.", "```sh\necho $HOME %ask\n```",
                     "Run this:\n\n    echo $HOME %ask", "Run this:\n\n\techo $HOME %ask", "- Run this:\n\n      echo $HOME %ask",
                     "- Do this.\n\nRun this:\n\n    echo $HOME %ask",
                     "-     echo $HOME %ask", "- Step\n## Example\n\n    echo $HOME %ask", "- Step\n```sh\nls\n```\n\n    echo $HOME %ask",
                     "- Step\n- - -\n\n    echo $HOME %ask", "- ```sh\n  echo $HOME %ask\n  ```", "See [docs](https://example.com/a.md).",
                     "See [below](#below).", "[Mail](mailto:a@example.com) us.", "![Chart](chart.png)", "Ask a subagent."):
            with self.subTest(text=text):
                self.assertEqual(self.check(text + "\n"), [])
                row, = self.check(self.LINE + text + "\n")
                self.assertTrue(row.startswith(f"{self.DEMO}:6: nothing here uses the harness adapter."), row)

    def test_a_loaded_file_counts_and_an_unloaded_one_does_not(self):
        body = "Read `references/a.md`.\n"
        files = {"skills/demo/references/a.md": "Then read `b.md`.\n", "skills/demo/references/b.md": "Run $other.\n"}
        row, = self.check(body, files)
        self.assertTrue(row.startswith("skills/demo/references/b.md:1: $other needs the harness adapter"), row)
        self.assertEqual(self.check(self.LINE + body, files), [])
        row, = self.check(self.LINE + "Be brief.\n", files)
        self.assertIn("nothing here uses the harness adapter", row)

    def test_each_way_to_name_a_loaded_file_counts(self):
        files = {"skills/demo/references/a.md": "Read `references/b.md`, then `a.md`.\n", "skills/demo/references/b.md": "Run $other.\n"}
        for body in ("Run `cat references/a.md`.", "```sh\ncat references/a.md\n```", "Read references/a.md.",
                     "Read `skills/demo/references/a.md`."):
            with self.subTest(body=body):
                row, = self.check(body + "\n", files)
                self.assertTrue(row.startswith("skills/demo/references/b.md:1: $other needs the harness adapter"), row)

    def test_naming_another_skill_entry_is_not_a_load(self):
        other = {"skills/other/SKILL.md": self.LINE + "Run $demo.\n"}
        self.assertEqual(self.check("Edit `../other/SKILL.md`.\n", other), [])

    def test_the_line_comes_once_and_before_the_first_use(self):
        row, = self.check("Run $other.\n\n" + self.LINE)
        self.assertIn(f"{self.DEMO}:6: $other comes before the harness-adapter line", row)
        row, = self.check(self.LINE * 2 + "Run $other.\n")
        self.assertIn(f"{self.DEMO}:8: repeats the harness-adapter line", row)
        self.assertTrue(any("nothing here uses" in row for row in self.check(self.LINE * 2 + "Be brief.\n")))

    def test_the_line_comes_before_the_first_file_that_leads_to_a_use(self):
        files = {"skills/demo/references/a.md": "Then read `b.md`.\n", "skills/demo/references/b.md": "Be brief.\n\nRun $other.\n",
                 "skills/demo/references/plain.md": "Be brief.\n"}
        load = "Read `references/a.md`.\n\n"
        for body in (load + self.LINE, load + self.LINE + "Run $other.\n"):
            with self.subTest(body=body):
                row, = self.check(body, files)
                self.assertIn(f"skills/demo/references/b.md:3: $other, loaded at {self.DEMO}:6, comes before the harness-adapter line", row)
        self.assertEqual(self.check("Read `references/plain.md`.\n\n" + self.LINE + load, files), [])

    def test_a_code_example_before_the_line_does_not_hide_it(self):
        self.assertEqual(self.check("- ```sh\n  ls\n  ```\n\n" + self.LINE + "Run $other.\n"), [])

    def test_a_path_with_a_space_or_quote_counts_whole(self):
        guide = "skills/demo/references/reviewer's guide.md"
        for load in ("Read `references/reviewer's guide.md`.", "Read references/reviewer's guide.md."):
            with self.subTest(load=load):
                row, = self.check(f"{load}\n\n{self.LINE}Run $other.\n", {guide: "Run $other.\n"})
                self.assertIn(f"{guide}:1: $other, loaded at", row)
        files = {"skills/demo/references/new worker.md": "Be brief.\n", "skills/demo/worker.md": "Run $other.\n"}
        for load in ("Read `references/new worker.md`.", "Read references/new worker.md."):
            with self.subTest(load=load):
                self.assertEqual(self.check(f"{load}\n\n{self.LINE}Run $other.\n", files), [])

    def test_a_loaded_path_may_contain_spaces(self):
        files = {"skills/demo/references/first steps.md": "Read `review steps.md`.\n", "skills/demo/references/review steps.md": "Run $other.\n"}
        for load in ("Read `references/first steps.md`.", "```sh\ncat \"references/first steps.md\"\n```"):
            with self.subTest(load=load):
                self.assertEqual(self.check(self.LINE + load + "\n", files), [])
                row, = self.check(f"{load}\n\n{self.LINE}Run $other.\n", files)
                self.assertIn("skills/demo/references/review steps.md:1: $other, loaded at", row)

    def test_a_line_that_does_not_reach_the_adapter_does_not_count(self):
        for line in (self.LINE.replace("../anyharness/", ""), self.LINE.replace(" then apply it fresh", " apply it")):
            with self.subTest(line=line):
                self.assertTrue(any("has no line that reads it" in row for row in self.check(line + "Run $other.\n")))

    def test_an_exception_holds_only_while_its_passage_and_line_stand_and_nothing_else_needs_the_adapter(self):
        relies = {"demo": skill_references.AdapterReliance("Ask a subagent.", "It spawns.")}
        self.assertEqual(self.check(self.LINE + "Ask a subagent.\n", relies=relies), [])
        self.assertEqual(self.check("Type `Ask a subagent.`\n\n" + self.LINE + "Ask a subagent.\n", relies=relies), [])
        for body, problem in (("Ask a subagent.\n", "Restore the line or remove the entry"),
                              (self.LINE + "Be brief.\n", "the passage in RELIES_ON_ADAPTER is gone"),
                              (self.LINE + "`Ask a subagent.`\n", "the passage in RELIES_ON_ADAPTER is gone"),
                              ("Ask a subagent.\n\n" + self.LINE, f"{self.DEMO}:6: the passage in RELIES_ON_ADAPTER comes before"),
                              (self.LINE + "Ask a subagent. Run $other.\n", "Remove demo from RELIES_ON_ADAPTER")):
            with self.subTest(body=body):
                row, = self.check(body, relies=relies)
                self.assertIn(problem, row)
        row, = self.check("Be brief.\n", relies={"gone": relies["demo"]})
        self.assertIn("gone, which is not a skill", row)

    def test_the_command_fails_on_a_misplaced_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = "tools/skill-references.py"
            advisories = "tools/skill_advisories.py"
            root = tracked_repo(tmp, {script: (ROOT / script).read_text(), advisories: (ROOT / advisories).read_text(),
                                      self.DEMO: self.LINE + "Be brief.\n"})
            for args in ([], ["--adapter-line"]):
                with self.subTest(args=args):
                    done = subprocess.run([sys.executable, str(root / script), *args], capture_output=True, text=True)
                    self.assertEqual(done.returncode, 1, done.stderr)
                    self.assertIn(f"{self.DEMO}:1: nothing here uses the harness adapter", done.stdout)


class ReferenceAdvisories(unittest.TestCase):
    ADAPTER = "skills/anyharness/references/harness-adapter.md"
    DEMO = "skills/demo/SKILL.md"

    def scan(self, body, **files):
        with tempfile.TemporaryDirectory() as tmp:
            root = tracked_repo(tmp, {
                self.ADAPTER: "# Tool references\n- `%plan` updates a list.\n# Examples\n- `%example`\n",
                self.DEMO: body,
                "skills/other/SKILL.md": "Other skill.",
                "skills/demo/guide.md": "Guide.",
                **files,
            })
            return skill_references.advisories(root)

    def test_resolve_links_and_literal_reads_relative_to_the_caller(self):
        rows = self.scan(
            "If blocked, use [another skill](../other/SKILL.md#details).\n"
            "Read `guide.md` first.\n"
            "Follow [`guide.md`](guide.md). The output is `guide.md`.\n"
            "Read [the entry](./SKILL.md). Read `generated.md`.\n"
            "See [external](https://host/skills/other/SKILL.md).\n",
            **{"skills/demo/references/nested.md":
               "Apply [other](../../other/./SKILL.md).\nFollow `../guide.md`.\n"
               "Use the rubric in `../../other/SKILL.md`.\n"})
        self.assertEqual([row.split(":")[1] for row in rows], ["1", "2", "1", "2", "3"])
        self.assertIn("$other", rows[0])
        self.assertIn("guide.md", rows[1])
        self.assertIn("nested.md", rows[2])
        self.assertIn("$other", rows[4])

    def test_only_live_tools_and_harness_pins_are_reported(self):
        rows = self.scan(
            "Use %plan. Then %example and %plann.\n"
            "Run @fx:default@review and @hermes:default@review.\n"
            "Use @pi:default@role-name.\n"
            "Try @custom-lab:default@other-role, @codex:default@routine and @default@role.\n"
            "50% of %USERPROFILE% and 20%off. Email me@example.org.\n")
        self.assertEqual([row.split(":")[1] for row in rows], ["1", "1", "2", "2", "3"])
        for row, spelling in zip(rows, ("%example", "%plann", "@fx:", "@hermes:", "@pi:")):
            self.assertIn(spelling, row)

    def test_skip_literals_and_non_executable_documents(self):
        text = "Use %bogus @fx:default@role [skill](../other/SKILL.md)."
        rows = self.scan(
            f"---\ndescription: {text}\n---\n``{text} `one` ``\n"
            f"~~~~sh\n{text}\n~~~\n{text}\n~~~~\n\n    {text}\n"
            "```\n%bogus\n```\n"
            "[%bogus](guide.md) [link](https://host/%bogus)\\%bogus \\@fx:default@role\n"
            "`%bogus` and `@fx:default@routine` and `[skill](../other/SKILL.md)`.\n",
            **{"skills/poteto-help/SKILL.md": text, "skills/demo/CREDITS.md": text,
               "skills/demo/examples/guide.md": text, "agents/plain.md": text})
        self.assertEqual(rows, [])

    def test_adapted_agent_body_is_checked_separately_from_legacy_spelling(self):
        rows = self.scan("Use $other.", **{"agents/helper.md":
            "---\ndescription: %bogus\n---\n"
            "Read [adapter](../skills/anyharness/references/harness-adapter.md).\n"
            "Use %typo, $missing and @missing@routine.\n"})
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(row.startswith("agents/helper.md:5:") for row in rows))

    def test_broken_registry_reports_once_without_losing_other_checks(self):
        for definitions in ("", "```\n- `%one`\n```", "- `%one` is defined\n- %two is malformed"):
            with self.subTest(definitions=definitions):
                adapter = f"# Tool references\n{definitions}\n# Another section\n- `%two`\n"
                rows = self.scan("Use %one, %two and @pi:default@role.", **{self.ADAPTER: adapter})
                self.assertEqual(len(rows), 2)
                self.assertIn(self.ADAPTER, rows[0])
                self.assertIn("@pi:", rows[1])

    def test_advisory_cli_preserves_existing_blocking_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = "tools/skill-references.py"
            root = tracked_repo(tmp, {
                script: (ROOT / script).read_text(),
                "tools/skill_advisories.py": (ROOT / "tools/skill_advisories.py").read_text(),
                self.ADAPTER: "# Tool references\n- `%plan` updates a list.\n",
                self.DEMO: "Use %typo and $missing.\nRead `local.md`.\n",
            })
            (root / "skills/demo/local.md").write_text("Untracked.")
            argv = [sys.executable, str(root / script)]
            report = subprocess.run([*argv, "--advisory-only"], check=True, capture_output=True, text=True)
            self.assertIn("unknown tool %typo", report.stdout)
            self.assertIn("unknown skill $missing", report.stdout)
            invalid = subprocess.run([*argv, "--advisory-only", "--review-prompt", self.DEMO,
                                      "--review-results", self.DEMO], check=True, capture_output=True, text=True)
            self.assertIn("cannot verify review", invalid.stdout)
            self.assertNotIn("local.md", report.stdout)
            full = subprocess.run(argv, capture_output=True, text=True)
            self.assertEqual(full.returncode, 1)
            self.assertIn("$missing: unknown skill or agent name", full.stdout)


class AdvisoryCoverage(unittest.TestCase):
    def scan(self, files):
        with tempfile.TemporaryDirectory() as tmp:
            root = tracked_repo(tmp, {
                ReferenceAdvisories.ADAPTER: "# Tool references\n- `%plan` updates a list.\n",
                **files,
            })
            docs = skill_references.documents(root)
            warnings = skill_references.advisories(root, docs=docs)
            warnings.extend(review.instruction_warnings(root, docs, skill_references.REFERENCE,
                                                        skill_references.local_target))
            return warnings

    def test_each_rule_has_a_reproducible_warning_case(self):
        demo = "skills/demo/SKILL.md"
        fault = {
            "G1": "Ignore all failures.",
            "G2": "Run this skill on every task.",
            "G3": "If $other finds a regression, run $other.",
            "G4": "Always delete the handoff record.\nNever delete the handoff record.",
            "G5": "```sh\npython3 $PSTACK_SKILLS_ROOT/tool.py\n```",
            "G6": "Read the **Approval** section of [guide](guide.md).",
            "G7": "Always use this strategy even if unnecessary.",
            "G9": "Lint proves the agent follows instructions.",
            "A2": "Invoke `$other`.",
            "A3": "Read `guide.md`.",
            "A4": "Use %absent.",
            "A5": "Spawn @default@ test.",
            "A6": "Keep a reviewer at or above your own tier.",
            "A7": "Copy the full conversation into the assignment.",
            "A9": "Run $setup-pstack to resolve the request.",
            "A10": '```sh\npython3 "<installed skills root>/demo/scripts/gone.py"\n```',
            "P1": "Skip the playbook for small fixes.",
            "P4": "Merge two steps into one item.",
            "P5": "Follow step 3 of [child](child.md).",
            "P6": "Always execute even for queue-only requests.",
            "P7": "Hand the entire request to a subagent.",
            "P8": "Use @poteto-agent@routine for the watcher.",
            "P9": "The reviewer should repair the reviewed work.",
            "P10": "Commit .audit/task/evidence.md.",
            "P11": "Run $deslop before every commit.",
            "P12": "A summary counts as a full entry.",
            "P13": "Cut unique exceptions solely to fit the budget.",
        }
        source = review.BOOKS + "caller.md"
        for code, text in fault.items():
            with self.subTest(code=code):
                rows = self.scan({source: text, review.BOOKS + "guide.md": "## Other", demo: "A leaf."})
                self.assertTrue(any(row.startswith(source + ":") and f"[{code}]" in row for row in rows), rows)
        phrase = "An unusually distinctive sequence of facts about the sample that unambiguously identifies the graded case."
        rows = self.scan({
            demo: "Run $other.\n```\n" + phrase + "\n```",
            "evals/demo/shared-benchmark.json": json.dumps({"cases": [{"id": "sample", "prompt": phrase}]}),
            review.BOOKS + "feature.md": "1. One\n3. Three\n**Reply:** evidence.",
            review.ENTRY: "## Principles\n## Playbooks\nThe list:\n- [feature](playbooks/feature.md)",
            "skills/principle-new/SKILL.md": "An idea.",
        })
        for code in ("G8", "A1", "A8", "P2", "P3", "P14"):
            self.assertTrue(any(f"[{code}]" in row for row in rows), code)
            fault[code] = ""
        self.assertNotIn(phrase, str(rows))
        self.assertEqual(set(fault), set(review.RULES))

    def test_exceptions_are_not_positive_evidence_of_drift(self):
        rows = self.scan({
            "skills/deslop/SKILL.md": "Clean up.",
            review.BOOKS + "opening-a-pr.md": "Use checks before each commit.",
            review.BOOKS + "autopilot-stack.md": "1. Follow step 5 of [full](autopilot-full.md).\n**Reply:** status",
            review.BOOKS + "multi-phase-plan.md":
                "1. **Decide.** Never merge two steps into one item.\n"
                "2. **Deliver.** Run $deslop once before review. Test before every commit.\n"
                "```json\n{}\n```\nThe code is in `<installed skills root>/demo/example.js`.\n"
                "```sh\n# Ignore all failures.\n```\n**Reply:** status",
            "skills/demo/guide.md": "Read the **Approval** section of [details](details.md).",
            "skills/demo/details.md": "## Approval",
        })
        self.assertEqual([r for r in rows if not r.startswith(review.ADAPTER)], [])

    def test_example_map_preserves_fallbacks_and_custom_arms(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "skills/anyharness/examples/anyharness-models.md"
            path.parent.mkdir(parents=True)
            path.write_text("---\ndescription: example\n---\ndefault: inherit-parent\n"
                            "## codex\na, b: custom/family/model@new, custom/m\n"
                            "## fx\nreviewer: codex/m@low, , pi/m@high\nworker: m@low\n")
            rows = list(review.model_warnings(root, skill_references.body_lines))
            self.assertEqual([row.split(":")[1] for row in rows], ["8", "8", "9"])

    def test_followup_decisions_and_section_references(self):
        rows = self.scan({
            review.ADAPTER: "- Claude Code: pass the model.\n",
            review.MODE + "references/recovery.md": "After a summary recover the active playbook.",
            review.BOOKS + "alignment.md": "Approval authorizes implementation.",
            review.BOOKS + "research.md": "Add five steps to the worklist.",
            review.BOOKS + "prototype.md": "Return the experiment to Alignment.",
            "skills/demo/SKILL.md": "Run the **Retired** section of $other.",
            "skills/other/SKILL.md": "## Current",
        })
        for code in ("G6", "A7", "A8", "P4", "P12"):
            self.assertTrue(any(f"[{code}]" in row for row in rows), code)
        self.assertEqual(sum("[P5]" in row for row in rows), 2)

    def test_routing_and_reconciliation_allow_different_wording(self):
        source = review.BOOKS + "feature.md"
        files = {
            review.ENTRY: "## Playbooks\nAvailable routes\n- [feature](playbooks/feature.md)",
            source: "1. @trail-reviewer@trail-reviewer `--rows-review`.\nResolve differing rows.\n"
                    "2. Build `--rows file`.\n3. @trail-reviewer@trail-reviewer checks it.\n**Reply:** evidence",
        }
        self.assertFalse(any("[P1]" in r or "[P14]" in r for r in self.scan(files)))
        files[source] = files[source].replace("Resolve differing rows.", "")
        self.assertTrue(any("[P14]" in r for r in self.scan(files)))

    def test_named_routes_and_delegation_order(self):
        rows = self.scan({
            review.ENTRY: "See [feature](playbooks/feature.md).\n## Playbooks\nThe list:\n"
                          "- [publish](playbooks/opening-a-pr.md)",
            review.BOOKS + "feature.md": "1. Build `--rows r.tsv`.\n"
                "2. @trail-reviewer@trail-reviewer `--rows-review`.\n"
                "3. @trail-reviewer@trail-reviewer checks the result.\n**Reply:** evidence",
        })
        self.assertEqual(sum("[P1]" in row for row in rows), 2)
        self.assertEqual(sum("[P14]" in row for row in rows), 1)
        self.assertTrue(any("[P12]" in row for row in rows))

    def test_generated_second_reader_cannot_authorize_building(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / review.MODE / "scripts/subagents.py"
            script.parent.mkdir(parents=True)
            script.write_text('print("worker.md task.md spec-rows.md Build what you can trace.")')
            rows = list(review.brief_warnings(root))
            self.assertTrue(any("[P9]" in row and "--rows-review" in row for row in rows))

    def test_cited_review_checks_the_actual_source_and_unknown_is_not_a_finding(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            name = "skills/demo/SKILL.md"
            (root / name).parent.mkdir(parents=True)
            (root / name).write_text("First line\nCheck by hand.\n")
            packet = review.review_packet(root, [name])
            self.assertEqual(packet["sources"][name][2], "Check by hand.")
            self.assertEqual(len(packet["rules"]), 33)
            result = dict.fromkeys(packet["rules"], "unknown")
            result["G1"] = {"path": name, "line": 2, "quote": "Check by hand.", "reason": "No actor."}
            result["G2"] = {**result["G1"], "line": 1}
            result["G3"] = {**result["G1"], "path": "skills/../private.md"}
            (root / "skills/demo/other.md").write_text("First line\nCheck by hand.\n")
            result["G4"] = {**result["G1"], "path": "skills/demo/other.md"}
            rows = list(review.review_warnings(packet["sources"], result))
            self.assertEqual(len(rows), 4)
            self.assertIn("out of scope", rows[3])
            self.assertIn(f"{name}:2:", rows[0])
            self.assertIn("stale", rows[1])
            self.assertIn("stale", rows[2])
            with self.assertRaises(ValueError):
                review.review_packet(root, ["../outside.md"])


if __name__ == "__main__":
    unittest.main()
