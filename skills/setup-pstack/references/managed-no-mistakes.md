# Manage one checkout

Use the readiness result from step 5. These commands apply to the main checkout and all linked worktrees. Stop on `conflict`, `trial`, `host` or `outer-run`. For `upstream`, keep the existing gate. An explicit transition request authorizes [handoff planning](#transition-from-upstream) only. Never run a managed switch against an upstream registration.

## Confirm the destination

For activation, transition and upgrade, show the repository for both pushes and PRs before preparing a build. Check `publication.push` and `publication.pr` against the user's intent. The managed gate targets `origin` for both. A remote named `upstream` can track another project. The status `upstream` means the upstream gate owns publication. The remote name does not select an owner.

If the user pushes to a fork and opens PRs against its parent, stop. Keep their existing publishing workflow. Never infer the PR base from a remote name, a forge CLI default or the mere presence of a fork. Never change remotes to force eligibility.

## Managed operations

1. For `off` or `required`, use `activate` only on request. For `managed`, use the requested operation. `upgrade` creates a separate gate for the installed suite. `rollback` restores the previous gate or removes the registration if there is no previous gate. `deactivate` removes the local registration regardless of version. Each version keeps its own history. A team requirement still blocks publication without a gate.
2. For activation or upgrade with a missing build, explain that preparation caches a private binary. With `private_build.release` true, it downloads the pinned Apple silicon, Linux ARM64 or Linux x86-64 release and checks its SHA-256 without Go. Otherwise it downloads and verifies pinned source and runs Go tests, which needs Python 3.12 or later, Git, curl and a compatible local Go toolchain. Only with permission for preparation, follow [wrapper offers](../../poteto-mode/references/wrapper-offers.md#preparation-and-activation) for the command, without readiness flags. Check the exit code and repeat readiness.
3. Preview the requested operation. Replace the placeholder with the operation name.

   ```sh
   python3 -IB "<installed skills root>/poteto-mode/scripts/no-mistakes.py" <operation>
   ```

4. Stop on a nonzero exit or `unchanged`. Show the main checkout, state location, current and target versions, effect and any loss of access to the active review history. For activation or upgrade, show both preview destinations again and the default branch. Stop if they differ from the confirmed route. Explain that the registration changes the shared local Git remote and keeps private files on disk. Setup leaves the daemon stopped.
5. Only for a preview, use %ask to confirm the displayed change. After approval, repeat the same command with `--accept <digest>` from that preview. Never reuse approval for a changed preview. On failure report the reason and stop. Never bypass a busy gate or stop a service to force a switch.
6. Repeat readiness with the original flags, including `--brief-gated` when applicable. A brief can still require a gate after removal even if the removal command reports `off`. Verify that the resulting status and generation match the operation. Report remaining warnings and any difference. Leave the user's installation, shell environment and tracked policy alone.

## Transition from upstream

A transition would apply to the same checkout and all linked worktrees. The existing gate remains active throughout planning. Migration is blocked until the upstream gate supports a proven reversible retirement of one repository that preserves its history and excludes the inactive gate's authority. A request to prepare the binary alone ends after the cache check.

Use these checks to plan a possible future transition. Do not retire the upstream registration or activate the managed gate as part of this handoff.

1. Identify any required team policy changes separately. A PR to the default branch can change tracked `.no-mistakes.yaml` settings. It cannot register a local binary, select the local remote or migrate history. Never commit a private path. A policy change requires its own publishing task through the existing gate.
2. Confirm a standard main checkout, a committed branch, the cached origin default, and a single credential-free origin with matching fetch and push destinations. Follow [Confirm the destination](#confirm-the-destination). Check the existing gate’s actual push and PR targets. Stop on split routing, a missing CLI or uncertain ownership. Offer preparation and verification of the pinned binary separately if eligible and requested.
3. Review all branches and linked worktrees with the operator. Identify outstanding runs, pushes, monitors and unpublished work that would need to be resolved through upstream. Identify the maintenance window, verified backup and restoration plan needed for a future transition. Report any uncertainty as an unmet prerequisite. A quiet current branch alone is insufficient.
4. Explain the retirement blocker. Upstream eject can delete the bare repository, worktrees and database record. Setup never runs eject, edits the remote by hand or stops a daemon. Operator approval to remove a remote or registration does not prove reversible retirement. Keep publishing through the existing upstream gate.
5. Report the eligibility checks, missing prerequisites and current ownership. Stop after planning. Follow a future reviewed transition procedure only when both engines' repository-scoped exclusion and history retention are verified.
