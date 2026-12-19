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


def project_directory():
    cwd = Path.cwd().resolve()
    return next(
        (directory for directory in (cwd, *cwd.parents) if (directory / ".git").exists()),
        cwd,
    )


def within_project(path, project):
    for ancestor in (path, *path.parents):
        try:
            if ancestor.samefile(project):
                return True
        except (FileNotFoundError, NotADirectoryError):
            continue
    return False


def outside_project(path, project):
    path = Path(path)
    if not path.is_absolute():
        return False
    try:
        for component in (path, *path.parents):
            if within_project(component.resolve(), project):
                return False
    except (OSError, RuntimeError, ValueError):
        return False
    return True


def executable_candidates(name, directory):
    if sys.platform != "win32":
        candidate = shutil.which(name, path=directory)
        if candidate:
            yield candidate
        return
    pathext = os.environ.get("PATHEXT") or ".COM;.EXE;.BAT;.CMD;.VBS;.JS;.WS;.MSC"
    suffixes = [
        suffix.rstrip(".") for suffix in pathext.split(";")
        if suffix.startswith(".") and not any(separator in suffix for separator in "/\\:")
    ]
    if name == "node":
        suffixes.append(".exe")
    for suffix in suffixes:
        candidate = os.path.join(directory, name + suffix)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            yield candidate


def codex_launcher(directories, project):
    for directory in directories:
        for candidate in executable_candidates("codex", directory):
            if outside_project(candidate, project):
                return candidate
    return None


def run_codex_feature_command(action, explicit_launcher):
    try:
        windows = sys.platform == "win32"
        path = os.environ.get("PATH", "")
        path_entries = windows_path_directories(path) if windows else path.split(os.pathsep)
        project = project_directory()
        directories = [
            directory for directory in path_entries
            if outside_project(directory, project)
            and all(outside_project(node, project) for node in executable_candidates("node", directory))
        ]
        if explicit_launcher is None:
            codex = codex_launcher(directories, project)
        elif Path(explicit_launcher).is_absolute() and os.path.isfile(explicit_launcher) and os.access(explicit_launcher, os.X_OK):
            codex = explicit_launcher
        else:
            return None
        if codex is None:
            return None
        if windows:
            entries = [f'"{directory}"' if ";" in directory else directory for directory in directories]
            env = dict(os.environ, PATH=";".join(entries), NODEFAULTCURRENTDIRECTORYINEXEPATH="1")
        else:
            env = dict(os.environ, PATH=os.pathsep.join(directories) or os.devnull)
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


def codex_features(explicit_launcher):
    statuses = {"multi_agent_v2": "unknown", "multi_agent": "unknown"}
    result = run_codex_feature_command("codex", explicit_launcher)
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
    parser.add_argument("--codex-launcher")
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
        for flag, status in codex_features(args.codex_launcher).items():
            print(flag, status)
    else:
        success = run_codex_feature_command(args.action, args.codex_launcher) is not None
        print("success" if success else "failure")
        return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
