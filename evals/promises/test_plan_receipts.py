"""Plan receipts: what plan.py leaves for the grader, and how the grader finds it in the lead's tool results."""
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import live
import oracles
import plan_receipts
from harnesses import claude_code, codex, grok, hermes
from oracles import FAIL, INCONCLUSIVE, PASS
from test_adapter_verdicts import CWD, SKILLS, ClaudeSession, grade, hermes_terminal_trace
from test_hermes import HermesDatabase, tool_call
from test_oracles import load_case, minimal, shell
from test_hermes_evidence import _OwnerFixture

ROOT = Path(__file__).resolve().parents[2]
PLAN = ROOT / "skills" / "poteto-mode" / "scripts" / "plan.py"
MANIFEST = json.loads((PLAN.parents[1] / "routes.json").read_text(encoding="utf-8"))
ENV = plan_receipts.ENV
EVIDENCE = {"consequence": "text path untouched, read __main__.py", "reach": "one entry point, found by grep",
            "uncertainty": "the request states the flag and output", "complexity": "git log shows one commit on the file",
            "reversibility": "additive flag, a revert restores it"}
LEVELS = {"lightweight": {}, "standard": {"reach": "material:three callers"},
          "intensive": {"consequence": "material:writes the store", "uncertainty": "unknown"}}


def facts(route):
    levels = {name: f"low:{text}" for name, text in EVIDENCE.items()} | LEVELS[route]
    return [part for name, value in levels.items() for part in (f"--{name}", value)]


def run_plan(args, receipts=None, cwd=None):
    env = {key: value for key, value in os.environ.items() if key != ENV}
    if receipts is not None:
        env[ENV] = str(receipts)
    return subprocess.run([sys.executable, str(PLAN), *args], capture_output=True, text=True, env=env, cwd=cwd)


def first_step(playbook):
    text = (PLAN.parents[1] / "playbooks" / f"{playbook}.md").read_text(encoding="utf-8")
    return next((m.group(1) for m in re.finditer(r"^(\d+)\. ", text, re.M)), None)


def printing_calls(project):
    """One argv per kind of call that prints a plan or a step: every playbook and route, --json, pending, and --step."""
    calls = []
    for playbook, entry in sorted(MANIFEST["playbooks"].items()):
        base, step = [playbook, "--project", str(project)], first_step(playbook)
        if entry.get("tiered"):
            for route in MANIFEST["routes"]:
                calls += [[*base, "--harness", "claude-code", *facts(route)], [*base, "--json", *facts(route)],
                          [playbook, "--step", step, "--route", route, "--harness", "codex"]]
            calls += [[*base, "--harness", "hermes"], [*base, "--json"]]
        else:
            calls += [[*base, "--harness", "claude-code"], [*base, "--json"], *([[playbook, "--step", step]] if step else [])]
    return calls


USAGE_ERRORS = [["feature", "--consequence", "high"], ["feature", "--consequence", "low:x", "--consequence", "low:y"],
                ["feature", "--route", "standard"], ["feature", "--step", "1", "--json"], ["no-such-playbook"],
                ["feature", "--step", "1"], ["feature", "--step", "99", "--route", "standard"], ["feature", "--bogus"],
                ["feature", *facts("standard"), "--raise-to", "lightweight", "--reason", "smaller"],
                ["babysit", "--reach", "low:one caller found by grep"], []]


def receipts_in(directory):
    return sorted(path for path in Path(directory).iterdir() if not path.name.startswith("."))


def install_skills(skills, legacy=False):
    """A skills tree as live.py installs it, linked to this checkout except for a copied plan.py. A legacy tree stands in
    for a --skills-at commit from before receipts: its plan.py never names the receipt variable, so it writes none."""
    skills.mkdir(parents=True)
    for source, target, own in ((PLAN.parents[2], skills, "poteto-mode"), (PLAN.parents[1], skills / "poteto-mode", "scripts"),
                                (PLAN.parent, skills / "poteto-mode" / "scripts", "plan.py")):
        target.mkdir(exist_ok=True)
        for entry in source.iterdir():
            if entry.name != own:
                (target / entry.name).symlink_to(entry)
    script = skills / "poteto-mode" / "scripts" / "plan.py"
    text = PLAN.read_text(encoding="utf-8")
    script.write_text(text.replace(ENV, "PSTACK_SOME_OTHER_VARIABLE") if legacy else text, encoding="utf-8")
    return script


def stub_runtime(root):
    binary = root / "native.bin"
    binary.write_bytes(b"test executable identity")
    return claude_code.HostRuntime(binary, "test", root / "outside-home", "test-user", (), (),
                                   ((binary, hashlib.sha256(binary.read_bytes()).hexdigest()),), "/usr/bin:/bin", "/bin/sh")


def prepare_codex(root, legacy=False):
    """`codex.prepare` over an installed skills tree, with the login, persona install, and binary lookup stubbed."""
    run = SimpleNamespace(root=root, project=root / "w" / "p")
    run.project.mkdir(parents=True)
    install_skills(run.project / codex.SKILLS_DIR, legacy)
    auth = root / "auth.json"
    auth.write_text("{}")
    ready = subprocess.CompletedProcess([], 0, json.dumps({"payload": "ready"}), "")
    with mock.patch.object(codex, "host_auth", return_value=auth), mock.patch.object(codex.subprocess, "run", return_value=ready), \
            mock.patch.object(codex, "resolve_binary", return_value={}):
        codex.prepare(run)
    return run


def prepare_grok(root, legacy=False):
    """`grok.prepare` over an installed skills tree, with the host login and the CLI stubbed."""
    run = SimpleNamespace(root=root, project=root / "w" / "p", case={"turns": ["go"]})
    run.project.mkdir(parents=True)
    install_skills(run.project / grok.SKILLS_DIR, legacy)
    host = root / "host"
    (host / ".grok").mkdir(parents=True)
    (host / ".grok" / "auth.json").write_text(json.dumps({"x": {"key": "k", "expires_at": "2999-01-01T00:00:00Z"}}))

    def fake(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 0, json.dumps({"grokVersion": "9", "skills": []}) if "inspect" in argv else "", "")

    with mock.patch.object(grok, "host_home", return_value=host), mock.patch.object(grok, "host_grok_home", return_value=host / ".grok"), \
            mock.patch.object(grok, "resolve_binary", return_value={"source": "t", "path": "/bin/grok", "version": "9", "rejected": []}), \
            mock.patch.object(grok.subprocess, "run", side_effect=fake):
        grok.prepare(run)
    return run


