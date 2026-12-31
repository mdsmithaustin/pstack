# Delegate a playbook unit

This page is for the agent that delegates. The agent it starts follows `worker.md`.

**Spawn rule.** Delegate implementation. Three exceptions keep it with you, and you record which one applies:
- Work tied to a live environment: driving a UI, restarting a service, or debugging a live process.
- A trivial edit, meaning one edit to one file with no new logic to work through, such as a one-line change whose test you already wrote.
- Higher-priority instructions or actual tool limits that prevent the spawn. Own the diff, keep the independent review a delegate's diff would get, and record the prohibition or limit.

Spawn any other delegate when separate ownership advances independent work or resolves a named uncertainty. Otherwise do that work yourself unless a playbook lets you delegate the reading. The models file picks a delegate's model and effort. It never decides whether to delegate. Record the reason for each spawn.

Carry the run's attended or unattended state into each brief. When you are unsure which it is, read [unattended runs](unattended.md). The delegate takes that state from its brief, not its own tools.

Before assigning a writer or reviewer a work location, follow [isolation](isolation.md).

**Spawn a playbook step's subagent as the `poteto-agent` agent**, written `@poteto-agent@<role>` with the step's role, unless the step names another agent. The main conversation runs the playbook itself.
- The agent name sets the subagent's instructions. The role sets its model and effort through the models file, as the adapter's spawn steps say.
- Routed skills (`how`, `why`, `interrogate`, `swarm`) choose their own persona. Respect it.
- For a narrow role whose output cannot land in the project, such as a judge, a reviewer, or a design runner, name the role and the files it reads in the brief, and put in it every rule from this suite it needs.

**Defaults for every spawn.** Pass file pointers, not inlined context, per $principle-guard-the-context-window.
- When the task forbids file changes or asks for an answer in the conversation only, name no report file and ask the reader to return the findings and evidence in a message. Otherwise, when a subagent's report feeds your next step, its brief names a private [working record](../../anyharness/references/task-records.md) for the full report, by default in ignored `.audit/<task-slug>/`, and asks for only the verdict or status line, any blockers, and the private path. Confirm the lead can read it before cleanup. Publish on a PR only what the user expressly authorizes or the playbook requires as a public verdict. Read the full report only to act on a blocker. A subagent whose output is the deliverable you relay, such as a `how` explanation, a `why` synthesis, the trail reviewer's flags, or an arena cross-judge's scores, returns it in full.
- Each spawn names one role from the models file. Code delegates tier by difficulty. They take the playbook's role (`feature`, `refactoring`, `bug-fix`, `perf-issue`, or `hillclimb`), and the hardest changes (cross-cutting design, gnarly concurrency, subtle algorithms) take `hardest-tasks`, whether the task needs judgment on vague intent or is a precisely specified sequence of steps to execute to the letter. Prose and judgment take `judgment-and-prose`. Independent verdicts and reviews take `trail-reviewer`, except a swarm worker that runs something, which the swarm skill puts on `swarm-workers`. A read-only scan, parse, or watcher that returns a reduced finding takes `routine`. Any other spawn takes `default`.

Check the recipient can read the authorized source revision. For an isolated writer, provide a private copy in its own ignored task directory and pass that path. If a needed source cannot cross the boundary, report the gap. Never add it to the branch for transport.

**Pass the source, not a summary.** Pass an existing source file as `--source`. For conversation-only text, if a read-only task forbids file changes, omit `--source` and quote the text verbatim in the brief. Otherwise save that text verbatim to `.audit/<task-slug>/source.md` and pass it as `--source`. Put your notes after the source, each rule or test marked `quoted` with its sentence, `current behavior` with its file or test, or `inferred`.

Begin the brief with the adapter read line. When a named PStack agent is unavailable, supply the default agent with the output of `python3 "<installed skills root>/poteto-mode/scripts/subagents.py" brief "<agent-name>"` immediately after that line. Give the clauses the command below prints next, then state the user's goal. Pass `--failing-test-first` when a Bug fix delegate lands the reproducer before the repair. Then add scope and judgment.

```sh
python3 "<installed skills root>/poteto-mode/scripts/subagents.py" clauses --source <file>
```

- Every brief that authorizes commits carries the deslop clause, one pass over the delegate's whole diff before it reports, with its report returned, and the project's own test command before every commit, with its output returned per commit. It names the branch off trunk to commit on, and it forbids committing credential files such as `.env` or the user's own notes and data they did not ask to version. A project with no repository yet has no trunk, so its brief names no branch.

You answer for every subagent's work. Review the diff and write your own summary. Before you relay a claim from a subagent's report, check it against the file, command or source the report cites, and say which claims you relay without checking. Close a delegated unit with its artifact and your reviewed result, never with a "standing by" reply that waits on a nested agent. A second opinion is the same prompt against a different model. After you merge or abandon a delegate's work, follow **Remove a writer's worktree** in [isolation](isolation.md).

**Earlier tests.** Tell builders [which tests they must preserve](spec-rows.md#build-from-rows). Before accepting a build, compare the integrated diff, including test selection, with the start commit. For every earlier check that changed, verify the reason in the worklist and share it with the reviewer.
Run the same suite with the same settings on both revisions. Compare pass and skip counts and identify which tests disappeared, weakened or started skipping. Resolve unexplained changes. If the baseline cannot run, report preservation as unverified.

**Fresh subagents by default.** Give a fix round, a follow-up, a new phase, a retry, or the next queued task to a fresh subagent with the original brief, every later directive, and the prior agent's report and branch. Resume an existing subagent only when the work needs state that lives in it and is costly to move: its checkout, its uncommitted changes, or a process it still runs.
