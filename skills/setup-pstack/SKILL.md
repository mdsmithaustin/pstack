---
name: setup-pstack
description: Set up pstack on this machine. Runs the anyharness setup for the models file and harness tool settings, then registers pstack's agents and checks local code search. Use for /setup-pstack or "set up pstack".
disable-model-invocation: true
---

Before continuing, read [harness-adapter.md](../anyharness/references/harness-adapter.md) if it is not already in this conversation, then apply it fresh for this invocation.

# Setup pstack

1. Run $anyharness.
2. **Register pstack's agents.** For each of Claude Code and Codex that is installed, run the command below. Failure signal: a nonzero exit, or a role whose `native_file` is not `current`. A `conflict` is an agent file the user edited, so leave it and report it. Grok, fx, Hermes and pi take no agent files. There the lead opens each spawn with the agent's brief.

   ```sh
   python3 "<installed skills root>/poteto-mode/scripts/subagents.py" install --harness <claude-code|codex> --user "$HOME"
   ```

3. **Check code search.** Run the following in this session. Read each JSON result even when the command exits successfully. If a tool is missing or fails, continue with the available tools.

   ```sh
   python3 -IB "<installed skills root>/setup-pstack/scripts/check-search.py"
   ```

   - For missing tools, recommend ripgrep for text and offer ast-grep for syntax, Semgrep for repeated rules and GitNexus for tracing calls across modules. Before offering GitNexus installation or testing, explain its PolyForm Noncommercial 1.0.0 license and the need for separate terms for commercial use.
   - Show the commands, install locations and any failed checks. Use %ask for the user's choice of installs, repairs and whether to test GitNexus on a temporary example. Offer to skip all changes. Leave existing versions, settings and hooks alone unless the user approves a specific change.
   - Use the user's package manager. For example, `brew install ripgrep`, `npm install -g @ast-grep/cli@0.51.4`, `uv tool install semgrep==1.189.0` or `npm install -g gitnexus@1.6.12`. Run only the approved commands, then repeat the check. Never run GitNexus setup or index the user's repository as part of this skill.
   - When GitNexus is available and the user agrees to test it, add `--prepare-gitnexus` to the check once. It creates a private temporary Git repository with one sample commit, indexes it and returns its directory as `sample`. Read `status` first. Report `graph` for the known caller and `full_text` for keyword search separately, including untested checks. If full-text search fails, offer `gitnexus doctor` to check the extension.
   - When a delegate can run commands, spawn @default@routine once to run the check read-only and return the results. Give it the full command above. If the example was prepared, append `--sample "<sample directory>"` with the returned path. Never give it the preparation flag.
   - After the checks, if this invocation created a sample, remove only that temporary directory.

4. **Reply** with what the anyharness setup reported, then each agent file as installed, unchanged or conflict, and say that a harness lists new agents only in a new session. Report search results separately for this session and the delegate. Name anything missing, degraded or untested and which installs or repairs you made.
