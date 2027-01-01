---
disable-model-invocation: true
name: anyharness
description: Set up or check the anyharness models file, which says what model each role's subagents run on in each harness, and check each harness's tool settings. Use for /anyharness or $anyharness.
---

# anyharness setup

Before continuing, read [harness-adapter.md](references/harness-adapter.md) if it is not already in this conversation, then apply it fresh for this invocation.

Other skills do not load this file. Skills that rely on the adapter load `references/harness-adapter.md` in this folder, which defines the `$<name>`, `%<tool>`, include and `@<agent-name>@<role>` syntax. This file is only for setting up and checking the models file that the adapter reads.

`~` is the user's home folder (`%USERPROFILE%` on Windows).

1. **Find the harnesses.** anyharness supports six: Claude Code (`claude`), Codex (`codex`), Grok Build (`grok`), fx (`fx`), Hermes (`hermes`) and pi (`pi`). Run `command -v claude codex grok fx hermes pi` and sort them into installed and not installed. If you already have a trusted absolute Codex path, use it throughout and count Codex as installed even if lookup fails. Trust the installation and its bundled interpreter only on evidence independent of project files and PATH. Limit discovery to these sources. Note which harness you are running in. Apply the steps below only to the installed ones.
2. **Find the models files.** Read `~/.agents/anyharness-models.md` and the project's `.agents/anyharness-models.md`, whichever exist. Ask before reading outside the project if your harness requires it.
3. **Create the user file only when it is missing.** Write `~/.agents/anyharness-models.md` with one section per installed harness, each holding the single line `default: inherit-parent`. Tell the user they can add role lines under any section. Never overwrite a file that exists.
4. **Check each file that exists.** Report every line that fails one of these, and change nothing:
   - A section heading is one of `## claude-code`, `## codex`, `## grok`, `## fx`, `## hermes`, `## pi`. A section for a harness that is not installed is allowed; say that it is unused on this machine.
   - Each arm is `inherit-parent`, `<model>@<effort>`, `<provider>/<model>@<effort>` or, with no effort, `<provider>/<model>`.
   - A named provider can be reached from that section's harness: the harness has it configured (for fx, `fx config list` shows it), or a CLI of that name is installed.
   - Under `## fx`, `## hermes` and `## pi`, an arm without `<provider>/` runs on whatever provider the session started on. Point out each such arm, since the model it names may not exist there.
5. **Place Grok's effort agents.** When `grok` is installed, copy each file in `assets/grok-agents/` in this folder to `~/.grok/agents/`, creating that folder if needed. Skip a file that is already there with the same content. Grok's subagent tool has no effort setting, so the adapter spawns these agent types instead.
6. **Check Hermes.** When `hermes` is installed, [hermes-setup.md](references/hermes-setup.md)
7. **Check each installed harness's tools.** Perform this step only when Claude Code or Codex is installed.
   - Locate a trusted installed Python 3 executable by checking candidate files directly in the configured absolute PATH directories in order. On POSIX look for `python3`. On Windows split PATH at semicolons outside double-quoted entries, remove paired enclosing quotes, and look for `python3.exe` or `python.exe` within each directory. Also check versioned executables such as `python3.14` or `python3.14.exe`, even in directories without the generic names. Treat an unset PATH as empty. Skip empty and relative entries, and exclude directories and executables within the project (the nearest enclosing Git checkout when working from a subdirectory). Check filesystem identity along every path component and intermediate symlink target before executing any candidate. Keep the environment listing private.
   - For Python outside the eligible PATH directories, use its independently established trusted absolute executable path. For an explicit Codex selection established under the trust rule in step 1, append `--codex-launcher "<trusted absolute Codex executable path>"` to every Codex probe command below, using the same path for inspection, approved changes and subsequent checks. If ambient lookup cannot establish trust, the feature statuses can be unknown. An independently trusted explicit launcher can still be selected. The probe restricts PATH and removes `NODE_OPTIONS` in the Codex feature subprocess only. Leave the persistent environment unchanged.
   - Check candidate versions locally with the absolute executable path and `-I --version`. The probe requires Python 3.14 or newer. Skip older candidates and use the first trusted usable one. Substitute the selected executable's absolute path for `<python executable>` in every command below, preserving its path components and using the shell's invocation syntax for quoted executable paths.
   - From the project directory, run `"<python executable>" -I "<installed skills root>/anyharness/scripts/check-tools.py" claude` and `"<python executable>" -I "<installed skills root>/anyharness/scripts/check-tools.py" codex` only for the installed harnesses.
   - Report only the named settings and their on, off or unknown status. Never open, dump or paste settings files, environment listings, raw feature output or parse errors into the conversation, including tool results. If no eligible interpreter is found or the probe cannot run, report the affected settings as unknown.
   - Report each setting that is off with the change that turns it on. Make the change only when the user agrees. For an approved file edit, parse and update the named setting locally without displaying the file or any parse error. Leave malformed files untouched.
   - Claude Code: the task tools are on when `CLAUDE_CODE_ENABLE_TODO_TOOLS` is `1` in the environment or in the `env` block of `~/.claude/settings.json`, or of the project's `.claude/settings.json` or `.claude/settings.local.json`.
   - Codex: the plan tool is on when `config.toml` under `$CODEX_HOME` or `~/.codex/` sets `tools.update_plan.enabled = true`. When `multi_agent_v2` is off, offer to enable it. When both `multi_agent_v2` and `multi_agent` are on, offer to disable `multi_agent`. Only after the user agrees to a feature change, run its corresponding command from the project directory. Report only success or failure, then check again.
     - Enable `multi_agent_v2` with `"<python executable>" -I "<installed skills root>/anyharness/scripts/check-tools.py" codex-enable-multi-agent-v2`.
     - Disable `multi_agent` with `"<python executable>" -I "<installed skills root>/anyharness/scripts/check-tools.py" codex-disable-multi-agent`.
8. **Reply** with the supported harnesses that are installed, the supported harnesses that are not installed, the files found or created, the lines that failed a check or that none did, the Grok agent files you placed, what the Hermes check found, and each harness tool setting as on, off or unknown.
