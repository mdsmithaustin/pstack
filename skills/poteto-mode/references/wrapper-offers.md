# Offering the wrapped no-mistakes build

Read the result of `no-mistakes.py readiness` or the host-only `build-status`. An offer is optional and never grants permission. Skip a missing or null `offer`. Never ask inside a gate, sandbox, delegated task or unattended run. Respect an existing decision. Never delay an authorized publish for an optional change.

During full setup or the first attended host check before a new gated run, use %ask at most once for the returned offer. Skip a running gate, conflict or reattachment. In poteto-mode limit offers to healthy `upstream` and `managed` registrations. If preparation is needed, explain the download, verification, Go tests and private cache before asking.

- `prepare` offers the installed suite's private binary only. Preserve an upstream gate. The current checkout keeps its existing gate and history.
- `separate-worktree` offers wrapped setup in another worktree while preserving the existing upstream gate. Show the trusted upstream CLI release from `no-mistakes --version` if available, the wrapper revision and cache status. Explain the isolation requirement below before asking. Include a preparation-only choice if the binary is missing.
- `activate` offers a private gate for an eligible checkout. Include preparation only when needed. Offer preparation alone as a separate choice.
- `upgrade` offers the installed suite's build when it differs from the active one. Show both build keys and revisions. A patch change can change the key at the same revision. Versions have separate histories. A mismatch alone does not tell which build is newer.

Make "Keep current setup and don't ask again" the default. Explain that declining saves `git config --local pstack.noMistakesOffer false` in this clone, shared by its linked worktrees across suite updates. Outside Git, explain the user-wide scope and use `--global` instead. Save that preference only for an explicit decline or an agreed one-time offer after successful setup elsewhere. Respect "later" or silence without writing anything. If saving fails, report that the choice will not persist. Never repeat an offer in the same session. Keep reporting actual failures and required gate checks.

Explicit requests always work. To restore offers on request, run `git config --local --unset pstack.noMistakesOffer` or use `--global` for the user-wide preference. Repeat the check. Resetting a preference authorizes no installation or gate change.

## A worktree alongside an upstream gate

Compare `git rev-parse --path-format=absolute --git-common-dir` in both worktrees. Resolve both paths. If they match, only preview the model choices with `readiness --harness <harness> --builder <role>`. The wrapper registers against the main checkout and verifies its shared Git config. A new branch, a linked worktree or an override in `config.worktree` cannot isolate that registration. Never change that remote or eject upstream.

For activation, prefer a worktree of an existing independent clone of the same origin on a different branch. If none exists, explain why a separate clone is needed and get approval for its source, path and new branch before creating it. Never run two gates against the same branch. Run readiness in the target. For `off` or `required`, preview activation there only. For `managed`, report its current build. Stop on any other status. Confirm the original checkout still reports the same upstream gate afterward.

## Preparation and activation

For approved preparation with `private_build.cached` false, verify Python 3.12 or later, Git, curl and a compatible Go toolchain actually run. For a mise shim without an active Go version, use an installed compatible version for this command with `mise exec go@<version> --`. Run the following command and repeat the original check. Stop on error, a changed key or a missing cache entry.

```sh
python3 -IB "<installed skills root>/poteto-mode/scripts/no-mistakes.py" prepare
```

Stop after a preparation-only request. For a requested checkout change, follow [managed no-mistakes](../../setup-pstack/references/managed-no-mistakes.md), including its separate preview and confirmation. Never replace upstream. Repeat readiness before selecting a run.
