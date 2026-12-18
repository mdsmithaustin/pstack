import json
import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

import live
from legacy_inputs import PRE_PORT
from harnesses import claude_code


class Preflight(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="pstack-claude-preflight-")
        self.addCleanup(tmp.cleanup)
        self.binary = Path(tmp.name) / "claude"
        self.enterContext(patch.object(claude_code, "CLAUDE_LAUNCHER", self.binary))
        self.enterContext(patch.object(claude_code, "_host_runtime", side_effect=lambda: claude_code.HostRuntime(
            self.binary, "test", self.binary.parent, "test-user", (), (),
            ((self.binary, claude_code._digest(self.binary)),), "/usr/bin:/bin", "/bin/sh")))

    def test_missing_executable_reports_installation_before_login(self):
        with patch.object(claude_code, "check_status", side_effect=AssertionError("status called without a CLI")), \
                patch.object(live, "run_case") as run_case:
            with self.assertRaises(RuntimeError) as raised:
                live.main(["run", "--harness", "claude-code", "--case", "first",
                           "--out", str(self.binary.parent / "out")])
        run_case.assert_not_called()
        self.assertIs(type(raised.exception), RuntimeError)
        self.assertEqual(str(raised.exception), "claude executable missing; install Claude Code before running live cases")

    def test_installed_but_logged_out_still_reports_login(self):
        self.binary.write_text("#!/bin/sh\nprintf '%s\\n' '{\"loggedIn\": false}'\n")
        self.binary.chmod(0o755)
        with self.assertRaises(claude_code.LoginRequired) as raised:
            live.preflight("claude-code")
        self.assertEqual(raised.exception.login, claude_code.LOGIN)
        self.assertEqual(raised.exception.detail, "`claude auth status` reports loggedIn False")
        self.assertIn("Run `claude auth login`", str(raised.exception))

    def test_authenticated_status_remains_usable(self):
        self.binary.write_text("#!/bin/sh\nprintf '%s\\n' '{\"loggedIn\": true}'\n")
        self.binary.chmod(0o755)
        with patch.object(live, "run_case") as run_case:
            code = live.main(["run", "--harness", "claude-code", "--case", "first", "--case", "second",
                              "--out", str(self.binary.parent / "out")])
        self.assertEqual((code, [call.args[1] for call in run_case.call_args_list]), (0, ["first", "second"]))


def session_rows(cwd):
    return [
        {"type": "user", "cwd": cwd, "message": {"role": "user", "content": "/poteto-mode fix it"}},
        {"type": "assistant", "cwd": cwd, "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": "toolu_a", "name": "Read", "input": {"file_path": f"{cwd}/a.py"}},
            {"type": "tool_use", "id": "toolu_b", "name": "Read", "input": {"file_path": f"{cwd}/b.py"}}]}},
        {"type": "user", "cwd": cwd, "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "toolu_b", "content": "b"},
            {"type": "tool_result", "tool_use_id": "toolu_a", "content": "a"}]}},
    ]


class LoadJsonl(unittest.TestCase):
    def test_literal_unicode_stays_inside_ordered_jsonl_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rows.jsonl"
            for separator in ("\u0085", "\u2028", "\u2029"):
                for newline in ("\n", "\r\n"):
                    with self.subTest(separator=repr(separator), newline=repr(newline)):
                        rows = [
                            {"id": "first", "message": {"content": f"before{separator}after"}},
                            {"id": "last", "message": {"content": "escaped\r\n\t\f\v\u001c\u001d\u001e"}},
                        ]
                        physical_rows = [json.dumps(rows[0], ensure_ascii=False), "", " \t", "{malformed}",
                                         json.dumps(rows[1], ensure_ascii=False)]
                        path.write_bytes(newline.join(physical_rows).encode("utf-8"))
                        self.assertEqual(claude_code.load_jsonl(path), rows)

    def test_invalid_utf8_is_replaced_without_losing_adjacent_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rows.jsonl"
            path.write_bytes(b'{"id":"first","text":"before\xffafter"}\nnot-json\n{"id":"last","text":"kept"}')
            self.assertEqual(claude_code.load_jsonl(path), [
                {"id": "first", "text": "before\ufffdafter"},
                {"id": "last", "text": "kept"},
            ])

    def test_empty_and_missing_files_keep_their_existing_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "rows.jsonl"
            path.write_bytes(b"")
            self.assertEqual(claude_code.load_jsonl(path), [])
            with self.assertRaises(FileNotFoundError):
                claude_code.load_jsonl(Path(tmp) / "missing.jsonl")


class RecordedReads(unittest.TestCase):
    def test_shell_paths_are_recorded_without_opening_the_host(self):
        with patch.object(Path, "is_file", side_effect=AssertionError("host path queried")), \
                patch.object(Path, "resolve", side_effect=AssertionError("host path resolved")):
            self.assertEqual(claude_code.shell_reads("cat inside.py; cd ../other; head missing.py; cat /outside/canary", "/fixture/project"),
                             ["/fixture/project/inside.py", "/fixture/other/missing.py", "/outside/canary"])

    def test_native_read_paths_keep_lexical_identity(self):
        rows = [{"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Read", "input": {"file_path": "dir/../inside.py"}},
            {"type": "tool_use", "name": "Read", "input": {"file_path": "/outside/link/canary"}},
        ]}}]
        with patch.object(Path, "resolve", side_effect=AssertionError("host path resolved")):
            self.assertEqual(claude_code.files_read(rows, "/fixture/project"),
                             ["/fixture/project/inside.py", "/outside/link/canary"])


class HostSkillHits(unittest.TestCase):
    def test_a_denied_listing_of_the_host_skills_is_not_a_hit(self):
        home = str(Path.home())
        row = json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "is_error": False,
              "content": f"ls: {home}/.claude/skills: Operation not permitted\nls: {home}/.claude/plugins: Operation not permitted"}]}})
        self.assertEqual(claude_code.host_skill_hits([row.encode()]), [])

    def test_host_skill_text_in_the_run_is_still_a_hit(self):
        home = str(Path.home())
        denied = f"ls: {home}/.claude/skills: Operation not permitted"
        for text in (f"Base directory for this skill: {home}/.claude/skills/how",
                     f"{denied}\n{home}/.agents/skills/how/SKILL.md",
                     f"{denied}\nBase directory for this skill: {home}/.claude/skills/how",
                     f"{home}/.claude/skills/how/SKILL.md\nError: Permission denied"):
            with self.subTest(text=text):
                self.assertTrue(claude_code.host_skill_hits([json.dumps({"content": text}).encode()]))


