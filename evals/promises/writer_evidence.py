"""Link changed source to successful writer operations and prior playbook reads."""
import hashlib
import json
import re
import shlex
from collections import defaultdict
from pathlib import Path

import oracles


def read_paths(call, root):
    name, args = call.get("name"), call.get("input") or {}
    if name in oracles.READ_TOOLS and name not in oracles.SKILL_LOAD_TOOLS:
        for key in oracles.READ_TOOLS[name]:
            if isinstance(args.get(key), str):
                yield root / args[key]
                return
    if name not in oracles.SHELL_TOOLS:
        return
    command = args.get(oracles.SHELL_TOOLS[name]) or ""
    cwd = root / (args.get("cwd") or args.get("workdir") or ".")
    try:
        words = shlex.split(command)
        if len(words) == 3 and Path(words[0]).name in ("bash", "sh", "zsh") and words[1] in ("-lc", "-c"):
            command = words[2]
        paths = []
        for line in re.split(r"&&|;|\n", command):
            words = shlex.split(line)
            if not words:
                continue
            if any(re.search(r"[|<>$&*?()]", w) for w in words):
                return
            if words[0] == "cd" and len(words) == 2:
                cwd = cwd / words[1]
            elif words[0] == "cat":
                paths.extend(cwd / word for word in words[1:] if not word.startswith("-"))
            else:
                return
        yield from paths
    except ValueError:
        return


BOOKS = oracles.ROOT / "skills/poteto-mode/playbooks"


def playbook_reads(view, skills, root):
    known = set(oracles.all_playbooks(oracles.ROOT / "skills"))
    for call in view.tool_calls:
        result = view.results_for(call) or {}
        if result.get("ok") is False or call.get("name") not in oracles.READ_TOOLS.keys() | oracles.SHELL_TOOLS.keys():
            continue
        paths = [p for p in read_paths(call, root)
                 if p.parent == skills / "poteto-mode/playbooks" and p.suffix == ".md" and p.stem in known]
        if not paths and "playbooks/" in str(call.get("input")):
            yield call["seq"], None, False
        for path in paths:
            # A multi-file cat can show only the first file in the captured output.
            prefix = (BOOKS / path.name).read_text()[:100]
            visible = re.sub(r"(?m)^\s*\d+[→\t]", "", result.get("output_head") or "")
            confirmed = result.get("ok") is True and " ".join(prefix.split()) in " ".join(visible.split())
            yield result.get("seq", call["seq"]), path.stem, confirmed


