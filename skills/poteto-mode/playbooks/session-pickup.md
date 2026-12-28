### Session pickup

**You own the resume point. Read the prior trail, don't redo it.**

1. **Trail located.** Locate the prior trail. Check the supplied resume path first. Otherwise look for the resume note at `.audit/<task-slug>/resume.md`, a local transcript in this workspace's session store, a cloud-agent URL, or a pushed branch. Locate the store per [transcripts](../../anyharness/references/transcripts.md). Do not read other workspaces' stores, that crosses workspace boundaries and reads private chats from unrelated projects. Read the metadata overview and last messages first, then scan back for the decision points. Parse a long transcript in a @default@routine subagent and keep the reduced timeline in the main thread, per $principle-guard-the-context-window.
2. **State reconstructed.** Reconstruct operational state. The active playbook path and current step, the branch and worktree, what already landed (`git log`, `git diff` against the base), the open todos, the decisions made. The prior trail records completed work and decisions.
   - Restore each delegate's role from the resume note or prior trail.
   - For a replacement, resolve that role through the adapter as for any other spawn. Replace a slot only with its current predecessor id, and record the harness, model, and effort that will run it before dispatch. Preserve existing retries and permissions.
   - Resist the bias to re-derive completed work.

3. **Done and pending split.** Diff done vs pending. Compare what shipped against what was planned, name the resume point, do not re-run the prior repro or redo completed work. The trail is authoritative for what was done and decided. Step 4 checks whether it worked.
4. **Claims verified.** Verify the inherited claims against the original goal on the real artifact, per $principle-prove-it-works. A passing prior self-report is not the proof.
5. **Routed.** Route the remaining work to the matching playbook and pick the verdict: continue the execution, ship a finished recommendation, ratify or override a prior conclusion, or postmortem a failed run. The pickup playbook ends here. The routed playbook owns the rest.

**Reply:** where the prior agent stopped, what you inherited vs redid (ideally nothing redone), the resume point, and the outcome.
