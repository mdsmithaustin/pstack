import importlib.util
import json
import ntpath
import os
import re
import runpy
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
MODE = ROOT / "skills/poteto-mode"
SCRIPT = MODE / "scripts/plan.py"
MANIFEST = json.loads((MODE / "routes.json").read_text(encoding="utf-8"))


def run(*args, cwd=None):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, cwd=cwd)


def plan(*args, cwd=None):
    done = run(*args, "--json", cwd=cwd)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def alive(pid):
    """Whether pid still runs, after a short grace for the system to reap an orphan."""
    deadline = time.monotonic() + 2
    while True:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        if time.monotonic() > deadline:
            return True
        time.sleep(0.05)


class EvidenceUsageErrors(unittest.TestCase):
    def test_every_value_flag_is_refused_when_repeated(self):
        cases = {
            "--harness": ("feature", "--harness", "codex", "--harness", "claude-code"),
            "--step": ("feature", "--step", "2", "--step", "3"),
            "--project": ("feature", "--project", ".", "--project", "."),
        }
        for flag, args in cases.items():
            with self.subTest(flag=flag):
                done = run(*args)
                self.assertEqual(done.returncode, 2, done.stdout[:80])
                self.assertEqual(done.stdout, "")
                self.assertEqual(len(done.stderr.splitlines()), 1, done.stderr)
                self.assertIn(f"{flag} was given more than once", done.stderr)

    def test_an_unknown_or_mistyped_flag_points_to_help_on_one_line(self):
        cases = {
            "--consequence": ("feature", "--consequence", "low:one caller found by grep"),
            "--route": ("feature", "--step", "3", "--route", "standard"),
            "--steps": ("feature", "--steps", "3"),
            "--bogus": ("feature", "--bogus"),
        }
        for flag, args in cases.items():
            with self.subTest(flag=flag):
                done = run(*args)
                self.assertEqual(done.returncode, 2, done.stdout[:80])
                self.assertEqual(done.stdout, "")
                self.assertEqual(len(done.stderr.splitlines()), 1, done.stderr)
                self.assertIn(flag, done.stderr)
                self.assertIn("--help", done.stderr)

    def test_an_argument_that_is_not_utf8_is_a_usage_error(self):
        cases = {
            "playbook": (b"caf\xe9",),
            "harness": ("feature", "--harness", b"caf\xe9"),
        }
        for name, args in cases.items():
            with self.subTest(argument=name):
                done = run(*args)
                self.assertEqual(done.returncode, 2, done.stderr[-200:])
                self.assertIn("not valid UTF-8", done.stderr)
                self.assertNotIn("Traceback", done.stderr)