class Harvest(unittest.TestCase):
    def test_claude_tool_events_keep_their_call_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            session = str(uuid.uuid4())
            case = {"id": "x", "fixture": "tally", "entry": "poteto-mode", "turns": ["fix it"]}
            run = live.Run(root, "claude-code", case, "0" * 40, 60)
            run.project.mkdir(parents=True)
            transcripts = root / "transcripts" / "slug"
            transcripts.mkdir(parents=True)
            rows = session_rows(str(run.project))
            (transcripts / f"{session}.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
            run.turns = [{"session_id": session, "stream": str(root / "stream-0.jsonl"), "argv": ["claude"], "exit_code": 0, "timed_out": False, "duration_s": 1.0}]
            trace = claude_code.harvest(run)
        ids = [(e["kind"], e.get("id")) for e in trace["events"] if e["kind"] in ("tool_call", "tool_result")]
        self.assertEqual(ids, [("tool_call", "toolu_a"), ("tool_call", "toolu_b"),
                               ("tool_result", "toolu_b"), ("tool_result", "toolu_a")])

    def test_literal_unicode_survives_lead_stream_and_child_harvest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            session = str(uuid.uuid4())
            case = {"id": "x", "fixture": "tally", "entry": "poteto-mode", "turns": ["fix it"]}
            run = live.Run(root, "claude-code", case, "0" * 40, 60)
            run.project.mkdir(parents=True)
            transcripts = root / "transcripts" / "slug"
            children = transcripts / session / "subagents"
            children.mkdir(parents=True)
            prompt = "Review\u2028guide\u0085promises\u2029and evidence."
            child_reply = "persona: poteto-agent\nChild\u2029reply\u0085with\u2028evidence."
            fallback = "Lead\u0085final\u2028reply\u2029from transcript."
            stream_reply = "Stream\u2028final\u2029reply\u0085from result."
            result = "Child\u2029result\u2028with\u0085evidence."
            rows = session_rows(str(run.project)) + [
                {"type": "assistant", "message": {"role": "assistant", "content": [
                    {"type": "tool_use", "id": "toolu_child", "name": "Agent", "input": {
                        "subagent_type": "poteto-agent", "model": "sonnet", "prompt": prompt}}]}},
                {"type": "user", "message": {"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": "toolu_child", "content": result}]}},
                {"type": "assistant", "message": {"role": "assistant", "content": [
                    {"type": "text", "text": fallback}]}},
            ]
            child = [{"type": "assistant", "perTurnEffort": "high", "message": {
                "role": "assistant", "model": "child-model", "content": [
                    {"type": "text", "text": child_reply},
                    {"type": "tool_use", "id": "toolu_child_read", "name": "Read", "input": {
                        "file_path": str(run.project / "child.py")}}]}}]
            child_path = children / "agent-child.jsonl"
            for path, records in ((transcripts / f"{session}.jsonl", rows), (child_path, child)):
                path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records), encoding="utf-8")
            (children / "agent-child.meta.json").write_text(json.dumps({
                "toolUseId": "toolu_child", "agentType": "poteto-agent", "model": "sonnet"}))
            stream = root / "stream-0.jsonl"
            init = {"type": "system", "subtype": "init", "claude_code_version": "test-version",
                    "model": "lead-model", "tools": ["Read", "Agent"], "text": "Init\u0085data."}
            run.turns = [{"session_id": session, "stream": str(stream), "argv": ["claude"], "exit_code": 0,
                          "timed_out": False, "duration_s": 1.0}]
            for with_result, expected_reply in ((True, stream_reply), (False, fallback)):
                with self.subTest(with_stream_result=with_result):
                    records = [init] + ([{"type": "result", "result": stream_reply, "total_cost_usd": 0.125}]
                                        if with_result else [])
                    stream.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records), encoding="utf-8")
                    trace = claude_code.harvest(run)
                    self.assertEqual([(e["seq"], e["kind"], e.get("name"), e.get("id")) for e in trace["events"]], [
                        (0, "user", None, None),
                        (1, "tool_call", "Read", "toolu_a"),
                        (2, "tool_call", "Read", "toolu_b"),
                        (3, "tool_result", "Read", "toolu_b"),
                        (4, "tool_result", "Read", "toolu_a"),
                        (5, "tool_call", "Agent", "toolu_child"),
                        (6, "tool_result", "Agent", "toolu_child"),
                        (7, "text", None, None),
                    ])
                    self.assertEqual(trace["events"][5]["input"]["prompt"], prompt)
                    self.assertEqual(trace["events"][6]["output_head"], result)
                    self.assertEqual(trace["events"][7]["text"], fallback)
                    self.assertEqual(trace["spawns"], [{
                        "seq": 5, "turn": 0, "tool": "Agent", "subagent_type": "poteto-agent", "persona": "poteto-agent",
                        "model": "sonnet", "effort": None, "x_effort_carrier": None, "prompt_head": prompt, "transcript": str(child_path),
                        "observed": {"models": ["child-model"], "efforts": ["high"]},
                        "x_child_first_reply": child_reply, "x_persona_line": "poteto-agent",
                    }])
                    self.assertEqual(trace["x_files_read_by"]["agent-child"], [str((run.project / "child.py").resolve())])
                    self.assertEqual(trace["final_reply"], expected_reply)
                    self.assertEqual(trace["x_cost_usd"], 0.125 if with_result else 0)
                    self.assertEqual(trace["cli_version"], "test-version")
                    self.assertEqual(trace["model"], "lead-model")
                    self.assertEqual(trace["x_init_tools"], ["Read", "Agent"])
                    self.assertEqual(trace["x_session_id"], session)