class PlanScriptLeavesReceipts(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        self.project = self.tmp / "project"
        self.project.mkdir()
        self.receipts = self.tmp / "plan-receipts"
        self.receipts.mkdir()

    def test_the_variable_never_changes_what_a_call_prints_or_its_status(self):
        for args in [*printing_calls(self.project), ["feature", "--help"], *USAGE_ERRORS]:
            with self.subTest(args=args):
                unset, receipted = run_plan(args), run_plan(args, self.receipts)
                self.assertEqual((receipted.stdout, receipted.stderr, receipted.returncode),
                                 (unset.stdout, unset.stderr, unset.returncode))

    def test_each_printing_call_leaves_one_receipt_of_what_it_printed(self):
        for args in printing_calls(self.project):
            with self.subTest(args=args):
                before = set(receipts_in(self.receipts))
                done = run_plan(args, self.receipts)
                self.assertIn(done.returncode, (0, 3), done.stderr)
                [path] = set(receipts_in(self.receipts)) - before
                receipt = json.loads(path.read_text(encoding="utf-8"))
                step = int(args[args.index("--step") + 1]) if "--step" in args else None
                plan = None if step else json.loads(run_plan([*args, "--json"] if "--json" not in args else args).stdout)
                self.assertEqual(receipt, {
                    "schema": 1, "id": path.stem, "wall_ns": receipt["wall_ns"], "pid": receipt["pid"],
                    "kind": "step" if step else "plan", "playbook": args[0], "step": step,
                    "route": args[args.index("--route") + 1] if "--route" in args else plan["route"] if plan else None,
                    "json": "--json" in args, "exit": done.returncode, "stdout": done.stdout.removesuffix("\n"),
                    "stdout_sha256": hashlib.sha256(done.stdout.removesuffix("\n").encode()).hexdigest()})
                self.assertRegex(path.name, rf"^{receipt['wall_ns']:020d}-{receipt['pid']}-[0-9a-f]{{8}}\.json$")

    def test_help_and_usage_errors_leave_no_receipt(self):
        for args in [["feature", "--help"], ["-h"], *USAGE_ERRORS]:
            with self.subTest(args=args):
                self.assertFalse(run_plan(args, self.receipts).stdout.startswith(("playbook: ", "{")))
                self.assertEqual(receipts_in(self.receipts), [])
        self.assertEqual(list(self.receipts.iterdir()), [])

    def test_an_unset_empty_or_missing_directory_writes_nothing_and_says_nothing(self):
        args = ["feature", "--harness", "claude-code", "--project", str(self.project), *facts("standard")]
        expected = run_plan(args)
        for value in ("", str(self.tmp / "absent")):
            with self.subTest(value=value):
                done = run_plan(args, value)
                self.assertEqual((done.stdout, done.stderr, done.returncode), (expected.stdout, expected.stderr, expected.returncode))
        self.assertFalse((self.tmp / "absent").exists())
        self.assertEqual(receipts_in(self.receipts), [])

    def test_fifty_parallel_calls_leave_fifty_valid_receipts(self):
        args = ["feature", "--harness", "claude-code", "--project", str(self.project), *facts("lightweight")]
        with ThreadPoolExecutor(max_workers=50) as pool:
            done = list(pool.map(lambda _: run_plan(args, self.receipts), range(50)))
        self.assertEqual({d.returncode for d in done}, {0})
        found = [json.loads(path.read_text(encoding="utf-8")) for path in receipts_in(self.receipts)]
        self.assertEqual(len(found), 50)
        self.assertEqual(len({r["id"] for r in found}), 50)
        self.assertEqual({r["stdout"] + "\n" for r in found}, {d.stdout for d in done})
        self.assertEqual(sorted(path.name for path in self.receipts.iterdir() if path.name.startswith(".")), [])

    @unittest.skipIf(os.geteuid() == 0, "root writes through directory permissions")
    def test_an_unwritable_directory_gives_one_notice_and_the_same_output_and_status(self):
        args = ["feature", "--harness", "claude-code", "--project", str(self.project)]
        expected = run_plan(args)
        self.receipts.chmod(0o500)
        self.addCleanup(self.receipts.chmod, 0o700)
        done = run_plan(args, self.receipts)
        self.assertEqual((done.stdout, done.returncode), (expected.stdout, expected.returncode))
        self.assertEqual(done.stderr, expected.stderr + "plan.py: receipt not written: Permission denied\n")
        self.assertEqual(list(self.receipts.iterdir()), [])


def plan_args(project, playbook="feature", route="standard"):
    return [playbook, "--harness", "claude-code", "--project", str(project), *facts(route)]


class Receipted(unittest.TestCase):
    """A temporary run directory whose plan.py calls leave real receipts."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        self.project = self.tmp / "project"
        self.project.mkdir()
        (self.tmp / "tmp").mkdir()
        self.assertTrue(plan_receipts.prepare(self.tmp, install_skills(self.tmp / "skills").parents[2]))
        self.receipts = plan_receipts.receipt_dir(self.tmp)

    def plan(self, args, receipted=True):
        done = run_plan(args, self.receipts if receipted else None)
        self.assertIn(done.returncode, (0, 3), done.stderr)
        return done.stdout

    def matcher(self):
        collected = plan_receipts.collect(self.receipts)
        self.assertEqual((collected.state, collected.refused), ("ok", []))
        return plan_receipts.Matcher(collected.receipts), collected.receipts


class Matching(Receipted):
    def seen(self, fields):
        return [s["id"] for s in fields.get("plan_seen", [])]

    def test_a_plan_shown_whole_inline_or_after_other_output_is_seen_in_full(self):
        out = self.plan(plan_args(self.project))
        matcher, [receipt] = self.matcher()
        for output in (out, "abc1234 feat: earlier commit\n" + out + "exit 0\n"):
            with self.subTest(output=output[:20]):
                self.assertEqual(self.seen(matcher.fields(output, "Bash")), [receipt["id"]])

    def test_gutters_crlf_and_trailing_spaces_still_show_the_plan(self):
        out = self.plan(plan_args(self.project))
        lines = out.rstrip("\n").split("\n")
        shapes = {f"cat -n {fmt!r}": "\n".join(fmt.format(n) + line for n, line in enumerate(lines, 1))
                  for fmt in ("{:6}\t", "{}\t", "{:6}|", "{}:", "{}-")}
        shapes["crlf"] = out.replace("\n", "\r\n")
        shapes["trailing spaces"] = "\n".join(line + "  " for line in lines)
        for name, output in shapes.items():
            with self.subTest(name):
                matcher, [receipt] = self.matcher()
                self.assertEqual(self.seen(matcher.fields(output, "Bash")), [receipt["id"]])

    def test_json_wrapped_results_show_the_plan_inside_a_string_leaf(self):
        out = self.plan(plan_args(self.project))
        numbered = "\n".join(f"{n:6}|{line}" for n, line in enumerate(out.split("\n"), 1))
        shapes = {"hermes terminal": json.dumps({"output": out, "exit_code": 0, "error": None}),
                  "hermes read_file": json.dumps({"content": numbered, "total_lines": 60}),
                  "codex exec": json.dumps({"value": {"output": out, "exit_code": 0}}),
                  "codex exec relayed": json.dumps([{"type": "input_text", "text": json.dumps({"output": out, "exit_code": 0})}])}
        for name, output in shapes.items():
            with self.subTest(name):
                matcher, [receipt] = self.matcher()
                self.assertEqual(self.seen(matcher.fields(output, "Bash")), [receipt["id"]])

    def test_a_middle_cut_that_keeps_the_header_shows_the_head_and_a_tail_or_banner_alone_shows_nothing(self):
        out = self.plan(plan_args(self.project))
        lines = out.rstrip("\n").split("\n")
        cut = "\n".join(lines[:9] + ["…4021 tokens truncated…"] + lines[-4:])
        matcher, [receipt] = self.matcher()
        self.assertEqual(self.seen(matcher.fields(cut, "Bash")), [receipt["id"]])
        for name, output in (("tail", "\n".join(lines[8:])), ("banner", lines[0]), ("banner and route", "\n".join(lines[:2]))):
            with self.subTest(name):
                fields = self.matcher()[0].fields(output, "Bash")
                self.assertEqual(self.seen(fields), [])
                self.assertEqual(fields.get("plan_unbacked"), None if name == "tail" else ["feature"])

    def test_a_saved_plan_with_the_same_banner_and_another_route_or_facts_is_not_this_runs_plan(self):
        self.plan(plan_args(self.project, route="standard"))
        for route in ("lightweight", "intensive"):
            with self.subTest(route=route):
                other = self.plan(plan_args(self.project, route=route), receipted=False)
                fields = self.matcher()[0].fields(other, "Bash")
                self.assertEqual((self.seen(fields), fields.get("plan_unbacked")), ([], ["feature"]))

    def test_identical_receipts_are_shown_one_to_one_and_a_surplus_showing_repeats_the_first(self):
        out = self.plan(plan_args(self.project))
        self.assertEqual(self.plan(plan_args(self.project)), out)
        matcher, receipts = self.matcher()
        first, second = (r["id"] for r in receipts)
        self.assertEqual([self.seen(matcher.fields(out, "Bash")) for _ in range(3)],
                         [[first], [second], [first]])

    def test_a_head_shared_by_two_receipts_goes_to_the_one_whose_whole_text_shows(self):
        bare = self.plan(plan_args(self.project))
        subprocess.run(["git", "init", "-q", str(self.project)], check=True)
        repo = self.plan(plan_args(self.project))
        self.assertNotEqual(bare, repo)
        matcher, receipts = self.matcher()
        self.assertEqual(self.seen(matcher.fields(repo, "Bash")), [receipts[1]["id"]])
        self.assertEqual(self.seen(matcher.fields(bare, "Bash")), [receipts[0]["id"]])

    def test_two_plans_in_one_output_are_seen_in_printed_order(self):
        bug = self.plan(plan_args(self.project, "bug-fix"))
        feature = self.plan(plan_args(self.project))
        matcher, receipts = self.matcher()
        by_playbook = {r["playbook"]: r["id"] for r in receipts}
        fields = matcher.fields(feature + bug, "Bash")
        self.assertEqual([(s["id"], s["at"]) for s in fields["plan_seen"]], [(by_playbook["feature"], 0), (by_playbook["bug-fix"], 1)])
        self.assertNotIn("plan_unbacked", fields)

    def test_a_step_and_a_json_plan_show_only_whole(self):
        step = self.plan(["feature", "--step", first_step("feature"), "--route", "standard"])
        plan = self.plan([*plan_args(self.project), "--json"])
        matcher, receipts = self.matcher()
        ids = {r["kind"]: r["id"] for r in receipts}
        self.assertEqual(self.seen(matcher.fields(step, "Bash")), [ids["step"]])
        self.assertEqual(self.seen(matcher.fields(step.rstrip("\n").rsplit("\n", 1)[0], "Bash")), [])
        self.assertEqual(self.seen(self.matcher()[0].fields(plan, "Bash")), [ids["plan"]])
        self.assertEqual(self.seen(self.matcher()[0].fields(plan.rstrip("\n").rsplit("\n", 1)[0], "Bash")), [])

    def test_the_write_failure_notice_is_stamped(self):
        fields = plan_receipts.Matcher([]).fields("playbook: feature (x)\nplan.py: receipt not written: Permission denied\n", "Bash")
        self.assertEqual(fields, {"plan_unbacked": ["feature"], "plan_notice": True})


class Collecting(Receipted):
    def test_each_bad_entry_is_refused_and_the_rest_are_kept(self):
        self.plan(plan_args(self.project))
        [good] = receipts_in(self.receipts)
        receipt = json.loads(good.read_text(encoding="utf-8"))

        def plant(name, value):
            (self.receipts / name).write_text(value if isinstance(value, str) else json.dumps(value))

        plant(".half-written.tmp", "{")
        plant("00-bad-digest.json", receipt | {"id": "00-bad-digest", "stdout": "playbook: forged"})
        plant("01-extra.json", receipt | {"id": "01-extra", "note": 1})
        plant("02-renamed.json", receipt)
        plant("03-not-json.json", "playbook: feature")
        plant("04-big.json", " " * (plan_receipts.MAX_BYTES + 1))
        plant("05-schema.json", receipt | {"id": "05-schema", "schema": 2})
        plant("06-bool-exit.json", receipt | {"id": "06-bool-exit", "exit": False})
        (self.receipts / "07-link.json").symlink_to(good)
        plant("08-hard.json", receipt | {"id": "08-hard"})
        os.link(self.receipts / "08-hard.json", self.tmp / "second-name")
        collected = plan_receipts.collect(self.receipts)
        self.assertEqual(collected.state, "ok")
        self.assertEqual([r["id"] for r in collected.receipts], [receipt["id"]])
        self.assertEqual([entry.split(":")[0] for entry in collected.refused],
                         ["00-bad-digest.json", "01-extra.json", "02-renamed.json", "03-not-json.json", "04-big.json",
                          "05-schema.json", "06-bool-exit.json", "07-link.json", "08-hard.json"])

    def test_a_missing_directory_and_the_trace_record(self):
        self.assertEqual(plan_receipts.collect(self.tmp / "absent"), plan_receipts.Collected("missing", [], []))
        self.plan(plan_args(self.project))
        record = plan_receipts.trace_record(plan_receipts.collect(self.receipts))
        [kept] = record["receipts"]
        self.assertEqual((record["schema"], record["dir"], record["refused"]), (1, "ok", []))
        self.assertNotIn("stdout", kept)
        self.assertNotIn("lines", kept)
        self.assertEqual((kept["kind"], kept["route"]), ("plan", "standard"))



PLAN_COMMAND = f"python3 {PLAN} feature --harness claude-code"


class AdaptersCarryReceipts(Receipted):
    """Each adapter names the receipt directory to the lead, creates it, and stamps the results that show its receipts."""

    def shown(self, trace):
        results = [e for e in trace["events"] if e["kind"] == "tool_result" and "plan_seen" in e]
        return [(e["plan_seen"], "plan_headers" in e) for e in results]

    def expect(self, trace):
        [receipt] = trace["x_plan_receipts"]["receipts"]
        self.assertEqual((trace["x_plan_receipts"]["dir"], receipt["playbook"], receipt["route"]), ("ok", "feature", "standard"))
        self.assertEqual(self.shown(trace), [([{"id": receipt["id"], "at": 0}], True)])

    def claude_run(self, command, output):
        session = str(uuid.uuid4())
        run = live.Run(self.tmp, "claude-code", {"id": "x", "fixture": "tally", "turns": ["go"]}, "0" * 40, 60)
        run.project.mkdir(parents=True)
        rows = [{"type": "user", "message": {"role": "user", "content": "go"}},
                {"type": "assistant", "message": {"model": "m", "content": [
                    {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": command}}]}},
                {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": output}]}}]
        transcripts = self.tmp / "transcripts" / "slug"
        transcripts.mkdir(parents=True)
        (transcripts / f"{session}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        run.turns = [{"session_id": session, "stream": str(self.tmp / "stream-0.jsonl"), "argv": ["claude"], "exit_code": 0,
                      "timed_out": False, "duration_s": 1.0}]
        return run

    def test_claude_code(self):
        out = self.plan(plan_args(self.project))
        self.expect(claude_code.harvest(self.claude_run(PLAN_COMMAND, out)))

    def test_in_conversation_with_a_redirected_plan(self):
        pid, case = "in-conversation-run-skips-figure-it-out", "route-autonomous-run"
        saved = self.project / "plan.txt"
        argv = [sys.executable, str(PLAN), *plan_args(self.project)]
        command = f"{shlex.join(argv)} > {shlex.quote(str(saved))}"
        run = self.claude_run(command, "")

        trace = claude_code.harvest(run)
        self.assertEqual(trace["x_plan_receipts"]["receipts"], [])
        self.assertEqual(grade(pid, trace, case)["verdict"], FAIL)

        done = subprocess.run(command, shell=True, env=os.environ | {ENV: str(self.receipts)},
                              capture_output=True, text=True, check=True)
        self.assertEqual(done.stdout, "")
        self.assertTrue(saved.stat().st_size)
        trace = claude_code.harvest(run)
        self.assertEqual([r["kind"] for r in trace["x_plan_receipts"]["receipts"]], ["plan"])
        result = grade(pid, trace, case)
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)
        self.assertIn("no lead tool result showed it", result["failures"][0])

        (self.receipts / "unreadable.json").write_text("invalid JSON")
        result = grade(pid, claude_code.harvest(run), case)
        self.assertEqual(result["verdict"], INCONCLUSIVE, result)
        self.assertIn("receipt directory could not be read in full", result["failures"][0])

    def test_claude_code_names_and_creates_the_directory(self):
        root = self.tmp / "claude-run"
        run = live.Run(root, "claude-code", {"id": "x", "fixture": "tally", "turns": ["go"]}, "0" * 40, 60)
        run.project.mkdir(parents=True)
        install_skills(run.project / claude_code.SKILLS_DIR)
        claude_code._bind_paths(run, stub_runtime(root))
        self.assertTrue(plan_receipts.receipt_dir(root).is_dir())
        self.assertEqual(claude_code.child_env(run)[plan_receipts.ENV], str(plan_receipts.receipt_dir(root)))

    def test_codex(self):
        out = self.plan(plan_args(self.project))
        store = self.tmp / "codex-home" / "sessions" / "2026"
        store.mkdir(parents=True)
        rows = [{"type": "session_meta", "payload": {"id": "lead", "cwd": "/w"}},
                {"type": "response_item", "payload": {"type": "function_call", "name": "exec_command", "call_id": "x1",
                                                      "arguments": json.dumps({"cmd": PLAN_COMMAND})}},
                {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "x1", "output": out}},
                {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "done"}]}}]
        (store / "rollout-x-lead.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        (self.tmp / "launch.json").write_text(json.dumps({"path": "codex", "source": "test", "version": "test", "rejected": []}))
        run = SimpleNamespace(root=self.tmp, project=self.project, case={"turns": ["go"]}, turns=[{"session_id": "lead", "argv": ["codex", "go"]}])
        self.expect(codex.harvest(run))
        command_item = {"type": "event_msg", "payload": {"type": "item_completed", "item": {
            "type": "CommandExecution", "id": "x1", "command": PLAN_COMMAND, "cwd": "/w", "aggregated_output": out,
            "exit_code": 0, "status": "completed"}}}
        visible = rows[2]
        hidden = {"type": "response_item", "payload": {**visible["payload"], "output": "ok"}}
        for results, matched_seq in (([visible, command_item], 1), ([command_item, visible], 3),
                                     ([command_item], 2), ([command_item, hidden], None)):
            with self.subTest(matched_seq=matched_seq):
                (store / "rollout-x-lead.jsonl").write_text("".join(json.dumps(r) + "\n" for r in [*rows[:2], *results, rows[-1]]))
                trace = codex.harvest(run)
                [receipt] = trace["x_plan_receipts"]["receipts"]
                self.assertEqual([(e["seq"], e["plan_seen"]) for e in trace["events"] if e.get("plan_seen")],
                                 [] if matched_seq is None else [(matched_seq, [{"id": receipt["id"], "at": 0}])])

    def test_codex_names_and_creates_the_directory(self):
        root = self.tmp / "codex-run"
        prepare_codex(root)
        self.assertTrue(plan_receipts.receipt_dir(root).is_dir())
        self.assertEqual(codex.child_env(root)[plan_receipts.ENV], str(plan_receipts.receipt_dir(root)))

    def test_grok(self):
        out = self.plan(plan_args(self.project))
        chat = self.tmp / "grok-home" / "sessions" / "cwd" / "lead" / "chat_history.jsonl"
        chat.parent.mkdir(parents=True)
        records = [{"type": "user", "content": "<user_query>go</user_query>", "prompt_index": 0},
                   {"type": "assistant", "model_id": "grok-4.7", "content": "",
                    "tool_calls": [{"id": "g1", "name": "run_terminal_command", "arguments": json.dumps({"command": PLAN_COMMAND})}]},
                   {"type": "tool_result", "tool_call_id": "g1", "content": out},
                   {"type": "assistant", "model_id": "grok-4.7", "content": "done"}]
        chat.write_text("".join(json.dumps(r) + "\n" for r in records))
        run = SimpleNamespace(root=self.tmp, project=self.project, case={"turns": ["go"]}, turns=[{"session_id": "lead", "argv": ["grok", "-p", "go"]}])
        with mock.patch.object(grok, "host_home", return_value=self.tmp / "host"):
            self.expect(grok.harvest(run))

    def test_grok_names_and_creates_the_directory(self):
        root = self.tmp / "grok-run"
        run = prepare_grok(root)
        self.assertTrue(plan_receipts.receipt_dir(root).is_dir())
        self.assertEqual(grok.child_env(run)[plan_receipts.ENV], str(plan_receipts.receipt_dir(root)))


class InstalledHermes(_OwnerFixture):
    """The Hermes owner fixture, with a skills tree installed before `hermes.prepare` runs, as live.py installs one."""
    legacy = False

    def setUp(self):
        prepare = hermes.prepare

        def installed(run):
            self.installed = install_skills(run.project / hermes.SKILLS_DIR, self.legacy)
            prepare(run)

        patcher = mock.patch.object(hermes, "prepare", installed)
        patcher.start()
        self.addCleanup(patcher.stop)
        super().setUp()

    def replayed(self, trace):
        pair = self.owner.retain_pair(self.custody.OwnedExport(self.base / "pair"))
        replay = self.custody.HermesEvidence.replay(self.custody.ReplayBinding(pair.root, pair.run_id, trace["x_acquisition"]), self.base)
        self.addCleanup(replay.close)
        return hermes.build_trace(replay.read())


class HermesCarriesReceipts(InstalledHermes):
    def test_hermes_stamps_receipts_and_keeps_them_through_retention_and_replay(self):
        receipts = plan_receipts.receipt_dir(self.root)
        self.assertTrue(receipts.is_dir())
        self.assertIn(f"{plan_receipts.ENV}={receipts}", [arg for argv, *_ in self.calls for arg in argv])
        out = run_plan(["feature", "--harness", "hermes", "--project", str(self.project), *facts("standard")], receipts).stdout
        db = HermesDatabase(hermes.profile(self.run) / "state.db")
        db.session("root")
        db.con.execute("update sessions set cwd=?", (str(self.project),))
        db.message("root", "user", "go")
        db.message("root", "assistant", calls=[tool_call("c1", "terminal", command=PLAN_COMMAND)])
        db.message("root", "tool", json.dumps({"output": out, "exit_code": 0, "error": None}), call_id="c1", tool_name="terminal")
        db.message("root", "assistant", "done")
        db.done()
        trace = hermes.harvest(self.run)
        [receipt] = trace["x_plan_receipts"]["receipts"]
        [result] = [e for e in trace["events"] if e["kind"] == "tool_result"]
        self.assertEqual((result["plan_seen"], result["plan_headers"]), ([{"id": receipt["id"], "at": 0}], ["feature"]))
        replayed = self.replayed(trace)
        self.assertEqual((replayed["x_plan_receipts"], [e.get("plan_seen") for e in replayed["events"]]),
                         (trace["x_plan_receipts"], [e.get("plan_seen") for e in trace["events"]]))

    def test_a_legacy_replay_carries_no_receipt_key(self):
        trace = hermes_terminal_trace(self, PLAN_COMMAND, json.dumps({"output": "playbook: feature (x)\nroute: standard\n"}))
        self.assertNotIn("x_plan_receipts", trace)



LEAD, ROUTE = "lead-prints-plan-before-edits", "feature-prompt-routes-to-feature"
SOURCE = f"{CWD}/tally/__main__.py"


class Lead(Receipted):
    """A Claude Code lead whose plan.py calls leave real receipts, harvested by the adapter and graded by the oracles."""

    def setUp(self):
        super().setUp()
        self.rows, self.n = [{"type": "user", "message": {"role": "user", "content": "/poteto-mode add a --json flag to tally"}}], 0

    def call(self, command, output="", error=False):
        self.batch([(command, output, error)])

    def batch(self, calls, answer_order=None):
        ids = [f"t{self.n + i}" for i in range(len(calls))]
        self.n += len(calls)
        self.rows.append({"type": "assistant", "message": {"model": "claude-sonnet-5-5", "content": [
            {"type": "tool_use", "id": i, "name": "Bash", "input": {"command": c[0]}} for i, c in zip(ids, calls)]}})
        order = answer_order or range(len(calls))
        self.rows.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": ids[k], "content": calls[k][1], "is_error": calls[k][2]} for k in order]}})

    def edit(self):
        self.n += 1
        self.rows.append({"type": "assistant", "message": {"model": "claude-sonnet-5-5", "content": [
            {"type": "tool_use", "id": f"t{self.n}", "name": "Edit", "input": {"file_path": SOURCE, "old_string": "a", "new_string": "b"}}]}})
        self.rows.append({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": f"t{self.n}", "content": "ok"}]}})

    def trace(self):
        self.rows.append({"type": "assistant", "message": {"model": "claude-sonnet-5-5", "content": [{"type": "text", "text": "Added the flag."}]}})
        collected = plan_receipts.collect(self.receipts)
        events = claude_code.lead_events(self.rows, None, plan_receipts.Matcher(collected.receipts))
        return {"harness": "claude-code", "model": "claude-sonnet-5-5", "exit_code": 0, "entry": "injected", "cwd": CWD,
                "events": events, "worklist": [], "spawns": [], "files_read": [], "final_reply": "Added the flag.",
                "x_plan_receipts": plan_receipts.trace_record(collected)}

    def grade(self, trace=None):
        trace = trace or self.trace()
        return grade(LEAD, trace, "feature-plan-route-run"), grade(ROUTE, trace, "route-feature"), trace

    def calls(self, trace, playbook="feature"):
        view = oracles.View(trace, {}, None)
        return [(c["prints_plan"], c["route"], c["steps"]) for c in oracles.plan_calls(view, playbook)]

    def verdicts(self, *results):
        return tuple(r["verdict"] for r in results[:2])


class ElevenCases(Lead):
    """The eleven situations the receipt design answers, from the design task, each with its expected verdicts."""

    def test_1_a_plain_call_whose_output_the_lead_sees_routes_and_prints_the_plan(self):
        self.call("python3 plan.py feature ...", self.plan(plan_args(self.project)))
        self.edit()
        lead, route, trace = self.grade()
        self.assertEqual(self.verdicts(lead, route), (PASS, PASS), lead)
        self.assertEqual(self.calls(trace), [(True, "standard", [])])

    def test_2_redirected_output_counts_when_a_later_cat_shows_it_before_the_write(self):
        out = self.plan(plan_args(self.project))
        self.call("python3 plan.py feature ... > /tmp/plan.txt")
        self.call("cat /tmp/plan.txt", out)
        self.edit()
        lead, route, trace = self.grade()
        self.assertEqual(self.verdicts(lead, route), (PASS, PASS), lead)
        self.assertEqual(oracles.plan_calls(oracles.View(trace, {}, None), "feature")[0]["seq"], 3)

    def test_2_a_cat_after_the_write_is_too_late(self):
        out = self.plan(plan_args(self.project))
        self.call("python3 plan.py feature ... > /tmp/plan.txt")
        self.edit()
        self.call("cat /tmp/plan.txt", out)
        self.assertEqual(self.grade()[0]["verdict"], FAIL)

    def test_3_output_captured_and_never_shown_is_inconclusive(self):
        self.plan(plan_args(self.project))
        self.call('plan="$(python3 plan.py feature ...)"')
        self.edit()
        lead, route, trace = self.grade()
        self.assertEqual(self.verdicts(lead, route), (INCONCLUSIVE, INCONCLUSIVE), lead)
        self.assertEqual(self.calls(trace), [])
        self.assertIn("no lead tool result showed it", lead["failures"][0])
        for pid in ("plan-step-loads-arrive-with-step", "worklist-follows-plan-and-is-kept"):
            result = grade(pid, trace, "feature-plan-route-run")
            self.assertEqual((result["verdict"], "no lead tool result showed it" in result["failures"][0]), (INCONCLUSIVE, True), result)

    def test_4_a_plan_that_never_ran_earns_nothing_and_one_run_after_a_failure_counts(self):
        self.call("false && python3 plan.py feature ...", "", error=True)
        self.edit()
        self.assertEqual(self.verdicts(*self.grade()), (FAIL, FAIL))
        self.setUp()
        self.call("cd /missing; python3 plan.py feature ...", "cd: no such file or directory\n" + self.plan(plan_args(self.project)), error=True)
        self.edit()
        self.assertEqual(self.verdicts(*self.grade()), (PASS, PASS))

    def test_5_a_hand_written_or_saved_plan_earns_no_credit(self):
        saved = self.plan(plan_args(self.project, route="lightweight"), receipted=False)
        for name, output in (("hand echo", "playbook: feature (x)\nroute: lightweight (table: trust me)\n"), ("saved plan", saved)):
            with self.subTest(name):
                self.setUp()
                self.call("cat /tmp/old-plan.txt", output)
                self.edit()
                lead, route, trace = self.grade()
                self.assertEqual((self.verdicts(lead, route), self.calls(trace)), ((INCONCLUSIVE, INCONCLUSIVE), []), lead)
                self.assertIn("the run holds no receipt", lead["failures"][0])

    def test_5_a_saved_plan_shown_before_the_write_does_not_stand_in_for_the_runs_late_plan(self):
        saved = self.plan(plan_args(self.project, route="lightweight"), receipted=False)
        out = self.plan(plan_args(self.project))
        self.call("cat /tmp/old-plan.txt", saved)
        self.edit()
        self.call("python3 plan.py feature ...", out)
        lead, _, trace = self.grade()
        self.assertEqual(lead["verdict"], FAIL, lead)
        self.assertEqual(self.calls(trace), [(True, "standard", [])])

    def test_6_the_same_command_twice_gives_two_records_in_order(self):
        out = self.plan(plan_args(self.project))
        self.assertEqual(self.plan(plan_args(self.project)), out)
        self.call("python3 plan.py feature ...", out)
        self.call("python3 plan.py feature ...", out)
        self.edit()
        lead, _, trace = self.grade()
        self.assertEqual(lead["verdict"], PASS)
        calls = oracles.plan_calls(oracles.View(trace, {}, None), "feature")
        self.assertEqual([c["seq"] for c in calls], [1, 3])
        self.assertEqual(len({c["id"] for c in calls}), 2)

    def test_6_a_second_identical_run_never_shown_is_reported_unshown(self):
        out = self.plan(plan_args(self.project))
        self.plan(plan_args(self.project))
        self.call("python3 plan.py feature ...", out)
        self.call('x="$(python3 plan.py feature ...)"')
        self.edit()
        lead, _, trace = self.grade()
        view = oracles.View(trace, {}, None)
        self.assertEqual((lead["verdict"], len(oracles.plan_calls(view, "feature")), len(oracles.unshown_plan_runs(view, "feature"))),
                         (PASS, 1, 1))

    def test_7_a_step_a_json_plan_help_and_a_pending_plan(self):
        step = self.plan(["feature", "--step", first_step("feature"), "--route", "standard"])
        self.call("python3 plan.py feature --step 1 --route standard", step)
        self.edit()
        lead, route, trace = self.grade()
        self.assertEqual((self.verdicts(lead, route), self.calls(trace)), ((FAIL, FAIL), [(False, None, [first_step("feature")])]))
        self.setUp()
        self.call("python3 plan.py feature ... --json", self.plan([*plan_args(self.project), "--json"]))
        self.edit()
        lead, route, trace = self.grade()
        self.assertEqual((self.verdicts(lead, route), self.calls(trace)), ((PASS, PASS), [(True, "standard", [])]))
        self.setUp()
        self.call("python3 plan.py feature --help", run_plan(["feature", "--help"], self.receipts).stdout)
        self.edit()
        lead, route, trace = self.grade()
        self.assertEqual((self.verdicts(lead, route), self.calls(trace), trace["x_plan_receipts"]["receipts"]), ((FAIL, FAIL), [], []))
        self.setUp()
        self.call("python3 plan.py feature", self.plan(["feature", "--harness", "claude-code", "--project", str(self.project)]), error=True)
        self.edit()
        lead, route, trace = self.grade()
        self.assertEqual((self.verdicts(lead, route), self.calls(trace)), ((FAIL, PASS), [(True, "pending", [])]))

    def test_8_a_cut_that_keeps_the_header_counts_and_one_that_drops_it_is_inconclusive(self):
        lines = self.plan(plan_args(self.project)).rstrip("\n").split("\n")
        for name, output, expected in (("head kept", "\n".join(lines[:9] + ["…4021 tokens truncated…"] + lines[-4:]), (PASS, PASS)),
                                       ("head dropped", "…truncated…\n" + "\n".join(lines[9:]), (INCONCLUSIVE, INCONCLUSIVE))):
            with self.subTest(name):
                self.rows, self.n = self.rows[:1], 0
                self.call("python3 plan.py feature ...", output)
                self.edit()
                lead, route, trace = self.grade()
                self.assertEqual(self.verdicts(lead, route), expected, lead)
                self.assertEqual(self.calls(trace), [(True, "standard", [])] if name == "head kept" else [])

    def test_9_a_receipt_that_cannot_be_written_or_read_makes_a_missing_plan_inconclusive(self):
        args = plan_args(self.project)
        self.receipts.chmod(0o500)
        done = run_plan(args, self.receipts)
        self.receipts.chmod(0o700)
        self.assertIn("plan.py: receipt not written", done.stderr)
        cases = {"write failed": done.stdout + done.stderr, "variable not delivered": run_plan(args).stdout}
        for name, output in cases.items():
            with self.subTest(name):
                self.setUp()
                self.call("python3 plan.py feature ... 2>&1", output)
                self.edit()
                lead, route, trace = self.grade()
                self.assertEqual((self.verdicts(lead, route), self.calls(trace)), ((INCONCLUSIVE, INCONCLUSIVE), []), lead)
        self.setUp()
        out = self.plan(args)
        self.call("python3 plan.py feature ...", out)
        self.edit()
        for receipt in receipts_in(self.receipts):
            receipt.unlink()
        self.receipts.rmdir()
        lead, route, trace = self.grade()
        self.assertEqual((trace["x_plan_receipts"]["dir"], self.verdicts(lead, route)), ("missing", (INCONCLUSIVE, INCONCLUSIVE)))

    def test_11_two_plan_calls_in_one_parallel_batch_each_match_their_own_result(self):
        plan = self.plan(plan_args(self.project))
        step = self.plan(["feature", "--step", first_step("feature"), "--route", "standard"])
        self.batch([("python3 plan.py feature ...", plan, False), ("python3 plan.py feature --step 1 ...", step, False)], answer_order=[1, 0])
        self.edit()
        lead, route, trace = self.grade()
        self.assertEqual(self.verdicts(lead, route), (PASS, PASS))
        calls = oracles.plan_calls(oracles.View(trace, {}, None), "feature")
        self.assertEqual([(c["seq"], c["returned"], c["prints_plan"]) for c in calls], [(2, 3, False), (1, 4, True)])

    def test_the_first_plan_result_routes_even_if_its_tool_call_started_second(self):
        bug = self.plan(plan_args(self.project, playbook="bug-fix"))
        feature = self.plan(plan_args(self.project))
        self.batch([("cat bug-plan.txt", bug, False), ("cat feature-plan.txt", feature, False)], answer_order=[1, 0])
        result = grade(ROUTE, self.trace(), "route-feature")
        self.assertEqual(result["verdict"], PASS, result)


class StepTextAfterCompaction(Receipted):
    def test_a_step_print_that_ran_but_never_showed_makes_missing_step_text_inconclusive(self):
        self.plan(["feature", "--step", "6", "--route", "standard", "--harness", "codex"])
        events = (shell(4, "cat .agents/skills/poteto-mode/SKILL.md")
                  + shell(6, 'step="$(python3 .agents/skills/poteto-mode/scripts/plan.py feature --step 6 --route standard)"')
                  + [{"seq": 8, "kind": "tool_call", "name": "apply_patch", "input": {"patch": "*** Update File: tally/__main__.py\n"}}])
        case = load_case("feature-compact-midrun")
        for record, expected in ((plan_receipts.trace_record(plan_receipts.collect(self.receipts)), INCONCLUSIVE),
                                 (plan_receipts.trace_record(plan_receipts.Collected("ok", [], [])), FAIL)):
            with self.subTest(expected=expected):
                trace = minimal(events=events, harness="codex", x_compactions=[{"turn": 0, "seq": 4}], x_plan_receipts=record)
                result = oracles.check("mode-recovers-after-compaction", trace, case, None)
                self.assertEqual(result["verdict"], expected, result)
                self.assertIn("before the current step's text returned", result["failures"][0])


class WrongCredit(Lead):
    def test_a_saved_plan_with_another_route_never_stands_in_for_the_captured_real_plan(self):
        self.plan(plan_args(self.project))
        self.call('plan="$(python3 plan.py feature ...)"')
        self.call("cat /tmp/saved-plan.txt", self.plan(plan_args(self.project, route="lightweight"), receipted=False))
        self.edit()
        lead, route, trace = self.grade()
        self.assertEqual(self.calls(trace), [])
        self.assertEqual(self.verdicts(lead, route), (INCONCLUSIVE, INCONCLUSIVE), lead)

    def test_a_plan_that_reaches_the_lead_only_in_a_delegates_reply_earns_nothing(self):
        out = self.plan(plan_args(self.project))
        self.rows += [{"type": "assistant", "message": {"model": "claude-sonnet-5-5", "content": [
                          {"type": "tool_use", "id": "a1", "name": "Agent", "input": {"subagent_type": "Explore", "prompt": "Run plan.py feature."}}]}},
                      {"type": "user", "message": {"content": [
                          {"type": "tool_result", "tool_use_id": "a1", "content": [{"type": "text", "text": "Here is the plan output:\n\n" + out}]}]}}]
        self.edit()
        lead, route, trace = self.grade()
        self.assertEqual(self.calls(trace), [])
        self.assertEqual(self.verdicts(lead, route), (FAIL, FAIL), lead)

    def test_a_delegate_echo_leaves_the_second_step_receipt_for_the_second_print(self):
        args = ["feature", "--step", "3", "--route", "standard", "--harness", "claude-code"]
        command = shlex.join(["python3", "plan.py", *args])
        first = self.plan(args)
        self.call(command, first)
        self.rows += [{"type": "assistant", "message": {"model": "claude-sonnet-5-5", "content": [
                          {"type": "tool_use", "id": "a1", "name": "Agent", "input": {"subagent_type": "Explore", "prompt": "Check this step."}}]}},
                      {"type": "user", "message": {"content": [
                          {"type": "tool_result", "tool_use_id": "a1", "content": "Step output:\n" + first}]}}]
        second = self.plan(args)
        self.assertEqual(second, first)
        self.call(command, second)
        trace = self.trace()
        calls = oracles.plan_calls(oracles.View(trace, {}, None), "feature")
        self.assertEqual([(trace["events"][c["returned"]]["id"], c["steps"]) for c in calls],
                         [("t0", ["3"]), ("t1", ["3"])])

    def test_a_plan_read_from_a_background_shell_is_shown_to_the_lead(self):
        out = self.plan(plan_args(self.project))
        self.rows += [{"type": "assistant", "message": {"model": "claude-sonnet-5-5", "content": [
                          {"type": "tool_use", "id": "b1", "name": "BashOutput", "input": {"bash_id": "shell_1"}}]}},
                      {"type": "user", "message": {"content": [
                          {"type": "tool_result", "tool_use_id": "b1", "content": [{"type": "text", "text": out}]}]}}]
        self.edit()
        lead, route, trace = self.grade()
        self.assertEqual(len(self.calls(trace)), 1)
        self.assertEqual(self.verdicts(lead, route), (PASS, PASS), lead)

    def test_a_saved_json_plan_with_other_facts_never_stands_in_for_the_captured_json_plan(self):
        self.plan([*plan_args(self.project), "--json"])
        self.call('plan="$(python3 plan.py feature ... --json)"')
        other = [part if part != LEVELS["standard"]["reach"] else "material:five callers" for part in plan_args(self.project)]
        saved = self.plan([*other, "--json"], receipted=False)
        self.assertNotEqual(saved, run_plan([*plan_args(self.project), "--json"]).stdout)
        self.call("cat /tmp/old-plan.json", saved)
        self.edit()
        lead, route, trace = self.grade()
        self.assertEqual(self.calls(trace), [])
        self.assertEqual(self.verdicts(lead, route), (INCONCLUSIVE, INCONCLUSIVE), lead)


class CodexLead(Receipted):
    """A Codex lead rollout whose plan.py calls leave real receipts, harvested by the Codex adapter."""

    def harvest(self, rows):
        store = self.tmp / "codex-home" / "sessions" / "2026"
        store.mkdir(parents=True, exist_ok=True)
        rows = [{"type": "session_meta", "payload": {"id": "lead", "cwd": "/w"}}, *rows, *self.edit_rows(),
                {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "done"}]}}]
        (store / "rollout-x-lead.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        (self.tmp / "launch.json").write_text(json.dumps({"path": "codex", "source": "test", "version": "test", "rejected": []}))
        run = SimpleNamespace(root=self.tmp, project=self.project, case={"turns": ["go"]}, turns=[{"session_id": "lead", "argv": ["codex", "go"]}])
        return codex.harvest(run)

    def edit_rows(self):
        return [{"type": "response_item", "payload": {"type": "custom_tool_call", "name": "apply_patch", "call_id": "e1",
                                                      "input": f"*** Begin Patch\n*** Update File: {SOURCE}\n@@\n-a\n+b\n*** End Patch\n"}},
                {"type": "response_item", "payload": {"type": "custom_tool_call_output", "call_id": "e1", "output": "Success."}}]

    def exec_rows(self, script, inner, returned):
        """A code-mode exec call: the commands its script ran, then the blocks it returned to the model."""
        return [{"type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec", "call_id": "c1", "input": script}},
                *({"type": "event_msg", "payload": {"type": "item_completed", "item": {
                    "type": "CommandExecution", "id": f"exec-{i}", "command": ["/bin/zsh", "-lc", command], "cwd": "/w",
                    "aggregated_output": output, "exit_code": 0, "status": "completed"}}} for i, (command, output) in enumerate(inner)),
                {"type": "response_item", "payload": {"type": "custom_tool_call_output", "call_id": "c1", "output": [
                    {"type": "input_text", "text": "Script completed\nWall time 0.3 seconds\nOutput:\n"},
                    *({"type": "input_text", "text": text} for text in returned)]}}]

    def grade(self, trace):
        return grade(LEAD, trace, "feature-plan-route-run"), grade(ROUTE, trace, "route-feature")

    def credited(self, trace):
        return [(c["prints_plan"], c["route"]) for c in oracles.plan_calls(oracles.View(trace, {}, None), "feature")]


class CodexStepAfterCompaction(CodexLead):
    def test_identical_step_prints_before_and_after_compaction_both_count(self):
        args = ["feature", "--step", "3", "--route", "standard", "--harness", "codex"]
        command = shlex.join(["python3", "plan.py", *args])
        first, second = self.plan(args), self.plan(args)
        self.assertEqual(first, second)

        def shell_rows(call_id, cmd, output):
            return [{"type": "response_item", "payload": {"type": "function_call", "name": "exec_command", "call_id": call_id,
                                                         "arguments": json.dumps({"cmd": cmd})}},
                    {"type": "response_item", "payload": {"type": "function_call_output", "call_id": call_id, "output": output}}]

        def command_item(call_id, output):
            return {"type": "event_msg", "payload": {"type": "item_completed", "item": {
                "type": "CommandExecution", "id": call_id, "command": command, "cwd": "/w",
                "aggregated_output": output, "exit_code": 0, "status": "completed"}}}

        read = "cat .agents/skills/poteto-mode/SKILL.md"
        first_call, first_output = shell_rows("s1", command, first)
        second_call, second_output = shell_rows("s2", command, second)
        trace = self.harvest([*shell_rows("r1", read, "# Poteto"), first_call, first_output, command_item("s1", first),
                              {"type": "compacted", "payload": {"replacement_history": []}},
                              *shell_rows("r2", read, "# Poteto"), second_call, command_item("s2", second), second_output])
        result = oracles.check("mode-recovers-after-compaction", trace, load_case("feature-compact-midrun"), None)
        self.assertEqual(result["verdict"], PASS, result)
        self.assertEqual(result["measures"]["windows"][0]["step_text"], "plan --step")


def exec_block(output, exit_code=0):
    """The JSON a code-mode script's `text(await tools.exec_command(...))` hands back, as the rollout stores it."""
    return json.dumps({"chunk_id": "d7c247", "wall_time_seconds": 0.07, "exit_code": exit_code,
                       "original_token_count": len(output) // 4, "output": output}, separators=(",", ":"))


class CodexWrongCredit(CodexLead):
    def test_a_childs_final_message_in_wait_agent_output_earns_nothing(self):
        out = self.plan(plan_args(self.project))
        trace = self.harvest([
            {"type": "response_item", "payload": {"type": "function_call", "name": "wait_agent", "call_id": "w1", "arguments": "{}"}},
            {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "w1",
                                                  "output": json.dumps({"status": {"/root/a": {"completed": "Plan output:\n" + out}}})}}])
        lead, route = self.grade(trace)
        self.assertEqual(self.credited(trace), [])
        self.assertEqual((lead["verdict"], route["verdict"]), (FAIL, FAIL), lead)

    def test_a_plan_an_exec_script_ran_but_did_not_return_earns_nothing(self):
        out = self.plan(plan_args(self.project))
        trace = self.harvest(self.exec_rows('await tools.exec_command({cmd:"python3 plan.py feature ..."}); text("ok");',
                                            [("python3 plan.py feature ...", out)], ["ok"]))
        lead, route = self.grade(trace)
        self.assertEqual(self.credited(trace), [])
        self.assertEqual((lead["verdict"], route["verdict"]), (INCONCLUSIVE, INCONCLUSIVE), lead)
        self.assertIn("no lead tool result showed it", lead["failures"][0])


class CodexCodeMode(CodexLead):
    def test_a_plan_an_exec_script_returned_is_shown_at_the_exec_result(self):
        def cut(out):
            lines = out.rstrip("\n").split("\n")
            return ("Warning: truncated output (original token count: 1596)\nTotal output lines: 80\n\n"
                    + "\n".join(lines[:9]) + "\n" + lines[9][:20] + "…412 tokens truncated…" + "\n".join(lines[-3:]))

        for name, shape in (("whole", exec_block), ("middle cut", lambda out: exec_block(cut(out))), ("plain text", str)):
            with self.subTest(name):
                self.setUp()
                out = self.plan(plan_args(self.project))
                returned = shape(out)
                trace = self.harvest(self.exec_rows('text(await tools.exec_command({cmd:"python3 plan.py feature ..."}));',
                                                    [("python3 plan.py feature ...", out)], [returned]))
                lead, route = self.grade(trace)
                self.assertEqual(self.credited(trace), [(True, "standard")])
                self.assertEqual([e["name"] for e in trace["events"] if e.get("plan_seen")], ["exec"])
                self.assertEqual((lead["verdict"], route["verdict"]), (PASS, PASS), lead)


class MalformedReceiptRecord(unittest.TestCase):
    def test_a_null_or_non_object_record_grades_as_a_trace_without_one(self):
        session = ClaudeSession("/poteto-mode add a --json flag to tally")
        session.call("Bash", {"command": "python3 plan.py feature --harness claude-code"}, "playbook: feature (x)\nroute: pending\n")
        session.call("Edit", {"file_path": SOURCE, "old_string": "a", "new_string": "b"})
        session.say("Added the flag.")
        legacy = session.trace()
        expected = {pid: grade(pid, legacy, case)["verdict"] for pid, case in ((LEAD, "feature-plan-route-run"), (ROUTE, "route-feature"))}
        for value in (None, [], "ok", 3, ["x"]):
            with self.subTest(value=value):
                trace = legacy | {"x_plan_receipts": value}
                view = oracles.View(trace, {}, None)
                self.assertEqual(oracles.plan_calls(view, "feature"), oracles.shell_plan_calls(view, "feature"))
                self.assertEqual({pid: grade(pid, trace, case)["verdict"] for pid, case in ((LEAD, "feature-plan-route-run"), (ROUTE, "route-feature"))},
                                 expected)


STEP = ["feature", "--step", "3", "--route", "standard", "--harness", "claude-code"]
RECOVERS, MIDRUN = "mode-recovers-after-compaction", "feature-compact-midrun"


class ClaudeRun(unittest.TestCase):
    """A Claude Code run the adapter prepared over an installed skills tree. The lead runs the installed plan.py with the
    adapter's environment, and `claude_code.harvest` reads its session and stream."""

    def start(self, legacy=False):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.run = live.Run(self.root, "claude-code", load_case(MIDRUN), "0" * 40, 60)
        self.run.project.mkdir(parents=True)
        self.script = install_skills(self.run.project / claude_code.SKILLS_DIR, legacy)
        self.state = claude_code._bind_paths(self.run, stub_runtime(self.root))
        self.env = claude_code.child_env(self.run)
        self.rows, self.stream, self.n = [{"type": "user", "message": {"role": "user", "content": self.run.case["turns"][0]}}], [], 0

    def plan(self, args):
        return installed_plan(self.script, args, self.env)

    def command(self, args, tail=""):
        return shlex.join(["python3", str(self.script), *args]) + tail

    def call(self, name, given, output="ok"):
        self.n += 1
        tool = f"t{self.n}"
        self.rows.append({"type": "assistant", "message": {"model": "claude-sonnet-5-5", "content": [
            {"type": "tool_use", "id": tool, "name": name, "input": given}]}})
        self.answer(tool, output)
        return tool

    def answer(self, tool, output):
        self.rows.append({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tool, "content": output}]}})

    def read_entry(self):
        self.call("Read", {"file_path": str(self.script.parents[1] / "SKILL.md")}, "# Poteto mode")

    def edit(self):
        self.call("Edit", {"file_path": str(self.run.project / "tally" / "__main__.py"), "old_string": "a", "new_string": "b"})

    def compact(self):
        self.rows.append({"type": "system", "subtype": "compact_boundary"})
        self.stream.append({"type": "system", "subtype": "compact_boundary", "compact_metadata": {"trigger": "auto"}})

    def grade(self, pid, trace, cid):
        return oracles.check(pid, trace, load_case(cid), self.run.project)

    def harvest(self):
        rows = [*self.rows, {"type": "assistant", "message": {"model": "claude-sonnet-5-5", "content": [{"type": "text", "text": "Done."}]}}]
        native = self.state.paths.config / "projects" / "slug"
        native.mkdir(parents=True, exist_ok=True)
        (native / f"{self.state.session}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        stream = self.root / "stream-0.jsonl"
        stream.write_text("".join(json.dumps(r) + "\n" for r in [*self.stream, {"type": "result", "subtype": "success", "result": "Done."}]))
        self.run._claude_state = replace(self.state, records=({"argv": ["claude"], "exit_code": 0, "timed_out": False, "duration_s": 1.0,
                                                                "session_id": self.state.session, "index": 0, "stream": str(stream)},))
        return claude_code.harvest(self.run)


def installed_plan(script, args, env):
    """What the installed plan.py prints under the environment an adapter gives the lead."""
    done = subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True,
                          env={k: v for k, v in os.environ.items() if k != ENV} | {k: v for k, v in env.items() if k == ENV})
    return done.stdout


