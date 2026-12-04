"""Plan receipts: what plan.py leaves for the grader, and how the grader finds it in the lead's tool results."""
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import live
import plan_receipts
from harnesses import claude_code, codex, grok, hermes
from test_adapter_verdicts import hermes_terminal_trace
from test_hermes import HermesDatabase, tool_call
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
        self.receipts = plan_receipts.receipt_dir(self.tmp)
        self.receipts.mkdir(parents=True)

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
        return [(s["id"], s["coverage"], s.get("repeat", False)) for s in fields.get("plan_seen", [])]

    def test_a_plan_shown_whole_inline_or_after_other_output_is_seen_in_full(self):
        out = self.plan(plan_args(self.project))
        matcher, [receipt] = self.matcher()
        for output in (out, "abc1234 feat: earlier commit\n" + out + "exit 0\n"):
            with self.subTest(output=output[:20]):
                self.assertEqual(self.seen(matcher.fields(output)), [(receipt["id"], "full", output != out)])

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
                self.assertEqual(self.seen(matcher.fields(output)), [(receipt["id"], "full", False)])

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
                self.assertEqual(self.seen(matcher.fields(output)), [(receipt["id"], "full", False)])

    def test_a_middle_cut_that_keeps_the_header_shows_the_head_and_a_tail_or_banner_alone_shows_nothing(self):
        out = self.plan(plan_args(self.project))
        lines = out.rstrip("\n").split("\n")
        cut = "\n".join(lines[:9] + ["…4021 tokens truncated…"] + lines[-4:])
        matcher, [receipt] = self.matcher()
        self.assertEqual(self.seen(matcher.fields(cut)), [(receipt["id"], "head", False)])
        for name, output in (("tail", "\n".join(lines[8:])), ("banner", lines[0]), ("banner and route", "\n".join(lines[:2]))):
            with self.subTest(name):
                fields = self.matcher()[0].fields(output)
                self.assertEqual(self.seen(fields), [])
                self.assertEqual(fields.get("plan_unbacked"), None if name == "tail" else ["feature"])

    def test_a_saved_plan_with_the_same_banner_and_another_route_or_facts_is_not_this_runs_plan(self):
        self.plan(plan_args(self.project, route="standard"))
        for route in ("lightweight", "intensive"):
            with self.subTest(route=route):
                other = self.plan(plan_args(self.project, route=route), receipted=False)
                fields = self.matcher()[0].fields(other)
                self.assertEqual((self.seen(fields), fields.get("plan_unbacked")), ([], ["feature"]))

    def test_identical_receipts_are_shown_one_to_one_and_a_surplus_showing_repeats_the_first(self):
        out = self.plan(plan_args(self.project))
        self.assertEqual(self.plan(plan_args(self.project)), out)
        matcher, receipts = self.matcher()
        first, second = (r["id"] for r in receipts)
        self.assertEqual([self.seen(matcher.fields(out)) for _ in range(3)],
                         [[(first, "full", False)], [(second, "full", False)], [(first, "full", True)]])

    def test_a_head_shared_by_two_receipts_goes_to_the_one_whose_whole_text_shows(self):
        bare = self.plan(plan_args(self.project))
        subprocess.run(["git", "init", "-q", str(self.project)], check=True)
        repo = self.plan(plan_args(self.project))
        self.assertNotEqual(bare, repo)
        matcher, receipts = self.matcher()
        self.assertEqual(self.seen(matcher.fields(repo)), [(receipts[1]["id"], "full", False)])
        self.assertEqual(self.seen(matcher.fields(bare)), [(receipts[0]["id"], "full", False)])

    def test_two_plans_in_one_output_are_seen_in_printed_order(self):
        bug = self.plan(plan_args(self.project, "bug-fix"))
        feature = self.plan(plan_args(self.project))
        matcher, receipts = self.matcher()
        by_playbook = {r["playbook"]: r["id"] for r in receipts}
        fields = matcher.fields(feature + bug)
        self.assertEqual([(s["id"], s["at"]) for s in fields["plan_seen"]], [(by_playbook["feature"], 0), (by_playbook["bug-fix"], 1)])
        self.assertNotIn("plan_unbacked", fields)

    def test_a_step_shows_only_whole_and_a_json_plan_shows_through_its_route_key(self):
        step = self.plan(["feature", "--step", first_step("feature"), "--route", "standard"])
        plan = self.plan([*plan_args(self.project), "--json"])
        matcher, receipts = self.matcher()
        ids = {r["kind"]: r["id"] for r in receipts}
        self.assertEqual(self.seen(matcher.fields(step)), [(ids["step"], "full", False)])
        self.assertEqual(self.seen(matcher.fields(step.rstrip("\n").rsplit("\n", 1)[0])), [])
        lines = plan.split("\n")
        through_route = next(i for i, line in enumerate(lines) if line.startswith('  "route": '))
        self.assertEqual(self.seen(self.matcher()[0].fields("\n".join(lines[:through_route + 1]))), [(ids["plan"], "head", False)])
        self.assertEqual(self.seen(self.matcher()[0].fields("\n".join(lines[:through_route]))), [])

    def test_the_write_failure_notice_is_stamped(self):
        fields = plan_receipts.Matcher([]).fields("playbook: feature (x)\nplan.py: receipt not written: Permission denied\n")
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
        out = self.plan(plan_args(self.project))
        record = plan_receipts.trace_record(plan_receipts.collect(self.receipts))
        [kept] = record["receipts"]
        self.assertEqual((record["schema"], record["dir"], record["refused"]), (1, "ok", []))
        self.assertNotIn("stdout", kept)
        self.assertEqual((kept["kind"], kept["route"], kept["lines"]), ("plan", "standard", len(out.rstrip("\n").split("\n"))))



