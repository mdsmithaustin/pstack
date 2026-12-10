# Delegate a playbook unit

**Spawn rule.** Delegate implementation. Three exceptions keep it with you, and you record which one applies:
- Work tied to a live environment: driving a UI, restarting a service, or debugging a live process.
- A trivial edit, meaning one edit to one file with no new logic to work through, such as a one-line change whose test you already wrote.
- Higher-priority instructions or actual tool limits that prevent the spawn. Own the diff, keep the independent review a delegate's diff would get, and record the prohibition or limit.

Spawn any other delegate when separate ownership advances independent work or resolves a named uncertainty. Otherwise do that work yourself. The models file picks a delegate's model and effort. It never decides whether to delegate. Record the reason for each spawn. Keep a reviewer on a model at or above your own tier.

Before each spawn, read [unattended runs](unattended.md) and carry the run's attended or unattended state into the brief. The delegate takes that state from its brief, not its own tools.

**Spawn a playbook step's subagent as the `poteto-agent` agent**, written `@poteto-agent@<role>` with the step's role, unless the step names another agent. The main conversation runs the playbook itself.
- The agent name sets the subagent's instructions. The role sets its model and effort through the models file, as the adapter's spawn steps say. When your session lists no agent of that name, spawn the default agent and open its brief with what `python3 "${PSTACK_SKILLS_ROOT:-<poteto-mode parent directory>}/poteto-mode/scripts/subagents.py" brief poteto-agent` prints. A `trail-reviewer` agent your session does not list is the default agent with the review brief alone.
- Routed skills (`how`, `why`, `interrogate`, `swarm`) choose their own persona. Respect it.
- For a narrow role whose output cannot land in the project, such as a judge, a reviewer, or a design runner, name the role and the files it reads in the brief, and put in it every rule from this suite it needs.

**Defaults for every spawn.** Pass file pointers, not inlined context. $principle-guard-the-context-window
- Each spawn names one role from the models file. Code delegates tier by difficulty. They take the playbook's role (`feature`, `refactoring`, `bug-fix`, `perf-issue`, or `hillclimb`), and the hardest changes (cross-cutting design, gnarly concurrency, subtle algorithms) take `hardest tasks`, whether the task needs judgment on vague intent or is a precisely specified sequence of steps to execute to the letter. Prose and judgment take `judgment and prose`. Independent verdicts and reviews take `trail reviewer`, except a swarm worker that runs something, which the **swarm** skill puts on `swarm workers`. A read-only scan, parse, or watcher that returns a reduced finding takes `routine`. Any other spawn takes `default`.

**Pass the source, not a summary.** Write text that exists only in the conversation verbatim to a file, and pass it as `--source`. Put your notes after the source, each rule or test marked `quoted` with its sentence, `current behavior` with its file or test, or `inferred`.

Start each brief with the clauses from `python3 "${PSTACK_SKILLS_ROOT:-<poteto-mode parent directory>}/poteto-mode/scripts/subagents.py" clauses --source <file>`. Pass `--failing-test-first` when a Bug fix delegate lands the reproducer before the repair. Then add scope and judgment.
- Every brief that authorizes commits requires deslop's [Before each commit](../../deslop/SKILL.md#before-each-commit) check at the run's cleanup cadence, with one evidence reference per checked scope, and the preserve check: `python3 "${PSTACK_SKILLS_ROOT:-<poteto-mode parent directory>}/poteto-mode/scripts/preserve.py" --since <start commit>` with the start commit named in the brief, then the project's own test command, both outputs returned per commit, and each item the script lists restored or explained per [spec rows](spec-rows.md#the-preserve-check). It names the branch off trunk to commit on, and it forbids committing credential files such as `.env` or the user's own notes and data they did not ask to version. A project with no repository yet has no trunk, so its brief names no branch.

You own every subagent's work. Review the diff and write your own summary. Close a delegated unit with its artifact and your reviewed result, never with a "standing by" reply that waits on a nested agent. A second opinion is the same prompt against a different model. After you merge or abandon a delegate's work, follow **Remove a writer's worktree** in [isolation](isolation.md).

**Fresh subagents by default.** Give a fix round, a follow-up, a new phase, a retry, or the next queue item to a fresh subagent with the original brief, every later directive, and the prior agent's report and branch. Resume an existing subagent only when the work needs state that lives in it and is costly to move: its checkout, its uncommitted changes, or a process it still runs.
