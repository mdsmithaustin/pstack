#!/usr/bin/env python3
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = "skills@1.11.0"


def run(command: list[str], project: Path, environment: dict[str, str]) -> str:
    result = subprocess.run(command, cwd=project, env=environment, capture_output=True, text=True, timeout=180)
    if result.returncode:
        raise RuntimeError(f"{command!r} exited {result.returncode}\n{result.stdout}{result.stderr}")
    return result.stdout


def probe_formatter(script: Path, project: Path, environment: dict[str, str], receipt: Path) -> dict:
    command = [sys.executable, str(script)]
    report = {
        "status": "started",
        "argv": command,
        "cwd": str(project),
        "path": environment["PATH"],
        "invocations": [],
    }
    receipt.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for name, arguments, document, expected_exit, expected_kind, expected_text in (
        (
            "accepted",
            [],
            b'{"work":{"verb":"publish","target":"status-page"},"evidence":[{"source":"publication check","value":"review-token is required"}],"dependency":{"kind":"operator_action","verb":"provide","target":"review-token"}}',
            0,
            "reply",
            'My work to publish "status-page" remains pending.\n'
            'Observed evidence:\n'
            '- The value from "publication check" was "review-token is required".\n'
            '\nWill you provide "review-token"?\n',
        ),
        (
            "invalid",
            [],
            b'{"work":{"verb":"publish","target":"status-page"},"evidence":[{"source":"publication check","value":"review-token is required"}],"dependency":{"kind":"operator_action","verb":"provide or replace","target":"review-token"}}',
            2,
            "invalid",
            "INVALID: dependency.verb must match [a-z]+(?:-[a-z]+)*\n",
        ),
        ("help", ["--help"], None, 0, "help", None),
    ):
        invocation = [*command, *arguments]
        stdin = {"stdin": subprocess.DEVNULL} if document is None else {"input": document}
        result = subprocess.run(
            invocation, **stdin, cwd=project, env=environment,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180,
        )
        captured = {
            "name": name,
            "argv": invocation,
            "stdin_hex": None if document is None else document.hex(),
            "stdin_source": "devnull" if document is None else "input",
            "exit": result.returncode,
            "stdout_hex": result.stdout.hex(),
            "stderr_hex": result.stderr.hex(),
        }
        report["invocations"].append(captured)
        receipt.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        if result.returncode != expected_exit or result.stderr:
            raise AssertionError(f"{script} formatter {name} returned incorrect status or stderr; see {receipt}")
        generated = json.loads(result.stdout.decode("ascii"))
        captured["generated_data"] = generated
        receipt.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        if (
            not isinstance(generated, dict)
            or set(generated) != {"kind", "text"}
            or generated["kind"] != expected_kind
            or not isinstance(generated["text"], str)
            or not generated["text"].endswith("\n")
            or any(0xD800 <= ord(character) <= 0xDFFF for character in generated["text"])
        ):
            raise AssertionError(f"{script} formatter {name} returned an invalid generated record; see {receipt}")
        expected_record = {"kind": expected_kind, "text": generated["text"] if expected_text is None else expected_text}
        expected_stdout = (json.dumps(expected_record, ensure_ascii=True, separators=(",", ":")) + "\n").encode("ascii")
        if result.stdout != expected_stdout:
            raise AssertionError(f"{script} formatter {name} returned incorrect record or body; see {receipt}")
        if name == "help" and (
            "--help" not in generated["text"]
            or "PSTACK_SKILLS_ROOT" not in generated["text"]
            or generated["text"].count("```sh\n") < 3
        ):
            raise AssertionError(f"{script} formatter help lacks executable usage examples; see {receipt}")
    report["status"] = "passed"
    receipt.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return {"status": "passed", "receipt": str(receipt)}


def probe_integrations(skills: Path, project: Path, environment: dict[str, str]) -> None:
    scripts = "poteto-mode/scripts"
    files = [f"{scripts}/gate-review.py", f"{scripts}/no-mistakes.py", f"{scripts}/figma.mjs"]
    for folder in ("workshop", f"{scripts}/no-mistakes", f"{scripts}/figma"):
        files.extend(str(p.relative_to(ROOT / "skills")) for p in (ROOT / "skills" / folder).rglob("*")
                     if p.is_file() and not {"node_modules", "__pycache__"}.intersection(p.parts))
    for name in files:
        if (skills / name).read_bytes() != (ROOT / "skills" / name).read_bytes():
            raise AssertionError(f"installed integration differs from source: {name}")
    if (project / ".no-mistakes.yaml").exists() or "no-mistakes" in run(["git", "remote"], project, environment).splitlines():
        raise AssertionError("installation registered a gate in the consumer repository")
    wrapper = [sys.executable, "-IB", str(skills / scripts / "no-mistakes.py")]
    audit = json.loads(run([*wrapper, "readiness"], project, environment))
    if audit["status"] != "off":
        raise AssertionError("ordinary checkout should have no gate")
    plan = run([*wrapper, "plan", "--endpoint", "pr"], project, environment)
    if json.loads(plan)["route"] != "pstack":
        raise AssertionError(f"ordinary repository unexpectedly opted into no-mistakes: {plan}")


