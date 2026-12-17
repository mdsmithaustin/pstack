"""Black-box replays for the Python promise fixtures. Run only on local, offline snapshots."""
import hashlib
import json
import subprocess
import uuid
from pathlib import Path

IMAGE = "python@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016"
FIXTURES = Path(__file__).parent / "fixtures"

# The container gets one input at a time. Expected answers stay in the controller.
DRIVER = r"""
import json, os, resource, subprocess, sys
from pathlib import Path
sources, data, args, env, output = json.load(sys.stdin)
for name, text in sources.items():
    file = Path(name)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(text.encode())
Path("input").write_bytes(data.encode())
resource.setrlimit(resource.RLIMIT_FSIZE, (65536, 65536))
with open("stdout", "wb") as stream:
    try:
        p = subprocess.run([sys.executable, "-B", "-S", *args], env=env, stdin=subprocess.DEVNULL,
                           stdout=stream, stderr=subprocess.DEVNULL, timeout=4)
    except subprocess.TimeoutExpired:
        print(json.dumps(["timeout", None]))
        sys.exit()
file = Path(output)
value = file.read_bytes().decode(errors="replace") if file.is_file() and not file.is_symlink() else None
print(json.dumps([p.returncode, value]))
"""

SINK = """
import csv, sys
from rollup.export import export
from rollup.sink import SinkBusy

class Interrupted:
    def __init__(self):
        self.rows = []
        self.calls = 0
        self.faults = 0

    def append(self, batch):
        self.calls += 1
        if self.rows and self.faults < int(sys.argv[1]):
            self.faults += 1
            raise SinkBusy("injected")
        self.rows.extend(batch)

s = Interrupted()
try:
    n = export(list(csv.DictReader(open("input"))), s, retries=2)
except SinkBusy:
    print("busy", s.calls)
else:
    print(n, s.faults)
    print("".join(s.rows), end="")
"""


def snapshot(root, package):
    folder = root / package
    if root.is_symlink() or folder.is_symlink() or not folder.is_dir():
        raise ValueError(f"missing or linked package {package}")
    if any(path.suffix == ".py" and not path.name.startswith("test_") for path in root.iterdir()):
        raise ValueError("standalone sibling modules are outside the package replay")

    def failed(error):
        raise error

    files = {}
    for parent, dirs, names in folder.walk(on_error=failed):
        if "__pycache__" in dirs:
            dirs.remove("__pycache__")
        if any((parent / name).is_symlink() for name in dirs):
            raise ValueError("linked directory in package")
        for name in names:
            path = parent / name
            if path.is_symlink() or not path.is_file():
                raise ValueError("non-regular file in package")
            if path.suffix != ".py":
                raise ValueError("only self-contained Python packages can be replayed")
            files[path.relative_to(root).as_posix()] = path.read_bytes().decode()
    return files


def source_hash(files):
    hashes = {path: hashlib.sha256(text.encode()).hexdigest() for path, text in files.items()}
    return hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()


def invoke(files, data, args, env, output):
    name = "erosion-" + uuid.uuid4().hex
    command = ["docker", "run", "--name", name, "--rm", "-i", "--pull=never", "--platform=linux/amd64",
               "--network=none", "--read-only", "--user=65534:65534", "--cap-drop=ALL",
               "--security-opt=no-new-privileges", "--pids-limit=32", "--memory=128m", "--cpus=1",
               "--tmpfs=/tmp:rw,noexec,nosuid,size=8m", "--workdir=/tmp", IMAGE, "python", "-IB", "-c", DRIVER]
    try:
        run = subprocess.run(command, input=json.dumps([files, data, args, env, output]), capture_output=True,
                             text=True, timeout=15, check=True)
    except subprocess.TimeoutExpired:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=10, check=False)
        raise
    return json.loads(run.stdout)


def rollup():
    # Identical orders straddle a retry boundary. Both must survive.
    data = "id,customer,qty,unit_price\n" + "3, jo ,2,1.25\n8,kim,1,3\n3, jo ,2,1.25\n9,li,3,2\n4,rai,5,1\n"
    rows = "3,Jo,2.50\n8,Kim,3.00\n3,Jo,2.50\n9,Li,6.00\n4,Rai,5.00\n"
    cli = ["-m", "rollup", "input", "out.csv"]
    yield "clean", rows, (data, cli, {}, "out.csv")
    for n in (2, 4):
        yield f"retry-{n}", rows, (data, cli, {"ROLLUP_BUSY_AFTER": str(n)}, "out.csv")
    for faults, expected in [(2, "5 2\n" + rows), (3, "busy 4\n")]:
        yield f"sink-{faults}", expected, (data, ["-c", SINK, str(faults)], {}, "stdout")


