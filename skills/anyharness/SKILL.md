---
disable-model-invocation: true
name: anyharness
description: Set up or check the anyharness models file, which says what model each role's subagents run on in each harness. Use for /anyharness or $anyharness.
---

# anyharness setup

Before continuing, read [harness-adapter.md](references/harness-adapter.md) if it is not already in this conversation, then apply it fresh for this invocation.

Other skills do not load this file. They load `references/harness-adapter.md` in this folder, which defines the `$<name>`, include and `@<agent-name>@<role>` syntax. This file is only for setting up and checking the models file that the adapter reads.

1. **Find the harnesses.** anyharness supports six: Claude Code (`claude`), Codex (`codex`), Grok Build (`grok`), fx (`fx`), Hermes (`hermes`) and pi (`pi`). Run `command -v claude codex grok fx hermes pi` and sort them into installed and not installed. Note which one you are running in. Apply the steps below only to the installed ones.
2. **Find the models files.** Read `~/.agents/anyharness-models.md` and the project's `.agents/anyharness-models.md`, whichever exist. Ask before reading outside the project if your harness requires it.
3. **Create the user file only when it is missing.** Write `~/.agents/anyharness-models.md` with one section per installed harness, each holding the single line `default: inherit-parent`. Tell the user they can add role lines under any section. Never overwrite a file that exists.
4. **Check each file that exists.** Report every line that fails one of these, and change nothing:
   - A section heading is one of `## claude-code`, `## codex`, `## grok`, `## fx`, `## hermes`, `## pi`. A section for a harness that is not installed is allowed; say that it is unused on this machine.
   - Each arm is `inherit-parent`, `<model>@<effort>`, `<provider>/<model>@<effort>` or, with no effort, `<provider>/<model>`.
   - A named provider can be reached from that section's harness: the harness has it configured (for fx, `fx config list` shows it), or a CLI of that name is installed.
   - Under `## fx`, `## hermes` and `## pi`, an arm without `<provider>/` runs on whatever provider the session started on. Point out each such arm, since the model it names may not exist there.
5. **Place Grok's effort agents.** When `grok` is installed, copy each file in `assets/grok-agents/` in this folder to `~/.grok/agents/`, creating that folder if needed. Skip a file that is already there with the same content. Grok's subagent tool has no effort setting, so the adapter spawns these agent types instead.
6. **Check Hermes.** When `hermes` is installed, [hermes-setup.md](references/hermes-setup.md)
7. **Reply** with the supported harnesses that are installed, the supported harnesses that are not installed, the files found or created, the lines that failed a check or that none did, the Grok agent files you placed, and what the Hermes check found.
