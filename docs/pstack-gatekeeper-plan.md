# Choosing PStack Gatekeeper settings

**Operator help draft for [G6 in the Builds plan](pstack-builds-plan.md#g6-publish-operator-help-before-exposing-the-choices).** These are the proposed choices and examples for the new package. The [current setup guide](integration-build.md#manage-a-private-gate) describes what you can use today. The [isolated trial package](integration-build.md#inspect-and-recover-a-checkout-offline) supports `.pstack-gatekeeper.yaml` and offline policy inspection. The installed pilot still uses `.no-mistakes.yaml` and does not offer these inspection commands.

## What happens when you turn it on

You choose whether PStack Gatekeeper can manage publishing for this clone. The choice applies to every linked worktree. Other clones have their own registration. Check which repository will receive pushes and pull requests. Both must be the same `origin`. If you push to a fork and open pull requests against its parent, keep your current workflow.

Activation adds the local `pstack-gatekeeper` remote. It points to a private Git repository on your machine. The preview shows the location of your settings, run history and review data. The service starts on demand. Activation leaves tracked files, `origin` and hosting rules unchanged. It does not prevent a direct push to the hosting service.

**Drafting team policy is optional.** You can inspect a suggested diff, decline it and keep the local gate. Writing the file, opening a PR and merging it are separate decisions. Once the team adopts `.pstack-gatekeeper.yaml`, PStack requires a gate even in clones that have no registration. A teammate who has no gate must set one up before PStack will publish.

## How to read the preview

Look at the effective value first. The recommendation tells you what PStack suggests for a fresh setup. The source tells you why this checkout behaves differently. A draft has no effect until accepted at the appropriate scope.

For example, a team might want its reviewers to see more detail than the starter policy provides.

| Setting | Recommended | Effective for this run | Source |
| --- | --- | --- | --- |
| PR appendix | Minimal | Collapsed | Team policy on the default branch |
| Automatic rebase | Off | On | Existing local preference, no team override |
| Publish task instructions | Off | Off | Local omission, even if the team allows publication |

An offline preview uses cached information. If the default branch is unknown, the preview must say so. At run time the gate checks the trusted default branch again. A feature branch cannot make its own new lint command or template trusted. If the source changes, check the revised preview before you approve it.

The isolated trial launcher offers `pstack-gatekeeper config show` for effective settings and `pstack-gatekeeper config explain <key>` for one choice. Both work offline before activation. For example, `pstack-gatekeeper config explain ci.rebase_behind` tells you whether your branch can be rewritten, where that decision came from and how to change it. A nonzero exit, missing source or attempted write fails this help check. An unknown value must include the reason.

## A starter policy for GitHub

This proposed file keeps task instructions out of the PR, includes a short validation summary and pauses automatic commits that touch sensitive settings.

```yaml
pr:
  publish_intent: false
  appendix: minimal
protected_paths:
  - .pstack-gatekeeper.yaml
  - .github/workflows/**
  - .github/rulesets/**
```

The two CI settings start off on a fresh installation. This example omits them so existing local preferences can apply. To require a setting to be off for everyone, set it to `false` in the team file. Local evidence settings belong in the private configuration shown in the preview.

## What reviewers can see

### Task instructions

**Keep publication off.** The local setting is `intent.publish_intent`. The team setting is `pr.publish_intent`. Either can prohibit publication. PStack also omits the instructions for the run. Setting one value to `true` cannot override another restriction.

Task instructions can contain private context that reviewers do not need. Review and test agents still receive them. With local omission, the PR writer works from the diff and commits. Check the visible PR body and commit messages before sharing sensitive work. This setting does not redact those sources.

### PR appendix

**Suggest `pr.appendix: minimal` for a new team policy.** The appendix is the part the gate adds below the author's description. The appendix changes how much reviewers see. All modes retain the gate's record of which revision it checked.

| Value | Example of what a reviewer sees | When to choose it |
| --- | --- | --- |
| `minimal` | A risk line such as "Low risk. Only the help text changed." The gate also includes its signature and validation record. | Keep the PR short when the team already records test details elsewhere. |
| `collapsed` | A closed Validation section that opens to show risk, testing and run history. | Keep evidence close to the change without expanding it by default. Some hosts display the full section instead. |
| `full` | Risk, testing and run history displayed in the body. | Make validation visible immediately. This is the fallback when no preference applies. |

The trusted team value takes precedence over a local repository preference, then the local default. Check the rendered preview. Provider size limits can shorten the details. Choosing minimal leaves evidence uploads under their own controls.

### Test files and media

**Keep both local options off.** Screenshots, recordings and logs may contain real customer data. Review the files and who can access the destination before you enable either option.

| Local setting | What turning it on does | How to check |
| --- | --- | --- |
| `test.evidence.store_in_repo` | Publishes test files on a separate evidence branch where supported. The proposed branch is `pstack-gatekeeper/evidence`. People with repository access can read them. | Inspect the destination branch and the links in the PR. |
| `test.evidence.attach_media` | Uploads supported media to the hosting service when the PR is rendered. This can happen even with branch storage off. | Check the upload destination and rendered attachments. |

With both off, the gate still collects local evidence. Test summaries, inline text and separately configured links can still appear in the PR. Turning a setting off stops future use of that channel. It does not remove previous uploads or Git history.

## What runs or pauses

### Protected paths

**Include the policy itself and, on GitHub, the workflow and ruleset directories.** The `protected_paths` list identifies files that need human attention before an automatic commit. Protecting these files helps prevent an automated repair from changing the rules that evaluate it.

For example, a repair edits a source file and a workflow. The gate pauses the entire automatic commit and names the matching path. Inspect both edits, resolve the protected change and retry the paused step when allowed. The edits stay available for inspection. This setting leaves ordinary human edits and hosting permissions unchanged.

### PR template

**Choose a single valid team template when available.** Set `pr.template` to its repository-relative path, for example `.github/pull_request_template.md`. The gate uses the trusted default-branch copy. This keeps required headings and team questions consistent. On later updates, an intact managed appendix lets the gate refresh evidence while keeping human edits.

If several templates qualify, inspect them before selecting one. If none qualify, omit the path and use the ordinary PR format. A configured path that points to a missing or invalid file can stop PR creation. Check the preview after fixing the path or removing the setting.

### Lint command

**Confirm the project's existing check.** The gate runs `commands.lint` through a shell in the validation worktree. Check the command and its source before accepting it. For example, choose `mise run lint` only if that repository defines and uses it. Discovery must never execute a candidate command.

A project task gives contributors and the gate consistent checks. Without a configured command the agent can still look for lint issues and make safe fixes. Inspect the Lint step for the command, exit status and findings. Correct a stale command in team policy. The repository's required CI checks still apply.

## When the base branch moves

### Automatic rebase

**Leave `ci.rebase_behind` off unless you want automatic branch updates.** On GitHub a green PR can still be blocked because the base requires an up-to-date branch. With this setting off, the gate waits for you to arrange the update.

With it on, the monitor waits for green checks and a stable base across two polls. It then rebases, validates and pushes the rewritten branch. Each attempt uses a CI repair attempt and can incur more model and CI costs. Check the new commit and run history. This option covers a clean branch that is behind. Merge conflicts follow their own repair rules.

### Reusing a review

**Leave `ci.carry_review_on_replay` off for a fresh review after a rebase.** Turn it on separately if repeated reviews of identical patches are costly. This choice cannot trigger a rebase by itself.

If the gate proves that every reviewed commit replayed unchanged, validation can resume at Test. Tests and later checks still run. Conflicts, changes to a patch, extra fixes or rules that require a fresh review send the run back to Review. Inspect the first repeated step in the run history. Switching products never transfers review approval.

## How to change your mind

- **Before approval**, decline or revise the proposal. Check the new diff and its scope.
- **For a local preference**, change the private setting shown in the preview. Recheck the effective value before the next run. A team restriction can still apply.
- **For team policy**, propose a reviewed edit or revert on the default branch. Removing an option can restore an inherited value. Check that value after the change lands.
- **To stop using the gate locally**, preview deactivation when all work is idle. Deactivation retains private history. A team requirement still blocks PStack publication. Rolling back a version restores an older PStack installation and its own history.
- **If another gate owns the clone**, leave it in place. If ownership is unclear, stop publication. The [handoff experiment](stock-handoff-probe.md) has not established safe switching. Never remove a remote by hand to force a switch.
