# Recover a wrong playbook match

Evidence can show that the request that opened the worklist does not fit its playbook, such as a read-only question opened as Bug fix. For new requests and steps that call another playbook, use the task and nested-playbook rules in **Playbooks**.

1. Match the original request again under **Playbooks**. Move to a playbook that changes code only when the user asked for a change.
2. Record the fact that rules out the old playbook in its opening worklist item. Mark every open item `skipped: re-matched to <playbook>`, including the opening item if it is still in progress. Keep completed items.
3. Open the new worklist under **Playbooks**. Carry over the original start commit. Keep the task's constraints and work location, and record the applicable endpoint and budget. Show the new worklist before more work.
