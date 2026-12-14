### Autopilot-stack

Run Autopilot-full without the merge. The exceptions below override its owner-rebase and merge instructions.

1. **In place of step 5, stop at verified.** When running this queue, follow [Autopilot-full](autopilot-full.md) with these exceptions. No owner merges, arms auto-merge, closes, rebases onto another branch, or retargets a PR. Where Babysit says to report a rebase, report it to the root. Every %loop tick prompt names this file, so each tick sees the no-merge rule.

   Stop when each PR is verified and green at its current head. Before handing the PRs to the operator, follow **Remove a writer's worktree** in [isolation](../references/isolation.md) for each owner. After the handoff, nobody pushes without the operator's go. Once landing starts, nobody writes to the chain except for the post-merge retarget that [Shipping](shipping.md) permits. Report a mid-landing problem to the operator and wait for their go before fixing it.

2. **Stack a PR only when it builds on another PR.** This is the one exception to step 3. When opening a dependent PR, base it on the other PR's branch in place of trunk per [Opening a PR](opening-a-pr.md).

   The root alone changes the chain's topology. Owners push their own branches and report their tip, current base and intended parent. An owner takes the root's push as its new base and lease.

   In place of step 2's owner rebase onto trunk, the root rebases each dependent PR onto its parent's exact tip and the stack root onto trunk. In an ungated repository, check `ls-remote` before pushing with `--force-with-lease` and set the PR base to its parent. In a gated repository, follow the `rerun` rule in [gated publish](../references/gated-publish.md) for restacks and retargets.

   A new head on the lower PR restacks the PRs above it. Work bottom-up. When conflicts surface, the owner fixes its own slice and the root publishes the result. A PR whose `git patch-id` the restack leaves unchanged keeps its verdict. Every rewritten head needs green CI.

**Reply:** Use $ketchup to list each PR with its verdict, in place of what merged.