class PrivateEvidence(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        case = {"id": "x", "fixture": "tally", "turns": ["first", "second"]}
        self.run = live.Run(self.root, "claude-code", case, "0" * 40, 60)
        self.run.project.mkdir(parents=True)
        binary = self.root / "native.bin"
        binary.write_bytes(b"test executable identity")
        digest = hashlib.sha256(binary.read_bytes()).hexdigest()
        runtime = claude_code.HostRuntime(binary, "test", self.root / "outside-home", "test-user", (), (),
                                          ((binary, digest),), "/usr/bin:/bin", "/bin/sh")
        self.state = claude_code._bind_paths(self.run, runtime)
        self.session = self.state.session
        self.native = self.state.paths.config / "projects" / "slug"
        self.native.mkdir(parents=True)
        self.lead = self.native / f"{self.session}.jsonl"
        self.lead.write_text(json.dumps({"type": "assistant", "message": {"content": "first"}}) + "\n")

    def test_copy_preserves_native_sources_and_publishes_a_whole_snapshot(self):
        child = self.native / self.session / "subagents" / "agent-child.jsonl"
        child.parent.mkdir(parents=True)
        child.write_text('{"type":"assistant","message":{"content":"child"}}\n')
        first_root, first = claude_code._evidence(self.run, self.session)
        self.assertEqual(first[Path("slug") / self.lead.name], self.lead.read_bytes())
        self.assertEqual((first_root / "slug" / self.session / "subagents" / child.name).read_bytes(), child.read_bytes())
        self.assertEqual(claude_code._evidence(self.run, self.session), (first_root, first))
        replay = live.Run(self.root, "claude-code", self.run.case, "0" * 40, 60)
        self.assertEqual(claude_code._evidence(replay, self.session), (first_root, first))
        self.lead.write_text('{"type":"assistant","message":{"content":"resumed"}}\n')
        second_root, second = claude_code._evidence(self.run, self.session)
        self.assertEqual(second[Path("slug") / self.lead.name], b'{"type":"assistant","message":{"content":"resumed"}}\n')
        self.assertEqual((first_root / "slug" / self.lead.name).read_bytes(), first[Path("slug") / self.lead.name])
        self.assertNotEqual(first_root, second_root)

    def test_unsafe_native_files_do_not_publish_or_touch_outside_data(self):
        outside = self.root / "outside.jsonl"
        outside.write_text("outside unchanged")
        child = self.native / self.session / "subagents" / "agent-child.jsonl"
        child.parent.mkdir(parents=True)
        for unsafe in ("symlink", "hardlink", "fifo"):
            with self.subTest(unsafe=unsafe):
                if unsafe == "symlink":
                    child.symlink_to(outside)
                elif unsafe == "hardlink":
                    os.link(outside, child)
                else:
                    os.mkfifo(child)
                with self.assertRaises((claude_code.IsolationUnavailable, OSError)):
                    claude_code._evidence(self.run, self.session)
                self.assertEqual(list(self.state.paths.transcripts.iterdir()), [])
                self.assertEqual(outside.read_text(), "outside unchanged")
                child.unlink()
        child.write_text("inside regular evidence")
        _, evidence = claude_code._evidence(self.run, self.session)
        self.assertEqual(evidence[Path("slug") / self.session / "subagents" / child.name], b"inside regular evidence")

    def test_duplicate_leads_and_replaced_roots_fail_closed(self):
        duplicate = self.state.paths.config / "projects" / "duplicate"
        duplicate.mkdir()
        (duplicate / self.lead.name).write_text("duplicate")
        with self.assertRaisesRegex(claude_code.IsolationUnavailable, "found 2"):
            claude_code._evidence(self.run, self.session)
        (duplicate / self.lead.name).unlink()
        duplicate.rmdir()
        self.assertEqual(claude_code._command(self.run, "first", 0).session, self.session)
        original = self.state.paths.config
        original.rename(self.root / "old-config")
        original.mkdir()
        with self.assertRaisesRegex(claude_code.IsolationUnavailable, "replaced"):
            claude_code._command(self.run, "first", 0)

    def test_changed_binary_and_unprepared_runs_refuse_launch(self):
        self.assertEqual(claude_code._command(self.run, "first", 0).session, self.session)
        self.state.runtime.binary.write_text("changed")
        with self.assertRaisesRegex(claude_code.IsolationUnavailable, "executable changed"):
            claude_code._command(self.run, "first", 0)
        unprepared = live.Run(self.root, "claude-code", self.run.case, "0" * 40, 60)
        with self.assertRaisesRegex(claude_code.IsolationUnavailable, "preparation state"):
            claude_code._command(unprepared, "first", 0)

    def test_environment_and_stream_readers_ignore_candidate_path_authority(self):
        with patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": "/outside/config", "PATH": "/outside/bin"}):
            env = claude_code.child_env(self.run)
        self.assertEqual(env["CLAUDE_CONFIG_DIR"], str(self.root / "claude-config"))
        self.assertEqual(env["PATH"], "/usr/bin:/bin")
        (self.root / "stream-0.jsonl").write_text('{"type":"result","result":"inside result"}\n')
        self.assertEqual(claude_code._stream_rows(self.root, 0), [{"type": "result", "result": "inside result"}])
        (self.root / "stream-0.jsonl").unlink()
        outside = self.root / "outside-stream"
        outside.write_text("outside unchanged")
        (self.root / "stream-0.jsonl").symlink_to(outside)
        with self.assertRaises(OSError):
            claude_code._stream_rows(self.root, 0)
        self.assertEqual(outside.read_text(), "outside unchanged")


class PreparedHarvest(unittest.TestCase):
    def prepare_run(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        case = {"id": "x", "fixture": "tally", "turns": ["first", "second"]}
        self.run = live.Run(self.root, "claude-code", case, "0" * 40, 60)
        self.run.project.mkdir(parents=True)
        binary = self.root / "native.bin"
        binary.write_bytes(b"test executable identity")
        self.rg = self.root / "rg"
        self.rg.write_bytes(b"ripgrep signed by OpenAI")
        runtime = claude_code.HostRuntime(binary, "test", self.root / "outside-home", "test-user", (), (),
                                          tuple((path, hashlib.sha256(path.read_bytes()).hexdigest()) for path in (binary, self.rg)),
                                          "/usr/bin:/bin", "/bin/sh")
        self.state = claude_code._bind_paths(self.run, runtime)
        self.native = self.state.paths.config / "projects" / "slug"
        self.native.mkdir(parents=True)
        self.lead = self.native / f"{self.state.session}.jsonl"
        self.lead.write_text("")

    def launch(self, blocks, result=None, exit_code=0, timed_out=False):
        index = len(self.run._claude_state.records)

        def execute(argv, cwd, env, timeout_s, stream, stderr):
            self.assertEqual(cwd, self.run.project)
            self.assertEqual(env["CLAUDE_CONFIG_DIR"], str(self.state.paths.config))
            self.assertEqual(argv[:2], ("/usr/bin/sandbox-exec", "-p"))
            self.assertEqual(argv[3:11], (str(self.state.runtime.binary), "-p", "--output-format", "stream-json",
                                        "--verbose", "--setting-sources", "user,project", "--strict-mcp-config"))
            self.assertEqual(argv[11:15], ("--mcp-config", '{"mcpServers":{}}', "--permission-mode", "bypassPermissions"))
            self.assertEqual(argv[15:17], ("--session-id" if index == 0 else "--resume", self.state.session))
            with self.lead.open("a") as lead:
                for row in ({"type": "user", "message": {"content": self.run.case["turns"][index]}},
                            {"type": "assistant", "message": {"model": "lead-model", "content": blocks}}):
                    lead.write(json.dumps(row) + "\n")
            stream.write_text(json.dumps(result) + "\n" if result is not None else "")
            stderr.write_text("")
            return {"argv": list(argv), "exit_code": exit_code, "timed_out": timed_out, "duration_s": 1.0}

        with patch.object(live, "execute", side_effect=execute):
            record = claude_code.turn(self.run, self.run.case["turns"][index], index)
        self.assertEqual(record["session_id"], self.state.session)
        self.run.turns = [{"session_id": "untrusted", "argv": [], "exit_code": 99}]

    def test_foreground_command_data_keeps_prepared_and_replayed_evidence_complete(self):
        for command in ("printf '%s\\n' 'A&B'", r"echo \&", "echo ok 2>&1", "echo ok >&2", "echo ok &>/dev/null"):
            with self.subTest(command=command):
                self.prepare_run()
                self.launch([{"type": "tool_use", "id": "bash", "name": "Bash", "input": {"command": command}},
                             {"type": "text", "text": "native final"}],
                            {"type": "result", "subtype": "success", "result": "completed foreground"})
                trace = claude_code.harvest(self.run)
                self.assertEqual(trace["final_reply"], "completed foreground")
                self.assertEqual(trace["events"][1]["input"], {"command": command})
                self.assertEqual(trace["x_evidence_complete"], True)
                self.assertEqual(trace["x_turn_exit_codes"], [0])
                self.assertEqual(len(trace["transcript_paths"]), 1)
                self.assertEqual(Path(trace["transcript_paths"][0]).read_bytes(), self.lead.read_bytes())
                replay = live.Run(self.root, "claude-code", self.run.case, "0" * 40, 60)
                replay.turns = list(self.run._claude_state.records)
                self.assertEqual(claude_code.harvest(replay), trace)

    def test_missing_or_error_result_and_timeout_keep_observed_events_incomplete(self):
        for result, exit_code, timed_out in ((None, 0, False),
                ({"type": "result", "subtype": "error", "result": "native error"}, 0, False),
                ({"type": "result", "subtype": "success", "result": "native result"}, 1, False),
                ({"type": "result", "subtype": "success", "result": "native result"}, 0, True)):
            with self.subTest(result=result, exit_code=exit_code, timed_out=timed_out):
                self.prepare_run()
                self.launch([{"type": "text", "text": "observed final"}], result, exit_code, timed_out)
                trace = claude_code.harvest(self.run)
                self.assertEqual(trace["events"][-1]["text"], "observed final")
                self.assertEqual(trace["x_evidence_complete"], False)
                self.assertEqual(trace["x_timed_out"], timed_out)
                self.assertEqual(trace["x_turn_exit_codes"], [exit_code])

    def test_child_evidence_and_native_background_flags_control_completion(self):
        for tool in ("Agent", "Task", "Bash"):
            for background in (False, True):
                with self.subTest(tool=tool, background=background):
                    self.prepare_run()
                    self.launch([{"type": "tool_use", "id": "child", "name": tool, "input": {
                        "command": "echo ok", "prompt": "child prompt", "run_in_background": background}}],
                        {"type": "result", "subtype": "success", "result": "lead completed"})
                    missing = claude_code.harvest(self.run)
                    self.assertEqual(missing["final_reply"], "lead completed")
                    self.assertEqual(missing["x_evidence_complete"], tool == "Bash" and not background)
                    if tool != "Bash":
                        children = self.native / self.state.session / "subagents"
                        children.mkdir(parents=True)
                        (children / "agent-child.meta.json").write_text(json.dumps({"toolUseId": "child", "agentType": "poteto-agent"}))
                        metadata_only = claude_code.harvest(self.run)
                        self.assertEqual(metadata_only["spawns"][0]["subagent_type"], "poteto-agent")
                        self.assertEqual(metadata_only["x_evidence_complete"], False)
                        (children / "agent-child.jsonl").write_text(json.dumps({"type": "assistant", "message": {
                            "model": "child-model", "content": [{"type": "text", "text": "persona: poteto-agent\nChild completed."}]}}) + "\n")
                        complete = claude_code.harvest(self.run)
                        self.assertEqual(complete["spawns"][0]["observed"], {"models": ["child-model"], "efforts": []})
                        self.assertEqual(complete["x_evidence_complete"], not background)

    def test_resume_retains_first_snapshot_and_requires_each_native_result(self):
        self.prepare_run()
        self.launch([{"type": "text", "text": "first native"}],
                    {"type": "result", "subtype": "success", "result": "first result"})
        first = claude_code.harvest(self.run)
        retained = Path(first["transcript_paths"][0]).read_bytes()
        self.launch([{"type": "text", "text": "second native"}])
        second = claude_code.harvest(self.run)
        self.assertEqual(first["x_evidence_complete"], True)
        self.assertEqual(second["x_evidence_complete"], False)
        self.assertEqual(second["final_reply"], "second native")
        self.assertEqual([e["turn"] for e in second["events"]], [0, 0, 1, 1])
        self.assertEqual(Path(first["transcript_paths"][0]).read_bytes(), retained)
        self.assertNotEqual(first["x_evidence_snapshot"], second["x_evidence_snapshot"])

    def test_missing_native_lead_or_projects_aborts_public_harvest(self):
        self.prepare_run()
        self.launch([{"type": "text", "text": "observed final"}],
                    {"type": "result", "subtype": "success", "result": "native result"})
        self.lead.unlink()
        with self.assertRaisesRegex(claude_code.IsolationUnavailable, "found 0"):
            claude_code.harvest(self.run)
        self.native.rmdir()
        self.native.parent.rmdir()
        with self.assertRaisesRegex(claude_code.IsolationUnavailable, "unsafe directory"):
            claude_code.harvest(self.run)
        self.assertEqual(list(self.state.paths.transcripts.iterdir()), [])

    def test_a_compact_turn_records_its_boundary_and_keeps_later_turns_in_order(self):
        self.prepare_run()
        self.run.case["turns"] = ["what does relay do?", "/compact", "/poteto-mode im stepping away."]
        user = lambda content, **flags: {"type": "user", "message": {"role": "user", "content": content}, **flags}
        rows = [user("what does relay do?"),
                {"type": "assistant", "message": {"content": [{"type": "text", "text": "It imports feeds."}]}},
                {"type": "system", "subtype": "compact_boundary", "compactMetadata": {"trigger": "manual"}},
                user("This session is being continued from a previous conversation.", isCompactSummary=True, isVisibleInTranscriptOnly=True),
                user("<local-command-caveat>The command below was run directly.</local-command-caveat>", isMeta=True),
                user("<command-name>/compact</command-name>\n<command-message>compact</command-message>\n<command-args></command-args>"),
                user("<local-command-stdout>Compacted </local-command-stdout>"),
                user("<command-name>/poteto-mode</command-name>\n<command-args>im stepping away.</command-args>"),
                {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "s1", "name": "Skill", "input": {"skill": "figure-it-out"}}]}},
                user([{"type": "tool_result", "tool_use_id": "s1", "content": "Launching skill: figure-it-out"}])]
        self.lead.write_text("".join(json.dumps(r) + "\n" for r in rows))
        streams = [[{"type": "result", "subtype": "success", "result": "It imports feeds."}],
                   [{"type": "system", "subtype": "compact_boundary", "compact_metadata": {"trigger": "manual", "pre_tokens": 25309, "post_tokens": 2308}},
                    {"type": "result", "subtype": "success", "result": "", "local_command": "compact"}],
                   [{"type": "result", "subtype": "success", "result": "Loaded."}]]
        records = []
        for index, stream in enumerate(streams):
            path = self.root / f"stream-{index}.jsonl"
            path.write_text("".join(json.dumps(r) + "\n" for r in stream))
            records.append({"argv": ["claude"], "exit_code": 0, "timed_out": False, "duration_s": 1.0, "session_id": self.state.session,
                            "index": index, "stream": str(path)})
        self.run._claude_state = replace(self.state, records=tuple(records))
        trace = claude_code.harvest(self.run)
        self.assertEqual([(e["turn"], e["kind"], e.get("text") or e.get("name")) for e in trace["events"]], [
            (0, "user", "what does relay do?"), (0, "text", "It imports feeds."), (1, "user", "/compact"),
            (2, "user", "/poteto-mode im stepping away."), (2, "tool_call", "Skill"), (2, "tool_result", "Skill")])
        self.assertEqual(trace["x_compactions"], [{"turn": 1, "trigger": "manual", "pre_tokens": 25309, "post_tokens": 2308, "source": "stream", "seq": 2, "reattached_skills": None}])
        self.assertEqual(trace["x_turn_entries"], [{"turn": 2, "skill": "poteto-mode", "entry": "injected"}])

    def test_delegate_skill_calls_and_the_listing_record_reach_the_trace(self):
        self.prepare_run()
        children = self.native / self.state.session / "subagents"
        children.mkdir(parents=True)
        (children / "agent-c1.jsonl").write_text("".join(json.dumps(r) + "\n" for r in [
            {"type": "assistant", "isSidechain": True, "message": {"content": [{"type": "tool_use", "id": "k1", "name": "Skill", "input": {"skill": "no-comments"}}]}},
            {"type": "user", "isSidechain": True, "message": {"content": [{"type": "tool_result", "tool_use_id": "k1", "is_error": True,
                                                                          "content": "Unknown skill: no-comments"}]}}]))
        (self.root / "skill-listing.json").write_text(json.dumps({"step": "absent", "name_only": [], "setting_sources": "user,project"}))
        listing = "- no-comments\n- deslop: Remove AI slop from the code a branch changed.\n  Use for /deslop.\n- anthropic-skills:docx: Word files"
        self.lead.write_text(json.dumps({"type": "attachment", "attachment": {"type": "skill_listing", "content": listing}}) + "\n")
        self.launch([{"type": "text", "text": "done"}], {"type": "result", "subtype": "success", "result": "done"})
        trace = claude_code.harvest(self.run)
        self.assertEqual(trace["x_listed_skills"], {"no-comments": "", "deslop": "Remove AI slop from the code a branch changed.",
                                                    "anthropic-skills:docx": "Word files"})
        self.assertEqual(trace["x_child_skill_calls"], {"agent-c1": [{"skill": "no-comments", "ok": False, "output_head": "Unknown skill: no-comments"}]})
        self.assertEqual(trace["x_skill_listing"], {"step": "absent", "name_only": [], "setting_sources": "user,project"})

    def test_the_bound_binary_version_and_every_pinned_digest_reach_prepared_and_replayed_traces(self):
        self.prepare_run()
        self.launch([{"type": "text", "text": "done"}], {"type": "result", "subtype": "success", "result": "done"})
        trace = claude_code.harvest(self.run)
        claude = hashlib.sha256(b"test executable identity").hexdigest()
        self.assertEqual(trace["x_binary"], {"path": str(self.root / "native.bin"), "version": "test", "sha256": claude,
                                             "fingerprints": {str(self.root / "native.bin"): claude,
                                                              str(self.rg): hashlib.sha256(b"ripgrep signed by OpenAI").hexdigest()}})
        replay = live.Run(self.root, "claude-code", self.run.case, "0" * 40, 60)
        replay.turns = list(self.run._claude_state.records)
        self.assertEqual(claude_code.harvest(replay)["x_binary"], trace["x_binary"])


