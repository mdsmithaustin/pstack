"""Run with an empty temporary directory and --baseline first, then reuse it."""

import argparse
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("workspace", type=Path)
parser.add_argument("--baseline", action="store_true")
args = parser.parse_args()
root = args.workspace.resolve()
repos = {f"app{i}" for i in range(20)}
expected = {(name, f"f{i}.py", "route", "GET", f"/{i}") for name in repos for i in range(500)}
expected_files = {Path(name, path) for name, path, *_ in expected}
if args.baseline and not any(root.iterdir()):
    for name in sorted(repos):
        repo = root / name
        subprocess.run(["git", "init", "-q", repo], check=True)
        for i in range(500):
            (repo / f"f{i}.py").write_text(
                f"""from fastapi import FastAPI
app = FastAPI()
@app.get("/{i}")
def route(): return {i}
"""
            )


def search():
    files = subprocess.check_output(["rg", "--files", "."], cwd=root, text=True).splitlines()
    hits = subprocess.check_output(["rg", "-l", r"@app\.get", "."], cwd=root, text=True).splitlines()
    if any(
        len(paths) != len(expected_files) or set(map(Path, paths)) != expected_files
        for paths in (files, hits)
    ):
        raise RuntimeError("incomplete enumeration or search")


times = []
for _ in range(10):
    start = time.monotonic()
    if args.baseline:
        output = search()
    else:
        output = subprocess.check_output([sys.executable, "tools/product_view.py", root, "--json"])
    seconds = time.monotonic() - start
    if output is not None:
        data = json.loads(output)
        routes = {
            (item["repo"], item["path"], item["type"], item.get("method"), item["value"])
            for item in data["inventory"]
        }
        if (
            len(data["repositories"]) != len(repos)
            or {repo["path"] for repo in data["repositories"]} != repos
            or len(data["inventory"]) != len(expected)
            or routes != expected
            or data["gaps"]
        ):
            raise RuntimeError("incomplete scan")
    print(seconds, flush=True)
    times.append(seconds)
median = statistics.median(times)
print("median", median, "range", min(times), max(times))
if not args.baseline and median > 15:
    raise SystemExit("above 15 seconds")
