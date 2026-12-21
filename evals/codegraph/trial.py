import json
import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from statistics import median

PINS = {
    "click": "fd183b2ced1cb5857784fe7fb22f4982f671f098",
    "flask": "7fff56f5172c48b6f3aedf17ee14ef5c2533dfd1",
}
FILES = {
    "api.py": """from payments import charge, refund as cancel, submit
import payments as p
from other import charge as fake

def checkout():
    charge()
    p.audit()
    submit()

def retry():
    p.charge()
    fake()

def undo():
    cancel()

def route(path):
    return lambda f: f

@route("/pay")
def pay():
    checkout()

def register(handler):
    return handler

run = register(undo)

def worker():
    run()

def dispatch():
    actions = {"void": undo, "pay": pay}
    actions["pay"]()

def status():
    getattr(p, "audit")()

def repeat():
    retry()
    retry()
""",
    "other.py": "def charge(): pass\n",
    "payments.py": """def charge(): pass
def refund(): pass
def submit(): pass
def audit(): pass
def settle(): pass
def expire(): pass
def report(): pass
def purge(): pass
""",
    "legacy.py": """import payments
def close():
    payments.expire()
    payments.purge()
""",
    "jobs.py": """import payments
def finish():
    payments.settle()
    payments.report()
""",
}
LIVE = """import payments

def send():
    payments.report()

def close():
    payments.settle()
    payments.purge()
"""
KEY = {
    "payments.py:charge": {"api.py:6", "api.py:11"},
    "other.py:charge": {"api.py:12"},
    "payments.py:refund": {"api.py:15"},
    "payments.py:audit": {"api.py:7", "api.py:37"},
    "payments.py:submit": {"api.py:8"},
    "api.py:checkout": {"api.py:22"},
    "api.py:route": {"api.py:20"},
    "api.py:register": {"api.py:27"},
    "api.py:undo": {"api.py:30"},
    "api.py:pay": {"api.py:34"},
    "api.py:retry": {"api.py:40", "api.py:41"},
    "api.py:worker": set(),
    "payments.py:settle": {"jobs.py:7"},
    "payments.py:report": {"jobs.py:4"},
    "payments.py:expire": set(),
    "payments.py:purge": {"jobs.py:8"},
    "click/utils.py:make_default_short_help": {"click/core.py:1074"},
    "click/core.py:resolve_command": {
        "click/core.py:1824",
        "click/core.py:1846",
        "click/shell_completion.py:562",
        "click/shell_completion.py:576",
    },
    "flask/helpers.py:get_root_path": {"flask/sansio/scaffold.py:96"},
    "flask/sansio/scaffold.py:_endpoint_from_view_func": {
        "flask/sansio/app.py:614",
        "flask/sansio/blueprints.py:105",
    },
}
STALE = {"settle", "report", "expire", "purge"}
MODEL = "gpt-6-luna"
HINT = "\nUnverified CodeGraph hints (possibly stale): "


def score(answer, expected):
    claims = json.loads(answer)
    if not isinstance(claims, list) or not all(isinstance(x, str) for x in claims):
        raise ValueError("expected an array of locations")
    found = set(claims)
    return dict(
        correct=sorted(found & expected),
        wrong=sorted(found - expected),
        missing=sorted(expected - found),
    )


def grade(answer, expected):
    try:
        return score(answer, expected)
    except ValueError:
        return dict(correct=[], wrong=["Invalid answer format"], missing=sorted(expected))


def command(cwd, *args, **kwargs):
    return subprocess.run(
        args,
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        timeout=180,
        **kwargs,
    ).stdout


def prepare(path, name, inputs):
    path.mkdir()
    command(path, "git", "init", "-q")
    if name == "demo":
        for file, source in FILES.items():
            (path / file).write_text(source)
        return
    sha = PINS[name]
    repo = inputs / name
    files = command(repo, "git", "ls-tree", "-r", "--name-only", sha, f"src/{name}")
    for file in files.splitlines():
        if file.endswith(".py"):
            destination = path / file.removeprefix("src/")
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text(command(repo, "git", "show", f"{sha}:{file}"))


