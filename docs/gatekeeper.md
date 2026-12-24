# Choose PStack Gatekeeper settings

Use the [isolated package](integration-build.md#build-and-use-the-local-gatekeeper-package) in a disposable clone only.
Set `launcher` to the absolute path of its `bin/pstack-gatekeeper`.
The [installed pilot for real repositories](integration-build.md#manage-a-private-gate) uses a separate policy.
The `config`, `activate` and `draft` operations in this guide require the isolated package.
Keep the existing owner if another gate manages the clone.

## Read the preview

Outside a checkout, run `"$launcher" config explain --help` for the option reference.
A nonzero exit or missing fallback means the reference is unavailable.
Run these checks in the clone. They work offline before activation.

```sh
"$launcher" status
```

Check the returned status, owner and linked worktrees before inspecting settings. On `host` or `outer-run`, stop and return control to the host or active run. On a nonzero exit or `conflict`, stop and consult the [offline recovery guidance](integration-build.md#inspect-and-recover-a-checkout-offline). Otherwise, follow the `help` value from `status` to `config show`.

```sh
"$launcher" config show
"$launcher" config explain ci.rebase_behind
```

Stop on a nonzero exit. Read `holds` before acting. Check each `effective` value, its `source`, and its `scope`.
The `help` map gives the command for each setting. Run it with the same launcher to see the setting's `fallback` and `guidance` alongside its effective value.
An unknown value has a reason in `source`. Restore the missing or invalid inputs before deciding.
The fallback applies when no preference applies. The `proposed` values are suggestions for a fresh setup.

The team file is `.pstack-gatekeeper.yaml` on the cached default branch at `default_commit`.
A feature branch can require a gate but cannot authorize its own settings.
A stale cache can give a different answer than a later run.
Check `local_config` for the path to the private `config.yaml`. A null path means no home is selected.

## Decide what to share

| Setting | Fallback | Effect and recommendation |
| --- | --- | --- |
| `intent.publish_intent` | `false` | Local. Keep false to withhold instructions from PR drafting. True permits sharing subject to the team and run. Review and Test still receive them. |
| `pr.publish_intent` | `true` | Team. Set false to suppress the generated Intent section across clones. True permits it when local and run choices allow. |
| `publish_intent` | `false` | Run result only. Even with both permissions true, Gatekeeper omits task instructions. There is no run opt-in. |
| `pr.appendix` | `"full"` | Team, then local repository override, then local default. Choose `minimal` for a risk line and validation record. Use `collapsed` to fold testing and history where supported, or `full` to show them inline. |
| `test.evidence.store_in_repo` | `false` | Local. Keep false to save storage and keep files off the evidence branch. Publishing logs and files to repository readers on that branch requires a supported GitHub URL for `origin`. True enables this upload. |
| `test.evidence.attach_media` | `false` | Local. Keep false to avoid exposing recordings and screenshots. True uploads supported media to the host during PR rendering, even with branch storage off. |

Check each evidence `destination` and its audience before sharing. This field shows the configured destination even when no upload occurs.
To confirm an upload, check the actual branch or attachments and the PR links.
For branch storage, `source` identifies who set the upload switch. To trace the branch name,
check `test.evidence.branch` in `.pstack-gatekeeper.yaml` at `default_commit` first,
then in the file at `local_config`. The built-in destination is `origin pstack-gatekeeper/evidence`.
Remove a team override through review or a local override in an editable trial home to inherit again.
Recheck the destination with `"$launcher" config explain test.evidence.store_in_repo`.

The two switches control branch storage and media attachments only.
The PR can include inline text even with both uploads off.
For example, a `full` or `collapsed` appendix can show the contents of a local log alongside summaries and links.
Review the rendered appendix, including collapsed sections, before sharing. Omission cannot redact commits or the diff.
Restoring false stops future use of that channel. Previous uploads and Git history remain.

## Decide what runs

| Setting | Fallback | Effect and recommendation |
| --- | --- | --- |
| `protected_paths` | `[]` | Team list of patterns. Protect the policy and GitHub automation to prevent a repair from changing its own rules. An empty list adds no protection. |
| `pr.template` | `""` | Team, then local repository override. Choose one trusted relative path such as `.github/pull_request_template.md` for consistent headings. After all overrides resolve, an empty path uses ordinary formatting. Run `config explain pr.template` to check the effective path and source. A missing file can stop PR creation. |
| `commands.lint` | `""` | Team shell command in the validation worktree. Confirm a project task such as `mise run lint` for consistent checks. Empty leaves lint to the agent. Review runtime cost and check the Lint exit status. |
| `ci.rebase_behind` | `false` | Team, then local. Keep false to avoid automatic rewrites for a clean branch behind its base. True lets the GitHub monitor rebase after two green polls at the same base, validate, and push. Check the new head. Each repair costs an attempt and more CI. |
| `ci.carry_review_on_replay` | `false` | Team, then local. Keep false for fresh review. True can save review cost after a proven unchanged replay. It never triggers a rebase. Check history for a restart at Test. Changed patches or rules requiring fresh review restart at Review. |

For example, if a repair changes a workflow and a source file, a matching rule stops the entire automatic commit.
Inspect the named path and both edits. Resolve the protected edit before retrying.
The index and worktree remain available. Hosting permissions stay unchanged.

## Compare choices before approval

Preview [local activation and team policy separately](integration-build.md#rehearse-activation-and-team-policy-separately).
Both previews include `current_settings` and the per-setting `help` map. Explain the current settings before comparing them with `proposed` in activation or `diff` in a complete team draft.
Activation adds a private remote for all linked worktrees and leaves the service stopped.
Check the state path and both destinations. Push and PR must use the same origin.
Installation alone selects no owner.

Use `draft` only when no team policy exists in the worktree, index, HEAD, or cached default branch.
For an existing policy, submit edits for separate review.

In a fresh disposable clone with a GitHub origin URL and no template, the offline starter team draft looks like this.

```yaml
pr:
  publish_intent: false
  appendix: minimal
protected_paths:
  - .pstack-gatekeeper.yaml
  - .github/workflows/**
  - .github/rulesets/**
```

The omitted CI keys inherit local preferences independently. For example, a local `ci.rebase_behind` of true stays on.
Compare another draft without applying it.

```sh
"$launcher" draft --appendix collapsed --no-rebase-behind
```

Stop on a nonzero exit. Check the diff for `collapsed` and an explicit false.
If several templates qualify, select one with `--template PATH` or use `--no-template` to omit the team key.
A local repository override can still select a template. Check the effective path and source with `config explain pr.template`.
Check the trusted file and rendered headings. Discovery never runs a lint candidate.
Include a suggested task only after checking its source and confirming the exact command with `--lint`.
A one-time `--import-policy` can carry over earlier choices. Review each one and resolve conflicting requirements before publication.

## Undo a choice

- Before approval, leave out `--accept`. No preview changes registration or writes policy.
- After accepting a draft, run `git status --short -- .pstack-gatekeeper.yaml` from the clone root.
  Expect `?? .pstack-gatekeeper.yaml`. Compare the file byte for byte with the approved preview’s
  decoded `diff` additions, stripping the three header lines and one leading `+` per remaining line.
  Keep the final newline. The approval digest covers the whole preview. If the untracked file matches,
  move it to an unused private location outside the clone before retrying. If it differs or you cannot
  verify it, keep it in place and review the edits separately.
- For a local change, restore the prior value only in an [editable trial home](integration-build.md#inspect-and-recover-a-checkout-offline). Managed `config.yaml` is read-only.
- For a team change, propose a reviewed edit or revert on the default branch. Removing a key can restore inheritance. Check `config show` again after the cache updates.
- To stop local use, preview `deactivate` when idle. Keep private history for recovery. Team requirements still apply. Never remove a remote to switch owners.
