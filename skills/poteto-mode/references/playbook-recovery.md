# Recover a wrong playbook match

Evidence can show that the request that opened the worklist does not fit its playbook, such as a read-only question opened as Bug fix. For new requests and steps that call another playbook, use the task and nested-playbook rules in **Playbooks**.

1. Match the original request again under **Playbooks**. Move to a playbook that changes code only when the user asked for a change.
2. Record the fact that rules out the old playbook in its opening item. Preserve completed items, their evidence and existing skip reasons.
3. Open the new worklist under **Playbooks** ahead of the old history, with its opening as the sole active item. Carry over the original start commit, constraints and work location. Record the applicable endpoint and budget.
   - In the same update, mark every open item of the old worklist `skipped: re-matched to <playbook>`, including an in-progress opening.
   - If the tool requires separate updates, make the new opening active before marking those skips.
   - Show the new worklist and the old history before doing more work.
4. When switching to a read-only playbook, undo only your clearly isolated edits from the wrong playbook, including those from completed steps. Preserve others' work. Leave mixed or uncertain changes untouched and report them with their locations. Do not remove worktrees or roll back shared history during recovery.