PLAN_COMMAND = f"python3 {PLAN} feature --harness claude-code"


class AdaptersCarryReceipts(Receipted):
    """Each adapter names the receipt directory to the lead, creates it, and stamps the results that show its receipts."""

    def shown(self, trace):
        results = [e for e in trace["events"] if e["kind"] == "tool_result" and "plan_seen" in e]
        return [(e["plan_seen"], "plan_headers" in e) for e in results]

    def expect(self, trace):
        [receipt] = trace["x_plan_receipts"]["receipts"]
        self.assertEqual((trace["x_plan_receipts"]["dir"], receipt["playbook"], receipt["route"]), ("ok", "feature", "standard"))
        self.assertEqual(self.shown(trace), [([{"id": receipt["id"], "at": 0, "coverage": "full"}], True)])

    def test_claude_code(self):
        out = self.plan(plan_args(self.project))
        session = str(uuid.uuid4())
        run = live.Run(self.tmp, "claude-code", {"id": "x", "fixture": "tally", "turns": ["go"]}, "0" * 40, 60)
        run.project.mkdir(parents=True)
        rows = [{"type": "user", "message": {"role": "user", "content": "go"}},
                {"type": "assistant", "message": {"model": "m", "content": [
                    {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": PLAN_COMMAND}}]}},
                {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": out}]}}]
        transcripts = self.tmp / "transcripts" / "slug"
        transcripts.mkdir(parents=True)
        (transcripts / f"{session}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        run.turns = [{"session_id": session, "stream": str(self.tmp / "stream-0.jsonl"), "argv": ["claude"], "exit_code": 0,
                      "timed_out": False, "duration_s": 1.0}]
        self.expect(claude_code.harvest(run))

    def test_claude_code_names_and_creates_the_directory(self):
        root = self.tmp / "claude-run"
        run = live.Run(root, "claude-code", {"id": "x", "fixture": "tally", "turns": ["go"]}, "0" * 40, 60)
        run.project.mkdir(parents=True)
        binary = root / "native.bin"
        binary.write_bytes(b"test executable identity")
        runtime = claude_code.HostRuntime(binary, "test", root / "outside-home", "test-user", (), (),
                                          ((binary, hashlib.sha256(binary.read_bytes()).hexdigest()),), "/usr/bin:/bin", "/bin/sh")
        claude_code._bind_paths(run, runtime)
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
        rows.insert(3, {"type": "event_msg", "payload": {"type": "item_completed", "item": {
            "type": "CommandExecution", "id": "c1", "command": PLAN_COMMAND, "cwd": "/w", "aggregated_output": out,
            "exit_code": 0, "status": "completed"}}})
        (store / "rollout-x-lead.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        trace = codex.harvest(run)
        [receipt] = trace["x_plan_receipts"]["receipts"]
        self.assertEqual([seen for seen, _ in self.shown(trace)], [[{"id": receipt["id"], "at": 0, "coverage": "full"}],
                                                                  [{"id": receipt["id"], "at": 0, "coverage": "full", "repeat": True}]])

    def test_codex_names_and_creates_the_directory(self):
        root = self.tmp / "codex-run"
        project = root / "w" / "p"
        project.mkdir(parents=True)
        auth = self.tmp / "auth.json"
        auth.write_text("{}")
        ready = subprocess.CompletedProcess([], 0, json.dumps({"payload": "ready"}), "")
        with mock.patch.object(codex, "host_auth", return_value=auth), mock.patch.object(codex.subprocess, "run", return_value=ready), \
                mock.patch.object(codex, "resolve_binary", return_value={}):
            codex.prepare(SimpleNamespace(root=root, project=project))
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
        run = SimpleNamespace(root=root, project=root / "w" / "p", case={"turns": ["go"]})
        run.project.mkdir(parents=True)
        host = self.tmp / "host"
        (host / ".grok").mkdir(parents=True)
        (host / ".grok" / "auth.json").write_text(json.dumps({"x": {"key": "k", "expires_at": "2999-01-01T00:00:00Z"}}))

        def fake(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 0, json.dumps({"grokVersion": "9", "skills": []}) if "inspect" in argv else "", "")

        with mock.patch.object(grok, "host_home", return_value=host), mock.patch.object(grok, "host_grok_home", return_value=host / ".grok"), \
                mock.patch.object(grok, "resolve_binary", return_value={"source": "t", "path": "/bin/grok", "version": "9", "rejected": []}), \
                mock.patch.object(grok.subprocess, "run", side_effect=fake):
            grok.prepare(run)
        self.assertTrue(plan_receipts.receipt_dir(root).is_dir())
        self.assertEqual(grok.child_env(run)[plan_receipts.ENV], str(plan_receipts.receipt_dir(root)))


class HermesCarriesReceipts(_OwnerFixture):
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
        self.assertEqual((result["plan_seen"], result["plan_headers"]), ([{"id": receipt["id"], "at": 0, "coverage": "full"}], ["feature"]))
        pair = self.owner.retain_pair(self.custody.OwnedExport(self.base / "pair"))
        replay = self.custody.HermesEvidence.replay(self.custody.ReplayBinding(pair.root, pair.run_id, trace["x_acquisition"]), self.base)
        self.addCleanup(replay.close)
        replayed = hermes.build_trace(replay.read())
        self.assertEqual((replayed["x_plan_receipts"], [e.get("plan_seen") for e in replayed["events"]]),
                         (trace["x_plan_receipts"], [e.get("plan_seen") for e in trace["events"]]))

    def test_a_legacy_replay_carries_no_receipt_key(self):
        trace = hermes_terminal_trace(self, PLAN_COMMAND, json.dumps({"output": "playbook: feature (x)\nroute: standard\n"}))
        self.assertNotIn("x_plan_receipts", trace)


if __name__ == "__main__":
    unittest.main()
