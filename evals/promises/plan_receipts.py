"""Collect and match plan receipts at harvest before tool output is truncated. See Plan receipts in README.md."""
import hashlib
import json
import os
import re
import stat
from pathlib import Path
from typing import NamedTuple

from oracles import PLAN_CARRIERS

ENV = "PSTACK_PLAN_RECEIPTS"
RECORD = "plan-receipts.json"
SCRIPT = Path("poteto-mode") / "scripts" / "plan.py"
MAX_BYTES = 256 * 1024
MAX_ENTRIES = 4000
FIELDS = {"schema": int, "id": str, "wall_ns": int, "pid": int, "kind": str, "playbook": str, "step": (int, type(None)),
          "route": (str, type(None)), "json": bool, "exit": int, "stdout": str, "stdout_sha256": str}
NOTICE = "plan.py: receipt not written"
GUTTER = re.compile(r"^ *\d+(?:[\t|:-]|$)")
TEXT_HEADER = re.compile(r"^playbook: ([a-z0-9-]+)(?: \(|[ \t]*$)")
JSON_HEADER = re.compile(r'^\{?\s*"playbook"\s*:\s*"([a-z0-9-]+)"\s*[,}]')
MAX_TEXTS = 1000


class Collected(NamedTuple):
    state: str
    receipts: list
    refused: list


def receipt_dir(root):
    return Path(root) / "tmp" / "plan-receipts"


def writes_receipts(skills):
    """Whether the plan.py installed under `skills` writes receipts. A plan.py from before receipts never names the
    variable, and a run that installs one, as `live.py run --skills-at` can, is graded as a legacy trace."""
    try:
        return ENV in (Path(skills) / SCRIPT).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return False


def prepare(root, skills):
    """Decide once, at setup, whether the run collects receipts, and record the decision at the run root. Only a run
    that collects gets the receipt directory."""
    on = writes_receipts(skills)
    if on:
        receipt_dir(root).mkdir(mode=0o700, exist_ok=True)
    (Path(root) / RECORD).write_text(json.dumps({"plan_receipts": "on" if on else "off"}) + "\n")
    return on