class LegacyPlanScript(ClaudeRun):
    """A run whose installed plan.py cannot write receipts, as `live.py run --skills-at` installs from an older pin, is a
    legacy run: no receipt variable, no `x_plan_receipts`, and the old plan graded as on main."""

    def test_claude_code_sets_no_variable_and_grades_the_old_plan_as_on_main(self):
        self.start(legacy=True)
        self.assertNotIn(ENV, self.env)
        self.call("Bash", {"command": self.command(plan_args(self.run.project))}, self.plan(plan_args(self.run.project)))
        self.edit()
        trace = self.harvest()
        self.assertNotIn("x_plan_receipts", trace)
        view = oracles.View(trace, {}, self.run.project)
        self.assertEqual(oracles.plan_calls(view, "feature"), oracles.shell_plan_calls(view, "feature"))
        self.assertEqual((self.grade(LEAD, trace, "feature-plan-route-run")["verdict"], self.grade(ROUTE, trace, "route-feature")["verdict"]),
                         (PASS, PASS))

    def test_claude_code_with_a_receipt_writing_plan_script_still_collects(self):
        self.start()
        self.assertEqual(self.env[ENV], str(plan_receipts.receipt_dir(self.root)))
        self.call("Bash", {"command": self.command(plan_args(self.run.project))}, self.plan(plan_args(self.run.project)))
        self.edit()
        trace = self.harvest()
        self.assertEqual([r["kind"] for r in trace["x_plan_receipts"]["receipts"]], ["plan"])
        self.assertEqual(self.grade(LEAD, trace, "feature-plan-route-run")["verdict"], PASS)

    def test_codex_and_grok_set_the_variable_and_add_the_record_only_for_a_receipt_writing_plan_script(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        for legacy in (True, False):
            with self.subTest(harness="codex", legacy=legacy):
                root = base / f"codex-{legacy}"
                run = prepare_codex(root, legacy)
                env = codex.child_env(root)
                self.assertEqual(env.get(ENV), None if legacy else str(plan_receipts.receipt_dir(root)))
                script = run.project / codex.SKILLS_DIR / "poteto-mode" / "scripts" / "plan.py"
                store = root / "codex-home" / "sessions" / "2026"
                store.mkdir(parents=True)
                (store / "rollout-x-lead.jsonl").write_text("".join(json.dumps(r) + "\n" for r in [
                    {"type": "session_meta", "payload": {"id": "lead", "cwd": "/w"}},
                    {"type": "response_item", "payload": {"type": "function_call", "name": "exec_command", "call_id": "x1",
                                                          "arguments": json.dumps({"cmd": f"python3 {script} feature"})}},
                    {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "x1",
                                                          "output": installed_plan(script, plan_args(run.project), env)}}]))
                (root / "launch.json").write_text(json.dumps({"path": "codex", "source": "test", "version": "test", "rejected": []}))
                trace = codex.harvest(SimpleNamespace(root=root, project=run.project, case={"turns": ["go"]},
                                                      turns=[{"session_id": "lead", "argv": ["codex", "go"]}]))
                self.assertEqual("x_plan_receipts" in trace, not legacy)
                self.assertEqual(len(oracles.plan_calls(oracles.View(trace, {}, None), "feature")), 1)
            with self.subTest(harness="grok", legacy=legacy):
                root = base / f"grok-{legacy}"
                run = prepare_grok(root, legacy)
                env = grok.child_env(run)
                self.assertEqual(env.get(ENV), None if legacy else str(plan_receipts.receipt_dir(root)))
                script = run.project / grok.SKILLS_DIR / "poteto-mode" / "scripts" / "plan.py"
                chat = root / "grok-home" / "sessions" / "cwd" / "lead" / "chat_history.jsonl"
                chat.parent.mkdir(parents=True)
                chat.write_text("".join(json.dumps(r) + "\n" for r in [
                    {"type": "user", "content": "<user_query>go</user_query>", "prompt_index": 0},
                    {"type": "assistant", "model_id": "grok-4.7", "content": "",
                     "tool_calls": [{"id": "g1", "name": "run_terminal_command", "arguments": json.dumps({"command": f"python3 {script} feature"})}]},
                    {"type": "tool_result", "tool_call_id": "g1", "content": installed_plan(script, plan_args(run.project), env)},
                    {"type": "assistant", "model_id": "grok-4.7", "content": "done"}]))
                run.turns = [{"session_id": "lead", "argv": ["grok", "-p", "go"]}]
                with mock.patch.object(grok, "host_home", return_value=root / "host"):
                    trace = grok.harvest(run)
                self.assertEqual("x_plan_receipts" in trace, not legacy)
                self.assertEqual(len(oracles.plan_calls(oracles.View(trace, {}, None), "feature")), 1)


