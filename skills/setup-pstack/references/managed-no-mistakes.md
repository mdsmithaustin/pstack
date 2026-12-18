# Manage one checkout

Use the readiness result from step 5. These commands apply to the main checkout and all linked worktrees. Stop on `conflict`, `trial`, `host` or `outer-run`. For `upstream`, keep the existing gate unless the user explicitly chooses [transition](#transition-from-upstream). Never run a managed switch against an upstream registration.

## Confirm the destination

For activation, transition and upgrade, show the repository for both pushes and PRs before preparing a build. Check `publication.push` and `publication.pr` against the user's intent. The managed gate targets `origin` for both. A remote named `upstream` can track another project. The status `upstream` means the original no-mistakes installation owns the gate. These are independent.

If the user pushes to a fork and opens PRs against its parent, stop. Keep their existing publishing workflow. Never infer the PR base from a remote name, a forge CLI default or the mere presence of a fork. Never change remotes to force eligibility.

## Managed operations

1. For `off` or `required`, use `activate` only on request. For `managed`, use the requested operation. `upgrade` creates a separate gate for the installed suite. `rollback` restores the previous gate or removes the registration if there is no previous gate. `deactivate` removes the local registration regardless of version. Each version keeps its own history. A team requirement still blocks publication without a gate.
2. For activation or upgrade with a missing build, explain that preparation downloads and verifies pinned source, runs Go tests and caches a private binary. Use Python 3.12 or later, Git, curl and a compatible local Go toolchain. Only with permission for preparation, run `python3 -IB "<installed skills root>/poteto-mode/scripts/no-mistakes.py" prepare` without readiness flags. Check the exit code and repeat readiness.
3. Preview the requested operation. Replace the placeholder with the operation name.

   ```sh
   python3 -IB "<installed skills root>/poteto-mode/scripts/no-mistakes.py" <operation>
   ```

4. Stop on a nonzero exit or `unchanged`. Show the main checkout, state location, current and target versions, effect and any loss of access to the active review history. For activation or upgrade, show both preview destinations again and the default branch. Stop if they differ from the confirmed route. Explain that the registration changes the shared local Git remote and keeps private files on disk. Setup leaves the daemon stopped.
5. Only for a preview, use %ask to confirm the displayed change. After approval, repeat the same command with `--accept <digest>` from that preview. Never reuse approval for a changed preview. On failure report the reason and stop. Never bypass a busy gate or stop a service to force a switch.
6. Repeat readiness with the original flags, including `--brief-gated` when applicable. A brief can still require a gate after removal even if the removal command reports `off`. Verify that the resulting status and generation match the operation. Report remaining warnings and any difference. Leave the user's installation, shell environment and tracked policy alone.

## Transition from upstream

The goal is a permanent change in the same checkout. All linked worktrees share the local gate remote. No new clone or worktree is needed. Keep using the existing gate until handoff. A request to prepare the binary alone ends after the cache check.

1. Identify any required team policy change separately. A PR to the default branch can change tracked `.no-mistakes.yaml` settings. It cannot register a local binary, select the local remote or migrate history. Never commit a private path. If shared settings need changing, describe the proposed diff and use the existing gate in a separately authorized publishing task. Wait for merge before continuing. Skip the PR when policy already fits.
2. Before preparing a build for transition or retiring anything, confirm a standard main checkout, a committed branch, the cached origin default, and a single credential-free origin with matching fetch and push destinations. Follow [Confirm the destination](#confirm-the-destination). Check the existing gate’s actual push and PR targets before retiring it. Stop on split routing, a missing CLI or uncertain ownership. Once eligible, prepare and verify the pinned binary with permission before proceeding.
3. Review all branches and linked worktrees with the operator. Finish or recover outstanding runs, pushes, monitors and unpublished work through upstream. Confirm a maintenance window, a verified backup of upstream history and a restoration plan. Stop if any check is uncertain. A quiet current branch alone is insufficient.
4. Explain that upstream retirement is a separate administrative decision. Upstream eject can delete the bare repository, worktrees and database record. Setup never runs eject, edits the remote by hand or stops a daemon. Wait for the operator to retire the registration through their approved procedure. Keep publication blocked during the handoff.
5. Repeat readiness in the original checkout with the original flags. Only for `off` or `required`, proceed with [managed operations](#managed-operations) for `activate`, including preview and separate confirmation. Verify `managed` and the expected build and generation in the main checkout and linked worktrees before resuming. If activation fails, keep publication blocked and use the agreed recovery plan. Managed rollback cannot restore an upstream database.