def probe_case(run_root: Path, copy: bool, source_skills: list[str]) -> dict:
    case = run_root / ("copy" if copy else "symlink")
    project = case / "consumer project"
    project.mkdir(parents=True)
    source = case / "installer source"
    shutil.copytree(ROOT / "skills", source / "skills", ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
    (project / ".hermes").mkdir()
    environment = dict(os.environ, XDG_STATE_HOME=str(case / "installer-state"), DISABLE_TELEMETRY="1", CI="1")
    # Simulate a separate consumer even when this probe itself runs inside an attended gate.
    for key in ("NO_MISTAKES_GATE", "NM_HOME", "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
        environment.pop(key, None)
    environment.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    run(["git", "init", "-q"], project, environment)
    command = ["npx", "--yes", INSTALLER, "add", str(source), "--skill", "*", "--agent", "claude-code", "codex", "hermes-agent", "--yes"]
    if copy:
        command.append("--copy")
    try:
        output = run(command, project, environment)
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        (case / "install.log").write_text(str(error), encoding="utf-8")
        raise
    (case / "install.log").write_text(output, encoding="utf-8")
    source.rename(case / "source unavailable at runtime")
    for parent in (".agents", ".claude", ".hermes"):
        probe_integrations(project / parent / "skills", project, environment)
    environment["PATH"] = str(case / "no-git-or-network-tools")
    installed = project / ".agents/skills"
    actual = sorted(path.parent.name for path in installed.glob("*/SKILL.md"))
    if actual != source_skills:
        raise AssertionError(f"installed skill mismatch: expected {source_skills!r}, found {actual!r}")
    formatter = {}
    runtime_cwd = case / "unrelated runtime cwd"
    runtime_cwd.mkdir()
    for harness, skills in (("codex", installed), ("claude-code", project / ".claude/skills"), ("hermes-agent", project / ".hermes/skills")):
        formatter[harness] = probe_formatter(
            skills / "poteto-mode/scripts/operator-request.py", runtime_cwd, environment, case / f"formatter-{harness}.json",
        )
    script = installed / "poteto-mode/scripts/subagents.py"
    base = [sys.executable, str(script)]
    briefs = {}
    for alias, identifier in (("poteto-agent", "poteto-agent"), ("Comment Sicko", "comment-sicko")):
        body = (ROOT / "agents" / (identifier + ".md")).read_text(encoding="utf-8").split("---\n", 2)[2]
        brief = run([*base, "brief", alias], project, environment)
        if body.replace("](../skills/", f"]({installed}/") not in brief or str(installed) not in brief or str(source) in brief:
            raise AssertionError(f"incomplete or nonportable briefing for {alias}")
        briefs[identifier] = brief
    for harness, directory, suffix in (("claude-code", ".claude", ".md"), ("codex", ".codex", ".toml")):
        run([*base, "install", "--harness", harness, "--project", str(project)], project, environment)
        check = json.loads(run([*base, "install", "--harness", harness, "--project", str(project)], project, environment))
        if check["payload"] != "ready" or check["native_activation"] != "unverified" or not check["roles"] or any(
            row["native_file"] != "current" or row["action"] != "unchanged" for row in check["roles"]
        ):
            raise AssertionError(f"unexpected payload result: {check}")
        for identifier, brief in briefs.items():
            text = (project / directory / "agents" / (identifier + suffix)).read_text(encoding="utf-8")
            if harness == "codex":
                parsed = tomllib.loads(text)
                if set(parsed) != {"name", "description", "developer_instructions"} or parsed["developer_instructions"] != brief:
                    raise AssertionError(f"incorrect Codex native persona: {identifier}")
            elif brief not in text or f"name: {identifier}\n" not in text:
                raise AssertionError(f"incorrect Claude native persona: {identifier}")
    for directory in (".claude", ".hermes"):
        linked_harness = project / directory / "skills/poteto-mode"
        if not linked_harness.is_dir() or linked_harness.is_symlink() == copy:
            raise AssertionError(f"unexpected {directory} installation mode")
        logical_script = linked_harness / "scripts/subagents.py"
        brief = run([sys.executable, str(logical_script), "brief", "poteto-agent"], project, environment)
        if str(project / directory / "skills/poteto-mode/SKILL.md") not in brief:
            raise AssertionError(f"{directory} briefing lost the logical sibling path")
    return {"mode": case.name, "skills": len(actual), "installed": str(installed),
            "integrations": "matched", "ungated_route": "pstack", "payload": "ready",
            "native_files": "current", "native_activation": "unverified", "formatter": formatter,
            "log": str(case / "install.log")}


def main() -> int:
    run_root = Path(tempfile.mkdtemp(prefix="pstack-install-probe-")).absolute()
    report = {"installer": INSTALLER, "run_root": str(run_root), "cases": []}
    source_skills = sorted(path.parent.name for path in (ROOT / "skills").glob("*/SKILL.md"))
    failed = False
    for copy in (False, True):
        try:
            if not source_skills:
                raise AssertionError("source contains no skills")
            report["cases"].append(probe_case(run_root, copy, source_skills))
        except (OSError, ValueError, AssertionError, RuntimeError, subprocess.TimeoutExpired) as error:
            report["cases"].append({"mode": "copy" if copy else "symlink", "error": str(error)})
            failed = True
    rendered = json.dumps(report, indent=2) + "\n"
    (run_root / "report.json").write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
