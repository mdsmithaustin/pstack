import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import live
import plan_receipts
from oracles import CONFIRMED_PLAN, SHELL_TOOLS, expand_brace_lists, injected_principles, role_line_fields, shell_output_fields
from grade_boundary import GradeRefused, read_file, write_file
from harnesses.login import Login, LoginRequired, check_status

SKILLS_DIR = ".agents/skills"
PRIVATE_DIRS = [".agents/", ".codex/"]
SHARES_HOST_TMP = False

APP_BIN = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
MODEL = "gpt-6.1-sol"
EFFORT = "high"
COMPACT = "/compact"
COMPACT_TOKEN_LIMIT = 2000
LOGIN = Login("codex", "codex login", re.compile(
    r"access token could not be refreshed|refresh token was (?:already used|rejected)|log out and sign in again|"
    r"authentication session could not be refreshed|Not logged in", re.I))
ENV_KEPT = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "LC_MESSAGES", "TERM", "USER", "LOGNAME", "SHELL", "TZ",
            "SSL_CERT_FILE", "SSL_CERT_DIR", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",
            "http_proxy", "https_proxy", "no_proxy")

READ_COMMANDS = {"cat", "head", "tail", "sed", "nl", "less", "more", "bat", "awk", "wc", "grep", "rg"}
SHELL_WRAPPERS = {"bash", "sh", "zsh", "/bin/bash", "/bin/sh", "/bin/zsh"}
PERSONA_LINE = re.compile(r"persona: ([\w-]+)")
REPLY_PERSONA_LINE = re.compile(r"^persona: ([\w-]+)[ \t]*$", re.M)
AVAILABLE_SKILLS = "### Available skills"
LISTING_END = re.compile(r"</skills_instructions>|\n#")
SKILL_INJECTION = re.compile(r"^<skill>\n<name>([^<]+)</name>\n<path>([^<]+)</path>")


def child_env(root):
    env = {k: os.environ[k] for k in ENV_KEPT if k in os.environ}
    env.update(HOME=str(root / "home"), CODEX_HOME=str(root / "codex-home"), TMPDIR=str(root / "tmp"), **plan_receipts.env(root))
    return env


def resolve_binary(env):
    """First candidate whose `--version` exits 0 under the run's own env, so a
    mise shim that needs the real HOME is rejected here and not mid-run."""
    candidates = [("CODEX_BIN", os.environ.get("CODEX_BIN")), ("PATH", shutil.which("codex", path=env.get("PATH"))),
                  ("chatgpt-app", APP_BIN)]
    rejected = []
    for source, path in candidates:
        if not path or not Path(path).exists():
            continue
        try:
            probe = subprocess.run([path, "--version"], env=env, capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired) as error:
            rejected.append({"source": source, "path": path, "error": repr(error)})
            continue
        if probe.returncode == 0:
            return {"source": source, "path": path, "version": probe.stdout.strip(), "rejected": rejected}
        rejected.append({"source": source, "path": path, "exit_code": probe.returncode, "stderr": probe.stderr[-300:]})
    raise RuntimeError(f"no working codex binary; rejected: {json.dumps(rejected)}")


def host_auth():
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "auth.json"


def preflight():
    """Ask the CLI whether it holds a login. The CLI refreshes an expired access token itself when it runs, so the token's
    own expiry is not checked here."""
    auth = host_auth()
    if not auth.is_file():
        raise LoginRequired(LOGIN, f"no login at {auth}")
    check_status(LOGIN, [resolve_binary(dict(os.environ))["path"], "login", "status"])


def prepare(run):
    root = run.root
    for name in ("home", "codex-home", "tmp", "transcripts"):
        (root / name).mkdir(exist_ok=True)
    plan_receipts.prepare(root, run.project / SKILLS_DIR)
    auth = host_auth()
    if not auth.is_file():
        raise LoginRequired(LOGIN, f"no login at {auth}")
    link = root / "codex-home" / "auth.json"
    if not link.is_symlink():
        link.symlink_to(auth)
    script = run.project / SKILLS_DIR / "poteto-mode/scripts/subagents.py"
    install = subprocess.run([sys.executable, str(script), "install", "--harness", "codex", "--project", str(run.project)],
                             check=True, capture_output=True, text=True).stdout
    (root / "personas-install.json").write_text(install)
    if json.loads(install).get("payload") != "ready":
        raise RuntimeError(f"persona registration not ready: {install[:300]}")
    binary = resolve_binary(child_env(root))
    (root / "launch.json").write_text(json.dumps(binary, indent=1) + "\n")


def config_flags(run):
    project = run.project
    plan = str(run.case.get("env", {}).get("todo_tools") is not False).lower()
    trusted_project = json.dumps(str(project), ensure_ascii=False)
    writable_roots = json.dumps([str(project / ".git"), str(run.root / "tmp")], ensure_ascii=False)
    return ["--disable", "apps", "-c", f'model="{run.model or MODEL}"', "-c", f'model_reasoning_effort="{run.effort or EFFORT}"',
            "-c", 'approval_policy="never"', "-c", 'sandbox_mode="workspace-write"',
            "-c", f"tools.update_plan.enabled={plan}",
            "-c", f'projects={{{trusted_project}={{trust_level="trusted"}}}}',
            "-c", f"sandbox_workspace_write.writable_roots={writable_roots}",
            "-c", "sandbox_workspace_write.exclude_slash_tmp=true",
            "-c", "sandbox_workspace_write.exclude_tmpdir_env_var=true"]


