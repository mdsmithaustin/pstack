# Recover a wrong playbook match

Evidence can show that the request that opened the worklist does not fit its playbook, such as a read-only question opened as Bug fix. For new requests and steps that call another playbook, use the task and nested-playbook rules in **Playbooks**.

1. Match the original request again under **Playbooks**. Move to a playbook that changes code only when the user asked for a change.
2. Record the fact that rules out the old playbook in its opening item. Keep any work location in that item. Preserve completed items, their evidence and existing skip reasons.
3. Open the new worklist under **Playbooks** ahead of the old history, with its opening as the sole active item. Carry over the original start commit and constraints. Include the work location in the new opening only when the new work commits. Record the applicable endpoint and budget.
   - When creating the opening, name any unconfirmed writers in it and append `Before starting the new playbook, finish any pending skips and show both worklists. Resume at the first unfinished action in references/playbook-recovery.md step 4 (stop and confirm old writers) and, for read-only work, step 5 (cleanup and reporting).`
   - In the same update, mark every open item of the old worklist `skipped: re-matched to <playbook>`, including an in-progress opening. On resumption, finish skips only for old items still pending or in progress. Never add a skip reason to a completed item, including a completed opening.
   - If the tool requires separate updates, make the new opening active before marking those skips.
   - Show the new worklist and the old history before doing more work. Keep the opening in progress until the applicable steps below are complete.
4. Stop this task's delegates and background jobs from the old playbook that could still write. Confirm they have stopped before cleanup or work under the new playbook. Keep each writer in the opening until you record evidence it stopped. If you cannot confirm, hold recovery and report which writers remain unconfirmed.
5. When switching to a read-only playbook, undo only your clearly isolated edits from the wrong playbook where you made them, including those from completed steps. Record progress in the old opening. On resumption, check which edits remain and never repeat finished cleanup. Preserve others' work. Leave mixed or uncertain changes untouched and report their paths and work location. Do not remove worktrees or roll back shared history during recovery. Use the checkout or revision the user asked about for the read-only work.