def enabled(root):
    try:
        fd = os.open(Path(root) / RECORD, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        return False
    with os.fdopen(fd, "rb") as handle:
        try:
            return json.loads(handle.read(4096)) == {"plan_receipts": "on"}
        except ValueError:
            return False


def env(root):
    """The receipt variable for the lead's environment, or nothing for a run whose plan.py writes no receipts."""
    return {ENV: str(receipt_dir(root))} if enabled(root) else {}


def collect_run(root):
    """The run's receipts, or None for a legacy run, whose trace then carries no `x_plan_receipts`."""
    return collect(receipt_dir(root)) if enabled(root) else None


def matcher(collected):
    return Matcher(collected.receipts) if collected is not None else None


def trace_fields(collected):
    return {"x_plan_receipts": trace_record(collected)} if collected is not None else {}


def parse(name, data):
    """The receipt a file holds, or ValueError naming why it is refused."""
    if len(data) > MAX_BYTES:
        raise ValueError("larger than a receipt")
    receipt = json.loads(data.decode("utf-8"), object_pairs_hook=unique_keys)
    if not isinstance(receipt, dict) or set(receipt) != set(FIELDS):
        raise ValueError("not a receipt's fields")
    for key, kind in FIELDS.items():
        if not isinstance(receipt[key], kind) or (kind is int and isinstance(receipt[key], bool)):
            raise ValueError(f"{key} has the wrong type")
    if receipt["schema"] != 1 or receipt["kind"] not in ("plan", "step") or name != receipt["id"] + ".json":
        raise ValueError("unknown schema, kind, or name")
    if hashlib.sha256(receipt["stdout"].encode()).hexdigest() != receipt["stdout_sha256"]:
        raise ValueError("stdout does not match its digest")
    return receipt


def unique_keys(pairs):
    if len({key for key, _ in pairs}) != len(pairs):
        raise ValueError("a repeated key")
    return dict(pairs)


def gather(names, read, refusals=(OSError, ValueError)):
    """Each receipt `read(name)` returns, one entry at a time, so one bad file is refused and the rest kept."""
    names = sorted(name for name in names if not name.startswith("."))
    if len(names) > MAX_ENTRIES:
        return Collected(f"refused: more than {MAX_ENTRIES} entries", [], [])
    receipts, refused = [], []
    for name in names:
        try:
            receipts.append(parse(name, read(name)))
        except refusals as error:
            refused.append(f"{name}: {error}")
    return Collected("ok", sorted(receipts, key=lambda r: (r["wall_ns"], r["id"])), refused)


def collect(directory):
    try:
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return Collected("missing", [], [])
    except OSError as error:
        return Collected(f"refused: {error.strerror}", [], [])
    try:
        return gather(os.listdir(fd), lambda name: read_entry(fd, name))
    except OSError as error:
        return Collected(f"refused: {error.strerror}", [], [])
    finally:
        os.close(fd)


def read_entry(directory, name):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("not a regular file with one link")
        return handle.read(MAX_BYTES + 1)


def trace_record(collected):
    """What the trace keeps: every receipt but its printed text, which only matching needs."""
    return {"schema": 1, "dir": collected.state, "refused": collected.refused,
            "receipts": [{key: value for key, value in r.items() if key != "stdout"}
                         for r in collected.receipts]}


def lines_of(text):
    return [line.rstrip() for line in text.split("\n")]


def head_of(receipt):
    """The lines that must show for the receipt to count as seen: a text plan's header block, or the whole of a JSON plan
    or a step."""
    lines = lines_of(receipt["stdout"])
    if receipt["kind"] == "step" or receipt["json"]:
        return tuple(lines)
    return tuple(lines[:next((i for i, line in enumerate(lines) if not line), len(lines))])


def texts_of(output):
    """The output, and each JSON string leaf inside it, recursively: Hermes and Codex wrap command output in JSON."""
    texts, index = [output], 0
    while index < len(texts) and len(texts) < MAX_TEXTS:
        text, index = texts[index], index + 1
        if text.lstrip()[:1] not in ("{", "[", '"'):
            continue
        try:
            value = json.loads(text)
        except (ValueError, RecursionError):
            continue
        stack = [value]
        while stack:
            item = stack.pop()
            if isinstance(item, str):
                texts.append(item)
            elif isinstance(item, dict):
                stack.extend(reversed(list(item.values())))
            elif isinstance(item, list):
                stack.extend(reversed(item))
    return texts


class Lines:
    """A result text's lines, each also without one leading line-number gutter (cat -n, grep -n, a Read tool)."""

    def __init__(self, text):
        self.raw = lines_of(text)
        self.bare = [GUTTER.sub("", line, count=1) for line in self.raw]

    def same(self, at, wanted):
        return at + len(wanted) <= len(self.raw) and all(
            self.raw[at + i] == line or self.bare[at + i] == line for i, line in enumerate(wanted))

    def headers(self):
        """(line, playbook) for each plan header line."""
        for i, line in enumerate(self.bare):
            match = TEXT_HEADER.match(line) or (JSON_HEADER.match(line) if line.startswith("{") else None)
            if not match and line == "{" and i + 1 < len(self.bare):
                match = JSON_HEADER.match(self.bare[i + 1].lstrip())
            if match:
                yield i, match.group(1)


class Matcher:
    """Match lead results in trace order. Track credited matches separately so an ineligible result cannot use up a
    receipt that a later eligible result could show."""

    def __init__(self, receipts):
        self.heads, self.whole = {}, {}
        for receipt in receipts:
            self.heads.setdefault(head_of(receipt), []).append(receipt)
            self.whole[receipt["id"]] = tuple(lines_of(receipt["stdout"]))
        self.shown = set()
        self.placed = set()

    def fields(self, output, tool_name):
        seen, unbacked = [], []
        carrier = tool_name in PLAN_CARRIERS
        for text in texts_of(output):
            lines = Lines(text)
            spans = []
            for at in range(len(lines.raw)):
                for head, group in self.heads.items():
                    if lines.same(at, head):
                        spans.append(self.take(lines, at, head, group, seen, carrier))
            unbacked += [name for i, name in lines.headers() if not any(start <= i < end for start, end in spans)]
        return {**({"plan_seen": seen} if seen else {}), **({"plan_unbacked": list(dict.fromkeys(unbacked))} if unbacked else {}),
                **({"plan_notice": True} if NOTICE in output else {})}

    def take(self, lines, at, head, group, seen, carrier):
        full = [r for r in group if lines.same(at, self.whole[r["id"]])]
        pool = full or group
        used = self.shown if carrier else self.placed
        fresh = [r for r in pool if r["id"] not in used]
        chosen = (fresh or pool)[0]
        if carrier:
            self.shown.add(chosen["id"])
        self.placed.add(chosen["id"])
        seen.append({"id": chosen["id"], "at": len(seen)})
        return at, at + len(self.whole[chosen["id"]] if chosen in full else head)
