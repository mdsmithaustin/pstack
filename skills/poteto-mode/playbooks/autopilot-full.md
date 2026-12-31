### Autopilot-full

**You own the verdicts, never the PRs. One owner carries each PR from build to merge, and nothing merges until your independent verifiers have proven the code that lands.**

When another playbook's step runs this to plan verification, specify the step 4 checks with Phase A of $swarm. Start no workers, and leave the plan to that playbook.

A verdict covers one patch and green CI covers one head. Step 4 runs a full swarm once, and again only for a major change. When the head changes, apply the patch-id rule under **Re-check that each verdict still describes the patch** in [Shipping](shipping.md). Every new head needs its own green CI.

The queue is the operator's list of items, one PR each. When the operator gives a goal and no list, use $figure-it-out first to produce the queue.

1. **The operator's gates come first.** The grant covers only the queue's items, so items the operator names as theirs and PRs outside the queue stop at merge-ready. A request to state the plan is not a go.

2. **Spawn one owner per PR, and keep its work where a replacement can find it.** Resolve the forge once for the program. GitHub CLI (`gh`) is the default. If `command -v origin` succeeds and Origin can resolve the repository, use `origin pr` for every PR operation. Otherwise stay on `gh` and record the fallback. Never require Graphite (`gt`).

   Spawn one `poteto-agent` owner per PR in its own worktree, on the role [delegation](../references/delegation.md) gives its item's kind. Its brief authorizes building, pushing, opening the PR, proving the change on the real artifact with $principle-prove-it-works, babysitting to green, and merging once steps 4 and 5 clear it.

   When opening the PR, follow [Opening a PR](opening-a-pr.md). In a gated repository, [gated publish](../references/gated-publish.md) governs every push, rebase, PR creation and retarget.

   Open the PR early so CI and bots run alongside the work. The code is ready only after $deslop on the whole diff and the $no-comments pass, so the full swarm runs on finished code. Then rebase onto current trunk and report the code-ready head before self-proof, so verification runs on the base the patch lands on. Report every later head, and merge-ready once self-proof, CI, and babysit are done.

   After the code-ready report, follow [Babysit](babysit.md). When a conflict or stale base requires a rebase, the owner rebases its own branch. Fix rounds stay on that base unless trunk conflicts, breaks CI, or lands a known concurrent change to the same files, because each rebase restarts CI. Run the repo's checks for the touched paths on the committed head before the code-ready push and before a later push that needs a verifier.

   Assume the VM dies. Soon after starting, push and start a decision trail with $show-me-your-work, then push each finished unit before you start the next. Whoever spawns a subagent records its ID, state, and a stuck-after runtime from past runs of its kind in `children.tsv` beside its decision log, so the root can probe it if the parent dies.

   In an ungated repository, force-push only your own branch, with `--force-with-lease` pinned to the SHA you last pushed or took over, and on any push you did not make, stop and report to the root.

3. **Run owners in parallel off trunk, never stacked,** so each PR lands on its own.

4. **Swarm-verify once.** A full swarm runs once, at the code-ready head. Another full swarm runs only for new behavior, a redesign, or a large new diff. A rebase, a merge-conflict resolution, or a minor fix gets a single verifier at the new head, and a wording-only change gets none.

   For a full swarm, use $swarm to fan out independent verifiers at the code-ready SHA. They re-run the gates, prove the load-bearing behavior live on the real surface through the project's control skill or a named driver, and audit the diff. A regression lane runs the same load-bearing scenario on current trunk, and where trunk lacks the feature it records that and gates the behavior the diff adds. The verdict is not clean without the live lane, or before you audit the merge-ready report's receipts, because no lane trusts a claim it has not checked.

   For a single verifier, spawn @default@trail-reviewer to re-run the gates, exercise every surface changed since the last full swarm, and re-check each finding from the last FAIL against the focus of the lane that raised it. Escalate to a full swarm if the change meets its criteria.

   Block a PR only for a problem you can show, with a failing run at the head or a doc line the PR made wrong. A problem the PR's base already has, whether trunk or the PR below it in a stack, doesn't block unless the PR copies it or newly reaches it. Only a bug a user would hit, a failed gate, or a wrong shipped doc blocks, and everything else goes in a follow-up.

   Security, privacy, auth, data, and permission-boundary findings are the exception. Never file one as a public issue, and never post or link one on the PR. Send a proven one inside the PR's scope that a real caller, a real input, or a recorded run reaches to the owner in the fix-forward. Ask the operator directly about every other one, including an in-scope one that only an invented input reaches, per **Ask by default** in [bugbot triage](../references/bugbot-triage.md).

   When you have a verdict, post it on the PR using the four-line block under **Resolve the forge, then verify every PR independently** in [Shipping](shipping.md). Follow-ups alone mean `PASS+NOTES`. Findings sent back or an open security question mean `FAIL`. Add `Operator ask: open` after the block only when the open question is the sole reason for failure.

   Post the round's `FAIL` first, then read the stop state before the fix-forward. Run `../scripts/watch-pr/merge-gate --pr <pr> --check`. Exit 10 means a gate failed, which is not an error here. Exit 1 means the count is unknown, for example after a failed `git fetch`. Hold the fix-forward and run `--check` once more. If it exits 1 again, report the unknown count to the operator and keep holding. Before you act, confirm that `report.verdict` is `recorded` at this round's `Head`. If it is `malformed`, post the corrected block as a new comment and run `--check` again. Never edit a posted block, because an edit keeps the comment's original time.

   Then read `report.failRounds`. `count` is the number of distinct rounds among trusted `Verdict:` claims whose word is not `PASS` or `PASS+NOTES` and that lack that line, and it includes this round. A malformed claim counts. A claim's round is its `Head` when that line parses, and the claim itself otherwise. A reset never clears this total. `../scripts/watch-pr/verdict.ts` reads `Verdict:` claims, `Fail-count reset:` comments, and `Stopped:` comments only from trusted commenters, by the same rule as verdict blocks. When `report.failRounds.complete` is false, the PR has more comments than the read holds, so read all of them and apply these rules by hand. For events in the same second, apply the reset first, then `Stopped:`, then `FAIL`, so a tie never hides a stop.

   - `open` — send all blocking findings in one fix-forward. For each behavior finding, request a red test across every affected site or a reproduction receipt where no test can show it. Include the defect in the next review brief.
   - `stop` — on the third counted failure or the first after a reset, stop the owner and report the blockers to the operator. Record each outstanding non-sensitive finding once, locally or in an authorized tracker. Post a `Stopped:` comment with any shareable issue links. Keep sensitive findings private.
   - `stopped` — file nothing and report the PR blocked.

   An operator's go-ahead grants one more round. Post `Fail-count reset: <reason>` as the first line of a comment summarizing that authorization without naming sensitive findings, then send the outstanding fixes. The next counted failure stops again.

