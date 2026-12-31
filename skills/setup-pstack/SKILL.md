---
name: setup-pstack
description: Set up pstack on this machine. Runs the anyharness setup for the models file and harness tool settings, then registers pstack's agents and checks local code search. Optionally check or prepare Workshop for offline use, prepare PStack Gatekeeper or manage a checkout’s gate. Use for /setup-pstack or "set up pstack".
disable-model-invocation: true
---

Before continuing, read [harness-adapter.md](../anyharness/references/harness-adapter.md) if it is not already in this conversation, then apply it fresh for this invocation.

# Setup pstack

For a request limited to Workshop or a gate, run only the requested steps below and report their results. Workshop is step 4. PStack Gatekeeper uses step 5. Otherwise run full setup. Check against the installed suite. To get newer recommendations, update the skills first and rerun setup. Never update skills or tools silently.

During full setup, check `command -v mise` and `mise --version`. If available, inspect `mise config ls`, `mise ls` and `mise which <command>` alongside the active path. Respect project pins. A shim can exist without a working tool. Confirm the CLI launches before calling it installed. If a harness like pi needs repair, offer its existing manager and version first. For pi on mise, offer `mise use --global --pin npm:@earendil-works/pi-coding-agent@<version>` with a verified version. Ask before changing user settings.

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

   - For missing tools, recommend ripgrep for text and offer ast-grep for syntax and Semgrep for repeated rules.
   - On reruns, compare the active versions with the pins below. Use the owning manager's metadata or a version check. Report unknown versions, broken shims and project overrides separately. Offer updates for older pins through the existing manager. Keep working newer versions. Never run a blanket upgrade.
   - Show the current and proposed versions, commands, install locations and any failed checks. Use %ask for specific installs, repairs and updates. Offer to skip all changes. Preserve unrelated settings and hooks.
   - When mise is available, offer `mise use --global --pin <tool>@<version>` for missing or mise-managed tools. Use `npm:@ast-grep/cli` or `pypi:semgrep` with the corresponding version below. For `ripgrep`, resolve a version first. Explain the global scope and check the effective command again in this project.
   - Use the user's package manager. For example, `brew install ripgrep`, `npm install -g @ast-grep/cli@0.51.4` or `uv tool install semgrep==1.189.0`. Run only the approved commands, then repeat the check.
   - During full setup, if a delegate can run commands, spawn @default@routine once to run the check read-only and return the results. Give it the full command above.

4. **Check offline Workshop use.** Start with this read-only check. Respect a request to skip. A new suite can select a new cache. Keep older caches intact.

   ```sh
   node "<installed skills root>/workshop/scripts/workshop.mjs" readiness
   ```

   - A nonzero exit means the check failed. Report the error and skip preparation. The check needs the Workshop skill and Node 24.11.0 or later.
   - Report the JSON `status` and `cache` path. `ready` means the local editor and renderer files are present. For `incomplete`, report `missing` and leave the cache intact. Explain that the user can select a fresh absolute `XDG_CACHE_HOME` for preparation, verification and later Workshop sessions. Do not switch directories automatically.
   - If the user supplies a local release archive, use native Node 26.13.1 on Apple silicon, Linux x64 or Linux ARM64. Set `archive` to the supplied path. Run `node "<installed skills root>/workshop/scripts/workshop.mjs" prepare --prebuilt "$archive"` offline. On success, confirm `ready` at the printed path. On failure, report the error and stop Workshop preparation.
   - For `not-prepared` with a `prebuilt-` cache, explain that preparation downloads and verifies the pinned release for this platform from PStack Builds on GitHub. It needs neither npm nor mise. Never switch to a source build.
   - For other `not-prepared` caches, report missing tooling and skip preparation if both `npm` and `mise` are false. Otherwise explain that preparation downloads the pinned PStack Builds source archive, verifies its SHA-256 and extracts Workshop with tar. The build may download locked dependencies. It uses npm through mise when present on PATH and direct npm otherwise. Report a failed mise invocation without switching installers.
   - During full setup, use %ask once to offer preparation or skipping if undecided. Run the command below only for a missing cache when the user chose preparation and the required tools are available.

   ```sh
   node "<installed skills root>/workshop/scripts/workshop.mjs" prepare
   ```

   A nonzero exit means preparation failed. After success, repeat the check and confirm `ready` for the same path. Report any other result as unverified. This prepares local files only. Hosted models and remote services still need a connection.

5. **Check the PStack Gatekeeper pilot and any checkout registration.** Respect a request to skip. In a Git working tree, run the command below. Outside Git, replace `readiness` with `build-status` to check only the host cache. Never fall back to a host check after a checkout error.

   ```sh
   python3 -IB "<installed skills root>/poteto-mode/scripts/no-mistakes.py" readiness
   ```

   - If a dependency is missing, stop and explain how to restore the matching Poteto Mode and Anyharness skills. Preserve local edits. Never substitute another gate.
   - Only for an explicit disposable trial, append `--launcher "/absolute/package/bin/pstack-gatekeeper"` to readiness. Use the trusted path the user supplied. On a nonzero exit, stop and report the error. On `host`, `outer-run`, or missing `launcher`, report the reason and stop. Report the owner, worktrees, and any hold. For `config show` and `config explain KEY`, use only the verified `launcher` returned by readiness. Stop before pilot setup, offers, or enrollment.
   - For `route: hold`, report the reason and stop even if the pilot is `off`.
   - Report the pinned `private_build.revision`, build `key` and `cached` when present. A cached binary is ready for use but says nothing about activation. For `managed`, compare the verified active `build` with the key. For `upstream`, confirm `upstream_binary` matches the trusted upstream installation before running that absolute path with `--version`. A CLI release cannot identify the gate or the private patch.
   - For a managed gate or proposed transition, show `publication.push` and `publication.pr` from readiness. Both must match the intended `origin`. Additional remotes such as `upstream` can track other projects. Stop before preparing a gate or retiring an existing one if the destinations are missing, ambiguous or different from the user's intent. A host-only cache request still works.
   - For checkout checks only, if the brief requires a gate, add `--brief-gated`. For a requested model preview, add `--harness <current harness> --builder <playbook role>`. Supply the actual session provider and parent model with effort only when needed. Never guess a role or model.
   - On a nonzero exit, report the error and stop this check. Otherwise report `status`, `reason`, `warnings` and anything unchecked. Distinguish missing private build tools from upstream requirements. For a requested preview, report the reviewer, builder and prose choices under `models` or explain `models.issue`. Each role needs one supported provider, model and explicit effort. A linked worktree shares its main checkout's gate.
   - `off` leaves ordinary work alone. Keep `upstream` active during handoff planning. For an explicit request to switch gates in either direction, follow [Switch gates](references/managed-no-mistakes.md#switch-gates) and stop after reporting the result. A `trial` is disposable. For `required` or `conflict`, report that gated publication is blocked. For `host` or `outer-run`, stop and leave control with the host or active run.
   - Stop for check-only requests. For full setup, follow [wrapper offers](../poteto-mode/references/wrapper-offers.md) using the returned `offer`. Honor explicit preparation or configuration requests even when offers are muted. For checkout changes follow [managed PStack Gatekeeper](references/managed-no-mistakes.md). Never start a run or publish during setup.

6. **Reply** with what the anyharness setup reported, then each agent file as installed, unchanged or conflict, and say that a harness lists new agents only in a new session. Report search results separately for this session and the delegate. Name anything missing, degraded or untested and which installs or repairs you made.