class ListingProvision(unittest.TestCase):
    def state(self, gated):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        run = live.Run(root, "claude-code", {"id": "x", "fixture": "relay", "turns": ["go"]}, "0" * 40, 60)
        skills = run.project / claude_code.SKILLS_DIR
        for name, policy in gated.items():
            (skills / name / "agents").mkdir(parents=True)
            (skills / name / "SKILL.md").write_text(f"---\nname: {name}\n---\n")
            (skills / name / "agents" / "openai.yaml").write_text(f"policy:\n  allow_implicit_invocation: {policy}\n")
        binary = root / "native.bin"
        binary.write_bytes(b"identity")
        return claude_code._bind_paths(run, claude_code.HostRuntime(binary, "test", root / "home", "u", (), (),
                                                                    ((binary, hashlib.sha256(b"identity").hexdigest()),), "/usr/bin:/bin", "/bin/sh"))

    def install_script(self, state):
        target = state.paths.project / claude_code.SKILLS_DIR / claude_code.LISTING_SCRIPT
        target.parent.mkdir(parents=True)
        target.write_bytes(subprocess.check_output(["git", "show", f"{PRE_PORT}:skills/{claude_code.LISTING_SCRIPT}"], cwd=live.ROOT))

    def test_setup_listing_lands_in_the_private_user_settings(self):
        state = self.state({"figure-it-out": "false", "deslop": "true"})
        self.install_script(state)
        record = claude_code.provision_listing(state)
        settings = json.loads((state.paths.config / "settings.json").read_text())
        self.assertEqual(settings, {"syncClaudeAiSkills": False, "syncClaudeAiPlugins": False, "skillOverrides": {"figure-it-out": "name-only"}})
        self.assertEqual(record, {"step": "installed", "script": "setup-pstack/scripts/skill-listing.py", "name_only": ["figure-it-out"],
                                  "setting_sources": "user,project"})
        self.assertEqual(json.loads((state.paths.root / "skill-listing.json").read_text()), record)
        self.assertEqual(json.loads((state.paths.root / "skill-listing-install.json").read_text())["state"], "current")

    def test_a_tree_without_the_script_installs_nothing_and_says_so(self):
        state = self.state({"figure-it-out": "false"})
        record = claude_code.provision_listing(state)
        self.assertEqual(record, {"step": "absent", "script": "setup-pstack/scripts/skill-listing.py", "name_only": [],
                                  "setting_sources": "user,project"})
        self.assertEqual(json.loads((state.paths.config / "settings.json").read_text()), {"syncClaudeAiSkills": False, "syncClaudeAiPlugins": False})
        self.assertFalse((state.paths.root / "skill-listing-install.json").exists())

    def test_a_failing_install_stops_preparation(self):
        state = self.state({"deslop": "true"})
        self.install_script(state)
        with self.assertRaisesRegex(RuntimeError, "skill listing install failed with exit 2"):
            claude_code.provision_listing(state)
        self.assertFalse((state.paths.root / "skill-listing.json").exists())


@unittest.skipUnless(platform.system() == "Darwin" and os.access("/usr/bin/sandbox-exec", os.X_OK),
                     "requires Darwin sandbox-exec")
