# Recover after compaction or truncation

Compaction replaces earlier context with a summary. Recover when your context holds a summary of earlier work or a truncation notice, before any action other than reading files. A write anywhere, a command that measures or tests, a commit, a spawn, and a reply all wait for recovery. Finish each recovery step below before the next one.

1. **Find the step.** The worklist's first item names the playbook path, start commit, and endpoint, and the item in progress is the current step. Use the task record or resume note when no worklist came back. When every item is completed or skipped, the last task reached its endpoint. Finish step 2 and skip steps 3 to 5. Treat the next request as a new task. Match it to a playbook and open a new worklist.
2. **Count what came back.** A file is in context when its whole text appears after the summary, as a skill the harness attached again does. Read [poteto-mode](../SKILL.md) in full when it is not.
3. **Read the playbook again.** Read the playbook the first item names, in full. A summary of it does not count. Find the current step in it. That step's links and `$name` tokens apply now.
4. **Reload skills before their actions.** A skill loaded before the summary is gone unless its whole text came back. Load each skill the step names for its own work whose whole text is not after the summary. A skill's reference file is gone unless its whole text came back, even when the skill's entry came back. Before each action, reread every reference the skill selects for it, such as the harness adapter before a spawn. A skill a standing rule had you load for the work in progress, such as `verify-commands` before a completion check, is gone too. Load it again before the next action it governs.
5. **Reconcile.** Keep completed items and existing grants as the worklist records them. Rerun a check the step requires instead of trusting a remembered result. Continue the same task without a new pause for the user.

A read that comes back cut or reports truncation is unfinished: read the missing part before acting. If a file stays unavailable, report its exact path and hold only the actions that need it.