5. **The owner merges only what you verified, tested on the trunk it lands on.** Green CI alone never authorizes a merge. Once the swarm's lanes have started, merge prep rebases onto current trunk, reports the new head, and waits for green CI. In a gated repository, follow **Gated merge preparation** in [gated publish](../references/gated-publish.md).

   Right before merging, fetch trunk and ask whether its changes can affect the patch, because rebasing for every trunk move never ends. Rebase and wait for CI when the code that would land was never tested, as with a conflict, a file both sides changed, or a change to which checks run for the PR.

   A lockfile both sides changed needs no rebase when a frozen install passes on the merge result and the packages the PR changes resolve there as on the head, because that install tests the lockfile that would land, and a failing install means the rebase must repair it. When trunk changed a caller of the patch or something the patch depends on, such as code it calls or a dependency version, run the patch's checks on the merge result and merge on a pass. Otherwise merge. If trunk would force a third rebase past merge prep, hold and report to the root, which sequences the colliding work.

   When cleared to merge, the owner squash-merges per **Land one PR at a time** in [Shipping](shipping.md), using `merge-gate` on GitHub. The autonomy grant never approves `--override`. When the base has a merge queue, stop at merge-ready and report an open operator gate.

   When the owner returns, follow **Remove a writer's worktree** in [isolation](../references/isolation.md). A fresh owner takes the next queue item.

6. **Run the root layer.** Anything that loosens a gate, such as a raised budget or an allowlist entry, needs a verifier's proof and then your fresh countersign, because the owner is the one who wants green. Under a grant that covers approvals, that countersign is the approval, and the owner's record of it points at your countersign for a lane to check. A disabled or soft-failed check always comes out, because it stops guarding every case. Never give or bypass an approval the forge enforces, because no countersign covers it.

   On the operator's go, arm a %loop every hour to audit until no delegated work is left, because long runs drift and agents stall silently. Each tick re-reads this playbook and fixes drift, such as an unreported head or an unrecorded agent, by having its owner record it.

   Probe every agent, down to the leaf lanes, and judge each by its side effects, because status text and summaries can hide a stuck child. An agent is stuck when it errors, cannot start turns, or shows nothing new past its stuck-after runtime, and so is an owner that has neither pushed nor written a trail row by the first tick. One waiting on you or the operator is not stuck, so answer it. Replace a stuck read-only agent at once.

   Ask a stuck writer to stop. The replacement may inspect the last pushed state immediately. Keep the replacement read-only until the transfer below is complete. This bars PR comments, edits, pushes and merges. Begin the transfer only after the harness confirms the old writer stopped or you verify it can no longer write. A stop request or timeout alone proves neither. If neither can be confirmed, tell the operator, keep the replacement read-only and continue independent work.

   Refresh the PR, remote tip, outstanding findings, fail rounds, gates and authorized endpoint. If a push is unexplained or ownership is uncertain, hold the transfer, tell the operator and continue independent work. Complete the transfer by recording the successor in `children.tsv` and briefing it on the confirmed tip, remaining work and original limits.

   Each tick also reads `report.failRounds` for each PR and acts on its state per step 4. A tick that changed something for the operator ends by catching them up with $ketchup, and one that changed nothing stays quiet.

7. **Stand down at once on the operator's stop.** A hold reaches every owner as a zero-writes order. Each reports where it stands and keeps its brief until the operator releases it.

**Reply:** Catch the operator up with $ketchup, covering each PR's state and verdict, what merged, countersigns and why, open operator gates, and parked follow-ups, with links to each PR and the trails.