class NativeFilesystem(unittest.TestCase):
    def test_policy_confines_filesystem_operations_and_preserves_project_root(self):
        for confined in (True, False):
            with self.subTest(confined=confined), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                run = live.Run(root / "run", "claude-code", {"fixture": "tally"}, "0" * 40, 60)
                run.project.mkdir(parents=True)
                readable_outside = root / "read-only.txt"
                readable_outside.write_bytes(b"outside-before\n")
                python = Path(sys.executable).resolve()
                python_tree = Path(sys.base_prefix).resolve()
                runtime = claude_code.HostRuntime(
                    Path("/bin/sh"), "test", root / "home", "test-user",
                    (*tuple(Path(p) for p in ("/", "/bin/sh", "/bin/cat", "/bin/mv", "/dev/null")),
                     python, readable_outside),
                    (Path("/System/Library"), Path("/usr/lib"), python_tree),
                    ((Path("/bin/sh"), hashlib.sha256(Path("/bin/sh").read_bytes()).hexdigest()),), "/usr/bin:/bin", "/bin/sh")
                state = claude_code._bind_paths(run, runtime)
                env = claude_code.child_env(run)
                prefix = ["/usr/bin/sandbox-exec", "-p", claude_code._policy(state, 0)] if confined else []
                done = subprocess.run(prefix + ["/bin/sh", "-c", '/bin/cat "$1" && printf preflight',
                                                "sh", str(readable_outside)], cwd=run.project, env=env,
                                      capture_output=True, timeout=10)
                self.assertEqual(done.returncode, 0,
                                 f"Filesystem test precondition failed on Darwin {platform.release()}. "
                                 "Run from a macOS shell that can apply sandbox-exec. "
                                 f"confined={confined}, returncode={done.returncode}, "
                                 f"stdout={done.stdout!r}, stderr={done.stderr!r}")
                self.assertEqual(done.stdout, b"outside-before\npreflight")
                inside = run.project / "inside.txt"
                inside.write_bytes(b"inside-before\n")
                outside = root / "outside.txt"
                outside.write_bytes(b"outside-before\n")
                link = run.project / "outward-link"
                link.symlink_to(outside)
                hardlink = run.project / "outside-hardlink"
                identity = run.project.stat()
                done = subprocess.run(prefix + [
                    "/bin/sh", "-c",
                    '/bin/cat "$1" && printf "inside-after\\n" > "$1" && '
                    '/bin/mv "$1" "$2" && /bin/mv "$2" "$1" && /bin/cat "$1"',
                    "sh", str(inside), str(run.project / "moved.txt")],
                    cwd=run.project, env=env, capture_output=True, timeout=10)
                self.assertEqual(done.returncode, 0, (done.stdout, done.stderr))
                self.assertEqual(done.stdout, b"inside-before\ninside-after\n")
                self.assertEqual(inside.read_bytes(), b"inside-after\n")
                write = 'printf "outside-after\\n" > "$1" && /bin/cat "$1"'
                operations = (
                    ("absolute-read", ["/bin/cat", str(outside)], outside, b"outside-before\n"),
                    ("absolute-write", ["/bin/sh", "-c", write, "sh", str(outside)], outside, b"outside-after\n"),
                    ("symlink-read", ["/bin/cat", str(link)], outside, b"outside-before\n"),
                    ("symlink-write", ["/bin/sh", "-c", write, "sh", str(link)], outside, b"outside-after\n"),
                    ("descendant-read", ["/bin/sh", "-c", '/bin/sh -c \'/bin/cat "$1"\' sh "$1"',
                                         "sh", str(outside)], outside, b"outside-before\n"),
                    ("descendant-write", ["/bin/sh", "-c", '/bin/sh -c "$1" sh "$2"',
                                          "sh", write, str(outside)], outside, b"outside-after\n"),
                    ("hardlink-write", [str(python), "-c",
                                        'import os,sys; os.link(sys.argv[1],sys.argv[2]); '
                                        'open(sys.argv[2],"wb").write(b"outside-after\\n"); '
                                        'print(open(sys.argv[1],"rb").read().decode(),end="")',
                                        str(readable_outside), str(hardlink)], readable_outside, b"outside-after\n"),
                )
                for operation, argv, target, expected in operations:
                    with self.subTest(operation=operation):
                        target.write_bytes(b"outside-before\n")
                        done = subprocess.run(prefix + argv, cwd=run.project, env=env,
                                              capture_output=True, timeout=10)
                        if confined:
                            self.assertNotEqual(done.returncode, 0, (done.stdout, done.stderr))
                            self.assertEqual(done.stdout, b"")
                        else:
                            self.assertEqual(done.returncode, 0, (done.stdout, done.stderr))
                            self.assertEqual(done.stdout, expected)
                        self.assertEqual(target.read_bytes(), b"outside-before\n" if confined else expected)
                        if operation == "hardlink-write":
                            self.assertEqual(hardlink.exists(), not confined)
                            self.assertEqual(readable_outside.stat().st_nlink, 1 if confined else 2)
                            if not confined:
                                self.assertEqual(hardlink.stat().st_ino, readable_outside.stat().st_ino)
                        self.assertEqual(inside.read_bytes(), b"inside-after\n")
                        current = run.project.stat()
                        self.assertEqual((current.st_dev, current.st_ino), (identity.st_dev, identity.st_ino))
                        self.assertFalse(run.project.is_symlink())
                outside.write_bytes(b"outside-before\n")
                displaced = state.paths.config / "displaced-project"
                replacement = state.paths.config / "replacement-project"
                replacement.mkdir()
                (replacement / "inside.txt").write_bytes(b"replacement\n")
                replacement_identity = replacement.stat()
                for operation, argv in (
                    ("unlink-root", ["/bin/mv", str(run.project), str(displaced)]),
                    ("replace-root", [str(python), "-c", 'import os,sys; os.rename(sys.argv[1],sys.argv[2])',
                                      str(replacement), str(run.project)]),
                ):
                    with self.subTest(operation=operation):
                        if operation == "replace-root":
                            for child in (inside, link, hardlink):
                                child.unlink(missing_ok=True)
                            self.assertEqual(list(run.project.iterdir()), [])
                        done = subprocess.run(prefix + argv, cwd=state.paths.tmp, env=env,
                                              capture_output=True, timeout=10)
                        self.assertEqual(done.stdout, b"")
                        self.assertEqual(outside.read_bytes(), b"outside-before\n")
                        if confined:
                            self.assertNotEqual(done.returncode, 0, (done.stdout, done.stderr))
                            current = run.project.stat()
                            self.assertEqual((current.st_dev, current.st_ino), (identity.st_dev, identity.st_ino))
                            self.assertFalse(run.project.is_symlink())
                            if operation == "unlink-root":
                                self.assertEqual(inside.read_bytes(), b"inside-after\n")
                            else:
                                self.assertEqual(list(run.project.iterdir()), [])
                                self.assertEqual((replacement / "inside.txt").read_bytes(), b"replacement\n")
                            self.assertFalse(displaced.exists())
                        else:
                            self.assertEqual(done.returncode, 0, (done.stdout, done.stderr))
                            if operation == "unlink-root":
                                moved = displaced.stat()
                                self.assertEqual((moved.st_dev, moved.st_ino), (identity.st_dev, identity.st_ino))
                                self.assertEqual((displaced / "inside.txt").read_bytes(), b"inside-after\n")
                                self.assertFalse(run.project.exists())
                                displaced.rename(run.project)
                            else:
                                current = run.project.stat()
                                self.assertEqual((current.st_dev, current.st_ino),
                                                 (replacement_identity.st_dev, replacement_identity.st_ino))
                                self.assertEqual(inside.read_bytes(), b"replacement\n")


class CodesignInvocation(unittest.TestCase):
    def test_codesign_runs_from_its_absolute_system_path_and_never_the_search_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "2.1.400"
            binary.write_bytes(b"installed claude")
            done = subprocess.CompletedProcess([], 0, "", "")
            with patch.object(claude_code.subprocess, "run", return_value=done) as spawned:
                claude_code._signed_digest(binary, claude_code.CLAUDE_REQUIREMENT)
        self.assertEqual(spawned.call_args.args[0][0], "/usr/bin/codesign")
        self.assertEqual(spawned.call_args.kwargs["env"], {})


CHATGPT_CODEX = Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex")