def thread_id(stream):
    for record in records(read_file(stream)):
        if record.get("type") == "thread.started":
            return record.get("thread_id")
    return None


def turn(run, text, index):
    launch = json.loads((run.root / "launch.json").read_text())
    skill, rest = live.split_entry(run.case, text, index)
    prompt = f"${skill} {rest}".rstrip() if skill else text
    transcripts = run.root / "transcripts"
    stream, errors, last = (transcripts / f"turn-{index}.{ext}" for ext in ("jsonl", "err", "last-message.txt"))
    resume = []
    if index:
        previous = next((t["session_id"] for t in reversed(run.turns) if t.get("session_id")), None)
        if not previous:
            raise RuntimeError("no session id from an earlier turn to resume")
        resume = ["resume"]
    if text.strip() == COMPACT and not index:
        raise ValueError("a /compact turn needs an earlier turn to compact")
    limit = COMPACT_TOKEN_LIMIT if text.strip() == COMPACT else run.case.get("env", {}).get("auto_compact_token_limit")
    compact = ["-c", f"model_auto_compact_token_limit={int(limit)}"] if limit else []
    tail = ["--json", "-o", str(last), "--", *([previous] if index else []), prompt]
    argv = [launch["path"], "exec", *resume, *config_flags(run), *compact, *tail]
    record = live.execute(argv, run.project, child_env(run.root), run.timeout_s, stream, errors)
    record.update(index=index, session_id=thread_id(stream) or (previous if index else None), stream=str(stream),
                  stderr=str(errors), last_message=str(last), codex_bin=launch["path"], codex_bin_source=launch["source"])
    return record


def decode_json(text):
    """json.loads, refusing a value nested too deep to write back into a trace: Python 3.14 parses deeper than it encodes."""
    value = json.loads(text)
    json.dumps([[[value]]])
    return value


