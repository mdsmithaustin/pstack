import argparse
from functools import partial
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

try:
    import tomllib
except ImportError:
    tomllib = None


CODEX_FEATURE_COMMANDS = {
    "codex": ("list",),
    "codex-enable-multi-agent-v2": ("enable", "multi_agent_v2"),
    "codex-disable-multi-agent": ("disable", "multi_agent"),
}


def setting_status(path, parse, keys, enabled):
    if path is None:
        return "unknown"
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


def home_settings_path(relative):
    if sys.platform == "win32":
        profile = os.environ.get("USERPROFILE")
        if profile:
            return Path(profile) / relative
    try:
        return Path.home() / relative
    except (RuntimeError, KeyError):
        return None


def claude_status():
    flag = "CLAUDE_CODE_ENABLE_TODO_TOOLS"
    if os.environ.get(flag) == "1":
        return "on"
    paths = (
        home_settings_path(".claude/settings.json"),
        Path(".claude/settings.json"),
        Path(".claude/settings.local.json"),
    )
    parse = partial(json.loads, parse_constant=reject_json_constant)
    statuses = [setting_status(path, parse, ("env", flag), "1") for path in paths]
    if "on" in statuses:
        return "on"
    return "unknown" if "unknown" in statuses else "off"


def windows_path_directories(path):
    while path:
        if path.startswith('"'):
            directory, closing_quote, path = path[1:].partition('"')
            if not closing_quote or (path and not path.startswith(";")):
                return
            path = path[1:]
        else:
            directory, _, path = path.partition(";")
        yield directory


def codex_launcher(directories):
    if sys.platform != "win32":
        return shutil.which("codex", path=os.pathsep.join(directories))
    pathext = os.environ.get("PATHEXT") or ".COM;.EXE;.BAT;.CMD;.VBS;.JS;.WS;.MSC"
    suffixes = [
        suffix.rstrip(".") for suffix in pathext.split(";")
        if suffix.startswith(".") and not any(separator in suffix for separator in "/\\:")
    ]
    for directory in directories:
        for suffix in suffixes:
            candidate = os.path.join(directory, "codex" + suffix)
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return candidate
    return None


def run_codex_feature_command(action):
    try:
        windows = sys.platform == "win32"
        path_entries = windows_path_directories(os.environ.get("PATH", "")) if windows else os.get_exec_path()
        directories = [directory for directory in path_entries if Path(directory).is_absolute()]
        if not directories:
            return None
        codex = codex_launcher(directories)
        if codex is None:
            return None
        if windows:
            entries = [f'"{directory}"' if ";" in directory else directory for directory in directories]
            env = dict(os.environ, PATH=";".join(entries), NODEFAULTCURRENTDIRECTORYINEXEPATH="1")
        else:
            env = dict(os.environ, PATH=os.pathsep.join(directories))
        return subprocess.run(
            [codex, "features", *CODEX_FEATURE_COMMANDS[action]],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def codex_features():
    statuses = {"multi_agent_v2": "unknown", "multi_agent": "unknown"}
    result = run_codex_feature_command("codex")
    if result is None:
        return statuses
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[0] in statuses:
            statuses[fields[0]] = {"true": "on", "false": "off"}.get(fields[-1], "unknown")
    return statuses


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("claude", *CODEX_FEATURE_COMMANDS))
    args = parser.parse_args()
    if args.action == "claude":
        print("CLAUDE_CODE_ENABLE_TODO_TOOLS", claude_status())
    elif args.action == "codex":
        codex_home = os.environ.get("CODEX_HOME")
        config = Path(codex_home) / "config.toml" if codex_home else home_settings_path(".codex/config.toml")
        status = "unknown" if tomllib is None else setting_status(
            config, tomllib.loads, ("tools", "update_plan", "enabled"), True
        )
        print("tools.update_plan.enabled", status)
        for flag, status in codex_features().items():
            print(flag, status)
    else:
        success = run_codex_feature_command(args.action) is not None
        print("success" if success else "failure")
        return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
