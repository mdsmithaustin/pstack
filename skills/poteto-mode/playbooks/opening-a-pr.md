### Opening a PR

When another playbook calls Opening a PR, use the caller's worklist. Short of a pull request, stop at the endpoint: always commit, push only for a pushed branch, and name the branch in the reply.

Keep unrelated work out of the work location. When no worktree can be made and the checkout holds unrelated changes, or branching there fails, stop and report. Check the staged diff before each commit. Before every push, gate submission or PR update, check the complete base-to-head diff and each outgoing commit for [working records](../../anyharness/references/task-records.md). Hold publication for unresolved records or incomplete checks. Never commit to trunk. Rebase into small, landable commits.

**Titles.** `type(scope): subject`, naming a real symbol when one carries the change.

**Body format.** Follow the PR body format the user or repository requires, including requirements enforced by a workflow. Otherwise, write a one-minute briefing under 40 lines with these `##` headings in order: `## Why`, `## What changed`, `## Scope`, `## Tradeoffs` (only rejected alternatives a reviewer would otherwise ask about), `## Blast Radius`, `## Verification`. Drop only an empty Tradeoffs, and state a known gap instead of inventing content. Feature PRs add `## Departures from existing patterns` after Scope, or after a repository template's own sections.

**Diff cost.** Run the command below before drafting or refreshing the PR body. Pass `--ci-path <path>` for custom CI paths changed by the PR. Include any output in the body. Report only diff facts and omit durations.

```sh
bun "<installed skills root>/poteto-mode/scripts/pr-diff-cost.ts" <base-ref> <head-ref>
```

Attach videos or screenshots that prove a claim, following any attachment rule in the repository's `AGENTS.md` or PR template. After the PR opens, post only the authorized summary of the swarm report or arena synthesis as a PR comment, leaving out any security, privacy, auth, data, or permission-boundary finding, and link it from `## Verification` when shared. Before publishing, run the command below, and the same script with `body <file>`, adding `--no-headings` when the user or repository sets the format, and fix each failure.

```sh
python3 "<installed skills root>/poteto-mode/scripts/check-writing.py" title "<title>"
```

Stack follow-ups by base branch. Open PRs ready, unless your brief names a draft route or repository instructions require a draft until named evidence exists, through the run's PR tool with `draft: false`. Without one, use `gh pr create` without `--draft`, or `origin pr create --status open` when `command -v origin` succeeds and Origin's CLI resolves the repository. Keep that forge for every later PR operation.

For `gh`, resolve `<host>/<owner>/<repo>` from origin's fetch URL, never `gh`'s default repo, which in a fork can be the parent. Pass it as `-R` to every `gh pr` and `gh issue` call, reads included. `gh api` takes it in the endpoint path, and `gh api` and `gh auth token` take `--hostname <host>`. In an ungated repository where neither the PR tool nor a CLI can open the PR, push the branch, report that no PR exists, and name the branch. For upstream-sync publication and its draft rule, follow [Syncing from upstream](../../../PORTING.md#syncing-from-upstream).

**Gated publish.** When the repository is gated, as the poteto-mode entry tests it, the rules of [gated publish](../references/gated-publish.md) override every push, rebase, PR creation, PR tool call, stack, and retarget here and in other playbooks. `SANDBOX_NAME` alone does not make a repository gated.

**Attachments.** Upload through the forge CLI, never a browser you drive. Use Origin's attach flag when `origin pr create --help` lists one, else `gh` for a GitHub repository. Pass `--attach '<path>#<alt text>'` to `gh pr create`, `gh pr edit`, or `gh pr comment` once per file. It rewrites a body reference to that local path, and needs gh 2.99.0 or later and push access. Never use undocumented endpoints.

A CLI rejection, as on some Enterprise hosts, is a CLI limit, not a repository ban. Do not retry it. Ask for a web upload and the pasted URL only when the user authorized one, else report the upload unavailable. For `https://<host>/user-attachments/assets/` URLs, read the PR back with `gh pr view <number> -R <host>/<owner>/<repo> --json body,comments` and run `bun "<installed skills root>/pr-recap/scripts/attachment.mjs" fetch --host <host> "<url>"` for each attachment. Its output must start with `200`, and a signed-out fetch proves nothing. If a CLI upload's URL fails, attach once more. Report upload availability, the saved PR content, and the fetch result separately, with the gh version and any error. For recap sketches, use $pr-recap for its posting checks.

Opening a PR does not start a babysit. A non-owner subagent that opens a PR posts the URL and returns without babysitting. An Autopilot-full or Autopilot-stack owner runs the babysit loop its brief assigns after its code-ready report.
