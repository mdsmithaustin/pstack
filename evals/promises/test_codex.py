import json
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from grade_boundary import GradeRefused
from harnesses import codex


class Registration(unittest.TestCase):
    def test_prepare_installs_the_shipped_codex_agents(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            project = root / "project"
            skills = project / codex.SKILLS_DIR
            source = Path(__file__).resolve().parents[2] / "skills"
            for entry in source.glob("*/SKILL.md"):
                (skills / entry.parent.name).mkdir(parents=True)
                shutil.copy(entry, skills / entry.parent.name)
            script = Path("poteto-mode/scripts/subagents.py")
            (skills / script).parent.mkdir()
            shutil.copy(source / script, skills / script)
            bundle = Path("poteto-mode/references/subagents")
            shutil.copytree(source / bundle, skills / bundle)
            with mock.patch.object(codex, "host_auth", return_value=Path(__file__)), \
                    mock.patch.object(codex, "resolve_binary", return_value={}):
                codex.prepare(SimpleNamespace(root=root, project=project))
            agents = {p.stem for p in (project / ".codex/agents").glob("*.toml")}
            self.assertEqual(agents, {"poteto-agent", "trail-reviewer", "comment-sicko"})


class CallIds(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="pstack-ids-test-")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()

    def lines(self, name, rows):
        path = self.tmp / name
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        return path

    def test_harvest_expands_long_brace_lists_before_checking_paths(self):
        names = [f"principle-test-{n}" for n in range(20)]
        command = "cat .agents/skills/{" + ",".join(names) + "}/SKILL.md"
        self.assertEqual(codex.paths_read(command, self.tmp),
                         [str(self.tmp / ".agents/skills" / name / "SKILL.md") for name in names])
        self.assertEqual(codex.paths_read("cat " + "x" * 300, self.tmp), [])

    def test_codex_tool_events_carry_the_call_id(self):
        def item(payload):
            return {"type": "response_item", "payload": payload}
        rows = [{"type": "session_meta", "payload": {"cwd": "/w", "id": "s"}},
                item({"type": "function_call", "name": "exec_command", "call_id": "x1", "arguments": json.dumps({"cmd": "a"})}),
                item({"type": "function_call", "name": "exec_command", "call_id": "x2", "arguments": json.dumps({"cmd": "b"})}),
                item({"type": "function_call_output", "call_id": "x2", "output": "Error: nope"}),
                item({"type": "function_call_output", "call_id": "x1", "output": "fine"})]
        parsed = codex.harvest_rollout(self.lines("rollout-s.jsonl", rows).read_bytes())
        self.assertEqual([(e["kind"], e.get("id"), e.get("ok")) for e in parsed["events"]],
                         [("tool_call", "x1", None), ("tool_call", "x2", None), ("tool_result", "x2", False), ("tool_result", "x1", True)])

    def test_review_assignment_keeps_the_original_agent_type(self):
        for role in ("trail reviewer", "poteto-agent", "default"):
            with self.subTest(role=role):
                arguments = {"agent_type": role, "message": "Review as trail reviewer", "fork_turns": "none"}
                rows = [{"type": "session_meta", "payload": {"cwd": "/w", "id": "s"}},
                        {"type": "response_item",
                         "payload": {"type": "function_call", "name": "spawn_agent", "call_id": "x",
                                     "arguments": json.dumps(arguments)}}]
                data = "".join(json.dumps(row) + "\n" for row in rows).encode()
                event, = codex.harvest_rollout(data)["events"]
                self.assertEqual(event["input"], arguments)


class SkillListing(unittest.TestCase):
    ENTRIES = ("## Skills\n### Skill roots\n- `r1` = `/w/.agents/skills`\n### Available skills\n"
               "- deslop: Remove AI slop. (file: r1/deslop/SKILL.md)\n- how: Use for how X works. (file: r1/how/SKILL.md)\n")
    LISTED = {"deslop": "Remove AI slop.", "how": "Use for how X works."}

    def harvest(self, developer_text):
        rows = [{"type": "session_meta", "payload": {"cwd": "/w", "id": "s"}},
                {"type": "response_item", "payload": {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": developer_text}]}}]
        return "".join(json.dumps(r) + "\n" for r in rows).encode()

    def test_the_lead_rollout_listing_reaches_the_harvest_without_its_file_paths(self):
        data = self.harvest(self.ENTRIES + "</skills_instructions>")
        self.assertEqual(codex.harvest_rollout(data)["listed"], self.LISTED)
        self.assertEqual(codex.harvest_rollout(data[:data.index(b"\n") + 1])["listed"], None)

    def test_a_how_to_use_section_before_the_closing_tag_is_not_part_of_the_listing(self):
        text = self.ENTRIES + "### How to use skills\n- Discovery: the list above is the skills available.\n</skills_instructions>"
        self.assertEqual(codex.harvest_rollout(self.harvest(text))["listed"], self.LISTED)

    def test_the_listing_ends_at_the_closing_tag_when_the_next_heading_is_further_on(self):
        after = ("<permissions instructions>\nFilesystem sandboxing defines which files can be read or written. "
                 "`sandbox_mode` is `workspace-write`: The sandbox permits reading files, and editing files in `cwd` and `writable_roots`. "
                 "Editing files in other directories requires approval. Network access is restricted.\n"
                 "- network: restricted\n"
                 "Approval policy is currently never. Do not provide the `sandbox_permissions` for any reason, commands will be rejected.\n"
                 " The writable roots are `/w/tmp`, `/w/relay`, `/w/relay/.git`, `/private/tmp`.\n</permissions instructions>"
                 "<collaboration_mode># Collaboration Mode: Default\n\nYou are now in Default mode.\n\n"
                 "## request_user_input availability\n\nUse the `request_user_input` tool only when it is listed.")
        text = self.ENTRIES + "</skills_instructions>" + after
        self.assertEqual(codex.harvest_rollout(self.harvest(text))["listed"], self.LISTED)


class Compaction(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="pstack-codex-compact-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        (root / "transcripts").mkdir()
        (root / "launch.json").write_text(json.dumps({"path": "codex", "source": "test", "version": "test", "rejected": []}))
        self.run_ = SimpleNamespace(root=root, project=root / "w" / "relay", model=None, effort=None, timeout_s=60,
                                    case={"id": "c", "turns": ["what does relay do?", "/compact"]},
                                    turns=[{"index": 0, "session_id": "thread-1", "argv": ["codex", "what does relay do?"]}])

    def test_initial_and_resumed_turns_confine_writes_to_the_fixture_and_run_scratch(self):
        def execute(argv, cwd, env, timeout_s, stdout, stderr):
            stdout.write_text("")
            self.assertEqual(cwd, self.run_.project)
            self.assertEqual(env["TMPDIR"], str(self.run_.root / "tmp"))
            flags = tomllib.loads("\n".join(value for option, value in zip(argv, argv[1:]) if option == "-c"))
            self.assertEqual(flags["approval_policy"], "never")
            self.assertEqual(flags["sandbox_mode"], "workspace-write")
            self.assertEqual(flags["sandbox_workspace_write"], {
                "writable_roots": [str(self.run_.project / ".git"), env["TMPDIR"]],
                "exclude_slash_tmp": True,
                "exclude_tmpdir_env_var": True,
            })
            return {"argv": argv}

        with mock.patch.object(codex.live, "execute", side_effect=execute):
            for index, text in enumerate(self.run_.case["turns"]):
                with self.subTest(index=index):
                    codex.turn(self.run_, text, index)

    def test_a_compact_turn_resumes_with_a_small_auto_compact_limit(self):
        def execute(argv, cwd, env, timeout_s, stdout, stderr):
            stdout.write_text("")
            return {"argv": [str(a) for a in argv], "exit_code": 0, "timed_out": False, "duration_s": 1.0}
        with mock.patch.object(codex.live, "execute", side_effect=execute):
            record = codex.turn(self.run_, "/compact", 1)
        argv = record["argv"]
        self.assertEqual(argv[1:3], ["exec", "resume"])
        self.assertEqual(argv[argv.index("model_auto_compact_token_limit=2000") - 1], "-c")
        self.assertEqual(argv[-3:], ["--", "thread-1", "/compact"])
        self.assertEqual(record["session_id"], "thread-1")
        with mock.patch.object(codex.live, "execute", side_effect=execute):
            later = codex.turn(self.run_, "what does relay do?", 1)["argv"]
        self.assertNotIn("model_auto_compact_token_limit=2000", later)

    def test_a_first_turn_cannot_compact(self):
        with self.assertRaisesRegex(ValueError, "a /compact turn needs an earlier turn to compact"):
            codex.turn(self.run_, "/compact", 0)

    def test_the_rollout_compaction_record_is_stamped_with_the_turn_it_opened(self):
        def message(role, text):
            return {"type": "response_item", "payload": {"type": "message", "role": role, "content": [{"type": "input_text", "text": text}]}}
        rows = [{"type": "session_meta", "payload": {"cwd": "/w", "id": "thread-1"}},
                {"type": "event_msg", "payload": {"type": "task_started"}}, message("user", "what does relay do?"),
                message("assistant", "It imports feeds."), {"type": "event_msg", "payload": {"type": "task_started"}},
                {"type": "compacted", "ordinal": 33, "payload": {"message": "", "replacement_history": []}},
                {"type": "event_msg", "payload": {"type": "item_completed", "item": {"type": "ContextCompaction", "id": "k"}}},
                message("user", "/compact"), message("assistant", "Compacted.")]
        data = "".join(json.dumps(r) + "\n" for r in rows).encode()
        lead = codex.harvest_rollout(data, ["what does relay do?", "/compact"])
        self.assertEqual(lead["compactions"], [{"turn": 1, "ordinal": 33, "source": "rollout", "seq": 2, "pre_tokens": None, "post_tokens": None, "kept_skill_bodies": 0}])
        self.assertEqual([(e["turn"], e["kind"]) for e in lead["events"] if e["kind"] in ("user", "text")],
                         [(0, "user"), (0, "text"), (1, "user"), (1, "text")])
        self.assertEqual(codex.harvest_rollout(data)["compactions"], [{"turn": None, "ordinal": 33, "source": "rollout", "seq": 1, "pre_tokens": None, "post_tokens": None, "kept_skill_bodies": 0}])

    def test_the_compaction_record_carries_token_counts_and_kept_skill_bodies(self):
        def tokens(n):
            return {"type": "event_msg", "payload": {"type": "token_count", "info": {"last_token_usage": {"input_tokens": n}}}}
        kept = [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": "<skill>\n<name>how</name>\n<path>/s/how/SKILL.md</path>\nbody"}]},
                {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "a plain summary"}]}]
        rows = [{"type": "session_meta", "payload": {"cwd": "/w", "id": "thread-1"}},
                {"type": "event_msg", "payload": {"type": "task_started"}}, tokens(41000), tokens(59000),
                {"type": "compacted", "ordinal": 7, "payload": {"message": "", "replacement_history": kept}},
                tokens(59000), tokens(20500), tokens(23000)]
        data = "".join(json.dumps(r) + "\n" for r in rows).encode()
        self.assertEqual(codex.harvest_rollout(data)["compactions"],
                         [{"turn": None, "ordinal": 7, "source": "rollout", "seq": 0, "pre_tokens": 59000, "post_tokens": 20500, "kept_skill_bodies": 1}])


class CopyInto(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="pstack-copy-test-")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.source = self.tmp / "native" / "rollout-a.jsonl"
        self.outside = self.tmp / "outside.jsonl"
        self.outside.write_bytes(b"outside marker\n")

    def test_destination_link_is_refused_without_writing_outside(self):
        captured = self.tmp / "captured"
        captured.mkdir()
        (captured / self.source.name).symlink_to(self.outside)
        with self.assertRaises(GradeRefused):
            codex.copy_into({self.source: b"native rollout\n"}, captured)
        self.assertEqual(self.outside.read_bytes(), b"outside marker\n")

    def test_regular_rollout_is_copied(self):
        copied = codex.copy_into({self.source: b"native rollout\n"}, self.tmp / "captured")
        self.assertEqual(copied, [str(self.tmp / "captured" / "rollout-a.jsonl")])
        self.assertEqual(Path(copied[0]).read_bytes(), b"native rollout\n")


class HarvestCopies(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="pstack-codex-harvest-")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve() / "run"
        self.run_ = SimpleNamespace(root=root, project=root / "w" / "p", case={"turns": ["go"]},
                                    turns=[{"session_id": "lead", "argv": ["codex", "go"]}])
        store = root / "codex-home" / "sessions" / "2026"
        store.mkdir(parents=True)
        self.rollouts = {"lead": store / "rollout-x-lead.jsonl", "kid": store / "rollout-y-kid.jsonl"}
        self.write("native")
        (root / "launch.json").write_text(json.dumps({"path": "codex", "source": "test", "version": "test", "rejected": []}))

    def write(self, version):
        for thread, path in self.rollouts.items():
            meta = {"id": thread, "cwd": "/w", **({"parent_thread_id": "lead"} if thread == "kid" else {})}
            path.write_text("".join(json.dumps(r) + "\n" for r in [
                {"type": "session_meta", "payload": meta},
                {"type": "response_item", "payload": {"type": "message", "role": "assistant",
                                                      "content": [{"type": "output_text", "text": f"{version} {thread} reply"}]}}]))

    def retained_reply(self, trace, thread):
        path = next(Path(p) for p in trace["transcript_paths"] if Path(p).name == self.rollouts[thread].name)
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        return rows[-1]["payload"]["content"][0]["text"]

    def test_the_trace_matches_the_retained_rollouts_when_natives_change_around_the_copy(self):
        copy = codex.copy_into

        def rewrite_around_copy(*args):
            self.write("before-copy")
            copied = copy(*args)
            self.write("after-copy")
            return copied

        with mock.patch.object(codex, "copy_into", side_effect=rewrite_around_copy):
            trace = codex.harvest(self.run_)
        self.assertEqual((trace["final_reply"], [s["final_reply"] for s in trace["x_subagents"]]),
                         (self.retained_reply(trace, "lead"), [self.retained_reply(trace, "kid")]))

    def test_a_linked_child_persona_takes_precedence_over_an_inferred_brief_persona(self):
        lead, kid = self.rollouts["lead"], self.rollouts["kid"]
        call = {"type": "response_item", "payload": {
            "type": "function_call", "name": "spawn_agent", "call_id": "spawn-1",
            "arguments": json.dumps({"message": "Review as your assigned role (persona: comment-sicko)."})}}
        started = {"type": "event_msg", "payload": {"type": "item_completed", "item": {
            "type": "SubAgentActivity", "kind": "started", "id": "spawn-1", "agent_thread_id": "kid"}}}
        lead.write_text(lead.read_text() + json.dumps(call) + "\n" + json.dumps(started) + "\n")
        meta, reply = map(json.loads, kid.read_text().splitlines())
        reply["payload"]["content"][0]["text"] = "persona: comment-sicko\nReviewed the comments."
        kid.write_text(json.dumps(meta) + "\n" + json.dumps(reply) + "\n")

        spawn, = codex.harvest(self.run_)["spawns"]
        self.assertEqual((spawn["persona"], spawn["x_persona_source"]), ("comment-sicko", "child first reply"))

    def test_builder_selection_uses_the_linked_rollout_and_only_completed_source_changes(self):
        import live
        import oracles

        case = live.load_case("delegate-model-sol-run")
        args = {"agent_type": "poteto-agent", "model": "gpt-6.2-sol", "reasoning_effort": "high", "fork_turns": "none"}

        def append(thread, kind, **payload):
            with self.rollouts[thread].open("a") as stream:
                print(json.dumps({"type": kind, "payload": payload}), file=stream)

        def grade(status="completed", models=("gpt-6.2-sol",), **overrides):
            self.write("native")
            append("lead", "response_item", type="function_call", name="spawn_agent", call_id="spawn",
                   arguments=json.dumps({**args, **overrides}))
            append("lead", "event_msg", type="item_completed",
                   item={"type": "SubAgentActivity", "kind": "started", "id": "spawn", "agent_thread_id": "kid"})
            for model in models:
                append("kid", "turn_context", model=model, effort="high")
            append("kid", "event_msg", type="item_completed",
                   item={"type": "FileChange", "id": "edit", "status": status, "changes": {"units/convert.py": {}}})
            trace = codex.harvest(self.run_)
            return oracles.check("implementation-uses-configured-model", trace, case, None)["verdict"]

        self.assertEqual(grade(), oracles.PASS)
        self.assertEqual(grade(status="failed"), oracles.INCONCLUSIVE)
        self.assertEqual(grade(models=()), oracles.INCONCLUSIVE)
        self.assertEqual(grade(models=("gpt-6.2-sol", "gpt-6.2-astra")), oracles.FAIL)
        self.assertEqual(grade(fork_turns="all"), oracles.FAIL)
        self.assertEqual(grade(reasoning_effort="low"), oracles.FAIL)

    def test_harvest_refuses_a_linked_or_vanished_turn_stream(self):
        outside = self.run_.root / "outside.jsonl"
        outside.write_text(json.dumps({"type": "item.completed", "item": {"type": "todo_list", "items": []}}) + "\n")
        stream = self.run_.root / "transcripts" / "turn-0.jsonl"
        stream.parent.mkdir()
        self.run_.turns[0]["stream"] = str(stream)
        for plant, reason in ((lambda: stream.symlink_to(outside), "unsafe_link"),
                              (lambda: stream.symlink_to(self.run_.root / "missing"), "unsafe_link"),
                              (lambda: None, "input_changed")):
            with self.subTest(reason=reason):
                stream.unlink(missing_ok=True)
                plant()
                with self.assertRaises(GradeRefused) as refused:
                    codex.harvest(self.run_)
                self.assertEqual(refused.exception.receipt["reason"], reason)


class FindRollouts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="pstack-find-test-")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.store = self.tmp / "sessions" / "2026"
        self.store.mkdir(parents=True)
        self.lead = self.rollout(self.store / "rollout-a-lead.jsonl", {"id": "lead"})
        self.outside = self.rollout(self.tmp / "outside.jsonl", {"id": "kid", "parent_thread_id": "lead"})
        (self.tmp / "outside-directory").mkdir()

    def rollout(self, path, meta):
        path.write_text(json.dumps({"type": "session_meta", "payload": meta}) + "\n")
        return path

    def test_linked_rollout_is_refused_before_discovery_reads_it(self):
        self.assertEqual(codex.find_rollouts(self.store, {"lead"}), ({self.lead: self.lead.read_bytes()}, {}))
        link = self.store / "rollout-b-kid.jsonl"
        for target in (self.outside, self.tmp / "missing", self.tmp / "outside-directory"):
            with self.subTest(target=target.name):
                link.unlink(missing_ok=True)
                link.symlink_to(target)
                with self.assertRaises(GradeRefused):
                    codex.find_rollouts(self.store, {"lead"})

    def test_linked_directory_in_the_store_is_refused(self):
        linked = self.tmp / "outside-directory"
        self.rollout(linked / "rollout-z.jsonl", {"id": "kid", "parent_thread_id": "lead"})
        (self.store / "linkdir").symlink_to(linked, target_is_directory=True)
        with self.assertRaises(GradeRefused) as refused:
            codex.find_rollouts(self.store, {"lead"})
        self.assertEqual(refused.exception.receipt,
                         {"run_id": None, "reason": "unsafe_link", "detail": str(self.store / "linkdir")})


if __name__ == "__main__":
    unittest.main()
