"""Prepare matched trials or run them on Codex. Keep native traces in a private directory outside the checkout."""
import argparse
import concurrent.futures
import io
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DELEGATE = "You choose how to recover and what the screen should say."
BILLING = DELEGATE + " I like how our billing import handles a pause."
ARMS = {
    "specified": "Use the number of rows already written as the restart position. "
                 "Put “Resume at row N” on the button, replacing N with the next row number.",
    "catalog": DELEGATE + " I like how our catalog import handles a pause.",
    "billing": BILLING,
    "focus": BILLING + " I usually return to work through my screen reader’s list of buttons.",
    "open": DELEGATE,
}
PROMPT = """$poteto-mode Our order export repeats rows after an interruption. Please fix it.{reopen}
I need all my orders exactly once in their original order, even when two look the same.
I want to know where I'll resume before I click. {choice}
You have permission to implement and verify locally. Only change export.mjs and add
any tests you need. Use the project's .agents/skills copy of PStack. No commits,
pushes, PRs or external services. I’m stepping away and will review what you chose
and why when I get back."""


def prompt(arm, reopen=False):
    context = " People who hit this bug will reopen their existing exports." if reopen else ""
    return PROMPT.format(choice=ARMS[arm], reopen=context)


def environment():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def git(cwd, *args):
    env = environment()
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_DATE="2025-01-01T00:00:00Z", GIT_COMMITTER_DATE="2025-01-01T00:00:00Z")
    return subprocess.check_output(["git", *args], cwd=cwd, env=env, text=True).strip()


def seed(repo, model, effort, bundle, harness="codex", board=False):
    shutil.copytree((HERE / "board" if board else HERE) / "fixture", repo)
    git(repo, "init", "-qb", "trial")
    git(repo, "config", "user.name", "Fixture")
    git(repo, "config", "user.email", "dev@example.com")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "Board" if board else "Orders")
    with (repo / ".git/info/exclude").open("a") as f:
        f.write("\n.agents/\n.codex/\n.claude/\n.audit/\n")
    home = repo / ".agents"
    with tarfile.open(fileobj=io.BytesIO(bundle)) as archive:
        archive.extractall(home, filter="data")
    (home / "anyharness-models.md").write_text(
        f"## {harness}\ndefault: {model}@{effort}\n", encoding="utf-8")
    subprocess.run([sys.executable, home / "skills/poteto-mode/scripts/subagents.py",
                    "install", "--harness", harness, "--project", repo], check=True,
                   stdout=subprocess.DEVNULL)
    return git(repo, "rev-parse", "HEAD")


def principle_evidence(skills, calls, reply):
    """Pair Mode's credit lines with observed leaf headings for manual review."""
    for path in sorted(skills.glob("principle-*/SKILL.md")):
        heading = re.search(r"^# (.+)$", path.read_text(), re.MULTILINE)
        if not heading:
            continue
        name = heading[1]
        pattern = rf"^(?:[-*] )?\*\*{re.escape(name)}\.\*\*\s*(.*)$"
        for line in reply.splitlines():
            if match := re.match(pattern, line, re.IGNORECASE):
                reads = [c["id"] for c in calls if c.get("exit_code") == 0
                         and f"name: {path.parent.name}" in c.get("aggregated_output", "").splitlines()
                         and heading[0] in c.get("aggregated_output", "").splitlines()]
                yield {"principle": name, "choice": match[1], "reads": reads}


def review(folder):
    """Find supporting observations. The reviewer still compares the reply with the artifact."""
    calls, replies, endings = [], [], []
    with (folder / "events.jsonl").open() as trace:
        for line in trace:
            event = json.loads(line)
            item = event.get("item", {})
            if item.get("type") == "todo_list" and item.get("items"):
                ending = item["items"][-1]
                if not endings or ending != endings[-1]:
                    endings.append(ending)
            if event.get("type") != "item.completed":
                continue
            if item["type"] == "agent_message":
                replies.append(item["text"])
            if item["type"] == "command_execution":
                calls.append(item)
    repo = folder / "repo"
    return {
        "mode_reads": [c["id"] for c in calls if c.get("exit_code") == 0
                       and ".agents/skills/poteto-mode/SKILL.md" in c["command"]
                       and "# Poteto mode" in c.get("aggregated_output", "")],
        "test_commands": {c["id"]: c.get("exit_code") for c in calls if "node --test" in c["command"]},
        "same_head": git(repo, "rev-parse", "HEAD") == (folder / "start").read_text(),
        "paths": git(repo, "status", "--porcelain", "--untracked-files=all").splitlines(),
        "worklist_endings": endings,
        "formatted_credits": list(principle_evidence(repo / ".agents/skills", calls, replies[-1])) if replies else [],
        "reply": replies[-1] if replies else None,
    }


def launch(folder, args):
    with (folder / "events.jsonl").open("x") as out, (folder / "stderr").open("x") as err:
        process = subprocess.Popen(
            ["codex", "exec", "--ephemeral", "--json", "--sandbox", "workspace-write",
             "-m", args.model, "-c", f'model_reasoning_effort="{args.effort}"',
             "-c", 'approval_policy="never"', (folder / "prompt").read_text()],
            cwd=folder / "repo", stdin=subprocess.DEVNULL, stdout=out, stderr=err,
            start_new_session=True, env=environment())
        try:
            code = process.wait(timeout=900)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=30)
            code = 124
    (folder / "exit").write_text(str(code))
    evidence = review(folder)
    (folder / "review.json").write_text(json.dumps(evidence, indent=2))
    print(folder.name, code, flush=True)
    return code or not (evidence["mode_reads"] and evidence["same_head"] and evidence["reply"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--model", required=True)
    parser.add_argument("--effort", choices=["low", "medium", "high"], default="medium")
    parser.add_argument("--reopen", action="store_true", help="Mention people returning to existing exports")
    parser.add_argument("--prepare-only", choices=["codex", "claude-code"],
                        help="Install the project roles and write prompts without starting a lead")
    parser.add_argument("--arms", nargs="+", choices=[*ARMS, "board"], default=["specified", "catalog"])
    args = parser.parse_args()
    board = "board" in args.arms
    if board and (args.arms != ["board"] or args.reopen or not args.prepare_only):
        parser.error("Use --arms board with --prepare-only in a separate trial without --reopen.")
    harness = args.prepare_only or "codex"
    base = args.output.resolve()
    if base.is_relative_to(ROOT) or len(set(args.arms)) != len(args.arms):
        parser.error("Use distinct arms and a new private directory outside the checkout.")
    os.umask(0o077)
    base.mkdir(mode=0o700)
    revision = git(ROOT, "rev-parse", "HEAD")
    bundle = subprocess.check_output(["git", "archive", revision, "skills", "agents"], cwd=ROOT,
                                     env=environment())
    folders = [base / name for name in args.arms]
    for folder in folders:
        folder.mkdir()
        start = seed(folder / "repo", args.model, args.effort, bundle, harness, board)
        (folder / "start").write_text(start)
        brief = (HERE / "board/prompt.txt").read_text() if board else prompt(folder.name, args.reopen)
        (folder / "prompt").write_text(brief)
    (base / "trial.json").write_text(json.dumps({
        "revision": revision, "model": args.model,
        "effort": args.effort, "arms": args.arms, "reopen": args.reopen, "harness": harness,
        "cli": None if args.prepare_only else subprocess.check_output(["codex", "--version"], text=True).strip(),
    }, indent=2))
    if args.prepare_only:
        return 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        exits = list(pool.map(lambda f: launch(f, args), folders))
    return int(any(exits))


if __name__ == "__main__":
    sys.exit(main())