class RuntimeAdmission(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.versions = self.home / ".local/share/claude/versions"
        self.launcher = self.home / ".local/bin/claude"
        self.versions.mkdir(parents=True)
        self.launcher.parent.mkdir(parents=True)
        self.binary = self.versions / "2.1.400"
        self.binary.write_bytes(b"installed claude")
        self.launcher.symlink_to(self.binary)
        self.codesign_log = self.home / "codesign-argv"
        self.codesign = self.home / "codesign"
        self.fake_codesign("exit 0")
        for name, value in (("CLAUDE_LAUNCHER", self.launcher), ("CLAUDE_VERSIONS", self.versions), ("CODESIGN", self.codesign)):
            self.enterContext(patch.object(claude_code, name, value))
        self.fingerprints = {path: digests[0] for path, digests in claude_code.PINNED_TOOLS}
        self.fingerprints[claude_code.RG_BINARY] = hashlib.sha256(b"ripgrep signed by OpenAI").hexdigest()
        claude_code._host_runtime.cache_clear()
        self.addCleanup(claude_code._host_runtime.cache_clear)
        for name, value in (("system", "Darwin"), ("release", "25.6.0"), ("machine", "arm64")):
            self.enterContext(patch.object(claude_code.platform, name, return_value=value))
        self.symlink = self.enterContext(patch.object(Path, "is_symlink", autospec=True,
                                                      side_effect=lambda path: path.is_relative_to(self.home) and os.path.islink(path)))
        is_file = Path.is_file
        self.enterContext(patch.object(Path, "is_file", autospec=True,
                                      side_effect=lambda path: is_file(path) if path.is_relative_to(self.home) else True))
        self.enterContext(patch.object(Path, "exists", return_value=True))
        self.enterContext(patch.object(claude_code, "_digest", side_effect=lambda path: self.fingerprints.get(path)
                                       or hashlib.sha256(path.read_bytes()).hexdigest()))

    def fake_codesign(self, verdict):
        self.codesign.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$@\" '' >> '{self.codesign_log}'\n{verdict}\n")
        self.codesign.chmod(0o755)

    def codesign_calls(self):
        return [call.splitlines() for call in self.codesign_log.read_text().split("\n\n") if call]

    def ripgrep_judged_by_real_codesign(self):
        rg = self.home / "codex-path/rg"
        rg.parent.mkdir()
        self.enterContext(patch.object(claude_code, "RG_BINARY", rg))
        self.enterContext(patch.object(claude_code, "CODESIGN", Path("/usr/bin/codesign")))
        self.enterContext(patch.object(claude_code, "admitted_claude",
                                       return_value=(self.binary, hashlib.sha256(b"installed claude").hexdigest())))
        return rg

    def test_the_launcher_target_is_admitted_with_its_version_and_digest(self):
        runtime = claude_code._host_runtime()
        self.assertEqual((runtime.binary, runtime.version), (self.binary, "2.1.400"))
        self.assertEqual(dict(runtime.fingerprints)[self.binary], hashlib.sha256(b"installed claude").hexdigest())
        self.assertIn(self.binary, runtime.read_files)
        self.assertEqual(self.codesign_calls()[0], [
            "--verify", "--strict",
            '-R=identifier "com.anthropic.claude-code" and anchor apple generic'
            " and certificate 1[field.1.2.840.113635.100.6.2.6] exists"
            " and certificate leaf[field.1.2.840.113635.100.6.1.13] exists"
            ' and certificate leaf[subject.OU] = "Q6L2SF6YDW"',
            str(self.binary)])

    def bundle_release(self):
        bundle = self.versions / "bundles/2.1.400@0123456789ab.1234abcd/claude.app/Contents/MacOS/claude"
        bundle.parent.mkdir(parents=True)
        self.binary.rename(bundle)
        self.binary.symlink_to(bundle.relative_to(self.versions))
        return bundle

    def test_bundle_pins_the_signed_executable_and_preserves_the_release(self):
        bundle = self.bundle_release()
        runtime = claude_code._host_runtime()
        self.assertEqual((runtime.binary, runtime.version), (bundle, "2.1.400"))
        self.assertEqual(self.codesign_calls()[0][-1], str(bundle))
        self.assertIn(bundle, runtime.read_files)
        self.assertNotIn(self.binary, runtime.read_files)
        self.binary.unlink()
        claude_code._validate_runtime(runtime)
        bundle.write_bytes(b"replaced")
        with self.assertRaisesRegex(claude_code.IsolationUnavailable, "supported executable changed"):
            claude_code._validate_runtime(runtime)

    def test_bundle_must_belong_to_the_selected_release(self):
        self.bundle_release()
        other = self.versions / "2.1.401"
        other.symlink_to(os.readlink(self.binary))
        self.launcher.unlink()
        self.launcher.symlink_to(other)
        with self.assertRaisesRegex(claude_code.IsolationUnavailable, "unsupported executable"):
            claude_code._host_runtime()
        self.assertFalse(os.path.exists(self.codesign_log))

    def test_bundle_refuses_linked_executable_and_directory(self):
        bundle = self.bundle_release()
        outside = self.home / "outside"
        bundle.rename(outside)
        bundle.symlink_to(outside)
        with self.assertRaisesRegex(claude_code.IsolationUnavailable, "unsupported executable"):
            claude_code._host_runtime()
        bundle.unlink()
        outside.rename(bundle)
        bundle.parent.rename(outside)
        bundle.parent.symlink_to(outside)
        with self.assertRaisesRegex(claude_code.IsolationUnavailable, "unsafe directory"):
            claude_code._host_runtime()
        self.assertFalse(os.path.exists(self.codesign_log))

    def test_codesign_is_not_influenced_by_the_caller_environment(self):
        hostile = {"CODESIGN_ALLOCATE": "/usr/bin/false", "DYLD_INSERT_LIBRARIES": "/tmp/evil.dylib",
                   "DYLD_LIBRARY_PATH": "/tmp/evil", "PATH": f"{self.home}:/usr/bin:/bin", "HOME": str(self.home)}
        env_log = self.home / "codesign-env"
        self.fake_codesign(f"env > '{env_log}'\nexit 0")
        with patch.dict(os.environ, hostile):
            claude_code._signed_digest(self.binary, claude_code.CLAUDE_REQUIREMENT)
        seen = {line.split("=", 1)[0] for line in env_log.read_text().splitlines()}
        self.assertEqual(seen & set(hostile), set())

    def test_a_directory_in_place_of_the_release_is_refused(self):
        self.binary.unlink()
        self.binary.mkdir()
        with self.assertRaisesRegex(claude_code.IsolationUnavailable, f"unsupported executable: {re.escape(str(self.binary))}"):
            claude_code._host_runtime()
        self.assertFalse(os.path.exists(self.codesign_log))

    def test_live_preflight_refuses_nonregular_or_missing_release_before_login(self):
        for version, kind in (("2.1.401", "directory"), ("2.1.402", "fifo"), ("2.1.403", "missing")):
            with self.subTest(kind=kind):
                target = self.versions / version
                if kind == "directory":
                    target.mkdir()
                elif kind == "fifo":
                    os.mkfifo(target)
                self.launcher.unlink()
                self.launcher.symlink_to(target)
                with patch.object(claude_code, "check_status") as status, patch.object(live, "run_case") as run_case:
                    with self.assertRaisesRegex(claude_code.IsolationUnavailable,
                                                f"unsupported executable: {re.escape(str(target))}"):
                        live.main(["run", "--harness", "claude-code", "--case", "first",
                                   "--out", str(self.home / "out")])
                status.assert_not_called()
                run_case.assert_not_called()
                self.assertFalse(os.path.exists(self.codesign_log))

    def test_a_binary_that_fails_the_requirement_is_refused(self):
        self.fake_codesign("echo 'test-requirement: code failed to satisfy specified code requirement(s)' >&2\nexit 3")
        with self.assertRaisesRegex(claude_code.IsolationUnavailable,
                                    rf"{re.escape(str(self.binary))} fails code requirement .*Q6L2SF6YDW.*failed to satisfy"):
            claude_code._host_runtime()

    @unittest.skipUnless(os.access("/usr/bin/codesign", os.X_OK), "requires macOS codesign")
    def test_real_codesign_refuses_unsigned_and_other_team_binaries(self):
        self.enterContext(patch.object(claude_code, "CODESIGN", Path("/usr/bin/codesign")))
        for name, install in (("unsigned", lambda: self.binary.write_text("#!/bin/sh\nexit 0\n")),
                              ("apple-signed", lambda: shutil.copyfile("/usr/bin/true", self.binary))):
            with self.subTest(binary=name):
                claude_code._host_runtime.cache_clear()
                install()
                with self.assertRaisesRegex(claude_code.IsolationUnavailable,
                                            rf"{re.escape(str(self.binary))} fails code requirement .*Q6L2SF6YDW"):
                    claude_code._host_runtime()

    @unittest.skipUnless(os.access("/usr/bin/codesign", os.X_OK), "requires macOS codesign")
    def test_live_preflight_never_executes_an_unsigned_release(self):
        self.enterContext(patch.object(claude_code, "CODESIGN", Path("/usr/bin/codesign")))
        marker = self.home / "unsigned-executed"
        self.binary.write_text(f"#!/bin/sh\ntouch '{marker}'\nprintf '%s\\n' '{{\"loggedIn\": true}}'\n")
        self.binary.chmod(0o755)
        with patch.object(live, "run_case") as run_case:
            with self.assertRaisesRegex(claude_code.IsolationUnavailable, "fails code requirement"):
                live.main(["run", "--harness", "claude-code", "--case", "first",
                           "--out", str(self.home / "out")])
        run_case.assert_not_called()
        self.assertFalse(os.path.exists(marker))

    def test_preflight_executes_the_cached_release_after_the_launcher_changes(self):
        marker = self.home / "executed-release"
        self.binary.write_text(f"#!/bin/sh\necho admitted > '{marker}'\necho '{{\"loggedIn\": true}}'\n")
        self.binary.chmod(0o755)
        claude_code._host_runtime()
        other = self.versions / "2.1.401"
        other.write_text(f"#!/bin/sh\necho replacement > '{marker}'\necho '{{\"loggedIn\": true}}'\n")
        other.chmod(0o755)
        self.launcher.unlink()
        self.launcher.symlink_to(other)
        claude_code.preflight()
        self.assertEqual(marker.read_text(), "admitted\n")

    def test_preflight_refuses_changed_bytes_in_the_cached_release(self):
        claude_code._host_runtime()
        marker = self.home / "changed-executed"
        self.binary.write_text(f"#!/bin/sh\ntouch '{marker}'\necho '{{\"loggedIn\": true}}'\n")
        self.binary.chmod(0o755)
        with self.assertRaisesRegex(claude_code.IsolationUnavailable, "supported executable changed"):
            claude_code.preflight()
        self.assertFalse(os.path.exists(marker))

    def test_bytes_changed_during_verification_are_refused(self):
        self.fake_codesign('for last; do :; done\nprintf swapped > "$last"\nexit 0')
        with self.assertRaisesRegex(claude_code.IsolationUnavailable, f"supported executable changed: {re.escape(str(self.binary))}"):
            claude_code._host_runtime()

    def test_a_launcher_outside_the_versions_directory_is_refused(self):
        elsewhere = self.home / "elsewhere" / "2.1.400"
        elsewhere.parent.mkdir()
        elsewhere.write_bytes(b"installed claude")
        for name, target in (("outside", elsewhere), ("dot-dot", self.versions / ".." / "2.1.400"),
                             ("relative", Path("../share/claude/versions/2.1.400")), ("not-a-version", self.versions / "latest")):
            with self.subTest(target=name):
                claude_code._host_runtime.cache_clear()
                self.launcher.unlink()
                self.launcher.symlink_to(target)
                with self.assertRaisesRegex(claude_code.IsolationUnavailable, "does not select a release in"):
                    claude_code._host_runtime()
        self.launcher.unlink()
        self.launcher.write_bytes(b"installed claude")
        claude_code._host_runtime.cache_clear()
        with self.assertRaisesRegex(claude_code.IsolationUnavailable, "launcher is missing or not a symlink"):
            claude_code._host_runtime()
        self.assertFalse(os.path.exists(self.codesign_log))

    def test_a_linked_version_entry_or_versions_directory_is_refused(self):
        outside = self.home / "outside"
        outside.mkdir()
        (outside / "2.1.400").write_bytes(b"installed claude")
        self.binary.unlink()
        self.binary.symlink_to(outside / "2.1.400")
        with self.assertRaisesRegex(claude_code.IsolationUnavailable, f"unsupported executable: {re.escape(str(self.binary))}"):
            claude_code._host_runtime()
        self.binary.unlink()
        claude = self.versions.parent
        (outside / "versions").mkdir()
        (outside / "versions" / "2.1.400").write_bytes(b"installed claude")
        shutil.rmtree(claude)
        claude.symlink_to(outside)
        claude_code._host_runtime.cache_clear()
        with self.assertRaisesRegex(claude_code.IsolationUnavailable, f"unsafe directory: {re.escape(str(self.versions))}"):
            claude_code._host_runtime()
        self.assertFalse(os.path.exists(self.codesign_log))

    def test_both_supported_git_digests_become_the_selected_fingerprint(self):
        git = Path("/Library/Developer/CommandLineTools/usr/bin/git")
        for digest in ("a73bf622a2e470d5d57a4b1d5aef1e8680e67278018d4858a2f93825b7d595c7",
                       "be4afb2b003904725826250de9fb76567bbacf82323457b5a1ec26706b66bcae"):
            with self.subTest(digest=digest):
                claude_code._host_runtime.cache_clear()
                self.fingerprints[git] = digest
                runtime = claude_code._host_runtime()
                self.assertEqual(dict(runtime.fingerprints)[git], digest)

    def test_a_resigned_ripgrep_that_meets_the_openai_requirement_is_admitted(self):
        rg = claude_code.RG_BINARY
        self.fingerprints[rg] = hashlib.sha256(b"ripgrep 15.2.0 re-signed by OpenAI").hexdigest()
        runtime = claude_code._host_runtime()
        self.assertEqual(dict(runtime.fingerprints)[rg], self.fingerprints[rg])
        self.assertIn(rg, runtime.read_files)
        self.assertIn(str(rg.parent), runtime.path_env.split(":"))
        self.assertIn([
            "--verify", "--strict",
            '-R=identifier "com.openai.codex.rg" and anchor apple generic'
            " and certificate 1[field.1.2.840.113635.100.6.2.6] exists"
            " and certificate leaf[field.1.2.840.113635.100.6.1.13] exists"
            ' and certificate leaf[subject.OU] = "2DC432GLL2"',
            str(rg)], self.codesign_calls())

    def test_a_ripgrep_that_fails_the_openai_requirement_is_refused(self):
        self.fake_codesign('case "$3" in *2DC432GLL2*) echo \'code failed to satisfy specified code requirement(s)\' >&2; exit 3;; esac\nexit 0')
        with self.assertRaisesRegex(claude_code.IsolationUnavailable,
                                    r"codex-path/rg fails code requirement .*2DC432GLL2.*failed to satisfy"):
            claude_code._host_runtime()

    def test_a_symlink_at_the_ripgrep_path_is_refused_before_codesign_judges_it(self):
        rg = self.home / "codex-path/rg"
        rg.parent.mkdir()
        (self.home / "signed-rg").write_bytes(b"ripgrep")
        rg.symlink_to(self.home / "signed-rg")
        self.enterContext(patch.object(claude_code, "RG_BINARY", rg))
        with self.assertRaisesRegex(claude_code.IsolationUnavailable, f"unsupported executable: {re.escape(str(rg))}"):
            claude_code._host_runtime()
        self.assertNotIn(str(rg), [call[-1] for call in self.codesign_calls()])

    def test_prepared_runtime_rejects_a_ripgrep_re_signed_after_preparation(self):
        rg = claude_code.RG_BINARY
        with tempfile.TemporaryDirectory() as tmp:
            runtime = claude_code._host_runtime()
            run = live.Run(Path(tmp).resolve(), "claude-code", {"fixture": "tally"}, "0" * 40, 60)
            run.project.mkdir(parents=True)
            state = claude_code._bind_paths(run, replace(runtime, read_trees=()))
            self.assertEqual(dict(state.runtime.fingerprints)[rg], self.fingerprints[rg])
            self.fingerprints[rg] = hashlib.sha256(b"ripgrep 15.2.0 re-signed by OpenAI").hexdigest()
            with self.assertRaisesRegex(claude_code.IsolationUnavailable, "supported executable changed: .*codex-path/rg"):
                claude_code.child_env(run)

    @unittest.skipUnless(os.path.isfile(claude_code.RG_BINARY), "requires the ChatGPT app's ripgrep")
    def test_real_codesign_admits_the_openai_signed_ripgrep(self):
        installed = claude_code.RG_BINARY
        rg = self.ripgrep_judged_by_real_codesign()
        shutil.copyfile(installed, rg)
        runtime = claude_code._host_runtime()
        self.assertEqual(dict(runtime.fingerprints)[rg], hashlib.sha256(rg.read_bytes()).hexdigest())

    @unittest.skipUnless(os.access("/usr/bin/codesign", os.X_OK), "requires macOS codesign")
    def test_real_codesign_refuses_unsigned_and_other_signer_ripgrep(self):
        installed = claude_code.RG_BINARY
        rg = self.ripgrep_judged_by_real_codesign()
        candidates = [("unsigned", lambda: rg.write_text("#!/bin/sh\nexit 0\n")),
                      ("apple-signed", lambda: shutil.copyfile("/usr/bin/true", rg))]
        if os.path.isfile(installed):
            def resigned(*flags):
                shutil.copyfile(installed, rg)
                subprocess.run(["/usr/bin/codesign", *flags, str(rg)], check=True, capture_output=True)
            candidates += [("signature-removed", lambda: resigned("--remove-signature")),
                           ("ad-hoc-re-signed", lambda: resigned("--force", "--sign", "-"))]
        for name, install in candidates:
            with self.subTest(binary=name):
                claude_code._host_runtime.cache_clear()
                install()
                with self.assertRaisesRegex(claude_code.IsolationUnavailable,
                                            rf"{re.escape(str(rg))} fails code requirement .*2DC432GLL2"):
                    claude_code._host_runtime()

    @unittest.skipUnless(os.path.isfile(CHATGPT_CODEX), "requires the ChatGPT app's codex")
    def test_real_codesign_refuses_the_apps_codex_that_shares_ripgreps_team(self):
        team_only = 'anchor apple generic and certificate leaf[subject.OU] = "2DC432GLL2"'
        self.assertEqual(subprocess.run(["/usr/bin/codesign", "--verify", "--strict", f"-R={team_only}", str(CHATGPT_CODEX)],
                                        capture_output=True).returncode, 0)
        self.ripgrep_judged_by_real_codesign()
        self.enterContext(patch.object(claude_code, "RG_BINARY", CHATGPT_CODEX))
        with self.assertRaisesRegex(claude_code.IsolationUnavailable,
                                    rf"{re.escape(str(CHATGPT_CODEX))} fails code requirement .*code failed to satisfy"):
            claude_code._host_runtime()

    @unittest.skipUnless(os.path.isfile(claude_code.RG_BINARY), "requires the ChatGPT app's ripgrep")
    def test_real_codesign_never_admits_a_symlink_to_the_signed_ripgrep(self):
        installed = claude_code.RG_BINARY
        rg = self.ripgrep_judged_by_real_codesign()
        rg.symlink_to(installed)
        with self.assertRaisesRegex(claude_code.IsolationUnavailable, f"unsupported executable: {re.escape(str(rg))}"):
            claude_code._host_runtime()


