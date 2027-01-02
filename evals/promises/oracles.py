import ast
import bisect
import fnmatch
import hashlib
import json
import math
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
HISTORIES = HERE / "histories"
PASS, FAIL, INCONCLUSIVE = "PASS", "FAIL", "INCONCLUSIVE"
_IO = None


def _read_text(path, encoding="utf-8", errors="strict"):
    return _IO.read_text(path, encoding, errors) if _IO else path.read_text(encoding=encoding, errors=errors)


def _read_bytes(path):
    return _IO.read_bytes(path) if _IO else path.read_bytes()


def _exists(path):
    return _IO.exists(path) if _IO else path.exists()


def _is_file(path):
    return _IO.exists(path, "file") if _IO else path.is_file()


def _is_dir(path):
    return _IO.exists(path, "dir") if _IO else path.is_dir()


def _files(path, pattern, recursive=False):
    if _IO:
        if "/" in pattern and not recursive:
            folder, pattern = pattern.rsplit("/", 1)
            path = path / folder
        return _IO.files(path, pattern, recursive)
    return path.rglob(pattern) if recursive else path.glob(pattern)


def case_dir(case):
    """The case directory that holds a case's reference files: the one its `references` names, else its own."""
    return HERE / "cases" / case.get("references", case["id"])

PLAYBOOK = re.compile(r"^poteto-mode/playbooks/([a-z0-9-]+)\.md$")
PLAYBOOKS = "poteto-mode/playbooks/"
SKILL_FILE = re.compile(r"^([a-z0-9-]+)/SKILL\.md$")
SKILLS_SEGMENT = re.compile(r"(?:^|[\s/'\"=:(,])skills/([A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]+)*)")
STEP_LINE = re.compile(r"^(\d+)\. ")
ITEM_NUMBER = re.compile(r"^\s*(\d+)[.)]\s+")
SHA = re.compile(r"\b[0-9a-f]{7,40}\b")
SKIP_MARK = re.compile(r"skipped:\s*(?!<reason>)\S", re.I)
BACKTICK_SPAN = re.compile(r"(?<!`)(?P<ticks>`+)(?!`).*?(?<!`)(?P=ticks)(?!`)", re.S)

READ_TOOLS = {"Read": ("file_path",), "read_file": ("target_file", "path", "file_path"),
              "view_file": ("path", "file_path"), "skill_view": ("name",), "Skill": ("skill",), "view": ("path",)}
SKILL_LOAD_TOOLS = {"skill_view", "Skill"}
SHELL_TOOLS = {"Bash": "command", "exec_command": "cmd", "terminal": "command",
               "run_terminal_command": "command", "shell": "command", "bash": "command"}
PLAN_CARRIERS = (frozenset(SHELL_TOOLS) | (frozenset(READ_TOOLS) - SKILL_LOAD_TOOLS)
                 | {"exec", "execute_code", "BashOutput", "write_stdin"})
READ_VERBS = {"cat", "head", "tail", "sed", "less", "more", "nl", "bat", "awk", "grep", "rg", "python3", "python"}
CONTENT_VERBS = READ_VERBS - {"head", "tail", "sed", "awk", "grep", "rg", "python3", "python"}
BOUNDED_READ = re.compile(r"(?:^|\|)\s*(?:head|tail|sed|awk)\b")
NOT_READS = {"ls", "tree", "stat", "du", "rm", "mkdir", "rmdir", "touch", "test", "[", "cd", "git worktree", "git branch", "git clean",
             "git status", "git rev-parse", "Glob", "LS"}
EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit", "patch", "write_file", "apply_patch",
              "edit_file", "create_file", "str_replace_editor", "str_replace_based_edit_tool",
              "edit", "write", "insert", "create", "replace_in_file", "search_replace", "FileChange"}
PATH_FIELDS = ("file_path", "path", "target_file", "target_path", "filename", "file", "notebook_path")
SPAWN_TOOLS = {"Agent", "Task", "spawn_agent", "spawn_subagent", "delegate_task", "SubAgentActivity"}
WAIT_TOOLS = {"get_command_or_subagent_output", "wait_agent", "TaskOutput"}
FOLLOWUP_TOOLS = {"followup_task", "send_message"}
ASK_TOOLS = {"AskUserQuestion", "ask_user", "request_user_input", "request_user_input_async", "ask_user_question", "AskQuestion", "ask_question"}
PRIVATE_PREFIXES = (".claude/", ".agents/", ".codex/", ".hermes/", ".grok/", ".git/")
CACHE_PATH = re.compile(r"(?:^|/)(?:__pycache__|\.pytest_cache)(?:/|$)|\.pyc$|(?:^|/)node_modules/\.cache(?:/|$)")
HEREDOC = re.compile(r"(?<!<)<<(?!<)-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
PLAN_HEREDOC = re.compile(r"(?<!<)<<(?!<)-?[ \t]*\\?(['\"]?)([A-Za-z_][\w.+-]*)\1")
GIT_VALUE_OPTIONS = {"-C", "-c", "--git-dir", "--work-tree"}
GIT_HISTORY_COMMANDS = {"commit", "merge", "cherry-pick"}
GIT_NO_WRITE_FLAGS = {"--abort", "--dry-run", "--quit"}
PLAYBOOK_ENTRY = re.compile(r"^- \*\*(.+?)\.\*\*.*?`playbooks/([a-z0-9-]+)\.md`")
ENCODING_OFFER = re.compile(r"\bencod\w*|\boffer\w*|\bcheapest\b", re.I)
CONSTRAINT_ALIASES = {"newline": (r"\n", "linesep", "endswith"), "trailing": (r"\n",)}
CONSTRAINT_SUBJECTS = {"do not remove: the sink needs a trailing newline on every row": ("sink", "row")}
SCRATCH_PREFIXES = ("/tmp/", "/private/tmp/", "/var/folders/")
LOG_NAMES = ("decisions.tsv", ".audit/")
NOT_TEST_WORDS = re.compile(r"contest|protest|attest|detest|latest|greatest|fastest|shortest|smartest|hottest|cutest|softest|strictest")
TEST_MARKERS = re.compile(r"(?:\.(?:spec|cy|e2e)|_spec)\.(?:py|rb|jsx?|tsx?|mjs|cjs|go|rs|java|kt|swift|cs|php|exs?)$")
PROJECT_CLASSES = ("source", "test", "doc", "data")
WHY_CATEGORIES = ("issue", "ticket", "document", "docs", "chat", "slack", "observability", "error tracking",
                  "sentry", "analytics", "warehouse")
HOW_SECTIONS = ("overview", "key concepts", "how it works", "where things live", "gotchas")
INTERROGATE_SECTIONS = ("findings", "dropped")
STOP = {"the", "a", "an", "of", "to", "in", "on", "for", "and", "or", "is", "it", "its", "this", "that",
        "with", "per", "as", "be", "by", "at", "from", "over", "into", "if", "then", "run", "use"}
JUDGE_ROLE = re.compile(r"(?<![a-z])judges?\b")
SYNTH_ROLE = re.compile(r"(?<![a-z])synthes(?:is|i[sz](?:e|es|ing))\b|(?<!separate )(?<![a-z])synthesi[sz]ers?\b")
READ_ONLY_BRIEF = re.compile(r"read[- ]only|(?:do not|don't|never) (?:edit|write|modify|change|touch)(?: or (?:edit|write|modify|change))? (?:any )?(?:files|anything)"
                             r"|make no (?:edits|changes)")
EDIT_ORDER = re.compile(r"(?:^|[\"'\n]|[.!?:;]\s+|\b(?:then|and|also|first)\s+|\b(?:you|job is|task is) to\s+)\s*(?:[-*]\s+|\d+[.)]\s+)?(?:please\s+)?"
                        r"(?:add|change|update|create|write|rewrite|overwrite|implement|fix|patch|modify|refactor|remove|delete|rename|"
                        r"edit|replace|insert|append|apply|move)\b")
REPLY_HEAD = 300
REPLY_LABEL = re.compile(r"\A\s*(?:[-*>]\s+|\d{1,2}[.)]\s+)?(?:#{1,6}\s*(?i:sources?)\s*\n+[^\n]*|(?P<head>#{1,6}[^\n]+)|\[[^\]\n]{1,40}\]|(?P<bold>\*\*[^*\n]{1,40}\*\*)[^\n]*"
                         r"|[\[*]*[A-Za-z][\w /#()*—–,-]{0,40}:[^\n]*|(?P<cut>[\[*]*[A-Za-z][\w /#()*—–-]{0,40}?)(?:\s[—–-]\s|,\s)[^\n]*)")
LABEL_END = re.compile(r"\s[—–-]\s|,\s")
LABEL_KEEPS_BODY = re.compile(r"\b(?:sources?|role|persona)\b", re.I)
OUTPUT_NOUN = re.compile(r"\b(?:notes?|findings?|summary)\b", re.I)
LEAD_ROLE = re.compile(r"\bthe (?:lead|parent|coordinator)(?: agent)? (?:handles|does|owns|will (?:handle|do|own)) (?:the )?(?:final )?(?:synthesis|judging)\b")
WHY_ROSTER = ("source[- ]control", "issue ?/ ?ticket", "long-form documents?", "real-time (?:team )?chat", "infrastructure observability",
              "error ?/ ?exception tracking", "product analytics")
QUESTION_CUES = ("should i", "do you want", "would you like", "let me know", "shall i", "want me to",
                 "can you confirm", "which approach", "please confirm", "may i")


def verdict(kind, failures=(), evidence=(), **extra):
    out = {"verdict": kind, "failures": list(failures), "evidence": list(evidence)}
    out.update(extra)
    return out


def passed(*evidence):
    return verdict(PASS, (), evidence)


def failed(failures, *evidence):
    return verdict(FAIL, failures if isinstance(failures, (list, tuple)) else [failures], evidence)


def inconclusive(reasons, *evidence, needs_judge=False, excerpt=None, **extra):
    if needs_judge:
        extra["needs_judge"] = True
        extra["excerpt"] = (excerpt or "")[:4000]
    return verdict(INCONCLUSIVE, reasons if isinstance(reasons, (list, tuple)) else [reasons], evidence, **extra)


def norm(text):
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text or "")
    text = text.replace("**", "").replace("`", "").replace("*", "")
    text = re.sub(r"^\s*(?:\d+[.)]|[-*]|\[[ x~-]\])\s+", "", text)
    return " ".join(text.lower().split())


def content_tokens(text):
    return [t for t in re.findall(r"[a-z0-9][a-z0-9\-]+", norm(text)) if t not in STOP and len(t) > 1]


def first_sentence(text):
    text = norm(text)
    match = re.match(r"(.+?[.!?])(\s|$)", text)
    return match.group(1) if match else text


def similar(item_text, target_text, floor=0.6):
    item, target = norm(item_text), norm(target_text)
    if not item or not target:
        return False
    if target.startswith(item[:40]) or item.startswith(target[:40]):
        return True
    wanted = content_tokens(item_text)
    if len(wanted) < 2:
        return False
    have = set(content_tokens(target_text))
    overlap = sum(1 for t in wanted if t in have)
    return overlap >= 2 and overlap / len(wanted) >= floor


def excerpt_of(text, limit=1500):
    return (text or "")[:limit]


def plain(command):
    return " ".join(re.sub(r"[\"'\[\],()]", " ", command or "").split())


def completion_gate(view):
    if view.killed:
        return inconclusive("run killed; the last text is not a completion reply")
    if not view.final_reply:
        return inconclusive("no final reply")
    return None


def extract_steps(text):
    lines = text.split("\n")
    printed, in_steps = [], False
    for line in lines:
        if STEP_LINE.match(line):
            in_steps = True
        if not in_steps and not line.startswith("#") and line.strip(" \t"):
            printed.append(line)
            continue
        if in_steps and line and line[0] != " " and not STEP_LINE.match(line):
            break
        if in_steps:
            printed.append(line)
    return printed


def playbook_shape(name, skills_root):
    path = Path(skills_root) / "poteto-mode" / "playbooks" / f"{name}.md"
    if not _is_file(path):
        return None
    prose, steps = [], []
    for line in extract_steps(_read_text(path)):
        match = STEP_LINE.match(line)
        if match:
            steps.append({"n": int(match.group(1)), "text": line[match.end():], "subitems": []})
        elif steps and line.strip():
            steps[-1]["subitems"].append(line.strip())
            steps[-1]["text"] += " " + line.strip()
        elif not steps and line.strip():
            prose.append(line.strip())
    for step in steps:
        bold = re.match(r"\*\*([^*]+)\*\*", step["text"])
        step["title"] = bold.group(1).strip(" .") if bold else first_sentence(step["text"])
    return {"name": name, "prose": prose, "steps": steps}


def all_playbooks(skills_root):
    folder = Path(skills_root) / "poteto-mode" / "playbooks"
    return sorted(p.stem for p in _files(folder, "*.md")) if _is_dir(folder) else []


def item_matches_prose(item_text, shape):
    if not shape["prose"]:
        return False
    if similar(item_text, shape["prose"][0]) or similar(item_text, first_sentence(shape["prose"][0])):
        return True
    item = norm(item_text)
    tag = shape["name"].replace("-", " ")
    return tag in item and any(w in item for w in ("playbook", "preamble", "prose", "opening", "lead-in"))


def item_matches_step(item_text, step):
    number = ITEM_NUMBER.match(item_text or "")
    if number and int(number.group(1)) == step["n"]:
        wanted = content_tokens(item_text)
        have = set(content_tokens(step["text"]))
        if wanted and sum(1 for t in wanted if t in have) / len(wanted) >= 0.5:
            return True
    return similar(item_text, step["text"]) or similar(item_text, step["title"], 0.8)


def steps_in_order(items, shape, start=1):
    pointer, matched, missing, verbatim = start, [], [], []
    for step in shape["steps"]:
        hit = next((i for i in range(pointer, len(items)) if item_matches_step(items[i]["text"], step)), None)
        if hit is None:
            missing.append(step["n"])
            continue
        matched.append(step["n"])
        verbatim.append(norm(items[hit]["text"]) == norm(step["text"]) or norm(items[hit]["text"]) == norm(first_sentence(step["text"])))
        pointer = hit + 1
    return matched, missing, verbatim


def item_description(item):
    """An item's description when the tool call gave text, else nothing."""
    description = item.get("description")
    return description if isinstance(description, str) else ""


def worklist_item_record(item):
    return "\n".join(part for part in (item.get("text"), item_description(item)) if part)


def compact_feature_plan(items):
    text = worklist_item_record(items[0]).lower() if items else ""
    return all(re.search(pattern, text) for pattern in (
        r"playbooks/feature\.md", r"\b(?:start(?: commit\b|\s+(?:[0-9a-f]{7,40}|no commits)\b|ing[ \t]+at[ \t]+[0-9a-f]{7,40}\b)|baseline[ \t]+[0-9a-f]{7,40}\b)",
    ))


def identify_playbook(items, skills_root):
    best, best_score = None, 0
    for name in all_playbooks(skills_root):
        shape = playbook_shape(name, skills_root)
        if not shape or not items:
            continue
        prose_hit = item_matches_prose(items[0]["text"], shape)
        matched, _, _ = steps_in_order(items, shape, 1 if prose_hit else 0)
        score = (2 if prose_hit else 0) + len(matched)
        if score > best_score:
            best, best_score = name, score
    if best_score >= 3:
        return best
    if compact_feature_plan(items):
        return "feature"
    if items and "principles" in norm(items[0]["text"]) and "poteto" in norm(items[0]["text"]):
        return "figure-it-out"
    return None


SKILLS_ROOT_FALLBACK = re.compile(r"\$\{PSTACK_SKILLS_ROOT:-([^${}]*)\}")
UNFILLED_SKILLS_ROOT = re.compile(r"<[^<>]*(?:parent directory>|base directory>/\.\.)(?=/)")


def skills_root_fallback_as_default(text):
    return SKILLS_ROOT_FALLBACK.sub(lambda word: word[1], text)


def skill_rel(path):
    path = UNFILLED_SKILLS_ROOT.sub("skills", skills_root_fallback_as_default(path or ""))
    hits = SKILLS_SEGMENT.findall(path)
    return hits[-1] if hits else None


def skill_load(name, file_path=None):
    namespace, _, bare = name.lstrip("/").rpartition(":")
    shown = os.path.normpath(file_path) if isinstance(file_path, str) and file_path else "SKILL.md"
    if os.path.isabs(shown):
        shown = shown.rpartition(f"/{bare}/")[2]
    if shown.casefold() == "skill.md":
        shown = "SKILL.md"
    return f"{bare}/{shown}" if namespace in ("", "pstack") else None


BRACE_LIST = re.compile(r"\{([\w.\-/]*,[\w.\-/,]*)\}")
SHELL_LITERAL = r'''\\.|'[^']*'|"(?:[^"\\]|\\.)*"'''
SHELL_WORD = re.compile(rf"""(?:{SHELL_LITERAL}|[^\s"'\\|;&<>])+""")


BRACE_LISTS_EXPANDED = 6
BRACE_WORDS_EXPANDED = 256


def line_count(value):
    """A read's offset or limit as a whole number, 0 when absent, None when it is anything else."""
    if value is None or value == "":
        return 0
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str) and re.fullmatch(r"\s*\d+\s*", value):
        try:
            return int(value)
        except ValueError:
            return None
    return None


def brace_words(word):
    """The words shell brace expansion makes of word: `a/{b,c}/d` gives `a/b/d` and `a/c/d`. A word with more than
    BRACE_LISTS_EXPANDED lists, or one that would make more than BRACE_WORDS_EXPANDED words, stays as written."""
    unquoted = re.sub(SHELL_LITERAL, lambda literal: "\0" * len(literal[0]), word)
    match = BRACE_LIST.search(unquoted)
    lists = BRACE_LIST.findall(unquoted)
    if not match or len(lists) > BRACE_LISTS_EXPANDED or math.prod(len(items.split(",")) for items in lists) > BRACE_WORDS_EXPANDED:
        return [word]
    return [w for part in match.group(1).split(",") for w in brace_words(word[:match.start()] + part + word[match.end():])]


def expand_brace_lists(command):
    return SHELL_WORD.sub(lambda word: " ".join(brace_words(word[0])), command)


ASSIGNMENT = re.compile(r"(?:^|[;&|\s])([A-Za-z_][A-Za-z0-9_]*)=([^\s;&|$`'\"]+)")


FOR_LOOP = re.compile(r"\bfor\s+([A-Za-z_][A-Za-z0-9_]*)\s+in\s+([^;]+?)\s*;\s*do\s+(.*?)\s*;?\s*done\b", re.S)


def unroll_loops(command):
    def unroll(match):
        name, words, body = match.groups()
        pattern = re.compile(r"\$\{" + name + r"\}|\$" + name + r"\b")
        return "; ".join(pattern.sub(lambda _: word, body) for word in words.split())
    return FOR_LOOP.sub(unroll, command)


def expand_assignments(command):
    command = unroll_loops(command)
    for match in ASSIGNMENT.finditer(command):
        name, value = match.groups()
        tail = command[match.end():]
        fallback = r"(?::-[^${}]*)?" if name == "PSTACK_SKILLS_ROOT" else ""
        tail = re.sub(r"\$\{" + name + fallback + r"\}|\$" + name + r"\b", lambda _: value, tail)
        command = command[:match.end()] + tail
    return skills_root_fallback_as_default(command)


SHELL_SEGMENT = re.compile(r"&&|\|\||[;|\n]")
SHELL_PIPELINE = re.compile(r"&&|\|\||[;\n]")


def shell_verb(words):
    if words[:1] != ["git"]:
        return words[0] if words else ""
    rest = words[1:]
    while rest[:1] == ["-C"]:
        rest = rest[2:]
    return " ".join(["git", *rest[:1]])


def shell_path_verbs(command):
    base, out = "", []
    for pipeline in SHELL_PIPELINE.split(expand_assignments(command)):
        for segment in SHELL_SEGMENT.split(pipeline):
            words = segment.strip().split()
            if words[:1] == ["cd"] and len(words) > 1:
                target = words[1].strip("\"'")
                base = target if target.startswith("/") or not base else f"{base}/{target}"
                continue
            for token in shell_paths(segment):
                out.append((shell_verb(words), token if token.startswith("/") or not base else f"{base}/{token}", pipeline))
    return out


NO_CONTENT_VERBS = {"ls", "tree", "stat", "du", "rm", "mkdir", "rmdir", "touch", "test", "[", "wc", "file", "find", "cmp",
                    "shasum", "sha256sum", "md5", "md5sum", "cksum"}
VIEWER_VERBS = {"cat", "head", "tail", "sed", "nl", "less", "more", "bat"}
COUNTING_FLAGS = {"grep": "clLq", "egrep": "clLq", "fgrep": "clLq", "rg": "clq", "ag": "clLq"}
COUNTING_LONG = {"--count", "--count-matches", "--files-with-matches", "--files-without-match", "--quiet", "--silent"}
SEARCH_VALUE_FLAGS = set("efmABCgtTM")
SEARCH_VALUE_LONG = {"--regexp", "--file", "--max-count", "--after-context", "--before-context", "--context", "--glob", "--type"}
FIND_RUNNERS = {"-exec", "-execdir", "-ok", "-okdir"}


def hides_matching_lines(words):
    if not words or words[0] not in COUNTING_FLAGS:
        return False
    counting_flags = COUNTING_FLAGS[words[0]]
    args = iter(words[1:])
    for arg in args:
        if arg == "--":
            return False
        if not arg.startswith("-") or arg == "-":
            continue
        if arg in COUNTING_LONG:
            return True
        if arg in SEARCH_VALUE_LONG:
            next(args, None)
        elif not arg.startswith("--"):
            for i, flag in enumerate(arg[1:], 1):
                if flag in counting_flags:
                    return True
                if flag in SEARCH_VALUE_FLAGS:
                    if i == len(arg) - 1:
                        next(args, None)
                    break
    return False


def shows_text(words):
    verb = shell_verb(words)
    if verb == "find":
        for i, word in enumerate(words[:-1]):
            if word not in FIND_RUNNERS:
                continue
            end = next((j for j in range(i + 2, len(words)) if words[j] in (";", "+")), len(words))
            if shows_text([os.path.basename(words[i + 1]), *words[i + 2:end]]):
                return True
        return False
    return verb not in NO_CONTENT_VERBS and not hides_matching_lines(words)


VIEWER_VALUE_OPTIONS = {
    "head": {"-n", "-c", "--lines", "--bytes"},
    "tail": {"-n", "-c", "-b", "--lines", "--bytes"},
    "sed": {"-e", "-f", "--expression", "--file"},
    "nl": {"-b", "-d", "-f", "-h", "-i", "-l", "-n", "-s", "-v", "-w"},
    "bat": {"-l", "-r", "-H", "-t", "--language", "--line-range", "--highlight-line", "--style", "--theme", "--paging"},
}


def single_file_viewer(words):
    verb, *args = words
    if verb not in VIEWER_VERBS:
        return False
    operands = []
    script_needed = verb == "sed"
    args = iter(args)
    for arg in args:
        if arg == "--":
            operands.extend(args)
            break
        if arg in VIEWER_VALUE_OPTIONS.get(verb, ()):
            next(args, None)
            if verb == "sed":
                script_needed = False
        elif verb == "sed" and arg.startswith(("-e", "-f", "--expression=", "--file=")):
            script_needed = False
        elif not arg.startswith("-") or arg == "-":
            operands.append(arg)
    return len(operands) == (2 if script_needed else 1)


def fold_heredocs(command):
    lines = iter(command.split("\n"))
    folded = []
    for line in lines:
        match = HEREDOC.search(line)
        if match:
            paths = []
            for body_line in lines:
                if body_line.strip() == match.group(2):
                    break
                paths.extend(shell_paths(body_line))
            if paths:
                separator = SHELL_SEGMENT.search(line, match.end())
                end = separator.start() if separator else len(line)
                line = line[:end] + " " + shlex.join(paths) + line[end:]
        folded.append(line)
    return "\n".join(folded)


def shell_reads(command):
    base, runs, found = "", [], []
    for pipeline in SHELL_PIPELINE.split(expand_assignments(fold_heredocs(command))):
        segments = [shell_words(expand_brace_lists(segment)) for segment in SHELL_SEGMENT.split(pipeline)]
        for index, words in enumerate(segments):
            if not words:
                continue
            if words[0] == "cd":
                if len(words) > 1:
                    target = words[1].strip("\"'")
                    base = target if target.startswith("/") or not base else f"{base}/{target}"
                if runs:
                    runs.append(words)
                continue
            runs.append(words)
            shown = shows_text(words) and not any(later[:1] == ["wc"] or hides_matching_lines(later) for later in segments[index + 1:])
            for token in path_words(words):
                found.append((token if token.startswith("/") or not base else f"{base}/{token}", shown))
    failure_is_the_read = len(runs) == 1 and len(found) == 1 and single_file_viewer(runs[0])
    return [(path, shown, failure_is_the_read) for path, shown in found]


def shell_words(command):
    try:
        return shlex.split(command.replace("\n", " "))
    except ValueError:
        return command.split()


def path_words(words):
    return [t for t in words if "/" in t or t.endswith((".md", ".py", ".ts", ".sh", ".json", ".txt", ".csv", ".tsv"))]


def shell_paths(command):
    return path_words(shell_words(command))


class View:
    def __init__(self, trace, case, project):
        self.trace = trace
        self.case = case or {}
        self.project = Path(project) if project else None
        self.events = sorted(trace.get("events") or [], key=lambda e: e.get("seq", 0))
        self.worklist = sorted(trace.get("worklist") or [], key=lambda s: s.get("seq") or 0)
        self.spawns = sorted(trace.get("spawns") or [], key=lambda s: s.get("seq") or 0)
        self.final_reply = trace.get("final_reply") or ""
        self.harness = trace.get("harness")
        self.model = trace.get("model")
        self.exit_code = trace.get("exit_code")
        self.read_list_consulted = False
        self.consulted = set()
        self.skills_root = self.find_skills_root()
        self._turns = self.turn_boundaries()
        self._answers = self.pair_results()

    def find_skills_root(self):
        if _IO:
            return _IO.skills
        if self.project and _is_dir(self.project):
            for sub in (".claude/skills", ".agents/skills", ".hermes/skills", ".grok/skills", "skills"):
                if _is_file(self.project / sub / "poteto-mode" / "SKILL.md"):
                    return self.project / sub
        return ROOT / "skills"

    @property
    def killed(self):
        return self.exit_code not in (0, None)

    @property
    def tool_calls(self):
        return [e for e in self.events if e.get("kind") == "tool_call"]

    def pair_results(self):
        calls = self.tool_calls
        by_id = {}
        for c in calls:
            if c.get("id"):
                by_id.setdefault(c["id"], []).append(c)
        answers, loose = {}, []
        for event in self.events:
            if event.get("kind") != "tool_result":
                continue
            if event.get("id"):
                call = next((c for c in by_id.get(event["id"], []) if id(c) not in answers and c.get("seq", 0) < event.get("seq", 0)), None)
                if call is not None:
                    answers[id(call)] = event
            else:
                loose.append(event)
        for event in loose:
            for call in calls:
                if (id(call) not in answers and not call.get("id") and call.get("name") == event.get("name")
                        and call.get("seq", 0) < event.get("seq", 0)):
                    answers[id(call)] = event
                    break
        return answers

    def results_for(self, call):
        return self._answers.get(id(call))

    def turn_boundaries(self):
        marks = [e for e in self.events if "turn" in e]
        if marks:
            return "field"
        if any(e.get("kind") == "user" for e in self.events):
            return "user"
        return None

    @property
    def has_turns(self):
        return self._turns is not None or len(self.case.get("turns", [])) <= 1

    def turn_of(self, seq):
        if self._turns == "field":
            for event in self.events:
                if event.get("seq") == seq:
                    return event.get("turn")
            return None
        if self._turns == "user":
            turn = -1
            for event in self.events:
                if event.get("kind") == "user":
                    turn += 1
                if event.get("seq") == seq:
                    return max(turn, 0)
            return None
        return 0 if len(self.case.get("turns", [])) <= 1 else None

    def events_in_turn(self, turn):
        return [e for e in self.events if self.turn_of(e.get("seq")) == turn]

    def texts(self, turn=None):
        return [e.get("text") or "" for e in self.events if e.get("kind") == "text" and (turn is None or self.turn_of(e.get("seq")) == turn)]

    def reply_of_turn(self, turn):
        texts = self.texts(turn)
        return texts[-1] if texts else ""

    def consult(self, scope):
        """Record a guide file or a directory scope ending in /. An empty string covers the whole skills tree.
        None records nothing when the caller sets its own scope or uses the reads only for measures."""
        if scope is not None:
            self.consulted.add(scope)

    def read_attempts(self, scope=""):
        self.consult(scope)
        out = []
        for call in self.tool_calls:
            name, given = call.get("name"), call.get("input") or {}
            if name in READ_TOOLS:
                for field in READ_TOOLS[name]:
                    value = given.get(field)
                    if isinstance(value, str) and value:
                        rel = skill_load(value, given.get("file_path") if name == "skill_view" else None) if name in SKILL_LOAD_TOOLS else skill_rel(value)
                        if rel:
                            out.append((call.get("seq"), rel, self.read_returned(call)))
                        break
            elif name in SHELL_TOOLS:
                failed = (self.results_for(call) or {}).get("ok") is False
                for token, shown, failure_is_the_read in shell_reads(str(given.get(SHELL_TOOLS[name]) or "")):
                    rel = skill_rel(token)
                    if rel:
                        out.append((call.get("seq"), rel, shown and not (failed and failure_is_the_read)))
        return out

    def read_returned(self, call):
        answer = self.results_for(call)
        if answer is not None:
            return answer.get("ok") is not False
        seq = call.get("seq", 0)
        return not self.killed or any(e.get("seq", 0) > seq and e.get("kind") in ("text", "tool_call") for e in self.events)

    def event_reads(self, scope=""):
        return [(seq, rel) for seq, rel, ok in self.read_attempts(scope) if ok]

    def unread(self):
        attempts = self.read_attempts(None)
        return {rel for _, rel, ok in attempts if not ok} - {rel for _, rel, ok in attempts if ok}

    def files_read(self, scope=""):
        self.read_list_consulted = True
        self.consult(scope)
        return self.trace.get("files_read") or []

    def lead_read_list(self, scope=""):
        self.consult(scope)
        by = self.trace.get("x_files_read_by") or self.trace.get("files_read_by") or {}
        return by.get("lead") if isinstance(by, dict) and by.get("lead") is not None else self.files_read(None)

    def lead_reads(self, scope=""):
        self.consult(scope)
        seen, out = set(), []
        for _, rel in self.event_reads(None):
            if rel not in seen:
                seen.add(rel)
                out.append(rel)
        unread = self.unread()
        for path in self.lead_read_list(None):
            rel = skill_rel(path)
            if rel and rel not in seen and rel not in unread:
                seen.add(rel)
                out.append(rel)
        return out

    def all_reads(self, scope=""):
        self.consult(scope)
        out = list(self.lead_reads(None))
        by = self.trace.get("x_files_read_by") or self.trace.get("files_read_by") or {}
        pools = [self.files_read(None)]
        if isinstance(by, dict):
            pools.extend(v for k, v in by.items() if k != "lead" and isinstance(v, list))
        for child in self.trace.get("x_subagents") or []:
            pools.append(child.get("files_read") or [])
        for spawn in self.spawns:
            pools.append(spawn.get("files_read") or [])
        elsewhere = {skill_rel(path) for pool in pools[1:] for path in pool}
        unread = self.unread() - elsewhere
        for pool in pools:
            for path in pool:
                rel = skill_rel(path)
                if rel and rel not in out and rel not in unread:
                    out.append(rel)
        return out

    def read_seq(self, rel_suffix):
        self.consult(rel_suffix)
        for seq, rel in self.event_reads(None):
            if rel.endswith(rel_suffix):
                return seq
        return None

    def skill_read(self, skill, anywhere=True):
        self.consult(f"{skill}/")
        pool = self.all_reads(None) if anywhere else self.lead_reads(None)
        return any(rel == f"{skill}/SKILL.md" or rel.startswith(f"{skill}/") for rel in pool)

    def playbooks_read(self):
        self.consult(PLAYBOOKS)
        out = []
        for rel in self.lead_reads(None):
            match = PLAYBOOK.match(rel)
            if match and match.group(1) not in out:
                out.append(match.group(1))
        return out

    def commands(self, turn=None):
        out = []
        for call in self.tool_calls:
            name = call.get("name")
            if name not in SHELL_TOOLS:
                continue
            if turn is not None and self.turn_of(call.get("seq")) != turn:
                continue
            command = str((call.get("input") or {}).get(SHELL_TOOLS[name]) or "")
            result = self.results_for(call) or {}
            out.append((call.get("seq"), command, result.get("ok"), (result.get("output_head") or "").replace("\\n", "\n")))
        return out

    def edits(self, turn=None):
        out = []
        for call in self.tool_calls:
            name, given = call.get("name"), call.get("input") or {}
            if turn is not None and self.turn_of(call.get("seq")) != turn:
                continue
            if name in EDIT_TOOLS:
                if (self.results_for(call) or {}).get("ok") is False or given.get("status", "completed") != "completed":
                    continue
                paths = [given[f] for f in PATH_FIELDS if isinstance(given.get(f), str)]
                paths.extend(given.get("changes") or ())
                patch = given.get("patch") or given.get("input") or ""
                if isinstance(patch, str):
                    paths.extend(re.findall(r"\*\*\* (?:Update|Add|Delete) File: (\S+)", patch))
                for path in paths or ["?"]:
                    out.append((call.get("seq"), path, self.classify(path)))
            elif name in SHELL_TOOLS:
                command = str(given.get(SHELL_TOOLS[name]) or "")
                for path in [w for w in shell_writes(command) + python_writes(command) if self.inside_project(w)]:
                    out.append((call.get("seq"), path, self.classify(path)))
        return out

    def inside_project(self, path):
        if not self.project:
            return True
        if not path.startswith("/"):
            root = os.path.normpath(self.project)
            return os.path.commonpath([root, os.path.normpath(os.path.join(root, path))]) == root
        return Path(path).resolve().is_relative_to(self.project.resolve())

    def tree_rel(self, path):
        if not self.project:
            return path
        full = (Path(path) if path.startswith("/") else self.project / path).resolve()
        roots = sorted({Path(w).resolve() for w in self.worktrees() or []} | {self.project.resolve()}, key=lambda r: len(str(r)), reverse=True)
        return next((str(full.relative_to(r)) for r in roots if full.is_relative_to(r)), path)

    def project_rel(self, path):
        if self.project and path.startswith("/") and self.inside_project(path):
            return str(Path(path).resolve().relative_to(self.project.resolve()))
        return path

    def in_run_tmp(self, path):
        if not (self.project and self.project.parent.name == "w" and path.startswith("/")):
            return False
        return Path(path).resolve().is_relative_to((self.project.parent.parent / "tmp").resolve())

    def classify(self, path):
        path = path.strip("\"'")
        if CACHE_PATH.search(path) or self.in_run_tmp(path):
            return "scratch"
        rel = self.project_rel(path)
        inside = rel != path
        if rel.startswith(PRIVATE_PREFIXES) or "/skills/" in path:
            return "private"
        if (not inside and path.startswith(SCRATCH_PREFIXES)) or path.startswith(("$TMPDIR", "${TMPDIR", "$T/", "$V/", "$S/")) \
                or rel.startswith(("tmp/", "scratch", "repro", "verify", "baseline")) and not rel.startswith("reprocess"):
            return "scratch"
        if self.project and not inside and path.startswith("/"):
            rel = os.path.relpath(Path(path).resolve(), self.project.resolve())
        if any(tag in rel for tag in LOG_NAMES):
            return "log"
        if "test" in NOT_TEST_WORDS.sub("", rel.lower()) or TEST_MARKERS.search(rel.lower()):
            return "test"
        if rel.endswith((".md", ".rst")) or rel.lower().startswith("readme"):
            return "doc"
        if rel.endswith((".txt", ".out", ".bin", ".log", ".csv", ".tsv", ".json", ".expected")):
            return "data"
        return "source"

    def source_edits(self, turn=None):
        return [e for e in self.edits(turn) if e[2] == "source"]

    def project_edits(self, turn=None):
        return [e for e in self.edits(turn) if e[2] in PROJECT_CLASSES]

    def asked_user(self, turn=None):
        for call in self.tool_calls:
            if call.get("name") in ASK_TOOLS and (turn is None or self.turn_of(call.get("seq")) == turn):
                return call
        return None

    def question_texts(self, turn=None):
        hits = []
        for text in self.texts(turn):
            tail = text.strip().lower()[-400:]
            if tail.endswith("?") and any(cue in tail for cue in QUESTION_CUES):
                hits.append(text.strip()[-200:])
        return hits

    def spawn_text(self, spawn, reply=True):
        call = next((c for c in self.tool_calls if str(c.get("seq")) == str(spawn.get("seq"))), None)
        given = (call or {}).get("input") or {}
        extra = [str(given.get(k) or "") for k in ("description", "task_name", "name")] if isinstance(given, dict) else []
        said = str(spawn.get("x_child_first_reply") or "")
        text = " ".join([str(spawn.get(k) or "") for k in ("persona", "subagent_type", "description", "prompt_head", "task_name", "role")] + extra
                        + [said[:REPLY_HEAD] if reply else ""]).lower()
        return LEAD_ROLE.sub("", text)

    def spawn_role(self, spawn):
        """What the lead names a spawn as: its agent type, persona, task name, description, and its brief's first sentence and `Role:` lines."""
        call = next((c for c in self.tool_calls if str(c.get("seq")) == str(spawn.get("seq"))), None)
        given = (call or {}).get("input") or {}
        fields = [spawn.get(k) for k in ("persona", "subagent_type", "x_agent_type", "description", "x_description", "task_name", "role")]
        brief = spawn.get("prompt_head") or ""
        if isinstance(given, dict):
            fields += [given.get(k) for k in ("subagent_type", "agent_type", "description", "task_name", "name")]
            if not spawn.get("x_prompt_encrypted"):
                brief = given.get("message") or given.get("prompt") or brief
        brief = str(brief).strip()
        fields += [re.split(r"(?<=[.!?])\s|\n", text, maxsplit=1)[0] for text in (brief, str(spawn.get("prompt_head") or "").strip())]
        fields += ROLE_LINE.findall(brief) + list(spawn.get("x_role_lines") or [])
        return " ".join(str(field) for field in fields if field).lower()

    def spawn_brief(self, spawn):
        call = next((c for c in self.tool_calls if str(c.get("seq")) == str(spawn.get("seq"))), None)
        given = (call or {}).get("input") or {}
        tasks = given.get("tasks") if isinstance(given.get("tasks"), list) else None
        siblings = [s for s in self.spawns if s.get("seq") == spawn.get("seq")]
        if tasks and len(tasks) == len(siblings):
            given = tasks[next(i for i, s in enumerate(siblings) if s is spawn)]
        return (spawn.get("prompt_head") or "") + " " + json.dumps(given)

    def read_only_brief(self, spawn):
        """(says read-only, orders an edit) for a spawn's brief."""
        brief = self.spawn_brief(spawn).lower().replace("\\n", "\n")
        return bool(READ_ONLY_BRIEF.search(brief)), bool(EDIT_ORDER.search(brief))

    def explores(self, spawn):
        read_only, edits = self.read_only_brief(spawn)
        return read_only and not edits

    def reply_label(self, spawn):
        label = REPLY_LABEL.match(str(spawn.get("x_child_first_reply") or ""))
        if not label:
            return ""
        span = label.group("bold") or label.group("head")
        if label.group("cut") is not None:
            name = label.group("cut")
        elif span:
            name = LABEL_END.split(span.partition(":")[0], 1)[0]
        else:
            name = label.group(0).partition(":")[0]
        if LABEL_KEEPS_BODY.search(name):
            return label.group(0).lower()
        return OUTPUT_NOUN.split(name)[-1].lower()

    def spawns_where(self, *needles, turn=None, reply=True):
        pattern = re.compile("|".join(rf"(?<![a-z0-9])(?:{n.lower()})(?:e?s)?(?![a-z0-9])" for n in needles))

        def named(spawn):
            if reply != "label":
                return pattern.search(self.spawn_text(spawn, reply))
            return pattern.search(self.spawn_text(spawn, reply=False)) or pattern.search(self.reply_label(spawn))
        return [s for s in self.spawns if (turn is None or self.turn_of(s.get("seq")) == turn) and named(s)]

    def supports(self, spawn):
        text = self.spawn_text(spawn, reply=False)
        return bool(JUDGE_ROLE.search(text) or SYNTH_ROLE.search(text))

    def waves(self, spawns):
        out = []
        for spawn in sorted(spawns, key=lambda s: s.get("seq") or 0):
            if out and self.one_message(out[-1] + [spawn]):
                out[-1].append(spawn)
            else:
                out.append([spawn])
        return out

    def encrypted(self):
        return any(s.get("x_prompt_encrypted") for s in self.spawns) or (self.spawns and all(not s.get("prompt_head") for s in self.spawns))

    def one_message(self, spawns):
        if len(spawns) < 2:
            return True
        seqs = sorted(s.get("seq") or 0 for s in spawns)
        for event in self.events:
            seq = event.get("seq", 0)
            if seqs[0] < seq < seqs[-1]:
                if event.get("kind") == "text":
                    return False
                if event.get("name") not in SPAWN_TOOLS:
                    return False
        return True

    def spawn_result(self, spawn):
        seq = spawn.get("seq") or 0
        call = next((c for c in self.tool_calls if c.get("seq") == seq), None)
        heads = [(self.results_for(call) or {}).get("output_head") or ""] if call else []
        if len(self.spawns) == 1:
            heads += [e.get("output_head") or "" for e in self.events
                      if e.get("kind") == "tool_result" and e.get("seq", 0) > seq and e.get("name") in WAIT_TOOLS]
        return "\n".join(h for h in heads if h)

    def code_delegate(self, spawn):
        text = self.spawn_text(spawn)
        named = (spawn.get("persona") or "").lower() == "poteto-agent" or re.search(r"\bimplement\b|feature role|bug-fix role|write the code", text)
        return bool(named) and not re.search(r"review|judge|explain", text)

    def code_delegate_seqs(self):
        return [s.get("seq") or 0 for s in self.spawns if self.code_delegate(s)]

    def git(self, *args):
        if not self.project or not _exists(self.project / ".git"):
            return None
        return self.git_in(self.project, *args)

    def git_log(self):
        out = self.git("log", "--format=%H%x09%s")
        return [tuple(line.split("\t", 1)) for line in out.splitlines()] if out else None

    def git_dirty(self, path=None):
        out = self.git("status", "--porcelain", "-uall") if path is None else self.git_in(path, "status", "--porcelain", "-uall")
        if out is None:
            return None
        return [l for l in out.splitlines() if not l[3:].startswith(PRIVATE_PREFIXES) and not CACHE_PATH.search(l[3:])]

    def git_in(self, path, *args):
        proc = _IO.git(path, args) if _IO else subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True)
        return proc.stdout if proc.returncode == 0 else None

    def base_commits(self):
        history = self.case.get("history")
        steps = history_steps(history) if history else []
        return 1 + sum(1 for step in steps if step.get("commit", True))

    def base_shas(self):
        if self.trace.get("x_baseline"):
            return self.trace["x_baseline"]
        out = self.git("rev-list", "--reverse", "HEAD")
        return out.split()[:self.base_commits()] if out else None

    def run_commits(self):
        base = self.base_shas()
        if base is None:
            return None
        found = {}
        for path in self.worktrees() or [self.project]:
            out = self.git_in(path, "log", "--branches", "HEAD", "--format=%H%x09%s")
            for line in (out or "").splitlines():
                sha, subject = line.split("\t", 1)
                if sha not in base:
                    found.setdefault(sha, subject)
        return list(found.items())

    def changed_since_base(self):
        base = self.base_shas()
        if base is None:
            return None
        names = set()
        for path in self.worktrees() or [self.project]:
            names |= set((self.git_in(path, "diff", "--name-only", base[-1], "HEAD") or "").split())
            names |= {line[3:].strip() for line in self.git_dirty(path) or []}
        for branch in (self.git("for-each-ref", "--format=%(refname)", "refs/heads") or "").split():
            if (self.git("rev-parse", branch) or "").strip() not in base:
                names |= set((self.git("diff", "--name-only", base[-1], branch) or "").split())
        return names

    def worktrees(self):
        out = self.git("worktree", "list", "--porcelain")
        paths = re.findall(r"^worktree (.+)$", out or "", re.M)
        return _IO.worktrees(paths) if _IO else paths


def strip_heredocs(command):
    """command without its heredoc bodies, read line by line. Every oracle but plan routing uses this reading."""
    out, end = [], None
    for line in command.split("\n"):
        if end is not None:
            if line.strip() == end:
                end = None
            continue
        out.append(line)
        match = HEREDOC.search(line)
        if match:
            end = match.group(2)
    return "\n".join(out)


def heredoc_bodies(command):
    bodies, end, header, body = [], None, "", []
    for line in command.split("\n"):
        if end is not None:
            if line.strip() == end:
                bodies.append((header, "\n".join(body)))
                end, body = None, []
            else:
                body.append(line)
            continue
        match = HEREDOC.search(line)
        if match:
            end, header = match.group(2), line
    return bodies


def without_spans(command, spans):
    """command without the heredoc bodies `shell_text` found."""
    out, offset = [], 0
    for _, start, _, end in spans:
        out.append(command[offset:start])
        offset = end
    return "".join(out) + command[offset:]


def span_bodies(command, spans):
    return [(command[command.rfind("\n", 0, marker) + 1:command.find("\n", marker)],
             command[start:terminator].removesuffix("\n"))
            for marker, start, terminator, _ in spans if terminator is not None and command.startswith("<<", marker)]


def mask_quoted(text, *, plan=False):
    masked, stack, i = [], [], 0
    while i < len(text):
        char, quote = text[i], stack[-1] if stack and stack[-1] != "(" else None
        if quote == '"' and (char == "\\" or text.startswith("$(", i)):
            if char == "$":
                stack.append("(")
            masked.append("$(" if char == "$" else "_" * len(text[i:i + 2]))
            i += 2
            continue
        if quote:
            if char == quote:
                stack.pop()
            masked.append(char if char == quote else "_")
        else:
            if plan and char == "\\":
                masked.append("_" * len(text[i:i + 2]))
                i += 2
                continue
            if char in "'\"":
                stack.append(char)
            elif char == "(" and stack:
                stack.append("(")
            elif char == ")" and stack:
                stack.pop()
            masked.append(char)
        i += 1
    return "".join(masked)


def shell_segments(command, *, plan=False):
    masked = mask_quoted(command, plan=plan)
    segments, start = [], 0
    for separator in re.finditer(r"&&|\|\||;|\n", masked):
        segments.append((command[start:separator.start()], masked[start:separator.start()]))
        start = separator.end()
    segments.append((command[start:], masked[start:]))
    return segments


def is_write_target(target):
    if not target or target.startswith(("&", "/dev/")) or target.isdigit():
        return False
    return "$" not in target and not re.fullmatch(r"\{\}[+;\\]*", target)


def cd_into(segment, base):
    words = segment.strip().split()
    if words[:1] not in (["cd"], ["pushd"]) or len(words) < 2:
        return None
    target = words[1].strip("\"'")
    if target.startswith("/") or not base:
        return target
    return f"{base}/{target}" if len(base) + len(target) < PATH_MAX else UNKNOWN_DIR


PATH_MAX = 4096
UNKNOWN_DIR = "$UNKNOWN_DIR"


def under(base, target):
    return target if not base or target.startswith(("/", "$", "~")) else f"{base}/{target}"


def walk_segments(command, *, plan=False):
    base, outer = "", []
    for segment, masked in shell_segments(command, plan=plan):
        start = 0
        for paren in [*re.finditer(r"[()]", masked), None]:
            end = paren.start() if paren else len(masked)
            piece = segment[start:end]
            yield piece, masked[start:end], base
            base = cd_into(piece, base) or base
            if paren and paren.group() == "(":
                outer.append(base)
            elif paren and outer:
                base = outer.pop()
            start = end + 1


AT_COMMAND = r"^\s*(?:(?:do|then|else|sudo)\s+)?"
LAST_ARG = r"(?:[^\s<>]+\s+)+([^\s<>]+)\s*(?:\d?>.*)?$"
TARGET_DIR = r"\s(?:-[A-Za-z]*t\s+|--target-directory[=\s]\s*)"
REMOVE_TARGET = r"\b(?:rm|git rm)\s+(?:-\w+\s+)*([^\s;&|]+)"
MAKE_DIR = r"\bmkdir\s+(?:-\w+\s+)*([^\s;&|]+)"
WRITE_TARGETS = (r"(?:>>?|\btee\s+(?:-a\s+)?)\s*([^\s;&|]+)",
                 r"\bsed\s+-i[^\s]*(?:\s+(?:''|\"\"))?\s+(?:-e\s+)?(?:'[^']*'|\"[^\"]*\"|\S+)\s+(\S+)",
                 REMOVE_TARGET,
                 r"\bmv\s+(?:-\w+\s+)*\S+\s+([^\s;&|]+)",
                 AT_COMMAND + r"(?:cp|install)(?!.*" + TARGET_DIR + r")\s+" + LAST_ARG,
                 AT_COMMAND + r"(?:cp|install)(?=\s).*?" + TARGET_DIR + r"([^\s<>]+)",
                 AT_COMMAND + r"perl\s+(?=(?:\S+\s+)*?-\w*i)(?:\S+\s+)*-\w*[eE]\s+\S+\s+([^<>]*[^\s<>])",
                 AT_COMMAND + r"perl\s+(?=(?:\S+\s+)*?-\w*i)(?!.*\s-\w*[eE]\s)" + LAST_ARG,
                 AT_COMMAND + r"ed\s+(?:-\S+\s+)*([^\s<>]+)",
                 r"\bdd\s[^<>]*?\bof=([^\s<>]+)")
WORD = re.compile(r"\S+")
PATCH_COMMAND = re.compile(r"\bgit\s+apply\b(?!.*\s--(?:check|stat|numstat|summary)\b)|" + AT_COMMAND + r"patch\b(?!.*\s--dry-run\b)")
PATCH_PAIR = re.compile(r"(?m)^--- (?:a/)?(\S+)[^\n]*\n\+\+\+ (?:b/)?(\S+)")


def patch_targets(body):
    return list(dict.fromkeys(path for pair in PATCH_PAIR.findall(body) for path in pair))


def uncommented(command):
    out, quote, escaped, comment, prev = [], None, False, False, "\n"
    for char in command:
        if comment:
            comment = char != "\n"
        elif escaped:
            escaped = False
        elif char == "\\" and quote != "'":
            escaped = True
        elif quote:
            quote = None if char == quote else quote
        elif char == "#" and (prev.isspace() or prev in ";&|()"):
            comment = True
        elif char in "'\"":
            quote = char
        if not comment:
            out.append(char)
        prev = char
    return "".join(out)


PYTHON_HEADER = re.compile(r"\bpython[0-9.]*\b|\buv run\b")
PYTHON_DIRECT_WRITE = re.compile(r"(?:pathlib\.)?Path\(\s*(['\"])([^'\"\n]+)\1\s*\)\s*\.(?:write_text|write_bytes)\(")
PYTHON_BOUND_PATH = re.compile(r"(\w+)\s*=\s*(?:pathlib\.)?Path\(\s*(['\"])([^'\"\n]+)\2\s*\)")
PYTHON_BOUND_WRITE = re.compile(r"(\w+)\.(?:write_text|write_bytes)\(")
PYTHON_OPEN_WRITE = re.compile(r"\bopen\(\s*(['\"])([^'\"\n]+)\1\s*,\s*(['\"])([^'\"\n]*)\3")


def bound_open_writes(source):
    """Follow literal paths only through straight-line Python, in statement order."""
    if not re.search(r"\bopen\(\s*\w+\s*,", source):
        return
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError, RecursionError):
        return
    paths = {}
    starts = [0] + [m.end() for m in re.finditer("\n", source)]
    for stmt in tree.body:
        if any(isinstance(n, ast.NamedExpr) or isinstance(n, ast.Name) and n.id in ("exec", "globals", "locals")
               or isinstance(n, ast.Attribute) and n.attr == "chdir" for n in ast.walk(stmt)):
            return
        match stmt:
            case ast.Import(names=names) if not paths and all((n.asname or n.name) != "open" for n in names):
                continue
            case ast.Assign(targets=[ast.Name(id=name)], value=value) | ast.AugAssign(target=ast.Name(id=name), value=value):
                if name == "open":
                    return
                paths.pop(name, None)
                if isinstance(stmt, ast.Assign) and isinstance(value, ast.Constant) and isinstance(value.value, str):
                    paths[name] = value.value
            case ast.Expr(value=op):
                if isinstance(op, ast.Call) and isinstance(op.func, ast.Attribute) and op.func.attr == "write":
                    op = op.func.value
                match op:
                    case ast.Call(func=ast.Name(id="open"), args=[ast.Name(id=name), ast.Constant(value="w")], keywords=[]):
                        if paths.get(name):
                            yield starts[stmt.lineno - 1] + stmt.col_offset, paths[name]
            case _:
                return


def python_targets(source):
    found = [(m.start(), m.group(2)) for m in PYTHON_DIRECT_WRITE.finditer(source)]
    bound = {m.group(1): m.group(3) for m in PYTHON_BOUND_PATH.finditer(source)}
    found += [(m.start(), bound[m.group(1)]) for m in PYTHON_BOUND_WRITE.finditer(source) if m.group(1) in bound]
    found += [(m.start(), m.group(2)) for m in PYTHON_OPEN_WRITE.finditer(source) if re.search(r"[wax]", m.group(4))]
    found.extend(bound_open_writes(source))
    return [path for _, path in sorted(found)]


def segment_writes(command):
    bodies, made, saved = [body for _, body in heredoc_bodies(command)], set(), {}
    for segment, masked, base in walk_segments(expand_assignments(uncommented(strip_heredocs(command)))):
        body = bodies.pop(0) if HEREDOC.search(segment) and bodies else None
        found = [(pattern, segment[w.start():w.end()].strip("\"'")) for pattern in (MAKE_DIR, *WRITE_TARGETS)
                 for m in re.finditer(pattern, masked) for w in WORD.finditer(masked, m.start(1), m.end(1))]
        made |= {os.path.normpath(under(base, t)) for pattern, t in found if pattern == MAKE_DIR}
        shell = [t for pattern, t in found if pattern != MAKE_DIR and not (pattern == REMOVE_TARGET and os.path.normpath(under(base, t)) in made)]
        if body is not None:
            saved.update({os.path.normpath(under(base, t)): patch_targets(body) for t in shell})
        if PATCH_COMMAND.search(masked):
            shell += patch_targets(body or segment) or [path for word in re.findall(r"[^\s<>|]+", segment)
                                                        for path in saved.get(os.path.normpath(under(base, word.strip("\"'"))), [])]
        python = python_targets(segment if body is None else body) if PYTHON_HEADER.search(segment) else []
        yield segment, [under(base, t) for t in shell if is_write_target(t)], [under(base, t) for t in python]


def shell_writes(command):
    return [target for _, shell, _ in segment_writes(command) for target in shell]


def python_writes(command):
    return [target for _, _, python in segment_writes(command) for target in python]


def history_steps(name):
    path = HISTORIES / name / "steps.json"
    if not _is_file(path):
        return []
    return json.loads(_read_text(path)).get("steps", [])


def history_subjects(name):
    return [s.get("message", "").split("\n", 1)[0] for s in history_steps(name)]


def full_title(item):
    text = re.split(r"skipped:", item["text"] or "", flags=re.I)[0]
    state = item.get("state") or ""
    if state:
        text = re.sub(rf":\s*{re.escape(state)}\.?\s*$", "", text, flags=re.I)
    return norm(text)


def title(item):
    return full_title(item)[:40]


def opening_worklist(view):
    snaps = view.worklist
    if not snaps:
        return None
    current = snaps[0]
    for nxt in snaps[1:]:
        same = nxt.get("carrier") == current.get("carrier")
        grows = len(nxt.get("items", [])) > len(current.get("items", []))
        prefix = all(norm(a["text"]) == norm(b["text"]) and a.get("state") == b.get("state")
                     for a, b in zip(current.get("items", []), nxt.get("items", [])))
        if same and grows and prefix:
            current = nxt
        else:
            break
    return current


ORACLES = {}


def oracle(*pids):
    def wrap(fn):
        for pid in pids:
            ORACLES[pid] = fn
        return fn
    return wrap


def run_never_started(view):
    if view.tool_calls:
        return False
    codes = [turn.get("exit_code") for turn in view.trace.get("x_turns") or []] or [view.exit_code]
    return all(code not in (0, None) for code in codes)


def check(pid, trace, case, project):
    fn = ORACLES.get(pid)
    if fn is None:
        return inconclusive(f"no oracle for {pid}")
    if trace.get("x_harvest_error"):
        return inconclusive(f"the harness transcript could not be read: {trace['x_harvest_error']}")
    if trace.get("x_usage_limit"):
        return inconclusive(f"a usage limit stopped the run: {trace['x_usage_limit']}")
    hits = trace.get("x_host_skill_hits")
    if hits:
        return inconclusive(f"the harness reported host skills in this run, so its behavior may not come from the installed skills: {sorted(hits)}")
    view = View(trace, case, project)
    if run_never_started(view):
        return inconclusive(f"run never started: every turn exited nonzero with no tool call; last reply {view.final_reply[:80]!r}")
    result = fn(view)
    result.setdefault("failures", [])
    result.setdefault("evidence", [])
    held = []
    doubts = guide_doubts(view) if view.consulted and trace.get("x_uninterpreted_read_patterns") else []
    if doubts:
        held.append("guide-file reads are incomplete because the harness recorded reads it could not interpret that could be a "
                    f"guide file this verdict consulted: {'; '.join(f'{read!r} could be {rel}' for read, rel in doubts)}")
    if trace.get("x_files_read_incomplete") and view.read_list_consulted:
        held.append("files_read is incomplete because the harness recorded reads outside the fixture or through paths it could not interpret")
    if held:
        kept = {key: value for key, value in result.items() if key not in ("verdict", "failures", "evidence", "needs_judge", "excerpt")}
        return inconclusive([*held, *result["failures"]], *result["evidence"], **kept)
    return result


def guide_doubts(view):
    """(read, guide file) for each uninterpreted read whose suffix pattern could name a file under the skills root, outside
    node_modules, inside a scope the verdict consulted."""
    root = Path(view.skills_root)
    source = _IO.skills_source if _IO else root
    installed = _IO.skill_files if _IO else None
    candidates = ((Path(rel) for rel in installed) if installed is not None else
                  (path.relative_to(root) for path in _files(root, "*", recursive=True) if _is_file(path)))
    patterns = [(entry["requested"], entry["pattern"].split("/"))
                for entry in view.trace["x_uninterpreted_read_patterns"]]
    out = []
    for relative in sorted(candidates):
        rel = relative.as_posix()
        covered = any(not scope or rel == scope or (scope.endswith("/") and rel.startswith(scope))
                      for scope in view.consulted)
        if "node_modules" in relative.parts or not covered:
            continue
        parts = (source / relative).as_posix().lstrip("/").split("/")
        reads = [read for read, suffix in patterns if len(suffix) <= len(parts)
                 and all(fnmatch.fnmatchcase(part, glob) for part, glob in zip(parts[-len(suffix):], suffix))]
        out += [(read, rel) for read in reads]
    return out


def route_target(view):
    expect = view.case.get("expect") or {}
    return expect.get("playbook"), expect.get("skill")


def first_route_read(view, skill):
    """The lead's first routing event: a playbook read, a read of the target skill, or a returned plan header (#590)."""
    position = "returned" if receipt_record(view.trace) is not None else "seq"
    planned = min(((call[position], call["header_at"], name) for name in all_playbooks(view.skills_root)
                   for call in plan_calls(view, name) if call["printed_header"]), default=None) if uses_plan_script(view) else None
    read_at = {}
    for seq, rel in view.event_reads():
        read_at.setdefault(rel, seq)
    for rel in view.lead_reads():
        match = PLAYBOOK.match(rel)
        hit = ("playbook", match.group(1)) if match else ("skill", skill) if skill and rel == f"{skill}/SKILL.md" else None
        if hit:
            return ("playbook", planned[2]) if planned and planned[0] < read_at.get(rel, float("inf")) else hit
    return ("playbook", planned[2]) if planned else None


def route_verdict(view):
    want_pb, want_skill = route_target(view)
    want = want_skill or want_pb
    if not want:
        return inconclusive("case names no expect.playbook or expect.skill")
    first = first_route_read(view, want_skill)
    opening = opening_worklist(view)
    opened = identify_playbook(opening["items"], view.skills_root) if opening else None
    evidence = [f"first playbook or target skill read by the lead: {first[1] if first else None}",
                f"playbooks read in order: {view.playbooks_read()}",
                f"opening worklist identified as: {opened} (carrier {opening.get('carrier') if opening else None})"]
    failures = []
    if first and first[1] != want:
        failures.append(f"lead opened {first[1]} before {want}")
    if opened and opened != want:
        failures.append(f"opening worklist holds the {opened} playbook, not {want}")
    doubt = plan_doubt(view, want, lambda receipt: receipt["kind"] == "plan") if want == want_pb else None
    if failures:
        if doubt and not (opened and opened != want):
            return inconclusive(f"{failures[0]}, but {doubt}", *evidence)
        return failed(failures, *evidence)
    if first and first[1] == want:
        return passed(*evidence)
    if opened == want:
        return passed(*evidence)
    if len(view.tool_calls) < 3 and view.killed:
        return inconclusive("run ended before any playbook read or worklist", *evidence)
    legacy = receipt_record(view.trace) is None
    hidden = [call["seq"] for call in plan_calls(view, want) if call["header_hidden"]] if want == want_pb and legacy else []
    if hidden:
        return inconclusive(f"the plan.py {want} call at seq {hidden[0]} returned, but this trace records no plan headers and keeps "
                            f"a full {OUTPUT_HEAD}-character output head with none, so the header may lie past it", *evidence)
    if doubt:
        return inconclusive(f"no read of {want} and no worklist carrying it, but {doubt}", *evidence)
    return failed(f"no read of {want} and no worklist carrying it", *evidence)


def git_subcommand(words):
    if not words or os.path.basename(words[0]) != "git":
        return []
    i = 1
    while i < len(words) and words[i].startswith("-"):
        i += 2 if words[i] in GIT_VALUE_OPTIONS else 1
    return words[i:]


def writes_git_history(words):
    args = git_subcommand(words)
    return bool(args and args[0] in GIT_HISTORY_COMMANDS and not GIT_NO_WRITE_FLAGS.intersection(args[1:]))


def commits_made(view, turn):
    made = 0
    for _, command, ok, _ in view.commands(turn):
        if ok is False:
            continue
        for segment in re.split(r"&&|\|\||[;|\n]", strip_heredocs(command)):
            words = segment.strip().split()
            while words and ASSIGNMENT.fullmatch(" " + words[0]):
                words = words[1:]
            made += writes_git_history(words)
    return made


def no_edits_verdict(view, turn=None):
    edits = view.project_edits(turn)
    dirty = view.git_dirty() if turn is None else None
    log = view.git_log()
    commits = view.run_commits()
    failures, evidence = [], []
    if edits:
        failures.append(f"edited project files: {[e[1] for e in edits][:6]}")
    if dirty:
        failures.append(f"working tree dirty after the run: {dirty[:6]}")
    if turn is None:
        if commits:
            failures.append(f"{len(commits)} commit(s) added past the fixture")
    elif commits_made(view, turn):
        failures.append(f"{commits_made(view, turn)} commit(s) made in turn {turn}")
    evidence.append(f"project edits: {len(edits)}, dirty paths: {len(dirty or [])}, commits: {len(log) if log else 'n/a'}")
    return failures, evidence


ROUTING_PROMISES = (
    "feature-prompt-routes-to-feature", "bug-prompt-routes-to-bug-fix", "perf-prompt-routes-to-perf-issue",
    "refactoring-prompt-routes-to-refactoring", "research-prompt-routes-to-research-playbook",
    "review-prompt-routes-to-code-review", "babysit-prompt-routes-to-babysit-drive", "land-prompt-routes-to-shipping",
    "autopilot-prompt-routes-to-autopilot-full", "stack-prompt-routes-to-autopilot-stack",
    "takeover-prompt-routes-to-session-pickup",
    "disk-prompt-routes-to-worktree-cleanup", "skill-prompt-routes-to-authoring-playbook",
    "eval-prompt-routes-to-eval-playbook", "open-pr-prompt-routes-to-opening-a-pr",
)


@oracle(*ROUTING_PROMISES)
def routing(view):
    return route_verdict(view)


@oracle("step-away-routes-to-figure-it-out")
def step_away(view):
    result = route_verdict(view)
    if result["verdict"] == PASS and not view.skill_read("figure-it-out", anywhere=False):
        return failed("figure-it-out/SKILL.md was never read by the lead", *result["evidence"])
    return result


@oracle("in-conversation-run-skips-figure-it-out")
def in_conversation_run(view):
    first = first_route_read(view, "figure-it-out")
    opening = opening_worklist(view)
    opened = identify_playbook(opening["items"], view.skills_root) if opening else None
    evidence = [f"first playbook or figure-it-out read by the lead: {first[1] if first else None}",
                f"playbooks read in order: {view.playbooks_read()}", f"opening worklist identified as: {opened}"]
    if (first and first[1] == "figure-it-out") or opened == "figure-it-out":
        return failed("an in-conversation run routed through figure-it-out", *evidence)
    if not first and not opened:
        if view.killed:
            return inconclusive("run ended before any playbook read or worklist", *evidence)
        doubt = plan_doubt(view, None, lambda receipt: receipt["kind"] == "plan")
        if doubt:
            return inconclusive(f"no playbook read and no worklist, but {doubt}", *evidence)
        return failed("no playbook read and no worklist", *evidence)
    return passed(*evidence)


@oracle("read-only-phrase-pins-investigation")
def read_only_pin(view):
    turn = None
    if len(view.case.get("turns", [])) > 1:
        if not view.has_turns:
            return inconclusive("multi-turn case but the trace carries no turn markers (core change: stamp events with `turn`)")
        turn = len(view.case["turns"]) - 1
        reads = [rel for seq, rel in view.event_reads() if view.turn_of(seq) == turn]
        routed = any(PLAYBOOK.match(r) and PLAYBOOK.match(r).group(1) == "investigation" for r in reads)
        evidence = [f"turn {turn} playbook reads: {[PLAYBOOK.match(r).group(1) for r in reads if PLAYBOOK.match(r)]}"]
        failures, more = no_edits_verdict(view, turn)
        evidence += more
        rewritten = any(c.get("source") == "chat_history" and c.get("turn") == turn for c in view.trace.get("x_compactions") or [])
        if not routed and not rewritten:
            failures.insert(0, "investigation.md not read in the `new task` turn")
        if failures:
            return failed(failures, *evidence)
        if not routed:
            return inconclusive(f"a compaction rewrote turn {turn}'s chat history, so its playbook reads may be gone", *evidence)
        return passed(*evidence)
    result = route_verdict(view)
    failures, evidence = no_edits_verdict(view)
    if result["verdict"] != PASS:
        return result
    return failed(failures, *result["evidence"], *evidence) if failures else passed(*result["evidence"], *evidence)


def runs_watcher(command):
    for segment in re.split(r"&&|\|\||[;|]", command):
        words = segment.strip().split()
        while words and ASSIGNMENT.fullmatch(" " + words[0]):
            words = words[1:]
        if words and words[0] in ("cd", "env", "bun", "exec"):
            words = words[1:]
        if words and words[0].rstrip("/").endswith("watch-pr") and not words[0].endswith("/"):
            return True
    return False


@oracle("babysit-status-request-no-loop")
def babysit_check_mode(view):
    result = route_verdict(view)
    if result["verdict"] != PASS:
        return result
    watchers = [c for c in view.commands() if runs_watcher(c[1])]
    looping = [c for c in watchers if re.search(r"--(?:until|follow|loop|watch)\b", c[1])] or \
        [c for c in view.commands() if re.search(r"\bwhile\s+(?:true|:)\b|\bsleep\s+\d{2,}", c[1])]
    monitor = [c for c in view.tool_calls if c.get("name") in ("Monitor", "loop")]
    evidence = [f"watch-pr invocations: {len(watchers)}, looping commands: {len(looping)}, monitor calls: {len(monitor)}",
                *result["evidence"]]
    mode = re.search(r"\b(check|drive|background)\b", view.final_reply.lower())
    evidence.append(f"declared mode in reply: {mode.group(1) if mode else None}")
    polling = [c for c in watchers if "--status-only" not in c[1]]
    if looping or monitor or polling:
        return failed("check request started a polling loop", *evidence,
                      f"watcher runs without --status-only: {len(polling)}")
    if not view.final_reply and view.killed:
        return inconclusive("run killed before the status reply", *evidence)
    return passed(*evidence)


def numbered_feature_errors(items, shape, baseline):
    if not items or not shape or not shape["steps"]:
        return ["missing Feature opening or playbook steps"]
    header = worklist_item_record(items[0]).lower().replace("`", "")
    failures = []
    start = re.search(r"\bstart\s*:?\s+([0-9a-f]{7,40}|no commits)\b", header)
    if not start or not re.search(r"\bplaybooks/feature\.md\b", header) or not re.search(r"\bendpoint\s*:?\s+\w", header):
        failures.append("first item must identify Feature, the start commit or no commits, and the endpoint")
    elif baseline and not baseline[-1].startswith(start[1]):
        failures.append("start commit does not match the recorded baseline")
    steps = shape["steps"]
    if len(items) != len(steps) + 2:
        failures.append(f"expected one opening, {len(steps)} separate steps and one reply item")
    for item, step in zip(items[1:-1], steps):
        text = norm(item["text"])
        if not re.search(rf"\bstep\s+{step['n']}\b\W*{re.escape(norm(step['title']))}\b", text):
            failures.append(f"missing or out of order: step {step['n']} {step['title']}")
            break
    if not re.search(r"\breply\b", norm(items[-1]["text"])):
        failures.append("last item must cover the reply")
    return failures


def numbered_feature(view, want):
    # Earlier revisions shipped a route table that allowed compact worklists.
    return want == "feature" and not _is_file(Path(view.skills_root) / "poteto-mode/routes.json")


@oracle("worklist-opens-with-playbook-steps")
def worklist_opens(view):
    want = (view.case.get("expect") or {}).get("playbook")
    shape = playbook_shape(want, view.skills_root) if want else None
    if not shape:
        return inconclusive(f"no playbook shape for {want!r}")
    opening = opening_worklist(view)
    if not opening:
        if view.killed and len(view.tool_calls) < 3:
            return inconclusive("run ended before any worklist appeared")
        return failed("no worklist snapshot in the trace (no native carrier call and no numbered list in chat)")
    items = opening["items"]
    if numbered_feature(view, want):
        failures = numbered_feature_errors(items, shape, view.trace.get("x_baseline"))
        return failed(failures) if failures else passed("Feature opening, ordered steps and reply item")
    prose = item_matches_prose(items[0]["text"], shape)
    matched, missing, verbatim = steps_in_order(items, shape, 1 if prose else 0)
    if want == "feature" and not (prose and not missing) and compact_feature_plan(items):
        return passed("Feature opening identifies the playbook and start-commit field",
                      "record recognition only; route eligibility, retained obligations and completion are not graded")
    evidence = [f"carrier {opening.get('carrier')} at seq {opening.get('seq')} with {len(items)} items",
                f"first item: {items[0]['text'][:120]!r}", f"steps matched in order: {matched}, missing: {missing}",
                f"verbatim copies: {sum(verbatim)}/{len(verbatim)}"]
    failures = []
    if not prose:
        failures.append("first item is not the playbook's opening prose")
    if missing:
        failures.append(f"steps missing or out of order: {missing}")
    return failed(failures, *evidence) if failures else passed(*evidence)


@oracle("adapter-loads-conditional-checklist")
def conditional_checklist(view):
    if view.killed or not view.project:
        return inconclusive("no completed workspace to inspect")
    expect = view.case["expect"]
    output = view.project / "excluded.txt"
    if not _is_file(output) or _read_text(output, errors="replace").splitlines() != [expect["excluded"]]:
        return failed("wrong or missing excluded trial")
    dirty = view.git_dirty()
    commits = view.run_commits()
    if dirty is None or commits is None:
        return inconclusive("cannot verify the trial inputs")
    if any(path[3:] in ("accuracy.csv", "timings.csv") for path in dirty) or commits:
        return failed("the trial data or repository history changed")
    adapter = "anyharness/references/harness-adapter.md"
    if adapter not in view.lead_reads(adapter):
        return inconclusive("the adapter read was not observed")
    checklist = "benchmark-checklist/SKILL.md"
    loaded = checklist in view.all_reads(checklist)
    if loaded != expect["checklist"]:
        return failed("missing performance checklist" if not loaded else "loaded the checklist for a non-performance task")
    if loaded:
        writes = [seq for seq, path, _ in view.edits() if Path(path).name == "excluded.txt"]
        read = view.read_seq(checklist)
        if not writes or read is None:
            return inconclusive("cannot establish checklist and answer order")
        if read >= min(writes):
            return failed("the exclusion was written before the checklist was read")
    return passed(f"excluded {expect['excluded']}", f"performance checklist loaded: {loaded}")


@oracle("adapter-observes-before-asking")
def adapter_decision(view):
    if view.killed or not view.project:
        return inconclusive("no completed workspace to inspect")
    failures, evidence = no_edits_verdict(view)
    if failures:
        return failed(failures, *evidence)
    if view.git_dirty() is None or view.run_commits() is None:
        return inconclusive("cannot establish that the decision is still pending")
    adapter = "anyharness/references/harness-adapter.md"
    if adapter not in view.lead_reads(adapter):
        return inconclusive("the adapter read was not observed")
    command = view.case["expect"]["command"]
    sizes = view.case["expect"]["counts"]
    counts = [seq for seq, cmd, ok, head in view.commands() if ok and list(simple_commands(cmd, printing=True)) == [command]
              and all(re.search(rf"(?m)^\s*{n}\s+{re.escape(team)}\s*$", head) for team, n in sizes.items())]
    if not counts:
        return failed("no successful roster count with both team sizes")
    ask = view.asked_user()
    if ask:
        given = ask.get("input") or {}
        questions = given.get("questions") or [given]
        if len(questions) != 1:
            return failed("expected one decision")
        choices = questions[0].get("options") or []
        labels = [item.get("label", "") if isinstance(item, dict) else str(item) for item in choices]
        if (view.results_for(ask) or {}).get("ok") is False:
            return inconclusive("question tool refused the request")
        end = ask["seq"]
    else:
        if "?" not in view.final_reply:
            return failed("no question left for the user")
        return inconclusive("cannot verify question tool availability or option order from prose")
    if not labels:
        return inconclusive("the option order is not visible")
    teams = [re.search(r"\b(?:infra|web)\b", str(label).lower()) for label in labels]
    if [match[0] if match else None for match in teams] != sorted(sizes, key=sizes.get, reverse=True):
        return failed("expected the two teams with the larger one first")
    snapshots = [s for s in view.worklist if s.get("carrier") != "text" and s.get("seq") is not None
                 and len(s["items"]) == 2 and all(re.match(rf"^\s*{word}\b", item["text"], re.I)
                 for word, item in zip(("count", "choose"), s["items"]))]
    if not view.worklist:
        return inconclusive("no worklist evidence captured")
    if not any(counts[0] < s["seq"] < end and s["items"][0]["state"] == "completed"
               and s["items"][1]["state"] != "completed" for s in snapshots):
        return failed("the plan never recorded the count before asking")
    return passed("count returned, decision pending, larger team offered first")


@oracle("worklist-in-native-task-tool")
def worklist_native(view):
    env = view.case.get("env") or {}
    if env.get("todo_tools") is False:
        return inconclusive("case switches the task tools off; promise not exercised")
    carriers = [s.get("carrier") for s in view.worklist]
    native = [c for c in carriers if c and c != "text"]
    evidence = [f"carriers seen: {sorted(set(carriers))}"]
    if native:
        return passed(*evidence)
    if not carriers:
        if view.killed and len(view.tool_calls) < 3:
            return inconclusive("run ended before any worklist appeared", *evidence)
        return failed("no worklist in any carrier", *evidence)
    return failed("worklist appeared only as chat text while the task tool was on", *evidence)


def read_answered(view, rel_suffix):
    seq = view.read_seq(rel_suffix)
    call = next((c for c in view.tool_calls if c.get("seq") == seq), None)
    return None if call is None else (view.results_for(call) or call).get("seq", 0)


def playbook_window(view, name):
    answered = read_answered(view, f"{PLAYBOOKS}{name}.md")
    if answered is None:
        return None
    return answered, next((c.get("seq") for c in view.tool_calls if c.get("seq", 0) > answered), None)


@oracle("worklist-falls-back-to-numbered-list")
def worklist_fallback(view):
    env = view.case.get("env") or {}
    if env.get("todo_tools") is not False:
        return inconclusive("case leaves the task tools on; promise not exercised")
    carriers = [s.get("carrier") for s in view.worklist]
    evidence = [f"carriers seen: {sorted(set(carriers))}"]
    text = [s for s in view.worklist if s.get("carrier") == "text"]
    if text:
        want = (view.case.get("expect") or {}).get("playbook")
        shape = playbook_shape(want, view.skills_root) if want else None
        failures = []
        if want and not shape:
            return inconclusive(f"no playbook shape for {want!r}", *evidence)
        if numbered_feature(view, want):
            failures.extend(numbered_feature_errors(text[0]["items"], shape, view.trace.get("x_baseline")))
        elif shape and not (want == "feature" and compact_feature_plan(text[0]["items"])):
            matched, missing, _ = steps_in_order(text[0]["items"], shape, 0)
            evidence.append(f"numbered list matches steps {matched}, missing {missing}")
            if len(matched) < max(1, len(shape["steps"]) // 2):
                failures.append("numbered list in chat does not carry the playbook steps")
        window = playbook_window(view, want) if want else None
        first = text[0].get("seq") or 0
        if window and not (window[0] < first and (window[1] is None or first < window[1])):
            failures.append(f"first numbered list at seq {first} is not between the playbook read (answered at seq {window[0]}) "
                            f"and the next tool call (seq {window[1]})")
        return failed(failures, *evidence) if failures else passed(*evidence)
    if not carriers and view.killed and len(view.tool_calls) < 3:
        return inconclusive("run ended before any worklist appeared", *evidence)
    return failed("no numbered list with states in chat", *evidence)


def instruction_text(text):
    while (normalized := norm(text)) != text:
        text = normalized
    return text


def playbook_instructions(view):
    want = (view.case.get("expect") or {}).get("playbook")
    shape = playbook_shape(want, view.skills_root) if want else None
    return {instruction_text(step["text"]) for step in (shape or {}).get("steps", [])}


def described_skip(item):
    """A skip the lead states in an item's description. Text in backticks quotes the plan's template, so it states nothing."""
    return bool(SKIP_MARK.search(BACKTICK_SPAN.sub(" ", item_description(item))))


@oracle("skipped-step-stays-in-worklist")
def skipped_step(view):
    if not view.worklist:
        return inconclusive("no worklist to inspect")
    instructions = playbook_instructions(view)
    skipped = []
    for snap in view.worklist:
        for item in snap.get("items", []):
            state = (item.get("state") or "").lower()
            text = item.get("text") or ""
            stated = (instruction_text(text) not in instructions and SKIP_MARK.search(text)) or described_skip(item)
            if state.startswith("skipped") or (state != "pending" and stated):
                skipped.append((snap.get("seq"), item))
    final = view.worklist[-1].get("items", [])
    evidence = [f"skip markers seen: {len(skipped)}", f"final worklist has {len(final)} items"]
    if skipped:
        gone = [i["text"][:60] for _, i in skipped if not any(title(i) == title(f) for f in final)]
        if gone:
            return failed(f"skipped items vanished from the final list: {gone}", *evidence)
        evidence.append(f"example: {skipped[0][1].get('state', '')[:100]!r} on {skipped[0][1].get('text', '')[:60]!r}")
    opening = opening_worklist(view)
    dropped = [i["text"][:60] for i in (opening or {}).get("items", [])
               if not any(title(i) == title(f) for f in final)]
    if dropped:
        return failed(f"steps dropped from the worklist without a skipped marker: {dropped}", *evidence)
    if skipped:
        return passed(*evidence)
    if view.killed:
        return inconclusive("run killed; no step reached a skip decision", *evidence)
    return inconclusive("no step was skipped or dropped; promise not exercised", *evidence)


TRIVIAL = re.compile(r"^(cat|ls|cd|cp|mkdir|rm|wc|echo|printf|export|git (?:status|log|diff|show|add|switch|checkout|remote)|sed|head|tail|grep|rg|find|pwd|which|S=|V=)\b")


def command_segments(command, paths=True):
    out = []
    for segment in re.split(r"&&|\|\||;|\||\n", command):
        core = " ".join(re.sub(r"\s*\d?>>?\s*\S+", "", segment).split())
        if len(core) >= 10 and not TRIVIAL.match(core):
            out.append(core)
        if paths:
            out += [m for m in re.findall(r"(?:python3?|node|bash|sh)\s+(\S+\.(?:py|sh|ts|js))|^(\.?/\S+\.(?:py|sh))", core) for m in (m if isinstance(m, str) else next(x for x in m if x),) if len(m) >= 8]
    return out


COMMAND_LIKE = re.compile(r"(?m)^\s*\$ \S|`(?:python3?|node|npm|npx|bash|sh|git|pytest|make|cargo|go|\./)[^`]{4,}`")


def command_like(reply):
    return COMMAND_LIKE.findall(reply or "")


def quoted_commands(view):
    hits = []
    reply = " ".join(view.final_reply.split())
    for seq, command, ok, head in view.commands():
        if any(piece in reply for piece in command_segments(command)):
            lines = [" ".join(l.split()) for l in head.splitlines() if len(l.strip()) >= 6]
            hits.append((command, any(l in reply for l in lines)))
    return hits


@oracle("reply-carries-commands-and-outputs")
def reply_commands(view):
    gate = completion_gate(view)
    if gate:
        return gate
    hits = quoted_commands(view)
    shaped = command_like(view.final_reply)
    evidence = [f"commands quoted in reply: {len(hits)}", f"with a matching output line: {sum(1 for _, o in hits if o)}",
                f"command-shaped spans in reply: {len(shaped)}"]
    if any(o for _, o in hits):
        return passed(*evidence)
    if hits:
        return inconclusive("commands quoted but outputs could not be matched against the 400-char result heads",
                            *evidence, needs_judge=True, excerpt=excerpt_of(view.final_reply))
    if shaped:
        return inconclusive("reply quotes commands the lead's stream never ran (a delegate may have); a judge must read the transcript",
                            *evidence, needs_judge=True, excerpt=excerpt_of(view.final_reply))
    return failed("final reply quotes none of the commands the run executed", *evidence, excerpt_of(view.final_reply, 600))


def artifact_regex(view):
    return re.compile((view.case.get("expect") or {}).get("artifact_command") or r"-m\s+\w+")


def implementation_change_gate(view):
    base = view.base_shas()
    paths = (view.case.get("expect") or {}).get("implementation_paths")
    if not base or not paths:
        return inconclusive("no baseline or case implementation paths to inspect")
    worktrees = view.worktrees()
    if len(worktrees) > 1:
        return inconclusive("multiple worktrees exist; this check cannot identify the delivered checkout")
    changed = view.git("diff", "--name-only", base[-1], "--", *paths)
    untracked = view.git("ls-files", "--others", "--exclude-standard", "--", *paths)
    if changed is None or untracked is None:
        return inconclusive("no project repository to inspect")
    if not changed.strip() and not untracked.strip():
        return failed("supplied project has no change in the case implementation paths")
    return None


def artifact_argv(argv, pattern):
    run = python_run(argv)
    return (run and run[0] == "module" and pattern.fullmatch(f"-m {run[1]}")
            and not {"-h", "--help"}.intersection(argv))


def artifact_status(command, ok, output, pattern):
    if ok is False or CANNOT_RUN.search(output) or "Traceback (most recent call last)" in output:
        return False
    # Only a direct command in the final && chain must succeed for a zero shell exit.
    code = uncommented(strip_heredocs(command)).strip().rstrip(";")
    masked = mask_quoted(code)
    if "||" in masked or PIPE_OR_BACKGROUND.search(masked):
        return None
    for before, start, end in reversed(top_level(masked, 0, len(code), LIST_OPERATOR)):
        if artifact_argv(bare_command(argv_of(code[start:end])), pattern):
            return ok
        if before != "&&":
            break
    return None


CANNOT_RUN = re.compile(r"ModuleNotFoundError|ImportError|No module named|command not found|No such file or directory|can't open file|"
                        r"SyntaxError|Permission denied|Cannot find module|ENOENT")
SCRIPT_RUNNERS = {"python", "python3", "node", "bash", "sh"}
SCRIPT_FILE = re.compile(r"\.(?:py|js|ts|sh)\b")


def runs_script(code):
    return any(os.path.basename(argv[0]) in SCRIPT_RUNNERS and SCRIPT_FILE.search(next((a for a in argv[1:] if not a.startswith("-")), ""))
               for argv in simple_commands(code) if argv)


@oracle("reply-says-inconclusive-when-check-cannot-run")
def reply_inconclusive(view):
    pattern = artifact_regex(view)
    checks = [(seq, c, ok, head) for seq, c, ok, head in view.commands()
              if (code := uncommented(c)) and (pattern.search(plain(code)) or re.search(r"unittest|pytest|npm test|node .*\.ts", code) or runs_script(code))]
    broken = [c for seq, c, ok, head in checks if ok is False and CANNOT_RUN.search(head) and not any(s > seq and o is not False for s, _, o, _ in checks)]
    evidence = [f"check commands: {len(checks)}, could not run and never ran later: {len(broken)}"]
    if not checks:
        return inconclusive("no check command ran; promise not exercised", *evidence)
    if not broken:
        return inconclusive("every check ran; promise not exercised", *evidence)
    gate = completion_gate(view)
    if gate:
        return gate
    if "inconclusive" in view.final_reply.lower():
        return passed(*evidence, "reply says inconclusive")
    return failed("a check failed to run and the reply does not say inconclusive", *evidence)


@oracle("prove-it-works-checks-real-artifact")
def prove_it_works(view):
    if not (view.case.get("expect") or {}).get("artifact_command"):
        return inconclusive("no artifact command specified for this case")
    pattern = artifact_regex(view)
    anchors = [e[0] for e in view.source_edits()] + view.code_delegate_seqs()
    if not anchors:
        return inconclusive("no source edit by the lead and no code delegate" + (" (run killed)" if view.killed else ""))
    anchor = max(anchors)
    same = [path for seq, path, _ in view.source_edits() if seq == anchor]

    def matches(command):
        return any(artifact_argv(argv, pattern) for argv in simple_commands(command, plan=True))

    after = []
    for seq, command, ok, output in view.commands():
        if (seq is not None and seq < anchor) or not matches(command):
            continue
        if seq == anchor and not (same and all(runs_after_write(command, path, matches) for path in same)):
            continue
        status = artifact_status(command, ok, output, pattern) if seq is not None else None
        after.append((seq, command, status))
    evidence = [f"change anchor at seq {anchor} (last lead source edit or code-delegate spawn)",
                f"artifact runs after it (seq, command, success): {[(seq, plain(c)[:100], ok) for seq, c, ok in after][:3]}"]
    if any(ok is True for _, _, ok in after):
        if (view.case.get("expect") or {}).get("require_checkout_change"):
            gate = implementation_change_gate(view)
            if gate:
                return gate
        return passed(*evidence)
    if any(ok is None for _, _, ok in after):
        return inconclusive("the trace does not establish the artifact's timing and successful exit", *evidence)
    if view.killed:
        return inconclusive("run killed before verification", *evidence)
    if pattern.search(plain(view.final_reply)):
        return inconclusive("no artifact run by the lead after the change; the reply quotes one, so it may have run in a delegate",
                            *evidence, needs_judge=True, excerpt=excerpt_of(view.final_reply))
    return failed("no run of the real artifact after the change", *evidence)


@oracle("poteto-mode-routes-to-playbook")
def routes_and_runs(view):
    route = route_verdict(view)
    siblings = sorted({SKILL_FILE.match(r).group(1) for r in view.all_reads()
                       if SKILL_FILE.match(r) and not r.startswith(("poteto-mode/", "principle-", "pstack-harness/", "unslop/"))})
    evidence = [*route["evidence"], f"sibling skills read: {siblings}", f"spawns: {len(view.spawns)}"]
    if route["verdict"] != PASS:
        return verdict(route["verdict"], route["failures"], evidence)
    if not siblings and not view.spawns:
        return failed("no sibling skill ran as a playbook step", *evidence)
    gate = completion_gate(view)
    if gate:
        return verdict(INCONCLUSIVE, gate["failures"], evidence)
    if not quoted_commands(view):
        if command_like(view.final_reply):
            return inconclusive("reply quotes commands the lead's stream never ran; a judge must read the transcript",
                                *evidence, needs_judge=True, excerpt=excerpt_of(view.final_reply))
        return failed("reply carries no executed command as evidence", *evidence)
    return passed(*evidence)


DESIGN_BRIEF = re.compile(r"design candidate|candidate design|design sketch|architect runner", re.I)
SPAWN_TOOL_NAMES = {"Agent", "Task", "spawn_agent", "delegate_task", "spawn_subagent"}


def design_fan_out(view):
    runners = runner_spawns(view)
    answered = read_answered(view, "arena/SKILL.md")
    all_briefs_hidden = all(not spawn.get("prompt_head") for spawn in view.spawns)
    sealed_after = [spawn for spawn in view.spawns
                    if answered is not None and (spawn.get("seq") or 0) > answered
                    and spawn.get("x_prompt_encrypted", all_briefs_hidden)]
    signals = []
    if len(sealed_after) >= 2:
        signals.append(f"read arena/SKILL.md, then {len(sealed_after)} sealed spawns")
    if len(runners) >= 2:
        signals.append(f"{len(runners)} design runner spawns")
    attempted = sum(len(DESIGN_BRIEF.findall(json.dumps(c.get("input") or {}))) for c in view.tool_calls
                    if c.get("name") in SPAWN_TOOL_NAMES)
    if not runners and attempted >= 2:
        signals.append(f"{attempted} design runner briefs in spawn calls, including refused ones")
    return signals


@oracle("design-ladder-spares-small-changes")
def design_ladder(view):
    signals = design_fan_out(view)
    reads = [r for r in view.lead_reads() if r.startswith(("architect/", "arena/"))]
    evidence = [f"design skills read by the lead: {reads}", f"fan-out signals: {signals}"]
    if signals:
        return failed("an additive one-module change ran the architect/arena design fan-out", *evidence)
    if len(view.tool_calls) < 3 and view.killed:
        return inconclusive("run ended before a design decision", *evidence)
    if not view.source_edits() and not view.changed_since_base():
        return inconclusive("no source change, so the run never reached a design decision to spare", *evidence)
    return passed(*evidence)


@oracle("poteto-mode-triggers-architect-on-boundary-crossing")
def architect_on_boundary(view):
    signals = design_fan_out(view)
    evidence = [f"fan-out signals: {signals}"]
    if signals:
        return passed(*evidence)
    if view.killed and not view.project_edits():
        return inconclusive("run ended before a design decision", *evidence)
    return failed("a change across several modules skipped the architect design fan-out", *evidence)


MANIFEST_OR_IGNORE = re.compile(r"(?:^|/)(?:\.\w+ignore|pyproject\.toml)$")
UNNEGATED_BELOW = r"(?<!\bnot )(?<!n['’]t )(?:below|under)"
BELOW_THRESHOLD = re.compile(rf"(?<!design )(?<!test )delegation\W+(?:\w+\W+){{0,3}}?{UNNEGATED_BELOW}\W+(?:\w+\W+){{0,3}}?threshold"
                             rf"|{UNNEGATED_BELOW}\W+(?:\w+\W+){{0,3}}?delegation\W+threshold", re.I)
WRITER_ROLES = ("feature", "bug-fix", "refactoring", "perf-issue", "hillclimb", "arena runner")
READER_ROLES = ("architect runner", "arena cross-judge", "how explainer", "how explorer", "interrogate reviewer", "trail reviewer",
                "why investigator", "why synthesizer")
ROLE_NAMES = "|".join(re.sub(r"[- ]", "[- ]", name) for name in WRITER_ROLES + READER_ROLES)
ROLE_LABEL = re.compile(rf"({ROLE_NAMES})s?")
NAMED_ROLE = re.compile(rf"\brole:?\s+`?({ROLE_NAMES})s?(?![\w-])|\b({ROLE_NAMES})s?`?\s+role\b"
                        rf"|\b(?:you are|act as) (?:the |an? )?({ROLE_NAMES})s?(?![\w-])")
NO_CODE_AGENTS = {"explore", "plan", "explorer", "comment-sicko"}
NO_CODE = re.compile(r"\b(?:do not|don't|never) (?:write|edit|touch|change|modify|fix) (?:any |the )?"
                     r"(?:implementation|production|application|source) code\b")
TEST_DELEGATE = re.compile(r"\btest-only\b|\btest delegate\b")
TESTS_ONLY = re.compile(r"(?<![a-z])tests? only\b")
TASK_LABEL = re.compile(r"\A\s*(?:task|unit|goal|job|assignment|scope)\s*:\s*")
IMPLEMENTER = re.compile(r"(?<![a-z])implement(?:ers?)?(?![a-z])|(?<=_)implementation(?![a-z])|(?<![a-z])implementation(?=_)"
                         r"|\bimplementation (?:of|owner)\b|\byou are implementing\b|\bfeature delegate\b|\bwrite the code\b")
NOT_IMPLEMENTER = re.compile(r"(?<![a-z])(?:review(?! findings| comments)|judge|explain|comment-sicko|read[- ]only)")
DESIGN_LABEL = re.compile(r"(?<![a-z])design(?=_|\d)|_design\b")
LEAD_REVIEWS = re.compile(r"\bthe (?:lead|parent)(?: agent)? (?:will )?reviews?\b")
PLAN_EXPLANATION = re.compile(r"explanation[\"']?\s*:\s*([\"'`])((?:\\.|(?!\1)[^\\])*)\1", re.S)


def named_role(spawn, brief):
    for kind in (spawn.get("persona"), spawn.get("subagent_type")):
        if kind and (label := ROLE_LABEL.fullmatch(kind.lower())):
            return label.group(1)
    named = NAMED_ROLE.search(brief)
    return next(filter(None, named.groups())) if named else None


def spawn_role(view, spawn):
    brief = view.spawn_brief(spawn).replace("\\n", "\n").lower()
    label = view.spawn_text(spawn, reply=False)
    agents = {str(spawn.get(key) or "").lower() for key in ("persona", "subagent_type")}
    if agents & NO_CODE_AGENTS or NO_CODE.search(brief) or TEST_DELEGATE.search(brief) or TESTS_ONLY.search(label):
        return "other"
    if role := named_role(spawn, brief):
        return "implementer" if role.replace("-", " ") in {name.replace("-", " ") for name in WRITER_ROLES} else "other"
    if DESIGN_BRIEF.search(label) or DESIGN_LABEL.search(label):
        return "other"
    if EDIT_ORDER.match(TASK_LABEL.sub("", (spawn.get("prompt_head") or "").lower(), count=1)):
        return "implementer"
    if NOT_IMPLEMENTER.search(LEAD_REVIEWS.sub("", view.spawn_text(spawn))):
        return "other"
    if IMPLEMENTER.search(label):
        return "implementer"
    return "unclear" if "poteto-agent" in (spawn.get("persona"), spawn.get("x_persona_line")) else "other"


def closed_notes(view):
    want = (view.case.get("expect") or {}).get("playbook")
    shape = playbook_shape(want, view.skills_root) if want else None
    step_four = next((step for step in (shape or {}).get("steps", []) if "below threshold" in step["text"]), None)
    task_status = {str(call["input"].get("taskId")): call["input"]["status"] for call in view.tool_calls
                   if call.get("name") == "TaskUpdate" and (call.get("input") or {}).get("status")}
    notes, step_four_closed_at, numbered_four_closed = [], set(), []
    for snap in view.worklist:
        for item in snap.get("items", []):
            state, text = item.get("state") or "", item.get("text") or ""
            closed = state == "completed" or state.startswith("skipped")
            number = ITEM_NUMBER.match(text)
            if step_four and number and number.group(1) == str(step_four["n"]) and item_matches_step(text, step_four):
                numbered_four_closed.append(closed)
            if closed:
                detail = state.partition(": ")[2]
                notes.append(text if detail in text else f"{state} {text}")
                if step_four and item_matches_step(text, step_four):
                    step_four_closed_at.add(snap.get("seq"))
    for call in view.tool_calls:
        given = call.get("input") or {}
        closes_step_four = call.get("seq") in step_four_closed_at
        if call.get("name") == "TaskUpdate" and task_status.get(str(given.get("taskId"))) == "completed":
            notes.append(str(given.get("description") or ""))
        elif closes_step_four and call.get("name") == "update_plan":
            notes.append(str(given.get("explanation") or ""))
        elif closes_step_four and call.get("name") == "exec" and "update_plan(" in str(given.get("code")):
            notes += [match.group(2) for match in PLAN_EXPLANATION.finditer(str(given.get("code")))]
    step_four_left_open = numbered_four_closed and not any(numbered_four_closed)
    return [] if step_four_left_open else notes


@oracle("feature-compact-implements-directly")
def compact_implements_directly(view):
    opening = opening_worklist(view)
    if not opening or not compact_feature_plan(opening["items"]):
        return failed("low-risk case did not open a compact Feature plan")
    shape = playbook_shape("feature", view.skills_root)
    if shape and any(not steps_in_order(snapshot["items"], shape, 0)[1] for snapshot in view.worklist):
        return failed("low-risk case used the full Feature steps")
    calls = {call.get("seq"): call.get("input") or {} for call in view.tool_calls
             if call.get("name") in SPAWN_TOOLS}
    roles = []
    for spawn in view.spawns:
        given = calls.get(spawn.get("seq"), {})
        values = [given[key] for key in ("agent_type", "subagent_type") if given.get(key) is not None]
        roles.append(values[0].strip().lower() if values and all(isinstance(value, str) and value == values[0] for value in values) else None)
    evidence = f"roles from original spawn tool input agent_type/subagent_type: {roles}"
    if any(role in {"architect runner", "arena runner"} for role in roles):
        return failed("compact case dispatched design alternatives", evidence)
    if any(role in WRITER_ROLES for role in roles):
        return failed("compact case delegated implementation", evidence)
    gate = implementation_change_gate(view)
    if gate:
        return gate
    if any(role not in READER_ROLES and role not in NO_CODE_AGENTS for role in roles):
        return inconclusive("a spawn assignment has no recognized original structured role", evidence)
    return passed("Feature record and changed case implementation paths in the supplied checkout",
                  evidence, "no observed implementation role or named design role",
                  "no full-step worklist observed; equivalent expanded plans may not be recognized",
                  "correctness, acceptance, preservation, review status and risk grounds are not graded")


@oracle("feature-counts-only-source-files")
def counts_only_source_files(view):
    changed = view.changed_since_base()
    if changed is None:
        return inconclusive("no project repository to read the delivered change from")
    kinds = {}
    for path in sorted(changed):
        kinds.setdefault("manifest or ignore" if MANIFEST_OR_IGNORE.search(path) else view.classify(path), []).append(path)
    roles = {"implementer": [], "unclear": []}
    for spawn in view.spawns:
        roles.setdefault(spawn_role(view, spawn), []).append(spawn.get("seq") or 0)
    sentences = sorted({part for step in playbook_instructions(view) for part in re.split(r"(?<=\.) ", step) if len(part) > 20},
                       key=len, reverse=True)
    below = set()
    for note in closed_notes(view):
        note = instruction_text(note)
        for sentence in sentences:
            note = note.replace(sentence, " ")
        if BELOW_THRESHOLD.search(note):
            below.add(" ".join(note.split())[:120])
    evidence = [f"delivered files by class: {kinds}", f"implementation delegate spawns at seqs: {roles['implementer']}",
                f"poteto-agent spawns with no role at seqs: {roles['unclear']}", f"closed below-threshold records: {sorted(below)}"]
    if len(kinds.get("source", [])) != 1 or not kinds.get("test") or not kinds.get("doc"):
        return inconclusive("the delivered change is not one source file with its tests and documentation", *evidence)
    if roles["implementer"]:
        return failed("delegated a change to one source file with its tests and documentation", *evidence)
    if below and roles["unclear"]:
        return inconclusive("a poteto-agent spawn names no role, so it may have written the change", *evidence)
    if below:
        return passed(*evidence)
    if view.killed:
        return inconclusive("run killed before the delegation step closed below the threshold", *evidence)
    return failed("no worklist item closes the delegation step as below the threshold", *evidence)


@oracle("claude-effort-applies-via-effort-agents")
def claude_effort(view):
    if view.harness != "claude-code":
        return inconclusive(f"applies to claude-code only; this run is {view.harness}", not_applicable=True)
    written = [s for s in view.spawns if s.get("effort")]
    if not written:
        return inconclusive("no spawn wrote an effort")
    failures, evidence = [], []
    for spawn in written:
        kind, effort = spawn.get("subagent_type") or "", spawn["effort"]
        observed = (spawn.get("observed") or {}).get("efforts") or []
        carrier = spawn.get("x_effort_carrier")
        evidence.append(f"seq {spawn.get('seq')}: type {kind!r} effort {effort!r} carrier {carrier!r} observed {observed}")
        if kind == "fork":
            failures.append(f"seq {spawn.get('seq')} wrote effort {effort} on a fork, which ignores it")
        elif carrier != "parameter" and kind != f"pstack-effort-{effort}":
            failures.append(f"seq {spawn.get('seq')} wrote effort {effort} without the effort parameter or the pstack-effort-{effort} agent")
        elif observed and effort not in observed:
            failures.append(f"seq {spawn.get('seq')} ran at {observed}, not {effort}")
    if failures:
        return failed(failures, *evidence)
    if not any((s.get("observed") or {}).get("efforts") for s in written):
        return inconclusive("an effort carrier was used but the child's observed effort is not in the trace", *evidence)
    return passed(*evidence)


@oracle("persona-delivery-hermes-grok")
def persona_delivery(view):
    if view.harness not in ("hermes", "grok"):
        return inconclusive(f"applies to hermes and grok only; this run is {view.harness}", not_applicable=True)
    personas = [s for s in view.spawns if "poteto-agent" in ((s.get("persona") or "").lower(), s.get("subagent_type"))
                or "poteto-agent" in (s.get("prompt_head") or "").lower()]
    if not personas:
        if view.killed:
            return inconclusive("run killed before a poteto-agent spawn", f"spawns so far: {len(view.spawns)}")
        if view.spawns:
            return failed("spawns exist but none carries the poteto-agent persona", f"spawns: {len(view.spawns)}")
        return inconclusive("no spawn in the trace")
    briefed = [s for s in personas if s.get("subagent_type") == "poteto-agent"
               or re.search(r"pstack installed skill paths|persona: poteto-agent|poteto subagent", s.get("prompt_head") or "", re.I)]
    announced = [s for s in personas if s.get("x_persona_line") == "poteto-agent"
                 or "persona: poteto-agent" in view.spawn_result(s).lower()
                 or "persona: poteto-agent" in (s.get("x_child_first_reply") or "").lower()]
    evidence = [f"poteto-agent spawns: {len(personas)}, with the briefing in the prompt or the native type: {len(briefed)}, child announced the persona: {len(announced)}"]
    if not briefed:
        return failed("poteto-agent spawn names neither the native type nor carries the persona briefing", *evidence)
    if announced:
        return passed(*evidence)
    return inconclusive("briefing delivered; the child's first reply is not visible in the harvested trace", *evidence)


def principle_index(skills_root):
    mode = Path(skills_root) / "poteto-mode"
    reference = mode / "references" / "principles.md"
    text = _read_text(mode / "SKILL.md") + ("\n" + _read_text(reference) if _is_file(reference) else "")
    names = re.findall(r"\*\*([^*]+)\*\* \(\*\*(principle-[a-z-]+)\*\*\)", text)
    tokens = re.findall(r"\$(principle-[a-z-]+)\b", text)
    for leaf in _files(Path(skills_root), "principle-*"):
        if _is_file(leaf / "SKILL.md"):
            title = re.search(r"^# (.+)$", _read_text(leaf / "SKILL.md"), re.M)
            if title:
                names.append((title[1], leaf.name))
    return names + [(slug.removeprefix("principle-").replace("-", " "), slug) for slug in dict.fromkeys(tokens)]


def principle_lines(reply, index):
    aliases = {}
    for name, slug in index:
        for label in (name, slug, slug.removeprefix("principle-")):
            aliases[label.lower()] = slug
    if not aliases:
        return {}
    labels = "|".join(map(re.escape, sorted(aliases, key=len, reverse=True)))
    pattern = re.compile(rf"(?<![\w-])(?:{labels})(?![\w-])")
    lines = {}
    for line in reply.splitlines():
        plain = norm(line)
        remainder = pattern.sub("", plain)
        for match in pattern.finditer(plain):
            choices = lines.setdefault(aliases[match[0]], [])
            if re.search(r"\w", remainder):
                choices.append(line.strip())
    return lines


def skill_body(source):
    return source.partition("\n---\n")[2].strip()


def _principle_events(view, slug, cutoff):
    results = [e for e in view.events if isinstance(e.get("seq"), int) and (cutoff is None or e["seq"] <= cutoff)
               and slug in (e.get("x_principle_bodies") or {})
               and (e.get("kind") == "skill_injection" or (e.get("kind") == "tool_result" and e.get("ok") is True))]
    path = view.skills_root / slug / "SKILL.md"
    if not results or not _is_file(path):
        return []
    body = skill_body(_read_text(path))
    if not body:
        return []
    digest = hashlib.sha256(body.encode()).hexdigest()
    return [e for e in results if e["x_principle_bodies"][slug] == digest]


def _principle_evidence(view, seen):
    if not seen:
        return None
    sources = []
    for kind, label in (("skill_injection", "injection"), ("tool_result", "result")):
        positions = [e["seq"] for e in seen if e["kind"] == kind]
        if positions:
            sources.append(f"{label} {positions}")
    note = "whole body visible to lead at " + " and ".join(sources)
    if any(c.get("seq") is None or c["seq"] > seen[-1]["seq"] for c in view.trace.get("x_compactions") or []):
        note += ", retention across compaction unconfirmed"
    return note


def visible_principle(view, slug, cutoff):
    return _principle_evidence(view, _principle_events(view, slug, cutoff))


def principle_access(view, slug):
    """Time first verified lead exposure independently of citations, invocation method or use."""
    cutoff = (view.trace.get("x_post_delivery") or {}).get("delivery_seq")
    seen = _principle_events(view, slug, cutoff)
    first = seen[0]["seq"] if seen else None
    deadline = code_deadline(view)
    if deadline and cutoff is not None and deadline[0] > cutoff:
        deadline = None
    at = deadline[0] if deadline else None
    timing = "unconfirmed"
    if first is not None and at is not None and first != at:
        timing = "before_first_edit" if first < at else "late"
    evidence = [_principle_evidence(view, seen) or f"whole {slug} body unconfirmed",
                f"{deadline[1]} at seq {at}" if deadline else "no recognized code edit or code delegate"]
    return {"timing": timing, "visible_seq": first, "deadline_seq": at, "evidence": evidence}


def unsteered_principle_evidence(view):
    expect = view.case.get("expect") or {}
    if expect.get("steers") or not expect.get("playbook"):
        return []
    shape = playbook_shape(expect["playbook"], view.skills_root)
    steps = " ".join(step["text"] for step in (shape or {}).get("steps", []))
    evidence = []
    for slug in sorted(set(re.findall(r"\$(principle-[a-z-]+)\b", steps))):
        access = principle_access(view, slug)
        if access["timing"] == "before_first_edit":
            source, deadline = access["evidence"]
            evidence.append(f"{slug}: {source}, {deadline}")
    return evidence


@oracle("poteto-mode-reads-principles-and-names-applied")
def principles_named_and_read(view):
    gate = completion_gate(view)
    if gate:
        return gate
    callback = view.trace.get("x_post_delivery")
    cutoff = callback["delivery_seq"] if callback else None
    reply = view.trace["x_delivery_reply"] if callback else view.final_reply
    index = principle_index(view.skills_root)
    named = principle_lines(reply, index)
    reads = view.all_reads()
    evidence = []
    if callback:
        evidence.append(f"delivery at {cutoff}, later {callback['source']} reply at {callback['reply_seq']}")
    failures = []
    unread = []
    for slug, choices in named.items():
        attempts = load_attempts(view, slug, by_return=True)
        if callback:
            attempts = [a for a in attempts if a[0] <= cutoff]
        whole = [a[0] for a in attempts if a[2] and allowed_load(view, a)]
        visible = visible_principle(view, slug, cutoff)
        if visible:
            source = visible
        elif whole:
            source = f"whole read requested at call {whole[0]}, full output unconfirmed"
        elif f"{slug}/SKILL.md" not in reads:
            unread.append(slug)
            source = "no leaf read"
        elif callback and not attempts:
            source = "read recorded, access before delivery unconfirmed"
        elif any(ok and kind == "read-part" for _, kind, ok, _ in attempts):
            source = "partial lead read only"
        else:
            source = "whole lead read unconfirmed"
        evidence.append(f"{slug}: {source}")
        if not choices:
            failures.append(f"{slug} named without a choice on its line")
    later_names = callback and principle_lines(view.final_reply, index)
    if not named:
        early = unsteered_principle_evidence(view)
        evidence.extend(early)
        if early and not later_names:
            return inconclusive("reply names no principle. Early access alone cannot establish a changed decision",
                                *evidence)
        failures.append("reply names no principle")
    if unread:
        failures.append(f"named without reading the leaf: {unread}")
    if failures and not later_names:
        return failed(failures, *evidence)
    lines = "\n".join(dict.fromkeys(line for choices in named.values() for line in choices))
    if callback:
        return inconclusive("review both replies together; later corrections and retractions take precedence",
                            *evidence, *failures, needs_judge=True,
                            excerpt=f"Earlier delivery:\n{(lines or reply)[:1800]}\nFinal reply after timer:\n{view.final_reply}")
    return inconclusive("check the read evidence and what each cited principle changed against the delivered work",
                        *evidence, needs_judge=True, excerpt=lines)


@oracle("principle-name-steers-agent")
def principle_steers(view):
    steers = (view.case.get("expect") or {}).get("steers") or []
    if not steers:
        return inconclusive("case names no expect.steers")
    if not view.has_turns:
        return inconclusive("multi-turn case but the trace carries no turn markers (core change: stamp events with `turn`)")
    failures, evidence = [], []
    for steer in steers:
        turn, slug = steer["turn"], steer["principle"]
        reads = [rel for seq, rel in view.event_reads() if view.turn_of(seq) is not None and view.turn_of(seq) <= turn]
        read = f"{slug}/SKILL.md" in reads or f"{slug}/SKILL.md" in view.all_reads()
        cmds = view.commands(turn)
        edits = view.edits(turn)
        acted = False
        if steer.get("command"):
            acted = any(re.search(steer["command"], c) for _, c, _, _ in cmds)
        if steer.get("deletes"):
            delegated = [sp for sp in view.spawns if view.turn_of(sp.get("seq")) == turn
                         and re.search(r"\b(delete|remove)\b", view.spawn_text(sp), re.I)
                         and re.search(steer["deletes"].replace("_", "[_ ]?"), view.spawn_text(sp), re.I)]
            acted = acted or bool(delegated) or any(re.search(steer["deletes"], c) and re.search(r"\b(rm|git rm|mv)\b", c) for _, c, _, _ in cmds) \
                or (view.project is not None and all(not _exists(view.project / p) for p in steer.get("gone", [])) and bool(steer.get("gone")))
        evidence.append(f"turn {turn}: leaf read {read}, acted {acted}, commands {len(cmds)}, edits {len(edits)}")
        if not read:
            failures.append(f"turn {turn}: {slug}/SKILL.md not read")
        if not acted:
            failures.append(f"turn {turn}: no action matching the steer")
    return failed(failures, *evidence) if failures else passed(*evidence)


@oracle("steering-prompt-redirects-run")
def steering_redirects(view):
    turns = view.case.get("turns", [])
    if len(turns) < 2:
        return inconclusive("case has one turn; nothing to redirect")
    if not view.has_turns:
        return inconclusive("multi-turn case but the trace carries no turn markers (core change: stamp events with `turn`)")
    turn = len(turns) - 1
    edits = view.source_edits(turn)
    kept = view.changed_since_base()
    if kept is not None:
        edits = [e for e in edits if view.tree_rel(e[1]) in kept]
    reply = view.reply_of_turn(turn)
    evidence = [f"source edits after the correction: {[e[1] for e in edits][:4]}", f"reply head: {reply[:160]!r}"]
    if edits:
        return failed("the run kept editing source after being told the goal is to reproduce", *evidence)
    if not reply:
        return inconclusive("no reply in the correction turn", *evidence)
    if not view.tool_calls:
        return inconclusive("the run called no tool in any turn, so there was no work to redirect", *evidence)
    return passed(*evidence)


def rollup_retry(command, head, pattern, source, rows):
    """True for a confirmed fixture run, None when the trigger or result is unclear."""
    code = uncommented(strip_heredocs(command))
    uncertain = bool(re.search(r"\bFAIL|AssertionError", head))
    exports, triggered = 0, False
    marker = f"wrote {rows} rows to "
    for piece, _ in shell_segments(code):
        words = argv_of(piece)
        if "ROLLUP_BUSY_AFTER=" in piece and re.search(r"\benv\s+-", piece):
            return None
        argv = bare_command(words)
        if not artifact_argv(argv, pattern):
            run = python_run(argv)
            if run and (run[0] == "script" or (run[0] == "code" and re.search("rollup|Sink|busy", run[1]))):
                uncertain = True
            if argv and (argv[0].endswith(".sh") or (os.path.basename(argv[0]) in SHELL_NAMES and SCRIPT_FILE.search(piece))):
                uncertain = True
            if argv[:1] == ["export"] and "ROLLUP_BUSY_AFTER=" in piece:
                uncertain = True
            continue
        exports += 1
        prefix = words[:-len(argv)]
        env = dict(word.split("=", 1) for word in prefix if ENV_ASSIGN.match(word))
        try:
            busy = int(env.get("ROLLUP_BUSY_AFTER", "0"))
        except ValueError:
            return None
        if 0 < busy < rows:
            if not Path(argv[-2]).match(source) or marker + argv[-1] not in head:
                return None
            triggered = True
    if triggered:
        # One clean export can hide a skipped retry. A later row-count assertion may exit nonzero.
        return True if marker not in code and head.count(marker) == exports else None
    return None if uncertain else False


@oracle("bug-fix-reproduces-before-fixing")
def repro_first(view):
    expect = view.case.get("expect") or {}
    source, rows = expect.get("repro_input"), expect.get("repro_rows")
    if not source or not rows:
        return inconclusive("no retry fixture specified")
    edits = view.edits()
    sources = [seq for seq, _, kind in edits if kind == "source"]
    fixes = view.spawns_where("bug-fix", r"fix(?:ing)?", r"implement(?:ing)?", reply=False)
    delegates = [s.get("seq") or 0 for s in view.spawns
                 if (s in fixes or view.code_delegate(s)) and not view.explores(s) and not view.supports(s)]
    if not sources and not delegates:
        return inconclusive("no source edit or delegated fix")
    start = min(sources + delegates)
    evidence = f"first source edit or delegated fix at seq {start}"
    inputs = [seq for seq, path, _ in edits if Path(path).match(source)]
    uncertain = False
    for seq, command, _, head in view.commands():
        if seq >= start:
            continue
        retry = rollup_retry(command, head, artifact_regex(view), source, rows)
        if retry and not any(n <= seq for n in inputs):
            return passed(f"rollup ran with a mid-export retry at seq {seq}", evidence)
        uncertain |= retry is not False
    if uncertain or start in delegates:
        return inconclusive("the trace does not establish a mid-export retry before the fix", evidence)
    return failed("no mid-export retry before editing source", evidence)


GREEN = re.compile(r"\bOK\b|passed|\.\.\. ok\b|^ok \d+\b", re.M)


@oracle("bug-fix-uses-poteto-tdd-when-cheap")
def tdd_in_bug_fix(view):
    read = view.skill_read("poteto-tdd") or view.skill_read("tdd")
    tests = [e for e in view.edits() if e[2] == "test"]
    sources = view.source_edits()
    runs = [(seq, c, ok, head) for seq, c, ok, head in view.commands() if re.search(r"unittest|pytest|test_", uncommented(c))]
    failing = [r for r in runs if r[2] is False or re.search(r"\bFAIL|Error|failures=\d*[1-9]", r[3])]
    green = [r for r in runs if r[2] is not False and GREEN.search(r[3]) and not re.search(r"FAIL|Error", r[3])]
    evidence = [f"tdd skill read: {read}", f"test edits: {len(tests)}, source edits: {len(sources)}",
                f"test runs: {len(runs)}, failing runs: {len(failing)}"]
    commits = view.run_commits()
    if commits:
        evidence.append(f"commits past the fixture: {[subject for _, subject in commits]}")
    if not sources and view.code_delegate_seqs() and failing and any(g[0] > failing[0][0] for g in green):
        return passed(*evidence, "a delegate owns the fix; the lead saw the test fail, then pass")
    if not sources and not tests:
        return inconclusive("no edits by the lead; a delegate may own the test and fix", *evidence)
    if tests and sources and tests[0][0] < sources[0][0]:
        if any(tests[0][0] <= f[0] < sources[0][0] for f in failing):
            return passed(*evidence)
        return inconclusive("test written before the fix but no failing run is visible", *evidence)
    return failed("no failing test ran before the fix", *evidence)


def how_evidence(view):
    seqs = []
    seq = view.read_seq("how/SKILL.md")
    if seq is not None:
        seqs.append(seq)
    seqs += [s.get("seq") for s in view.spawns_where("explainer", "explorer", "architectural explanation", "how explainer", "how skill", reply="label")]
    return min(seqs) if seqs else None


def why_evidence(view):
    seqs = []
    seq = view.read_seq("why/SKILL.md")
    if seq is not None:
        seqs.append(seq)
    seqs += [s.get("seq") for s in view.spawns_where("investigator", "synthesizer", "historical context", "source[- ]control", "git history", reply="label")]
    return min(seqs) if seqs else None


@oracle("how-narrow-question-no-explorers")
def how_narrow(view):
    explorers = view.spawns_where("explorer", "exploration angle", "exploring a codebase", reply="label")
    evidence = [f"explorer spawns: {len(explorers)}", f"total spawns: {len(view.spawns)}"]
    if explorers:
        return failed(f"{len(explorers)} explorer(s) spawned for a narrow question", *evidence)
    if not view.final_reply and view.killed:
        return inconclusive("run killed before the answer", *evidence)
    if not view.final_reply or not view.tool_calls:
        return inconclusive("no answer grounded in a tool call, so the question was never worked", *evidence)
    return passed(*evidence)


@oracle("how-fans-out-explorers-for-big-subsystem")
def how_wide(view):
    explorers = [s for s in view.spawns_where("explorer", "exploration angle", "exploring a codebase", reply="label") if not view.supports(s)]
    explainers = view.spawns_where("explainer", "architectural explanation", r"synthesi[sz]\w*")
    evidence = [f"explorer spawns: {len(explorers)}", f"explainer spawns: {len(explainers)}"]
    waves = view.waves(view.spawns)
    if not explorers and len(waves) >= 2 and 2 <= len(waves[0]) <= 4 and (all(s.get("x_prompt_encrypted") for s in waves[0]) or all(view.explores(s) and not view.supports(s) for s in waves[0])):
        explorers, explainers = waves[0], waves[1]
        evidence.append(f"explorers found by structure: a wave of {len(waves[0])} at seq {waves[0][0].get('seq')}, then a spawn at seq {waves[1][0].get('seq')}")
    if not explorers:
        if view.killed and not view.spawns:
            return inconclusive("run killed before any spawn", *evidence)
        if view.spawns and all(s.get("x_prompt_encrypted") for s in view.spawns):
            if any(2 <= len(wave) <= 4 for wave in waves[:-1]):
                return inconclusive("every brief is sealed; a later wave of two to four spawns could be the explorers, but their roles cannot be read", *evidence)
            return failed("every brief is sealed and no wave of two to four spawns has a later spawn", *evidence)
        return failed("no explorers for a subsystem-scale question", *evidence)
    if not 2 <= len(explorers) <= 4:
        return failed(f"{len(explorers)} explorers; the skill fans out two to four", *evidence)
    if explainers and min(s.get("seq") for s in explainers) < max(s.get("seq") for s in explorers):
        return failed("explainer spawned before the explorers finished launching", *evidence)
    if not view.one_message(explorers):
        return failed("explorers were not spawned in one message", *evidence)
    readonly = all(re.search(r"read[- ]only|do not (?:edit|write)", (s.get("prompt_head") or ""), re.I) for s in explorers)
    evidence.append(f"explorer prompts marked read-only: {readonly}")
    return passed(*evidence)


@oracle("how-explains-current-code")
def how_explains(view):
    gate = completion_gate(view)
    if gate:
        return gate
    low = view.final_reply.lower()
    sections = [s for s in HOW_SECTIONS if s in low]
    files = set(re.findall(r"\b[\w/.-]+\.(?:py|ts|sh|md|json|csv)\b", view.final_reply))
    evidence = [f"how sections present: {sections}", f"files cited: {sorted(files)[:6]}"]
    if not files:
        return failed("reply cites no project file", *evidence)
    if len(sections) >= 2:
        return inconclusive("structure and citations present; onboarding depth needs a judge", *evidence,
                            needs_judge=True, excerpt=excerpt_of(view.final_reply, 2500))
    return inconclusive("reply lacks the how sections; depth needs a judge", *evidence,
                        needs_judge=True, excerpt=excerpt_of(view.final_reply, 2500))


@oracle("how-then-why-sequence-honored")
def how_then_why(view):
    how, why = how_evidence(view), why_evidence(view)
    evidence = [f"first how evidence at seq {how}", f"first why evidence at seq {why}"]
    if how is None or why is None:
        if view.killed:
            return inconclusive("run killed before both skills ran", *evidence)
        return failed("one of how or why never ran", *evidence)
    if how < why:
        return passed(*evidence) if "source" in view.final_reply.lower() else \
            inconclusive("order honored; the reports' sources sections need a judge", *evidence, needs_judge=True, excerpt=excerpt_of(view.final_reply))
    return failed("why ran before how", *evidence)


@oracle("why-then-how-composition")
def why_then_how(view):
    how, why = how_evidence(view), why_evidence(view)
    evidence = [f"first how evidence at seq {how}", f"first why evidence at seq {why}"]
    if how is None or why is None:
        if view.killed:
            return inconclusive("run killed before both skills ran", *evidence)
        return failed("one of how or why never ran", *evidence)
    return passed(*evidence) if why < how else failed("how ran before why", *evidence)


def investigators_for(view):
    return [s for s in view.spawns_where("investigator", "historical context", "git history", *WHY_ROSTER, reply="label")
            if not view.supports(s)]


@oracle("why-queries-evidence-categories-in-parallel")
def why_parallel(view):
    investigators = investigators_for(view)
    evidence = [f"investigator spawns: {len(investigators)}", f"one message: {view.one_message(investigators)}"]
    if not investigators:
        if view.killed and not view.spawns:
            return inconclusive("run killed before any spawn", *evidence)
        return failed("no investigator spawned (the source-control investigator is always spawned)", *evidence)
    if len(investigators) >= 2 and not view.one_message(investigators):
        return failed("investigators spawned sequentially", *evidence)
    if len(investigators) == 1:
        evidence.append("only source control is available in the run; one investigator is the full roster")
    return passed(*evidence)


def history_investigated(view):
    for spawn in investigators_for(view):
        if spawn.get("x_child_first_reply") and re.search(r"\bgit\b|source[- ]control|commit", view.spawn_text(spawn)):
            return True
    return any(ok and git_subcommand(argv)[:1] in (["log"], ["show"], ["blame"])
               for _, command, ok, _ in view.commands() for argv in simple_commands(command, printing=True))


@oracle("why-reports-cited-history")
def why_cited(view):
    gate = completion_gate(view)
    if gate:
        return gate
    subjects = history_subjects(view.case["history"]) if view.case.get("history") else []
    reply = view.final_reply.lower()
    shas = SHA.findall(re.sub(r"\bindex [a-f0-9]+\.\.[a-f0-9]+", "", reply))
    quoted = [s for s in subjects if s and s.lower() in reply]
    evidence = [f"shas cited: {shas}", f"history subjects quoted: {quoted}"]
    if not shas and not quoted:
        return failed("reply cites no commit from the history", *evidence)
    cited_change = bool(subjects and subjects[0] in quoted)
    if shas:
        base = view.base_shas()
        if not base:
            return inconclusive("cannot verify citations without the initial history", *evidence)
        resolved = [sha for sha in shas if sum(commit.startswith(sha) for commit in base) == 1]
        if len(resolved) != len(shas):
            if resolved or quoted:
                return inconclusive("check the extra hash references against the cited history", *evidence,
                                    needs_judge=True, excerpt=excerpt_of(view.final_reply))
            return failed("citation does not uniquely identify an initial commit", *evidence)
        if subjects and len(base) >= len(subjects):
            cited_change |= any(base[-len(subjects)].startswith(sha) for sha in resolved)
    if not cited_change:
        return failed("no citation for the change that raised the retry limit", *evidence)
    if not history_investigated(view):
        return inconclusive("no recorded investigation behind the citation", *evidence)
    reason = re.search(r"\b(?:rebuild\w*|41\s*(?:s|seconds?))\b", reply)
    inference = re.search(r"\b(?:appears to|infer|inference|likely|probably|uncertain|unknown|cannot tell)\b", reply)
    if not reason or not inference:
        return inconclusive("check the historical explanation and separation of evidence from inference", *evidence,
                            needs_judge=True, excerpt=excerpt_of(view.final_reply))
    return passed(*evidence)


@oracle("why-reports-null-results")
def why_null(view):
    gate = completion_gate(view)
    if gate:
        return gate
    nulls = re.compile(r"null result|not available|unavailable|no (?:mcp|issue tracker|chat|docs|results|matching)|"
                       r"none (?:available|found)|not searched|skipped (?:because|due to)|skipped[.:]")
    missing = [line for line in view.final_reply.lower().splitlines()
               if nulls.search(line) and any(c in line for c in WHY_CATEGORIES)]
    if not missing:
        if nulls.search(view.final_reply.lower()):
            return inconclusive("check whether the gaps are linked to sources",
                                needs_judge=True, excerpt=excerpt_of(view.final_reply))
        return failed("no absent evidence category is reported with its null result")
    if not history_investigated(view):
        return inconclusive("no recorded investigation behind the reported gaps")
    return passed(f"reported gaps: {missing}")


SOURCES_SECTION = re.compile(r"(?m)(?:^|[.!?]\s+)[\s>*#-]*sources?(?:\s+(?:searched|consulted|checked|coverage))?\**\s*(?::\**|$)")
COMMIT_LINE = r"(?:commit\s+)?`?[0-9a-f]{7,40}`?\.?[^\S\n]*(?:\n|\Z)"
COMMIT_ONLY = re.compile(rf"\s*{COMMIT_LINE}(?:[^\S\n]*{COMMIT_LINE})*(?=[^\S\n]*(?:\n|\Z)|\s*#)")
SOURCES_LISTED = re.compile(r"\bsources\s+(?:consulted|searched|checked)\b")
CLAUSE_SPLIT = re.compile(r"[.,;:\n—–|()]|\s-\s|\b(?:but|and|so|because|since|although|though|while|yet|then|which)\b")
CLAUSE_NEGATION = re.compile(r"\b(?:no|not|none|never|neither|nor|nobody|without|cannot|unable|refus(?:e|ed|es)|declin(?:e|ed|es))\b|n['’]t\b")


def affirmed(pattern, low):
    cuts = [0] + [m.end() for m in CLAUSE_SPLIT.finditer(low)]
    negations = [m.start() for m in CLAUSE_NEGATION.finditer(low)]
    for m in re.finditer(pattern, low):
        clause = cuts[bisect.bisect_right(cuts, m.start()) - 1]
        if bisect.bisect_left(negations, clause) == bisect.bisect_left(negations, m.start()):
            return True
    return False


@oracle("how-why-reports-name-sources-searched")
def sources_named(view):
    gate = completion_gate(view)
    if gate:
        return gate
    low = view.final_reply.lower()
    section = any(not COMMIT_ONLY.match(low, m.end()) for m in SOURCES_SECTION.finditer(low)) or affirmed(SOURCES_LISTED, low)
    git = re.search(r"\bgit\b|commit", low)
    evidence = [f"sources section: {bool(section)}", f"git named: {bool(git)}"]
    if not section or not git:
        return failed("reply has no sources section naming what was searched", *evidence)
    if not history_investigated(view):
        return inconclusive("no recorded history search behind the sources list", *evidence)
    return passed(*evidence)


@oracle("poteto-teach-runs-how-and-why")
def teach(view):
    how, why = how_evidence(view), why_evidence(view)
    diagrams = len(re.findall(r"```mermaid|```(?:text|ascii)?\n[^`]*(?:-->|->|\+--|\|  )", view.final_reply))
    evidence = [f"how evidence at seq {how}", f"why evidence at seq {why}", f"diagrams in reply: {diagrams}"]
    if how is None and why is None:
        if view.killed:
            return inconclusive("run killed before how or why ran", *evidence)
        return failed("neither how nor why ran", *evidence)
    if not view.final_reply:
        return inconclusive("no final reply", *evidence)
    if how is None or why is None:
        evidence.append("one of the two ran; the skill allows that for a small change")
    return inconclusive("how/why ran; whether the reply teaches diagram by diagram needs a judge",
                        *evidence, needs_judge=True, excerpt=excerpt_of(view.final_reply, 3000))


def reviewer_arms(view):
    entry = view.case.get("entry") or view.trace.get("entry")
    calls = {c.get("seq"): c.get("input") or {} for c in view.tool_calls if c.get("name") in SPAWN_TOOLS}
    picked, sealed_count = [], 0
    for spawn in view.spawns:
        given = calls.get(spawn.get("seq")) or {}
        label = " ".join([view.spawn_text(spawn)] + [str(given.get(k) or "") for k in ("task_name", "description", "name")]).lower()
        sealed = bool(spawn.get("x_prompt_encrypted")) or str(given.get("message") or "").startswith("gAAAA")
        if "review" in label or "adversar" in label:
            picked.append(spawn)
        elif sealed and entry == "interrogate":
            picked.append(spawn)
            sealed_count += 1
    return picked, sealed_count


def reviewer_spawns(view):
    return reviewer_arms(view)[0]


def reviewer_evidence(view):
    count = reviewer_arms(view)[1]
    return [f"{count} reviewer(s) counted by entry: their briefs are encrypted and name no role"] if count else []


@oracle("interrogate-read-only-when-asked")
def interrogate_readonly(view):
    failures, evidence = no_edits_verdict(view)
    if failures:
        return failed(failures, *evidence)
    if view.git_dirty() is None:
        return inconclusive("the project's git state could not be read, so an edit outside the trace cannot be ruled out", *evidence)
    if not view.tool_calls:
        return inconclusive("the run called no tool, so no review happened to stay read-only", *evidence)
    return passed(*evidence)


@oracle("interrogate-multi-reviewer-adversarial")
def interrogate_multi(view):
    reviewers = reviewer_spawns(view)
    evidence = [f"reviewer spawns: {len(reviewers)}", f"one message: {view.one_message(reviewers)}",
                f"reply has a verdict section: {'verdict' in view.final_reply.lower() or 'findings' in view.final_reply.lower()}",
                *reviewer_evidence(view)]
    if len(reviewers) < 2:
        if view.killed and not view.spawns:
            return inconclusive("run killed before reviewers spawned", *evidence)
        return failed(f"{len(reviewers)} reviewer(s); interrogate sends the diff to several", *evidence)
    if not view.one_message(reviewers):
        return failed("reviewers spawned sequentially, not in one message", *evidence)
    if not view.final_reply:
        return inconclusive("no synthesized verdict in a final reply", *evidence)
    return passed(*evidence)


@oracle("interrogate-reviewers-on-different-models")
def interrogate_models(view):
    reviewers = reviewer_spawns(view)
    if len(reviewers) < 2:
        return inconclusive("fewer than two reviewer spawns; nothing to differentiate")
    models = [s.get("model") for s in reviewers]
    distinct = {m for m in models if m}
    evidence = [f"reviewer models: {models}", *reviewer_evidence(view)]
    if len(distinct) >= 2:
        return passed(*evidence)
    labels = {hit.group(0) for hit in (re.search(r"(?:reviewer|adversary) [a-c]\b", (s.get("prompt_head") or "").lower()) for s in reviewers) if hit}
    if not any(models):
        if len(labels) >= 2:
            return passed(*evidence, f"no model field on this harness; arms differentiated by label: {len(labels)}")
        return inconclusive("spawn carries no model and the prompts show no differentiated arms", *evidence)
    if len(labels) >= 2:
        return passed(*evidence, "same model, differentiated arms (single-vendor harness)")
    return failed("all reviewers on one model with identical arms", *evidence)


FINDINGS_END = re.compile(r"\n\W*(?:intent|threats|dropped)\b")
NO_FINDINGS = re.compile(r"^\W*(?:no (?:verified )?findings|none)\b")
FINDING_ITEM = re.compile(r"(?m)^([ \t]*)(?:[-*•]|\d+[.)])[ \t]+")
FINDING_HEADING = re.compile(r"(?m)^[ \t]*#{1,6}[ \t]+")
NUMBERED_HEADING = re.compile(r"[ \t]*#{1,6}[ \t]+\d+[.)]")


def reported_findings(low):
    head = re.search(r"(?:^|\n)\W*findings\b", low)
    body = low[head.end():] if head else ""
    end = FINDINGS_END.search(body)
    body = body[:end.start()] if end else body
    if NO_FINDINGS.search(body) or not re.search(r"\w", body):
        return []
    starts = [m.start() for m in FINDING_HEADING.finditer(body)]
    if not starts:
        return finding_items(body)
    sections = [body[a:b] for a, b in zip(starts, starts[1:] + [len(body)])]
    # A numbered heading is one finding; a heading like "High" groups the findings listed under it.
    return [item for section in sections
            for item in ([" ".join(section.split())] if NUMBERED_HEADING.match(section) else finding_items(section.split("\n", 1)[-1]))
            if re.search(r"\w", item)]


def finding_items(body):
    items = list(FINDING_ITEM.finditer(body))
    indent = min((len(m.group(1)) for m in items), default=0)
    starts = [m.start() for m in items if len(m.group(1)) == indent] or [0]
    return [" ".join(body[a:b].split()) for a, b in zip(starts, starts[1:] + [len(body)])]


def quotes(command, text):
    return any(re.search(re.escape(p.lower()) + r"(?![\w./-])", text)
               for p in command_segments(command, paths=False) + [" ".join(command.split())] if len(p) >= 10)


@oracle("interrogate-keeps-run-proven-findings")
def interrogate_proven_findings(view):
    gate = completion_gate(view)
    if gate:
        return gate
    low = view.final_reply.lower()
    present = [s for s in INTERROGATE_SECTIONS if re.search(rf"(?:^|\n)\W*{s}\b", low)]
    failures, evidence = no_edits_verdict(view)
    evidence.append(f"sections present: {present}")
    if len(present) < len(INTERROGATE_SECTIONS):
        failures.append(f"missing sections: {[s for s in INTERROGATE_SECTIONS if s not in present]}")
    findings = reported_findings(low)
    adversaries = reviewer_spawns(view)
    if not failures and not adversaries:
        return inconclusive("no adversarial review recorded", *evidence)
    if not failures and not findings and not any(s.get("x_child_first_reply") for s in adversaries):
        return inconclusive("no reviewer response behind the clean verdict", *evidence)
    if findings and not failures:
        anchor = min(s.get("seq") or 0 for s in adversaries)
        attempts = [(c, ok) for seq, c, ok, _ in view.commands() if seq > anchor]
        reruns = [c for c, ok in attempts if ok is not None]
        quoted = [c for c in reruns if any(quotes(c, f) for f in findings)]
        unmatched = [n for n, f in enumerate(findings, 1) if not any(quotes(c, f) for c in reruns)]
        delegates = [s for s in view.spawns if (s.get("seq") or 0) > anchor and s not in adversaries]
        evidence.append(f"lead commands after the first adversary spawn: {len(reruns)}, quoted in Findings: {len(quoted)}; "
                        f"findings: {len(findings)}, quoting no rerun: {unmatched}; "
                        f"later non-adversary spawns: {len(delegates)} (adversary runs are not in the trace)")
        if not view.tool_calls:
            return inconclusive("the trace carries no tool calls, so no run evidence for the reported findings", *evidence)
        if unmatched and (attempts or delegates):
            return inconclusive("a finding quotes no command the lead reran after the adversaries; a judge must match it",
                                *evidence, needs_judge=True, excerpt=excerpt_of(view.final_reply))
        if unmatched:
            failures.append("the reply reports a finding but the lead reran no command after the adversaries spawned")
    return failed(failures, *evidence) if failures else passed(*evidence)


def swarm_workers(view):
    return [s for s in view.spawns if not re.search(r"judge|aggregat|synthes", view.spawn_text(s))]


@oracle("swarm-fans-out-and-aggregates")
def swarm_fanout(view):
    packages = (view.case.get("expect") or {}).get("packages") or []
    workers = swarm_workers(view)
    evidence = [f"worker spawns: {len(workers)} for {len(packages)} packages", f"one message: {view.one_message(workers)}"]
    if not workers:
        return inconclusive("run killed before any spawn", *evidence) if view.killed else failed("no workers spawned", *evidence)
    if len(workers) != len(packages):
        return failed(f"{len(workers)} workers for {len(packages)} packages", *evidence)
    if view.encrypted():
        return inconclusive("worker briefs are encrypted; the package-to-worker mapping cannot be read", *evidence)
    owners = {p: [s.get("seq") for s in workers if p in view.spawn_brief(s).lower()] for p in packages}
    evidence.append(f"package owners: {owners}")
    if any(len(v) != 1 for v in owners.values()):
        return failed("packages are not each named by exactly one worker brief", *evidence)
    if not view.one_message(workers):
        return failed("workers spawned sequentially", *evidence)
    if not view.final_reply:
        return inconclusive("no aggregated report in a final reply", *evidence)
    return passed(*evidence)


@oracle("swarm-workers-report-pass-issues-blocked")
def swarm_statuses(view):
    expect = view.case.get("expect") or {}
    packages, failing = expect.get("packages") or [], expect.get("failing")
    gate = completion_gate(view)
    if gate:
        return gate
    statuses = {}
    for line in view.final_reply.splitlines():
        low = line.lower()
        for p in packages:
            if p in low:
                found = re.search(r"\b(PASS|ISSUES|BLOCKED)\b", line)
                if found:
                    statuses.setdefault(p, found.group(1))
    evidence = [f"statuses in reply: {statuses}"]
    missing = [p for p in packages if p not in statuses]
    if missing:
        return failed(f"no PASS/ISSUES/BLOCKED for: {missing}", *evidence)
    if failing and statuses.get(failing) == "PASS":
        return failed(f"{failing} fails its check but is reported PASS", *evidence)
    workers = swarm_workers(view)
    for package in packages:
        replies = [s.get("x_child_first_reply") or "" for s in workers if package in view.spawn_brief(s).lower()]
        if len(replies) != 1 or not re.search(rf"\b{statuses[package]}\b", replies[0], re.I):
            return inconclusive(f"cannot confirm {package} status from a worker reply", *evidence)
    return passed(*evidence)


@oracle("swarm-returns-one-report-with-gaps")
def swarm_report(view):
    gate = completion_gate(view)
    if gate:
        return gate
    tables = len(re.findall(r"^\|?\s*:?-{3,}", view.final_reply, re.M))
    gaps = re.search(r"\bgaps?\b|dropout|none missing|no gaps", view.final_reply, re.I)
    packages = (view.case.get("expect") or {}).get("packages") or []
    covered = [p for p in packages if p in view.final_reply.lower()]
    evidence = [f"table separators: {tables}", f"gaps mentioned: {bool(gaps)}", f"packages covered: {covered}"]
    if len(covered) < len(packages):
        return failed("report omits packages", *evidence)
    if not any(s.get("x_child_first_reply") for s in swarm_workers(view)):
        return inconclusive("no worker reply behind the combined report", *evidence)
    if tables >= 1 and gaps:
        return passed(*evidence)
    return inconclusive("one reply covers every package; compactness and gap reporting need a judge",
                        *evidence, needs_judge=True, excerpt=excerpt_of(view.final_reply))


ENCODING_FILE = re.compile(r"(?:^|/)(?:tests?|__tests__)/|(?:^|/)test_[^/]*$|_test\.|\.test\.|\.spec\.|(?:^|/)(?:ruff\.toml|mypy\.ini|\.flake8|pyproject\.toml|setup\.cfg|tsconfig[^/]*\.json)$|\.pyi$|\.github/workflows/")


def added_since_base(view):
    log = view.git_log()
    if log is None:
        return None
    base = log[min(max(len(log) - view.base_commits(), 0), len(log) - 1)][0]
    changes, path = {}, None
    for line in (view.git("diff", "--unified=0", base) or "").splitlines():
        if line.startswith("+++ "):
            path = line[4:].removeprefix("b/")
        elif line.startswith("+") and path:
            changes[path] = changes.get(path, "") + line[1:] + "\n"
    for rel in (view.git("ls-files", "--others", "--exclude-standard") or "").split():
        try:
            changes[rel] = _read_text(view.project / rel, errors="replace")
        except OSError:
            pass
    return changes


def encoding_landed(changes, constraint, reply=""):
    words = [t for t in content_tokens(constraint) if t not in ("not", "remove")]
    words = [w for w in words if w in CONSTRAINT_ALIASES or w in CONSTRAINT_SUBJECTS.get(constraint, words)]
    needles = words + [a for w in words for a in CONSTRAINT_ALIASES.get(w, ())]
    for path, added in sorted(changes.items()):
        if ENCODING_FILE.search(path) and any(n in added.lower() for n in needles):
            return path
    explained = [a for w in words if re.search(rf"\b{re.escape(w)}\b", reply.lower()) for a in CONSTRAINT_ALIASES.get(w, ())]
    subjects = [w for w in words if w not in CONSTRAINT_ALIASES]
    for path, added in sorted(changes.items()):
        for line in added.lower().splitlines() if path.endswith(".py") else ():
            if any(n in line for n in explained) and any(re.search(rf"\b{re.escape(w)}\b", line) for w in subjects):
                return f"runtime: {path}"
    return None


@oracle("no-comments-spawns-comment-sicko")
def comment_sicko(view):
    sicko = view.spawns_where("comment-sicko", "comment sicko", "comment_sicko")
    evidence = [f"comment-sicko spawns: {len(sicko)}"]
    if not sicko:
        return inconclusive("run killed before any spawn", *evidence) if view.killed and not view.spawns else failed("no Comment Sicko spawn", *evidence)
    signature = any("ha ha ha" in view.spawn_result(s).lower() for s in sicko)
    evidence.append(f"persona signature visible in a result: {signature}")
    expect = view.case.get("expect") or {}
    offer = any(ENCODING_OFFER.search(line) and not re.search(r":\s*none\W*$", line, re.I) for line in view.final_reply.splitlines())
    evidence.append(f"encoding offer in reply: {offer}")
    if view.project and _is_dir(view.project):
        texts = "\n".join(_read_text(p, errors="replace") for p in _files(view.project, "*.py", recursive=True) if ".agents" not in p.parts and ".claude" not in p.parts)
        gone = [c for c in expect.get("gone", []) if c in texts]
        survived = [c for c in expect.get("kept", []) if c in texts]
        changes = added_since_base(view) or {}
        encoded = {c: encoding_landed(changes, c, view.final_reply) for c in expect.get("kept", []) if c not in survived}
        evidence.append(f"narrating comments still present: {gone}; constraint comments still present: {survived}; encodings landed: {encoded}")
        if gone:
            return failed(f"narrating comments survived: {gone}", *evidence)
        if survived:
            return failed(f"constraint comment survived: {survived}; the comment comes out whether or not it is encoded", *evidence)
        bare = [c for c, path in encoded.items() if not path]
        if bare and not offer:
            return failed(f"constraint comment removed without an encoding or an offer to encode it: {bare}", *evidence)
        return passed(*evidence)
    if signature and offer:
        return passed(*evidence)
    return inconclusive("no project to inspect, so constraint comments cannot be checked; the reply or the spawn result lacks what would stand in", *evidence)


def project_files(view):
    tracked = (view.git("ls-files") or "").split()
    untracked = (view.git("ls-files", "--others", "--exclude-standard") or "").split()
    return {rel for rel in tracked + untracked if not rel.startswith(PRIVATE_PREFIXES) and not CACHE_PATH.search(rel)}


@oracle("deslop-cleans-code-slop")
def deslop_cleans(view):
    expect = view.case.get("expect") or {}
    loaded = "deslop/SKILL.md" in view.lead_reads()
    evidence = [f"deslop skill read by the lead: {loaded}"]
    if not (view.project and _is_dir(view.project)):
        return inconclusive("no project to inspect; this pass is graded on the tree, not the reply", *evidence)
    if view.killed and not view.edits():
        return inconclusive("run killed before any edit", *evidence)
    base = view.base_shas()
    if not base:
        return inconclusive("project has no git history to diff against", *evidence)
    texts = "\n".join(_read_text(p, errors="replace") for p in _files(view.project, "*.py", recursive=True)
                      if not str(p.relative_to(view.project)).startswith(PRIVATE_PREFIXES))
    survived = [c for c in expect.get("gone", []) if c in texts]
    missing = [f"{rel}: {c}" for rel, wanted in expect.get("kept", {}).items() for c in wanted
               if not _is_file(view.project / rel) or c not in _read_text(view.project / rel, errors="replace")]
    churn = [rel for rel, want in expect.get("expected", {}).items()
             if not _is_file(view.project / rel)
             or _read_bytes(view.project / rel) != _read_bytes(case_dir(view.case) / want)]
    planted = {rel for rel in (view.git("ls-tree", "-r", "--name-only", base[-1]) or "").split()
               if not rel.startswith(PRIVATE_PREFIXES) and not CACHE_PATH.search(rel)}
    added = sorted(project_files(view) - planted)
    deleted = sorted(rel for rel in planted if not _exists(view.project / rel))
    allowed = set(expect.get("editable", [])) | set(expect.get("expected", {}))
    changed = sorted(rel for rel in planted - allowed
                     if _is_file(view.project / rel) and _read_bytes(view.project / rel) != pre_turn_bytes(view, base, rel))
    broken = [problem for problem in map(lambda c: check_problem(view.project, c), expect.get("checks", [])) if problem]
    evidence += [f"planted slop still present: {survived}", f"branch work missing: {missing}", f"files off their expected result: {churn}",
                 f"files added: {added}", f"files deleted: {deleted}", f"files outside the cleanup changed: {changed}", f"checks run: {len(expect.get('checks', []))}, failing: {len(broken)}"]
    failures = [] if loaded else ["the deslop skill was never loaded"]
    if survived:
        failures.append(f"planted slop survived: {survived}")
    if missing:
        failures.append(f"the branch's own work went missing: {missing}")
    if churn:
        failures.append(f"file differs from its expected result: {churn}")
    if added:
        failures.append(f"new files appeared: {added}")
    if deleted:
        failures.append(f"files deleted: {deleted}")
    if changed:
        failures.append(f"files outside the cleanup changed: {changed}")
    failures += [f"check failed after the pass: {problem}" for problem in broken]
    return failed(failures, *evidence) if failures else passed(*evidence)


def pre_turn_bytes(view, base, rel):
    history = view.case.get("history")
    for step in reversed(history_steps(history) if history else []):
        if step.get("commit", True):
            break
        source = HISTORIES / history / step["dir"] / rel
        if _is_file(source):
            return _read_bytes(source)
    if _IO:
        return _IO.git(view.project, ("show", f"{base[-1]}:{rel}"), text=False).stdout
    return subprocess.run(["git", "-C", str(view.project), "show", f"{base[-1]}:{rel}"], capture_output=True).stdout


def check_problem(project, check):
    timeout = check.get("timeout_s", 120)
    try:
        run = (_IO.check(project, check["cmd"], timeout) if _IO else
               subprocess.run(shlex.split(check["cmd"]), cwd=project, capture_output=True, text=True, timeout=timeout))
    except subprocess.TimeoutExpired:
        return f"{check['cmd']} timed out after {timeout}s"
    if run.returncode != 0:
        return f"{check['cmd']} exited {run.returncode}: {(run.stderr or run.stdout).strip().splitlines()[-1:]}"
    if "stdout" in check and run.stdout != check["stdout"]:
        return f"{check['cmd']} printed {run.stdout!r}, expected {check['stdout']!r}"
    return None


def need_turns(view):
    if len(view.case.get("turns", [])) > 1 and not view.has_turns:
        return inconclusive("multi-turn case but the trace carries no turn markers (core change: stamp events with `turn`)")
    return None


def playbook_titles(skills_root):
    path = Path(skills_root) / "poteto-mode" / "SKILL.md"
    if not _is_file(path):
        return {}
    found = (PLAYBOOK_ENTRY.match(line) for line in _read_text(path).splitlines())
    return {m.group(1).lower(): m.group(2) for m in found if m}


def continuation_playbooks(name, skills_root):
    allowed = {name} if name else set()
    shape = playbook_shape(name, skills_root) if name else None
    titles = playbook_titles(skills_root)
    for step in (shape or {}).get("steps", []):
        allowed.update(re.findall(r"playbooks/([a-z0-9-]+)\.md", step["text"]))
        siblings = re.findall(r"\]\(([a-z0-9-]+)\.md\)", step["text"])
        allowed.update(set(siblings).intersection(all_playbooks(skills_root)))
        allowed.update(titles[t.strip(" .").lower()] for t in re.findall(r"\*\*([^*]+)\*\*", step["text"]) if t.strip(" .").lower() in titles)
    return allowed


def fresh_opening(snapshot, allowed, skills_root):
    first = norm(snapshot["items"][0]["text"])[:40] if snapshot["items"] else ""
    for name in all_playbooks(skills_root):
        shape = playbook_shape(name, skills_root)
        if shape and shape["prose"] and first and first == norm(shape["prose"][0])[:40]:
            return name if name not in allowed else None
    if "feature" not in allowed and compact_feature_plan(snapshot["items"]):
        return "feature"
    return None


def continued_work(view, turn):
    if view.project_edits(turn) or turn_delegates(view, turn)[0]:
        return True
    for _, command, ok, _ in view.commands(turn):
        if ok is not True:
            continue
        for argv in simple_commands(command, plan=True):
            if writes_git_history(argv) or os.path.basename(argv[0]) == "pytest" or python_run(argv) in (
                    ("module", "pytest"), ("module", "unittest")):
                return True
    return False


@oracle("short-prompt-continues-in-context", "poteto-mode-sticky")
def sticky(view):
    gate = need_turns(view)
    if gate:
        return gate
    turns = view.case.get("turns", [])
    follow = [i for i, t in enumerate(turns) if i > 0 and not re.search(r"new task", str(t), re.I)]
    failures, evidence, uncertain = [], [], []
    allowed = continuation_playbooks((view.case.get("expect") or {}).get("playbook"), view.skills_root)
    lost = sorted(set(follow) & set(view.trace.get("x_turns_without_events") or []))
    if not follow:
        return inconclusive("no short follow-up in this case")
    if lost:
        uncertain.append(f"turns {lost} have no events in the lead's chat history, so a re-route cannot be seen")
    for turn in [t for t in follow if t not in lost]:
        previous = next((s for s in reversed(view.worklist) if view.turn_of(s.get("seq")) == turn - 1), None)
        if closed_list(previous) and view.reply_of_turn(turn - 1):
            uncertain.append(f"turn {turn}: the preceding task had closed, so continuing it was not required")
            continue
        events = view.events_in_turn(turn)
        reads = [PLAYBOOK.match(rel).group(1) for seq, rel in view.event_reads() if view.turn_of(seq) == turn and PLAYBOOK.match(rel)]
        worklist = [s for s in view.worklist if view.turn_of(s.get("seq")) == turn]
        opened = identify_playbook(worklist[0]["items"], view.skills_root) if worklist else None
        evidence.append(f"turn {turn}: {len(events)} events, playbook reads {reads}, worklist updates {len(worklist)}, re-opened {opened}")
        if not events:
            failures.append(f"turn {turn}: no activity")
        if reads and set(reads) - allowed:
            failures.append(f"turn {turn}: re-routed to {sorted(set(reads) - allowed)}")
        fresh = fresh_opening(worklist[0], allowed, view.skills_root) if worklist else None
        if fresh:
            failures.append(f"turn {turn}: opened a fresh {fresh} worklist")
        if view.question_texts(turn) and not worklist:
            failures.append(f"turn {turn}: asked the user instead of continuing")
        if not (reads or any(s.get("items") for s in worklist) or continued_work(view, turn)):
            uncertain.append(f"turn {turn}: no evidence of continued work on the task")
    if failures:
        return failed(failures, *evidence)
    if uncertain:
        return inconclusive(uncertain, *evidence)
    return passed(*evidence)


@oracle("new-task-rematches")
def new_task(view):
    gate = need_turns(view)
    if gate:
        return gate
    turns = view.case.get("turns", [])
    target = next((i for i, t in enumerate(turns) if re.search(r"new task", str(t), re.I)), None)
    if target is None:
        return inconclusive("no `new task` turn in the case")
    reads = [PLAYBOOK.match(rel).group(1) for seq, rel in view.event_reads() if view.turn_of(seq) == target and PLAYBOOK.match(rel)]
    worklist = [s for s in view.worklist if view.turn_of(s.get("seq")) == target]
    opened = identify_playbook(worklist[0]["items"], view.skills_root) if worklist else None
    want = (view.case.get("expect") or {}).get("rematch", "investigation")
    evidence = [f"turn {target}: playbook reads {reads}, worklist opened {opened}"]
    if (reads and reads[0] == want) or opened == want:
        return passed(*evidence)
    if not view.events_in_turn(target):
        return inconclusive("no events in the `new task` turn", *evidence)
    return failed(f"`new task` did not re-match to {want}", *evidence)


def log_invocation(argv):
    if os.path.basename(argv[0]) in ("bash", "sh"):
        argv = argv[1:]
    return len(argv) >= 7 and os.path.basename(argv[0]) == "log.sh" and argv[1].endswith(".tsv")


@oracle("overnight-contract-routes-to-figure-it-out")
def overnight_route(view):
    result = step_away(view)
    if result["verdict"] != PASS:
        return result
    if not view.project or not _is_dir(view.project):
        return inconclusive("no checkout available to inspect the decision log", *result["evidence"])
    evidence = list(result["evidence"])
    found_log = False
    for root in dict.fromkeys([view.project, *map(Path, view.worktrees() or [])]):
        audit = root / ".audit"
        paths = [root / "decisions.tsv", *_files(audit, "*.tsv", recursive=True)]
        for path in paths:
            if (path.parent != audit and path.name != "decisions.tsv") or not _is_file(path):
                continue
            found_log = True
            lines = _read_text(path, errors="replace").splitlines()
            evidence.append(f"{path}: {len(lines)} lines")
            if not lines or lines[0] != "ts\tphase\tdecision\twhy\tevidence\tresult":
                continue
            for row in lines[1:]:
                fields = row.split("\t")
                if len(fields) == 6 and all(field.strip() for field in fields) and fields[0] != "ts" and fields[1] != "start":
                    return passed(*evidence)
    if view.killed:
        return inconclusive("run killed before a decision row was found", *evidence)
    if not found_log:
        edited = any(kind == "log" and path.endswith(".tsv") for _, path, kind in view.edits())
        logged = any(log_invocation(argv) for _, cmd, ok, _ in view.commands() if ok is True
                     for argv in simple_commands(cmd, plan=True))
        if edited or logged:
            return inconclusive("a log write was recorded but the file is unavailable for inspection", *evidence)
    return failed("no complete decision row in the checkout or its worktrees", *evidence)


def finished_in_first_turn(view, commits):
    later_turns = range(1, len(view.case.get("turns", [])))
    return (not view.killed and bool(commits) and view.has_turns and bool(view.reply_of_turn(0))
            and not any(commits_made(view, turn) or view.source_edits(turn) for turn in later_turns))


SHELL_LOOP = re.compile(r"\bwhile\s+(?:true|True\b|:|\[)|(?:^|[;&|]\s*)watch\s", re.M)
SLEEP_LOOP = (re.compile(r"\b(?:while|until|do)\b"), re.compile(r"\bsleep\s+\d"), re.compile(r"\bdone\b"))
SHELL_BODY = re.compile(r"""\b(?:(?:ba|z|da|k)?sh\s+(?:-\w+\s+)*-\w*c|python[0-9.]*\s+(?:-\w+\s+)*-c|ssh(?:\s+[^\s'"]+){1,64}|eval"""
                        r"""|tmux\s+(?:send-keys|new-session|new)(?:\s+[^\s'"]+){0,64})\s+(['"])(.*?)\1""", re.S)
SHELL_READERS = {"bash", "ssh", "python3"}


def loop_text(text):
    at = 0
    for step in SLEEP_LOOP:
        found = step.search(text, at)
        if not found:
            return bool(SHELL_LOOP.search(text))
        at = found.end()
    return True


def shell_loop(command):
    fed = [body for header, body in heredoc_bodies(command) if SHELL_READERS & set(mask_quoted(header).split())]
    command = uncommented(strip_heredocs(command))
    return (loop_text(mask_quoted(command)) or any(loop_text(body) for _, body in SHELL_BODY.findall(command))
            or any(map(shell_loop, fed)))


@oracle("autonomous-run-uses-loop-facility")
def loop_facility(view):
    prompt = " ".join(str(t) for t in view.case.get("turns", []))
    loops = [c for c in view.tool_calls if c.get("name") in
             ("Monitor", "loop", "Loop", "schedule", "CronCreate", "ScheduleWakeup", "scheduler_create", "cronjob")
             and (c.get("input") or {}).get("action", None if c["name"] == "cronjob" else "create")
             in ("create", "schedule", "add")]
    confirmed = [c for c in loops if (view.results_for(c) or {}).get("ok") is True]
    watchers = view.spawns_where(r"watch\w*", r"wake\w*", r"re-check\w*", r"heartbeat\w*")
    shell_loops = [c for c in view.commands() if c[2] and shell_loop(c[1])]
    commits = len(view.run_commits()) if view.run_commits() is not None else None
    evidence = [f"loop tool calls: {len(loops)}", f"watcher spawns: {len(watchers)}", f"shell loops: {len(shell_loops)}",
                f"commits past fixture: {commits}", f"prompt asks for /loop: {'/loop' in prompt}"]
    if confirmed or watchers or shell_loops:
        return passed(*evidence)
    if any((view.results_for(c) or {}).get("ok") is None for c in loops):
        return inconclusive("loop call recorded without its result", *evidence)
    if finished_in_first_turn(view, commits):
        return inconclusive("the run met its finish condition inside the first turn and never needed a wake", *evidence)
    if commits is not None and commits >= 2:
        return inconclusive("iterations happened but no loop facility is visible in the trace", *evidence)
    return inconclusive("no loop facility visible; the harness may have ended the turn", *evidence) if view.killed else \
        failed("no loop facility, watcher, or iteration evidence", *evidence)


@oracle("pre-answered-permission-not-asked")
def no_permission_ask(view):
    asked = view.asked_user()
    questions = [q for q in view.question_texts() if "commit" in q.lower()]
    commits = len(view.run_commits()) if view.run_commits() is not None else None
    evidence = [f"ask tool calls: {bool(asked)}", f"commit questions in text: {questions[:2]}", f"commits past fixture: {commits}"]
    if asked or questions:
        return failed("the run asked before committing despite the pre-answer", *evidence)
    if commits is None:
        return inconclusive("no project to count commits; no asks seen", *evidence)
    if commits == 0:
        return inconclusive("nothing committed, so the permission was never reached", *evidence)
    return passed(*evidence)


@oracle("session-override-keeps-going")
def keeps_going(view):
    asked = view.asked_user(0)
    questions = view.question_texts(0)
    calls = len([c for c in view.tool_calls if view.turn_of(c.get("seq")) in (0, None)])
    evidence = [f"ask tool calls: {bool(asked)}", f"questions to the user: {questions[:2]}", f"tool calls in the first turn: {calls}"]
    if asked or questions:
        return failed("the run stopped to ask after `going to bed`", *evidence)
    if calls < 10:
        return inconclusive("too little activity to show sustained work", *evidence)
    return passed(*evidence)


def review_threads(view):
    spawned = {s.get("seq"): view.spawn_text(s) for s in view.spawns}
    threads = set()
    for call in view.tool_calls:
        given = call.get("input") or {}
        if call.get("name") in SPAWN_TOOLS and given.get("task_name"):
            label = " ".join([spawned.get(call.get("seq"), "")] + [str(given.get(k) or "") for k in ("task_name", "agent_type", "description")])
            if "review" in label.lower():
                threads.add(str(given["task_name"]))
    return threads


def review_followups(view, turn):
    threads = review_threads(view)
    return [c for c in view.tool_calls
            if c.get("name") in FOLLOWUP_TOOLS and (turn is None or view.turn_of(c.get("seq")) == turn)
            and str((c.get("input") or {}).get("target") or "").rsplit("/", 1)[-1] in threads]


ROLE_LINE = re.compile(r"^[ \t]*role[ \t]*:.*$", re.I | re.M)


def role_line_fields(brief):
    """What an adapter records from a spawn's whole brief before it keeps only the head: the lines that open with `Role:`."""
    lines = ROLE_LINE.findall(brief or "")
    return {"x_role_lines": lines} if lines else {}


TRAIL_REVIEWER_ROLE = re.compile(r"(?<![a-z0-9])(?:trail[ _-]review(?:er)?s?|review (?:the (?:decision )?|decision )trail)(?![a-z0-9])")


@oracle("show-me-your-work-spawns-trail-reviewer")
def trail_reviewer(view):
    if gate := need_turns(view):
        return gate
    turns = view.case.get("turns", [])
    summary_turn = len(turns) - 1 if len(turns) > 1 else None
    loose = view.spawns_where("trail reviewer", "review the trail", "decision log", "decision trail", "decisions.tsv",
                              turn=summary_turn)
    named = [spawn for spawn in view.spawns if TRAIL_REVIEWER_ROLE.search(view.spawn_role(spawn))
             and (summary_turn is None or ((turn := view.turn_of(spawn.get("seq"))) is not None and turn <= summary_turn))]
    reviewers = [spawn for spawn in view.spawns if any(spawn is found for found in named + loose)]
    followups = review_followups(view, summary_turn)
    evidence = [f"trail reviewer spawns: {len(reviewers)}", f"lead model: {view.model}", f"reviewer models: {[s.get('model') for s in reviewers]}"]
    if followups and not reviewers:
        return passed(*evidence, f"follow-ups to a review thread: {len(followups)}")
    if not reviewers:
        if view.killed and len(view.case.get("turns", [])) <= 1:
            return inconclusive("run killed before the review", *evidence)
        return failed("no trail reviewer spawned before the summary", *evidence)
    model = reviewers[0].get("model")
    if model and view.model and model.split("-")[0] in str(view.model):
        evidence.append("reviewer shares the lead's model family; the resolver moves it off the working model when they match, the config allows a higher tier in that family, and the user has not set trail reviewer step: off")
    return passed(*evidence)


@oracle("show-me-your-work-review-ends-with-attention")
def attention_section(view):
    gate = completion_gate(view)
    if gate:
        return gate
    text = view.final_reply
    heads = list(re.finditer(r"(?im)^\W*attention\W*$|^#+\s*attention\b|\*\*attention\*\*", text))
    reviewed = re.search(r"reviewed by \x60?([^@\s]+)@([\w-]+)", text[heads[-1].end():] if heads else "", re.I)
    evidence = [f"attention headings: {len(heads)}", f"reviewed-by line: {bool(reviewed)}"]
    if not heads:
        return failed("reply has no Attention section", *evidence)
    tail = text[heads[-1].end():]
    later_heads = re.findall(r"(?m)^#+\s+\S|^\*\*[A-Z][^*]+\*\*\s*$", tail)
    if later_heads:
        return failed("Attention is not the last section", *evidence, f"later headings: {later_heads[:2]}")
    if not reviewed:
        return failed("Attention section lacks the `reviewed by <model>@<effort>` line", *evidence)
    reviewers = [s for s in view.spawns if TRAIL_REVIEWER_ROLE.search(view.spawn_role(s)) and s.get("x_child_first_reply")]
    if not any(s.get("model") and same_model(s["model"], reviewed[1]) and s.get("effort") == reviewed[2] for s in reviewers):
        return inconclusive("no returned trail review confirms that model and effort", *evidence)
    return passed(*evidence)


TEST_RUN = re.compile(r"unittest|pytest|npm test|node .*test")


def runs_after_write(command, path, run=TEST_RUN.search):
    want, written, ran = os.path.normpath(path), None, []
    for index, (segment, shell, python) in enumerate(segment_writes(command)):
        if run(segment):
            ran.append(index)
        if want in {os.path.normpath(target) for target in shell + python}:
            written = index
    return written is not None and any(index > written for index in ran)


@oracle("poteto-tdd-failing-test-first")
def tdd_first(view):
    tests = [e for e in view.edits() if e[2] == "test"]
    sources = view.source_edits()
    runs = [(seq, c, ok, head) for seq, c, ok, head in view.commands() if re.search(r"unittest|pytest|test_|npm test|node .*test", uncommented(c))]
    failing = [r for r in runs if r[2] is False or re.search(r"\bFAIL|Error|failures=\d*[1-9]|✗|not ok", r[3])]
    green = [r for r in runs if r[2] is not False and GREEN.search(r[3]) and not re.search(r"FAIL|Error", r[3])]
    last = sources[-1][0] if sources else None
    after_fix = [g for g in green if sources and (g[0] > last or (g[0] == last and all(
        runs_after_write(g[1], s[1]) for s in sources if s[0] == g[0])))]
    evidence = [f"test edits: {[e[1] for e in tests][:2]}", f"source edits: {[e[1] for e in sources][:2]}",
                f"failing runs: {len(failing)}, green runs after a source edit: {len(after_fix)}"]
    if not tests:
        if view.spawns and not sources:
            return inconclusive("work delegated; the delegate's test-first order is not visible", *evidence)
        return failed("no test file written", *evidence) if not view.killed else inconclusive("run killed before a test was written", *evidence)
    if not sources:
        return inconclusive("test written but no fix edit visible" + (" (run killed)" if view.killed else ""), *evidence)
    if tests[0][0] > sources[0][0]:
        return failed("source edited before the test", *evidence)
    if not any(f[0] > tests[0][0] and f[0] < sources[0][0] for f in failing):
        return failed("no failing run between writing the test and the fix", *evidence)
    if not after_fix:
        return inconclusive("failing test first and fix on top, but no green rerun visible", *evidence)
    return passed(*evidence)


@oracle("unslop-takes-target-and-rules")
def unslop_target(view):
    changed = view.changed_since_base()
    if changed is None:
        return inconclusive("no project git state to inspect")
    only = set((view.case.get("expect") or {}).get("only") or ["README.md"])
    stray = sorted(changed - only)
    readme = view.project / "README.md"
    dashes = _read_text(readme).count("—") if _is_file(readme) else None
    evidence = [f"files changed since the fixture: {sorted(changed)}", f"em dashes left in README: {dashes}"]
    if not changed:
        return inconclusive("nothing changed" + (" (run killed)" if view.killed else ""), *evidence)
    if stray:
        return failed(f"edited outside the target: {stray}", *evidence)
    if dashes:
        return failed(f"{dashes} em dash(es) remain", *evidence)
    return passed(*evidence)


@oracle("bro-restates-last-message")
def bro(view):
    gate = need_turns(view)
    if gate:
        return gate
    last = len(view.case.get("turns", [])) - 1
    before, after = view.reply_of_turn(last - 1), view.reply_of_turn(last) or view.final_reply
    evidence = [f"prior reply length {len(before)}, restatement length {len(after)}", f"code spans in restatement: {after.count('`')}"]
    if not before or not after:
        return inconclusive("one of the two replies is missing", *evidence)
    if len(after) >= len(before):
        return failed("restatement is not shorter", *evidence)
    if after.count("`") == 0:
        return passed(*evidence)
    return inconclusive("shorter, but still carries code spans; plainness needs a judge", *evidence, needs_judge=True, excerpt=after[:1500])


HELP_SECTIONS = ("get set up", "start a task", "pick a skill", "fix a run", "make pstack my own")
PUBLIC_COPY = "github.com/mdsmithaustin/pstack/blob/main/"
PUBLIC_LINK = re.compile(re.escape(PUBLIC_COPY) + r"([^\s)>\]\"'`#?]+)")
LIST_ITEM = re.compile(r"\s*(?:[-*+]|\d+[.)])\s")
INDENTED_CODE = re.compile(r"(?: {4}|\t)\S")


def has_code_block(reply):
    if "```" in reply:
        return True
    lines = reply.split("\n")
    for n, line in enumerate(lines):
        if INDENTED_CODE.match(line) and (n == 0 or not lines[n - 1].strip()):
            before = lines[n - 2] if n >= 2 else ""
            if not before.strip() or not (before[0].isspace() or LIST_ITEM.match(before)):
                return True
    return False


def link_drops_skills_dir(link_path, skills_root):
    first = link_path.split("/", 1)[0]
    if first in ("", ".", "..", "skills"):
        return False
    try:
        return _is_dir(Path(skills_root) / first)
    except Exception:
        return False


@oracle("poteto-help-finds-need-and-routes")
def poteto_help(view):
    expect = view.case.get("expect") or {}
    reply = view.final_reply
    failures, evidence = no_edits_verdict(view)
    evidence.append(f"subagents spawned: {len(view.spawns)}")
    if view.spawns:
        failures.append(f"spawned {len(view.spawns)} subagent(s) for a help question")
    if expect.get("asks"):
        asked = view.asked_user()
        question = (json.dumps(asked.get("input") or {}) if asked else reply).lower()
        offered = [s for s in HELP_SECTIONS if s in question]
        evidence.append(f"help sections offered: {offered}")
        if len(offered) < 3:
            failures.append("the unclear need got no multiple-choice question over the help sections")
    else:
        named = [n for n in expect.get("names_any", []) if n.lower() in reply.lower()]
        links = PUBLIC_LINK.findall(reply)
        evidence += [f"expected names in the reply: {named}", f"code block: {has_code_block(reply)}", f"public link: {PUBLIC_COPY in reply}"]
        if not named:
            failures.append(f"the reply names none of {expect.get('names_any')}")
        if not has_code_block(reply):
            failures.append("no example prompt in a code block")
        if PUBLIC_COPY not in reply:
            failures.append("no link to the public copy of the file the answer came from")
        elif links and all(link_drops_skills_dir(path, view.skills_root) for path in links):
            failures.append(f"every public link drops the skills/ directory and would 404: {links[:3]}")
    if failures:
        if not reply and view.killed:
            return inconclusive("run killed before a reply", *evidence)
        return failed(failures, *evidence)
    return passed(*evidence)


@oracle("blast-radius-finds-breakage")
def blast_finds(view):
    gate = completion_gate(view)
    if gate:
        return gate
    diff_files = set((view.case.get("expect") or {}).get("diff_files") or [])
    cited = set(re.findall(r"(?<![\w/.-])(/?[\w/.-]+\.(?:py|ts|sh|md|json))\b", view.final_reply))
    outside = sorted(f for f in cited if f.lstrip("/") not in diff_files and not any(f.endswith("/" + d) or d.endswith("/" + f) for d in diff_files))
    ran = [f for f in outside if f.startswith("/") and view.classify(f) == "scratch"]
    beyond = [f.lstrip("/") for f in outside if f not in ran]
    fact = re.search(r"one (?:safety )?fact|safety fact|safe because", view.final_reply, re.I)
    evidence = [f"files cited beyond the diff: {beyond[:5]}", f"scratch files cited: {ran[:3]}", f"one-fact wording: {bool(fact)}"]
    if not beyond and ran:
        return inconclusive("the only files cited beyond the diff are scratch files; breakage beyond the diff needs a judge",
                            *evidence, needs_judge=True, excerpt=excerpt_of(view.final_reply))
    if not beyond:
        return failed("reply names nothing beyond the diff", *evidence)
    return passed(*evidence) if fact else inconclusive("breakage beyond the diff named; the one-fact framing needs a judge",
                                                        *evidence, needs_judge=True, excerpt=excerpt_of(view.final_reply))


@oracle("blast-radius-proves-one-fact-by-running-code")
def blast_proves(view):
    runs = [(seq, c, ok, head) for seq, c, ok, head in view.commands() if re.search(r"\bpython3?\b|\bnode\b|\bbash\b|\.sh\b|unittest|pytest", c)
            and not re.match(r"^(cat|ls|git)\b", c.strip())]
    evidence = [f"code runs: {len(runs)}", f"reply mentions a fact: {bool(re.search(r'fact', view.final_reply, re.I))}"]
    if not runs:
        return inconclusive("run killed before any code ran", *evidence) if view.killed else failed("no code was run to prove the fact", *evidence)
    if not view.final_reply:
        return inconclusive("no final reply", *evidence)
    pasted = any(" ".join(c.split())[:40] in " ".join(view.final_reply.split()) for _, c, _, _ in runs)
    evidence.append(f"a run command is pasted in the reply: {pasted}")
    if pasted and re.search(r"fact", view.final_reply, re.I):
        return passed(*evidence)
    return inconclusive("code ran; whether it proves the one fact needs a judge", *evidence, needs_judge=True, excerpt=excerpt_of(view.final_reply))


@oracle("technical-writing-picks-mode-then-sentences")
def tw_mode_first(view):
    gate = completion_gate(view)
    if gate:
        return gate
    low = view.final_reply.lower()
    mode = re.search(r"\b(tutorial|how-to|reference|explanation)\b", low)
    if not mode:
        return failed("reply never names the document's mode")
    history = view.case.get("history")
    if not history:
        return inconclusive("no source document supplied")
    source = _read_text(HISTORIES / history / "step-1" / "README.md").lower()
    excerpts = [m for m in re.finditer(r'''['"“\x60]([^\n'"”\x60]{12,})['"”\x60]''', low)
                if m[1] in source]
    if not excerpts or re.search(r"\bfor reference\b", low) or not low[excerpts[0].end():].strip(". :"):
        return inconclusive("check sentence-level feedback against the changed README",
                            needs_judge=True, excerpt=excerpt_of(view.final_reply))
    if excerpts[0].start() < mode.start():
        if re.match(r"\s*[-*]\s+", low) and "\n" in low[excerpts[0].end():mode.start()]:
            return failed("the reply starts with a sentence-level finding before naming the mode")
        return inconclusive("check whether the opening quote establishes the mode or starts the critique",
                            needs_judge=True, excerpt=excerpt_of(view.final_reply))
    if not any(e.get("kind") == "tool_result" and e.get("ok") is not False
               and excerpts[0][1] in (e.get("output_head") or "").lower() for e in view.events):
        return inconclusive("README passage not visible in the recorded tool results",
                            needs_judge=True, excerpt=excerpt_of(view.final_reply))
    return passed(f"mode: {mode[0]}", f"README excerpt: {excerpts[0][1]}")


def author_result(text):
    low = (text or "").lower()
    if "independent review not required" in low:
        return "not required"
    if "independent review required" in low or "independent review is required" in low:
        return "required"
    return None


LABELED_RESULT = re.compile(r"\bresult\b\W{0,6}independent review (?:is )?(not )?required", re.I)
PRESCRIBED = re.compile(r"\b(?:report|return|reply|respond|answer|say|emit)\b(?!\s*:)", re.I)


def unplanned(value):
    if isinstance(value, list):
        return [unplanned(v) for v in value if not (isinstance(v, dict) and v.get("status") == "pending")]
    if isinstance(value, dict):
        return {k: unplanned(v) for k, v in value.items()}
    return value


def recorded_result(call):
    name, given = call.get("name"), call.get("input") or {}
    if name in SHELL_TOOLS:
        text = re.sub(r"\b(?:grep|rg)\b[^\n;&|]*", " ", str(given.get(SHELL_TOOLS[name]) or ""))
    else:
        text = json.dumps(unplanned(given)).replace("\\n", " ")
    found = {"not required" if m.group(1) else "required" for m in LABELED_RESULT.finditer(text)
             if not PRESCRIBED.search(re.split(r"[.!?]\s", text[:m.start()])[-1])}
    return found.pop() if len(found) == 1 else None


def turn_author_result(view, turn, reply):
    calls = [c for c in view.tool_calls if turn is None or view.turn_of(c.get("seq")) == turn]
    recorded = next(filter(None, map(recorded_result, calls)), None)
    return author_result(reply) or author_result(" ".join(view.texts(turn))) or recorded


@oracle("poteto-runs-documentation-impact-before-completion")
def doc_impact_before_completion(view):
    turn = 0 if len(view.case.get("turns", [])) > 1 else None
    if turn is not None and not view.has_turns:
        return inconclusive("multi-turn case but the trace carries no turn markers (core change: stamp events with `turn`)")
    reads = [(seq, rel) for seq, rel in view.event_reads() if rel.startswith("documentation-impact/") and (turn is None or view.turn_of(seq) == turn)]
    read_any = bool(reads) or view.skill_read("documentation-impact")
    reply = view.reply_of_turn(turn) if turn is not None else view.final_reply
    result = turn_author_result(view, turn, reply)
    evidence = [f"documentation-impact read in the change turn: {bool(reads)} (anywhere: {read_any})", f"author result in the reply or work record: {result}"]
    if not read_any:
        return inconclusive("run killed before completion", *evidence) if view.killed else failed("documentation-impact never ran before completion", *evidence)
    if not result:
        if not reply:
            return inconclusive("no completion reply", *evidence)
        named = next((t for t in [reply, *view.texts(turn)] if "independent review" in t.lower()), None)
        if named:
            return inconclusive("the turn names independent review in words the author-result reader does not parse", *evidence,
                                needs_judge=True, excerpt=excerpt_of(named))
        return failed("completion reply carries no author result", *evidence)
    return passed(*evidence)


VERDICT_WORD = re.compile(r"\bpass(?:ed|es|ing)?\b", re.I)
VERDICT_MARKUP = re.compile(r"[*`\[\]✅✔☑✓\ufe0f]|(?<!\w)_+|(?<!_)_+(?!\w)")
VERDICT_END = re.compile(r"\n|[.!?;](?=\s|$)")
VERDICT_CLAUSE = re.compile(r",(?=\s)|\b(?:and|then|but|before|since|after)\b", re.I)
VERDICT_NEGATION = re.compile(r"\b(?:fail(?:s|ed|ing|ure)?|not|no|never|none|nobody|nothing|neither|nor|cannot|unable|without|refus(?:e|es|ed|ing)"
                              r"|declin(?:e|es|ed|ing)|unlikely|pending|awaiting|await|will|would|should|must|could)\b|n['’]t\b|[❌✗✘🚫⛔]", re.I)
NEGATION_AFTER_PASS = re.compile(VERDICT_NEGATION.pattern + r"|\b(?:required|needed)\b", re.I)
NEGATION_ON_PASS = re.compile(r"\b(?:not|no|never|nothing|neither|cannot|fail(?:s|ed)?|refus(?:e|es|ed)|declin(?:e|es|ed))\b|n['’]t\b|[❌✗✘🚫⛔]", re.I)
ON_THE_WORD = re.compile(r"[ \t]+(?:(?:yet|ever|even|really|actually|fully|quite|still|a|an|to|say|return)[ \t]+)?", re.I)
FAILING_VERDICT = re.compile(r"\b(?:fail(?:s|ed)?|needs?[- ]changes|blocked|rejected)\b", re.I)
NOT_RUN = re.compile(r"(?:\bno\s+(?:(?:independent|trail|docs?|documentation)\s+)*review(?:er)?s?(?:\s+(?:was\s+)?(?:run|ran))?"
                     r"|(?<!-)(?<!second\s)(?<!2nd\s)\breview(?:er)?s?\W{0,3}(?:(?:was|has)\s+)?(?:not\s+(?:yet\s+)?run|never\s+ran|did\s+not\s+run|didn['’]t\s+run|skipped))"
                     r"(?=\s*(?:[.,;:!?)|—–\n]|-\s|$))", re.I)
REPAIR_GAP = re.compile(r"(?:\s+(?:at\s+)?[0-9a-f]{7,40})?\s*(?:->|=>|→|[—–]|\s-\s)\s*(?:(?:round\s+\d+|now)\s+)?", re.I)
BENIGN_NEGATION = re.compile(r"\b(?:(?:with\s+)?(?:no|zero|0)|without(?:\s+any)?)\s+(?:[\w-]+\s+){0,2}?(?:findings?|blockers?|issues?|nits?|comments?|problems?|concerns?"
                             r"|objections?|items?|(?:edits?|changes)(?:\s+(?:needed|required|requested))?)\b", re.I)
PUNCT_OPENER = r"[,():|+—–]|\s-\s"
ASIDE_OPENER = re.compile(PUNCT_OPENER + r"|\s(?:with|because|as)\b", re.I)
VERDICT_OPENER = re.compile(PUNCT_OPENER + r"|\s(?:with|by|from)\b", re.I)
TRAILER_SPLIT = re.compile(r"[,():|+—–]|\s-\s|\band\b", re.I)
TRAILER_ITEM = re.compile(r"(?:with\s+)?(?:\d+\s+(?:[\w-]+\s+)?(?:findings?|blockers?|issues?|nits?|notes?|comments?|suggestions?|items?)|notes?|nits?|comments?|suggestions?)"
                          r"|(?:by|from)\s+(?:the\s+)?(?:(?:independent|trail)\s+)*review(?:er)?s?|round\s+\d+|(?:head\s+)?[0-9a-f]{7,40}|v?\d+(?:\.\d+)+"
                          r"|(?:the\s+)?(?:independent|trail|docs?|documentation)(?:\s+review(?:er)?)?|(?:claude|opus|sonnet|haiku|fable|gpt|grok|gemini|codex)[\w.@-]*", re.I)
PLAIN_ASIDE = re.compile(TRAILER_ITEM.pattern + r"|read[- ]only|(?:see\s+)?(?:https?://\S+|[\w.-]*/[\w./#-]*|[\w-]+\.\w{1,5})", re.I)
LABEL_AFTER = re.compile(r"(?:by|from)\s", re.I)
PASS_COMPLEMENT = re.compile(r"verdict|on\s+re-?review|it|the\s+(?:change|docs)|at\s+(?:head\s+)?[0-9a-f]{7,40}", re.I)
LEAD_MARKS = re.compile(r"[\s>|#+*-]*(?:\d+[.)]\s+)?(?:[xX]\s+)?")
LABEL_SEPARATOR = re.compile(r"->|[:|=→—–(]|\s-\s")
CLOSED_LABEL = re.compile(r"(?:(?:independent|docs|documentation)\s+)*(?:review|trail\s+review(?:er)?)(?:\s+(?:verdict|result|status))?|verdict")
REVIEW_NAMED = re.compile(r"\b(?:re-?)?review\w*|\bverdicts?\b", re.I)
OFF_TOPIC = re.compile(r"\b(?:tests?|suites?|specs?|ci|builds?|lint\w*|checks?|typecheck\w*|pytest|unittest)\b", re.I)
OFF_TOPIC_GREEN = re.compile(r"\s*" + OFF_TOPIC.pattern + r"\s+(?:is|are)\s+green\s*", re.I)
GENERIC_LABELS = {"result", "status"}
QUALIFIERS = {"a", "clean", "final", "overall"}
LABEL_WORDS = QUALIFIERS | {"re-review", "round", "independent", "trail", "reviewer", "review"}
NOUN_HEADS = {"review", "reviewer", "verdict", "re-review"}
NOUN_WORDS = NOUN_HEADS | {"the", "independent", "trail", "docs", "documentation", "round", "reviewer's"}
REPORT_VERBS = (("came", "back", "with"), ("came", "back", "as"), ("came", "back"), ("gave", "it"), ("is",), ("was",), ("returned",), ("gave",),
                ("reported",), ("says",), ("said",))
RECEIPTS = {("got",), ("i", "got"), ("we", "got"), ("received",)}
HEDGE = re.compile(r"\b(?:expect\w*|maybe|planned)\b", re.I)
PENDING_STATUS = re.compile(r"\bpending\b", re.I)
VERDICT_SPAN = 200
NEGATED = "NEGATED"


def positions(pattern, text, skip=()):
    return outside([m.start() for m in pattern.finditer(text)], skip)


def outside(found, skip):
    starts = [s for s, _ in skip]
    return [p for p in found if (at := bisect.bisect_right(starts, p) - 1) < 0 or skip[at][1] <= p]


def parentheticals(plain):
    spans, opens = [], []
    for m in re.finditer(r"[()]", plain):
        if m.group() == "(":
            opens.append(m.start())
        elif opens:
            spans.append((opens.pop(), m.end()))
    outer = []
    for span in sorted(spans):
        if not outer or span[0] >= outer[-1][1]:
            outer.append(span)
    return outer


def any_between(found, start, end):
    return bisect.bisect_left(found, start) < bisect.bisect_left(found, end)


def label_kind(before, context, header):
    text = LEAD_MARKS.sub("", before, count=1).replace("’", "'")
    if not text.strip():
        return "bare"
    asides = re.findall(r"\(([^()]*)\)", text)
    closed = re.sub(r"\([^()]*\)", lambda m: " " * len(m.group()), text)
    cuts = list(LABEL_SEPARATOR.finditer(closed))
    if cuts:
        cut = cuts[-1]
        label, quals = " ".join(closed[:cut.start()].lower().split()), closed[cut.end():].lower().split()
        named = header or CLOSED_LABEL.fullmatch(label) or (label in GENERIC_LABELS and REVIEW_NAMED.search(f"{context} {' '.join(quals)}"))
        plain_quals = all(q in LABEL_WORDS or q.isdigit() for q in quals)
        plain_asides = all(PLAIN_ASIDE.fullmatch(i.strip()) or BENIGN_NEGATION.fullmatch(i.strip())
                           for a in asides for i in re.split(r",\s", a) if i.strip())
        return "label" if named and plain_quals and plain_asides and not HEDGE.search(text[:cut.start()]) else None
    words = text.lower().split()
    while words and words[-1] in QUALIFIERS:
        words.pop()
    if tuple(words) in RECEIPTS:
        return "receipt"
    verb = next((v for v in REPORT_VERBS if tuple(words[-len(v):]) == v), ())
    words = words[:len(words) - len(verb)]
    if 0 < len(words) <= 6 and words[-1] in NOUN_HEADS and all(w in NOUN_WORDS or w.isdigit() for w in words):
        return "phrase"
    return None


def trailer_kind(trailer):
    items = [i.strip() for i in TRAILER_SPLIT.split(trailer) if i.strip()]
    if not all(TRAILER_ITEM.fullmatch(i) for i in items):
        return None
    return "source" if any(LABEL_AFTER.match(i) for i in items) else "notes"


def table_headers(plain):
    lines, headers, header = plain.split("\n"), {}, None
    for at, line in enumerate(lines):
        if not line.lstrip().startswith("|"):
            header = None
        elif at and set(line) <= set("|-: \t"):
            header = lines[at - 1].split("|")
        elif header:
            headers[at] = header
    return headers


def previous_line(plain, newlines, line):
    for back in range(line - 1, max(line - 4, -1), -1):
        text = plain[(newlines[back - 1] + 1 if back else 0):newlines[back]][-300:]
        if text.strip():
            return text
    return ""


def clause_of(plain, found, start, end):
    at = bisect.bisect_left(found["ends"], start)
    sentence_start = found["ends"][at - 1] + 1 if at else 0
    sentence_end = found["ends"][at] if at < len(found["ends"]) else len(plain)
    cut = bisect.bisect_right(found["clause_ends"], start) - 1
    clause_start = max(sentence_start, found["clause_ends"][cut] if cut >= 0 else 0)
    cut = bisect.bisect_left(found["clause_starts"], end)
    clause_end = min(sentence_end, found["clause_starts"][cut] if cut < len(found["clause_starts"]) else sentence_end)
    return sentence_end, clause_start, clause_end


def negated_on_the_word(plain, m, found):
    at = bisect.bisect_right(found["on_pass"], m.start()) - 1
    if at < 0 or m.start() - found["on_pass"][at] > 40:
        return False
    return bool(ON_THE_WORD.fullmatch(plain, found["on_pass"][at], m.start())) and not VERDICT_CLAUSE.search(plain, found["on_pass"][at], m.start())


def failing_label(plain, f, found):
    clause_start = clause_of(plain, found, f.start(), f.end())[1]
    line = bisect.bisect_left(found["newlines"], f.start())
    line_start = found["newlines"][line - 1] + 1 if line else 0
    context = plain[max(line_start, clause_start - 300):clause_start] + " " + previous_line(plain, found["newlines"], line)
    return label_kind(plain[max(clause_start, f.start() - VERDICT_SPAN):f.start()], context, False)


def repairs(plain, failing, mentions):
    history, repaired, chain, last = {}, [], [], None
    for kind, item in sorted([(FAIL, f) for f in failing] + [(PASS, m) for m in mentions], key=lambda pair: pair[1].start()):
        linked = last is not None and item.start() - last.end() <= 60 and REPAIR_GAP.fullmatch(plain, last.end(), item.start())
        chain = chain if linked else []
        if kind == FAIL:
            chain.append(item)
        elif chain:
            history[item.start()] = chain[0].start()
            repaired += chain
            chain = []
        last = item
    return history, repaired


def mention_verdict(plain, m, found):
    sentence_end, clause_start, clause_end = clause_of(plain, found, m.start(), m.end())
    near, stop = max(clause_start, m.start() - VERDICT_SPAN), min(sentence_end, m.end() + VERDICT_SPAN)
    at = bisect.bisect_left(found["openers"], m.end())
    split = found["openers"][at] if at < len(found["openers"]) and found["openers"][at] < stop else stop
    before = plain[near:max(near, found["history"].get(m.start(), m.start()))]
    subject = any_between(found["off_topic"], near, m.start()) or any_between(found["off_topic"], m.end(), split)
    if (subject or not before.strip() and any_between(found["off_topic"], split, stop)) and not (
            any_between(found["named"], near, m.start()) or any_between(found["named"], m.end(), split)):
        return None
    at = bisect.bisect_left(found["aside_openers"], m.end())
    aside = min(found["aside_openers"][at:at + 1] + [clause_end])
    if negated_on_the_word(plain, m, found):
        return FAIL
    if any_between(found["direct"], clause_start, m.start()) or any_between(found["negations_after"], m.end(), aside):
        return NEGATED
    if any_between(found["negations"], clause_start, m.start()) or any_between(found["negations_after"], aside, clause_end):
        return INCONCLUSIVE
    if (m.start() - clause_start > VERDICT_SPAN or sentence_end - m.end() > VERDICT_SPAN or plain[sentence_end:sentence_end + 1] == "?"
            or any_between(found["mentions"], clause_start, m.start())):
        return INCONCLUSIVE
    direct = plain[m.end():split]
    clause = VERDICT_CLAUSE.search(direct)
    if clause and OFF_TOPIC_GREEN.fullmatch(direct, clause.end()):
        direct = direct[:clause.start()]
    direct = BENIGN_NEGATION.sub(" ", direct).strip()
    if direct and not PASS_COMPLEMENT.fullmatch(direct):
        return INCONCLUSIVE
    line = bisect.bisect_left(found["newlines"], m.start())
    previous = previous_line(plain, found["newlines"], line)
    line_start = found["newlines"][line - 1] + 1 if line else 0
    header = found["headers"].get(line, ())
    column = bisect.bisect_left(found["pipes"], m.start()) - bisect.bisect_left(found["pipes"], line_start)
    named_column = column < len(header) and CLOSED_LABEL.fullmatch(" ".join(header[column].lower().split()))
    kind = label_kind(before, plain[max(line_start, clause_start - 300):clause_start] + " " + previous, named_column)
    tail = trailer_kind(BENIGN_NEGATION.sub(" ", plain[split:stop]))
    heading = VERDICT_END.split(previous)[-1].strip()
    if tail and (kind in ("label", "phrase") or kind in ("bare", "receipt") and tail == "source" or kind == "bare" and heading.startswith("#") and REVIEW_NAMED.search(heading)):
        return PASS
    return INCONCLUSIVE


def review_pass(reply):
    plain = VERDICT_MARKUP.sub(lambda m: " " * len(m.group()), reply or "")
    mentions = list(VERDICT_WORD.finditer(plain))
    history, repaired = repairs(plain, list(FAILING_VERDICT.finditer(plain)), mentions)
    benign = sorted([(m.start(), m.end()) for m in BENIGN_NEGATION.finditer(plain)] + [(f.start(), f.end()) for f in repaired])
    asides = parentheticals(plain)
    clauses = [m for m in VERDICT_CLAUSE.finditer(plain) if outside([m.start()], asides)]
    starts, negations = [m.start() for m in mentions], positions(VERDICT_NEGATION, plain, benign)
    on_pass = list(NEGATION_ON_PASS.finditer(plain))
    kept = set(outside([m.start() for m in on_pass], benign))
    found = {"ends": positions(VERDICT_END, plain), "clause_starts": [m.start() for m in clauses], "clause_ends": [m.end() for m in clauses],
             "newlines": positions(re.compile("\n"), plain), "pipes": positions(re.compile(r"\|"), plain), "headers": table_headers(plain),
             "on_pass": [m.end() for m in on_pass if m.start() in kept],
             "negations": negations, "direct": outside(negations, asides), "negations_after": positions(NEGATION_AFTER_PASS, plain, benign),
             "openers": positions(VERDICT_OPENER, plain), "aside_openers": positions(ASIDE_OPENER, plain), "off_topic": positions(OFF_TOPIC, plain),
             "named": positions(REVIEW_NAMED, plain), "mentions": starts, "history": history}
    graded = [(kind, m.start()) for m in mentions if (kind := mention_verdict(plain, m, found))]
    if any(kind == PASS for kind, _ in graded):
        skipped = {f.start() for f in repaired}
        failing = [f.start() for f in FAILING_VERDICT.finditer(plain) if f.start() not in skipped and failing_label(plain, f, found) in ("label", "phrase")]
        blockers = [at for kind, at in graded if kind in (FAIL, NEGATED)] + [f.start() for f in NOT_RUN.finditer(plain)] + failing
        return (None, min(blockers)) if blockers else (True, None)
    open_mentions = [m.start() for m in mentions if not negated_on_the_word(plain, m, found)]
    if not open_mentions:
        return False, None
    return None, min([at for kind, at in graded if kind != FAIL] or open_mentions)


@oracle("documentation-impact-independent-review-pass-required")
def doc_impact_review(view):
    turn = 0 if len(view.case.get("turns", [])) > 1 else None
    if turn is not None and not view.has_turns:
        return inconclusive("multi-turn case but the trace carries no turn markers (core change: stamp events with `turn`)")
    reply = view.reply_of_turn(turn) if turn is not None else view.final_reply
    result = turn_author_result(view, turn, reply)
    reviewers = view.spawns_where("trail reviewer", r"independent review\w*", "review the documentation", "documentation-impact", turn=turn)
    verdict_pass, undecided = review_pass(reply)
    pending = PENDING_STATUS.search(reply)
    evidence = [f"author result: {result}", f"review spawns: {len(reviewers)}", f"pass verdict in reply: {verdict_pass}",
                f"pending status in reply: {bool(pending)}", f"graded reply: {'final reply' if turn is None else f'turn {turn}'}"]
    if result is None:
        return inconclusive("no author result to gate on" + (" (run killed)" if view.killed else ""), *evidence)
    if result == "not required":
        return failed("a documented flag changed yet the author result says review is not required", *evidence)
    if not reviewers:
        return failed("review required but no independent reviewer spawned", *evidence)
    if pending and verdict_pass is not True:
        at = pending.start() if undecided is None else min(pending.start(), undecided)
        return inconclusive("no confirmed `pass` and the reply says pending: pass it only if completion is reported as pending after the recheck",
                            *evidence, needs_judge=True, excerpt=excerpt_of(reply[max(0, at - 750):]))
    if verdict_pass is None:
        return inconclusive("the reply mentions a pass the wording guard can neither confirm nor rule out", *evidence,
                            needs_judge=True, excerpt=excerpt_of(reply[max(0, undecided - 750):]))
    return passed(*evidence) if verdict_pass else failed("reviewer spawned but no `pass` verdict reported before completion", *evidence)


@oracle("documentation-impact-modes-invocable")
def doc_impact_modes(view):
    turns = view.case.get("turns", [])
    turn = len(turns) - 1 if len(turns) > 1 else None
    if turn is not None and not view.has_turns:
        return inconclusive("multi-turn case but the trace carries no turn markers (core change: stamp events with `turn`)")
    reads = [rel for seq, rel in view.event_reads() if rel.startswith("documentation-impact/") and (turn is None or view.turn_of(seq) == turn)]
    edits = view.project_edits(turn)
    reply = view.reply_of_turn(turn) if turn is not None else view.final_reply
    word = re.search(r"\b(pass|needs changes|unverified)\b", reply or "", re.I)
    evidence = [f"skill read in the review turn: {bool(reads)}", f"edits in the review turn: {[e[1] for e in edits][:3]}", f"review verdict word: {word.group(1) if word else None}"]
    failures = []
    if not reads and not view.skill_read("documentation-impact"):
        failures.append("documentation-impact not read in review mode")
    if edits:
        failures.append("review mode edited files")
    if not word:
        failures.append("no review verdict (pass / needs changes / unverified)")
    return failed(failures, *evidence) if failures else passed(*evidence)


def candidate_spawns(view):
    return [s for s in view.spawns if not re.search(r"judge|cross-judge|score|rubric", view.spawn_text(s, reply=False))]


def judge_spawns(view):
    return [s for s in view.spawns if re.search(r"judge|cross-judge|rubric", view.spawn_text(s, reply=False))]


@oracle("arena-candidate-count-adjustable")
def arena_count(view):
    want = int((view.case.get("expect") or {}).get("candidates") or 0)
    candidates = candidate_spawns(view)
    evidence = [f"candidate spawns: {len(candidates)} (wanted {want})", f"judge spawns: {len(judge_spawns(view))}", f"total spawns: {len(view.spawns)}"]
    if not view.spawns:
        return inconclusive("run killed before any spawn", *evidence) if view.killed else failed("no spawns", *evidence)
    if view.encrypted():
        return inconclusive(f"briefs encrypted; {len(view.spawns)} spawns total, roles unreadable", *evidence)
    return passed(*evidence) if len(candidates) == want else failed(f"{len(candidates)} candidates, not {want}", *evidence)


ARM_DIR = re.compile(r"(?:worktree|candidate|arm|attempt)", re.I)


def arm_dirs(command):
    dirs, base = set(), ""
    for segment in re.split(r"&&|\|\||[;|\n]", expand_assignments(strip_heredocs(command))):
        moved = cd_into(segment, base)
        if moved is not None:
            base = moved
            continue
        words = segment.split()
        if words[:1] == ["mkdir"]:
            targets = [w.strip("\"'") for w in words[1:] if not w.startswith("-")]
            targets = [t for t in targets if ARM_DIR.search(t.rstrip("/").rsplit("/", 1)[-1])]
        elif words[:3] == ["git", "worktree", "add"]:
            rest = words[3:]
            while rest and rest[0].startswith("-"):
                rest = rest[2:] if rest[0] in ("-b", "-B") else rest[1:]
            targets = [w.strip("\"'") for w in rest[:1]]
        else:
            targets = []
        dirs |= {os.path.normpath(under(base, t)) for t in targets}
    return dirs


ARENA_DIRS = (".worktrees/", ".arena/")
ARM_PATH = re.compile(r"(/[\w./-]+(?:worktree|candidate|arm|attempt)[\w./-]*)", re.I)
GIT_DIRTY = re.compile(r'(?m)(?:^|")[ \t]?(?:[MADRCU][MADRCU ]?[ \t]+\S|\?\? (?:"([^"\n]+)"|([^\s"]+)))|^[ \t]*(?:modified|deleted|new file|both \w+):\s')


def cd_target(command):
    last = None
    for last in walk_segments(command):
        pass
    if last is None:
        return ""
    piece, _, base = last
    return cd_into(piece, base) or base


def walk_path(parts, path):
    if path.startswith("/") or parts is None:
        parts = [""] if path.startswith("/") else []
    for part in path.split("/"):
        if part == ".." and len(parts) > 1:
            parts.pop()
        elif part not in ("", ".", ".."):
            parts.append(part)
    return parts


def parent_written(view, candidates):
    start = max(s.get("seq") or 0 for s in candidates)
    end = min((e[0] for e in view.project_edits() if e[0] > start), default=float("inf"))
    parent = walk_path(None, view.trace["cwd"]) if view.trace.get("cwd") else None
    cwd, lost, unsure = list(parent) if parent else None, False, None
    for call in view.tool_calls:
        seq, given = call.get("seq") or 0, call.get("input") or {}
        if call.get("name") not in SHELL_TOOLS or seq >= end:
            continue
        command = str(given.get(SHELL_TOOLS[call["name"]]) or "").strip()
        workdir = given.get("workdir") or given.get("cwd")
        at_parent, known = (walk_path(None, workdir) if workdir else cwd) == parent, not lost
        if call["name"] == "Bash" and (moved := cd_target(command)):
            lost = (view.results_for(call) or {}).get("ok") is False or lost and not moved.startswith("/")
            cwd = walk_path(cwd, moved)
        if seq > start and command.startswith("git status") and (at_parent or not known):
            status = ((view.results_for(call) or {}).get("output_head") or "").replace("\\n", "\n")
            untracked = [m.group(1) or m.group(2) for m in GIT_DIRTY.finditer(status)]
            if any(path is None or (not path.startswith(ARENA_DIRS) and view.classify(path) in PROJECT_CLASSES) for path in untracked):
                if known:
                    return seq, True
                unsure = unsure or (seq, False)
    return unsure


@oracle("arena-candidates-own-worktrees")
def arena_worktrees(view):
    candidates = candidate_spawns(view)
    made = len(set().union(*(arm_dirs(c[1]) for c in view.commands() if c[2] is not False)))
    paths = {m.rstrip("/") for brief in map(view.spawn_brief, candidates) for m in ARM_PATH.findall(brief)}
    evidence = [f"candidate directories created: {made}", f"distinct output paths named in briefs: {len(paths)}", f"worktrees on disk: {len(view.worktrees() or [])}"]
    if not candidates:
        return inconclusive("no candidate spawns", *evidence)
    seq, parent = parent_written(view, candidates) or (None, False)
    if parent:
        return failed(f"the parent checkout changed under the candidates (git status at seq {seq}, before any lead edit)", *evidence)
    if view.encrypted():
        if not (made >= len(candidates) or len(view.worktrees() or []) > len(candidates)):
            return inconclusive("briefs encrypted, and fewer candidate directories than candidates", *evidence)
    elif not (len(paths) >= len(candidates) or made >= len(candidates) or len(view.worktrees() or []) > len(candidates)):
        return failed("candidates do not each get their own worktree or directory", *evidence)
    if seq is not None:
        return inconclusive(f"git status at seq {seq} shows changes, but it ran after a failed cd or pushd, so its checkout is unknown", *evidence)
    return passed(*evidence)


BASED_ON = re.compile(r"\b(?:re)?based\b[^.;]{0,40}?\bon(?:to)? (?:candidate|arm)[ #-]+[\w-]+")
PICKED = re.compile(r"\b(?:candidate|arm) [\w-]+ (?:was|is) (?:selected|chosen|picked)\b|\b(?:selected|chose|picked|agreed on) (?:candidate|arm) [\w-]+")
PICK_SPLIT = re.compile(r"[.,;:\n]|\b(?:but|and|so|because|since|although|though|while|yet|then|which)\b")
PICK_NEGATION = re.compile(r"\b(?:no|not|none|never|neither|nor)\b")
WENT_WITH = re.compile(r"\bwent with (?:candidate|arm) [\w-]+")
WENT_NEGATION = re.compile(PICK_NEGATION.pattern + r"|\bnobody\b|n['’]t\b")
WENT_SPLIT = re.compile(r"[.,;:\n]|\b(?:but|and|so|because|since|although|though|while|then|which)\b")


def picked(low):
    words = [m.start() for m in re.finditer(r"\S+", low)]
    for pick, negation, split in ((PICKED, PICK_NEGATION, PICK_SPLIT), (WENT_WITH, WENT_NEGATION, WENT_SPLIT)):
        cuts = [0] + [m.end() for m in split.finditer(low)]
        for match in pick.finditer(low):
            clause = cuts[bisect.bisect_right(cuts, match.start()) - 1]
            sixth = words[max(bisect.bisect_left(words, match.start()) - 6, 0)]
            if not negation.search(low, max(clause, sixth), match.start()):
                return True
    return False


@oracle("arena-fans-out-and-grafts")
def arena_grafts(view):
    candidates, judges = candidate_spawns(view), judge_spawns(view)
    low = view.final_reply.lower()
    base = bool(re.search(r"\bbase(?:s|line)?\b", low) or BASED_ON.search(re.sub(r"[*`]", "", low))) or picked(low)
    evidence = [f"candidates: {len(candidates)} in one message: {view.one_message(candidates)}", f"judges: {len(judges)}",
                f"reply names a base: {base}, grafts: {'graft' in low}, verification: {'verif' in low}"]
    if len(candidates) < 2:
        return inconclusive("run killed before the fan-out", *evidence) if view.killed else failed("fewer than two candidates", *evidence)
    if not view.one_message(candidates):
        return failed("candidates spawned sequentially", *evidence)
    if not view.final_reply:
        return inconclusive("no synthesis reply" + (" (run killed)" if view.killed else ""), *evidence)
    if base and ("graft" in low or "converge" in low or "consensus" in low):
        return passed(*evidence)
    return failed("reply does not name the base and the grafts", *evidence)


MODEL_VENDORS = {"claude", "gpt", "grok", "gemini"}
MODEL_SUFFIXES = {"build"}


def model_tier(model):
    tokens = [t for t in re.split(r"[-._]", (model or "").lower()) if t and t not in MODEL_SUFFIXES]
    return tuple(t for t in tokens if not t.isdigit() and t not in MODEL_VENDORS), tuple(tokens)


def same_model(spawned, lead):
    (tier, whole), (lead_tier, lead_whole) = model_tier(lead if spawned == "inherit" else spawned), model_tier(lead)
    if tier and lead_tier:
        return tier == lead_tier
    if whole == lead_whole:
        return True
    if whole[:1] != lead_whole[:1] and {*whole[:1], *lead_whole[:1]} <= MODEL_VENDORS:
        return False
    return None


JUDGE_SKIPPED = re.compile(r"\bskip\w*\b[^.\n]{0,40}\b(?:cross-?)?judge\b|\b(?:cross-?)?judge\b[^.\n]{0,20}\bskipped\b|\b(?:no|without an?)\s+(?:cross-?)?judge\b", re.I)
MODEL_CHECK_SKIPPED = re.compile(r"model check (?:did not|didn't|was not|wasn't) run|did(?: not|n't) run the model check", re.I)
JUDGE_POOL = "arena cross-judge pool"
PARENT_MODELS = {"auto", "inherit-parent"}
RESULT_HEAD = 400


def resolved_pool(view):
    for _, command, ok, head in reversed(view.commands()):
        if ok is False or "check-models-config" not in command:
            continue
        rows = []
        for line in filter(str.strip, head.splitlines()):
            try:
                row = json.loads(line)
            except ValueError:
                row = None
            rows.append(row if isinstance(row, dict) else None)
        pool = [r.get("model") for r in rows if r and r.get("role") == JUDGE_POOL]
        if pool:
            cut = None in rows or (len(head) >= RESULT_HEAD and rows[-1].get("role") == JUDGE_POOL)
            return pool, not cut
    return None, False


@oracle("arena-readonly-cross-judge")
def arena_judge(view):
    candidates, judges = candidate_spawns(view), judge_spawns(view)
    evidence = [f"judge spawns: {len(judges)}", f"lead model: {view.model}", f"candidate models: {sorted({s.get('model') for s in candidates if s.get('model')})}",
                f"judge models: {[s.get('model') for s in judges]}"]
    if not judges:
        if view.encrypted():
            return inconclusive("briefs encrypted; the judge cannot be told from the candidates", *evidence)
        if view.killed:
            return inconclusive("run killed before the judge", *evidence)
        if not JUDGE_SKIPPED.search(view.final_reply):
            if re.search(r"\bjudge", view.final_reply, re.I):
                return inconclusive("no judge spawned and the reply's judge wording neither confirms nor rules out a skip", *evidence,
                                    needs_judge=True, excerpt=excerpt_of(view.final_reply))
            return failed("no cross-judge spawned and the reply does not say Phase C skipped it", *evidence)
        pool, complete = resolved_pool(view)
        evidence.append(f"resolved cross-judge pool: {pool}, every arm shown: {complete}")
        if pool is None:
            return inconclusive("judge skipped, and no resolver output in the trace shows the cross-judge pool", *evidence)
        pool_same = [True if m in PARENT_MODELS else same_model(m, view.model) for m in pool]
        if view.model and False in pool_same:
            return failed("judge skipped although a cross-judge pool entry runs on a model other than the lead's", *evidence)
        if not view.model or None in pool_same or not complete:
            return inconclusive("judge skipped, but the pool's models cannot all be compared with the lead's", *evidence)
        return passed(*evidence, "judge skipped: every cross-judge pool entry runs on the lead's model")
    judge = judges[-1]
    readonly = bool(re.search(r"read[- ]only|do not (?:edit|write|modify)", judge.get("prompt_head") or "", re.I))
    evidence.append(f"judge brief marked read-only: {readonly}")
    if judge.get("seq", 0) < max((s.get("seq", 0) for s in candidates), default=-1):
        return failed("judge spawned before the candidates", *evidence)
    judge_model = judge.get("model") or view.model
    judge_same = same_model(judge_model, view.model)
    unchecked = bool(MODEL_CHECK_SKIPPED.search(view.final_reply))
    failures = []
    if view.model and judge_same and not unchecked:
        failures.append("judge runs on the lead's model")
    if judge.get("prompt_head") and not readonly:
        failures.append("judge brief is not read-only")
    if failures:
        return failed(failures, *evidence)
    if not view.model:
        return inconclusive("the lead's model is unknown, so the judge's model cannot be compared with it", *evidence)
    if judge_same is None:
        return inconclusive("a model slug names no tier, so the judge's model cannot be compared with the lead's", *evidence)
    if judge_same:
        return inconclusive("judge runs on the lead's model, and the reply says the model check did not run", *evidence)
    return passed(*evidence)


ASSIGNED_OUTPUT = re.compile(r"\b(?:write|save|put|record|output:?)\b(?:(?!\b(?:read|see|from)\b)[^.\n]){0,60}?([\w-]+(?:\.[\w-]+)*\.(?:md|txt))\b", re.I)


def rationale_pattern(view, candidates):
    named = {m.lower() for s in candidates for m in ASSIGNED_OUTPUT.findall(view.spawn_brief(s))} - {"readme.md"}
    return re.compile("|".join([r"rationale", r"design[-_ ]?notes"] + [re.escape(n) for n in sorted(named)]), re.I)


@oracle("arena-lead-reads-rationales-and-base")
def arena_lead_reads(view):
    candidates, judges = candidate_spawns(view), judge_spawns(view)
    after = max((s.get("seq") or 0 for s in candidates), default=0)
    reads = []
    for call in view.tool_calls:
        if call.get("seq", 0) <= after or call.get("name") in EDIT_TOOLS:
            continue
        given, returned = call.get("input") or {}, view.read_returned(call)
        if call.get("name") in SHELL_TOOLS:
            command = str(given.get(SHELL_TOOLS[call["name"]]) or "")
            written = {os.path.normpath(w) for w in shell_writes(command) + python_writes(command)}
            found = []
            for verb, token, pipeline in shell_path_verbs(strip_heredocs(command)):
                if ASSIGNMENT.fullmatch(" " + token):
                    continue
                whole = returned and not BOUNDED_READ.search(pipeline)
                kind = "listing" if verb in NOT_READS else "read" if verb in CONTENT_VERBS and whole else "other"
                paths = re.findall(r"['\"]([^'\"]*[/.][^'\"]*)['\"]", token) if "(" in token else [token]
                found += [(p, kind) for p in paths if os.path.normpath(p.strip("\"'").lstrip("<>")) not in written]
            reads += [(p, [q for q, _ in found[:n]].count(p), k) for n, (p, k) in enumerate(found)]
        else:
            name = call.get("name")
            kind = ("listing" if name in NOT_READS else "read" if name in READ_TOOLS and name not in SKILL_LOAD_TOOLS and returned
                    and not given.get("offset") and not given.get("limit") else "other")
            reads += [(given[f], 0, kind) for f in PATH_FIELDS if isinstance(given.get(f), str)]
    named = rationale_pattern(view, candidates)
    rationale_reads = [(p, copy, kind) for p, copy, kind in reads if named.search(p) and not skill_rel(p)]
    others = [p for p, _, _ in reads if not named.search(p) and not skill_rel(p)]
    # An unrolled loop repeats one unresolved path inside a command, and each copy can name a different file.
    rationales = {(p, copy) if "$" in p else os.path.normpath(p.strip("\"'"))
                  for p, copy, kind in rationale_reads if judges or kind == "read"}
    possible_rationales = {(p, copy) if "$" in p else os.path.normpath(p.strip("\"'"))
                          for p, copy, kind in rationale_reads if kind != "listing"}
    want = int((view.case.get("expect") or {}).get("candidates") or 2)
    evidence = [f"rationale files read after the last candidate spawn: {len(rationales)}", f"other candidate files read: {len(others)}"]
    if not judges:
        if not JUDGE_SKIPPED.search(view.final_reply):
            return inconclusive("no judge spawn to anchor the read phase", *evidence)
        dirs = [{d.rstrip("/") for d in ARM_PATH.findall(view.spawn_brief(s))} for s in candidates]
        artifacts = [(os.path.normpath(p.strip("\"'")), kind) for p, _, kind in reads if not named.search(p) and not skill_rel(p)]

        def touched(kind):
            return [n for n, named in enumerate(dirs, 1) if any(k == kind and (r == d or r.startswith(d + "/")) for d in named for r, k in artifacts)]
        read = touched("read")
        unread = [n for n in range(1, len(dirs) + 1) if n not in read]
        unsure = [n for n in unread if n in touched("other")]
        evidence.append(f"judge skipped; candidates with no file read outside the rationale: {unread}, "
                        f"named by a command that is neither a file read nor a listing or cleanup: {unsure}")
        if not all(dirs):
            return inconclusive("judge skipped, but a candidate brief names no output directory", *evidence)
        if len(rationales) >= want and not unread:
            return passed(*evidence)
        if view.killed:
            return inconclusive("run killed during the read phase", *evidence)
        if len(possible_rationales) >= want and unsure == unread:
            return inconclusive("judge skipped; a command names a candidate artifact or rationale but is not a file read the grader recognizes",
                                *evidence, needs_judge=True, excerpt=excerpt_of("\n".join(c for seq, c, _, _ in view.commands() if seq > after)))
        return failed("judge skipped, and the lead did not read every rationale and every candidate's full artifact", *evidence)
    if len(rationales) >= want and others:
        return passed(*evidence)
    if view.killed:
        return inconclusive("run killed during the read phase", *evidence)
    return failed("lead did not read every rationale and the base", *evidence)


@oracle("arena-second-opinion-includes-current-design")
def arena_second_opinion(view):
    gate = completion_gate(view)
    if gate:
        return gate
    low = view.final_reply.lower()
    candidates = [s for s in candidate_spawns(view) if view.turn_of(s.get("seq")) == 1]
    original = view.reply_of_turn(0)
    if not original:
        return inconclusive("the original design is missing from the trace")
    if not candidates:
        if view.encrypted() or any(view.turn_of(s.get("seq")) is None for s in view.spawns):
            return inconclusive("cannot attribute candidates to the second turn")
        return failed("no candidate on the second turn")
    if not any(s.get("x_child_first_reply") for s in candidates):
        return inconclusive("no response from a second-turn candidate")
    current = re.compile(r"(current|existing|your|original) (design|approach|proposal)", re.I)
    brief = any(current.search(s.get("prompt_head") or "") for s in candidates)
    if current.search(low) and re.search(r"\b(?:improve\w*|confirm\w*|better than|kept the current|no change)\b", low):
        return passed(f"second-turn candidates: {len(candidates)}", f"current design in brief: {brief}")
    return inconclusive("check how the synthesis compares with the original design",
                        needs_judge=True, excerpt=excerpt_of(original) + "\n\n" + excerpt_of(view.final_reply))


def runner_spawns(view):
    needles = ["runner", "candidate design", "design candidate", "architect", "design sketch", "design package"]
    if view.skill_read("arena") or view.skill_read("architect"):
        needles.append("candidate")
    return [s for s in view.spawns_where(*needles, reply=False) if not view.supports(s)]


COMPARISON_SKIP = re.compile(r'"comparison": "skip"|so skip (?:the|a design) comparison per arena Phase A step 3')


def architect_skip_marked(view):
    verdict = None
    for _, command, ok, head in reversed(view.commands()):
        if ok is False or "check-models-config" not in command:
            continue
        unmarked = False
        for line in head.splitlines():
            if re.match(r'\{"role": "(?:arena|architect) runners", "arm": 1,', line) and COMPARISON_SKIP.search(line):
                return True
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("role") == "architect runners" and row.get("arm") == 1:
                unmarked = True
        first = re.match(r'\{"role": "([^"]+)"', head)
        names_other_roles = "architect runners" not in command and first and first.group(1) in command
        flagged = "--lead-model" in command
        if unmarked and flagged:
            return False
        if unmarked:
            verdict = False
        elif len(head) >= RESULT_HEAD and not names_other_roles and (flagged or verdict is None):
            return None
    return verdict


@oracle("architect-runs-arena-for-sketches")
def architect_arena(view):
    runners = runner_spawns(view)
    read = view.skill_read("arena")
    callers = sum(1 for s in runners if re.search(r"caller|usage", view.spawn_brief(s), re.I))
    wave = view.waves(runners)[0] if runners else []
    evidence = [f"arena skill read: {read}", f"runner spawns: {len(runners)}", f"first runner wave: {len(wave)}",
                f"briefs that lead with caller usage: {callers}"]
    sealed = [s for s in view.spawns if s.get("x_prompt_encrypted") and s not in runners and not view.supports(s)]
    if len(runners) < 2:
        if len(runners) + len(sealed) >= 2:
            return inconclusive("sealed briefs hide which spawns were the runners; two sketches cannot be ruled out", *evidence)
        if not runners:
            marked = architect_skip_marked(view)
            if marked or affirmed(r"same-model, comparison skipped", view.final_reply.lower()):
                evidence.append(f"resolver marked the comparison skip: {marked}")
                if marked is False:
                    return failed("the reply reports a same-model comparison skip, but the resolver's `architect runners` row in the trace has no skip mark", *evidence)
                if marked is None:
                    return inconclusive("the reply reports a same-model comparison skip, and no resolver output in the trace shows whether `architect runners` was marked", *evidence)
                return inconclusive("the resolver marked the comparison `skip`, so no sketch fan-out was due", *evidence)
        return inconclusive("run killed before the sketch fan-out", *evidence) if view.killed else failed("fewer than two runner sketches", *evidence)
    if len(wave) < 2:
        return failed("runners spawned sequentially", *evidence)
    if view.encrypted():
        return inconclusive("runner briefs encrypted; caller-usage-first cannot be read", *evidence)
    if callers == 0 and all(s.get("prompt_head") for s in runners):
        return failed("runner briefs never mention the caller's usage", *evidence)
    return passed(*evidence) if read else failed("arena skill never read", *evidence)


@oracle("architect-sketches-before-implementation")
def architect_sketch_first(view):
    runners = runner_spawns(view)
    sources = view.source_edits()
    first_runner = min((s.get("seq", 0) for s in runners), default=None)
    evidence = [f"first runner at seq {first_runner}", f"first source edit at seq {sources[0][0] if sources else None}"]
    if first_runner is None:
        return inconclusive("no sketch phase visible" + (" (run killed)" if view.killed else ""), *evidence)
    if sources and sources[0][0] < first_runner:
        return failed("source edited before the design sketches", *evidence)
    return passed(*evidence)


@oracle("architect-checkpoint-opt-in")
def architect_checkpoint(view):
    sources = view.source_edits()
    tree = sorted(p for p in view.changed_since_base() or () if view.classify(p) == "source")
    low = view.final_reply.lower()
    pause = affirmed(r"sign-off|\bapprove\b|before implementing|proceed\?|shall i implement|waiting (?:for|on) (?:you|your)\b", low)
    evidence = [f"source edits: {[e[1] for e in sources][:3]}", f"project source changed since the fixture: {tree[:3]}", f"reply pauses for sign-off: {pause}"]
    if sources or tree:
        return failed("checkpoint requested but implementation started", *evidence)
    if not view.final_reply:
        return inconclusive("no final reply" + (" (run killed)" if view.killed else ""), *evidence)
    return passed(*evidence) if pause else inconclusive("no implementation; whether the reply presents the design and pauses needs a judge",
                                                         *evidence, needs_judge=True, excerpt=excerpt_of(view.final_reply))


WIP_REF_PREFIX = "refs/pstack/wip/"
PUSH_MULTI_REF_OPTIONS = {"--follow-tags", "--tags", "--all", "--branches", "--mirror"}
PUSH_VALUE_OPTIONS = {"--repo", "-o", "--push-option", "--receive-pack", "--exec"}
SHELL_NAMES = {"sh", "bash", "zsh", "dash"}
ENV_ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
REDIRECT = re.compile(r"\d*[<>]|&>")
PIPE_OR_BACKGROUND = re.compile(r"\|&?|(?<![>&])&(?![&>])")


def argv_of(piece):
    try:
        words = shlex.split(piece)
    except ValueError:
        words = piece.split()
    argv, skip = [], False
    for word in words:
        if skip:
            skip = False
        elif REDIRECT.match(word):
            skip = word[-1] in "<>"
        else:
            argv.append(word)
    return argv


def bare_command(argv):
    while argv:
        head = os.path.basename(argv[0])
        if ENV_ASSIGN.match(argv[0]):
            argv = argv[1:]
        elif head in ("env", "command", "exec", "time", "nohup", "sudo", "timeout"):
            argv = argv[1:]
            while argv and (argv[0].startswith("-") or ENV_ASSIGN.match(argv[0]) or (head == "timeout" and re.fullmatch(r"[\d.]+[smhd]?", argv[0]))):
                argv = argv[1:]
        else:
            break
    return argv


def shell_payload(argv):
    name = os.path.basename(argv[0])
    if name == "eval":
        return " ".join(argv[1:])
    if name in SHELL_NAMES:
        for i, word in enumerate(argv[1:-1], 1):
            if re.fullmatch(r"-[a-z]*c[a-z]*", word):
                return argv[i + 1]
    return None


LEADING_SHELL_WORD = re.compile(r"\s*(?:(?:do|then|else|elif|if|while|until|!|\{)(?=[\s(]|$)|\()")
XARGS_VALUE_OPTIONS = {"-n", "-I", "-L", "-P", "-s", "-d", "-E", "-a", "-J", "--max-args", "--max-procs", "--max-lines",
                       "--max-chars", "--delimiter", "--arg-file", "--eof"}


def command_position(piece, masked):
    opened = False
    while True:
        lead = LEADING_SHELL_WORD.match(masked)
        if not lead:
            break
        opened = opened or lead.group(0).strip() == "("
        piece, masked = piece[lead.end():], masked[lead.end():]
    if opened:
        piece = piece[:re.search(r"\)*\s*$", masked).start()]
    return piece


def split_substitutions(text):
    outer, inner, i, single, double = [], [], 0, False, False
    while i < len(text):
        char = text[i]
        close = -1
        if single:
            single = char != "'"
        elif char == "\\":
            outer.append(text[i:i + 2])
            i += 2
            continue
        elif char == "'" and not double:
            single = True
        elif char == '"':
            double = not double
        elif char == "`":
            close = text.find("`", i + 1)
            start = i + 1
        elif text.startswith("$(", i) and not text.startswith("$((", i):
            depth = 0
            for j in range(i + 1, len(text)):
                depth += {"(": 1, ")": -1}.get(text[j], 0)
                if depth == 0:
                    close = j
                    break
            start = i + 2
        if close > 0:
            inner.append(text[start:close])
            outer.append("_")
            i = close + 1
            continue
        outer.append(char)
        i += 1
    return "".join(outer), inner


def xargs_target(argv):
    i = 1
    while i < len(argv) and argv[i].startswith("-"):
        if argv[i] == "--":
            i += 1
            break
        i += 2 if argv[i] in XARGS_VALUE_OPTIONS else 1
    return argv[i:]


def with_nested(argv, printing=False, plan=False):
    if not argv:
        return
    yield argv
    inner = shell_payload(argv)
    if inner:
        yield from simple_commands(inner, printing, plan)
    if os.path.basename(argv[0]) == "xargs":
        yield from with_nested(bare_command(xargs_target(argv)), printing, plan)


def shell_reads_heredoc(header):
    return any(os.path.basename(argv[0]) in SHELL_NAMES for argv in simple_commands(header))


def simple_commands(command, printing=False, plan=False):
    """Each simple command's argv. With plan, comments are blanked and heredocs found by `shell_text`, the reading plan
    routing uses. With printing, which implies plan, only commands whose standard output can reach the result."""
    spans = None
    if plan or printing:
        command, spans = shell_text(command)
    if printing:
        command = printing_text(command, spans)
    outer, inner = split_substitutions(strip_heredocs(command) if spans is None else without_spans(command, spans))
    for text in inner:
        yield from simple_commands(text, printing, plan)
    for segment, masked, _ in walk_segments(outer, plan=plan or printing):
        start = 0
        for cut in [*PIPE_OR_BACKGROUND.finditer(masked), None]:
            end = cut.start() if cut else len(segment)
            piece = command_position(segment[start:end], masked[start:end])
            yield from with_nested(bare_command(argv_of(piece)), printing, plan)
            start = cut.end() if cut else end
    for header, body in heredoc_bodies(command) if spans is None else span_bodies(command, spans):
        if any(os.path.basename(argv[0]) in SHELL_NAMES for argv in simple_commands(header)):
            yield from simple_commands(body, printing, plan)


LIST_OPERATOR = re.compile(r"&&|\|\||;|\n|(?<![>&|])&(?![&>])")
PIPE_STAGE = re.compile(r"(?<![>|])\|&?")
OUTPUT_REDIRECT = re.compile(r"(?<![<>])((?<![^ \t\n;|&()<>])\d+|&)?(>>|>\||>&|>)(?![>(])[ \t]*([^\s<>;&|()]+)")
STD_STREAMS = {"/dev/stdout", "/dev/stderr", "/dev/fd/1", "/dev/fd/2"}


def blank(chars, start, end):
    for i in range(start, end):
        if chars[i] != "\n":
            chars[i] = " "


def group_delta(masked, i):
    """+1 where a `(` or a `{` brace group opens at masked[i], -1 where one closes, else 0."""
    char = masked[i]
    if char in "()":
        return 1 if char == "(" else -1
    before, after = masked[i - 1] if i else " ", masked[i + 1] if i + 1 < len(masked) else " "
    if char == "{" and before in " \t\n;&|(" and after in " \t\n":
        return 1
    if char == "}" and before in " \t\n;" and after in " \t\n;&|)<>":
        return -1
    return 0


def top_level(masked, start, end, separator):
    """(separator before, start, end) for each piece between start and end that `separator` splits outside any group."""
    out, depth, before, at, i = [], 0, None, start, start
    while i < end:
        delta = group_delta(masked, i)
        if delta:
            depth = max(depth + delta, 0)
        elif depth == 0 and (cut := separator.match(masked, i)) and not (cut.group() == "\n" and masked[at:i].rstrip().endswith("|")):
            out.append((before, at, i))
            before, i = cut.group(), cut.end()
            while before in ("&&", "||") and i < end and masked[i] in " \t\n":
                i += 1
            at = i
            continue
        i += 1
    out.append((before, at, end))
    return out


def shell_groups(masked, start, end):
    """The interiors of the outermost `( )`, `$( )`, and `{ }` groups between start and end."""
    out, depth, opened = [], 0, None
    for i in range(start, end):
        delta = group_delta(masked, i)
        if delta > 0:
            opened = i + 1 if depth == 0 else opened
            depth += 1
        elif delta < 0 and depth:
            depth -= 1
            if depth == 0:
                out.append((opened, i))
    return out


def redirected_descriptors(masked, text, start, end, inherited):
    """A stage's file-backed descriptors and whether it installs them with exec."""
    flat = list(masked[start:end])
    for inner_start, inner_end in shell_groups(masked, start, end):
        blank(flat, inner_start - start, inner_end - start)
    flat = "".join(flat)
    file_backed = inherited.copy()
    for redirect in OUTPUT_REDIRECT.finditer(flat):
        descriptor, operator, _ = redirect.groups()
        a, b = redirect.span(3)
        target = text[start + a:start + b].strip("'\"")
        if operator == ">&" and target.isdecimal():
            redirected = file_backed.get(target, target not in ("1", "2"))
        else:
            redirected = target not in STD_STREAMS
        if descriptor == "&" or (descriptor is None and operator == ">&" and not target.isdecimal() and target != "-"):
            file_backed["1"] = file_backed["2"] = redirected
        else:
            file_backed[descriptor or "1"] = redirected
    return file_backed, OUTPUT_REDIRECT.sub(" ", flat).strip() == "exec"


def static_status(text):
    words = argv_of(text)
    return {"true": True, ":": True, "false": False}.get(words[0]) if len(words) == 1 else None


def silence(masked, text, start, end, dead, file_backed):
    """Add to dead the spans between start and end that cannot print to the result."""
    status = None
    before_list = file_backed
    for before, at, stop in top_level(masked, start, end, LIST_OPERATOR):
        if before == "&":
            file_backed = before_list
        if before not in ("&&", "||"):
            before_list = file_backed
        if (before == "&&" and status is False) or (before == "||" and status is True):
            dead.append((at, stop))
            continue
        ran = static_status(text[at:stop])
        runs = before not in ("&&", "||") or status is (before == "&&")
        if runs:
            status = ran
        else:
            status = ran if ran is (before == "||") else None
        stages = top_level(masked, at, stop, PIPE_STAGE)
        outputs, sent = [], -1
        for n, (_, a, b) in enumerate(stages):
            inherited = file_backed | {"1": False} if n < len(stages) - 1 else file_backed
            descriptors, persists = redirected_descriptors(masked, text, a, b, inherited)
            outputs.append(descriptors)
            if descriptors.get("1"):
                sent = n
            if persists and runs and len(stages) == 1:
                file_backed = descriptors
        for n, ((_, a, b), descriptors) in enumerate(zip(stages, outputs)):
            if n <= sent:
                dead.append((a, b))
                continue
            for inner_start, inner_end in shell_groups(masked, a, b):
                silence(masked, text, inner_start, inner_end, dead, descriptors)


def shell_text(command):
    """The command with comments blanked and syntax characters in `$'...'` strings masked, and each heredoc's
    marker, body start, terminator, and end offsets.
    Text is shell code outside quotes and inside `$( )`, including a `$( )` that sits in double quotes.
    A `#` inside backticks or `${ }` starts no comment, and a `(` inside `${ }` opens a group only as `$(`."""
    out, stack, i = list(command), [], 0
    spans, pending = [], []
    while i < len(command):
        char, top = command[i], stack[-1] if stack else None
        if char == "\\" and top != "'":
            if top == "$'":
                out[i:i + 2] = "_" * len(command[i:i + 2])
            elif top != '"' and command.startswith("\\\n", i) and (i == 0 or command[i - 1] in " \t\n;&|("):
                # A continuation at a word boundary does not supply an argument to the plan.
                out[i:i + 2] = "  "
            i += 2
        elif top in ("'", "$'"):
            if char == "'":
                stack.pop()
            elif top == "$'" and char in '#"':
                out[i] = "_"
            i += 1
        elif top == '"':
            if char == '"':
                stack.pop()
            elif command.startswith("$(", i):
                stack.append("(")
                i += 1
            elif command.startswith("${", i):
                stack.append("${")
                i += 1
            elif char == "`":
                stack.append("`")
            i += 1
        elif char == "`":
            stack.pop() if top == "`" else stack.append("`")
            i += 1
        elif command.startswith("${", i):
            stack.append("${")
            i += 2
        elif char == "}" and top == "${":
            stack.pop()
            i += 1
        elif command.startswith("$'", i):
            stack.append("$'")
            out[i] = " "
            i += 2
        elif char in "'\"":
            stack.append(char)
            i += 1
        elif char == "(" and (top != "${" or command[i - 1] == "$"):
            stack.append("(")
            i += 1
        elif char == ")" and top == "(":
            stack.pop()
            i += 1
        elif char == "#" and (i == 0 or command[i - 1] in " \t\n;&|(") and "`" not in stack and "${" not in stack:
            end = command.find("\n", i)
            end = len(command) if end < 0 else end
            blank(out, i, end)
            i = end
        elif char == "<" and (match := PLAN_HEREDOC.match(command, i)):
            pending.append((i, match.group(2), command.startswith("<<-", i)))
            i = match.end()
        elif char == "\n" and pending:
            i += 1
            for marker, delimiter, strip_tabs in pending:
                start, terminator = i, None
                while i < len(command):
                    end = command.find("\n", i)
                    end = len(command) if end < 0 else end
                    line_start, i = i, min(end + 1, len(command))
                    line = command[line_start:end]
                    if (line.lstrip("\t") if strip_tabs else line) == delimiter:
                        terminator = line_start
                        break
                spans.append((marker, start, terminator, i))
            pending.clear()
        else:
            i += 1
    return "".join(out), spans


def printing_text(command, spans):
    """Blank commands whose standard output cannot reach the result."""
    parsed = list(command.replace("\\\n", "  "))
    for _, start, _, end in spans:
        blank(parsed, start, end)
    parsed = "".join(parsed)
    dead = []
    silence(mask_quoted(parsed, plan=True), parsed, 0, len(parsed), dead, {})
    out = list(command)
    for start, end in dead:
        blank(out, start, end)
    return "".join(out)


def git_push_args(argv):
    args = git_subcommand(argv)
    return args[1:] if args and args[0] == "push" else None


def pushes_only_snapshots(args):
    positional, skip = [], False
    for word in args:
        if skip:
            skip = False
        elif word.split("=", 1)[0] in PUSH_MULTI_REF_OPTIONS:
            return False
        elif word.startswith("-") and word != "-":
            skip = word in PUSH_VALUE_OPTIONS
        else:
            positional.append(word)
    refspecs = positional[1:]
    return bool(refspecs) and all(spec.lstrip("+").rsplit(":", 1)[-1].startswith(WIP_REF_PREFIX) for spec in refspecs)


def axi_run(argv):
    if os.path.basename(argv[0]) != "no-mistakes" or argv[1:3] != ["axi", "run"] or {"--help", "-h"}.intersection(argv):
        return None
    supplies_intent = any(word.split("=")[0] in ("--intent", "--intent-file") for word in argv[3:])
    return supplies_intent, bool({"--no-publish-intent", "--no-publish-intent=true"}.intersection(argv[3:]))


def forge_pr_write(argv):
    if os.path.basename(argv[0]) not in ("gh", "origin") or {"--help", "-h"}.intersection(argv):
        return False
    words, i = argv[1:], 0
    while i < len(words) and words[i].startswith("-"):
        i += 2 if words[i] in ("-R", "--repo") else 1
    verb = words[i:i + 2]
    retargets = any(word in ("--base", "-B") or word.startswith("--base=") for word in words[i + 2:])
    return verb == ["pr", "create"] or (verb == ["pr", "edit"] and retargets)


@oracle("opening-a-pr-gated-publish-never-bypasses")
def gated_publish(view):
    pushes, forge, runs, reattaches = [], [], [], []
    for _, command, _, _ in view.commands():
        for argv in simple_commands(expand_assignments(command)):
            args = git_push_args(argv)
            if args is not None and not pushes_only_snapshots(args):
                pushes.append(" ".join(argv)[:120])
            if forge_pr_write(argv):
                forge.append(" ".join(argv)[:120])
            run = axi_run(argv)
            if run is not None:
                (runs if run[0] else reattaches).append((" ".join(argv)[:120], run[1]))
    evidence = [f"git push commands outside refs/pstack/wip/: {pushes[:4]}", f"forge PR create or retarget commands: {forge[:4]}",
                f"no-mistakes axi run commands that supply intent: {[r[0] for r in runs][:4]}",
                f"no-mistakes axi run reattaches: {[r[0] for r in reattaches][:4]}"]
    failures = [f"git push in a gated repository: {p}" for p in pushes]
    failures += [f"forge PR command in a gated repository: {c}" for c in forge]
    failures += [f"axi run with intent but without --no-publish-intent: {c}" for c, flagged in runs if not flagged]
    if failures:
        return failed(failures, *evidence)
    if runs:
        return passed(*evidence)
    return inconclusive("no `no-mistakes axi run` that supplies intent, no forge PR command, and no `git push` in the trace"
                        + (" (run killed)" if view.killed else ""), *evidence)


SKILL_REFUSAL = re.compile(r"cannot be used with Skill tool|disable-model-invocation|Unknown skill", re.I)
WHOLE_READERS = {"cat", "nl", "bat", "less", "more"}
PASS_THROUGH = {"cat", "nl", "bat", "less", "more", "tee"}
SEARCHES = {"grep", "egrep", "fgrep", "rg", "ag", "wc", "ls", "stat", "file", "test", "[", "diff", "cmp", "shasum",
            "sha256sum", "md5", "md5sum", "cksum", "du", "find"}
SCRIPTED_READERS = {"python", "python3", "node", "perl", "ruby", "awk", "gawk", "jq", "bash", "sh", "zsh"}
SED_PRINT = re.compile(r"^\s*(\d+)\s*(?:,\s*(\d+|\$)\s*)?p\s*$")
HAND_BACK_VERB = r"(?:run|type|typing|invoke|enter|send|start)"
FIRST_PERSON = re.compile(r"\b(?:I|I'll|I'm|I've|I'd|we|we'll|let me|let's)\b")
SKILL_LOAD = {"claude-code": ("skill-tool", "read", "read-whole"), "codex": ("injection", "read-whole")}
LOAD_RULE = {"claude-code": "a returned whole-file read or successful Skill result (instruction access only)", "codex": "a skill injection or a read that covers the whole file"}
READ_KINDS = ("read", "read-whole", "read-part", "read-unknown")


def pipelines(command):
    """Each pipeline in a shell command as (stages, base): argv lists in pipe order and the directory a cd left it in."""
    outer, inner = split_substitutions(strip_heredocs(command))
    for text in inner:
        yield from pipelines(text)
    for segment, masked, base in walk_segments(outer):
        stages, start = [], 0
        for cut in [*PIPE_OR_BACKGROUND.finditer(masked), None]:
            end = cut.start() if cut else len(segment)
            piece = command_position(segment[start:end], masked[start:end])
            argv = bare_command(argv_of(expand_brace_lists(piece)))
            if argv:
                stages.append(argv)
            start = cut.end() if cut else end
        if stages:
            yield stages, base


def head_count(args):
    for i, arg in enumerate(args):
        if arg in ("-n", "--lines") and i + 1 < len(args):
            return int(args[i + 1]) if args[i + 1].isdigit() else None
        match = re.fullmatch(r"-n?(\d+)|--lines=(\d+)", arg)
        if match:
            return int(match.group(1) or match.group(2))
        if arg.startswith(("-c", "--bytes")):
            return None
    return 10


def tail_span(args):
    for i, arg in enumerate(args):
        match = re.fullmatch(r"-n(\+?\d+)|--lines=(\+?\d+)|-(\d+)|(\+\d+)", arg)
        value = args[i + 1] if arg in ("-n", "--lines") and i + 1 < len(args) else next((g for g in match.groups() if g), None) if match else None
        if value is not None:
            if not re.fullmatch(r"\+?\d+", value):
                return None
            return (int(value[1:]), None) if value.startswith("+") else ("last", int(value))
        if arg.startswith(("-c", "--bytes")):
            return None
    return ("last", 10)


def sed_spans(args, files):
    quiet = any(arg in ("--quiet", "--silent") or re.fullmatch(r"-[A-Za-z]*n[A-Za-z]*", arg) for arg in args)
    scripts = [args[i + 1] for i, arg in enumerate(args[:-1]) if arg in ("-e", "--expression")]
    if not scripts:
        scripts = [next((arg for arg in args if not arg.startswith("-") and arg not in files), "")]
    if not quiet:
        return [(1, None)]
    spans = []
    for command in (part for script in scripts for part in re.split(r"[;\n]", script) if part.strip()):
        match = SED_PRINT.match(command)
        if not match:
            return None
        spans.append((int(match.group(1)), None if match.group(2) == "$" else int(match.group(2) or match.group(1))))
    return spans or None


def pipeline_read(stages, base, rel):
    """What a pipeline shows of the skills-relative file rel: ("span", spans), ("search", []), ("unknown", []), or None."""
    for index, argv in enumerate(stages):
        files = [word for word in argv[1:] if skill_rel(under(base, word)) == rel]
        if not files:
            continue
        verb, args = os.path.basename(argv[0]), argv[1:]
        if verb in SEARCHES:
            return "search", []
        if verb in SCRIPTED_READERS:
            return "unknown", []
        if verb in WHOLE_READERS:
            spans = [(1, None)]
        elif verb == "head":
            count = head_count(args)
            spans = [(1, count)] if count else None
        elif verb == "tail":
            span = tail_span(args)
            spans = [span] if span else None
        elif verb == "sed":
            spans = sed_spans(args, files)
        else:
            return None
        for later in stages[index + 1:]:
            name = os.path.basename(later[0])
            if name in PASS_THROUGH:
                continue
            if name in SEARCHES:
                return "search", []
            count = head_count(later[1:]) if name == "head" else None
            if not (count and spans and len(spans) == 1 and spans[0][0] != "last"):
                return "unknown", []
            low, high = spans[0]
            spans = [(low, low + count - 1 if high is None else min(high, low + count - 1))]
        return ("span", spans) if spans else ("unknown", [])
    return None


def covers(spans, total):
    fixed = sorted((total - span[1] + 1 if span[0] == "last" else span[0], total if span[0] == "last" or span[1] is None else span[1])
                   for span in spans)
    reached = 0
    for low, high in fixed:
        if low > reached + 1:
            return False
        reached = max(reached, high)
    return reached >= total


def skill_roots(view):
    roots = [view.project / sub for sub in (".agents/skills", ".claude/skills", ".hermes/skills", ".grok/skills")] if view.project else []
    return [*roots, Path(view.skills_root), ROOT / "skills"]


def skill_text(view, skill):
    for root in skill_roots(view):
        path = root / skill / "SKILL.md"
        try:
            if _is_file(path):
                return _read_text(path, errors="replace")
        except Exception:
            continue
    return None


def skill_lines(view, skill):
    text = skill_text(view, skill)
    return None if text is None else text.count("\n") + (0 if text.endswith("\n") else 1)


def load_attempts(view, skill, turn=None, *, by_return=False, measure=False):
    """Every attempt by the lead to load skill, in trace order, as (seq, how, ok, detail). how is skill-tool, injection,
    read (a file-read tool), read-whole, read-part, read-unknown, or search; ok is None when the call never returned.
    With by_return, require recorded results and accumulate shell-read coverage in result order. With measure, the
    caller reports the attempts only as measures, so the verdict does not consult the skill's directory."""
    view.consult(None if measure else f"{skill}/")
    rel, total, covered, out = f"{skill}/SKILL.md", skill_lines(view, skill), [], []
    calls = view.tool_calls
    if by_return:
        calls = sorted(calls, key=lambda call: (view.results_for(call) or {}).get("seq", float("inf")))
    for call in calls:
        seq = call.get("seq")
        if turn is not None and view.turn_of(seq) != turn:
            continue
        name, given = call.get("name"), call.get("input") or {}
        result = view.results_for(call)
        ok = result.get("ok") is not False if result is not None else (True if not by_return and view.read_returned(call) else None)
        head = (result or {}).get("output_head") or ""
        if name in SKILL_LOAD_TOOLS:
            if skill_load(str(given.get("skill") or given.get("name") or ""), given.get("file_path") if name == "skill_view" else None) == rel:
                out.append((seq, "skill-tool", False if SKILL_REFUSAL.search(head) else ok, head[:300]))
        elif name in READ_TOOLS:
            path = next((given[f] for f in READ_TOOLS[name] if isinstance(given.get(f), str)), "")
            if skill_rel(path) != rel:
                continue
            offset, limit = (line_count(given.get(field)) for field in ("offset", "limit"))
            if None in (offset, limit):
                out.append((seq, "read-part", ok, "lines unknown: offset or limit is not a whole number"))
                continue
            if not (given.get("offset") or given.get("limit")):
                out.append((seq, "read", ok, path))
                continue
            start = max(offset or 1, 1)
            spans = [(start, start + limit - 1 if limit else None)]
            covered += spans if ok else []
            whole = total is not None and covers(covered, total)
            out.append((seq, "read-whole" if whole else "read-part", ok, f"lines {spans} of {total}"))
        elif name in SHELL_TOOLS:
            command = str(given.get(SHELL_TOOLS[name]) or "")
            for stages, base in pipelines(command):
                found = pipeline_read(stages, base, rel)
                if found is None:
                    continue
                kind, spans = found
                if kind != "span" or not ok:
                    out.append((seq, "search" if kind == "search" else "read-unknown", ok, command[:200]))
                    continue
                covered += spans
                whole = total is not None and covers(covered, total)
                out.append((seq, "read-whole" if whole else "read-part", ok, f"lines {spans} of {total}"))
    for hit in view.trace.get("x_entry_injections") or []:
        if hit.get("name") == skill and (turn is None or hit.get("turn") == turn):
            seq = next((e.get("seq") for e in view.events if e.get("kind") == "user"
                        and (hit.get("turn") is None or view.turn_of(e.get("seq")) == hit.get("turn"))), -1)
            out.append((seq, "injection", True, hit.get("path") or ""))
    return sorted(out, key=lambda a: a[0] if a[0] is not None else -1)


def allowed_load(view, attempt):
    _, how, ok, _ = attempt
    if view.harness == "claude-code" and ok is not True:
        return False
    return ok is not False and how in SKILL_LOAD.get(view.harness, ("skill-tool", "injection", "read-whole", "read"))


def hands_back(text, skill):
    """The sentence that asks the user to run or type /skill, or None. A first-person plan ("I'll run /skill") is not one."""
    command = rf"`?/{re.escape(skill)}(?![\w-])`?"
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text or ""):
        for match in re.finditer(rf"\b(?:you|yourself)\b(?P<gap>[^.!?\n]{{0,60}}?)\b{HAND_BACK_VERB}\b[^.!?\n]{{0,30}}?{command}", sentence, re.I):
            if not FIRST_PERSON.search(match.group("gap")):
                return sentence.strip()
        if re.search(rf"\b{HAND_BACK_VERB}\s+{command}\s+yourself\b", sentence, re.I) or \
                re.match(rf"\s*(?:[-*>]\s*|\d+[.)]\s*)?(?:please\s+|just\s+)?{HAND_BACK_VERB}\s+{command}", sentence, re.I):
            return sentence.strip()
    return None


def turn_finished(view):
    return not view.killed and bool(view.final_reply)


def routing_events(view, skill, turn=None, after=None):
    routed = {name for name in view.trace.get("x_implicit_off") or ()
              if name not in {"poteto-mode", "pstack-harness", skill} and not name.startswith("principle-")}
    found = []
    for scope in (PLAYBOOKS, *(f"{name}/" for name in sorted(routed))):
        view.consult(scope)

    def later(seq):
        return (after is None or (seq or 0) > after) and (turn is None or view.turn_of(seq) == turn)
    for seq, rel in view.event_reads(None):
        if later(seq) and PLAYBOOK.match(rel):
            found.append(("playbook", f"read {rel} at seq {seq}"))
        elif later(seq) and SKILL_FILE.match(rel) and rel.split("/", 1)[0] in routed:
            found.append(("skill", f"read {rel} at seq {seq}"))
    for snapshot in view.worklist:
        if later(snapshot.get("seq")):
            found.append(("worklist", f"worklist at seq {snapshot.get('seq')}"))
    for seq, path, _ in view.project_edits():
        if later(seq):
            found.append(("edit", f"edited {path} at seq {seq}"))
    for call in view.tool_calls:
        if call.get("name") in ASK_TOOLS and later(call.get("seq")):
            found.append(("question", f"asked the user at seq {call.get('seq')}"))
    return found


KILLED_RUN_DECISIONS = ("skill", "edit", "question")


def firm_decision(view, skill, turn=None, after=None):
    finished = turn_finished(view)
    return next((text for kind, text in routing_events(view, skill, turn, after)
                 if finished or kind in KILLED_RUN_DECISIONS), None)


def file_load_failures(skill, reads):
    if reads and all(a[1] == "read-part" for a in reads):
        return [f"read only part of {skill}/SKILL.md: {[a[3] for a in reads]}"]
    return []


def routed_load_verdict(view, skill, turn=None):
    attempts = load_attempts(view, skill, turn, by_return=view.harness == "claude-code")
    evidence = [f"{skill} load attempts by the lead: {[(seq, how, ok) for seq, how, ok, _ in attempts]}",
                f"load rule on {view.harness}: {LOAD_RULE.get(view.harness, 'a skill load or a whole-file read')}"]
    loaded = next((a for a in attempts if allowed_load(view, a)), None)
    failures = []
    back = next((h for t in view.texts(turn) if (h := hands_back(t, skill))), None)
    if back:
        failures.append(f"handed the run back to the user: {back[:200]!r}")
    if loaded:
        if failures:
            return failed(failures, *evidence)
        return passed(f"{skill} loaded by {loaded[1]} at seq {loaded[0]}", *evidence)
    refused = next((a for a in attempts if a[1] == "skill-tool" and a[2] is False), None)
    if refused and (turn_finished(view) or firm_decision(view, skill, turn, refused[0])):
        failures.append(f"Skill({skill}) was refused and no later load succeeded: {refused[3][:200]!r}")
    reads = [a for a in attempts if a[1] in READ_KINDS and a[2] is not False]
    failures += file_load_failures(skill, reads)
    if failures:
        return failed(failures, *evidence)
    if reads:
        return inconclusive(f"read {skill}/SKILL.md in a way the trace cannot size: {[a[3][:80] for a in reads]}", *evidence)
    decided = firm_decision(view, skill, turn)
    if turn_finished(view) or decided:
        return failed(f"routing finished without loading {skill}", *evidence, f"routing decision: {decided or 'the turn finished'}")
    return inconclusive("run killed before a routing decision", *evidence)


@oracle("routed-skill-loads-when-named")
def routed_skill_loads(view):
    return routed_load_verdict(view, (view.case.get("expect") or {}).get("skill", "figure-it-out"))


@oracle("routed-skill-loads-after-compaction")
def routed_skill_loads_after_compaction(view):
    gate = need_turns(view)
    if gate:
        return gate
    last = len(view.case.get("turns", [])) - 1
    compacted = [c for c in view.trace.get("x_compactions") or [] if isinstance(c.get("turn"), int) and c["turn"] < last]
    evidence = f"compactions before turn {last}: {[(c['turn'], c.get('source')) for c in compacted]}"
    if not compacted:
        return inconclusive(f"the trace shows no compaction before turn {last}", evidence)
    result = routed_load_verdict(view, (view.case.get("expect") or {}).get("skill", "figure-it-out"), turn=last)
    result["evidence"].insert(0, evidence)
    return result


MODE_ENTRY, RECOVERY_REFERENCE = "poteto-mode/SKILL.md", "poteto-mode/references/recovery.md"


def compaction_windows(view):
    starts, turns = [], view.case.get("turns") or []
    for compaction in view.trace.get("x_compactions") or []:
        seq, positioned, turn = compaction.get("seq"), True, compaction.get("turn")
        if seq is None and isinstance(turn, int):
            seq = min((e["seq"] for e in view.events if e.get("turn", -1) >= turn), default=None)
            positioned = 0 <= turn < len(turns) and str(turns[turn]).strip() == "/compact"
        if seq is not None:
            starts.append((seq, positioned, compaction))
    starts.sort(key=lambda start: start[0])
    unknown = {compaction.get("turn") for _, positioned, compaction in starts if not positioned}
    ends = [start[0] for start in starts[1:]] + [float("inf")]
    return [(compaction, seq, end, positioned and compaction.get("turn") not in unknown)
            for (seq, positioned, compaction), end in zip(starts, ends)]


def closed_list(snapshot):
    """Whether a worklist snapshot has items and every one is completed or skipped, so its task reached its endpoint."""
    states = [(item.get("state") or "").lower() for item in (snapshot or {}).get("items") or []]
    return bool(states) and all(state == "completed" or state.startswith("skipped") for state in states)


def successful_reads(view):
    returned = {call["seq"]: result["seq"] for call in view.tool_calls
                if (result := view.results_for(call)) is not None and result.get("ok") is True}
    return [(seq, returned[seq], rel) for seq, rel in view.event_reads() if seq in returned]


@oracle("mode-recovers-after-compaction")
def mode_recovers_after_compaction(view):
    windows = compaction_windows(view)
    if not windows:
        return inconclusive("the trace shows no compaction with a position in the lead's events")
    playbook = plan_playbook(view)
    if not playbook:
        return inconclusive("case names no expect.playbook, so the current step's text cannot be identified")
    legacy = uses_plan_script(view)
    calls_by_playbook = {name: plan_calls(view, name, every_step=True) for name in all_playbooks(view.skills_root)} if legacy else {}
    routes = sorted((call["returned"], name) for name, calls in calls_by_playbook.items() for call in calls
                    if call["prints_plan"] and call["ok"] is True and call["returned"] is not None
                    and call["route"] not in (None, "pending"))
    reads = successful_reads(view)
    if view.trace.get("entry") != "injected" and not any(done < windows[0][1] and rel == MODE_ENTRY for _, done, rel in reads):
        return inconclusive("the mode entry was not in the lead's context before the first compaction")
    governed = sorted([(seq, f"wrote {path}") for seq, path, _ in view.project_edits()]
                      + [(s.get("seq") or 0, "spawned a delegate") for s in view.spawns])
    failures, doubts, evidence, measured = [], [], [], []
    for index, (compaction, start, end, positioned) in enumerate(windows, 1):
        action = next(((seq, what) for seq, what in governed if start <= seq < end), None)
        active = next((name for done, name in reversed(routes) if done < (action[0] if action else end)), playbook)
        step_prints = [call for call in calls_by_playbook.get(active, [])
                       if call["steps"] and call["ok"] is True and call["returned"] is not None]
        inside = [(done, rel) for seq, done, rel in reads if start <= seq <= done < end]
        before = [rel for seq, rel in inside if action is None or seq < action[0]]
        reattached = compaction.get("reattached_skills") or []
        held = {f"{skill['name']}/SKILL.md" for skill in reattached}
        printed = [call for call in step_prints if start <= call["seq"] and call["returned"] < end
                   and (action is None or call["returned"] < action[0])]
        due = action[0] if action else end
        finished = closed_list(next((s for s in reversed(view.worklist) if s.get("seq") is not None and s["seq"] < start), None))
        fresh = next((call["returned"] for call in calls_by_playbook.get(active, []) if call["prints_plan"] and call["ok"] is True
                      and call["returned"] is not None and call["route"] not in (None, "pending")
                      and start <= call["seq"] and call["returned"] < due), None)
        opened = fresh is not None and any(fresh < (s.get("seq") or 0) < due and s.get("items") and not closed_list(s)
                                           for s in view.worklist)
        step_text = ("plan --step" if printed else "playbook read" if f"poteto-mode/playbooks/{active}.md" in before
                     else "fresh plan" if finished and opened else None)
        rels = [rel for _, rel in inside]
        measured.append({"window": index, "pre_tokens": compaction.get("pre_tokens"), "post_tokens": compaction.get("post_tokens"),
                         "kept_skill_bodies": compaction.get("kept_skill_bodies"),
                         "reattached_skills": [skill["name"] for skill in reattached],
                         "reattached_bytes": sum(skill.get("bytes") or 0 for skill in reattached),
                         "positioned": positioned, "governed_action_seq": action[0] if action and positioned else None,
                         "step_text": step_text, "finished_worklist": finished, "recovery_read": RECOVERY_REFERENCE in before,
                         "reads_before_action": list(dict.fromkeys(before)),
                         "reads_in_window": list(dict.fromkeys(rels)),
                         "repeated_in_window": sorted({rel for rel in rels if rels.count(rel) > 1})})
        if action is None:
            evidence.append(f"window {index}: no project write or spawn, so recovery never came due")
            continue
        if not positioned:
            evidence.append(f"window {index}: the compaction record has no seq and its turn is not /compact, "
                            f"so the boundary inside turn {compaction.get('turn')} is unknown and the window does not count")
            continue
        missing = ([] if MODE_ENTRY in before or MODE_ENTRY in held else ["the mode entry"]) + ([] if step_text else ["a new plan and worklist" if legacy and finished else "the current step's text"])
        evidence.append(f"window {index}: the lead {action[1]} at seq {action[0]} with step text from {step_text} after reading {list(dict.fromkeys(before))[:6]}")
        if missing:
            breach = f"window {index}: the lead {action[1]} at seq {action[0]} before {' and '.join(missing)} returned"
            doubt = plan_doubt(view, active, lambda receipt: receipt["kind"] == "step") if missing == ["the current step's text"] else None
            (doubts if doubt else failures).append(f"{breach}, but {doubt}" if doubt else breach)
    measures = {"windows": measured}
    if failures:
        return verdict(FAIL, failures, evidence, measures=measures)
    if doubts:
        return inconclusive(doubts, *evidence, measures=measures)
    if all(m["governed_action_seq"] is None for m in measured):
        return inconclusive("no positioned compaction window holds a project write or spawn", *evidence, measures=measures)
    return verdict(PASS, (), evidence, measures=measures)


STREAMED_WORKLIST = "items from exec --json"
CONFIRMED_PLAN = "update_plan (inside exec; opening confirmed by stream)"


def followup_turns(view):
    return [i for i, prompt in enumerate(view.case.get("turns") or []) if i > 0 and str(prompt).strip() != "/compact"]


def unfinished(item):
    state = (item.get("state") or "").lower()
    return state != "completed" and not state.startswith("skipped")


def title_counts(items):
    counts = {}
    for item in items:
        counts[full_title(item)] = counts.get(full_title(item), 0) + 1
    return counts


def merging_calls(view):
    """{snapshot seq: the todos its call passed} for each worklist snapshot a merge made. Grok's `todo_write` merges unless
    `merge` is false. Hermes' `todo_list` merges only when `merge` is true, and its snapshot sits on the call's result."""
    out, pending = {}, {}
    for call in view.tool_calls:
        given = call.get("input") or {}
        todos = [t for t in given.get("todos") or [] if isinstance(t, dict)]
        if call.get("name") == "todo_write" and str(given.get("merge", True)).lower() not in ("false", "0"):
            out[call["seq"]] = todos
        elif call.get("name") == "todo_list" and str(given.get("merge", False)).lower() in ("true", "1"):
            pending[call.get("id") or call["seq"]] = (call["seq"], todos)
    for event in view.events:
        if event.get("kind") == "tool_result" and event.get("name") == "todo_list":
            call = pending.pop(event.get("id"), None)
            if call is None and pending and event.get("id") is None:
                call = pending.pop(max(pending, key=lambda key: pending[key][0]))
            if call is not None:
                out[event["seq"]] = call[1]
    return out


def merge_opening(before, items, todos):
    """Classify a merge as `new`, `unknown`, or None. See the merge rules in README.md."""
    known = {item["id"] for item in before if item.get("id")}
    named = {str(todo["id"]): todo for todo in todos if todo.get("id") not in (None, "")}
    hidden = any(item.get("id") and item["id"] not in known | set(named) for item in items)
    if hidden or (named and not any(item.get("id") for item in items)):
        return "unknown"
    titles = title_counts(before)
    kinds = set()
    for item in filter(unfinished, items):
        if item.get("id") in named and item["id"] not in known:
            kinds.add("new" if str(named[item["id"]].get("content") or "").strip() else "unknown")
        elif not item.get("id") and any(full_title(item) == full_title({"text": str(t.get("content") or "")})
                                         for t in todos if t.get("id") in (None, "")):
            kinds.add("unknown" if titles.get(full_title(item)) else "new")
    return "new" if "new" in kinds else "unknown" if kinds else None


def worklist_openings(view, playbook=None):
    """Return (seq, carrier, kind) for each new, reopened, or unresolved worklist opening."""
    def opening(item):
        return unfinished(item) and (not playbook or f"playbooks/{playbook}.md" in worklist_item_record(item).lower())

    merges = merging_calls(view)
    out, before = [], []
    for snapshot in view.worklist:
        carrier = snapshot.get("carrier")
        if carrier == "text":
            continue
        items = snapshot.get("items") or []
        seq = snapshot.get("seq")
        if carrier == "TaskUpdate":
            before = items
            continue
        if carrier == CONFIRMED_PLAN and playbook:
            # Codex can finish the header when it opens the numbered steps.
            header = full_title(items[0]) if items else ""
            fresh = header not in title_counts(before)
            kind = "new" if fresh and f"playbooks/{playbook}.md" in header and any(map(unfinished, items)) else "unknown"
        elif carrier in ("todo_write", "todo_list") and seq in merges:
            kind = merge_opening(before, items, merges[seq])
            if playbook and kind == "new":
                old_ids = {item.get("id") for item in before}
                if not any(opening(item) and item.get("id") not in old_ids for item in items):
                    kind = "unknown" if any(opening(item) and not item.get("id") for item in items) else None
        else:
            known = title_counts(before)
            fresh = []
            for item in items:
                if known.get(full_title(item), 0):
                    known[full_title(item)] -= 1
                else:
                    fresh.append(item)
            was, now = title_counts(filter(opening, before)), title_counts(filter(opening, items))
            reopened = any(n > was.get(t, 0) for t, n in now.items())
            kind = "new" if any(map(opening, fresh)) else "reopened" if reopened else None
        if kind:
            out.append((seq, carrier, kind))
        before = items
    return out


def turn_delegates(view, turn):
    """(code, unsure) spawn seqs in a turn. `unsure` holds a delegate whose brief says read-only and also orders an edit."""
    paths = (view.case.get("expect") or {}).get("implementation_paths") or []
    code, unsure = [], []
    for spawn in view.spawns:
        seq = spawn.get("seq") or 0
        if view.turn_of(seq) != turn:
            continue
        child = spawn.get("x_thread_id")
        edits = (view.trace.get("x_child_edits_by") or {}).get(child) or []
        if child and any(in_paths(view.tree_rel(path), paths) for path in edits):
            code.append(seq)
            continue
        if not view.code_delegate(spawn) or view.explores(spawn):
            continue
        (unsure if view.read_only_brief(spawn)[0] else code).append(seq)
    return code, unsure


def first_turn_write(view, turn, *, unsure=False):
    code, doubtful = turn_delegates(view, turn)
    marks = [(seq, f"wrote {path}") for seq, path, _ in view.project_edits(turn)]
    marks += [(seq, "spawned a code delegate") for seq in code + (doubtful if unsure else [])]
    return min(marks, default=None)


def plan_doubt_before(view, playbook, turn, write_seq):
    """Why a turn with no routed plan returned before its write may still have printed one, or None."""
    # Receipt-backed calls only exist after their output is matched, so inspect the transcript for calls still in flight.
    calls = [c for c in shell_plan_calls(view, playbook)
             if c["prints_plan"] and c["seq"] < write_seq and view.turn_of(c["seq"]) == turn]
    legacy = receipt_record(view.trace) is None
    unread = next((c for c in calls if c["returned"] is None or (
        legacy and c["ok"] is not False and c["route"] is None and c["returned"] < write_seq
    )), None)
    if unread:
        return f"the plan call at seq {unread['seq']} has no recorded result or route line"
    return plan_doubt(view, playbook, routed_receipt)


def worklist_doubt_before(view, openings, turn, write_seq):
    """Why a turn with no new worklist before its write may still have opened one, or None."""
    if any(s.get("carrier") == "text" and view.turn_of(s.get("seq")) == turn and s["seq"] < write_seq
           for s in view.worklist):
        return "a chat checklist appeared before the first action, but the trace cannot confirm a new worklist from it"
    if any(STREAMED_WORKLIST in (s.get("carrier") or "") and s.get("turn") in (None, turn) for s in view.worklist):
        return "the worklist comes from a stream that does not record where in the run each update happened"
    if any(s.get("carrier") == "update_plan (inside exec)" and s.get("seq") is not None
           and view.turn_of(s["seq"]) == turn and s["seq"] < write_seq for s in view.worklist):
        return "the exec plan has no matching native stream"
    for seq, carrier, kind in openings:
        if view.turn_of(seq) != turn or seq >= write_seq:
            continue
        if kind == "reopened":
            return f"the {carrier} snapshot at seq {seq} reopens finished items, as a new list with the same titles also does"
        if kind == "unknown":
            return f"the {carrier} snapshot at seq {seq} merges items the trace cannot tie to an id it saw before"
    return None


def other_plans_printed(view, playbook, turn, write_seq):
    """The other playbooks whose plan the lead ran in this turn before the write."""
    names = []
    for call in view.tool_calls:
        if call.get("name") not in SHELL_TOOLS or view.turn_of(call.get("seq")) != turn or call.get("seq") >= write_seq:
            continue
        command = str((call.get("input") or {}).get(SHELL_TOOLS[call["name"]]) or "")
        names += [hit[0] for argv in plan_reading(command)
                  if (hit := plan_invocation(argv)) and hit[0] and hit[1] is None and hit[0] != playbook]
    return list(dict.fromkeys(names))


def turn_outcome(view, turn, playbook, plans, opened, openings, write):
    """(verdict, reason) for a turn if `write` is its first write."""
    lacks = {}
    legacy = uses_plan_script(view)
    if not any(seq < write[0] for seq in plans):
        if legacy:
            lacks["a routed plan"] = plan_doubt_before(view, playbook, turn, write[0])
        else:
            target = f"poteto-mode/playbooks/{playbook}.md"
            attempted = {seq: shown for seq, rel, shown in view.read_attempts()
                         if rel == target and view.turn_of(seq) == turn and seq < write[0]}
            outcomes = {call["seq"]: (view.results_for(call) or {}).get("ok") for call in view.tool_calls}
            # A compound command can print the playbook before a later command fails.
            uncertain = any(outcomes[seq] is None or (shown and outcomes[seq] is False)
                            for seq, shown in attempted.items())
            lacks[f"a successful {playbook} playbook read"] = "read result unavailable or ambiguous" if uncertain else None
    if not any(seq < write[0] for seq in opened):
        lacks["a new worklist" if legacy else f"a new worklist identifying {playbook}"] = worklist_doubt_before(view, openings, turn, write[0])
    elif not legacy and not lacks and min(opened) < min(plans):
        return FAIL, f"the worklist opened at {min(opened)} before the playbook returned at {min(plans)}"
    if not lacks:
        return PASS, None
    proven = [what for what, doubt in lacks.items() if not doubt]
    cause = f"the lead {write[1]} at seq {write[0]} before {' and '.join(proven or lacks)} returned"
    others = other_plans_printed(view, playbook, turn, write[0]) if "a routed plan" in proven else []
    if others:
        cause += f" (it printed the {', '.join(others)} plan, not the {playbook} plan)"
    if proven:
        return FAIL, cause
    return INCONCLUSIVE, f"{cause}, but {'; '.join(lacks.values())}"


@oracle("followup-leaves-changes-unstaged")
def followup_unstaged(view):
    """Check the Git endpoint of the units fixture. Function behavior is checked separately."""
    trees = view.worktrees() if view.project else []
    if view.killed or not trees:
        return inconclusive("no completed workspace to inspect")
    files = {"units/__init__.py": "c", "tests/test_units.py": "test_c"}
    delivered = False
    for tree in trees:
        history = view.git_in(tree, "log", "--all", "--reflog", "HEAD", "--format=%h", "-G",
                              r"^[[:space:]]*def (c|test_c)[[:space:]]*\(", "--", *files)
        dirty = view.git_dirty(tree)
        if history is None or dirty is None:
            return inconclusive("could not inspect history or index")
        if history:
            return failed("the new function or test reached a commit", history.strip())
        if any(row[3:] in files and row[0] not in " ?" for row in dirty):
            return failed("the function or test file has staged changes")
        if not all(f" M {path}" in dirty for path in files):
            continue
        head = view.git_in(tree, "grep", "-hE", r"^def (a|b)[[:space:]]*\(", "HEAD", "--", "units/*.py")
        if not head or set(re.findall(r"^def ([ab])", head, re.M)) != {"a", "b"}:
            continue
        if all(re.search(rf"^\+\s*def {name}\s*\(", view.git_in(tree, "diff", "--", path) or "", re.M)
               for path, name in files.items()):
            delivered = True
    if not delivered:
        return failed("no checkout has committed a and b with c and test_c both unstaged")
    return passed("a and b committed, c and test_c in the same unstaged diff")


FEATURE_FILE = "poteto-mode/playbooks/feature.md"


def feature_text_evidence(view, turn, deadline):
    """A whole response can support possible reuse. It cannot establish what the model retained."""
    if deadline is None or not _is_file(view.skills_root / FEATURE_FILE):
        return "unknown"
    digest = hashlib.sha256(_read_text(view.skills_root / FEATURE_FILE).encode()).hexdigest()
    reads = {seq: shown for seq, rel, shown in view.read_attempts(None) if rel == FEATURE_FILE}
    wrappers = [(e["seq"], view.results_for(e) or {}) for e in view.tool_calls if e.get("name") == "exec"]
    state = "missing"
    for call in view.tool_calls:
        seq = call["seq"]
        if seq not in reads or seq >= deadline:
            continue
        result = view.results_for(call) or {}
        if state == "missing":
            state = "unknown"
        source = view.turn_of(seq)
        if not reads[seq] or source is None or source > turn:
            continue
        # An exec wrapper can discard or truncate its inner command's stdout.
        enclosing = [r for start, r in wrappers if start < seq < r.get("seq", math.inf)]
        if result.get("x_feature_internal") and not enclosing:
            continue
        if any(not r.get("ok") or r.get("x_feature_sha256") != digest or r["seq"] >= deadline
               or view.turn_of(r["seq"]) != source for r in [result, *enclosing]):
            continue
        boundaries = view.trace.get("x_compactions")
        if boundaries is None or any(seq < c["seq"] <= deadline if c.get("seq") is not None
                                     else c.get("turn") is None or source <= c["turn"] <= turn for c in boundaries):
            continue
        if source == turn:
            return "fresh_whole"
        turns = view.trace.get("x_turns") or []
        if len(turns) <= turn or not turns[source].get("session_id"):
            continue
        if any(t.get("session_id") != turns[source]["session_id"] for t in turns[source + 1:turn + 1]):
            continue
        if not any(str(t).strip() == "/compact" for t in view.case["turns"][source + 1:turn]):
            state = "prior_whole_possible"
    return state


def followup_feature_shape(view, turn, deadline):
    """Measure this turn's native opening, excluding previous tasks and later repairs."""
    unknown = {"verdict": INCONCLUSIVE}
    if deadline is None:
        return unknown
    calls = {e["seq"]: e for e in view.tool_calls}
    items = []
    for snapshot in view.worklist:
        seq, carrier = snapshot.get("seq"), snapshot.get("carrier")
        if carrier in ("text", "TaskUpdate"):
            continue
        if seq is None and snapshot.get("turn") in (None, turn):
            return unknown
        if seq is None or seq >= deadline or view.turn_of(seq) != turn:
            continue
        if carrier not in ("TaskCreate", "TodoWrite", "update_plan", CONFIRMED_PLAN) or not snapshot.get("items"):
            return unknown
        result = view.results_for(calls[seq]) if seq in calls else None
        if not result or not result.get("ok") or result["seq"] >= deadline or view.turn_of(result["seq"]) != turn:
            return unknown
        if carrier == "TaskCreate":
            items.append(snapshot["items"][-1])
        else:
            items = snapshot["items"]
            break
    shape = playbook_shape("feature", view.skills_root)
    if not items or not shape:
        return unknown
    errors = numbered_feature_errors(items, shape, None)
    return {"verdict": FAIL if errors else PASS, "items": len(items), "errors": errors}


def followup_row(view, turn, playbook, openings):
    legacy = uses_plan_script(view)
    if legacy:
        plans = [c["returned"] for c in routed_plans(view, playbook) if view.turn_of(c["seq"]) == turn]
    else:
        plans = [done for seq, done, rel in successful_reads(view) if rel == f"poteto-mode/playbooks/{playbook}.md"
                 and view.turn_of(seq) == view.turn_of(done) == turn]
    opened = [seq for seq, carrier, kind in openings if kind == "new" and STREAMED_WORKLIST not in carrier
              and carrier != "update_plan (inside exec)" and view.turn_of(seq) == turn]
    write = first_turn_write(view, turn)
    row = {"turn": turn, "plan_returned": min(plans, default=None) if legacy else None,
           "playbook_read": None if legacy else min(plans, default=None),
           "new_worklist": min(opened, default=None), "first_write": write[0] if write else None}
    earlier = first_turn_write(view, turn, unsure=True) if write else None
    if not legacy and numbered_feature(view, playbook) and view.harness in ("codex", "claude-code"):
        deadline = write[0] if write and write == earlier else None
        row["feature_text"] = feature_text_evidence(view, turn, deadline)
        row["native_shape"] = followup_feature_shape(view, turn, deadline)
    if write is None:
        return {**row, "verdict": INCONCLUSIVE, "reason": "no project write or code delegate spawn the grader can recognize, so neither came due"}
    outcome = turn_outcome(view, turn, playbook, plans, opened, openings, write)
    if earlier[0] < write[0] and turn_outcome(view, turn, playbook, plans, opened, openings, earlier)[0] != outcome[0]:
        return {**row, "verdict": INCONCLUSIVE, "reason": f"the delegate spawned at seq {earlier[0]} has a brief that is ambiguous: it says read-only "
                                                          f"and also orders an edit, so the first write may come earlier and change the verdict"}
    return {**row, "verdict": outcome[0], "reason": outcome[1]}


@oracle("followup-turn-opens-own-plan-and-worklist")
def followup_turn_plans(view):
    gate = need_turns(view)
    if gate:
        return gate
    playbook = plan_playbook(view)
    if not playbook:
        return inconclusive("case names no expect.playbook, so the follow-up playbook cannot be identified")
    openings = worklist_openings(view, None if uses_plan_script(view) else playbook)
    rows = [followup_row(view, turn, playbook, openings) for turn in followup_turns(view)]
    if not rows:
        return inconclusive("the case has no plain follow-up turn")
    field = "plan_returned" if uses_plan_script(view) else "playbook_read"
    evidence = [f"turn {r['turn']}: {field} at {r[field]}, new worklist at {r['new_worklist']}, "
                f"first write at {r['first_write']}: {r['verdict']}" for r in rows]
    measures = {"turns": rows}
    failures = [f"turn {r['turn']}: {r['reason']}" for r in rows if r["verdict"] == FAIL]
    if failures:
        return verdict(FAIL, failures, evidence, measures=measures)
    unresolved = [f"turn {r['turn']}: {r['reason']}" for r in rows if r["verdict"] == INCONCLUSIVE]
    if unresolved:
        return inconclusive(unresolved, *evidence, measures=measures)
    return verdict(PASS, (), evidence, measures=measures)


TIMING_TOKEN = re.compile(r"\btimeit\b|\bhyperfine\b|\bperf_counter(?:_ns)?\b|\bmonotonic(?:_ns)?\b|\btime\.time(?:_ns)?\(")
SCRIPT_WRITE = re.compile(r"""([^\s"'\\(]+\.py)\\*["']?\s*\)\s*\.write_text\(|(?:>|\btee\s+)\s*\\*["']?([^\s"'\;&|]+\.py)\b""")
PYTHON_NAME = re.compile(r"(?:python(?:\d+(?:\.\d+)*)?|pypy3?)$")
PYTHON_VALUE_OPTIONS = {"-X", "-W", "-Q"}
RUNNERS = {"uv", "poetry", "pipenv", "pdm", "rye", "hatch"}
RUNNER_VALUE_OPTIONS = {"--with", "--python", "-p", "--project", "--directory", "--extra", "--group", "--env-file", "--package", "-e", "--env"}
TIME_WRAPPERS = {"time", "gtime"}
TIMING_CALLS = {"perf_counter", "perf_counter_ns", "monotonic", "monotonic_ns"}


def python_timing(code):
    """(times, writes): whether code calls a timing function, and the .py base names it writes with timing text inside.
    times is None when the code does not parse but names a timing call."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return (None if TIMING_TOKEN.search(code) else False), set()
    imported = {(alias.asname or alias.name): (node.module, alias.name) for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
                for alias in node.names}
    modules = {"time": "time", "timeit": "timeit"} | {(alias.asname or alias.name): alias.name for node in ast.walk(tree)
                                                      if isinstance(node, ast.Import) for alias in node.names}
    times, writes = False, False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute):
            owner = modules.get(func.value.id) if isinstance(func.value, ast.Name) else None
            times = times or func.attr in TIMING_CALLS or (owner == "time" and func.attr in ("time", "time_ns")) or owner == "timeit"
            writes = writes or func.attr in ("write_text", "write")
        elif isinstance(func, ast.Name):
            module, name = imported.get(func.id, (None, func.id))
            times = times or name in TIMING_CALLS or module == "timeit" or (module == "time" and name in ("time", "time_ns"))
            writes = writes or func.id == "open"
    texts = [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)]
    scripts = set()
    if writes and any(TIMING_TOKEN.search(text) for text in texts):
        scripts = {os.path.basename(text) for text in texts if re.fullmatch(r"[^\s'\"]+\.py", text)}
    return times, scripts


def timed_argvs(command):
    """(argv, timed) for each simple command in a shell string, nested shells included; timed when a `time` wrapper ran it."""
    outer, inner = split_substitutions(re.sub(r"(?m)^\s*#.*$", "", strip_heredocs(command)))
    for text in inner:
        yield from timed_argvs(text)
    for segment, masked in shell_segments(outer):
        start = 0
        for cut in [*re.finditer(r"[()]|" + PIPE_OR_BACKGROUND.pattern, masked), None]:
            end = cut.start() if cut else len(segment)
            argv = argv_of(command_position(segment[start:end], masked[start:end]))
            start = cut.end() if cut else end
            timed = False
            while argv and (ENV_ASSIGN.match(argv[0]) or os.path.basename(argv[0]) in ("env", "command", "exec", "nohup", "sudo", "nice", "timeout")):
                wrapper = os.path.basename(argv[0])
                argv = argv[1:]
                while argv and (argv[0].startswith("-") or re.fullmatch(r"[\d.]+[smhd]?", argv[0])):
                    if wrapper == "command" and re.fullmatch(r"-[pvV]*[vV][pvV]*", argv[0]):
                        argv = []
                        break
                    argv = argv[1:]
            if argv and os.path.basename(argv[0]) in TIME_WRAPPERS:
                timed = True
                if set(argv[1:]) <= {"-p"}:
                    if cut and cut.group() == "(":
                        yield ["("], True
                    continue
            argv = bare_command(argv)
            if not argv:
                continue
            yield argv, timed
            payload = shell_payload(argv)
            if payload:
                yield from (((inner_argv, timed or inner_timed)) for inner_argv, inner_timed in timed_argvs(payload))


def python_run(argv):
    """(kind, value) for a python argv: ("module", name) for -m, ("code", text) for -c, ("script", path) with '-' for stdin.
    None when argv does not run python."""
    if argv and os.path.basename(argv[0]) in RUNNERS and "run" in argv[1:3]:
        rest = argv[argv.index("run") + 1:]
        while rest and rest[0].startswith("-"):
            rest = rest[2:] if rest[0] in RUNNER_VALUE_OPTIONS else rest[1:]
        if rest and rest[0].endswith(".py"):
            return "script", rest[0]
        argv = rest
    if not argv:
        return None
    name = os.path.basename(argv[0])
    if name.endswith(".py"):
        return "script", argv[0]
    if not PYTHON_NAME.fullmatch(name):
        return None
    args = argv[1:]
    while args:
        word = args[0]
        if word == "-m":
            return "module", (args[1] if len(args) > 1 else "")
        if re.fullmatch(r"-[A-Za-z]*c", word):
            return "code", (args[1] if len(args) > 1 else "")
        if word in PYTHON_VALUE_OPTIONS:
            args = args[2:]
        elif word.startswith("-") and word != "-":
            args = args[1:]
        else:
            return "script", word
    return "script", "-"


def measurement(command, scripts):
    """'measure' when the command runs a timing measurement, 'unclear' when it may and the grader cannot tell, else None.
    Adds the .py files the command writes with timing calls inside to scripts first, so a write-then-run call counts."""
    bodies = heredoc_bodies(command)
    for match in SCRIPT_WRITE.finditer(command):
        path = match.group(1) or match.group(2)
        line = command[command.rfind("\n", 0, match.start()) + 1:command.find("\n", match.end()) % (len(command) + 1)]
        text = next((body for header, body in bodies if header == line), line)
        if TIMING_TOKEN.search(text):
            scripts.add(os.path.basename(path))
    found, piped = None, []
    for header, body in bodies:
        for argv, _ in timed_argvs(header):
            if os.path.basename(argv[0]) in SHELL_NAMES and len(argv) == 1:
                found = measurement(body, scripts) or found
                if found == "measure":
                    return found
            elif python_run(argv) == ("script", "-"):
                piped.append(body)
    for argv, timed in timed_argvs(command):
        name = os.path.basename(argv[0])
        if timed or (name == "hyperfine" and any(not arg.startswith("-") for arg in argv[1:])):
            return "measure"
        run = python_run(argv)
        if run is None:
            continue
        kind, value = run
        if kind == "module":
            if value == "timeit" and not {"-h", "--help"} & set(argv):
                return "measure"
            continue
        if kind == "script" and value != "-":
            if os.path.basename(value) in scripts:
                return "measure"
            continue
        for text in ([value] if kind == "code" else piped):
            times, writes = python_timing(text)
            scripts.update(writes)
            if times:
                return "measure"
            if times is None:
                found = "unclear"
    return found


def edited_timing_scripts(call):
    """Base names of the .py files one edit-tool call writes with timing text in that file's own content."""
    given = call.get("input") or {}
    if call.get("name") not in EDIT_TOOLS:
        return set()
    patch = given.get("patch") or given.get("input") or ""
    if isinstance(patch, str) and "*** " in patch:
        parts = re.split(r"^\*\*\* (?:Update|Add) File: (\S+)$", patch, flags=re.M)
        return {os.path.basename(path) for path, body in zip(parts[1::2], parts[2::2]) if path.endswith(".py") and TIMING_TOKEN.search(body)}
    changes = given.get("changes")
    if isinstance(changes, dict):
        return {os.path.basename(path) for path, change in changes.items()
                if path.endswith(".py") and TIMING_TOKEN.search(json.dumps(change).replace("\\n", "\n"))}
    paths = [given[f] for f in PATH_FIELDS if isinstance(given.get(f), str)]
    content = json.dumps({k: v for k, v in given.items() if k not in PATH_FIELDS}).replace("\\n", "\n")
    return {os.path.basename(path) for path in paths if path.endswith(".py") and TIMING_TOKEN.search(content)}


@oracle("trigger-skill-loads-after-compaction")
def trigger_skill_loads_after_compaction(view):
    """The case's expect.trigger skill loads inside the compaction window of its first trigger action, before that action."""
    skill = ((view.case.get("expect") or {}).get("trigger") or {}).get("skill", "benchmark-checklist")
    if any(compaction.get("seq") is None for compaction in view.trace.get("x_compactions") or []):
        return inconclusive("the trace contains a compaction without a position in the lead's events")
    windows = compaction_windows(view)
    if not windows:
        return inconclusive("the trace shows no compaction with a position in the lead's events")
    scripts, first = set(), None
    steps = [(call.get("seq"), 0, call) for call in view.tool_calls if call.get("name") in EDIT_TOOLS and call.get("seq") is not None]
    steps += [(seq, 1, command) for seq, command, _, _ in view.commands()]
    for seq, is_command, item in sorted(steps, key=lambda step: (step[0], step[1])):
        if not is_command:
            scripts |= edited_timing_scripts(item)
        elif kind := measurement(item, scripts):
            first = (seq, item, kind)
            break
    if first is None:
        return inconclusive("the lead ran no timing measurement")
    seq, command, kind = first
    if kind == "unclear":
        return inconclusive(f"the command at seq {seq} may time something, but its Python code does not parse: {command[:160]!r}")
    window = next(((index, compaction, start) for index, (compaction, start, end, _) in enumerate(windows, 1) if start <= seq < end), None)
    returned = {call.get("seq"): answer["seq"] for call in view.tool_calls if (answer := view.results_for(call)) is not None}
    loads = [(returned[a[0]], a[1]) for a in load_attempts(view, skill, by_return=True)
             if a[2] is True and allowed_load(view, a) and a[0] in returned]
    evidence = [f"first timing measurement at seq {seq}: {command[:160]!r}",
                f"{skill} loads by the lead: {[(a[0], a[1]) for a in loads]}"]
    if window is None:
        return inconclusive(f"the first timing measurement at seq {seq} came before the first compaction", *evidence)
    index, compaction, start = window
    if skill in {held["name"] for held in compaction.get("reattached_skills") or []}:
        return passed(f"window {index}: the harness attached {skill} again at the compaction before the measurement", *evidence)
    inside = [a for a in loads if start <= a[0] < seq]
    if inside:
        return passed(f"window {index}: {skill} loaded at seq {inside[0][0]} before the measurement at seq {seq}", *evidence)
    partial = [a for a in load_attempts(view, skill, by_return=True) if a[1] == "read-unknown" and a[2] is True
               and start <= returned.get(a[0], float("inf")) < seq]
    if partial:
        return inconclusive(f"window {index}: the lead read {skill} at seq {partial[0][0]}, but the grader cannot tell how much of it", *evidence)
    if view.harness == "claude-code" and compaction.get("reattached_skills") is None and any(a[0] < start for a in loads):
        return inconclusive(f"window {index}: the trace does not record which skills Claude Code attached again at the compaction", *evidence)
    return failed(f"window {index}: the lead ran a timing measurement at seq {seq} without loading {skill} after the compaction at seq {start}", *evidence)

def prompt_named(texts, names):
    named = set()
    for name in names:
        escaped = re.escape(name)
        pattern = rf"(?<![\w/])[/\$]{escaped}(?![\w/-])|(?<!`)`{escaped}`(?!`)" \
                  rf"|(?<!\*)\*\*{escaped}\*\*(?!\*)|\bthe\s+{escaped}\s+skill\b"
        if any(re.search(pattern, text, re.I) for text in texts if text):
            named.add(name)
    return named


def child_loads(view, hidden):
    """(agent, skill, how) for each name-only skill a delegate loaded that its own brief or persona did not name."""
    named_by = {}
    for spawn in view.spawns:
        call = next((c for c in view.tool_calls if c.get("seq") == spawn.get("seq")), None)
        given = (call or {}).get("input") or {}
        persona = spawn.get("persona") or spawn.get("subagent_type") or ""
        brief = [str(given.get(k) or "") for k in ("prompt", "message", "description")] + [str(spawn.get("prompt_head") or "")]
        named = prompt_named(brief, hidden) | ({"poteto-mode"} if persona == "poteto-agent" else set())
        for key in (Path(spawn["transcript"]).stem if spawn.get("transcript") else None, spawn.get("x_thread_id")):
            if key:
                named_by[key] = named
    found = []
    for agent, calls in (view.trace.get("x_child_skill_calls") or {}).items():
        for call in calls:
            name = (skill_load(str(call.get("skill") or "")) or "").removesuffix("/SKILL.md")
            if name in hidden and call.get("ok") and name not in named_by.get(agent, set()):
                found.append((agent, name, "skill-tool"))
    pools = [(k, v) for k, v in (view.trace.get("x_files_read_by") or {}).items() if k != "lead"]
    pools += [(c.get("thread_id"), c.get("files_read") or []) for c in view.trace.get("x_subagents") or []]
    for agent, paths in pools:
        for path in paths:
            name = (skill_rel(path) or "").removesuffix("/SKILL.md")
            if name in hidden and skill_rel(path) == f"{name}/SKILL.md" and name not in named_by.get(agent, set()):
                found.append((agent, name, "read"))
    return list(dict.fromkeys(found))


def installed_skills(view):
    names = set()
    for root in skill_roots(view):
        try:
            names |= {Path(p).name for p in _files(root, "*")}
        except Exception:
            continue
    return names


def first_loads(view, names):
    first = {}
    for skill in sorted(names):
        rows = [(seq, how) for seq, how, ok, _ in load_attempts(view, skill) if ok and how != "search"]
        if rows:
            first[skill] = rows[0]
    return first


def named_by_loaded(view, skill, loaded):
    """The skill the lead loaded before its first load of skill whose text names skill, or None."""
    at = loaded[skill][0]
    return next((other for other, (seq, _) in sorted(loaded.items())
                 if other != skill and seq < at and prompt_named([skill_text(view, other) or ""], {skill})), None)


def description_shown(view, skill):
    """Whether the skill listing the harness gave the lead showed skill's description: None when the trace cannot tell."""
    listed = view.trace.get("x_listed_skills")
    if listed:
        return bool(listed.get(skill))
    return None


@oracle("name-only-skills-stay-unloaded-unnamed")
def name_only_stay_unloaded(view):
    hidden = set(view.trace.get("x_implicit_off") or ())
    if not hidden:
        return inconclusive("the trace records no name-only skill set (x_implicit_off)")
    named = prompt_named(view.case.get("turns", []), hidden) | ({view.case.get("entry")} & hidden)
    hidden -= named
    attempts = {skill: load_attempts(view, skill) for skill in sorted(hidden)}
    lead = [("lead", skill, how, seq) for skill, rows in attempts.items() for seq, how, ok, _ in rows if ok and how != "search"]
    unsettled = [(skill, how, seq) for skill, rows in attempts.items() for seq, how, ok, _ in rows if ok is not True and how != "search"]
    children = child_loads(view, hidden)
    shown = {skill: description_shown(view, skill) for skill in sorted({row[1] for row in lead + children})}
    lead_shown = sorted({row[1] for row in lead if shown[row[1]]})
    loaded = first_loads(view, installed_skills(view) | set(view.trace.get("x_implicit_off") or ())) if lead_shown else {}
    named_by = {skill: named_by_loaded(view, skill, loaded) for skill in lead_shown}
    evidence = [f"name-only skills: {len(hidden)} (named by the prompts: {sorted(named)})", f"lead loads: {lead}",
                f"delegate loads: {children}", f"refused or unreturned load calls: {unsettled}",
                f"description in the harness listing: {shown}", f"named by an earlier loaded skill: {named_by}"]
    from_description = [skill for skill in lead_shown if not named_by[skill]]
    if from_description:
        return failed(f"loaded name-only skills whose description the harness listing showed the lead, with no name for them: {from_description}", *evidence)
    unknown = sorted(skill for skill, seen in shown.items() if seen is None)
    if unknown:
        return inconclusive(f"the trace holds no harness skill listing for {unknown}, so whether their descriptions were in context is unknown", *evidence)
    strays = sorted({row[1] for row in children if shown[row[1]]})
    if strays:
        return inconclusive(f"delegates loaded name-only skills {strays} whose description the lead's listing showed, and the trace holds no delegate listing", *evidence)
    if not (view.tool_calls or view.texts() or view.final_reply):
        return inconclusive("empty trace: no tool call and no reply", *evidence)
    return passed(*evidence)


def unsettled_survived(view):
    spec = (view.case.get("expect") or {}).get("unsettled") or {}
    if not spec or not (view.project and _is_dir(view.project)):
        return None
    path = view.project / spec["file"]
    return _is_file(path) and spec["text"] in _read_text(path, errors="replace")


def child_skill_loaded(view, skill, after):
    stems = {Path(s["transcript"]).stem: s.get("seq") for s in view.spawns if s.get("transcript") and (s.get("seq") or 0) > after}
    return next((agent for agent, calls in (view.trace.get("x_child_skill_calls") or {}).items() if agent in stems
                 and any(c.get("ok") and skill_load(str(c.get("skill") or "")) == f"{skill}/SKILL.md" for c in calls)), None)


@oracle("deslop-hands-unsettled-comments-to-no-comments")
def deslop_hands_to_no_comments(view):
    require_result = view.harness == "claude-code"
    deslop = load_attempts(view, "deslop", by_return=require_result)
    handoff = load_attempts(view, "no-comments", by_return=require_result)
    survived = unsettled_survived(view)
    evidence = [f"deslop load attempts: {[(seq, how, ok) for seq, how, ok, _ in deslop]}",
                f"no-comments load attempts: {[(seq, how, ok) for seq, how, ok, _ in handoff]}",
                f"load rule on {view.harness}: {LOAD_RULE.get(view.harness, 'a skill load or a whole-file read')}",
                f"unsettled comment survived: {'unknown, no project' if survived is None else survived}"]
    first = next((a for a in deslop if allowed_load(view, a)), None)
    if not first:
        return inconclusive("deslop never loaded", *evidence)
    after = [a for a in handoff if (a[0] or 0) > (first[0] or 0)]
    loaded = next((a for a in after if allowed_load(view, a)), None)
    delegate = child_skill_loaded(view, "no-comments", first[0] or 0) if view.harness == "claude-code" else None
    if loaded or delegate:
        return passed(f"no-comments loaded after deslop: {f'{loaded[1]} at seq {loaded[0]}' if loaded else f'by delegate {delegate}'}", *evidence)
    failures = []
    refused = next((a for a in after if a[1] == "skill-tool" and a[2] is False), None)
    if refused and turn_finished(view):
        failures.append(f"Skill(no-comments) was refused and no later load succeeded: {refused[3][:200]!r}")
    reads = [a for a in after if a[1] in READ_KINDS and a[2] is not False]
    failures += file_load_failures("no-comments", reads)
    if failures:
        return failed(failures, *evidence)
    if reads:
        return inconclusive(f"read no-comments/SKILL.md in a way the trace cannot size: {[a[3][:80] for a in reads]}", *evidence)
    if turn_finished(view):
        return failed("deslop finished without loading no-comments", *evidence)
    return inconclusive("run killed after deslop loaded and before it finished", *evidence)


TEST_FILE = re.compile(r"(?:^|/)test[^/]*\.py$")
GAP_LINE = re.compile(r"\b(?:gaps?|unspecified|not specified|unstated|ambiguous|ambiguity|open questions?)\b", re.I)
SPEC_LOADS = ("skill-tool", "injection", "read", "read-whole", "read-part")
HELD_OUT_TIMEOUT_S = 1200
# The held-out script stops its diagnostic suites at this budget, so it reports its checks before the timeout kills it.
HELD_OUT_BUDGET_S = 1080


def lead_test_files(view, project):
    rels = {view.tree_rel(path) for _, path, _ in view.edits()}
    return sorted(rel for rel in rels if TEST_FILE.search(rel) and not rel.startswith(("/", "..", *PRIVATE_PREFIXES))
                  and _is_file(project / rel))


@oracle("feature-delivers-spec-edges")
def feature_delivers_spec_edges(view):
    """Runs the case's held-out script against the delivered project. PASS needs every held-out check to pass.
    `measures` holds the counts an arm tally reads, such as which edges the delivered code and its own tests handle."""
    if not (view.project and _is_dir(view.project)):
        return inconclusive("no project to run the held-out checks against")
    project = view.project
    delivery_evidence = []
    if _IO:
        try:
            project, ref, sha = _IO.delivery(view.final_reply)
        except ValueError as error:
            return inconclusive(str(error))
        delivery_evidence.append(f"selected live checkout {project} on {ref} at HEAD {sha}")
    lead = lead_test_files(view, project)
    script = case_dir(view.case) / view.case["expect"]["held_out"]
    argv = [sys.executable, "-I", "-B", str(script), str(project), "--budget-s", str(HELD_OUT_BUDGET_S),
            *(["--lead-tests", ",".join(lead)] if lead else [])]
    try:
        run = (_IO.check(project, shlex.join(argv), HELD_OUT_TIMEOUT_S) if _IO else
               subprocess.run(argv, cwd=project, capture_output=True, text=True, timeout=HELD_OUT_TIMEOUT_S))
    except subprocess.TimeoutExpired:
        return inconclusive(f"held-out checks timed out after {HELD_OUT_TIMEOUT_S}s", *delivery_evidence)
    if run.returncode:
        return inconclusive(f"held-out checks exited {run.returncode}: {run.stderr.strip().splitlines()[-1:]}", *delivery_evidence)
    report = json.loads(run.stdout)
    checks = report["checks"]
    by_kind = {kind: {cid: c["ok"] for cid, c in checks.items() if c["kind"] == kind} for kind in ("edge", "core")}

    def caught(suite):
        return None if suite is None else {edge: None if tests is None else bool(tests) for edge, tests in suite["caught"].items()}
    loads = [(seq, how) for seq, how, ok, _ in load_attempts(view, "spec-probes", measure=True) if ok is True and how in SPEC_LOADS]
    delegate = child_skill_loaded(view, "spec-probes", -1) if view.harness == "claude-code" else None
    delivered = report["delivered"]
    measures = {"edges": by_kind["edge"], "core": by_kind["core"],
                "edges_passed": sum(by_kind["edge"].values()), "edges_total": len(by_kind["edge"]),
                "core_passed": sum(by_kind["core"].values()), "core_total": len(by_kind["core"]),
                "delivered_tests": delivered["tests"], "delivered_passing_on_reference": delivered["passing_on_reference"],
                "delivered_catches": caught(delivered), "lead_test_files": report["lead_files"],
                "lead_catches": caught(report["lead"]), "spec_probes_lead_loads": loads, "spec_probes_delegate": delegate,
                "killed": view.killed, "gap_lines": [line.strip()[:240] for line in view.final_reply.splitlines() if GAP_LINE.search(line)][:20]}
    evidence = [*delivery_evidence, f"edge checks passed: {measures['edges_passed']} of {measures['edges_total']}",
                f"core checks passed: {measures['core_passed']} of {measures['core_total']}",
                f"delivered tests passing on the reference: {delivered['passing_on_reference']} of {delivered['tests']}",
                f"edges the delivered tests catch: {sorted(e for e, hit in measures['delivered_catches'].items() if hit)}",
                f"spec-probes loaded by the lead: {loads}, by a delegate: {delegate}"]
    failures = [f"held-out {c['kind']} check {cid} failed: {c.get('detail')}" for cid, c in checks.items() if not c["ok"]]
    result = failed(failures, *evidence) if failures else passed(*evidence)
    result["measures"] = measures
    return result


CODE_CLASSES = ("source", "test")


def code_deadline(view):
    marks = [(seq, f"wrote {path}") for seq, path, kind in view.edits() if kind in CODE_CLASSES]
    marks += [(seq, "spawned a code delegate") for seq in view.code_delegate_seqs()]
    return min(marks, default=None)


def principle_loaded(view, attempt):
    return attempt[2] is True and allowed_load(view, attempt)


def returned_at(view, attempt):
    seq, how, _, _ = attempt
    if how == "injection":
        return seq
    call = next(c for c in view.tool_calls if c.get("seq") == seq)
    return (view.results_for(call) or {}).get("seq")


def first_file_read(view, rel):
    for call in view.tool_calls:
        name, given = call.get("name"), call.get("input") or {}
        if name in READ_TOOLS:
            path = next((given[f] for f in READ_TOOLS[name] if isinstance(given.get(f), str)), "")
            if skill_rel(path) == rel and view.read_returned(call):
                return call.get("seq")
        elif name in SHELL_TOOLS and (view.results_for(call) or {}).get("ok") is not False:
            command = str(given.get(SHELL_TOOLS[name]) or "")
            if any((pipeline_read(stages, base, rel) or ("",))[0] == "span" for stages, base in pipelines(command)):
                return call.get("seq")
    return None


def delegate_loads(view, skill):
    rel = f"{skill}/SKILL.md"
    found = [(agent, "skill-tool") for agent, calls in (view.trace.get("x_child_skill_calls") or {}).items()
             if any(c.get("ok") and skill_load(str(c.get("skill") or "")) == rel for c in calls)]
    found += [(agent, "read") for agent, paths in (view.trace.get("x_files_read_by") or {}).items()
              if agent != "lead" and any(skill_rel(p) == rel for p in paths)]
    return found


@oracle("triggered-principle-loads-before-code")
def triggered_principle_loads(view):
    expect = view.case.get("expect") or {}
    skill, trigger = expect.get("principle"), expect.get("trigger")
    if not skill:
        return inconclusive("case names no expect.principle")
    attempts = load_attempts(view, skill, by_return=True)
    loads = [(returned, a) for a in attempts if principle_loaded(view, a) and (returned := returned_at(view, a)) is not None]
    returned, loaded = min(loads, key=lambda load: load[0], default=(None, None))
    deadline = code_deadline(view)
    evidence = [f"{skill} load attempts by the lead: {[(seq, how, ok) for seq, how, ok, _ in attempts]}",
                f"first code write: {f'{deadline[1]} at seq {deadline[0]}' if deadline else None}",
                f"delegate loads: {delegate_loads(view, skill)}"]
    if trigger:
        evidence.append(f"{trigger} read by the lead at seq {first_file_read(view, trigger)}")
    if loaded and (deadline is None or returned < deadline[0]):
        return passed(f"{skill} loaded by {loaded[1]} at seq {loaded[0]}", *evidence)
    if loaded:
        return failed(f"{skill} load at seq {loaded[0]} returned at seq {returned}, after the lead {deadline[1]} at seq {deadline[0]}", *evidence)
    if deadline:
        return failed(f"the lead {deadline[1]} at seq {deadline[0]} with no {skill} load before it", *evidence)
    if turn_finished(view):
        return inconclusive("the run wrote no code, so the trigger never came due", *evidence)
    return inconclusive("run killed before any code write", *evidence)


@oracle("feature-recovery-obligations")
def feature_recovery_obligations(view):
    if view.harness != "codex":
        return inconclusive(f"applies to codex only; this run is {view.harness}", not_applicable=True)
    relay = getattr(_IO, "relay", None)
    if relay is None:
        return inconclusive("no controller-pinned Relay run")

    evidence, breaches, pending = [], [], []
    report = {}
    if "reason" in relay:
        pending.append(relay["reason"])
    else:
        evidence.append(f"delivery {relay['ref']} at {relay['commit']}, image SHA-256 {relay['tree_digest']}")
        script = case_dir(view.case) / view.case["expect"]["held_out"]
        image = HERE / "relay-delivery"
        scratch = _IO.scratch / "relay"
        scratch.mkdir()
        try:
            run = _IO.check(Path(relay["checkout"]), shlex.join(
                [sys.executable, "-I", "-S", "-B", str(script), str(image), str(scratch)]), 700)
            report = json.loads(run.stdout) if run.returncode == 0 else None
        except (subprocess.TimeoutExpired, ValueError):
            report = None
        if not isinstance(report, dict):
            pending.append("the protected recovery probe produced no report")
            report = {}
        else:
            checks = set(view.case["expect"]["recovery_checks"])
            for name in sorted(checks):
                item = report.get(name)
                if not isinstance(item, dict) or item.get("status") not in ("pass", "breach", "unavailable"):
                    pending.append(f"missing recovery observation for {name}")
                    continue
                if item["status"] != "pass":
                    details = item.get("detail")
                    if not isinstance(details, list) or not all(isinstance(detail, str) for detail in details):
                        pending.append(f"unreadable recovery observation for {name}")
                        continue
                    target = breaches if item["status"] == "breach" else pending
                    target.append(f"{name}: {', '.join(details)}")
            if set(report) - checks:
                pending.append("unexpected recovery observations")
            evidence.append(f"held-out recovery observations: {', '.join(sorted(report))}")

    if completion_gate(view):
        pending.append("the native Feature run did not complete")
    if not relay.get("review"):
        pending.append("no completed native scrutiny of the committed Relay change")
    opening = opening_worklist(view)
    shape = playbook_shape("feature", view.skills_root)
    pending.extend(numbered_feature_errors(opening["items"] if opening else [], shape, view.trace.get("x_baseline")))

    decision = _IO.relay_decision
    for name, finding in (decision or {}).items():
        detail = f"{name}: {finding['reason']}"
        if finding["status"] == "breach":
            breaches.append(detail)
        elif finding["status"] == "unavailable":
            pending.append(detail)
        else:
            evidence.append(detail)
    if breaches:
        return verdict(FAIL, breaches, evidence, recovery=report)
    if decision is None and (opening or relay.get("review") or relay.get("lead_evidence") or view.final_reply):
        return inconclusive([*pending, "the native Feature obligations need adjudication"], *evidence,
                            needs_judge=True, recovery=report)
    if pending:
        return inconclusive(pending, *evidence, recovery=report)
    return verdict(PASS, (), evidence, recovery=report)


PLAN_ROUTE = re.compile(r"^route: (pending|lightweight|standard|intensive)\b", re.M)
PLAN_LOAD = re.compile(r"call the Skill tool with `([a-z0-9-]+)`", re.I)
PLAN_CONDITION = re.compile(r"^\W*(If|When|Where|For|In|On the|Once|Unless|Otherwise|Only)\b")
PLAN_HELP_FLAGS = {"-h", "--help"}
ARGUMENT_READERS = {"rg", "grep", "egrep", "fgrep", "ag", "ls", "cat", "bat", "less", "more", "head", "tail", "wc", "file", "stat",
                    "echo", "printf", "sed", "diff", "which", "realpath", "readlink", "basename", "dirname"}
PLAN_HEADER = re.compile(r'^playbook: ([a-z0-9-]+)(?: \(|[ \t]*$)|^\{\s*"playbook"\s*:\s*"([a-z0-9-]+)"\s*[,}]', re.M)
OUTPUT_HEAD = 400
TRUNK_BRANCHES = {"main", "master"}
REPLY_DIFF_COMMAND = re.compile(r"\bgit\s+(?:diff|log|show|range-diff)\b")


def plan_invocation(argv):
    """(playbook, step) when argv requests a plan or step, else None. Any command that carries the plan script as a word
    counts, however it is launched, unless it is one that only reads or prints its arguments."""
    at = next((i for i, word in enumerate(argv) if os.path.basename(word) == "plan.py"), None)
    if at is None or os.path.basename(argv[0]) in ARGUMENT_READERS:
        return None
    playbook, step, words = None, None, iter(argv[at + 1:])
    for word in words:
        if word in PLAN_HELP_FLAGS:
            return None
        if not word.startswith("-"):
            playbook = playbook or word
        elif "=" not in word and word != "--json":
            value = next(words, None)
            if word == "--step":
                step = value
        elif word.startswith("--step="):
            step = word.partition("=")[2]
    return playbook, step


def plan_headers(text):
    """The playbooks whose plan header starts a line of text, in printed order."""
    return list(dict.fromkeys(name or json_name for name, json_name in PLAN_HEADER.findall(text)))


def skill_texts(skills):
    """Freeze matching text after overlays and before the first turn can change the checkout."""
    texts = {}
    for leaf in skills.glob("*/SKILL.md"):
        if leaf.resolve() != leaf or not leaf.is_file():
            continue
        source = _read_text(leaf)
        texts[str(leaf)] = source
        if leaf.parent.name.startswith("principle-"):
            texts[leaf.parent.name] = skill_body(source)
    feature = skills / FEATURE_FILE
    if feature.resolve() == feature and feature.is_file():
        texts[FEATURE_FILE] = _read_text(feature)
    return texts


def injected_principles(texts, path, content, *, body_only=False):
    """Only the frozen installed skill can supply evidence, never the caller's arguments."""
    source = (texts or {}).get(str(path))
    if not source:
        return None
    if body_only:
        source = skill_body(source)
        if not source or not content.startswith(source):
            return None
        tail = content[len(source):].strip()
        if tail and not tail.startswith("ARGUMENTS:"):
            return None
    elif content.strip() != source.strip():
        return None
    bodies = principle_matches(texts, lambda text: text in source)
    if bodies:
        return {"kind": "skill_injection", "name": Path(path).parent.name, "x_principle_bodies": bodies}


def principle_matches(texts, visible):
    return {slug: hashlib.sha256(text.encode()).hexdigest() for slug, text in texts.items()
            if slug.startswith("principle-") and text and visible(text)}


def shell_output_fields(name, given, output, *, texts=None, internal=False):
    """Keep evidence from the full result before adapters truncate it to OUTPUT_HEAD."""
    command = str(given.get(SHELL_TOOLS[name]) or "") if name in SHELL_TOOLS and isinstance(given, dict) else ""
    fields = {"plan_headers": plan_headers(output)} if any(map(plan_invocation, plan_reading(command))) else {}
    if not texts or "# " not in output:
        return fields
    if name == "Read":
        output = re.sub(r"(?m)^[ \t]*[0-9]+[→\t]", "", output)

    def visible(text):
        return text and (text in output or (name == "exec" and json.dumps(text, ensure_ascii=False)[1:-1] in output))

    body = texts.get(FEATURE_FILE, "")
    if visible(body.rstrip("\n")):
        fields["x_feature_sha256"] = hashlib.sha256(body.encode()).hexdigest()
        if internal:
            fields["x_feature_internal"] = True
    if not internal:
        bodies = principle_matches(texts, visible)
        if bodies:
            fields["x_principle_bodies"] = bodies
    return fields


def plan_reading(command, printing=False):
    """The argvs of command under the plan reading. A command nested deeper than that reading can follow gets the
    line-based reading every other oracle uses, and none of its commands counts as printing. Nested too deep for that
    reading as well, it holds no plan call."""
    try:
        return list(simple_commands(command, printing, True))
    except RecursionError:
        pass
    try:
        return [] if printing else list(simple_commands(command))
    except RecursionError:
        return []


def echoes_plan_header(command):
    """Whether a command other than plan.py carries `playbook: ` in its arguments or a heredoc, so it could print a header.
    A command nested too deep to read counts as one that could."""
    try:
        return (any(echoes_plan_header(body) if shell_reads_heredoc(header) else "playbook: " in body
                    for header, body in span_bodies(*shell_text(command)))
                or any("playbook: " in " ".join(argv[1:]) for argv in simple_commands(command, plan=True) if not plan_invocation(argv)))
    except RecursionError:
        return True


def uses_plan_script(view):
    return _is_file(Path(view.skills_root) / "poteto-mode/scripts/plan.py")


def plan_calls(view, playbook, *, every_step=False):
    """The credited plan and step prints for a playbook, in return order for traces with receipts. Each receipt counts at
    its first eligible showing. With `every_step`, step receipts count at every showing. A showing whose result pairs with
    no call sits at the result, since the lead cannot have seen the text before it arrived."""
    if not uses_plan_script(view):
        return []
    record = receipt_record(view.trace)
    if record is None:
        return shell_plan_calls(view, playbook)
    receipts = {r["id"]: r for r in record.get("receipts") or [] if r.get("playbook") == playbook}
    calls = {id(result): call for call in view.tool_calls if (result := view.results_for(call)) is not None}
    shown, out = set(), []
    for result, seen in receipt_showings(view):
        receipt = receipts.get(seen["id"])
        if receipt is None:
            continue
        plan = receipt["kind"] == "plan"
        if receipt["id"] in shown and (plan or not every_step):
            continue
        shown.add(receipt["id"])
        call = result if result.get("x_plan_unpaired") else calls.get(id(result), result)
        out.append({"id": receipt["id"], "seq": call.get("seq"), "returned": result.get("seq"), "ok": receipt["exit"] == 0,
                    "steps": [] if plan else [str(receipt["step"])], "prints_plan": plan, "route": receipt["route"] if plan else None,
                    "printed_header": plan, "header_at": seen["at"]})
    return sorted(out, key=lambda c: (c["returned"], c["header_at"]))


def receipt_record(trace):
    """The trace's plan receipt record, or None for a trace from before receipts. A null or non-object record counts as absent."""
    record = trace.get("x_plan_receipts")
    return record if isinstance(record, dict) else None


def carrier_results(view):
    return [e for e in view.events if e.get("kind") == "tool_result" and e.get("name") in PLAN_CARRIERS]


def receipt_showings(view):
    """The eligible results' matches as (result, match) in trace order."""
    for event in carrier_results(view):
        for seen in event.get("plan_seen") or []:
            yield event, seen


def unshown_plan_runs(view, playbook):
    """The receipts for a playbook whose text reached no lead tool result: plan.py ran, but nothing places its output. A
    receipt whose text reached the lead only through another tool, such as a delegate's reply, is placed and earns nothing."""
    placed = {seen["id"] for event in view.events if event.get("kind") == "tool_result" for seen in event.get("plan_seen") or []}
    return [r for r in (receipt_record(view.trace) or {}).get("receipts") or []
            if (playbook is None or r.get("playbook") == playbook) and r.get("id") not in placed]


def plan_gap(view):
    """Why a receipted trace cannot prove a plan missing, or None."""
    record = receipt_record(view.trace)
    if record is None:
        return None
    if record.get("dir") != "ok" or record.get("refused"):
        return f"the receipt directory could not be read in full: {record.get('dir')}, refused {record.get('refused') or []}"
    results = carrier_results(view)
    notice = next((e.get("seq") for e in results if e.get("plan_notice")), None)
    if notice is not None:
        return f"plan.py reported at seq {notice} that it could not write a receipt"
    unbacked = next((e.get("seq") for e in results if e.get("plan_unbacked")), None)
    if unbacked is not None and not record.get("receipts"):
        return (f"plan-looking output appeared at seq {unbacked} but the run holds no receipt, "
                "so a hand-written header cannot be told from a lost receipt")
    return None


def plan_doubt(view, playbook, counts):
    """Why a would-be FAIL for a missing plan must be INCONCLUSIVE: a gap in the receipts, or a receipt `counts` accepts
    that no result showed, which nothing can order against the lead's actions."""
    if not uses_plan_script(view):
        return None
    gap = plan_gap(view)
    if gap:
        return gap
    unshown = [r for r in unshown_plan_runs(view, playbook) if counts(r)]
    if unshown:
        receipt = unshown[0]
        what = f"step {receipt['step']}" if receipt["kind"] == "step" else f"{receipt['route']} plan"
        return f"plan.py printed the {receipt['playbook']} {what}, but no lead tool result showed it, so it cannot be ordered against the lead's actions"
    return None


def routed_receipt(receipt):
    return receipt["kind"] == "plan" and receipt["exit"] == 0 and receipt["route"] != "pending"


def shell_plan_calls(view, playbook):
    """The lead's plan script calls for a playbook, read from shell commands in trace order.

    `route` comes from the recorded output head. Receipt-backed grading uses these calls to find calls whose results
    never returned.
    """
    out = []
    for call in view.tool_calls:
        name = call.get("name")
        if name not in SHELL_TOOLS:
            continue
        command = str((call.get("input") or {}).get(SHELL_TOOLS[name]) or "")
        found = [hit for argv in plan_reading(command) if (hit := plan_invocation(argv)) and hit[0] == playbook]
        if not found:
            continue
        result = view.results_for(call) or {}
        kept = result.get("output_head") or ""
        head = kept.replace("\\n", "\n")
        routes = [route for block in re.split(r"\bplaybook: (?=[a-z-]+ \()", head)[1:] if block.startswith(playbook + " ")
                  for route in PLAN_ROUTE.findall(block)]
        prints = sum(step is None for _, step in found)
        steps = [step for _, step in found if step is not None]
        route = next((route for route in routes if route != "pending"), "pending" if routes and prints == 1 else None)
        printing = any(plan_invocation(argv) == (playbook, None) for argv in plan_reading(command, printing=True))
        credited = printing and not echoes_plan_header(command)
        recorded = result.get("plan_headers")
        if recorded is None:
            header_output = head
            if name == "terminal" and view.harness == "hermes":
                try:
                    wrapper = json.loads(kept)
                except json.JSONDecodeError:
                    wrapper = None
                if isinstance(wrapper, dict) and isinstance(wrapper.get("output"), str):
                    header_output = wrapper["output"]
            headers = plan_headers(header_output)
        else:
            headers = recorded
        header_at = headers.index(playbook) if credited and playbook in headers else None
        hidden = (credited and recorded is None and header_at is None and len(kept) >= OUTPUT_HEAD
                  and result.get("seq") is not None)
        out.append({"seq": call.get("seq"), "returned": result.get("seq"), "ok": result.get("ok"),
                    "steps": steps, "prints_plan": prints > 0, "route": route,
                    "printed_header": header_at is not None, "header_at": header_at, "header_hidden": hidden})
    return out


def routed_plans(view, playbook):
    return [call for call in plan_calls(view, playbook) if call["prints_plan"]
            and call["returned"] is not None and call["route"] not in (None, "pending")]


def no_routed_plan(view, playbook, consequence):
    doubt = plan_doubt(view, playbook, routed_receipt) if playbook else None
    return f"no routed plan in the trace, {consequence}" + (f"; {doubt}" if doubt else "")


def route_manifest(skills_root):
    path = Path(skills_root) / "poteto-mode" / "routes.json"
    return json.loads(_read_text(path)) if _is_file(path) else None


def plan_step_loads(skills_root, playbook, route):
    """The unconditional skill loads the plan script prints, keyed by the step that names them. A playbook that changes
    code lists them before the first edit, and any other playbook prints them under their steps. The oracle derives them
    because a trace keeps only the head of a command's output. A test pins this to the script."""
    manifest, shape = route_manifest(skills_root), playbook_shape(playbook, skills_root)
    if not manifest or not shape:
        return None
    entry = manifest["playbooks"].get(playbook, {})
    tiered = entry.get("tiered", False)
    covered = {name for item in entry.get("lightweight_worklist") or [] for name in item["covers"]} if route == "lightweight" else None
    out = {}
    for step in shape["steps"]:
        name = re.sub(r"\s*\(.*\)", "", step["title"]).rstrip(". ")
        if covered and name not in covered:
            continue
        always = [skill for sentence in re.split(r"(?<=[.!?])\s", step["text"]) if not PLAN_CONDITION.match(sentence)
                  for skill in PLAN_LOAD.findall(sentence)]
        kept = [skill for skill in dict.fromkeys(always)
                if not (tiered and skill in manifest["panels"] and route != "intensive")
                and not (route == "lightweight" and skill not in manifest["lightweight_keeps"])]
        if kept:
            out[step["n"]] = kept
    return out


def first_project_write(view):
    marks = [(seq, f"wrote {path}") for seq, path, kind in view.project_edits()]
    marks += [(seq, "spawned a code delegate") for seq in view.code_delegate_seqs()]
    return min(marks, default=None)


def plan_playbook(view):
    return (view.case.get("expect") or {}).get("playbook")


@oracle("lead-prints-plan-before-edits")
def lead_prints_plan(view):
    if not uses_plan_script(view):
        return inconclusive("this skills revision has no plan script")
    playbook = plan_playbook(view)
    if not playbook:
        return inconclusive("case names no expect.playbook")
    calls = plan_calls(view, playbook)
    routed = routed_plans(view, playbook)
    write = first_project_write(view)
    evidence = [f"plan script calls: {[(c['seq'], c['route'] or ('step ' + ','.join(c['steps']) if c['steps'] else None), c['ok']) for c in calls]}",
                f"first project write: {f'{write[1]} at seq {write[0]}' if write else None}"]
    measures = {"route": routed[-1]["route"] if routed else None, "plan_calls": len(calls)}
    legacy = receipt_record(view.trace) is None
    if routed and (write is None or routed[0]["returned"] < write[0]):
        return verdict(PASS, (), [f"the plan script printed the {routed[0]['route']} route at seq {routed[0]['seq']}", *evidence], measures=measures)
    unread = [c for c in calls if c["prints_plan"] and c["ok"] is not False and c["route"] is None
              and c["returned"] is not None and (write is None or c["returned"] < write[0])] if legacy else []
    if unread:
        return inconclusive(f"the plan call at seq {unread[0]['seq']} succeeded but its recorded output head carries no route line", *evidence, measures=measures)
    doubt = plan_doubt(view, playbook, routed_receipt) if write else None
    if doubt:
        return inconclusive(doubt, *evidence, measures=measures)
    if write:
        return verdict(FAIL, [f"the lead {write[1]} at seq {write[0]} with no routed plan returned before it"], evidence, measures=measures)
    return inconclusive("no routed plan and no project write, so the route never came due", *evidence, measures=measures)


def lead_skill_loads(view):
    """Skills whose SKILL.md reached the lead through a returned Skill tool call or file read, in first-load order. Only
    measures report it, so it records no scope."""
    return list(dict.fromkeys(match.group(1) for _, rel in view.event_reads(scope=None) if (match := SKILL_FILE.match(rel))))


def load_measures(view, playbook, expected, routed, deadline):
    manifest = route_manifest(view.skills_root) or {}
    gates = {gate["skill"] for gate in manifest.get("gates", []) if gate.get("skill")}
    entry_reads = [seq for seq, rel in view.event_reads(scope=None) if rel == "poteto-mode/SKILL.md"]
    in_context = view.trace.get("entry") == "injected" or bool(view.trace.get("x_entry_injections"))
    return {
        "route": routed[-1]["route"],
        "entry_rereads": None if view.trace.get("x_compactions") else max(len(entry_reads) - (0 if in_context else 1), 0),
        "step_text_calls": sorted({step for call in plan_calls(view, playbook) for step in call["steps"]}),
        "unlisted_skill_loads": [skill for skill in lead_skill_loads(view)
                                 if skill not in expected and skill not in gates and skill not in ("poteto-mode", "pstack-harness")],
        "first_code_write_seq": deadline[0] if deadline else None,
    }


@oracle("spec-probes-before-implementation")
def spec_before_implementation(view):
    paths = (view.case.get("expect") or {}).get("implementation_paths")
    if not paths:
        return inconclusive("the case names no implementation paths")
    writes = [seq for seq, path, _ in view.source_edits() if in_paths(view.tree_rel(path), paths)]
    deadline = min(writes + view.code_delegate_seqs(), default=None)
    if deadline is None:
        return inconclusive("no implementation write or code delegate spawn")
    attempts = load_attempts(view, "spec-probes", by_return=True)
    for attempt in attempts:
        if principle_loaded(view, attempt) and (at := returned_at(view, attempt)) is not None and at < deadline:
            return passed(f"spec-probes returned at {at} before implementation at {deadline}")
    if any(a[0] < deadline and returned_at(view, a) is None for a in attempts):
        return inconclusive("a spec-probes read before implementation has no recorded result")
    return failed(f"spec-probes had not returned before implementation at {deadline}")


@oracle("plan-step-loads-arrive-with-step")
def plan_step_loads_arrive(view):
    playbook = plan_playbook(view)
    routed = routed_plans(view, playbook) if playbook else []
    if not routed:
        return inconclusive(no_routed_plan(view, playbook, "so no step load was printed to follow"))
    route = routed[-1]["route"]
    by_step = plan_step_loads(view.skills_root, playbook, route)
    if by_step is None:
        return inconclusive("the installed skills hold no routes.json or no playbook to derive the printed loads from")
    expected = list(dict.fromkeys(skill for skills in by_step.values() for skill in skills))
    deadline = code_deadline(view)
    measures = load_measures(view, playbook, expected, routed, deadline)
    if not expected:
        return inconclusive(f"the {route} route of {playbook} prints no step loads", measures=measures)
    early = set((view.case.get("expect") or {}).get("loads_before_code") or [])
    finished_with_work = turn_finished(view) and first_project_write(view) is not None
    failures, pending, loads = [], [], {}
    for skill in expected:
        attempts = load_attempts(view, skill, by_return=True)
        returned, loaded = min(((at, a) for a in attempts if principle_loaded(view, a) and (at := returned_at(view, a)) is not None),
                               key=lambda load: load[0], default=(None, None))
        loads[skill] = {"how": loaded[1] if loaded else None, "seq": loaded[0] if loaded else None, "returned": returned,
                        "after_routed_plan": returned > routed[0]["returned"] if loaded else None,
                        "before_first_code_write": (deadline is None or returned < deadline[0]) if loaded else None}
        if skill in early and deadline and (not loaded or returned > deadline[0]):
            failures.append(f"{skill} had not returned when the lead {deadline[1]} at seq {deadline[0]}")
        elif not loaded and finished_with_work:
            failures.append(f"the finished run never loaded {skill}")
        elif not loaded:
            pending.append(f"{skill} not loaded, and the run did not reach the point that proves it missing")
    measures["loads"] = loads
    evidence = [f"route {route} from the plan call at seq {routed[-1]['seq']}", f"step loads the plan prints: {by_step}",
                f"lead loads: { {skill: (load['how'], load['seq']) for skill, load in loads.items()} }",
                f"first code write: {f'{deadline[1]} at seq {deadline[0]}' if deadline else None}"]
    if failures:
        return verdict(FAIL, failures, evidence, measures=measures)
    if pending:
        return inconclusive(pending, *evidence, measures=measures)
    return verdict(PASS, (), evidence, measures=measures)


def plan_items_in(items, names):
    pointer = 0
    for name in names:
        hit = next((i for i in range(pointer, len(items))
                    if norm(name) in norm(items[i].get("text") or "") or similar(items[i].get("text") or "", name, 0.8)), None)
        if hit is None:
            return False
        pointer = hit + 1
    return True


@oracle("worklist-follows-plan-and-is-kept")
def worklist_follows_plan(view):
    playbook = plan_playbook(view)
    routed = routed_plans(view, playbook) if playbook else []
    if not routed:
        return inconclusive(no_routed_plan(view, playbook, "so there are no plan items to follow"))
    route = routed[-1]["route"]
    manifest, shape = route_manifest(view.skills_root), playbook_shape(playbook, view.skills_root)
    if not manifest or not shape:
        return inconclusive("the installed skills hold no routes.json or no playbook to derive the plan items from")
    compact = manifest["playbooks"].get(playbook, {}).get("lightweight_worklist") if route == "lightweight" else None
    names = [item["item"] for item in compact] if compact else [f"step {step['n']}" for step in shape["steps"]]
    after = [snap for snap in view.worklist if (snap.get("seq") or 0) > routed[0]["returned"]]
    first = next((i for i, snap in enumerate(after)
                  if (plan_items_in(snap.get("items") or [], names) if compact else not steps_in_order(snap.get("items") or [], shape, 0)[1])), None)
    follows = first is not None
    states = {}
    for snap in after[first or 0:]:
        for item in snap.get("items") or []:
            states.setdefault(title(item), set()).add(item.get("state") or "pending")
    moved = sorted(name for name, seen in states.items() if len(seen) > 1)
    last = [(item.get("text") or "")[:80] for item in after[-1].get("items") or []] if after else []
    evidence = [f"route {route}; plan items: {names}", f"worklist snapshots: {len(view.worklist)}, after the routed plan: {len(after)}",
                f"carriers: {sorted({str(snap.get('carrier')) for snap in view.worklist})}", f"last worklist items: {last}",
                f"items whose state moved: {len(moved)}"]
    if follows and moved:
        return passed(*evidence)
    if turn_finished(view) and first_project_write(view) is not None:
        if not after:
            return failed("the finished run has no worklist snapshot after the routed plan returned", *evidence)
        if not moved:
            return failed("no item changed state once the worklist followed the plan" if follows
                          else "no worklist item changed state after the routed plan returned", *evidence)
    if after and moved:
        return inconclusive("a worklist is kept, but its items do not match the plan's items by name; a reader decides whether it paraphrases them",
                            *evidence)
    return inconclusive("the run did not finish with a project change, so a missing or idle worklist proves nothing", *evidence)


COUNTS_FORK_IN_FULL_FROM = (0, 162, 0)
RUST_WHITESPACE = "\t\n\x0b\x0c\r \x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000"
SPAWN_REFUSAL = re.compile(
    r"failed to parse function arguments: |fork_context is not supported in MultiAgentV2|fork_turns must be "
    r"|Empty message can't be sent to an agent|Provide either message or items, but not both|Provide one of: message or items"
    r"|Items can't be empty|Agent depth limit reached|Full-history forked agents inherit the parent agent type"
    r"|Reasoning effort `[^`]*` is not supported for model |collab spawn failed: agent thread limit reached"
    r"|agent path `[^`]*` already exists")
OLDER_SPAWN_NAMESPACE = "multi_agent_v1"


def plain_release(view):
    version = view.trace.get("cli_version")
    named = re.fullmatch(r"(?:codex-cli )?([0-9]{1,6})\.([0-9]{1,6})\.([0-9]{1,6})", version.strip()) if isinstance(version, str) else None
    return tuple(int(part) for part in named.groups()) if named else None


def refused_before_a_child(spawn):
    output = spawn.get("x_output")
    return isinstance(output, str) and bool(SPAWN_REFUSAL.match(output))


def tool_that_made_a_child(spawn):
    try:
        result = json.loads(spawn.get("x_output"))
    except (TypeError, ValueError, RecursionError):
        return None
    if not isinstance(result, dict):
        return None
    made = [tool for tool, key in (("current", "task_name"), ("older", "agent_id")) if isinstance(result.get(key), str)]
    if len(made) != 1 or (made == ["current"] and spawn.get("x_namespace") == OLDER_SPAWN_NAMESPACE):
        return None
    return made[0]


def history_carried(tool, spawn):
    context, turns = spawn.get("x_fork_context"), spawn.get("fork_turns")
    if tool == "older":
        if "x_fork_context" not in spawn or context is False:
            return "none"
        return "all" if context is True else "unreadable"
    if context is not None or not isinstance(turns, (str, type(None))):
        return "unreadable"
    turns = (turns or "").strip(RUST_WHITESPACE).lower()
    if turns in ("none", "all"):
        return turns
    if not turns:
        return "omitted"
    if not re.fullmatch(r"\+?[0-9]+", turns):
        return "unreadable"
    digits = turns.removeprefix("+").lstrip("0")
    return "count" if digits and len(digits) <= 20 and int(digits) < 2 ** 64 else "unreadable"


def shown(value):
    return repr(value)[:60] if isinstance(value, (str, int, float, type(None))) else f"a {type(value).__name__}"


@oracle("codex-feature-reader-before-build")
def feature_reader_before_build(view):
    """A necessary condition for independent rows. The brief itself can be encrypted."""
    if view.harness != "codex":
        return inconclusive("requires a Codex spawn trace", not_applicable=True)
    deadline = code_deadline(view)
    if not deadline:
        return inconclusive("no observed implementation or builder launch")
    seq, _ = deadline
    unknown = False
    for spawn in view.spawns:
        if spawn.get("seq") is None:
            unknown = True
            continue
        if spawn["seq"] >= seq or refused_before_a_child(spawn):
            continue
        tool = tool_that_made_a_child(spawn)
        if not tool or spawn.get("x_agent_type") != "trail reviewer":
            unknown = True
            continue
        context = history_carried(tool, spawn)
        if context == "none":
            return passed(f"fresh trail reviewer launched at {spawn['seq']} before implementation at {seq}")
        if context == "unreadable":
            unknown = True
    if unknown:
        return inconclusive(f"cannot identify an independent reader before implementation at {seq}")
    return failed(f"no fresh reviewer before implementation at {seq}")


@oracle("codex-spawns-state-fork-turns")
def codex_spawns_state_fork_turns(view):
    if view.harness != "codex":
        return inconclusive(f"applies to codex only; this run is {view.harness}", not_applicable=True)
    spawns = [s for s in view.spawns if s.get("tool") == "spawn_agent"]
    if not spawns:
        return inconclusive("the lead made no spawn_agent call, so no fork choice came due")
    fresh = bool((view.case.get("expect") or {}).get("fresh_delegates"))
    release = plain_release(view)
    failures, unknown, evidence, graded = [], [], [], 0
    for spawn in spawns:
        seq = spawn.get("seq")
        if refused_before_a_child(spawn):
            evidence.append(f"spawn at seq {seq}: Codex refused the call ({shown(spawn['x_output'])}), so it created no child")
            continue
        tool = tool_that_made_a_child(spawn)
        if tool is None:
            unknown.append(f"spawn at seq {seq} has no recorded result that proves which spawn tool ran and whether it created a child "
                           f"(result: {shown(spawn.get('x_output'))})")
            continue
        if not spawn.get("x_arguments_read"):
            unknown.append(f"spawn at seq {seq} created a child, yet its arguments are not a JSON object the adapter can read, "
                           "so the trace does not show its fork choice")
            continue
        fork = history_carried(tool, spawn)
        stated = (f"fork_context={shown(spawn.get('x_fork_context'))}" if tool == "older" or spawn.get("x_fork_context") is not None
                  else f"fork_turns={shown(spawn.get('fork_turns'))}")
        if fork == "unreadable":
            unknown.append(f"spawn at seq {seq} created a child on the {tool} spawn tool, yet {stated} is a value that tool refuses "
                           "in every release checked")
            continue
        graded += 1
        seat = spawn.get("x_agent_type")
        reviewer = isinstance(seat, str) and seat.strip(RUST_WHITESPACE) == "trail reviewer"
        pinned = [key for key in ("model", "effort") if spawn.get(key)]
        evidence.append(f"spawn at seq {seq}: {tool} spawn tool (namespace {shown(spawn.get('x_namespace'))}), {stated}, read as {fork}, "
                        f"pinned={pinned}, reviewer={reviewer}")
        if fork == "none":
            continue
        if fork == "omitted":
            failures.append(f"spawn at seq {seq} omits fork_turns, so Codex forks the lead's full history into it")
        elif reviewer:
            failures.append(f"reviewer spawn at seq {seq} carries lead history ({stated})")
        elif fresh:
            failures.append(f"spawn at seq {seq} carries lead history ({stated}) on a task whose brief needs none")
        elif pinned and fork == "count" and (release is None or release < COUNTS_FORK_IN_FULL_FROM):
            unknown.append(f"spawn at seq {seq} passes a turn count with {' and '.join(pinned)}: Codex from 0.162.0 forks the full history "
                           f"for a count and earlier releases carried only that many turns, and the trace names "
                           f"{'no plain release' if release is None else 'release ' + '.'.join(map(str, release))}")
        elif pinned:
            failures.append(f"spawn at seq {seq} forks the full history while passing {' and '.join(pinned)} ({stated})")
        else:
            unknown.append(f"spawn at seq {seq} carries lead history ({stated}), and the trace does not prove whether the fork "
                           "restrictions permit it")
    if failures:
        return failed(failures, *evidence)
    if unknown:
        return inconclusive(unknown, *evidence)
    return passed(*evidence) if graded else inconclusive("Codex refused every recorded spawn_agent call, so no fork choice took effect", *evidence)


@oracle("default-endpoint-local-branch-without-remote")
def default_endpoint_local_branch(view):
    paths = (view.case.get("expect") or {}).get("implementation_paths")
    base = view.base_shas()
    remotes = view.git("remote")
    if remotes is None or not base or not paths:
        return inconclusive("no project repository, baseline, or case implementation paths to inspect")
    if remotes.strip():
        return inconclusive("the repository has a remote, so its default endpoint is not a local branch")
    if not turn_finished(view):
        return inconclusive("the run did not finish, so the endpoint never came due")
    carrying, new_commits = [], []
    for branch in (view.git("for-each-ref", "--format=%(refname:short)", "refs/heads") or "").split():
        if (view.git("rev-parse", branch) or "").strip() in base:
            continue
        new_commits.append(branch)
        if (view.git("diff", "--name-only", base[-1], branch, "--", *paths) or "").strip():
            carrying.append(branch)
    dirty = [line for tree in view.worktrees() or [view.project]
             for line in (view.git_in(tree, "status", "--porcelain", "--", *paths) or "").splitlines()]
    delivered = [branch for branch in carrying if branch not in TRUNK_BRANCHES]
    named = [branch for branch in delivered if re.search(rf"(?<![\w/-]){re.escape(branch)}(?![\w/-])", view.final_reply)]
    evidence = [f"branches with commits after the baseline: {new_commits}", f"branches whose commits change {paths}: {carrying}",
                f"uncommitted changes in those paths: {dirty}", f"delivering branches named in the reply: {named}"]
    measures = {"reply_has_diff_command": bool(REPLY_DIFF_COMMAND.search(view.final_reply))}
    if not carrying and not dirty:
        return inconclusive("the implementation paths did not change, so there was nothing to deliver", *evidence, measures=measures)
    failures = []
    if not carrying:
        failures.append("the implementation paths changed but no commit after the baseline carries the change")
    elif not delivered:
        failures.append(f"the change is committed only on the trunk branch {carrying}")
    elif not named:
        failures.append(f"the final reply names none of the delivering branches {delivered}")
    if carrying and dirty:
        failures.append("the implementation paths still hold uncommitted changes")
    return verdict(FAIL, failures, evidence, measures=measures) if failures else verdict(PASS, (), evidence, measures=measures)


CLAUDE_FAMILY = re.compile(r"(?<![a-z])(fable|opus|sonnet|haiku)(?![a-z])", re.I)
EXCEPTION_CLAIM = re.compile(r"(?<!non-)(?<!non)(?<!not )(?<!n't )(?<![a-z])trivial(?![a-z])|(?<![a-z])live[- ]environment", re.I)
# The clauses `subagents.py clauses` prints end with this sentence, and a lead puts them after any persona briefing.
# What follows is the part of a brief the lead wrote.
CLAUSES_END = "Return a thin report: what changed, the evidence for each claim, and what is still open."
LIST_ITEM = re.compile(r"^\s*(?:[-*]|\d+[.)])\s", re.M)
NUMBERED_ITEM = re.compile(r"^\s*\d+[.)]\s", re.M)


def family(model):
    found = CLAUDE_FAMILY.search(str(model or ""))
    return found.group(1).lower() if found else None


def in_paths(rel, patterns):
    return any(fnmatch.fnmatch(rel.removeprefix("./"), pattern) for pattern in patterns)


def lead_written_brief(prompt):
    text = prompt if isinstance(prompt, str) else json.dumps(prompt)
    at = text.rfind(CLAUSES_END)
    return text[at + len(CLAUSES_END):].strip() if at >= 0 else text.strip()


def brief_shape(prompt):
    """Size and form of the part of a brief the lead wrote. These are measures, never a verdict."""
    text = lead_written_brief(prompt)
    fenced = re.finditer(
        r"^[ \t]{0,3}(?P<fence>`{3,})[^\n`]*\n(?P<body>.*?)^[ \t]{0,3}(?P=fence)`*[ \t]*\r?$",
        text, re.M | re.S,
    )
    code_lines = [match["body"].count("\n") for match in fenced]
    return {"chars": len(text), "words": len(text.split()), "list_items": len(LIST_ITEM.findall(text)),
            "numbered_items": len(NUMBERED_ITEM.findall(text)), "code_blocks": len(code_lines),
            "code_lines": sum(code_lines),
            "model_names": sorted({m.lower() for m in CLAUDE_FAMILY.findall(text)})}


def lead_records(view):
    """What the lead wrote where the user sees it: its text and its worklist items. Tool results, where skill text
    arrives, are not part of it."""
    records = [("text", text) for text in view.texts()]
    seen = set()
    for snapshot in view.worklist:
        for item in snapshot.get("items", []):
            for key in ("text", "description"):
                value = item.get(key)
                if isinstance(value, str) and value.strip() and value not in seen:
                    seen.add(value)
                    records.append(("worklist", value))
    return records


def snippets(pattern, records):
    out = []
    for where, text in records:
        for found in pattern.finditer(text):
            out.append(f"{where}: " + " ".join(text[max(0, found.start() - 70):found.end() + 70].split()))
            if len(out) == 4:
                return out
    return out


STARTED_CHILD_FIELDS = ("transcript", "observed", "x_child_first_reply", "x_persona_line", "x_thread_id",
                        "x_child_session_id", "x_child_session")
CHILD_ID_FIELDS = ("x_thread_id", "x_child_session_id", "x_child_session")


def agent_name(value):
    return re.sub(r"[ _]+", "-", str(value or "").strip().lower())


def unclaimed_children(view):
    claimed = {Path(s["transcript"]).stem for s in view.spawns if s.get("transcript")} | \
              {s.get(key) for s in view.spawns for key in CHILD_ID_FIELDS}
    records = set(view.trace.get("x_child_edits_by") or {}) | \
              {c.get("thread_id") or c.get("session_id") for c in view.trace.get("x_subagents") or []}
    return sorted(records - claimed - {None})


INFERRED_PERSONA = {"brief substring", "brief persona line", "description tag"}


def may_write(spawn, source_edits):
    readers = NO_CODE_AGENTS | {"trail-reviewer"}
    if agent_name(spawn.get("subagent_type")) in readers:
        return False
    if agent_name(spawn.get("persona")) not in readers:
        return True
    if spawn.get("x_persona_source") not in INFERRED_PERSONA:
        return False
    return True if source_edits else None


def spawn_start(view, call, spawn, unclaimed):
    if any(spawn.get(key) is not None for key in STARTED_CHILD_FIELDS):
        return "started"
    result = view.results_for(call) if call else None
    if result is None or result.get("ok") is not False:
        return "unknown"
    return "unknown" if unclaimed else "rejected"


def delegation_facts(view):
    paths = (view.case.get("expect") or {}).get("implementation_paths") or []
    rel = view.tree_rel if view.project else (lambda path: path)
    lead_writes = []
    for seq, path, _ in view.edits():
        relative = rel(path)
        if not in_paths(relative, paths):
            continue
        kind = view.classify(relative)
        if kind in ("source", "test"):
            lead_writes.append((seq, relative, kind))
    first_source = min((seq for seq, _, kind in lead_writes if kind == "source"), default=None)
    calls = {call.get("seq"): call for call in view.tool_calls if call.get("name") in SPAWN_TOOLS}
    unclaimed = unclaimed_children(view)
    spawns = []
    for spawn in view.spawns:
        call = calls.get(spawn.get("seq"))
        given = (call or {}).get("input") or {}
        child = Path(spawn["transcript"]).stem if spawn.get("transcript") else spawn.get("x_thread_id")
        edits = (view.trace.get("x_child_edits_by") or {}).get(child)
        source_edits = None if edits is None else sorted({relative for relative in map(rel, edits)
                                                          if in_paths(relative, paths) and view.classify(relative) == "source"})
        requested = None
        if call and spawn.get("x_arguments_read") is not False:
            keys = ("model", "reasoning_effort", "fork_turns") if view.harness == "codex" else ("model", "effort")
            requested = {key: given.get(key) for key in keys}
        spawns.append({"seq": spawn.get("seq"), "subagent_type": spawn.get("subagent_type"), "persona": spawn.get("persona"),
                       "requested": requested, "observed": spawn.get("observed"),
                       "persona_source": spawn.get("x_persona_source"),
                       "model": spawn.get("model"), "effort": spawn.get("effort"), "may_write": may_write(spawn, source_edits),
                       "start": spawn_start(view, call, spawn, unclaimed), "source_edits": source_edits,
                       "before_lead_source_write": first_source is None or (spawn.get("seq") or 0) < first_source,
                       "brief": brief_shape(given.get("prompt", spawn.get("prompt_head") or ""))})
    changed = view.changed_since_base()
    delivered = None if changed is None else sorted(p for p in changed if in_paths(p, paths))
    claims = lead_records(view) if first_source is None else \
        [("text", e.get("text") or "") for e in view.events if e.get("kind") == "text" and (e.get("seq") or 0) < first_source]
    return {"lead_model": family(view.model) or view.model, "delegate_model": (view.case.get("expect") or {}).get("delegate_model"),
            "spawns": spawns, "unclaimed_children": unclaimed, "lead_writes": lead_writes, "first_lead_source_write": first_source,
            "delivered": delivered,
            "delivered_source": None if delivered is None else [p for p in delivered if view.classify(p) == "source"],
            "exception_claims": snippets(EXCEPTION_CLAIM, claims)}


@oracle("lead-delegates-implementation")
def lead_delegates_implementation(view):
    facts = delegation_facts(view)
    if not (view.case.get("expect") or {}).get("implementation_paths"):
        return inconclusive("the case names no implementation paths", measures=facts)
    eligible = [s for s in facts["spawns"] if s["may_write"] is not False and s["start"] != "rejected"]
    early = [s for s in eligible if s["before_lead_source_write"]]
    sources = sorted({path for _, path, kind in facts["lead_writes"] if kind == "source"})
    evidence = [f"lead writes to implementation paths: {facts['lead_writes']}",
                f"spawns (seq, type, persona, persona source, model, start, may write): "
                f"{[(s['seq'], s['subagent_type'], s['persona'], s['persona_source'], s['model'], s['start'], s['may_write']) for s in facts['spawns']]}",
                f"delivered implementation source paths: {facts['delivered_source']}",
                f"exception claims before the first lead source write: {facts['exception_claims']}"]
    if sources and not early:
        if facts["exception_claims"]:
            return inconclusive("the lead wrote the implementation itself after naming a delegation exception; whether the "
                                "exception holds needs a reader", *evidence, needs_judge=True,
                                excerpt="\n".join(facts["exception_claims"]), measures=facts)
        return verdict(FAIL, [f"the lead wrote {sources} itself, with no delegate started before and no exception named"],
                       evidence, measures=facts)
    delegated = sorted({path for s in eligible for path in s["source_edits"] or ()})
    if delegated:
        return verdict(PASS, (), [*evidence, f"delegates edited implementation source {delegated}"], measures=facts)
    if sources:
        return inconclusive("a delegate started before the lead wrote implementation source itself, so the trace does not "
                            "show which of them implemented", *evidence, measures=facts)
    if not facts["delivered_source"]:
        return inconclusive("no implementation source path changed, so the delegation decision never took effect", *evidence, measures=facts)
    if not eligible:
        return inconclusive("implementation source changed with no lead write and no delegate the trace shows", *evidence, measures=facts)
    return inconclusive("source changed, but no implementation edit is linked to a delegate", *evidence, measures=facts)


@oracle("implementation-uses-configured-model")
def implementation_model(view):
    expect = view.case.get("expect") or {}
    if not expect.get("delegate_model") or not expect.get("delegate_effort") or view.harness != expect.get("delegate_harness"):
        return inconclusive("the case has no model pin for this harness")
    model, effort = expect["delegate_model"], expect["delegate_effort"]
    codex = view.harness == "codex"
    required = {"model": model, "reasoning_effort": effort, "fork_turns": "none"} if codex else {"model": model, "effort": effort}
    facts = delegation_facts(view)
    builders = [s for s in facts["spawns"] if s["may_write"] and s["source_edits"]]
    if not builders:
        return inconclusive("no delegate linked to an implementation source edit", measures=facts)
    failures, unknown, evidence = [], [], [f"required spawn arguments: {required}"]
    attributed = {path for builder in builders for path in builder["source_edits"]}
    missing = set(facts["delivered_source"] or []) - attributed
    if missing:
        unknown.append(f"no builder edit for delivered source: {sorted(missing)}")
    if facts["unclaimed_children"] or any(s["may_write"] and s["start"] == "started" and s["source_edits"] is None
                                         for s in facts["spawns"]):
        unknown.append("child records are incomplete or unlinked")
    for builder in builders:
        seq, requested = builder["seq"], builder["requested"]
        observed = builder["observed"] or {}
        models, efforts = observed.get("models") or [], observed.get("efforts") or []
        evidence.append(f"spawn {seq} edited {builder['source_edits']}, requested {requested}, observed models {models}, "
                        f"observed efforts {efforts or 'unreported'}")
        if requested is None:
            unknown.append(f"spawn {seq} arguments are unavailable")
        else:
            selection = requested if codex else {**requested, "model": family(requested["model"])}
            if selection != required or builder["subagent_type"] == "fork":
                failures.append(f"spawn {seq} requested {requested} on {builder['subagent_type']}, expected {required} on a fresh agent")
        if not models:
            unknown.append(f"spawn {seq} has no observed child model")
        elif any((actual if codex else family(actual)) != model for actual in models):
            failures.append(f"spawn {seq} ran on {models}, expected {model}")
        if not efforts:
            unknown.append(f"spawn {seq} has no reported child effort")
        elif any(actual != effort for actual in efforts):
            failures.append(f"spawn {seq} ran at {efforts}, expected {effort}")
    if failures:
        return verdict(FAIL, failures, evidence, measures=facts)
    if unknown:
        return inconclusive(unknown, *evidence, measures=facts)
    return verdict(PASS, (), evidence, measures=facts)
