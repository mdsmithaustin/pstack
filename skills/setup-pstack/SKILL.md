---
name: setup-pstack
description: Set up pstack on this machine. Runs the anyharness setup for the models file and harness tool settings, then registers pstack's agents. Use for /setup-pstack or "set up pstack".
disable-model-invocation: true
---

Before continuing, read [harness-adapter.md](../anyharness/references/harness-adapter.md) if it is not already in this conversation, then apply it fresh for this invocation.

# Setup pstack

1. Run $anyharness.
2. **Register pstack's agents.** For each of Claude Code and Codex that is installed, run the command below. Failure signal: a nonzero exit, or a role whose `native_file` is not `current`. A `conflict` is an agent file the user edited, so leave it and report it. Grok, fx, Hermes and pi take no agent files. There the lead opens each spawn with the agent's brief.

   ```sh
   python3 "<installed skills root>/poteto-mode/scripts/subagents.py" install --harness <claude-code|codex> --user "$HOME"
   ```

3. **Reply** with what the anyharness setup reported, then each agent file as installed, unchanged or conflict, and say that a harness lists new agents only in a new session.
