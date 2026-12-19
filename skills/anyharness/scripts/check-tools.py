import argparse
from functools import partial
import json
import os
from pathlib import Path
import subprocess
import sys

try:
    import tomllib
except ImportError:
    tomllib = None


def setting_status(path, parse, keys, enabled):
    try:
        value = parse(path.read_bytes().decode("utf-8"))
    except FileNotFoundError:
        return "off"
    except (OSError, ValueError, RecursionError, OverflowError):
        return "unknown"
    for key in keys:
        if not isinstance(value, dict):
            return "unknown"
        if key not in value:
            return "off"
        value = value[key]
    if type(value) is not type(enabled):
        return "unknown"
    return "on" if value == enabled else "off"


def reject_json_constant(_value):
    raise ValueError("Invalid JSON constant")


def claude_status():
    flag = "CLAUDE_CODE_ENABLE_TODO_TOOLS"
    if os.environ.get(flag) == "1":
        return "on"
    paths = (
        Path.home() / ".claude/settings.json",
        Path(".claude/settings.json"),
        Path(".claude/settings.local.json"),
    )
    parse = partial(json.loads, parse_constant=reject_json_constant)
    statuses = [setting_status(path, parse, ("env", flag), "1") for path in paths]
    if "on" in statuses:
        return "on"
    return "unknown" if "unknown" in statuses else "off"


def codex_launcher():
    suffixes = [""]
    if sys.platform == "win32":
        pathext = os.environ.get("PATHEXT") or ".COM;.EXE;.BAT;.CMD;.VBS;.JS;.WS;.MSC"
        suffixes = [
            suffix.rstrip(".") for suffix in pathext.split(";")
            if suffix.startswith(".") and not any(separator in suffix for separator in "/\\:")
        ]
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        if not directory:
            continue
        for suffix in suffixes:
            candidate = os.path.abspath(os.path.join(directory, "codex" + suffix))
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return candidate
    return None


def codex_features():
    statuses = {"multi_agent_v2": "unknown", "multi_agent": "unknown"}
    try:
        codex = codex_launcher()
        if codex is None:
            return statuses
        result = subprocess.run(
            [codex, "features", "list"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return statuses
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[0] in statuses:
            statuses[fields[0]] = {"true": "on", "false": "off"}.get(fields[-1], "unknown")
    return statuses


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("harness", choices=("claude", "codex"))
    args = parser.parse_args()
    if args.harness == "claude":
        print("CLAUDE_CODE_ENABLE_TODO_TOOLS", claude_status())
    else:
        config = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
        status = "unknown" if tomllib is None else setting_status(
            config, tomllib.loads, ("tools", "update_plan", "enabled"), True
        )
        print("tools.update_plan.enabled", status)
        for flag, status in codex_features().items():
            print(flag, status)


if __name__ == "__main__":
    main()