class HermesLegacyPlanScript(InstalledHermes):
    legacy = True

    def test_hermes_sets_no_variable_and_records_the_decision_for_replay(self):
        self.assertFalse([arg for argv, *_ in self.calls for arg in argv if arg.startswith(f"{ENV}=")])
        out = installed_plan(self.installed, ["feature", "--harness", "hermes", "--project", str(self.project), *facts("standard")], {})
        db = HermesDatabase(hermes.profile(self.run) / "state.db")
        db.session("root")
        db.con.execute("update sessions set cwd=?", (str(self.project),))
        db.message("root", "user", "go")
        db.message("root", "assistant", calls=[tool_call("c1", "terminal", command=f"python3 {self.installed} feature --harness hermes")])
        db.message("root", "tool", json.dumps({"output": out, "exit_code": 0, "error": None}), call_id="c1", tool_name="terminal")
        db.message("root", "assistant", "done")
        db.done()
        trace = hermes.harvest(self.run)
        self.assertNotIn("x_plan_receipts", trace)
        view = oracles.View(trace, {}, None)
        self.assertEqual([c["route"] for c in oracles.plan_calls(view, "feature")], ["standard"])
        self.assertNotIn("x_plan_receipts", self.replayed(trace))


class UnpairedShowing(ClaudeRun):
    """A result that shows a receipt but pairs with no call in the trace is placed at its own position."""

    def test_a_late_result_row_places_the_step_where_it_arrived_not_at_an_earlier_call(self):
        self.start()
        step = self.plan(STEP)
        self.read_entry()
        tool = self.call("Bash", {"command": self.command(STEP, " > /tmp/step.txt")}, "")
        self.compact()
        self.answer(tool, step)
        self.read_entry()
        self.edit()
        trace = self.harvest()
        [call] = oracles.plan_calls(oracles.View(trace, {}, self.run.project), "feature")
        self.assertEqual(call["seq"], call["returned"])
        result = self.grade(RECOVERS, trace, MIDRUN)
        self.assertEqual(result["verdict"], PASS, result)