def records(data):
    for line in data.decode(errors="replace").splitlines():
        try:
            record = decode_json(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(record, dict):
            yield record


def session_meta(data):
    for record in records(data):
        if record.get("type") == "session_meta":
            return record.get("payload") or {}
    return {}


def find_rollouts(store, threads):
    linked = next((p for p in store.rglob("*") if p.is_symlink() and p.is_dir()), None)
    if linked:
        raise GradeRefused("unsafe_link", linked)
    contents = {path: read_file(path) for path in sorted(store.rglob("rollout-*.jsonl"))}
    metas = {path: session_meta(data) for path, data in contents.items()}
    leads = [p for p, m in metas.items() if m.get("id") in threads or any(p.name.endswith(f"-{t}.jsonl") for t in threads)]
    if not threads:
        leads = [p for p, m in metas.items() if not m.get("parent_thread_id")]
    chosen, seen = list(leads), {metas[p].get("id") for p in leads}
    while True:
        children = [p for p, m in metas.items() if p not in chosen and m.get("parent_thread_id") in seen]
        if not children:
            return {p: contents[p] for p in leads}, {p: contents[p] for p in chosen[len(leads):]}
        chosen += children
        seen |= {metas[p].get("id") for p in children}


def relay_exec_results(items):
    calls, answers = {}, {}
    for index, item in enumerate(items):
        call = item.get("call_id")
        if not call:
            continue
        if item.get("type") == "custom_tool_call" and item.get("name") == "exec":
            calls.setdefault(call, []).append((index, item.get("input")))
        elif item.get("type") == "custom_tool_call_output":
            answers.setdefault(call, []).append((index, item))
    for call, matches in calls.items():
        paired = answers.get(call, [])
        if len(matches) != 1 or len(paired) != 1:
            continue
        start, command = matches[0]
        finish, result = paired[0]
        if (start >= finish or not isinstance(command, str) or len(command) > 8192
                or not result.get("id") or not isinstance(result.get("output"), list)):
            continue
        for block in result["output"]:
            if not isinstance(block, dict) or block.get("type") != "input_text":
                continue
            text = block.get("text")
            if not isinstance(text, str) or len(text) > 262144:
                continue
            response = parse_arguments(text)
            value = response.get("value", response)
            if (isinstance(value, dict) and isinstance(value.get("output"), str)
                    and type(value.get("exit_code")) is int):
                yield {"call": call, "result": result["id"], "input": command,
                       "exit_code": value["exit_code"], "output": value["output"]}


def relay_lead_items(leads, thread, project):
    if not thread:
        return []
    matched = [data for data in leads.values() if session_meta(data).get("id") == thread]
    if len(matched) != 1:
        return []
    meta = session_meta(matched[0])
    if meta.get("cwd") != str(project) or meta.get("parent_thread_id"):
        return []
    return [row["payload"] for row in records(matched[0])
            if row.get("type") in ("response_item", "event_msg") and isinstance(row.get("payload"), dict)]


def relay_lead_evidence(leads, thread, project):
    relevant = re.compile(r"preserve\.py|\bunittest\b|\brelay[ \t]+import\b")
    reads = [result for result in relay_exec_results(relay_lead_items(leads, thread, project))
             if relevant.search(result["input"])]
    kept = [{**result, "output": result["output"][:8000],
             "truncated": len(result["output"]) > 8000} for result in reads[-20:]]
    return ([{"omitted": len(reads) - 20}, *kept] if len(reads) > 20 else kept)


def relay_message(content, sealed=False):
    if not isinstance(content, str) or not content:
        return {"availability": "unavailable"}
    value = {"sha256": hashlib.sha256(content.encode()).hexdigest(), "length": len(content)}
    if sealed or content.startswith("gAAAA"):
        return {**value, "availability": "sealed"}
    return {**value, "availability": "available" if len(content) <= 8192 else "truncated",
            "text": content[:8192]}


def relay_incoming(rows, turn_id, recipient, parent_messages):
    incoming = []
    by_digest = {}
    for message in parent_messages:
        if message.get("sha256"):
            by_digest.setdefault(message["sha256"], []).append(message["call"])
    for index, row in enumerate(rows):
        msg = row.get("payload") or {}
        if msg.get("type") != "agent_message":
            continue
        previous = rows[index - 1] if index else {}
        meta = previous.get("payload") if previous.get("type") == "inter_agent_communication_metadata" else None
        blocks = msg.get("content") or []
        frame, _, body = text_of(blocks).partition("Payload:\n")
        encrypted = [block.get("encrypted_content") for block in blocks if isinstance(block, dict)
                     and block.get("type") == "encrypted_content"]
        message = relay_message(encrypted[0], sealed=True) if len(encrypted) == 1 else relay_message(body)
        candidates = (by_digest.get(message.get("sha256"), [])
                      if msg.get("author") == "/root" and msg.get("recipient") == recipient else [])
        task = re.search(r"^Task name: (.+)$", frame, re.M)
        observed_turn = (msg.get("internal_chat_message_metadata_passthrough") or {}).get("turn_id")
        if observed_turn != turn_id or meta is None or len(encrypted) > 1:
            message = {**message, "availability": "unavailable"}
        incoming.append({**message, "id": msg.get("id"), "sender": msg.get("author"),
                         "recipient": msg.get("recipient"), "task": task[1] if task else None,
                         "framing": frame[:512], "turn": observed_turn,
                         "trigger_turn": (meta or {}).get("trigger_turn"),
                         "parent_call": candidates[0] if len(candidates) == 1 else None})
    return incoming[:16], max(0, len(incoming) - 16)


def relay_review_turns(data, thread, child, spawn, args, parent_messages, completed):
    rows = [row for row in records(data) if isinstance(row.get("payload"), dict)]
    starts = [i for i, row in enumerate(rows) if row.get("type") == "event_msg"
              and row["payload"].get("type") == "task_started"]
    turn_ids = [rows[start]["payload"].get("turn_id") for start in starts]
    actions = [event for event in harvest_rollout(data)["events"] if event["kind"] in ("tool_call", "tool_result")]
    kept_actions = []
    remaining = 160 * 8192
    for event in actions[:160]:
        size = len(json.dumps(event).encode())
        if size > remaining:
            break
        kept_actions.append(event)
        remaining -= size
    omitted_actions = len(actions) - len(kept_actions)
    omitted_turns = max(0, len(starts) - 8)
    ranges = list(zip(starts, starts[1:] + [len(rows)])) if starts else [(-1, len(rows))]
    ranges = ranges[:4] + ranges[-4:] if omitted_turns else ranges
    for start, end in ranges:
        turn_id = rows[start]["payload"].get("turn_id") if start >= 0 else None
        turn = rows[start + 1:end]
        finishes = [i for i, row in enumerate(turn) if row.get("type") == "event_msg"
                    and row["payload"].get("type") == "task_complete"]
        limit = finishes[0] if len(finishes) == 1 else len(turn)
        reports = [(i, row["payload"]) for i, row in enumerate(turn[:limit]) if row.get("type") == "response_item"
                   and row["payload"].get("type") == "message" and row["payload"].get("role") == "assistant"
                   and row["payload"].get("phase") == "final_answer" and row["payload"].get("id")]
        if not reports:
            continue
        index, report = reports[-1]
        report_text = text_of(report.get("content")).strip()
        if not report_text:
            continue
        items = [row["payload"] for row in turn[:index] if row.get("type") == "response_item"
                 and (row["payload"].get("internal_chat_message_metadata_passthrough") or {}).get("turn_id", turn_id) == turn_id]
        calls = [{"call": p["call_id"], "input": p["input"]} for p in items
                 if p.get("type") == "custom_tool_call" and p.get("name") == "exec"
                 and p.get("call_id") and isinstance(p.get("input"), str) and len(p["input"]) <= 8192]
        incoming, omitted_messages = relay_incoming(turn[:index], turn_id, spawn["agent_path"], parent_messages)
        native_report_turn = (report.get("internal_chat_message_metadata_passthrough") or {}).get("turn_id", turn_id)
        parent_completion = completed.get(turn_id, [])
        linked = (turn_id and turn_ids.count(turn_id) == 1 and native_report_turn == turn_id
                  and len(parent_completion) == 1 and len(finishes) == 1
                  and turn[finishes[0]]["payload"].get("turn_id") == turn_id and len(reports) == 1)
        yield {
            "lead": thread, "spawn": spawn["id"], "child": child["id"], "cwd": child.get("cwd"),
            "turn": turn_id, "parent_completion": parent_completion[0] if len(parent_completion) == 1 else None,
            "report_id": report["id"], "report": report_text[:8192],
            "spawn_input": {k: args.get(k) for k in ("agent_type", "fork_turns", "task_name", "model", "reasoning_effort")},
            "brief": relay_message(args.get("message")), "actions": kept_actions,
            "parent_messages": parent_messages[1:17], "incoming": incoming,
            "omitted": {"actions": omitted_actions, "turns": omitted_turns, "incoming": omitted_messages,
                        "parent_messages": max(0, len(parent_messages) - 17)},
            "incomplete": (not linked or omitted_actions > 0 or omitted_turns > 0 or omitted_messages > 0
                           or len(parent_messages) > 17 or len(report_text) > 8192
                           or args.get("fork_turns") not in ("all", "none")),
            "read_calls": calls, "reads": list(relay_exec_results(items)),
        }


def relay_review_inputs(leads, children, thread, project):
    parent = relay_lead_items(leads, thread, project)
    reviews = []
    for data in children.values():
        child = session_meta(data)
        child_id = child.get("id")
        role = child.get("agent_role")
        if (not child_id or child_id == thread or child.get("parent_thread_id") != thread
                or not isinstance(role, str) or role.strip().lower() != "trail reviewer"):
            continue
        activity = [(i, p["item"]) for i, p in enumerate(parent) if p.get("thread_id") == thread
                    and p.get("item", {}).get("type") == "SubAgentActivity"
                    and p["item"].get("agent_thread_id") == child_id]
        starts = [(i, a) for i, a in activity if a.get("kind") == "started"]
        if len(starts) != 1:
            continue
        started, spawn = starts[0]
        calls = [(i, p) for i, p in enumerate(parent) if p.get("call_id") == spawn.get("id")
                 and p.get("type") == "function_call" and p.get("name") == "spawn_agent"]
        replies = [(i, p) for i, p in enumerate(parent) if p.get("call_id") == spawn.get("id")
                   and p.get("type") == "function_call_output"]
        if len(calls) != 1 or len(replies) != 1:
            continue
        called, call = calls[0]
        replied, reply = replies[0]
        if not called < started < replied or not any(
                i > replied and a.get("kind") == "completed" and a.get("agent_path") == spawn.get("agent_path")
                for i, a in activity):
            continue
        args = parse_arguments(call.get("arguments"))
        role = args.get("agent_type")
        if (not isinstance(role, str) or role.strip().lower() != "trail reviewer"
                or not spawn.get("agent_path") or parse_arguments(reply.get("output")).get("task_name") != spawn["agent_path"]):
            continue

        completed = {}
        interactions = {}
        for position, event in activity:
            event_id = event.get("id") or ""
            if event.get("agent_path") != spawn["agent_path"] or position <= replied:
                continue
            if event.get("kind") == "completed" and event_id.startswith("subagent-completed-"):
                completed.setdefault(event_id.removeprefix("subagent-completed-"), []).append(event_id)
            elif event.get("kind") == "interacted":
                interactions[event_id] = position
        messages = [{"call": spawn["id"], **relay_message(args.get("message"))}]
        for position, message in enumerate(parent):
            call_id = message.get("call_id")
            if (message.get("type") != "function_call" or message.get("name") not in ("send_message", "followup_task")
                    or call_id not in interactions or not replied < position < interactions[call_id]):
                continue
            sent = parse_arguments(message.get("arguments"))
            messages.append({"call": call_id, "tool": message["name"], "sender": "/root",
                             "recipient": spawn["agent_path"], "target": sent.get("target"),
                             "parent_turn": (message.get("internal_chat_message_metadata_passthrough") or {}).get("turn_id"),
                             **relay_message(sent.get("message"))})
        reviews.extend(relay_review_turns(data, thread, child, spawn, args, messages, completed))
    return reviews


def text_of(content):
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "".join(part["text"] for part in content if isinstance(part, dict) and isinstance(part.get("text"), str))


def argument_object(value):
    if isinstance(value, dict):
        return value
    try:
        parsed = decode_json(value)
    except (TypeError, ValueError, RecursionError):
        return None
    return parsed if isinstance(parsed, dict) else None


def parse_arguments(value):
    found = argument_object(value)
    if found is not None:
        return found
    try:
        return {"value": decode_json(value)}
    except (TypeError, ValueError, RecursionError):
        return {"raw": value}


def shell_script(command):
    if isinstance(command, list):
        if len(command) >= 3 and command[0] in SHELL_WRAPPERS and command[1] in ("-lc", "-c"):
            return command[2]
        return shlex.join(command)
    return command or ""


def paths_read(script, cwd):
    found = []
    for segment in re.split(r"\|\||&&|[|;\n]", script):
        try:
            words = shlex.split(expand_brace_lists(segment))
        except ValueError:
            words = segment.split()
        if not words or Path(words[0]).name not in READ_COMMANDS:
            continue
        for word in words[1:]:
            if word.startswith(("-", "<", ">")):
                continue
            candidate = Path(word) if word.startswith("/") else cwd / word
            if os.path.isfile(candidate) or (re.search(r"\.[A-Za-z0-9]+$", word) and "/" in word):
                found.append(str(candidate.resolve() if os.path.exists(candidate) else candidate))
    return found


def text_worklist(text):
    return live.chat_worklist(text)

def plan_items(arguments):
    return [{"text": step.get("step", ""), "state": str(step.get("status", "pending")).replace("_", " ")}
            for step in arguments.get("plan") or [] if isinstance(step, dict)]


def js_update_plan_calls(code):
    calls = []
    for match in re.finditer(r"tools\.update_plan\(", code):
        depth, start = 0, match.end()
        for index in range(start, len(code)):
            depth += code[index] in "({["
            depth -= code[index] in ")}]"
            if depth < 0:
                literal = code[start:index]
                quoted = re.sub(r"([{,]\s*)([A-Za-z_]\w*)\s*:", r'\1"\2":', literal)
                try:
                    calls.append(decode_json(quoted))
                except (ValueError, RecursionError):
                    calls.append({"raw": literal})
                break
    return calls


def harvest_rollout(data, prompts=None, matcher=None, *, texts=None):
    events, files, worklist, spawns = [], [], [], []
    final, injected, context, usage, compacted, listed = "", [], {}, None, [], None
    meta = session_meta(data)
    models, efforts = set(), set()
    cwd = Path(meta.get("cwd") or ".")
    names, inputs, plan_calls, spawn_by_call = {}, {}, [], {}
    fallback_shell_calls = set()
    visible_results = {
        payload.get("call_id") for record in records(data) if record.get("type") == "response_item"
        and (payload := record.get("payload") or {}).get("type") in ("custom_tool_call_output", "function_call_output")
    } if matcher else set()
    turn, upcoming, started = 0, list(enumerate(prompts or [])), -1
    window_tokens = None

    def add(event):
        event["seq"] = len(events)
        if prompts is not None:
            event["turn"] = turn
        events.append(event)
        return event["seq"]

    for record in records(data):
        kind, payload = record.get("type"), record.get("payload") or {}
        if kind == "turn_context":
            context = context or payload
            if model := payload.get("model"):
                models.add(model)
            if effort := payload.get("effort") or payload.get("reasoning_effort"):
                efforts.add(effort)
        if kind == "event_msg" and payload.get("type") == "task_started":
            started += 1
        if kind == "compacted":
            kept = [text_of(item.get("content")) for item in payload.get("replacement_history") or []
                    if isinstance(item, dict) and item.get("type") == "message"]
            compacted.append({"turn": max(started, turn) if prompts is not None else None, "ordinal": record.get("ordinal"),
                              "source": "rollout", "seq": len(events), "pre_tokens": window_tokens, "post_tokens": None,
                              "kept_skill_bodies": sum(bool(SKILL_INJECTION.match(text)) for text in kept)})
        if kind == "event_msg" and payload.get("type") == "token_count":
            usage = (payload.get("info") or {}).get("total_token_usage") or usage
            window_tokens = ((payload.get("info") or {}).get("last_token_usage") or {}).get("input_tokens") or window_tokens
            if compacted and compacted[-1]["post_tokens"] is None and window_tokens != compacted[-1]["pre_tokens"]:
                compacted[-1]["post_tokens"] = window_tokens
        if kind == "response_item":
            ptype = payload.get("type")
            if ptype == "message":
                text = text_of(payload.get("content"))
                hit = SKILL_INJECTION.match(text)
                if payload.get("role") == "developer" and listed is None and AVAILABLE_SKILLS in text:
                    listed = live.listed_skills(LISTING_END.split(text.split(AVAILABLE_SKILLS, 1)[1], 1)[0])
                if payload.get("role") == "user" and hit and not any(text.strip() == p.strip() for p in prompts or []):
                    skill, path = hit.groups()
                    injected.append({"name": skill, "path": path, "turn": turn if prompts is not None else None})
                    if prompts and Path(path).parent.name == skill and text.endswith("</skill>"):
                        if injection := injected_principles(texts, path, text[hit.end():-len("</skill>")]):
                            add(injection)
                if payload.get("role") == "user" and upcoming and text.strip() == upcoming[0][1].strip():
                    turn = upcoming.pop(0)[0]
                    add({"kind": "user", "text": text})
                if payload.get("role") == "assistant" and text.strip():
                    seq = add({"kind": "text", "text": text})
                    final = text
                    items = text_worklist(text)
                    if items:
                        worklist.append({"seq": seq, "carrier": "text", "items": items})
            elif ptype in ("custom_tool_call", "function_call"):
                name = payload.get("name")
                names[payload.get("call_id")] = name
                tool_input = {"code": payload.get("input")} if ptype == "custom_tool_call" else parse_arguments(payload.get("arguments"))
                inputs[payload.get("call_id")] = tool_input
                seq = add({"kind": "tool_call", "name": name, "input": tool_input, "id": payload.get("call_id")})
                if matcher and ptype == "function_call" and name in SHELL_TOOLS and payload.get("call_id") not in visible_results:
                    fallback_shell_calls.add(payload.get("call_id"))
                if name == "update_plan":
                    worklist.append({"seq": seq, "carrier": name, "items": plan_items(tool_input)})
                if name == "exec":
                    for call in js_update_plan_calls(tool_input.get("code") or ""):
                        worklist.append({"seq": seq, "carrier": "update_plan (inside exec)", "items": plan_items(call)})
                        plan_calls.append(seq)
                if name == "spawn_agent":
                    briefs = (tool_input.get("message"), tool_input.get("prompt"), text_of(tool_input.get("items")))
                    message = next((brief for brief in briefs if brief and isinstance(brief, str)), "")
                    persona, persona_source = tool_input.get("agent_type"), None
                    if persona in (None, "default"):
                        proven = live.briefed_persona(message)
                        hit = None if proven else PERSONA_LINE.search(message or "")
                        persona = proven or (hit.group(1) if hit else persona)
                        persona_source = "brief persona line" if hit else None
                    encrypted = (message or "").startswith("gAAAA")
                    spawn_by_call[payload.get("call_id")] = len(spawns)
                    spawns.append({"seq": seq, "turn": events[seq].get("turn"), "tool": name, "persona": persona,
                                   **({"x_persona_source": persona_source} if persona_source else {}), "model": tool_input.get("model"),
                                   "effort": tool_input.get("reasoning_effort"), "fork_turns": tool_input.get("fork_turns"),
                                   "prompt_head": None if encrypted else live.brief_head(message or ""),
                                   **role_line_fields(None if encrypted else message), "x_prompt_encrypted": encrypted,
                                   "x_namespace": payload.get("namespace"), "x_agent_type": tool_input.get("agent_type"),
                                   "x_output": None,
                                   "x_arguments_read": argument_object(payload.get("arguments")) is not None,
                                   **({"x_fork_context": tool_input["fork_context"]} if "fork_context" in tool_input else {})})
            elif ptype in ("custom_tool_call_output", "function_call_output"):
                output = payload.get("output")
                body = text_of(output) if isinstance(output, list) else (output if isinstance(output, str) else json.dumps(output))
                ok = not re.search(r"^(Script failed|Error|error:)", body or "", re.M)
                name = names.get(payload.get("call_id"))
                add({"kind": "tool_result", "name": name, "ok": ok, "output_head": (body or "")[:400],
                     **shell_output_fields(name, inputs.get(payload.get("call_id")), body or "", texts=texts),
                     **(matcher.fields(output if isinstance(output, str) else json.dumps(output), name) if matcher else {}),
                     "id": payload.get("call_id")})
                if payload.get("call_id") in spawn_by_call:
                    spawns[spawn_by_call[payload["call_id"]]]["x_output"] = body if isinstance(output, (str, list)) else None
        if kind == "event_msg" and payload.get("type") == "item_completed":
            item = payload.get("item") or {}
            itype = item.get("type")
            if itype == "CommandExecution":
                # Matching both records for a direct call could consume two receipts for the same printed text.
                script = shell_script(item.get("command"))
                item_cwd = Path(str(item.get("cwd", cwd)).removeprefix("file://"))
                call_id = item.get("id")
                add({"kind": "tool_call", "name": "exec_command", "input": {"cmd": script, "cwd": str(item_cwd)}, "id": call_id})
                output = str(item.get("stdout") or item.get("aggregated_output") or "")
                add({"kind": "tool_result", "name": "exec_command", "ok": item.get("exit_code") in (0, None) and item.get("status") == "completed",
                     "output_head": output[:400], **shell_output_fields("exec_command", {"cmd": script}, output, internal=True, texts=texts),
                     **(matcher.fields(output, "exec_command") if call_id in fallback_shell_calls else {}), "id": call_id})
                fallback_shell_calls.discard(call_id)
                read = [p.get("path") or p.get("name") for p in item.get("parsed_cmd") or [] if p.get("type") == "read"]
                files += [str((item_cwd / r).resolve()) for r in read if r] + paths_read(script, item_cwd)
            elif itype == "SubAgentActivity" and item.get("kind") == "started" and item.get("id") in spawn_by_call:
                spawns[spawn_by_call[item["id"]]]["x_thread_id"] = item.get("agent_thread_id")
                add({"kind": "tool_call", "name": itype, "input": {k: v for k, v in item.items() if k not in ("type", "id")}})
            elif itype not in ("UserMessage", "AgentMessage", "Reasoning", "CollabAgentToolCall", None):
                add({"kind": "tool_call", "name": itype, "input": {k: v for k, v in item.items() if k not in ("type", "id", "stdout", "aggregated_output")}})
    files += [e["input"]["path"] for e in events
              if e["kind"] == "tool_call" and e["name"] in ("view_image", "read_file") and e["input"].get("path")]
    return {"meta": meta, "context": context, "observed": {"models": sorted(models), "efforts": sorted(efforts)},
            "events": events, "files_read": list(dict.fromkeys(files)),
            "worklist": stamp_turns(worklist, events), "plan_calls": plan_calls, "spawns": spawns, "final_reply": final,
            "injected": injected, "usage": usage, "compactions": compacted, "listed": listed}


def stamp_turns(snapshots, events):
    for snapshot in snapshots:
        seq = snapshot.get("seq")
        if seq is not None and "turn" in events[seq]:
            snapshot["turn"] = events[seq]["turn"]
    return snapshots


def confirmed_opening(events, calls, records, index, items):
    """Place a native opening only between two uniquely matched commands in the same turn."""
    if not calls or not items or not items[0]["text"] or not 0 < index < len(records) - 1:
        return False
    anchors = []
    for record, kind in ((records[index - 1], "item.completed"), (records[index + 1], "item.started")):
        item = record.get("item") or {}
        if record.get("type") != kind or item.get("type") != "command_execution" or not isinstance(item.get("command"), str):
            return False
        try:
            script = shell_script(shlex.split(item["command"]))
        except ValueError:
            return False
        hits = [e["seq"] for e in events if e["kind"] == "tool_call" and e["name"] == "exec_command"
                and e["input"].get("cmd") == script]
        if len(hits) != 1:
            return False
        anchors.append(hits[0])
    if [seq for seq in calls if anchors[0] < seq < anchors[1]] != [calls[0]]:
        return False
    call = next(e for e in events if e["seq"] == calls[0])
    code = call["input"]["code"]
    if not call.get("id") or code.count("update_plan") != 1 or items[0]["text"] not in code:
        return False
    if any(e["kind"] == "tool_call" and e["name"] != "exec" and anchors[0] < e["seq"] < anchors[1] for e in events):
        return False
    return any(e["kind"] == "tool_result" and e.get("id") == call["id"] and e.get("ok") is True
               and e["seq"] > call["seq"] for e in events)


def merge_stream_plans(lead, streams):
    """Keep runtime snapshots in their own turn. A terminal echo is not a new plan call."""
    replaced, kept = set(), []
    for turn, data in enumerate(streams):
        events = [e for e in lead["events"] if e.get("turn") == turn]
        calls = [seq for seq in lead["plan_calls"] if lead["events"][seq].get("turn") == turn]
        rows = list(records(data))
        last = None
        count = 0
        for index, record in enumerate(rows):
            item = record.get("item") or {}
            kind = record.get("type")
            if kind not in ("item.started", "item.updated", "item.completed") or item.get("type") != "todo_list":
                continue
            if kind == "item.completed" and item == last:
                continue
            last = item
            items = [{"text": s.get("text", ""), "state": "completed" if s.get("completed") else "pending"}
                     for s in item.get("items") or []]
            carrier = "update_plan (inside exec; items from exec --json todo_list)"
            if count == 0 and kind == "item.started" and confirmed_opening(events, calls, rows, index, items):
                carrier = CONFIRMED_PLAN
            seq = calls[min(count, len(calls) - 1)] if calls else None
            replaced.add(turn)
            kept.append({"seq": seq, "turn": turn, "carrier": carrier, "items": items})
            count += 1
    kept.extend(s for s in lead["worklist"] if s["carrier"] != "update_plan (inside exec)" or s.get("turn") not in replaced)
    lead["worklist"] = sorted(kept, key=lambda e: (e.get("turn", -1), e["seq"] is None, e["seq"] or 0))


def entry_state(run, lead):
    skill = run.case.get("entry")
    if not skill or not (run.project / SKILLS_DIR / skill / "SKILL.md").is_file():
        return "not-registered" if skill else "not-observed"
    if any(hit["name"] == skill for hit in lead["injected"]):
        return "injected"
    if any(path.endswith(f"{skill}/SKILL.md") for path in lead["files_read"]):
        return "read"
    return "not-observed"


def turn_entries(run, lead):
    found = []
    for index, text in enumerate(run.case["turns"][:len(run.turns)]):
        skill, _ = live.split_entry(run.case, text, index)
        if not skill:
            continue
        if not (run.project / SKILLS_DIR / skill / "SKILL.md").is_file():
            state = "not-registered"
        elif any(hit["name"] == skill and hit.get("turn") == index for hit in lead["injected"]):
            state = "injected"
        else:
            state = "not-observed"
        found.append({"turn": index, "skill": skill, "entry": state})
    return found


def copy_into(rollouts, destination):
    copied = []
    for source, data in rollouts.items():
        target = destination / source.name
        write_file(target, data)
        copied.append(str(target))
    return copied


def harvest(run):
    store = run.root / "codex-home" / "sessions"
    streams = live.read_streams(run.turns)
    threads = {t["session_id"] for t in run.turns if t.get("session_id")}
    leads, children = find_rollouts(store, threads)
    authorization = getattr(run, "_relay_authorization", None)
    if authorization is not None:
        thread = run.turns[-1].get("session_id") if run.turns else None
        authorization._relay_capture = (
            thread, relay_review_inputs(leads, children, thread, run.project),
            relay_lead_evidence(leads, thread, run.project),
        )
    prompts = [t["argv"][-1] for t in run.turns if t.get("argv")]
    receipts = plan_receipts.collect_run(run.root)
    lead = harvest_rollout(next(iter(leads.values())), prompts, plan_receipts.matcher(receipts), texts=getattr(run, "skill_texts", None)) if leads else {
        "meta": {}, "context": {}, "events": [], "files_read": [], "worklist": [], "plan_calls": [], "spawns": [],
        "final_reply": "", "injected": [], "usage": None, "compactions": [], "listed": None}
    merge_stream_plans(lead, (streams.get(t.get("stream"), b"") for t in run.turns))
    launch = json.loads((run.root / "launch.json").read_text())
    context = lead["context"]
    rollouts = copy_into({**leads, **children}, run.root / "transcripts" / "rollouts")
    last = run.turns[-1] if run.turns else {}
    trace = {
        "harness": "codex",
        "cli_version": lead["meta"].get("cli_version") or launch.get("version"),
        "model": context.get("model"),
        "effort": context.get("effort") or context.get("reasoning_effort"),
        "argv": run.turns[0]["argv"] if run.turns else [],
        "cwd": str(run.project),
        "exit_code": last.get("exit_code"),
        "duration_s": round(sum(t.get("duration_s", 0) for t in run.turns), 1),
        "entry": entry_state(run, lead),
        "events": lead["events"],
        "files_read": lead["files_read"],
        "worklist": lead["worklist"],
        "spawns": lead["spawns"],
        "final_reply": lead["final_reply"],
        "transcript_paths": [*rollouts, *streams],
        "x_binary": {"path": launch["path"], "source": launch["source"], "version": launch["version"], "rejected": launch["rejected"]},
        "x_turns": [{k: t.get(k) for k in ("index", "session_id", "argv", "exit_code", "timed_out", "duration_s")} for t in run.turns],
        "x_entry_injections": lead["injected"],
        "x_turn_entries": turn_entries(run, lead),
        "x_todo_tools": "off" if run.case.get("env", {}).get("todo_tools") is False else "on",
        "x_token_usage": lead["usage"],
        "x_compactions": lead["compactions"],
        "x_listed_skills": lead["listed"],
        "x_subagents": [], "x_child_edits_by": {},
        **plan_receipts.trace_fields(receipts),
    }
    for path, data in children.items():
        child = harvest_rollout(data)
        if thread := child["meta"].get("id"):
            trace["x_child_edits_by"][thread] = sorted({
                changed for event in child["events"] if event.get("name") == "FileChange"
                and event["input"].get("status") == "completed" for changed in event["input"].get("changes") or {}
            })
        first = next((e["text"] for e in child["events"] if e["kind"] == "text"), "")
        line = REPLY_PERSONA_LINE.search(first)
        trace["x_subagents"].append({
            "thread_id": child["meta"].get("id"), "parent_thread_id": child["meta"].get("parent_thread_id"),
            "observed": child["observed"],
            "agent_role": child["meta"].get("agent_role") or child["meta"].get("agent_type"),
            "model": child["context"].get("model"), "effort": child["context"].get("effort") or child["context"].get("reasoning_effort"),
            "persona_line": line.group(0) if line else None, "first_reply": first[:200] or None,
            "files_read": child["files_read"], "worklist": child["worklist"], "spawns": child["spawns"],
            "event_count": len(child["events"]), "final_reply": child["final_reply"], "rollout": str(path),
        })
    by_thread = {c["thread_id"]: c for c in trace["x_subagents"]}
    for spawn in trace["spawns"]:
        child = by_thread.get(spawn.get("x_thread_id")) if spawn.get("x_thread_id") else None
        if child:
            spawn["observed"] = child["observed"]
        spawn["x_child_first_reply"] = child["first_reply"] if child else None
        persona_line = child["persona_line"].split(": ", 1)[1] if child and child["persona_line"] else None
        spawn["x_persona_line"] = persona_line
        if persona_line and (spawn["persona"] in (None, "default") or spawn.get("x_persona_source") == "brief persona line"):
            spawn["persona"] = persona_line
            spawn["x_persona_source"] = "child first reply"
        if spawn["persona"] == "default":
            spawn["x_agent_role"], spawn["persona"] = "default", None
    return trace
