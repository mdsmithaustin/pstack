"""Exercise local search tools on a known input. No package installs or project indexing."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess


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
    except (json.JSONDecodeError, KeyError, TypeError):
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


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    print(json.dumps(basic_checks()))