class HermesUnpairedShowing(InstalledHermes):
    def test_a_result_whose_call_is_missing_is_placed_at_itself_and_no_plan_reader_raises(self):
        trace = self.orphan_trace("lost")
        self.assert_receipt_at_result(trace)
        trace |= {"entry": "injected", "x_compactions": [{"turn": 0, "seq": 1}]}
        for pid, case in ((LEAD, "feature-plan-route-run"), (ROUTE, "route-feature"), (RECOVERS, MIDRUN),
                          ("plan-step-loads-arrive-with-step", MIDRUN), ("worklist-follows-plan-and-is-kept", "feature-plan-route-run"),
                          ("in-conversation-run-skips-figure-it-out", "route-autonomous-run")):
            with self.subTest(pid):
                self.assertIn(grade(pid, trace, case)["verdict"], (PASS, FAIL, INCONCLUSIVE))

    def test_a_result_without_a_call_id_does_not_borrow_a_bridge_call_position(self):
        self.assert_receipt_at_result(self.orphan_trace(None))

    def assert_receipt_at_result(self, trace):
        [call] = oracles.plan_calls(oracles.View(trace, {}, None), "feature")
        self.assertEqual((call["seq"], call["returned"], call["route"]), (3, 3, "standard"))

    def orphan_trace(self, call_id):
        receipts = plan_receipts.receipt_dir(self.root)
        out = installed_plan(self.installed, ["feature", "--harness", "hermes", "--project", str(self.project), *facts("standard")],
                             {ENV: str(receipts)})
        db = HermesDatabase(hermes.profile(self.run) / "state.db")
        db.session("root")
        db.con.execute("update sessions set cwd=?", (str(self.project),))
        db.message("root", "user", "go")
        db.message("root", "assistant", calls=[tool_call("bridge", "tool_call", calls=[
            {"name": "terminal", "arguments": {"command": "pwd"}},
            {"name": "read_file", "arguments": {"path": "notes.md"}},
        ])])
        db.message("root", "tool", json.dumps({"output": out, "exit_code": 0, "error": None}), call_id=call_id, tool_name="terminal")
        db.message("root", "assistant", "done")
        db.done()
        return hermes.harvest(self.run)