def graph_query(output, symbol):
    data = json.loads(output)
    if (
        not isinstance(data, dict)
        or data.get("symbol") != symbol
        or not isinstance(data.get("callers"), list)
    ):
        raise ValueError("invalid callers response")
    return json.dumps(data["callers"], separators=(",", ":"))


def input_tokens(prefix):
    final = json.loads(prefix.with_suffix(".events").read_text().splitlines()[-1])
    if final["type"] != "turn.completed" or final["usage"]["input_tokens"] <= 0:
        raise ValueError(f"incomplete turn {prefix}")
    return final["usage"]["input_tokens"]


def run_pair(case, task, repo, graph, guide, out, repeat):
    file, symbol = task.split(":")
    question = f"""This run is unattended. Do not wait for a human reply.
Inspect only Python files in this directory, read-only. Never execute project code.
Find every call site for {symbol} defined in {file}. Verify against current source.
Count explicit invocations including decorators and statically bound indirect calls.
Exclude mere references, imports, definitions, implicit framework calls and transitive callers.
Return only a JSON array of distinct relative path:line strings (one-based call lines,
no ./ prefix), or [] if none. Use this source guide without delegating:
{guide}"""
    for arm in ("source", "graph") if (case + repeat) % 2 == 0 else ("graph", "source"):
        prefix = out / f"{case:02}-{repeat}-{arm}"
        prompt = question
        start = time.monotonic()
        if arm == "graph":
            raw = graph("callers", symbol, "--file", file, "--json")
            prefix.with_suffix(".graph").write_text(raw)
            prompt += HINT + graph_query(raw, symbol)
        before_model = time.monotonic()
        prefix.with_suffix(".prompt").write_text(prompt)
        answer = prefix.with_suffix(".answer")
        with (
            prefix.with_suffix(".events").open("w") as events,
            prefix.with_suffix(".err").open("w") as err,
        ):
            subprocess.run(
                [
                    "codex",
                    "exec",
                    "--ephemeral",
                    "--ignore-user-config",
                    "--json",
                    "-s",
                    "read-only",
                    "-m",
                    MODEL,
                    "-c",
                    'model_reasoning_effort="medium"',
                    "-o",
                    answer,
                    "-",
                ],
                cwd=repo,
                text=True,
                input=prompt,
                stdout=events,
                stderr=err,
                timeout=300,
                check=True,
            )
        elapsed = time.monotonic() - start
        row = dict(
            task=task,
            repeat=repeat,
            arm=arm,
            seconds=elapsed,
            query_seconds=before_model - start,
            tokens=input_tokens(prefix),
            **grade(answer.read_text(), KEY[task]),
        )
        prefix.with_suffix(".json").write_text(json.dumps(row))
        print(prefix.name, row, flush=True)


def run_task(case, task, repo, graph, guide, out):
    for repeat in range(3):
        run_pair(case, task, repo, graph, guide, out, repeat)


def trial(inputs, out, binary, workers):
    out.mkdir()
    guide = (
        Path(__file__).resolve().parents[2] / "skills/how/references/code-search.md"
    ).read_text()
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        env = dict(os.environ, HOME=scratch, CODEGRAPH_TELEMETRY="0", CODEGRAPH_NO_UPDATE_CHECK="1")
        version = command(root, binary, "--version", env=env).strip()
        if version != "1.6.7":
            raise ValueError(version)
        cold = {}
        info = dict(
            codegraph=version,
            model=MODEL,
            effort="medium",
            pins=PINS,
            codex=command(root, "codex", "--version").strip(),
            cold=cold,
        )
        for name in ["demo", *PINS]:
            repo = root / name
            prepare(repo, name, inputs)
            index = root / (name + "-index")
            prepare(index, name, inputs)
            start = time.monotonic()
            log = command(index, binary, "init", "--local-only", env=env)
            cold[name] = time.monotonic() - start
            (out / f"{name}.log").write_text(log)
            if name == "demo":
                for folder in (repo, index):
                    (folder / "jobs.py").write_text(LIVE)
                    (folder / "legacy.py").unlink()
        (out / "versions.json").write_text(json.dumps(info))
        jobs = []
        for case, (task, expected) in enumerate(KEY.items()):
            name = task.split("/")[0] if "/" in task else "demo"
            repo = root / name
            index = root / (name + "-index")
            evidence = {}
            for location in sorted(expected):
                path, line = location.split(":")
                evidence[location] = (repo / path).read_text().splitlines()[int(line) - 1]
            (out / f"{case:02}.key").write_text(json.dumps(evidence))
            graph = partial(command, index, binary, env=env)
            jobs.append((case, task, repo, graph, guide, out))
        with ThreadPoolExecutor(workers) as pool:
            run_task(*jobs[0])
            futures = [pool.submit(run_task, *job) for job in jobs[1:]]
            for future in futures:
                future.result()


