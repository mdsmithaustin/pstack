"""Read-only drift checks for pins outside Dependabot's package manifests."""
import json
import os
from pathlib import Path
import re
import subprocess
import tomllib
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


def pin(path, pattern):
    matches = re.findall(pattern, (ROOT / path).read_text(), re.MULTILINE)
    if len(matches) != 1:
        raise ValueError(f"Expected one pin in {path}")
    return matches[0]


def latest(url):
    with urlopen(url, timeout=20) as response:
        data = json.load(response)
    return data.get("info", data)["version"]


def refs(repo, *args):
    return subprocess.check_output(["git", "ls-remote", "--exit-code", f"https://github.com/{repo}.git", *args],
                                   text=True, timeout=30).splitlines()


def skill_ci():
    tags = [line.split("/")[-1] for line in refs("mdsmithaustin/skill-ci", "refs/tags/v*")]
    versions = [tag for tag in tags if re.fullmatch(r"v\d+\.\d+\.\d+", tag)]
    return max(versions, key=lambda tag: tuple(map(int, tag[1:].split("."))))


def builds_versions():
    with urlopen("https://raw.githubusercontent.com/mdsmithaustin/pstack-builds/main/toolchain.json", timeout=20) as response:
        toolchain = json.load(response)
    return {**toolchain["minimum"], **toolchain["pin"]}


def shared_versions():
    toolchain = json.loads((ROOT / "toolchain.json").read_bytes())
    for name, version in toolchain["minimum"].items():
        yield name, version
    for name in ("go", "java", "node-release", "tlc"):
        yield name, toolchain["pin"][name]


def checks():
    setup = "skills/setup-pstack/SKILL.md"
    yield "no-mistakes", json.loads((ROOT / "skills/poteto-mode/scripts/no-mistakes/gatekeeper.json").read_bytes())["revision"], \
        lambda: refs("kunchenguid/no-mistakes", "HEAD")[0].split()[0]
    yield "skill-ci", tomllib.loads((ROOT / ".skill-ci.toml").read_text())["version"], skill_ci
    for package, path in (("skills", "tools/probe-subagent-install.py"), ("@ast-grep/cli", setup)):
        version = pin(path, re.escape(package) + r"@(\d+\.\d+\.\d+)")
        yield package, version, lambda name=package: latest("https://registry.npmjs.org/" + name.replace("/", "%2F") + "/latest")
    for package, path in (("semgrep", setup), ("uv", "tools/uv-requirements.txt")):
        version = pin(path, package + r"==(\d+\.\d+\.\d+)")
        yield package, version, lambda name=package: latest(f"https://pypi.org/pypi/{name}/json")
    for name, version in shared_versions():
        yield f"PStack Builds {name}", version, lambda name=name: builds_versions()[name]


def main():
    rows = ["| Dependency | Fork | Upstream | Result |", "| --- | --- | --- | --- |"]
    failed = False
    for name, current, fetch in checks():
        try:
            upstream = fetch()
            if not re.fullmatch(r"[0-9a-f]{40}|v?\d+(?:\.\d+){0,2}", upstream):
                raise ValueError("Unexpected upstream version")
            status = "Current" if current == upstream else "Review update"
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError) as error:
            print(f"{name} lookup failed: {error}")
            upstream, status = "unknown", "Retry lookup"
            failed = True
        if status == "Review update":
            print(f"::warning::{name} differs from upstream ({current} -> {upstream}). Review before updating.")
        rows.append(f"| {name} | {current} | {upstream} | {status} |")
    summary = "\n".join(rows)
    print(summary)
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as stream:
            print(summary, file=stream)
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
