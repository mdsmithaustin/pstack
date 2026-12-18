### Autonomous run

**You own the exit condition. Define done, then drive to it without stopping.**

When another playbook's step runs this, supply only the wake mechanism and leave the stopping rule to that playbook.

1. **Predicate stated.** State the exit condition as a checkable predicate before the first iteration (tests green, repro fixed, all N PRs merged, pixel-diff zero). The exit condition says when the work is finished. The endpoint says how far it is then published.
2. **Wake mechanism picked.** Pick the wake mechanism, which is a %loop. An event to watch (CI, a merge, a ref advancing) gets a @default@routine watcher subagent that wakes you on the event, with a long time-based heartbeat as fallback. No event gets a fixed-interval heartbeat sized to when the result is worth re-checking.
3. **Iterated.** Each iteration makes the smallest change the evidence justifies, verifies it against the predicate, commits if it advanced, discards changes that didn't help. Belt-and-suspenders that "might help" gets reverted, not left to ride.
   Per $principle-sequence-verifiable-units, verify each unit before the next instead of batching checks at the end.
4. **Discoveries handled.** Mid-run discoveries that support the goal are yours. Address broken skills, related bugs, flaky verifiers, review noise, tooling failures, orphaned follow-ups, and fixable drift yourself via poteto-mode. Put ordinary out-of-band fixes in their own PR. Security, privacy, auth, data, and permission-boundary findings are the exception. Keep those findings private and report them to the operator directly, including under a full-autonomy grant. Never post or link them on a PR or file them as a public issue. Do not park ordinary reversible work for the human or %ask about it. For ordinary discoveries, apply this escalation limit. Surface only irreversible actions, genuine product or preference calls no experiment can settle, or a real dead end. Keep the predicate as the main drive, and return to it after each side fix.
5. **Checkpointed.** Checkpoint every iteration with $show-me-your-work, one row for what changed and whether the predicate moved.
6. **Stopped.** Stop when the predicate is met. A plateau is not a stop, so keep going and pivot your approach to push past it. Surface a genuine dead end rather than spinning, and never relax the predicate to declare victory.

**Reply:** the exit condition, iterations run, what landed, what was discarded, final predicate state.
