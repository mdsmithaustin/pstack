"""Exercise local search tools on a known input. No package installs or project indexing."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


SAMPLE = Path(__file__).resolve().parents[1] / "assets" / "lookup.py"
CALL = "read_invoice(42)"


class ProbeError(Exception):
    pass


def run(directory, command, env=None):
    result = subprocess.run(command, cwd=directory, env=env, stdin=subprocess.DEVNULL,
                            capture_output=True, text=True, errors="replace", timeout=60)
    if result.returncode:
        error = result.stderr.lower()
        if "trust anchors" in error or "certificate" in error:
            raise ProbeError("check the certificate store visible to this session")
        if "temporary directory" in error or "permission denied" in error or "read-only" in error:
            raise ProbeError("check sandbox access and the temporary directory")
        if "fts" in error:
            raise ProbeError("check full-text search with gitnexus doctor")
        raise ProbeError(f"{command[1]} exited {result.returncode}")
    return result.stdout


def check(probe):
    try:
        if probe():
            return "working"
        return "degraded: expected match missing"
    except subprocess.TimeoutExpired:
        return "degraded: timed out"
    except ProbeError as exc:
        return f"degraded: {exc}"
    except OSError as exc:
        return f"degraded: {type(exc).__name__}"
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError):
        return "degraded: unexpected tool output"


def ripgrep():
    line = run(SAMPLE.parent, ["rg", "--no-config", "-F", CALL, SAMPLE.name])
    return line.strip() == "return " + CALL


def ast_grep():
    matches = json.loads(run(SAMPLE.parent, [
        "ast-grep", "run", "-l", "python", "-p", CALL, "--json=compact", SAMPLE.name,
    ]))
    return [hit["text"] for hit in matches] == [CALL]


def semgrep():
    env = dict(os.environ, SEMGREP_LOG_FILE=os.devnull)
    result = json.loads(run(SAMPLE.parent, [
        "semgrep", "scan", "--config", str(SAMPLE.with_suffix(".yaml")),
        "--metrics=off", "--disable-version-check", "--verbose", "--json", SAMPLE.name,
    ], env))
    return (not result["errors"] and not result["paths"]["skipped"]
            and [item["path"] for item in result["results"]] == [SAMPLE.name])


def basic_checks():
    probes = {"rg": ripgrep, "ast-grep": ast_grep, "semgrep": semgrep}
    return {name: check(probe) if shutil.which(name) else "missing" for name, probe in probes.items()}


def gitnexus(directory, prepare):
    # A storage override or a shared registry could select a real project.
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GITNEXUS_", "GIT_"))}
    env.update(GITNEXUS_HOME=str(directory / "registry"), GITNEXUS_NO_UPDATE_NOTIFIER="1",
               GITNEXUS_LBUG_EXTENSION_INSTALL="load-only", GITNEXUS_CONTENT_RETENTION="none",
               GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_OPTIONAL_LOCKS="0")
    root = directory / "example"
    if prepare:
        root.mkdir()
        shutil.copyfile(SAMPLE, root / SAMPLE.name)
        run(root, ["git", "init", "--quiet", "--template="], env)
        run(root, ["git", "symbolic-ref", "HEAD", "refs/heads/sample"], env)
        run(root, ["git", "add", SAMPLE.name], env)
        run(root, ["git", "-c", f"core.hooksPath={os.devnull}", "-c", "commit.gpgsign=false",
                   "-c", "user.name=Sample", "-c", "user.email=fixture",
                   "commit", "--quiet", "-m", "Search example"], env)
        run(root, ["gitnexus", "analyze", "--index-only"], env)
    if (not (root / ".git").is_dir() or not (root / ".gitnexus").is_dir()
            or (root / SAMPLE.name).read_bytes() != SAMPLE.read_bytes()):
        raise ProbeError("sample index missing or wrong sample")

    def current():
        status = json.loads(run(root, ["gitnexus", "status", "--json"], env))
        head = run(root, ["git", "rev-parse", "HEAD"], env).strip()
        if not (status["status"] == "up-to-date" and status["contentDrift"]["status"] == "current"
                and Path(status["repository"]).resolve() == root.resolve() and status["branch"] == "sample"
                and status["index"]["commit"] == status["current"]["commit"] == head):
            raise ProbeError("sample index is stale or belongs to a different checkout")
        return True

    def graph():
        impact = json.loads(run(root, [
            "gitnexus", "impact", "read_invoice", "--file", SAMPLE.name, "--depth", "8", "--include-tests",
        ], env))
        target = impact["target"]
        return (target["name"] == "read_invoice" and target["filePath"] == SAMPLE.name
                and any(hit["relationType"] == "CALLS" and hit["name"] == "print_receipt"
                        and hit["filePath"] == SAMPLE.name for hit in impact["byDepth"]["1"]))

    def search():
        hits = json.loads(run(root, ["gitnexus", "query", "invoice"], env))
        if hits.get("warning") or hits.get("partial"):
            raise ProbeError("incomplete results, check full-text search with gitnexus doctor")
        return any(hit["name"] == "read_invoice" and hit["filePath"] == SAMPLE.name for hit in hits["definitions"])

    status = check(current)
    if status != "working":
        return {"status": status, "graph": "untested", "full_text": "untested"}
    return {"status": status, "graph": check(graph), "full_text": check(search)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--prepare-gitnexus", action="store_true", help="index a private temporary sample")
    group.add_argument("--sample", type=Path, help="query the lead's prepared sample without rebuilding it")
    args = parser.parse_args()
    result = basic_checks()
    if not shutil.which("gitnexus"):
        result["gitnexus"] = "missing"
    elif not (args.prepare_gitnexus or args.sample):
        result["gitnexus"] = "on PATH, untested"
    else:
        try:
            sample = Path(tempfile.mkdtemp(prefix="pstack-search-")) if args.prepare_gitnexus else args.sample.resolve()
            if args.prepare_gitnexus:
                result["sample"] = str(sample)
            result["gitnexus"] = gitnexus(sample, args.prepare_gitnexus)
        except (OSError, ProbeError, subprocess.TimeoutExpired) as exc:
            reason = str(exc) if isinstance(exc, ProbeError) else type(exc).__name__
            result["gitnexus"] = f"degraded: sample unavailable ({reason})"
    print(json.dumps(result))


if __name__ == "__main__":
    main()