class Worklist(unittest.TestCase):
    def test_standard_steps_carry_the_playbook_outcome_sentences(self):
        result = plan("bug-fix")
        self.assertEqual([step["name"] for step in result["steps"]],
                         ["Reproduced", "Root-caused", "Repaired", "Proven", "Landed", "Published"])
        self.assertEqual(result["steps"][0]["outcome"],
                         "**Reproduced.** The defect fires on the matching surface, under your control, on demand.")

    def test_skills_a_step_names_without_a_load_sentence_are_still_shown(self):
        root_caused = plan("bug-fix")["steps"][1]
        self.assertEqual(root_caused["uses"], ["how", "why"])

    def test_fixed_procedures_keep_the_panels_their_steps_require(self):
        loads = lambda name: {skill for step in plan(name)["steps"] for skill in step["loads"] + step["conditional"]}
        self.assertIn("swarm", loads("autopilot-full"))
        self.assertIn("arena", loads("eval"))
        designed = next(step for step in plan("feature")["steps"] if step["name"] == "Designed")
        self.assertEqual((designed["loads"], designed["conditional"]), ([], ["architect"]))

    def test_a_full_read_playbook_with_steps_still_lists_them(self):
        result = plan("multi-phase-plan")
        self.assertTrue(result["full_read"])
        self.assertEqual(len(result["steps"]), 5)
        text = run("multi-phase-plan").stdout
        self.assertIn('multi-phase-plan.md" in full.\n', text)
        self.assertIn("1. When the change is one or two files", text)
        self.assertNotIn("It has no numbered steps", text)

    def test_a_step_ends_at_the_next_heading(self):
        spec = importlib.util.spec_from_file_location("route_plan", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "playbook.md"
            path.write_text("Read this playbook in full.\n\n1. **Close.** Hand back.\n\n## Skeleton\n\n"
                            "Call the Skill tool with `swarm`.\n", encoding="utf-8")
            steps = module.read_playbook(path)[1]
        self.assertEqual(steps, [(1, "**Close.** Hand back.")])

    def test_text_says_the_plan_is_not_the_worklist_owner_and_names_loads_per_harness(self):
        claude = run("feature", "--harness", "claude-code").stdout
        codex = run("feature", "--harness", "codex").stdout
        self.assertIn("Call the Skill tool with `spec-probes`", claude)
        self.assertIn('read "${PSTACK_SKILLS_ROOT:-<poteto-mode parent directory>}/spec-probes/SKILL.md" in full', codex)

    def test_only_a_playbook_that_changes_code_lists_its_loads_before_the_first_edit(self):
        for path in sorted((MODE / "playbooks").glob("*.md")):
            entry = MANIFEST["playbooks"].get(path.stem, {})
            loads = any(step["loads"] for step in plan(path.stem)["steps"])
            steps = run(path.stem).stdout.split("\ngates:")[0]
            with self.subTest(playbook=path.stem):
                self.assertEqual("Before step 1, in order:" in steps, bool(entry.get("changes_code")) and loads)
                self.assertEqual("\n   load: " in steps, not entry.get("changes_code") and loads)
        self.assertIn("Before step 1, in order:", run("feature").stdout)
        rows = run("code-review", "--harness", "claude-code").stdout.split("\n")
        slop = next(index for index, row in enumerate(rows) if row.startswith("8. **Slop checked.**"))
        self.assertEqual(rows[slop + 1], "   load: Call the Skill tool with `deslop`")

    def test_a_scrutiny_step_that_names_no_printed_item_falls_back_to_the_item_before_the_reply(self):
        with tempfile.TemporaryDirectory() as tmp:
            mode = Path(tmp) / "skills/poteto-mode"
            shutil.copytree(MODE, mode)
            manifest = json.loads((mode / "routes.json").read_text(encoding="utf-8"))
            manifest["playbooks"]["bug-fix"]["scrutiny_step"] = "No such step"
            manifest["playbooks"]["investigation"] = {**manifest["playbooks"].get("investigation", {}), "scrutiny_step": "Clean"}
            (mode / "routes.json").write_text(json.dumps(manifest), encoding="utf-8")
            run_in = lambda *argv: subprocess.run([sys.executable, str(mode / "scripts/plan.py"), *argv, "--harness", "claude-code", "--project", tmp],
                                                  capture_output=True, text=True, check=True).stdout
            bug, investigation = run_in("bug-fix"), run_in("investigation")
        self.assertNotIn("\n   independent scrutiny: ", bug)
        self.assertIn("Wait for the subagent's result before the reply.", bug.split("\nItem before the reply, independent scrutiny: ")[1].split("\n")[0])
        self.assertNotIn("independent scrutiny", investigation)

    def test_a_load_behind_a_condition_is_not_printed_as_binding(self):
        steps = {step["name"]: step for step in plan("code-review")["steps"]}
        self.assertIn("interrogate", steps["Correctness checked"]["conditional"])
        self.assertNotIn("interrogate", steps["Correctness checked"]["loads"])
        self.assertIn("principle-boundary-discipline", steps["Boundaries checked"]["loads"])
        text = run("code-review").stdout
        self.assertIn("   only when its condition holds: For a large or contested change, also call the Skill tool with `interrogate`", text)

    def test_the_reply_line_and_its_loads_are_printed(self):
        feature = plan("feature")
        self.assertTrue(feature["reply"].startswith("**Reply:** what you built"))
        self.assertIn("Last item, the reply. **Reply:**", run("feature").stdout)
        autopilot = plan("autopilot-full")
        self.assertEqual(autopilot["reply_loads"], ["ketchup"])
        self.assertIn("Call the Skill tool with `ketchup`", run("autopilot-full", "--harness", "claude-code").stdout.split("Last item, the reply.")[1])

    def test_local_work_briefs_a_reviewer_with_no_pending_exit(self):
        with tempfile.TemporaryDirectory() as root:
            text = run("feature", cwd=root).stdout
        item = text.split("\n   independent scrutiny: ")[1].split("\n")[0]
        self.assertIn("through the `trail reviewer` role", item)
        self.assertNotIn("user's review of the branch", item)
        self.assertLess(text.index("\n   independent scrutiny: "), text.index("\n8. **Landed.**"))

    def test_local_reviewer_names_the_role_and_the_resolver_on_every_harness(self):
        with tempfile.TemporaryDirectory() as root:
            for harness in ("claude-code", "codex"):
                text = run("feature", "--harness", harness, cwd=root).stdout
                item = text.split("\n   independent scrutiny: ")[1].split("\n")[0]
                self.assertIn("Delegate review of the diff to a subagent through the `trail reviewer` role.", item)
                self.assertIn("run its resolver for `trail reviewer` with `--work-model` set to your own model and effort (on Codex, omit it), and spawn with what it prints", item)
                self.assertIn("Wait for the subagent's result before this item closes.", item)
        self.assertIn('means: read "${PSTACK_SKILLS_ROOT:-<poteto-mode parent directory>}/<name>/SKILL.md" in full', text)

    def test_feature_lists_its_page_reads_with_its_loads_before_the_first_edit_on_every_harness(self):
        for harness in ("codex", "claude-code"):
            with self.subTest(harness=harness):
                text = run("feature", "--harness", harness).stdout
                listed = text.split("Before step 1, in order:\n")[1].split("\n\n")[0].split("\n")
                spec_rows, delegation = "- read references/spec-rows.md in full", "- read references/delegation.md in full"
                self.assertIn(spec_rows, listed)
                self.assertIn(delegation, listed)
                at = lambda skill: next(index for index, row in enumerate(listed) if f"{skill}`" in row or f"/{skill}/SKILL.md" in row)
                self.assertLess(at("principle-model-the-domain"), listed.index(spec_rows))
                self.assertLess(listed.index(spec_rows), at("spec-probes"))
                self.assertLess(at("principle-separate-before-serializing-shared-state"), listed.index(delegation))
                self.assertLess(listed.index(delegation), at("pstack-harness"))
        self.assertIn({"read": "references/spec-rows.md"}, plan("feature")["before_first_edit"])

    def test_a_page_read_after_the_first_edit_prints_under_its_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            mode = Path(tmp) / "skills/poteto-mode"
            shutil.copytree(MODE, mode, ignore=shutil.ignore_patterns("node_modules"))
            playbook = mode / "playbooks/feature.md"
            text = playbook.read_text(encoding="utf-8")
            playbook.write_text(text.replace("8. **Landed.** ", "8. **Landed.** Read [endpoint](../references/endpoint.md). ", 1), encoding="utf-8")
            done = subprocess.run([sys.executable, str(mode / "scripts/plan.py"), "feature", "--harness", "codex", "--project", tmp],
                                  capture_output=True, text=True, check=True).stdout
        rows = done.split("\n")
        landed = next(index for index, row in enumerate(rows) if row.startswith("8. **Landed.**"))
        self.assertEqual(rows[landed + 1], "   load: read references/endpoint.md in full")
        self.assertNotIn("endpoint.md", done.split("This output is not the worklist.")[0])

    def test_a_playbook_that_changes_no_code_prints_a_page_read_under_its_step(self):
        rows = run("code-review", "--harness", "claude-code").stdout.split("\n")
        checked = next(index for index, row in enumerate(rows) if row.startswith("7. **Correctness checked.**"))
        self.assertEqual(rows[checked + 1], '   load: read "${PSTACK_SKILLS_ROOT:-<poteto-mode parent directory>}/interrogate/'
                                            'references/code-quality-review.md" in full')

    def test_a_read_behind_a_condition_is_not_a_load(self):
        spec = importlib.util.spec_from_file_location("route_plan", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        text = "**Done.** It holds. If it is gated, read [gated publish](../references/gated-publish.md). Read [spec rows](../references/spec-rows.md)."
        self.assertEqual(module.step_reads(text, MODE / "playbooks"), ["references/spec-rows.md"])

    def test_the_plan_prints_no_rule_line_of_its_own_under_the_build_or_rows_step(self):
        for path in sorted((MODE / "playbooks").glob("*.md")):
            with self.subTest(playbook=path.stem):
                rows = run(path.stem).stdout.split("\n")
                self.assertFalse([row for row in rows if row.startswith(("   implementation: ", "   rows file: "))])
        outcomes = {step["name"]: step["outcome"] for step in plan("feature")["steps"]}
        self.assertIn("`.audit/<task-slug>/spec-rows.tsv`", outcomes["Specified"])
        self.assertIn("A delegate built the change", outcomes["Built"])

    def test_the_proof_step_prints_where_its_review_brief_is(self):
        rows = run("feature").stdout.split("\n")
        proven = next(row for row in rows if row.startswith("7. **Proven.**"))
        self.assertIn("Review from rows", proven)
        self.assertIn("references/spec-rows.md", proven)

    def test_the_build_step_ends_the_reads_listed_before_the_first_edit(self):
        self.assertEqual({name for name, entry in MANIFEST["playbooks"].items() if entry.get("build_step")},
                         {"feature", "bug-fix", "refactoring"})
        for name in ("bug-fix", "refactoring"):
            with self.subTest(playbook=name):
                self.assertIn({"read": "references/delegation.md"}, plan(name)["before_first_edit"])

    def test_the_review_waits_in_the_item_of_the_step_that_briefs_the_reviewer(self):
        scrutinized = {name: entry["scrutiny_step"] for name, entry in MANIFEST["playbooks"].items() if entry.get("scrutiny_step")}
        self.assertEqual(set(scrutinized), {"feature", "bug-fix", "refactoring", "perf-issue"})
        for name, step_name in scrutinized.items():
            result = plan(name)
            with self.subTest(playbook=name):
                rows = run(name).stdout.split("\n")
                held = [index for index, row in enumerate(rows) if row.startswith("   independent scrutiny: ")]
                self.assertEqual(len(held), 1)
                self.assertIn("Wait for the subagent's result before this item closes.", rows[held[0]])
                self.assertFalse(any(row.startswith("Item before the reply") for row in rows))
                item = next(row for row in reversed(rows[:held[0]]) if re.match(r"\d+\. ", row))
                target = next(step for step in result["steps"] if step["name"] == step_name)
                self.assertIn(target["outcome"], item)
                self.assertEqual([step["name"] for step in result["steps"] if step["number"] > target["number"] and step["outcome"] in item], [])

    def test_a_code_playbook_with_no_reviewer_step_keeps_the_review_before_the_reply(self):
        unscrutinized = [name for name, entry in MANIFEST["playbooks"].items() if entry.get("changes_code") and not entry.get("scrutiny_step")]
        self.assertIn("babysit", unscrutinized)
        for name in unscrutinized:
            with self.subTest(playbook=name):
                self.assertIsNone(plan(name)["scrutiny_step"])
                text = run(name).stdout
                item = text.split("\nItem before the reply, independent scrutiny: ")[1].split("\n")[0]
                self.assertIn("Wait for the subagent's result before the reply.", item)
                self.assertNotIn("\n   independent scrutiny: ", text)

    def test_the_playbook_path_is_portable(self):
        result = plan("feature")
        self.assertEqual(result["file"], '"${PSTACK_SKILLS_ROOT:-<poteto-mode parent directory>}/poteto-mode/playbooks/feature.md"')
        self.assertNotIn(str(ROOT), run("feature").stdout)

    def test_a_playbook_that_changes_no_code_names_no_scrutiny(self):
        self.assertIsNone(plan("shipping")["scrutiny"])

    def test_index_shaped_playbook_is_read_in_full(self):
        self.assertIn("in full. It has no numbered steps.", run("opening-a-pr").stdout)

    def test_unknown_playbook_is_a_usage_error(self):
        self.assertEqual(run("nope").returncode, 2)


class ConditionalLoads(unittest.TestCase):
    maxDiff = None
    LOAD = re.compile(r"Skill tool with `([a-z0-9-]+)`")
    SENTENCE = re.compile(r"(?<=[.!?])\s+")
    CONDITION = re.compile(r"^\W*(?:In|For)\b|\b(?:if|when|whenever|unless|once|where|otherwise)\b"
                           r"|\bonly (?:when|if|for|on|in)\b|\s+only[.!?]?$"
                           r"|\bor call the Skill tool\b", re.I)

    def test_no_playbook_prints_a_load_whose_sentence_names_a_condition_as_binding(self):
        spec = importlib.util.spec_from_file_location("route_plan", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        wrong = []
        for path in sorted((MODE / "playbooks").glob("*.md")):
            printed = {step["number"]: step["loads"] for step in plan(path.stem)["steps"]}
            for number, text in module.read_playbook(path)[1]:
                sentences = self.SENTENCE.split(text)
                plain = {skill for s in sentences if not self.CONDITION.search(s) for skill in self.LOAD.findall(s)}
                wrong += [f"{path.stem} step {number}: {skill}: {s}" for s in sentences if self.CONDITION.search(s)
                          for skill in self.LOAD.findall(s) if skill in printed[number] and skill not in plain]
        self.assertEqual(wrong, [], "Open a conditional load's sentence with its condition, such as "
                                    "\"When <condition>, call the Skill tool with `<name>`.\", so the plan prints it as conditional.")

    def test_the_plan_does_not_depend_on_which_sibling_skills_are_installed(self):
        args = ["bug-fix", "--project", "/"]
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(MODE, Path(tmp) / "skills/poteto-mode")
            alone = subprocess.run([sys.executable, str(Path(tmp) / "skills/poteto-mode/scripts/plan.py"), *args],
                                   capture_output=True, text=True)
        self.assertEqual(alone.returncode, 0, alone.stderr)
        self.assertEqual(alone.stdout, run(*args).stdout)

    def test_every_skill_a_step_names_exists_in_this_repository(self):
        named = {skill for path in (MODE / "playbooks").glob("*.md")
                 for step in plan(path.stem)["steps"]
                 for skill in step["uses"]}
        self.assertTrue(named)
        self.assertEqual({skill for skill in named if not (ROOT / "skills" / skill / "SKILL.md").is_file()}, set())


class RenderedRules(unittest.TestCase):
    def test_every_scrutinized_playbook_prints_the_opening_prose(self):
        for name, entry in MANIFEST["playbooks"].items():
            if entry.get("scrutiny_step"):
                with self.subTest(playbook=name):
                    self.assertIn("   opening prose, kept with the first item: ", run(name).stdout)

    def test_the_plan_maps_the_skill_tool_phrase_off_claude_code(self):
        mapped = 'On this harness, "Call the Skill tool with `<name>`" means: read "${PSTACK_SKILLS_ROOT:-<poteto-mode parent directory>}/<name>/SKILL.md" in full.'
        self.assertIn(mapped, run("refactoring", "--harness", "codex").stdout)
        for name in sorted(path.stem for path in (MODE / "playbooks").glob("*.md")):
            with self.subTest(playbook=name):
                codex = run(name, "--harness", "codex").stdout
                self.assertEqual("call the skill tool" in codex.replace(mapped, "").lower(), mapped in codex)
                self.assertNotIn("On this harness", run(name, "--harness", "claude-code").stdout)


class EntryPlanCommand(unittest.TestCase):
    BASE = "<this skill's base directory>"

    def command(self):
        entry = (MODE / "SKILL.md").read_text(encoding="utf-8")
        blocks = re.findall(r"```sh\n(.*?)\n```", entry.split("print its plan", 1)[1], re.DOTALL)
        self.assertTrue(blocks, "the entry prints no plan command")
        return blocks[0]

    def test_filled_command_runs_from_another_directory_with_nothing_set(self):
        command = self.command()
        with tempfile.TemporaryDirectory() as tmp:
            skills = Path(tmp) / "installed skills"
            skills.mkdir()
            (skills / "poteto-mode").symlink_to(MODE, target_is_directory=True)
            elsewhere = Path(tmp) / "elsewhere"
            elsewhere.mkdir()
            filled = (command.replace(self.BASE, str(skills / "poteto-mode"))
                      .replace("<file-stem>", "feature")
                      .replace("<claude-code|codex|grok|hermes|other>", "claude-code")
                      .replace("python3", f'"{sys.executable}"', 1))
            env = {name: value for name, value in os.environ.items() if not name.startswith("PSTACK_")}
            done = subprocess.run(filled, shell=True, capture_output=True, text=True, cwd=elsewhere, env=env)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.startswith("playbook: feature"), done.stdout)
        self.assertIn("Then one item per step:", done.stdout)


class OneStep(unittest.TestCase):
    def test_step_prints_that_step_and_no_other(self):
        done = run("bug-fix", "--step", "2")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("2. **Root-caused.** One mechanism explains the symptom", done.stdout)
        self.assertIn("rule them out until one survives", done.stdout)
        self.assertNotIn("**Reproduced.**", done.stdout)
        self.assertNotIn("**Repaired.**", done.stdout)

    def test_step_keeps_indented_sub_items(self):
        text = run("feature", "--step", "5").stdout
        for label in ("Blocking first steps", "Independent workstreams", "Shared mutable state", "Smallest safe decomposition"):
            self.assertIn(label, text)
        self.assertNotIn("**Built.**", text)

    def test_step_text_is_the_playbook_text(self):
        source = (MODE / "playbooks/perf-issue.md").read_text(encoding="utf-8")
        line = next(line for line in source.split("\n") if line.startswith("4. "))
        self.assertIn(line, run("perf-issue", "--step", "4").stdout)

    def test_step_prints_the_playbook_gates_for_recovery(self):
        built = run("feature", "--step", "6", "--harness", "claude-code").stdout
        for gate in ("- preserve: run", "- documentation: Call the Skill tool with `documentation-impact`", "- comments: Call the Skill tool with `no-comments`"):
            self.assertIn(gate, built)
        self.assertIn("- cleanup: Call the Skill tool with `deslop`, before every commit or amend.", built)
        investigation = run("investigation", "--step", "1").stdout
        self.assertIn("- preserve: run", investigation)
        self.assertNotIn("deslop", investigation)

    def test_step_maps_the_skill_tool_phrase_off_claude_code(self):
        codex = run("feature", "--step", "6", "--harness", "codex").stdout
        self.assertIn('means: read "${PSTACK_SKILLS_ROOT:-<poteto-mode parent directory>}/<name>/SKILL.md" in full.', codex)
        self.assertIn('- documentation: read "${PSTACK_SKILLS_ROOT:-<poteto-mode parent directory>}/documentation-impact/SKILL.md" in full', codex)
        self.assertNotIn("On this harness", run("feature", "--step", "6", "--harness", "claude-code").stdout)

    def test_missing_step_and_unknown_playbook_are_usage_errors(self):
        self.assertEqual(run("bug-fix", "--step", "9").returncode, 2)
        self.assertEqual(run("nope", "--step", "1").returncode, 2)

    def test_the_plan_names_the_step_command(self):
        self.assertIn("`bug-fix --step <number>`", run("bug-fix").stdout)
        self.assertNotIn("--step", run("opening-a-pr").stdout)


class StepRecovery(unittest.TestCase):
    def test_a_step_that_runs_opening_a_pr_keeps_its_commits(self):
        line = "   still commit when the push or PR is skipped"
        for name, entry in MANIFEST["playbooks"].items():
            for step in plan(name)["steps"]:
                with self.subTest(playbook=name, step=step["number"]):
                    printed = run(name, "--step", str(step["number"])).stdout
                    self.assertEqual(line in printed.split("\n"), step["runs_pr"])
        self.assertNotIn("still commit", run("babysit", "--step", "5").stdout)

class OneStepUsageErrors(unittest.TestCase):
    def test_json_is_refused_with_a_step(self):
        done = run("feature", "--step", "3", "--json")
        self.assertEqual(done.returncode, 2, done.stdout[:80])
        self.assertEqual(done.stdout, "")
        self.assertEqual(len(done.stderr.splitlines()), 1, done.stderr)
        self.assertIn("Drop --json", done.stderr)


class BindingRegime(unittest.TestCase):
    def test_outcome_first_playbooks_allow_another_route_but_keep_limits(self):
        for text in (run("code-review").stdout, run("code-review", "--step", "10").stdout):
            self.assertIn("Outcome-first playbook: each step's bold outcome and its defining sentence bind.", text)
            self.assertIn("Every prohibition, authorization limit, and confidentiality rule in a step binds.", text)

    def test_other_playbooks_are_followed_as_written(self):
        for name in ("babysit", "visual-parity", "autonomous-run", "shipping"):
            for text in (run(name).stdout,):
                self.assertIn("Follow each step of this playbook as written.", text, name)
                self.assertNotIn("default route", text, name)
                self.assertIn("Every prohibition, authorization limit, and confidentiality rule", text, name)
        self.assertIn("Follow each step of this playbook as written.", run("babysit", "--step", "1").stdout)

    def test_every_outcome_first_step_opens_with_a_bold_outcome_and_a_sentence(self):
        self.assertEqual(len(MANIFEST["outcome_first"]), 11)
        for name in MANIFEST["outcome_first"]:
            for line in (MODE / "playbooks" / f"{name}.md").read_text(encoding="utf-8").split("\n"):
                if re.match(r"\d+\. ", line):
                    self.assertRegex(line, r"^\d+\. \*\*[A-Z][^*`(]*\.\*\* \S", f"{name}: {line[:60]}")


class GatesAndEndpoint(unittest.TestCase):
    def test_cleanup_and_its_comment_prose_run_per_commit(self):
        gates = {gate["id"]: gate["when"] for gate in plan("feature")["gates"]}
        self.assertEqual((gates["cleanup"], gates["comment-prose"]), ("before every commit or amend",) * 2)
        self.assertTrue(gates["preserve"].startswith("before every commit"))

    def test_recap_is_opt_in(self):
        recap = next(gate for gate in plan("feature")["gates"] if gate["id"] == "recap")
        self.assertIn("only when the user or the repository", recap["when"])

    def test_a_gate_scoped_to_playbooks_reaches_only_those(self):
        self.assertIn("spec-conformance", [gate["id"] for gate in plan("feature")["gates"]])
        self.assertNotIn("spec-conformance", [gate["id"] for gate in plan("refactoring")["gates"]])

    def test_every_playbook_gets_the_preserve_gate(self):
        for name in ("investigation", "babysit", "opening-a-pr", "feature"):
            self.assertIn("preserve", [gate["id"] for gate in plan(name)["gates"]], name)
        self.assertEqual([gate["id"] for gate in plan("investigation")["gates"]], ["preserve", "reply-prose"])

    def test_a_playbook_that_changes_nothing_gets_no_publication_endpoint(self):
        for name in ("investigation", "code-review", "research"):
            result = plan(name)
            self.assertEqual(result["default_endpoint"], "what this playbook's Reply line names", name)
            self.assertNotIn("PR", result["default_endpoint"], name)

    def test_every_code_step_that_runs_opening_a_pr_keeps_its_commits(self):
        line = "   still commit when the push or PR is skipped"
        found = set()
        for path in sorted((MODE / "playbooks").glob("*.md")):
            numbers, number = [], None
            for row in path.read_text(encoding="utf-8").split("\n"):
                start = re.match(r"(\d+)\. ", row)
                if start:
                    number = start.group(1)
                elif row.startswith(("#", "**Reply:**")):
                    number = None
                if number and re.search(r"\bRun \*\*Opening a PR\*\*", row):
                    numbers.append(number)
            if not numbers:
                continue
            found.add(path.stem)
            entry = MANIFEST["playbooks"].get(path.stem, {})
            with self.subTest(playbook=path.stem):
                self.assertTrue(entry.get("changes_code"), "a playbook that runs Opening a PR changes code")
                text = run(path.stem).stdout.split("\n")
                for number in dict.fromkeys(numbers):
                    at = next(index for index, row in enumerate(text) if row.startswith(f"{number}. "))
                    self.assertEqual(text[at + 1], line)
        publish_without_the_step = {"babysit", "autonomous-run", "opening-a-pr"}
        code = {name for name, entry in MANIFEST["playbooks"].items() if entry.get("changes_code")}
        self.assertEqual(found, code - publish_without_the_step)

    def test_a_playbook_that_changes_no_code_gets_no_commit_line(self):
        for name in ("code-review", "shipping", "investigation", "autopilot-full"):
            with self.subTest(playbook=name):
                self.assertFalse(any(step["runs_pr"] for step in plan(name)["steps"]))
                self.assertNotIn("still commit", run(name).stdout)

    def test_the_endpoint_reference_owns_the_commit_rule_for_a_skipped_pr(self):
        endpoint = (MODE / "references/endpoint.md").read_text(encoding="utf-8")
        self.assertIn("A skipped push or PR never skips that step's commits.", endpoint)


class RepositoryEndpoint(unittest.TestCase):
    PUSHED = "a pushed branch, named in the reply"
    GIT_ENV = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        (self.bin / "git").symlink_to(shutil.which("git"))

    def tool(self, name, script="exit 0"):
        path = self.bin / name
        path.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
        path.chmod(0o755)

    def repo(self, *urls):
        path = Path(tempfile.mkdtemp(dir=self.root))
        subprocess.run(["git", "init", "-q", str(path)], check=True, env=self.GIT_ENV)
        for index, url in enumerate(urls):
            subprocess.run(["git", "-C", str(path), "remote", "add", f"r{index}", url], check=True, env=self.GIT_ENV)
        return path

    def run_plan(self, project, *args, **env):
        env = {"PATH": str(self.bin), "HOME": str(self.root), **env}
        done = subprocess.run([sys.executable, str(SCRIPT), "feature", "--project", str(project), *args],
                              capture_output=True, text=True, env=env, timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done

    def endpoint(self, project, **env):
        result = json.loads(self.run_plan(project, "--json", **env).stdout)
        return result["default_endpoint"], result["scrutiny"]

    def assert_no_pr_scrutiny(self, scrutiny):
        self.assertTrue(scrutiny.startswith("No pull request opens by default"), scrutiny)
        self.assertIn("through the `trail reviewer` role", scrutiny)
        offers = [sentence for sentence in re.split(r"(?<=\.)\s+", scrutiny) if "human PR review" in sentence]
        self.assertTrue(offers and all(sentence.startswith("If the user asks for a PR") for sentence in offers), scrutiny)

    def test_no_repository_and_no_remote_take_local_commits(self):
        self.tool("gh")
        self.assertIn("git init", self.endpoint(Path(tempfile.mkdtemp(dir=self.root)))[0])
        endpoint, scrutiny = self.endpoint(self.repo())
        self.assertIn("local branch", endpoint)
        self.assert_no_pr_scrutiny(scrutiny)

    def test_a_local_path_remote_takes_no_pull_request(self):
        self.tool("origin")
        bare = self.root / "bare.git"
        subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True, env=self.GIT_ENV)
        for url in (str(bare), bare.as_uri()):
            with self.subTest(url=url):
                endpoint, scrutiny = self.endpoint(self.repo(url))
                self.assertEqual(endpoint, self.PUSHED)
                self.assert_no_pr_scrutiny(scrutiny)

    def test_windows_drive_paths_have_no_remote_host(self):
        remote_host = runpy.run_path(str(SCRIPT))["remote_host"]
        with patch.object(os, "path", ntpath):
            for url in (r"Z:\repos\bare.git", "Z:/repos/bare.git", "Z:bare.git"):
                with self.subTest(url=url):
                    self.assertIsNone(remote_host(url))

    def test_gh_serves_github(self):
        self.tool("gh")
        for url in ("https://github.com/o/r.git", "git@github.com:o/r.git", "ssh://git@ssh.github.com:443/o/r.git"):
            with self.subTest(url=url):
                endpoint, scrutiny = self.endpoint(self.repo(url))
                self.assertEqual(endpoint, "reviewable PR")
                self.assertIn("human PR review", scrutiny)
                self.assertIn("Otherwise delegate review of the diff to a subagent through the `trail reviewer` role.", scrutiny)
                self.assertIn("`--work-model` set to your own model and effort", scrutiny)
        self.assertEqual(self.endpoint(self.repo("https://[broken/o/r.git"))[0], self.PUSHED)

    def test_other_hosts_take_a_pushed_branch_even_with_gh(self):
        self.tool("gh")
        for url in ("https://github.example.com/o/r.git", "forge.example.invalid:o/r.git",
                    "ssh://git@forge.example.invalid/o/r.git"):
            with self.subTest(url=url):
                endpoint, scrutiny = self.endpoint(self.repo(url))
                self.assertEqual(endpoint, self.PUSHED)
                self.assert_no_pr_scrutiny(scrutiny)

    def test_the_planner_never_runs_gh(self):
        self.tool("gh", ': > "$HOME/gh-called"')
        for urls in (("https://github.com/o/r.git",), ("https://forge.example.invalid/o/r.git",),
                     ("https://forge.example.invalid/o/a.git", "https://github.com/o/b.git")):
            with self.subTest(urls=urls):
                (self.root / "gh-called").unlink(missing_ok=True)
                self.endpoint(self.repo(*urls))
                self.assertFalse((self.root / "gh-called").exists())

    def test_origin_counts_any_network_remote(self):
        self.tool("origin")
        for url in ("https://github.com/o/r.git", "https://forge.example.invalid/o/r.git"):
            with self.subTest(url=url):
                endpoint, scrutiny = self.endpoint(self.repo(url))
                self.assertEqual(endpoint, "reviewable PR")
                self.assertIn("human PR review", scrutiny)

    def test_one_remote_that_takes_a_pull_request_is_enough(self):
        self.tool("gh")
        self.assertEqual(self.endpoint(self.repo(str(self.root / "gate.git"), "https://github.com/o/r.git"))[0], "reviewable PR")

    def test_without_a_forge_cli_only_github_falls_back_to_a_built_in_tool(self):
        self.assertIn("built-in PR tool", self.endpoint(self.repo("https://github.com/o/r.git"))[0])
        self.assertEqual(self.endpoint(self.repo("https://git.example.com/o/r.git"))[0], self.PUSHED)

    def test_an_ssh_alias_counts_as_the_host_ssh_resolves(self):
        self.tool("gh")
        self.tool("ssh", 'if [ "$1" = -G ] && [ "$3" = work ]; then echo "hostname github.com"; else echo "hostname $3"; fi')
        for url in ("work:o/r.git", "ssh://git@work/o/r.git"):
            with self.subTest(url=url):
                self.assertEqual(self.endpoint(self.repo(url))[0], "reviewable PR")

    def test_a_dash_leading_host_never_reaches_ssh(self):
        self.tool("gh", "exit 1")
        self.tool("ssh", ': > "$HOME/ssh-called"')
        for url in ("ssh://-oProxyCommand=x/o/r.git", "git@-invalid:o/r.git"):
            with self.subTest(url=url):
                self.assertEqual(self.endpoint(self.repo(url))[0], self.PUSHED)
                self.assertFalse((self.root / "ssh-called").exists())

    def test_ssh_reads_the_host_after_an_end_of_options_marker(self):
        self.tool("gh")
        self.tool("ssh", 'printf "%s\\n" "$@" > "$HOME/ssh-argv"; echo "hostname github.com"')
        self.assertEqual(self.endpoint(self.repo("work:o/r.git"))[0], "reviewable PR")
        self.assertEqual((self.root / "ssh-argv").read_text(encoding="utf-8").splitlines(), ["-G", "--", "work"])

    def timed_endpoint(self, project):
        start = time.monotonic()
        return self.endpoint(project)[0], time.monotonic() - start

    def test_a_git_call_that_hangs_counts_as_its_failure(self):
        real = shutil.which("git")
        project = self.repo("https://github.com/o/r.git")
        for call, expected in (("rev-parse --local-env-vars", "commits on a local branch once Git is available"),
                               ("rev-parse --git-dir", "commits on a first local branch after `git init`"),
                               ("remote -v", "commits on a local branch, with the branch and its diff command in the reply")):
            with self.subTest(call=call):
                (self.bin / "git").unlink()
                self.tool("git", f'case "$*" in *"{call}"*) exec /bin/sleep 30;; esac\nexec "{real}" "$@"')
                endpoint, seconds = self.timed_endpoint(project)
                self.assertEqual(endpoint, expected)
                self.assertLess(seconds, 9)

    def hanging_ssh(self):
        self.tool("gh")
        self.tool("ssh", '/bin/sleep 30 &\necho $! >> "$HOME/ssh-pids"\necho $$ >> "$HOME/ssh-pids"\nwait')
        return self.root / "ssh-pids"

    def assert_all_stopped(self, pid_file):
        pids = [int(pid) for pid in pid_file.read_text(encoding="utf-8").split()]
        survivors = [pid for pid in pids if alive(pid)]
        for pid in survivors:
            os.kill(pid, signal.SIGKILL)
        self.assertEqual(survivors, [])

    def test_ssh_lookups_share_one_deadline_and_leave_no_process_behind(self):
        pid_file = self.hanging_ssh()
        endpoint, seconds = self.timed_endpoint(self.repo("work:o/a.git", "home:o/b.git"))
        self.assert_all_stopped(pid_file)
        self.assertEqual(endpoint, self.PUSHED)
        self.assertLess(seconds, 9, "two hanging lookups share one budget")

    def test_a_lookup_timeout_without_process_groups_still_falls_back(self):
        self.tool("gh")
        self.tool("ssh", 'echo $$ > "$HOME/ssh-pids"\nexec /bin/sleep 30')
        start = time.monotonic()
        done = subprocess.run([sys.executable, "-c", "import os, runpy, sys; del os.killpg; sys.argv = sys.argv[1:]; "
                               "runpy.run_path(sys.argv[0], run_name='__main__')", str(SCRIPT), "feature",
                               "--project", str(self.repo("work:o/r.git")), "--json"],
                              capture_output=True, text=True, timeout=20, env={"PATH": str(self.bin), "HOME": str(self.root)})
        self.assert_all_stopped(self.root / "ssh-pids")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["default_endpoint"], self.PUSHED)
        self.assertLess(time.monotonic() - start, 9)

    def test_an_interrupted_lookup_leaves_no_process_behind(self):
        pid_file = self.hanging_ssh()
        project = self.repo("work:o/r.git")
        for signum in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(signal=signum.name):
                pid_file.unlink(missing_ok=True)
                planner = subprocess.Popen([sys.executable, str(SCRIPT), "feature", "--project", str(project)],
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                                           env={"PATH": str(self.bin), "HOME": str(self.root)})
                deadline = time.monotonic() + 4
                while not (pid_file.exists() and len(pid_file.read_text(encoding="utf-8").split()) == 2):
                    self.assertLess(time.monotonic(), deadline, "the ssh stub never started")
                    time.sleep(0.05)
                os.killpg(planner.pid, signum)
                planner.wait(timeout=10)
                self.assert_all_stopped(pid_file)

    def test_ctrl_c_stops_a_worker_after_the_lookup_exits(self):
        self.tool("ssh", f"""exec "{sys.executable}" - <<'PY'
import os, signal, time
from pathlib import Path

planner, lookup = os.getppid(), os.getpid()
if os.fork():
    os._exit(0)
while os.getppid() == lookup:
    time.sleep(0.01)
Path(os.environ["HOME"], "ssh-pids").write_text(str(os.getpid()))
os.kill(planner, signal.SIGINT)
time.sleep(30)
PY""")
        self.addCleanup(self.assert_all_stopped, self.root / "ssh-pids")
        done = subprocess.run([sys.executable, str(SCRIPT), "feature", "--project", str(self.repo("work:o/r.git"))],
                              capture_output=True, timeout=10, env={"PATH": str(self.bin), "HOME": str(self.root)})
        self.assertNotEqual(done.returncode, 0)

    def test_the_project_decides_under_git_environment_variables(self):
        self.tool("gh")
        other = self.repo("https://github.com/o/r.git")
        mine, plain = self.repo(), Path(tempfile.mkdtemp(dir=self.root))
        for name, value in (("GIT_DIR", other / ".git"), ("GIT_WORK_TREE", other), ("GIT_COMMON_DIR", other / ".git")):
            with self.subTest(variable=name):
                self.assertIn("local branch", self.endpoint(mine, **{name: str(value)})[0])
        self.assertIn("git init", self.endpoint(plain, GIT_DIR=str(other / ".git"))[0])

    def test_a_project_that_is_not_a_directory_is_a_usage_error(self):
        regular = self.root / "regular"
        regular.write_text("", encoding="utf-8")
        for project in ("", self.root / "missing", regular):
            with self.subTest(project=project):
                done = run("feature", "--project", str(project))
                self.assertEqual(done.returncode, 2, done.stdout)
                self.assertIn("--project", done.stderr)

    def test_a_repeated_project_is_refused(self):
        done = run("feature", "--project", str(self.root), "--project", str(self.root))
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("more than once", done.stderr)

    def test_a_deleted_working_directory_still_prints_a_step(self):
        def from_deleted(*args):
            gone = Path(tempfile.mkdtemp(dir=self.root))
            return subprocess.run(["/bin/sh", "-c", 'cd "$1" && rmdir "$1" && shift && exec "$@"', "sh", str(gone),
                                   sys.executable, str(SCRIPT), *args], capture_output=True, text=True)

        step = from_deleted("bug-fix", "--step", "2")
        self.assertEqual(step.returncode, 0, step.stderr)
        self.assertIn("2. **Root-caused.**", step.stdout)
        self.assertEqual(from_deleted("feature", "--project", str(self.root)).returncode, 0)
        done = from_deleted("feature")
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("--project", done.stderr)


class CodePlaybooks(unittest.TestCase):
    def test_playbooks_that_commit_or_publish_code_get_the_code_gates_and_scrutiny(self):
        for name in ("babysit", "autonomous-run", "opening-a-pr"):
            with self.subTest(playbook=name):
                result = plan(name)
                gates = [gate["id"] for gate in result["gates"]]
                for gate in ("cleanup", "comments", "commit-and-pr-prose", "documentation"):
                    self.assertIn(gate, gates)
                self.assertTrue(result["scrutiny"])
                self.assertIn("independent scrutiny: ", run(name).stdout)
                self.assertNotEqual(result["default_endpoint"], "what this playbook's Reply line names")

    def test_an_endpoint_that_names_the_reply_line_has_one(self):
        for path in sorted((MODE / "playbooks").glob("*.md")):
            result = plan(path.stem)
            if result["default_endpoint"] == "what this playbook's Reply line names":
                with self.subTest(playbook=path.stem):
                    self.assertTrue(result["reply"])


class Manifest(unittest.TestCase):
    def test_manifest_lists_only_playbooks_that_exist_and_need_a_flag(self):
        on_disk = {path.stem for path in (MODE / "playbooks").glob("*.md")}
        self.assertLessEqual(set(MANIFEST["playbooks"]), on_disk)
        for name, entry in MANIFEST["playbooks"].items():
            self.assertTrue(entry, f"{name} has no flag, so it needs no manifest entry")
            self.assertNotIn("file", entry)

    def test_a_playbook_without_a_manifest_entry_still_plans(self):
        self.assertNotIn("investigation", MANIFEST["playbooks"])
        self.assertTrue(plan("investigation")["steps"])

    def test_the_manifest_holds_no_outcome_text(self):
        outcomes = [step["outcome"] for name in ("feature", "bug-fix") for step in plan(name)["steps"]]
        raw = (MODE / "routes.json").read_text(encoding="utf-8")
        for sentence in outcomes:
            self.assertNotIn(sentence.split("** ", 1)[1][:40], raw)

    def test_every_named_skill_exists(self):
        named = {gate["skill"] for gate in MANIFEST["gates"] if gate.get("skill")}
        for skill in named:
            self.assertTrue((ROOT / "skills" / skill / "SKILL.md").is_file(), skill)

    def test_the_scrutiny_step_is_the_step_that_briefs_the_independent_reviewer(self):
        spec = importlib.util.spec_from_file_location("route_plan", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for path in sorted((MODE / "playbooks").glob("*.md")):
            entry = MANIFEST["playbooks"].get(path.stem, {})
            briefs = [module.step_name(text) for _, text in module.read_playbook(path)[1] if "independent reviewer" in text]
            with self.subTest(playbook=path.stem):
                self.assertEqual(briefs, [entry["scrutiny_step"]] if "scrutiny_step" in entry else [])
                if briefs:
                    self.assertTrue(entry.get("changes_code"))

    def test_a_sandbox_alone_is_not_a_gated_repository(self):
        text = (MODE / "playbooks/opening-a-pr.md").read_text(encoding="utf-8")
        self.assertIn("`SANDBOX_NAME` alone does not make it gated.", text)
        self.assertIn("before the first commit, amend, push, PR operation, rebase, or merge preparation", text)

    def test_no_playbook_or_reference_names_a_route(self):
        words = re.compile(r"risk facts|lightweight|intensive route|standard route|--route|routes\.md|raise the route")
        for path in sorted((MODE / "playbooks").glob("*.md")) + sorted((MODE / "references").glob("*.md")) + [MODE / "SKILL.md"]:
            with self.subTest(path=path.name):
                self.assertIsNone(words.search(path.read_text(encoding="utf-8")))

    def test_a_lead_without_the_script_still_builds_the_worklist(self):
        entry = (MODE / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("If the script cannot run, copy the playbook's opening prose and then its steps as the worklist items.", entry)

    def test_entry_and_more_playbooks_list_every_playbook(self):
        listed = set()
        for doc in (MODE / "SKILL.md", MODE / "references/playbooks.md"):
            listed |= set(re.findall(r"`playbooks/([a-z-]+)\.md`", doc.read_text(encoding="utf-8")))
        self.assertEqual(listed, {path.stem for path in (MODE / "playbooks").glob("*.md")})
        self.assertLess(len(re.findall(r"`playbooks/([a-z-]+)\.md`", (MODE / "SKILL.md").read_text(encoding="utf-8"))), len(listed))

    def test_step_titles_name_outcomes_not_skills(self):
        for name in ("feature", "bug-fix", "refactoring", "perf-issue"):
            for line in (MODE / "playbooks" / f"{name}.md").read_text(encoding="utf-8").split("\n"):
                title = re.match(r"\d+\. \*\*([^*]+)\*\*", line)
                if title:
                    self.assertNotIn("`", title.group(1), f"{name}: {title.group(1)}")
                    self.assertNotIn("(", title.group(1), f"{name}: {title.group(1)}")

if __name__ == "__main__":
    unittest.main()
