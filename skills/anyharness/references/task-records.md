# Working records

Keep a discussion in chat when that suffices. For saved briefs, research, plans, workshop drafts, decision logs, reviews and handoffs, default to a private `.audit/<task-slug>/` in the checkout responsible for the task. Keep the lead’s copy in a checkout that will outlive the work. Before removing a temporary checkout, transfer any records still needed and verify the copy. Reuse an existing source. A requested location changes where you save, without granting permission to commit or publish.

Respect read-only tasks. In Git, check that each destination is untracked and ignored before saving. If needed, append `/.audit/` to the local exclude file from `git rev-parse --git-path info/exclude`. When Git metadata is read-only, a new private `.audit/` can contain its own `.gitignore` with a single `*` line. Preserve existing rules. Verify the exclusion with `git check-ignore`. If neither works, use an authorized private directory outside the checkout. Use `mktemp -d` outside the project for disposable files.

A tracker or design tool is optional. Use it only within the authorized audience and scope. If unavailable, fall back to `.audit/<task-slug>/` and report any unsent update. Never publish a private record just to make a handoff work. Give each authorized owner a readable copy of the relevant source and its revision, including acceptance status. Another worktree or sandbox may lack your files. Confirm access before retiring the original.

Before committing, inspect the staged diff. Before publishing, inspect the full change against its base. Inspect each outgoing commit too, including merges and records later deleted (`git log --root --diff-merges=first-parent -p <base>..<head>`, or the full history of the head for a first publication without a base). Hold the commit or publication for resolution if a working record was added or updated, or the check is incomplete. Deleting a record already on the base is valid. Preserve other people's files and do not rewrite published history.

Keep working records out of Git by default, including on feature branches. Acceptance, a long project or a need for review does not change this.

Version maintained instructions, contracts, tests and other requested repository deliverables. They must work without access to private paths or drafts. A published result may cite historical evidence for provenance when readers can use the result independently.
