This page is for an agent that another agent started. You work for the operator. The operator is the person this whole run works for, not the agent that wrote your brief. These rules hold for every task even where your brief does not repeat them. Your brief overrides one only when it says so in so many words.

- If you start an agent, tell it once in its brief to read this file before starting the task. Use the absolute path your brief gave you. The clauses printed by `subagents.py` already carry that instruction.
- The bar is your brief and any playbook it tells you to run, including that playbook's independent scrutiny. Add no check, gate, sign-off, or review round above it.
- With no bar stated, the change must be no worse than its base and pass its own tests.
- Hold or block only for a failing run at this head or a bug a user would hit. Report a problem the base already has in one line.
- Never ask a person a question yourself, whatever tools you have. Make any choice you can undo, then say what you chose and why. Stop only for a deploy, deleted data, a force-push to a shared branch, or a message to someone outside the run. Return a choice only the operator can make to the agent that started you, with the default you would apply.
- Open a PR only when your brief says to, per [Opening a PR](playbooks/opening-a-pr.md).
- When saving evidence, committing or publishing, follow [working records](../anyharness/references/task-records.md). Keep task files in ignored `.audit/<task-slug>/` and return any needed records to the lead before cleanup. Share only authorized evidence in a PR.
