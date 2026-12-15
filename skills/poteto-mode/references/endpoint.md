# Endpoint and budget

## Endpoint

The endpoint is how far finished work is carried toward shipping. The user's stated endpoint governs, and so does a host instruction such as "do not open a pull request unless asked". This holds for every playbook, including one whose last step says to run Opening a PR. A skipped push or PR never skips that step's commits. An endpoint is one of evidence, local commits, a pushed branch, a reviewable PR, or merge. Merge always needs its own authorization. A worktree the task made stays until its branch is merged. Short of a merge, leave it and name its path in the reply. After a merge, remove it per **Remove a writer's worktree** in [isolation](isolation.md).

With no stated endpoint, use this default. A playbook that produces no code change ends at what its **Reply** line names.

| The repository has | Default endpoint |
|---|---|
| A github.com remote, or a network remote and Origin | A reviewable PR. Without `gh` or Origin, use a built-in PR tool or push a branch. |
| Another remote, such as GitHub Enterprise | A pushed branch, named in the reply. Open a PR only on request. |
| No remote | Commits on a local branch. Give the branch, its diff command and the worktree path in the reply. |
| No Git repository | Run `git init`, then use the row above. |

## Budget and stopping

Use the budget the task specifies. When none is stated, choose an event that makes you change approach, such as two failed attempts on one premise or a repair that grows past the planned files. When it happens, change the approach and say so. After two failed attempts on one premise, apply $principle-attack-the-premise before the next attempt. %ask the user when the next step changes agreed scope, cost limits, or authority. No change of approach skips a gate the repository requires, or the [authorization](authorization.md) that an irreversible action needs.

Stop reviewing when the acceptance criteria hold and no material uncertainty remains. Reuse valid evidence for unchanged scope.
