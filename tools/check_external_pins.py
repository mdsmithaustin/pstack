"""Read-only drift checks for pins outside Dependabot's package manifests."""
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import subprocess
import tomllib
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
VERSION = r"[0-9a-f]{40}|v?\d+\.\d+\.\d+"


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


def toolchain_versions(data):
    toolchain = json.loads(data)
    return {**toolchain["minimum"], **toolchain["pin"]}


def builds_checks():
    try:
        with urlopen("https://raw.githubusercontent.com/mdsmithaustin/pstack-builds/main/toolchain.json", timeout=20) as response:
            theirs = toolchain_versions(response.read())
    except (OSError, HTTPException, ValueError, KeyError, TypeError) as error:
        def failed(error=error):
            raise error
        yield "PStack Builds toolchain", "toolchain.json", failed, VERSION
        return
    ours = toolchain_versions((ROOT / "toolchain.json").read_bytes())
    for name in sorted(ours.keys() & theirs.keys()):
        yield f"PStack Builds {name}", ours[name], lambda value=theirs[name]: value, r"\d+(?:\.\d+){0,2}"


def upstream_checks():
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


def checks():
    for check in upstream_checks():
        yield *check, VERSION
    yield from builds_checks()


def main():
    rows = ["| Dependency | Fork | Upstream | Result |", "| --- | --- | --- | --- |"]
    failed = False
    for name, current, fetch, accepted in checks():
        try:
            upstream = fetch()
            if not re.fullmatch(accepted, upstream):
                raise ValueError("Unexpected upstream version")
            status = "Current" if current == upstream else "Review update"
        except (OSError, HTTPException, subprocess.SubprocessError, ValueError, KeyError, IndexError, TypeError) as error:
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
