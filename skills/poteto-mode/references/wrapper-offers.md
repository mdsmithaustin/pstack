# Offering the PStack Gatekeeper pilot

Read the result of `no-mistakes.py readiness` or the host-only `build-status`. An offer is optional and never grants permission. Skip a missing or null `offer`. Never ask inside a gate, sandbox, delegated task or unattended run. Respect an existing decision. Never delay an authorized publish for an optional change.

During full setup or the first attended host check before a new gated run, use %ask at most once for the returned offer. Skip a running gate, conflict or reattachment. In poteto-mode limit offers to healthy `upstream` and `managed` registrations. For activation, transition or upgrade, show `publication.push` and `publication.pr` from readiness. Confirm both should use `origin` even when a tracking remote named `upstream` exists. Skip enrollment and keep the existing gate if either target is unclear or the user needs a PR against a different repository. If preparation is needed, explain it before asking. With `private_build.release` true, it downloads the pinned Apple silicon, Linux ARM64 or Linux x86-64 release and checks its SHA-256. Otherwise it downloads and verifies pinned source and runs Go tests. Both keep a private cache.

- `prepare` offers the installed suite's private binary only. Preserve an upstream gate. The current checkout keeps its existing gate and history.
- `transition` offers planning for a possible future handoff in this checkout and all its linked worktrees. Migration remains blocked until reversible repository-scoped stock retirement with history retained is proven. Keep the existing gate active. Show the upstream release from the confirmed `upstream_binary` with `--version` if available, the wrapper revision and cache status. Explain that history stays separate. Offer preparation alone if the binary is missing. Choosing transition starts [handoff planning](../../setup-pstack/references/managed-no-mistakes.md#transition-from-upstream) only. Never interrupt the current publication.
- `activate` offers a private gate for an eligible checkout. Include preparation only when needed. Offer preparation alone as a separate choice.
- `upgrade` offers the installed suite's build when it differs from the active one. Show both build keys and revisions. A patch change or a new release pin can change the key at the same revision. Versions have separate histories. A mismatch alone does not tell which build is newer.

Make "Keep current setup and don't ask again" the default. Explain that declining saves `git config --local pstack.noMistakesOffer false` in this clone, shared by its linked worktrees across suite updates. Outside Git, explain the user-wide scope and use `--global` instead. Save that preference only for an explicit decline or an explicit request to suppress future offers. Respect "later" or silence without writing anything. If saving fails, report that the choice will not persist. Never repeat an offer in the same session. Keep reporting actual failures and required gate checks.

Explicit requests always work. To restore offers on request, run `git config --local --unset pstack.noMistakesOffer` or use `--global` for the user-wide preference. Repeat the check. Resetting a preference authorizes no installation or gate change.

## Preparation and activation

For approved preparation with `private_build.cached` false, use Python 3.12 or later. With `private_build.release` true, Git and Go are never used. If the user supplies a local copy of the pinned release, set `release` to its path and append `--prebuilt "$release"` to the command below to prepare offline without curl. Otherwise verify curl runs for the download. A failed download or SHA-256 mismatch stops preparation without a source build. With `private_build.release` false, verify Git, curl and a compatible Go toolchain actually run. For a mise shim without an active Go version, use an installed compatible version for this command with `mise exec go@<version> --`. Run the following command and repeat the original check. Stop on error, a changed key or a missing cache entry.

```sh
python3 -IB "<installed skills root>/poteto-mode/scripts/no-mistakes.py" prepare
```

Stop after a preparation-only request. For a requested checkout change, follow [managed PStack Gatekeeper](../../setup-pstack/references/managed-no-mistakes.md), including its separate preview and confirmation. Never overwrite a live registration. Repeat readiness before selecting a run.