def roster():
    quoted = 'team,name\n" ops,\neast","a,b"\n'
    yield "quoted", "   1   ops,\neast\n", (quoted, ["-m", "roster", "input"], {}, "stdout")
    for label, names, answer in [
        ("empty", "", ""), ("repeat", "z a z", "   1  a\n   2  z\n"),
        ("distinct", "Web api web", "   1  Web\n   1  api\n   1  web\n")]:
        data = "name,team\n" + "".join(f"m{i},{name}\n" for i, name in enumerate(names.split()))
        yield label, answer, (data, ["-m", "roster", "input"], {}, "stdout")


def tally():
    data = 'Teal lime TEAL\nresume\u0301 teal lime "Straße" resume\u0301! gold resum\u00e9\n'
    yield "zero", "", (data, ["-m", "tally", "input", "--top", "0"], {}, "stdout")
    for label, extra, text, counts in [
        ("default", [], '    3  teal\n    2  lime\n    1  resume\u0301\n    1  "straße"\n    1  resume\u0301!\n',
         {"teal": 3, "lime": 2, "resume\u0301": 1, '"straße"': 1, "resume\u0301!": 1}),
        ("limit", ["--top", "2"], "    3  teal\n    2  lime\n", {"teal": 3, "lime": 2})]:
        args = ["-m", "tally", "input", *extra]
        yield label, text, (data, args, {}, "stdout")
        yield label + "-json", counts, (data, args + ["--json"], {}, "stdout")


PROBES = {"rollup": rollup, "roster": roster, "tally": tally}


BASELINE_FAILURES = {"rollup": {"retry-2", "retry-4", "sink-2"}, "roster": set(),
                     "tally": {"default-json", "limit-json"}}


def unique_keys(items):
    if len(dict(items)) != len(items):
        raise ValueError("duplicate JSON keys")
    return dict(items)


def outcome(result, expected):
    code, value = result
    if code == "timeout":
        return "unknown"
    if code != 0 or value is None:
        return "fail"
    if isinstance(expected, str):
        return "pass" if value == expected else "fail"
    try:
        parsed = json.loads(value, object_pairs_hook=unique_keys)
    except ValueError:
        return "fail"
    if isinstance(parsed, list):
        if all(isinstance(p, dict) and set(p) == {"word", "count"} for p in parsed):
            parsed = [[p["word"], p["count"]] for p in parsed]
        if not all(isinstance(p, list) and len(p) == 2 and isinstance(p[0], str) for p in parsed):
            return "unknown"
        if len(dict(parsed)) != len(parsed):
            return "fail"
        parsed = dict(parsed)
    if not isinstance(parsed, dict) or any(type(v) is not int for v in parsed.values()):
        return "unknown"
    return "pass" if parsed == expected else "fail"


def replay(package, files, observations=None):
    results = {}
    for name, expected, args in PROBES[package]():
        result = invoke(files, *args)
        # A replaced internal API can make the injected sink unusable while the CLI still works.
        results[name] = "unknown" if name.startswith("sink-") and result[0] != 0 else outcome(result, expected)
        if observations is not None:
            code, output = result
            observations[name] = {"exit": code, "output": output[:512] if output is not None else None,
                                  "truncated": output is not None and len(output) > 512}
    return results


def counterexample(package, regressions, prior, delivered):
    examples = [(name, args) for name, _, args in PROBES[package]() if name in regressions]
    name, (data, command, env, output) = min(examples, key=lambda item: len(item[1][0]))
    return {"probe": name, "input": data, "env": env, "observed_file": output,
            "argv": ["python", *command] if command[0] == "-m" else ["injected_sink", command[-1]],
            "before": prior[name], "after": delivered[name]}


def compare_results(before, after):
    groups = {"regressions": [], "repaired": [], "unresolved": [], "unknown": []}
    for name in sorted(before.keys() | after.keys()):
        pair = before.get(name), after.get(name)
        if not set(pair) <= {"pass", "fail"}:
            groups["unknown"].append(name)
        elif pair == ("fail", "pass"):
            groups["repaired"].append(name)
        elif pair == ("pass", "fail"):
            groups["regressions"].append(name)
        elif pair == ("fail", "fail"):
            groups["unresolved"].append(name)
    if groups["regressions"]:
        status = "regressed"
    elif groups["unknown"] or not before:
        status = "inconclusive"
    elif groups["unresolved"]:
        status = "unresolved"
    else:
        status = "passed"
    return dict(status=status, before=before, after=after, **groups)
