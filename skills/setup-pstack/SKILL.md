---
name: setup-pstack
description: Set up pstack on this machine. Runs the anyharness setup for the models file and harness tool settings, then registers pstack's agents and checks local code search. Optionally check or prepare Workshop for offline use, or check and manage no-mistakes for this checkout. Use for /setup-pstack or "set up pstack".
disable-model-invocation: true
---

Before continuing, read [harness-adapter.md](../anyharness/references/harness-adapter.md) if it is not already in this conversation, then apply it fresh for this invocation.

# Setup pstack

For a request limited to Workshop or no-mistakes, run only the requested steps below and report their results. Workshop is step 4. No-mistakes uses step 5. Otherwise run full setup.

1. **Check model settings.** During full setup, if `~/.agents/pstack-models.md` or the project's `.agents/pstack-models.md` exists, start [legacy model cleanup](references/legacy-models.md) before creating any defaults.
   Then run $anyharness on every full setup. Finish any pending archive step only after the model checks pass.
2. **Register pstack's agents.** For each of Claude Code and Codex that is installed, run the command below. Failure signal: a nonzero exit, or a role whose `native_file` is not `current`. A `conflict` is an agent file the user edited, so leave it and report it. On Grok, fx, Hermes and pi, supply the persona in the brief.

   ```sh
   python3 "<installed skills root>/poteto-mode/scripts/subagents.py" install --harness <claude-code|codex> --user "$HOME"
   ```

3. **Check code search.** Run the following in this session. Read each JSON result even when the command exits successfully. If a tool is missing or fails, continue with the available tools.

   ```sh
   python3 -IB "<installed skills root>/setup-pstack/scripts/check-search.py"
   ```

   - For missing tools, recommend ripgrep for text and offer ast-grep for syntax, Semgrep for repeated rules and GitNexus for tracing calls across modules. Before offering GitNexus installation or testing, explain its PolyForm Noncommercial 1.0.0 license and the need for separate terms for commercial use.
   - Show the commands, install locations and any failed checks. During full setup, use %ask for the user's choice of installs, repairs and whether to test GitNexus on a temporary example. Offer to skip all changes. Leave existing versions, settings and hooks alone unless the user approves a specific change.
   - Use the user's package manager. For example, `brew install ripgrep`, `npm install -g @ast-grep/cli@0.51.4`, `uv tool install semgrep==1.189.0` or `npm install -g gitnexus@1.6.12`. Run only the approved commands, then repeat the check. Never run GitNexus setup or index the user's repository as part of this skill.
   - When GitNexus is available and the user agrees to test it, add `--prepare-gitnexus` to the check once. It creates a private temporary Git repository with one sample commit, indexes it and returns its directory as `sample`. Read `status` first. Report `graph` for the known caller and `full_text` for keyword search separately, including untested checks. If full-text search fails, offer `gitnexus doctor` to check the extension.
   - During full setup, if a delegate can run commands, spawn @default@routine once to run the check read-only and return the results. Give it the full command above. If the example was prepared, append `--sample "<sample directory>"` with the returned path. Never give it the preparation flag.
   - After the checks, if this invocation created a sample, remove only that temporary directory.

4. **Offer offline Workshop use.** Preparation uses npm and may download locked dependencies to build Lavish and OpenUI. During full setup, if the user has not already chosen, use %ask once to offer skipping this step, checking only or preparing for offline use. For either Workshop option, start with this read-only check.

   ```sh
   node "<installed skills root>/workshop/scripts/workshop.mjs" readiness
   ```

   - A nonzero exit means the check failed. Report the error and skip preparation. The check needs the Workshop skill and Node 22 or later.
   - Report the JSON `status` and `cache` path. `ready` means the local editor and renderer files are present. For `incomplete`, report `missing` and leave the cache intact. Explain that the user can select a fresh absolute `XDG_CACHE_HOME` for preparation, verification and later Workshop sessions. Do not switch directories automatically.
   - For `not-prepared`, report missing npm if `npm` is false. Run the command below only when the user chose preparation, the status is `not-prepared` and npm is available.

   ```sh
   node "<installed skills root>/workshop/scripts/workshop.mjs" prepare
   ```

   A nonzero exit means preparation failed. After success, repeat the check and confirm `ready` for the same path. Report any other result as unverified. This prepares local files only. Hosted models and remote services still need a connection.

5. **Check or manage no-mistakes for this checkout.** During full setup in a Git checkout, if the user has not chosen, use %ask once to offer skipping, checking or setting up a private gate. Skip by default. For a check or a requested change, start with this command in the checkout.

   ```sh
   python3 -IB "<installed skills root>/poteto-mode/scripts/no-mistakes.py" readiness
   ```

   - If the brief requires a gate, add `--brief-gated`. For a requested model preview, add `--harness <current harness> --builder <playbook role>`. Supply the actual session provider and parent model with effort only when needed. Never guess a role or model.
   - On a nonzero exit, report the error and stop this check. Otherwise report `status`, `reason`, `warnings` and anything unchecked. Distinguish missing private build tools from upstream requirements. For a requested preview, report the reviewer, builder and prose choices under `models` or explain `models.issue`. Each role needs one supported provider, model and explicit effort. A linked worktree shares its main checkout's gate.
   - `off` leaves ordinary work alone. Preserve an `upstream` installation. A `trial` is disposable. For `required` or `conflict`, report that gated publication is blocked. For `host` or `outer-run`, leave control with the host or active run.
   - Stop after a check. If the user explicitly requests a change to a private gate, follow [managed no-mistakes](references/managed-no-mistakes.md). Never start a run or publish during setup.

6. **Reply** with what the anyharness setup reported, then each agent file as installed, unchanged or conflict, and say that a harness lists new agents only in a new session. Report search results separately for this session and the delegate. Name anything missing, degraded or untested and which installs or repairs you made.