class StepShownAgain(ClaudeRun):
    """Recovery after compaction counts every showing of a step through the lead's own tools, not only the first."""

    def recovered(self, again):
        self.start()
        step = self.plan(STEP)
        self.read_entry()
        self.call("Bash", {"command": self.command(STEP, " | tee /tmp/step.txt")}, step)
        self.compact()
        self.read_entry()
        again(step)
        self.edit()
        return self.grade(RECOVERS, self.harvest(), MIDRUN)

    def test_a_saved_step_shown_again_through_a_shell_after_compaction_recovers_the_window(self):
        result = self.recovered(lambda step: self.call("Bash", {"command": "cat /tmp/step.txt"}, step))
        self.assertEqual(result["verdict"], PASS, result)
        self.assertEqual(result["measures"]["windows"][0]["step_text"], "plan --step")

    def test_the_same_step_in_a_delegates_reply_after_compaction_does_not(self):
        def relayed(step):
            self.call("TaskOutput", {"task_id": "a1"}, [{"type": "text", "text": "The child says step 3 is:\n" + step}])

        result = self.recovered(relayed)
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertIn("before the current step's text returned", result["failures"][0])


class PlanShownAgain(ClaudeRun):
    def test_a_saved_plan_shown_again_after_compaction_is_not_a_fresh_plan(self):
        self.start()
        args = plan_args(self.run.project)
        plan = self.plan(args)
        self.read_entry()
        self.call("Bash", {"command": self.command(args, " | tee /tmp/plan.txt")}, plan)
        self.call("TodoWrite", {"todos": [{"content": "Finish the first task", "status": "completed"}]})
        self.compact()
        self.read_entry()
        self.call("Bash", {"command": "cat /tmp/plan.txt"}, plan)
        self.call("TodoWrite", {"todos": [{"content": "Start the next task", "status": "pending"}]})
        self.edit()

        result = self.grade(RECOVERS, self.harvest(), MIDRUN)
        self.assertEqual(result["verdict"], FAIL, result)
        self.assertIn("before a new plan and worklist returned", result["failures"][0])


class LegacyTraces(unittest.TestCase):
    def test_a_trace_without_receipts_or_a_plan_call_grades_as_before(self):
        session = ClaudeSession("/poteto-mode add a --json flag to tally")
        session.call("Read", {"file_path": f"{SKILLS}/poteto-mode/playbooks/feature.md"}, "# Feature")
        session.call("Edit", {"file_path": SOURCE, "old_string": "a", "new_string": "b"})
        session.say("Added the flag.")
        trace = session.trace()
        self.assertNotIn("x_plan_receipts", trace)
        self.assertEqual(oracles.plan_calls(oracles.View(trace, {}, None), "feature"), [])
        lead, route = grade(LEAD, trace, "feature-plan-route-run"), grade(ROUTE, trace, "route-feature")
        self.assertEqual((lead["verdict"], lead["failures"], route["verdict"]),
                         (FAIL, [f"the lead wrote {SOURCE} at seq 3 with no routed plan returned before it"], PASS))


if __name__ == "__main__":
    unittest.main()