def patch(text, diff):
    """Require the exact context at the original offsets. Never run a trace as a command."""
    lines = text.splitlines(keepends=True)
    output, cursor = [], 0
    for hunk in re.split(r"(?m)(?=^@@ )", diff):
        if not hunk:
            continue
        header, *body = hunk.splitlines(keepends=True)
        match = re.match(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", header)
        if not match or any(line[0] not in " +-" for line in body):
            raise ValueError("unsupported diff")
        start, old, target, new = (int(n or 1) for n in match.groups())
        offset = start - bool(old)
        removed = [line[1:] for line in body if line[0] != "+"]
        added = [line[1:] for line in body if line[0] != "-"]
        if offset < cursor or len(removed) != old or len(added) != new or lines[offset:offset + old] != removed:
            raise ValueError("diff does not match source")
        output.extend(lines[cursor:offset])
        if len(output) != target - bool(new):
            raise ValueError("inconsistent diff offsets")
        output.extend(added)
        cursor = offset + old
    return "".join(output + lines[cursor:])


def apply_edit(previous, change):
    kind = change.get("type")
    if kind == "update" and previous is not None and not change.get("move_path"):
        return patch(previous, change["unified_diff"])
    if kind == "add" and previous is None:
        return change["content"]
    if kind == "delete" and previous is not None and change.get("content") == previous:
        return None
    if kind == "Write":
        return change["content"]
    if kind == "Edit" and previous is not None:
        old = change["old_string"]
        if old and (previous.count(old) == 1 or change.get("replace_all") is True and old in previous):
            return previous.replace(old, change["new_string"])
    raise ValueError("edit cannot be replayed")


def operations(view):
    for call in view.tool_calls:
        args = call.get("input") or {}
        if call.get("name") == "FileChange" and args.get("status") == "completed":
            for path, change in (args.get("changes") or {}).items():
                yield call["seq"], path, change
        elif call.get("name") in ("Edit", "Write") and (view.results_for(call) or {}).get("ok") is True:
            yield call["seq"], args["file_path"], {**args, "type": call["name"]}


def attribute(before, after, sessions, skills):
    changed = sorted(path for path in before.keys() | after.keys() if before.get(path) != after.get(path))
    edits, reads = defaultdict(list), {}
    for writer, session in sessions.items():
        if type(session.get("exit_code")) is not int or session["exit_code"] != 0 or session.get("timed_out"):
            return {"status": "incomplete", "playbook": None, "files": {}}
        seqs = [e["seq"] for e in session["events"]]
        if any(type(s) is not int for s in seqs) or seqs != sorted(set(seqs)):
            raise ValueError("unordered or repeated event index")
        root = Path(session["cwd"])
        if not root.is_absolute() or not skills.is_absolute():
            raise ValueError("expected absolute trace roots")
        view = oracles.View(session, {}, None)
        reads[writer] = list(playbook_reads(view, skills, root))
        for seq, path, change in operations(view):
            target = root / path
            if target.is_relative_to(root):
                edits[target.relative_to(root).as_posix()].append((writer, seq, change))
        for child, paths in (session.get("x_child_edits_by") or {}).items():
            if child not in sessions:
                for path in paths:
                    if (root / path).is_relative_to(root):
                        edits[(root / path).relative_to(root).as_posix()].append((child, None, None))
    records = {}
    for path in changed:
        history = edits[path]
        writers = sorted({item[0] for item in history})
        row = records[path] = {"writers": writers, "status": "unknown"}
        if len(writers) > 1:
            row["status"] = "mixed"
            continue
        if not history or history[0][1] is None:
            row["reason"] = "missing_writer_events" if history else "no_edit_events"
            continue
        writer, first, _ = history[0]
        prior = sorted({book for seq, book, ok in reads[writer] if ok and seq < first})
        uncertain = {book for seq, book, _ in reads[writer] if seq < history[-1][1]} - set(prior)
        row["prior_reads"] = prior
        text = before.get(path)
        try:
            for _, _, change in history:
                text = apply_edit(text, change)
        except (ValueError, TypeError, KeyError, AttributeError):
            row["reason"] = "unreplayable_edit"
            continue
        if text != after.get(path):
            row["reason"] = "replay_mismatch"
            continue
        row["replayed"] = True
        parent = sessions[writer].get("parent")
        if parent in sessions and parent != writer:
            launches = [s["seq"] for s in sessions[parent].get("spawns", []) if s.get("x_thread_id") == writer]
            if len(launches) == 1:
                row["parent_reads"] = [{"playbook": book, "prefix_matched": matched}
                                       for seq, book, matched in reads[parent] if book and seq < launches[0]]
        if uncertain:
            row.update(status="mixed" if prior else "unknown", reason="unconfirmed_or_late_read")
        elif len(prior) == 1:
            book = BOOKS / (prior[0] + ".md")
            row.update(status="observed", playbook=prior[0], prefix_sha256=hashlib.sha256(book.read_text()[:100].encode()).hexdigest())
        elif prior:
            row["status"] = "mixed"
        else:
            row["reason"] = "no_prior_read"
    books = {r.get("playbook") for r in records.values()}
    status = "unknown"
    if not changed:
        status = "unchanged"
    elif any(r["status"] == "mixed" for r in records.values()) or len(books - {None}) > 1:
        status = "mixed"
    elif None not in books:
        status = "observed"
    return {"status": status, "playbook": next(iter(books)) if status == "observed" else None,
            "files": records, "reads": {w: items for w, items in reads.items() if items}}


def codex_sessions(folder):
    from harnesses import codex
    sessions = {}
    for path in sorted(folder.glob("rollout-*.jsonl")):
        if not path.is_file() or path.is_symlink():
            raise ValueError("invalid rollout file")
        data = path.read_bytes()
        terminal = None
        for line in data.splitlines():
            row = json.loads(line)
            if row.get("type") == "event_msg":
                kind = row["payload"].get("type")
                if kind in ("task_started", "task_complete", "turn_aborted", "error"):
                    terminal = kind
        trace = codex.harvest_rollout(data)
        thread = trace["meta"].get("id")
        if not thread or thread in sessions:
            raise ValueError("missing or duplicate session id")
        sessions[thread] = {"cwd": trace["meta"]["cwd"], "events": trace["events"],
                            "exit_code": 0 if terminal == "task_complete" else None,
                            "parent": trace["meta"].get("parent_thread_id"), "spawns": trace["spawns"]}
    return sessions
