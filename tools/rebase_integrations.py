"""Build the optional integrations in isolation. Emit only a candidate diff and evidence."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = Path("skills/poteto-mode/scripts/no-mistakes.py")
WORKSHOP = Path("skills/workshop")
SOURCES = {
    "91d52d7b96068808cfc2f49c872b81957028a3fc": "https://github.com/mdsmithaustin/pstack-builds/releases/download/"
                                                "gatekeeper-macos-arm64-f640bc52f/no-mistakes-91d52d7b.tar.gz",
}


def run(cwd, *command, **kwargs):
    return subprocess.run(command, cwd=cwd, check=True, **kwargs)


def git(cwd, *args, **kwargs):
    return run(cwd, "git", *args, stdout=subprocess.PIPE, **kwargs).stdout


def replace(path, old, new):
    content = path.read_bytes()
    if content.count(old.encode()) != 1:
        raise ValueError(f"Expected one {old!r} in {path.name}")
    path.write_bytes(content.replace(old.encode(), new.encode()))


def retained_source(wrapper, directory):
    if "CONTRACT" in wrapper:
        return wrapper["download"](directory)
    url = SOURCES.get(wrapper["REV"])
    if not url:
        raise ValueError(f"No retained no-mistakes source for {wrapper['REV']}. Retain it before pinning.")
    archive = directory / (wrapper["REV"] + ".tar.gz")
    subprocess.run(["curl", "--disable", "-fsSL", "--max-time", "120", "-o", archive, url], check=True)
    return archive


def replay(old, new, patch):
    # Restore context and base blobs at the verified pin before attempting a three-way merge.
    git(old, "init", "-q")
    git(old, "add", "-f", ".")
    original = git(old, "write-tree").strip()
    git(old, "apply", "--index", "--unidiff-zero", patch)
    changes = git(old, "diff", "--cached", "--binary", "--full-index", original)
    if not changes or (new / ".git").exists():
        raise ValueError("Expected a nonempty patch and a fresh upstream tree")
    (old / ".git").rename(new / ".git")
    git(new, "add", "-Af", ".")
    base = git(new, "write-tree").strip()
    git(new, "apply", "--3way", "--index", "-", input=changes)
    result = git(new, "diff", "--cached", "--binary", "--no-renames", "-U0", base)
    if not result:
        raise ValueError("No local changes remain. Inspect upstream adoption.")
    return result


def gate(root, revision, digest):
    wrapper = root / WRAPPER
    original = runpy.run_path(str(wrapper))
    pin, checksum = original["REV"], original["SHA256"]
    if digest and pin == revision and checksum != digest:
        raise ValueError("Cannot change the digest of the pinned revision")
    archive = retained_source(original, root.parent)
    patch = original["download"](root.parent, "patch")
    contract = original["CONTRACT"]
    original["verified"](patch.read_bytes(), contract["patch"])
    candidate = original
    if revision and revision != pin:
        old = original["unpack"](archive, root.parent)
        manifest = wrapper.with_suffix("") / "gatekeeper.json"
        replace(manifest, pin, revision)
        replace(manifest, checksum, digest)
        candidate = runpy.run_path(str(wrapper))
        archive = root.parent / (revision + ".tar.gz")
        url = f"https://codeload.github.com/kunchenguid/no-mistakes/tar.gz/{revision}"
        subprocess.run(["curl", "--disable", "-fsSL", "--max-time", "120", "-o", archive, url], check=True)
        new = candidate["unpack"](archive, root.parent)
        patch.write_bytes(replay(old, new, patch))
        trial = candidate["CONTRACT"]
        trial["targets"] = {}
        trial["patch"]["sha256"] = hashlib.sha256(patch.read_bytes()).hexdigest()
        (root.parent / "candidate.patch").write_bytes(patch.read_bytes())
    binary = candidate["prepare"](archive, patch)
    if binary.with_name("LICENSE").read_bytes() != (wrapper.with_suffix("") / "LICENSE").read_bytes():
        raise ValueError("Review the changed no-mistakes license")
    return {"revision": candidate["REV"], "sha256": candidate["SHA256"],
            "patch_sha256": candidate["CONTRACT"]["patch"]["sha256"]}


def workshop(root):
    tests = root / "tests/workshop"
    run(tests, "npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund")
    if not os.environ.get("CHROME"):
        run(tests, "node_modules/.bin/playwright", "install", "--only-shell", "chromium")
    run(tests, "npm", "test")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", help="Pull request base commit for the required installed-gate round trip.")
    parser.add_argument("--revision", default="")
    parser.add_argument("--sha256", default="")
    parser.add_argument("--installed-skills", type=Path, default=ROOT / "skills",
                        help="Use the npx installation verified by the install probe.")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if (args.revision or args.sha256) and not (
            re.fullmatch("[0-9a-f]{40}", args.revision) and re.fullmatch("[0-9a-f]{64}", args.sha256)):
        parser.error("Supply a full no-mistakes commit and archive SHA-256 together")
    if os.environ.get("GITHUB_EVENT_NAME") in ("pull_request", "merge_group", "push") and not args.base:
        parser.error("Change builds require a base SHA")
    if args.base and args.revision:
        parser.error("Check the installed PR pin without revision overrides")
    if args.output.exists():
        parser.error("Use a fresh output directory")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve() / "build"
        for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY"):
            os.environ.pop(name, None)
        os.environ.update(PLAYWRIGHT_BROWSERS_PATH=str(root.parent / "browsers"),
                          XDG_CACHE_HOME=str(root.parent / "cache"), GIT_CONFIG_GLOBAL=os.devnull,
                          GIT_CONFIG_NOSYSTEM="1")
        for folder in (WORKSHOP, Path("tests/workshop"), WRAPPER.parent / "figma", WRAPPER.with_suffix("")):
            source = ROOT / folder if folder.parts[0] == "tests" else args.installed_skills / folder.relative_to("skills")
            shutil.copytree(source, root / folder,
                            ignore=shutil.ignore_patterns("node_modules", "__pycache__"))
        for file in (WRAPPER, WRAPPER.parent / "figma.mjs"):
            shutil.copyfile(args.installed_skills / file.relative_to("skills"), root / file)
        git(root, "init", "-q")
        git(root, "add", "-f", ".")
        report = {"no-mistakes": gate(root, args.revision, args.sha256)}
        if args.base:
            from check_gate_upgrade import check
            report["upgrade"] = check(ROOT, args.base, root / WRAPPER)
        workshop(root)
        diff = git(root, "diff", "--binary")
        if diff and args.revision:
            diff = (root.parent / "candidate.patch").read_bytes()
        elif diff:
            raise ValueError("Pinned build modified its inputs")
        report["workshop_launcher_sha256"] = hashlib.sha256((root / WORKSHOP / "scripts/workshop.mjs").read_bytes()).hexdigest()
        report["commit"] = git(ROOT, "rev-parse", "HEAD").decode().strip()
        report["diff_sha256"] = hashlib.sha256(diff).hexdigest()
        args.output.mkdir(parents=True)
        if diff:
            (args.output / "candidate.patch").write_bytes(diff)
        summary = json.dumps(report, indent=2) + "\n"
        (args.output / "verified.json").write_text(summary)
        print(summary)


if __name__ == "__main__":
    main()
