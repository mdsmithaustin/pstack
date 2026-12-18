# Manage one checkout

Use the readiness result from step 5. These commands apply to the main checkout and all linked worktrees. Never migrate, repair or remove an upstream installation. Stop on `upstream`, `conflict`, `trial`, `host` or `outer-run`.

1. For `off` or `required`, use `activate` only on request. For `managed`, use the requested operation. `upgrade` creates a separate gate for the installed suite. `rollback` restores the previous gate or removes the registration if there is no previous gate. `deactivate` removes the local registration regardless of version. Each version keeps its own history. A team requirement still blocks publication without a gate.
2. For activation or upgrade with a missing build, explain that preparation downloads and verifies pinned source, runs Go tests and caches a private binary. Use Python 3.12 or later, Git, curl and a compatible local Go toolchain. Only with permission for preparation, run `python3 -IB "<installed skills root>/poteto-mode/scripts/no-mistakes.py" prepare` without readiness flags. Check the exit code and repeat readiness.
3. Preview the requested operation. Replace the placeholder with the operation name.

   ```sh
   python3 -IB "<installed skills root>/poteto-mode/scripts/no-mistakes.py" <operation>
   ```

4. Stop on a nonzero exit or `unchanged`. Show the main checkout, state location, current and target versions, effect and any loss of access to the active review history. Explain that the registration changes the shared local Git remote and keeps private files on disk. Setup leaves the daemon stopped.
5. Only for a preview, use %ask to confirm the displayed change. After approval, repeat the same command with `--accept <digest>` from that preview. Never reuse approval for a changed preview. On failure report the reason and stop. Never bypass a busy gate or stop a service to force a switch.
6. Repeat readiness with the original flags, including `--brief-gated` when applicable. A brief can still require a gate after removal even if the removal command reports `off`. Verify that the resulting status and generation match the operation. Report remaining warnings and any difference. Leave the user's installation, shell environment and tracked policy alone.