def summarize(rows, cold):
    gains = []
    errors = []
    stale_losses = []
    for task in KEY:
        wins = 0
        for repeat in range(3):
            source = rows[task, repeat, "source"]
            graph = rows[task, repeat, "graph"]
            wins += len(graph["correct"]) > len(source["correct"])
            if set(graph["wrong"]) - set(source["wrong"]):
                errors.append((task, repeat))
            if task.split(":")[1] in STALE and set(source["correct"]) - set(graph["correct"]):
                stale_losses.append((task, repeat))
        if wins >= 2:
            gains.append(task)
    stats = {}
    for arm in ("source", "graph"):
        exact = [
            row
            for (_, _, side), row in rows.items()
            if side == arm and not row["wrong"] and not row["missing"]
        ]
        stats[arm] = {"exact": len(exact)}
        for metric in ("seconds", "tokens"):
            values = [row[metric] for row in exact]
            if values:
                stats[arm][metric] = [min(values), median(values), max(values)]
    warm = all(stats[a]["exact"] for a in stats) and all(
        stats["graph"][metric][1] <= 1.1 * stats["source"][metric][1]
        for metric in ("seconds", "tokens")
    )
    passed = (
        len(gains) >= 2 and not errors and not stale_losses and warm and max(cold.values()) <= 60
    )
    return dict(
        decision="go" if passed else "stop",
        gains=gains,
        errors=errors,
        stale_losses=stale_losses,
        cold=cold,
        stats=stats,
    )


def report(out):
    info = json.loads((out / "versions.json").read_text())
    if info["pins"] != PINS or info["codegraph"] != "1.6.7" or set(info["cold"]) != {"demo", *PINS}:
        raise ValueError("unexpected trial inputs")
    rows = {}
    for case, task in enumerate(KEY):
        if set(json.loads((out / f"{case:02}.key").read_text())) != KEY[task]:
            raise ValueError(task)
        for repeat in range(3):
            baseline = ""
            for arm in ("source", "graph"):
                prefix = out / f"{case:02}-{repeat}-{arm}"
                row = json.loads(prefix.with_suffix(".json").read_text())
                if (row["task"], row["repeat"], row["arm"]) != (task, repeat, arm):
                    raise ValueError(prefix)
                prompt = prefix.with_suffix(".prompt").read_text()
                if row["tokens"] != input_tokens(prefix) or not prompt:
                    raise ValueError(prefix)
                if arm == "source":
                    baseline = prompt
                else:
                    hints = graph_query(
                        prefix.with_suffix(".graph").read_text(), task.split(":")[1]
                    )
                    if prompt != baseline + HINT + hints:
                        raise ValueError(prefix)
                row.update(grade(prefix.with_suffix(".answer").read_text(), KEY[task]))
                rows[task, repeat, arm] = row
    print(json.dumps(summarize(rows, info["cold"]), indent=2))


if __name__ == "__main__":
    if len(sys.argv) == 2:
        report(Path(sys.argv[1]))
    else:
        inputs, out, binary = [Path(arg).resolve() for arg in sys.argv[1:4]]
        trial(inputs, out, binary, int(sys.argv[4]))
        report(out)