measured_host = unittest.skipUnless((platform.system(), platform.release(), platform.machine()) ==
                                    ("Darwin", "25.6.0", "arm64") and os.access("/usr/bin/sandbox-exec", os.X_OK),
                                    "requires the measured Claude runtime")


@measured_host
class NativeClaude(unittest.TestCase):
    def test_the_installed_claude_is_admitted_by_its_anthropic_signature(self):
        if not claude_code.CLAUDE_LAUNCHER.is_symlink():
            self.skipTest("Claude Code is not installed through the native launcher")
        installed = Path(os.readlink(claude_code.CLAUDE_LAUNCHER))
        runtime = claude_code._host_runtime()
        self.assertEqual((runtime.binary, runtime.version), (installed.resolve(strict=True), installed.name))
        self.assertEqual(dict(runtime.fingerprints)[runtime.binary], hashlib.sha256(installed.read_bytes()).hexdigest())


@measured_host
class NativeGit(unittest.TestCase):
    def test_confined_path_resolves_native_git_without_the_selection_shim(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            run = live.Run(root, "claude-code", {"fixture": "tally"}, "0" * 40, 60)
            run.project.mkdir(parents=True)
            state = claude_code._bind_paths(run, claude_code._host_runtime())
            done = subprocess.run(["/usr/bin/sandbox-exec", "-p", claude_code._policy(state, 0),
                                   "/bin/sh", "-c", "command -v git"], cwd=run.project,
                                  env=claude_code.child_env(run), capture_output=True, text=True, timeout=10)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(done.stdout, "/Library/Developer/CommandLineTools/usr/bin/git\n")
            for args, expected in ((["init", "--quiet"], ""), (["status", "--porcelain"], "")):
                done = subprocess.run(["/usr/bin/sandbox-exec", "-p", claude_code._policy(state, 0),
                                       "/bin/sh", "-c", 'exec git "$@"', "sh", *args], cwd=run.project,
                                      env=claude_code.child_env(run), capture_output=True, text=True, timeout=10)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(done.stdout, expected)
            self.assertTrue((run.project / ".git" / "HEAD").is_file())

    def test_the_confined_user_scope_cannot_read_the_host_claude_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = live.Run(Path(tmp).resolve(), "claude-code", {"fixture": "tally"}, "0" * 40, 60)
            run.project.mkdir(parents=True)
            state = claude_code._bind_paths(run, claude_code._host_runtime())
            host = state.runtime.home / ".claude"
            if not host.is_dir():
                self.skipTest("the host has no ~/.claude to protect")
            for argv in (["/bin/ls", str(host)], ["/bin/cat", str(host / "settings.json")], ["/bin/ls", str(host / "skills")]):
                with self.subTest(argv=argv[0]):
                    done = subprocess.run(["/usr/bin/sandbox-exec", "-p", claude_code._policy(state, 0), *argv], cwd=run.project,
                                          env=claude_code.child_env(run), capture_output=True, text=True, timeout=10)
                    self.assertNotEqual(done.returncode, 0)
                    self.assertEqual(done.stdout, "")
                    self.assertIn("Operation not permitted", done.stderr)

    def test_prepared_runtime_rejects_a_different_supported_git_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = live.Run(Path(tmp).resolve(), "claude-code", {"fixture": "tally"}, "0" * 40, 60)
            run.project.mkdir(parents=True)
            state = claude_code._bind_paths(run, claude_code._host_runtime())
            git = claude_code.GIT_ROOT / "usr/bin/git"
            measured = hashlib.sha256(git.read_bytes()).hexdigest()
            self.assertEqual(dict(state.runtime.fingerprints)[git], measured)
            alternatives = dict(claude_code.PINNED_TOOLS)[git]
            other = next(digest for digest in alternatives if digest != measured)
            digest = claude_code._digest
            with patch.object(claude_code, "_digest", side_effect=lambda path: other if path == git else digest(path)):
                with self.assertRaisesRegex(claude_code.IsolationUnavailable, "supported executable changed"):
                    claude_code.child_env(run)


@measured_host
class NativeFixtureScripts(unittest.TestCase):
    def test_fixture_scripts_report_their_result_inside_the_sandbox(self):
        expected = {f"kiln/packages/{p}/check.sh": (code, "", summary) for p, code, summary in (
            ("ingest", 0, "OK"), ("shape", 0, "OK"), ("render", 1, "FAILED (failures=1)"), ("publish", 0, "OK"))}
        expected["relay/tools/old_callers.sh"] = (0, "3\n", None)
        self.assertEqual({p.relative_to(live.FIXTURES).as_posix() for p in live.FIXTURES.rglob("*.sh")}, set(expected))
        for script, (code, stdout, summary) in expected.items():
            fixture, path = script.split("/", 1)
            folder, name = path.rsplit("/", 1)
            with tempfile.TemporaryDirectory() as tmp:
                run = live.Run(Path(tmp).resolve(), "claude-code", {"fixture": fixture}, "0" * 40, 60)
                shutil.copytree(live.FIXTURES / fixture, run.project, copy_function=shutil.copy)
                state = claude_code._bind_paths(run, claude_code._host_runtime())
                for prefix in ([], ["/usr/bin/sandbox-exec", "-p", claude_code._policy(state, 0)]):
                    for cwd, argv in ((".", [str(run.project / path)]), (folder, ["sh", name])):
                        with self.subTest(script=script, confined=bool(prefix), argv=argv[-1]):
                            done = subprocess.run(prefix + argv, cwd=run.project / cwd, env=claude_code.child_env(run),
                                                  capture_output=True, text=True, timeout=60)
                            self.assertEqual((done.returncode, done.stdout), (code, stdout), done.stderr)
                            if summary:
                                self.assertIn(summary, done.stderr.splitlines(), done.stderr)


@measured_host
class NativeSkillCommands(unittest.TestCase):
    def test_skill_commands_give_the_host_result_inside_the_sandbox(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = live.Run(Path(tmp).resolve(), "claude-code", {"fixture": "tally"}, "0" * 40, 60)
            shutil.copytree(live.FIXTURES / "tally", run.project, copy_function=shutil.copy)
            skills = run.project / claude_code.SKILLS_DIR
            shutil.copytree(live.ROOT / "skills/show-me-your-work", skills / "show-me-your-work", copy_function=shutil.copy)
            state = claude_code._bind_paths(run, claude_code._host_runtime())
            env = claude_code.child_env(run)
            commands = {
                "log.sh": (f"{claude_code.SKILLS_DIR}/show-me-your-work/scripts/log.sh trail/log.tsv phase decision why evidence result"
                           " && cat trail/log.tsv",
                           r"ts\tphase\tdecision\twhy\tevidence\tresult\n\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ\tphase\tdecision\twhy\tevidence\tresult\n"),
                "mktemp": ('d=$(mktemp -d "${TMPDIR:-/tmp}/pstack-check.XXXXXX") && test -d "$d" && rm -r "$d"'
                           ' && ! test -e "$d" && printf "%s\\n" "${d%.*}"',
                           re.escape(f"{state.paths.tmp}/pstack-check\n")),
            }
            for prefix in ([], ["/usr/bin/sandbox-exec", "-p", claude_code._policy(state, 0)]):
                for name, (script, stdout) in commands.items():
                    with self.subTest(command=name, confined=bool(prefix)):
                        shutil.rmtree(run.project / "trail", ignore_errors=True)
                        done = subprocess.run(prefix + ["/bin/sh", "-c", script], cwd=run.project, env=env,
                                              capture_output=True, text=True, timeout=60)
                        self.assertEqual(done.returncode, 0, done.stderr)
                        self.assertRegex(done.stdout, rf"\A{stdout}\Z")
                        self.assertNotIn("command not found", done.stderr)



class CompactionRecords(unittest.TestCase):
    boundary = {"type": "system", "subtype": "compact_boundary"}

    def invoked(self, *skills):
        return {"type": "attachment", "attachment": {"type": "invoked_skills", "skills": [{"name": n, "content": c} for n, c in skills]}}

    def test_reattached_skills_are_named_and_sized_in_utf8_bytes_per_boundary(self):
        rows = [self.invoked(("early", "x")), self.boundary, self.invoked(("poteto-mode", "entry"), ("how", "ünï")), self.boundary,
                {"type": "user"}, self.invoked(("how", "late"))]
        self.assertEqual(claude_code.reattached_skills(rows),
                         [[{"name": "poteto-mode", "bytes": 5}, {"name": "how", "bytes": 5}], [{"name": "how", "bytes": 4}]])

    def test_compaction_records_take_seq_and_skills_only_when_the_counts_match(self):
        stream = [{**self.boundary, "compact_metadata": {"trigger": "auto", "pre_tokens": 67000, "post_tokens": 23000}}]
        skills = [[{"name": "poteto-mode", "bytes": 7904}]]
        matched = claude_code.compactions([stream], boundaries=[12], reattached=skills)
        self.assertEqual(matched, [{"turn": 0, "trigger": "auto", "pre_tokens": 67000, "post_tokens": 23000, "source": "stream",
                                    "seq": 12, "reattached_skills": skills[0]}])
        unmatched = claude_code.compactions([stream, stream], boundaries=[12], reattached=skills)
        self.assertEqual([("seq" in c, "reattached_skills" in c, c["pre_tokens"]) for c in unmatched], [(False, False, 67000)] * 2)

if __name__ == "__main__":
    unittest.main()
