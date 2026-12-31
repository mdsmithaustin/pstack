# pstack

PStack is a set of skills for coding agents. You should be able to hand an agent a task and trust it to solve the right problem, meet your standards for quality and stop where you agreed.

Can the human and the agent predict the same outcome, identify the action where work must stop, and point to evidence that would look different if the result were wrong? Minimum rigor is the least work that answers those questions credibly, preserves required safeguards and resolves material uncertainty. Extra autonomy never lowers the proof required.

This independent community port of [Poteto’s Cursor plugin](https://github.com/cursor/plugins/tree/main/pstack) supports Claude Code, Codex, Grok Build, fx, Hermes and pi. [Install PStack](#install) or [try a first task](#get-started).

## How PStack earns trust

Start with an idea, an issue or a spec you already have. You decide how much to settle up front. A brief can capture what matters to you and which decisions you’re leaving to the agent. You don’t need to write a technical spec.

See [working records](./skills/anyharness/references/task-records.md) for where PStack saves briefs, plans and logs and how it hands them off.

[Poteto Mode](./skills/poteto-mode/SKILL.md) coordinates the [loop](./docs/guide/README.md#how-pstack-earns-trust) from your intent to an [authorized endpoint](./skills/poteto-mode/references/endpoint.md). You can ask for an answer backed by evidence, local commits or a pull request ready for review. Project rules and permissions still apply. Mode's [standing rules](./skills/poteto-mode/SKILL.md#standing-rules) cover preserving documented project commitments.

![Start with /poteto-mode and describe your goal. Human intent shapes alignment, constraints and authority. These inform Poteto Mode. Principles guide both Mode and the playbook. Specialist skills and agents do the work. If verification reveals unclear intent, return to alignment. If more evidence is needed, revisit the playbook. Once the outcome is established, stop at the authorized endpoint. Learning informs future work.](./docs/guide/images/trust-loop.svg)

**[Principles](./docs/guide/08-principles.md) express taste.** Mode asks the agent to apply them as relevant choices arise throughout a playbook. When two solutions both work, the difference can come down to craft, attention to detail and care for how someone feels using the result. Sometimes that means knowing what to leave out.

**[Playbooks](./docs/guide/02-poteto-mode.md) set the minimum rigor.** Their steps protect your intent through design, implementation and verification. If a check fails, the agent revisits the work. If new evidence reopens a choice you reserved for yourself, the agent brings it back to you.

**Giving the agent more room to decide doesn’t lower the standard of proof.** Even when several agents share the work, you should be able to see how the result fits your priorities, check that it works as a whole and understand its limits.

## About this port

[Poteto](https://x.com/poteto) created the original PStack. Poteto does not maintain or endorse this port. [PORTING.md](./PORTING.md) explains how we adapt the original workflows.

## what this port adds

- **Six harnesses.** [Anyharness](./skills/anyharness/SKILL.md) uses one models file and a shared [adapter](./skills/anyharness/references/harness-adapter.md). Our [live trials](./evals/promises/README.md#harness-coverage) span all six, from a single Workshop request to multi-step coding tasks.
- **Other additions.** [`/deslop`](./skills/deslop/SKILL.md), [`/pr-recap`](./skills/pr-recap/SKILL.md), [`/documentation-impact`](./skills/documentation-impact/SKILL.md), [`/verify-commands`](./skills/verify-commands/SKILL.md), [`/spec-probes`](./skills/spec-probes/SKILL.md), and [`/runtime-probes`](./skills/runtime-probes/SKILL.md).
- **Additional playbooks.** [Alignment](./skills/poteto-mode/playbooks/alignment.md) turns open questions into a working brief. [Research](./skills/poteto-mode/playbooks/research.md) gathers outside evidence for a decision. [Code review](./skills/poteto-mode/playbooks/code-review.md) reviews someone else's branch without editing it.
- **[Workshop](./skills/workshop/SKILL.md)** lets you compare outcomes and record disagreements in conversation or in the PStack Workshop editor, then bring the draft back to Alignment for review.
- **Evidence for the guide.** The [ledger](./evals/promises/README.md) links each behavior promised in the [guide](./docs/guide/README.md) to a check. Most live checks have [no current run recorded](./evals/promises/README.md#keep-live-evidence-aligned-with-changes). The [evaluation framework](./evals/framework.md) explains what remains unmeasured.

## install

For model and tool checks or prose edits, [install Anyharness alone or with Unslop](#install-anyharness-alone-or-with-unslop).

To install the full suite, run this command from your project root.

```bash
npx skills add mdsmithaustin/pstack
```

Choose the targets you use at the prompt. `-g` installs at user scope.

For a Hermes 1.0.7 project, trust only the chosen project locally. Use one discovery directory for Gatekeeper or the full suite. When both `.hermes/skills` and `.agents/skills` contain the same project skills, Hermes hides those commands even with symlinks.

- For Hermes alone, select only `hermes-agent`.
- For a mixed project, select Codex for the shared `.agents/skills` directory and Claude Code if needed. Omit `hermes-agent` to avoid a second copy.

### Install Anyharness alone or with Unslop

[Anyharness](./skills/anyharness/SKILL.md) is the only PStack skill that works on its own. See [skill dependencies](./docs/guide/01-setup.md#skill-dependencies) for why other skills require Anyharness.

For model and tool checks, install Anyharness alone.

```sh
npx skills add mdsmithaustin/pstack -s anyharness
```

Start a fresh session and type `$anyharness` in Codex or `/anyharness` in Claude Code.

To edit prose with [Unslop](./skills/unslop/SKILL.md), you need just these two skills.

```sh
npx skills add mdsmithaustin/pstack -s anyharness unslop
```

### Install Gatekeeper

The optional [Gatekeeper skill](./skills/gatekeeper/SKILL.md) needs Poteto Mode for the wrapper and publication rules, and Anyharness for the adapter. For status checks through the shortcut in a fresh installation, install these three skills.

```sh
npx skills add mdsmithaustin/pstack --skill gatekeeper poteto-mode anyharness
```

For an existing installation, check the shared `.agents/skills` directory (or `~/.agents/skills` for global installations) and the skill directory of every agent you plan to select at that scope. Use `skills add` only for skills absent from all those directories. If only Gatekeeper is absent, run `npx skills add mdsmithaustin/pstack --skill gatekeeper` for the project or append `-g` for a global installation.

**Repair a missing link.** Reinstalling a skill can overwrite edits in its shared copy. If the agent used a symlink, confirm the shared skill still contains `SKILL.md` and the agent path is entirely absent, including any dangling symlink. Recreate only that link without forcing replacement. For example, from `.claude/skills`, run `ln -s ../../.agents/skills/poteto-mode poteto-mode` for a missing Poteto Mode link. Leave independent copies, existing links and local edits intact. If the original layout is unclear, stop and check it before making changes.

After readiness, Gatekeeper checks the SHA-256 digests of [gated-publish.md](./skills/poteto-mode/references/gated-publish.md) and [usage-limit-recovery.md](./skills/poteto-mode/references/usage-limit-recovery.md) under the selected agent's `poteto-mode/references/`. Identical files pass even across revisions. If trial readiness returns a verified launcher, it has already run that launcher's `status` inspection. If the reference check fails or cannot run, Gatekeeper reports readiness and the gap, then takes no further action.

Keep a separate copy of local edits. Compare changed files with the source at Gatekeeper's revision. Restore missing or changed files from that revision only when you can preserve those edits. If you need different rules, leave the shortcut on hold. Run the status check again after repair.

Use `/gatekeeper check gate status` or `$gatekeeper check gate status` to check readiness and branch custody where available, without committing or publishing. The pilot is the default. Installing the shortcut leaves registration unchanged. The separate `/no-mistakes` skill belongs to upstream no-mistakes. See [gate readiness and direct checks](./docs/integration-build.md#check-no-mistakes-for-one-checkout).

For a disposable trial, give Gatekeeper the trusted absolute path to the launcher you want to check. For direct inspection and recovery without the shortcut, see the [local Gatekeeper package](./docs/integration-build.md#build-and-use-the-local-gatekeeper-package). Before approving activation or team policy, [check the trial's settings offline](./docs/gatekeeper.md).

For explicit run and recovery requests through the shortcut, [install the full suite](#install) in a fresh setup. To complete an existing installation, follow the selective installation, link repair and compatibility instructions above. Try `/gatekeeper run the gate to open this branch's PR` or `/gatekeeper recover the interrupted gate run`.

- To [switch this clone between NoMistakes and Gatekeeper](./docs/integration-build.md#switch-gates), ask `/gatekeeper` or `/setup-pstack` and name the gate you want. Switching requires the matching `setup-pstack` skill and your confirmation. It can discard local run history. A setup offer alone keeps the current gate.
- Recovery after a provider limit can require replacement agents. [Delegation](./skills/poteto-mode/references/delegation.md) uses [principle-guard-the-context-window](./skills/principle-guard-the-context-window/SKILL.md).

### upgrading a global installation

To add Gatekeeper globally, follow the [selective installation and link repair instructions](#install-gatekeeper) at user scope (`-g`). Keep locally edited skills out of bulk updates. After either a selective install or a full update, [check Gatekeeper status](#install-gatekeeper) to verify the installed references.

For an unmodified full-suite installation, use discovery to install new skills while updating the ones you already have.

```sh
npx skills@1.11.0 update -g --source mdsmithaustin/pstack --discover
```

plain `update -g` misses newly added skills, including `gatekeeper` if you have yet to install it. in a terminal, accept removal of `pstack-harness` and `make-bot-ui` only if they're unmodified copies from this source. noninteractive updates skip removal. in that case, after checking both copies, run `npx skills@1.11.0 remove -g pstack-harness make-bot-ui`.

If you installed PStack before Anyharness and Workshop were added, check that your agents can open both beside `setup-pstack`. Repair missing links as above. This example assumes both skills are absent from the shared directory and all three agents’ directories.

```sh
npx skills@1.11.0 add mdsmithaustin/pstack -g -s anyharness workshop -a claude-code codex grok --symlink
```

start a fresh session and rerun [`/setup-pstack`](#get-started) to review old model choices and refresh registered agents. setup compares your code search tools with the versions the installed skills recommend. it asks before updating older tools through their package manager and keeps newer working versions. if you have mise, setup can offer global pins for missing tools and tools mise manages. project pins still apply.

### tools

check the tools you need for your workflow:

- **python3.** runs agent registration, delegate briefs and the code search check. worktree cleanup needs Python 3.9 or later. Anyharness's Claude Code and Codex tool settings checks need Python 3.7 or later. Inspecting the Codex plan setting needs Python 3.11 or later. See [PStack Gatekeeper's preparation requirements](./docs/integration-build.md#prepare-and-activate).
- **bun.** runs the GitHub PR watcher and the merge gate. if the watcher cannot run, see the [`gh` status fallback in Babysit](./skills/poteto-mode/playbooks/babysit.md#babysit). PR recap can [run bun through npx](./skills/pr-recap/references/sketch.md#setup) to draw sketches, and node can run the attachment helper.
- **node.** a visual [Workshop](./skills/workshop/references/interactive-workshop.md) needs Node 22 or later. prepare the pinned editor and renderer once with `/setup-pstack` or [the preparation guide for the Mac and Linux releases and other targets](./docs/integration-build.md#prepare-workshop-before-going-offline). a text interview needs neither Node nor a prepared cache. its live Figma check uses the Codex CLI's signed-in Figma MCP connection, and local captures work without it. on native Windows, follow the [statechart instructions for Node](./skills/statechart/SKILL.md#run). on POSIX systems, the [statechart launcher](./skills/statechart/scripts/statechart) accepts a supported version of Node or Bun, or Deno 2.0 or newer.
- **gh.** the default CLI for opening, watching, and landing GitHub pull requests. the playbooks use the Origin CLI when it can resolve the repository.

notes by CLI. confirm discovery in your installed version:

- **hermes.** project skills require project trust. for global use, install into its native skills directory or add the shared `~/.agents/skills` directory to `skills.external_dirs`. the installer may skip a project hermes symlink when `.hermes` does not exist.
- **grok build.** it skips project skills in a folder it does not trust.

## get started

1. Run [`/setup-pstack`](./skills/setup-pstack/SKILL.md). It checks your harness settings and code search, creates a models file if needed and registers agents at user scope for installed copies of Claude Code and Codex. [Run setup again after updates](./docs/guide/01-setup.md#pick-your-models) to refresh the agents.
2. Give [`/poteto-mode`](./skills/poteto-mode/SKILL.md) a task and tell it where to stop. “Keep it local” stops at commits. For code changes in a repository with a github.com remote, Mode [defaults to a reviewable PR](./skills/poteto-mode/references/endpoint.md). Without a PR tool, it can still push a branch if permitted. Merging always needs your authorization.

```text
/poteto-mode Find out why the list scrolls while idle. Show me how to reproduce it and stop before editing.
```

New here? The [PStack guide](./docs/guide/README.md) walks you through a first real task, from setup and prompting through verification and overnight runs. Unsure which skill fits? Ask [`/poteto-help`](./skills/poteto-help/SKILL.md).

By default, roles inherit your session’s model. You can [choose a different model for a role](#make-it-yours).

Full setup checks the [offline Workshop cache](./docs/integration-build.md#prepare-workshop-before-going-offline) and the [PStack Gatekeeper pilot build](./docs/integration-build.md#check-no-mistakes-for-one-checkout), even outside Git. In a checkout it also checks gate registration. You choose what to prepare and confirm any gate change separately.

Before an attended run, `/poteto-mode` can offer [planning for a switch to Gatekeeper](./docs/integration-build.md#switch-gates) or a [managed build upgrade](./docs/integration-build.md#upgrade-or-roll-back). A gate change applies to this checkout and all linked worktrees. Choosing [don’t ask again](./skills/poteto-mode/references/wrapper-offers.md) mutes offers from both setup and Mode across those worktrees, even after updates. You can still request a gate change directly.

## usage

Poteto Mode picks from twenty-five playbooks and calls other skills as needed. You can decide how far to take the same task.

```text
/poteto-mode Fix the scroll drift. Show me the same idle list before and after. Keep the commits local.
```

<details>
<summary>the twenty-five playbooks</summary>

| playbook | for |
|---|---|
| [investigation](./skills/poteto-mode/playbooks/investigation.md) | a read-only question about current code or its history. how does x work, why was y built this way, are we sure. |
| [research](./skills/poteto-mode/playbooks/research.md) (port addition) | external, domain, or dependency evidence for a decision, with sources and explicit gaps. |
| [alignment](./skills/poteto-mode/playbooks/alignment.md) (port addition) | settle open questions with examples and return the brief to the calling playbook. |
| [code review](./skills/poteto-mode/playbooks/code-review.md) (port addition) | review someone else's pr, branch, or diff for design and correctness before it merges, with the review lens and no edits to their branch. |
| [bug fix](./skills/poteto-mode/playbooks/bug-fix.md) | reproduce a defect, root-cause it, and fix with runtime evidence. |
| [perf](./skills/poteto-mode/playbooks/perf-issue.md) | trace a measured slowness and improve it against a baseline. |
| [hillclimb](./skills/poteto-mode/playbooks/hillclimb.md) | sustained, scientific improvement of one metric against a target, looping hypotheses with before/after measurement and one commit per accepted win. |
| [runtime forensics](./skills/poteto-mode/playbooks/runtime-forensics.md) | diagnose a live symptom (leak, idle-cpu spin, glitch) from instrumentation. |
| [trace forensics](./skills/poteto-mode/playbooks/trace-forensics.md) | diagnose a captured profiling artifact (cpuprofile, trace, spindump, heap snapshot). |
| [feature](./skills/poteto-mode/playbooks/feature.md) | new or changed behavior, built from a named data shape. |
| [refactoring](./skills/poteto-mode/playbooks/refactoring.md) | a behavior-preserving change to structure or shape. |
| [prototype](./skills/poteto-mode/playbooks/prototype.md) | a requested throwaway prototype, or the smallest experiment for a decision that still needs a run. |
| [visual parity](./skills/poteto-mode/playbooks/visual-parity.md) | pixel-exact ui equivalence between two implementations. |
| [authoring a skill](./skills/poteto-mode/playbooks/authoring-a-skill.md) | writing or editing a SKILL.md. |
| [eval](./skills/poteto-mode/playbooks/eval.md) | test how a skill or prompt change affects agent behavior, blinded. |
| [babysit](./skills/poteto-mode/playbooks/babysit.md) | drive a pr or a stack to merge-ready: conflicts, review threads, ci. |
| [shipping](./skills/poteto-mode/playbooks/shipping.md) | independently verify a green stack, then land the contiguous verified run bottom-up through github by default or origin when available. |
| [autonomous run](./skills/poteto-mode/playbooks/autonomous-run.md) | drive a long task to completion without stopping. |
| [autopilot-full](./skills/poteto-mode/playbooks/autopilot-full.md) | run independent prs to merged with one owner per pr. a swarm verifies each code-ready head. the playbook defines when later changes need another check. |
| [autopilot-stack](./skills/poteto-mode/playbooks/autopilot-stack.md) | autopilot-full without the merge. build and verify prs for the operator to review and land, stacking a pr only on a pr it builds on. |
| [session pickup](./skills/poteto-mode/playbooks/session-pickup.md) | resume or take over a prior agent's in-flight work. |
| [pause safely](./skills/poteto-mode/playbooks/pause-safely.md) | suspend in-flight work cleanly so it can be resumed later. |
| [multi-phase plan](./skills/poteto-mode/playbooks/multi-phase-plan.md) | a plan for work that spans phases or stacked PRs. execution waits for your go-ahead. |
| [worktree cleanup](./skills/poteto-mode/playbooks/worktree-cleanup.md) | reclaim disk by pruning merged or abandoned worktrees and stale ios simulators, with private review of uncommitted edits in your own terminal. |
| [opening a pr](./skills/poteto-mode/playbooks/opening-a-pr.md) | open a ready pr from small ordered commits with a conventional commits title when the matched playbook produces a pr. |

</details>

Mode records the endpoint in its [worklist](./skills/poteto-mode/SKILL.md#playbooks), tracks the steps of the [playbook](./skills/poteto-mode/playbooks/) and explains any skipped steps. The [reply](./skills/poteto-mode/SKILL.md#writing-the-reply) leads with what changed for you.

[`/poteto-mode`](./skills/poteto-mode/SKILL.md) stays on for the conversation until you opt out. each deliverable is a task with its own playbook and worklist. a request that comes after a task's reply starts a new task, even a short follow-up, and the lead opens the new worklist before it reads code. implementation goes to a delegate by default. the [spawn rule](./skills/poteto-mode/references/delegation.md#delegate-a-playbook-unit) lists the three cases the lead keeps. the [design target](./evals/framework.md#lead-model-floor-and-subtraction) is for a mid-tier model at medium effort to lead every playbook. no evaluation here has established that yet.

after compaction or truncation, the mode's [recovery procedure](./skills/poteto-mode/references/recovery.md) tells the agent to find its place in the worklist and reload the mode and the current playbook before it acts. leads do not always do this. in the [live follow-up runs](./evals/promises/results/2026-12-17-feature-followups.md), the Codex lead reopened the playbook and worklist on each task, and the Sonnet lead on Claude Code skipped the playbook read on the second task and opened no new worklist after compaction. if the mode stops applying, type `/poteto-mode` again.

Before leaving a task [running overnight](./docs/guide/07-overnight.md#earn-the-trust-before-the-loop), watch the agent verify a similar change. Give it a way to check the result and tell it when to stop.

## skills

[`/poteto-mode`](./skills/poteto-mode/SKILL.md) runs most of these for you when a step needs them (`how`, `why`, `architect`, `arena`, `swarm`, `interrogate`, `deslop`, `unslop`, `no-comments`, `technical-writing`, `poteto-tdd`, and the principles). the table below is for when you want one directly. on claude code and codex, most skills load only when you type their name or another pstack skill calls them. [`/poteto-help`](./skills/poteto-help/SKILL.md#fix-a-run-that-went-wrong) lists the few that also load from your words.

```
/how do we cancel runs? do we have an n+1 when we look up every run to cancel?
```

```
/interrogate review this pr.
```

<details>
<summary>all skills</summary>

| skill | use it when |
|---|---|
| [`/poteto-mode`](./skills/poteto-mode/SKILL.md) | default entry point for any non-trivial task. |
| [`/poteto-help`](./skills/poteto-help/SKILL.md) | you're new to pstack, or unsure which skill, playbook, or principle fits. finds out what you're trying to do, answers that part, and hands you a prompt to type. it doesn't load from its description, so type `/poteto-help`. |
| [`/in-your-own-words`](./skills/in-your-own-words/SKILL.md) | you want the agent to play back your goal and the problem before it starts. |
| [`/sharpen`](./skills/sharpen/SKILL.md) | you want a prompt made deeper, not bigger, before you send it. hands back the rewritten prompt, which asks for a design recommendation from existing evidence or sketches and the smallest experiment only if needed, and leaves product and preference choices to you. doesn't do the task. |
| [`/reframe`](./skills/reframe/SKILL.md) | you need the right terms to describe what you're building. rewrites your description using those terms. |
| [`/how`](./skills/how/SKILL.md) | you want a walkthrough of how a subsystem works. |
| [`/why`](./skills/why/SKILL.md) | you want to know why something was built this way. discovers available MCPs at run time and queries each evidence category in parallel (source control, issue tracker, long-form docs, real-time chat, infra observability, error tracking, analytics warehouse). |
| [`/recall`](./skills/recall/SKILL.md) | you're starting or resuming work and want your recent context on a topic rebuilt from your own chat history and the shared record, handed back as a tight current-state brief. |
| [`/ketchup`](./skills/ketchup/SKILL.md) | you want what changed in this chat since your last message, in plain words and small visuals, with every item waiting on you listed and decidable from the reply alone, even when that makes the reply long. |
| [`/ketchup-video`](./skills/ketchup-video/SKILL.md) | you want the `/ketchup` catch-up as a short subtitled video of slides, with the calls waiting on you as text under it. |
| [`/blast-radius`](./skills/blast-radius/SKILL.md) | you have a small-looking change and want to know what else it could break, with the one fact it's safe because of proven by running code, not asserted. |
| [`/architect`](./skills/architect/SKILL.md) | you want to compare two designs for the types, signatures, and module boundaries before writing code. |
| [`/arena`](./skills/arena/SKILL.md) | you want N parallel attempts at the same thing, then to grab the best parts of each. |
| [`/swarm`](./skills/swarm/SKILL.md) | you want N parallel workers across different slices or races, then one aggregated report. |
| [`/interrogate`](./skills/interrogate/SKILL.md) | you have a diff and want adversaries to try to break it, on different models once you assign them, keeping only findings a run proves. |
| [`/automate-me`](./skills/automate-me/SKILL.md) | you want your own `-mode` skill, drafted from how you've actually worked. |
| [`/setup-pstack`](./skills/setup-pstack/SKILL.md) | [get started](#get-started) or recheck dependencies after a skills update. |
| [`/anyharness`](./skills/anyharness/SKILL.md) | (port addition) check each harness’s tools and the model assigned to each role. In Codex, type `$anyharness`. |
| [`/gatekeeper`](./skills/gatekeeper/SKILL.md) | (port addition) check, run or recover the current branch's gate, or [switch gates](./docs/integration-build.md#switch-gates). See [installation requirements](#install-gatekeeper). |
| [`/workshop`](./skills/workshop/SKILL.md) | (port addition) compare options for an idea or spec and record decisions in a brief. |
| [`/reflect`](./skills/reflect/SKILL.md) | a long task landed and you want the recipe captured as a skill edit. |
| [`/correct`](./skills/correct/SKILL.md) | you keep correcting agents for the same mistakes. mines history for mistake classes and fixes each at the highest level that works, from architecture down to docs. |
| [`/no-prose`](./skills/no-prose/SKILL.md) | you want to trim agent instructions while keeping safeguards in place. ask for an audit only to see proposed changes without editing files. |
| [`/poteto-teach`](./skills/poteto-teach/SKILL.md) | you want to actually understand a change or subsystem, not just have it summarized. runs how + why and weaves one plain explanation, built up diagram by diagram. |
| [`/poteto-tdd`](./skills/poteto-tdd/SKILL.md) | you're fixing a bug and there's a cheap local test path. write the failing test first, then the fix. |
| [`/benchmark-checklist`](./skills/benchmark-checklist/SKILL.md) | you ran a benchmark or measured a speedup or regression. vets the number (limiter, tuning, errors, repeat runs, end-to-end relevance) before you report or act on it. |
| [`/no-comments`](./skills/no-comments/SKILL.md) | strip comments before review; spawns Comment Sicko, fixes accepted findings, offers encodings for claimed constraints. |
| [`/pr-recap`](./skills/pr-recap/SKILL.md) | (port addition) you opened or pushed to a pull request and want its reviewers to see the story first. posts one comment: why and what, one hand-drawn sketch of the changed mechanism, and what the PR does not prove. see [sketch setup](./skills/pr-recap/references/sketch.md#setup) and [credits](./skills/pr-recap/CREDITS.md). |
| [`/deslop`](./skills/deslop/SKILL.md) | (port addition) you're about to commit and the diff reads padded. removes narrating comments, dead paths, one-caller wrappers, and unrelated edits from the changed hunks, then reruns the touched tests. code only; `/unslop` is for prose. |
| [`/typescript-best-practices`](./skills/typescript-best-practices/SKILL.md) | you're reading or editing typescript. grounds the type-system-discipline principle in syntax. |
| [`/figure-it-out`](./skills/figure-it-out/SKILL.md) | designs an auditable playbook for the task. see when the mode calls it in the [playbook triggers](./skills/poteto-mode/SKILL.md#playbooks). |
| [`/show-me-your-work`](./skills/show-me-your-work/SKILL.md) | you want a reviewable decision trail. owns the logging and evidence-retention rules. |
| [`/create-verification-skill`](./skills/create-verification-skill/SKILL.md) | your project has no scripted way to prove app behavior. generates a project-local verify skill with a feature map, for any language or platform. |
| [`/maintain-verification-skill`](./skills/maintain-verification-skill/SKILL.md) | your verify skill's feature map has drifted from the app. source wave + one live pass, at most one PR of proven corrections. |
| [`/create-formal-verification-skill`](./skills/create-formal-verification-skill/SKILL.md) | tests can't reach the case that breaks a race, retry, state machine, parser, or unsafe code. verifies one property with the tool that fits and generates a project-local skill to recheck it on every change. |
| [`/maintain-formal-verification-skill`](./skills/maintain-formal-verification-skill/SKILL.md) | code your formal verification covers has changed since it was last checked. updates the model, harness, or properties to match the code, reruns, and says whether each failure is drift in the verification or a bug in the code. |
| [`/statechart`](./skills/statechart/SKILL.md) | someone who owns the behavior or proof needs to see it, not read a spec. checks a tla+ model or a lean 4 proof, draws it as mermaid, marks rule breaks ([marking rules](./skills/statechart/SKILL.md#read-the-tla-report)) and unproven gaps, and gives the shortest path to each one. |
| [`/spec-probes`](./skills/spec-probes/SKILL.md) | (port addition) you're writing or revising a spec, deriving acceptance tests, or committing code built from a spec. probes requirement edges and checks formatted values and rejections against the spec. |
| [`/verify-commands`](./skills/verify-commands/SKILL.md) | (port addition) you're writing or reviewing a completion check, or reporting an upgrade, deployment, migration, or install as successful. catches the shapes that pass green while measuring nothing. |
| [`/documentation-impact`](./skills/documentation-impact/SKILL.md) | (port addition) a change may affect user, operator, or developer instructions. updates affected docs or independently reviews them, including an evidenced no-change result. |
| [`/runtime-probes`](./skills/runtime-probes/SKILL.md) | (port addition) you want a live product, feature, or pr probed for unreported defects, or a source-grounded probe handoff while its target is unavailable. only findings a real caller can reach get promoted. |
| [`/unslop`](./skills/unslop/SKILL.md) | you're cleaning up writing. removes AI tells. |
| [`/bro`](./skills/bro/SKILL.md) | you want the last message restated in plain human language, no jargon. |
| [`/technical-writing`](./skills/technical-writing/SKILL.md) | layered doc standard (Diátaxis + Google developer style + STE + Global English) for docs, RFCs, readmes, PR descriptions, commit messages. |

</details>

### examples

You can start with `/poteto-mode` or call a skill directly.

<details>
<summary>all the examples</summary>

```
bug fix:           /poteto-mode this pr has a subtle bug where the scroll drifts every 750ms even
                   when idle. repro first, then fix and verify.
perf:              /poteto-mode a big list takes a second or two to load even though we virtualize.
                   run a cpu trace and tell me why.
feature:           /poteto-mode build a small feature behind a feature flag. verify it really works.
prototype:         /poteto-mode build two prototypes of the markdown renderer so we can compare.
                   spawn an agent for each.
multi-phase:       /poteto-mode open source these skills as a plugin. nothing internal leaks, work
                   in a temp dir, show me the dependency graph first.
overnight run:     /poteto-mode get this stack ready for review by morning. investigate any
                   failing checks and report what’s still blocked. leave merging to me.
babysit:           /poteto-mode check on pr 123. anything outstanding?
visual parity:     /poteto-mode the row spacing is too tall when this flag is on. the second image
                   is correct. repro and fix until it matches.
figure it out:     /poteto-mode i'm stepping away. migrate every caller from the synchronous store
                   to the new async one, keeping behavior identical. i want to trust it was done
                   right when i'm back.
how:               /how do we cancel runs? do we have an n+1 when we look up every run to cancel?
why:               /why is this feature flag not on yet?
architect:         design this instrumentation to be high signal with no false positives. /architect
                   this first.
arena:             /arena take my prompt to the arena verbatim. i want to compare their proposals
                   with yours.
swarm:             /swarm check every package under packages/ against its check.sh. one worker per
                   package. one report.
interrogate:       /interrogate review this pr.
tdd:               /poteto-tdd implement
deslop:            deslop it before i commit
unslop:            can we unslop and tighten the new changes?
pr-recap:          recap pr 123 for the reviewers
reflect:           /reflect that took too long. capture what we learned so the next run doesn't
                   repeat it.
correct:           /correct
no-prose:          /no-prose
show-me-your-work: /show-me-your-work keep a decision trail i can review when i'm back.
automate-me:       /automate-me
help:              /poteto-help which skill should i use to review this branch?
```

</details>

## delegated work

pstack ships three named agents.

- [`poteto-agent`](./agents/poteto-agent.md) does one unit of a playbook step for the main conversation, which runs `/poteto-mode` and owns the plan. It pushes a branch or opens a PR only when its brief says to, and is never resumed across phases.
- [Comment Sicko](./agents/comment-sicko.md) reviews comments, usually through [`/no-comments`](./skills/no-comments/SKILL.md). It edits scoped comments and reports code that should be refactored. It does not write application code.
- [Trail reviewer](./agents/trail-reviewer.md) independently reviews a change or decision trail without editing it.

[`/setup-pstack`](./skills/setup-pstack/SKILL.md) registers the agents on Claude Code and Codex. When a named PStack agent is unavailable, the calling skill supplies its persona for the default agent's [standalone brief](./skills/anyharness/references/harness-adapter.md#standalone-delegate-briefs).

## principles

PStack includes twenty-four principles, each with its own skill. [Poteto Mode](./skills/poteto-mode/SKILL.md#principles) lists the conditions that call for them. When a principle shapes a decision, the agent should [name the choice it changed](./skills/poteto-mode/SKILL.md#writing-the-reply). In our [naming trials](./evals/promises/results/2026-12-17-principle-use.md), agents also chose the expected name without invoking Mode. We couldn’t tell whether the principle influenced that choice.

<details>
<summary>all twenty-four principles</summary>

| principle | group | rule |
|---|---|---|
| [laziness-protocol](./skills/principle-laziness-protocol/SKILL.md) | core | Bias toward deletion and simplicity in the resulting design. |
| [foundational-thinking](./skills/principle-foundational-thinking/SKILL.md) | core | Apply before writing logic: choosing core types and data structures, sequencing scaffold-vs-feature work, asking what concurrent actors share. Get the data structures right so downstream code becomes obvious. |
| [redesign-from-first-principles](./skills/principle-redesign-from-first-principles/SKILL.md) | core | Consider the new requirement from day one. Keep a design that already fits and preserve unchanged behavior. |
| [attack-the-premise](./skills/principle-attack-the-premise/SKILL.md) | core | Apply when two or more fixes that share one premise have failed the same gate. Write the premise down and test it directly before you write another fix that assumes it. |
| [subtract-before-you-add](./skills/principle-subtract-before-you-add/SKILL.md) | core | Remove dead weight in the code you change. Leave it easier for the next person or agent to maintain. |
| [minimize-reader-load](./skills/principle-minimize-reader-load/SKILL.md) | core | Count layers between question and answer, and hidden state in the reader's head; collapse one-caller wrappers and shrink mutable scope. |
| [outcome-oriented-execution](./skills/principle-outcome-oriented-execution/SKILL.md) | core | Apply during planned rewrites and migrations with explicit phase boundaries. Converge on the target architecture; don't preserve smooth intermediate states with throwaway compatibility code. |
| [experience-first](./skills/principle-experience-first/SKILL.md) | core | Choose user delight over implementation convenience; ship fewer polished features over more rough ones. |
| [exhaust-the-design-space](./skills/principle-exhaust-the-design-space/SKILL.md) | core | Compare sketches of viable approaches. Prototype what a sketch cannot settle. |
| [build-the-lever](./skills/principle-build-the-lever/SKILL.md) | core | Reuse existing tools. Automate when the work saved or risk reduced justifies building and maintaining a tool. Keep what others need to repeat or recover expensive work. |
| [model-the-domain](./skills/principle-model-the-domain/SKILL.md) | architecture | Encode the domain in a structure instead of scattered conditionals. |
| [boundary-discipline](./skills/principle-boundary-discipline/SKILL.md) | architecture | Concentrate guards at system boundaries (CLI, config, network, external APIs); trust internal types and keep business logic in pure functions. |
| [type-system-discipline](./skills/principle-type-system-discipline/SKILL.md) | architecture | Make illegal states unrepresentable, brand semantic primitives, parse external data at boundaries, refuse to lie to the compiler, exhaust variants, derive from authoritative schemas. |
| [make-operations-idempotent](./skills/principle-make-operations-idempotent/SKILL.md) | architecture | Converge to the same end state regardless of partial prior runs. |
| [migrate-callers-then-delete-legacy-apis](./skills/principle-migrate-callers-then-delete-legacy-apis/SKILL.md) | architecture | Migrate callers and delete the old API in the same wave instead of preserving compatibility layers. |
| [separate-before-serializing-shared-state](./skills/principle-separate-before-serializing-shared-state/SKILL.md) | architecture | Eliminate the sharing first; serialize structurally only when one shared writer is a real invariant. |
| [prove-it-works](./skills/principle-prove-it-works/SKILL.md) | verification | Apply after completing a task, before declaring done. Check the result directly. Run the feature, read the actual value or inspect the diff. |
| [fix-root-causes](./skills/principle-fix-root-causes/SKILL.md) | verification | Trace each symptom back to the first place the system went wrong and fix it there. A guard is a fix only when the state it handles is legitimate. |
| [sequence-verifiable-units](./skills/principle-sequence-verifiable-units/SKILL.md) | verification | Apply to multi-step work (sweeps, migrations, runs of similar edits) and to how you stack commits and PRs. Break work into small units that each end in a verifiable state, check each before the next, and order delivery so the sequence proves itself to a reviewer. |
| [test-behavior-not-implementation](./skills/principle-test-behavior-not-implementation/SKILL.md) | verification | Apply when you write, change, or keep a test. Assert what the code's users can observe, so the test fails when that behavior breaks and keeps passing when only the internals change. |
| [explain-the-number](./skills/principle-explain-the-number/SKILL.md) | verification | Apply before you measure, and before you trust, report, or act on a number you measured: a speedup, a regression, a throughput, a latency, or an eval result. Find what limits it, and rule out that it measured something other than the work you think. |
| [guard-the-context-window](./skills/principle-guard-the-context-window/SKILL.md) | delegation | Route bulk to subagents; keep summaries in the main thread, not raw payloads. |
| [never-block-on-the-human](./skills/principle-never-block-on-the-human/SKILL.md) | delegation | Proceed, present the result, let the human course-correct after the fact. For irreversible actions, follow [authorization](./skills/poteto-mode/references/authorization.md). |
| [encode-lessons-in-structure](./skills/principle-encode-lessons-in-structure/SKILL.md) | meta | Find the cause of repeated corrections. Add enforcement when the risk or cost of another miss warrants it. |

</details>

## differences from upstream

upstream leans on cursor-only pieces. this port swaps them for self-contained equivalents:

- `/deslop` (upstream's `cursor-team-kit`) → the port-owned [`/deslop`](./skills/deslop/SKILL.md) skill. its rules draw on three MIT-licensed skill sets, credited in [`skills/deslop/CREDITS.md`](./skills/deslop/CREDITS.md).
- `control-cli` / `control-ui` (also `cursor-team-kit`) → the project-local `verify-<app>` skill generated by [`/create-verification-skill`](./skills/create-verification-skill/SKILL.md).
- cursor's built-in `/create-skill` → the [authoring-a-skill playbook](./skills/poteto-mode/playbooks/authoring-a-skill.md). if your CLI ships a built-in `/babysit`, the [babysit playbook](./skills/poteto-mode/playbooks/babysit.md) supersedes it for pr-status requests.
- upstream's `disable-model-invocation` flag → each gated skill also ships `agents/openai.yaml` with `policy.allow_implicit_invocation: false` for Codex.

[PORTING.md](./PORTING.md) has the full substitution map.

## make it yours

If you want to review a plan first, ask `/poteto-mode` to [plan a multi-phase change](./skills/poteto-mode/playbooks/multi-phase-plan.md) and stop before implementation.

[`/automate-me`](./skills/automate-me/SKILL.md) reviews recent conversations in this workspace and asks which habits to keep. It drafts a personal `<your-name>-mode` skill alongside `poteto-mode`.

If you used `pstack-models.md`, run `/setup-pstack` to [review your existing roles](./docs/guide/01-setup.md#model-settings).

To check your settings, type `$anyharness` in Codex or [`/anyharness`](./skills/anyharness/SKILL.md) in Claude Code. The Claude Code and Codex tool checks report only the requested flag names and their status (`on`, `off`, or `unknown`). A check reports `unknown` if it cannot determine the flag's status, for example because a settings file is malformed or unreadable. If the home directory cannot be resolved, Anyharness still checks Claude Code's project settings and Codex's feature flags for the installed CLIs. If you have no user models file, setup creates `~/.agents/anyharness-models.md` with `default: inherit-parent` for each installed harness. Arena skips the independent judge when every available judge uses the lead’s model.

To use Sonnet for short, read-only checks in Claude Code on one project, add the following to that project’s `.agents/anyharness-models.md`.

```md
## claude-code
routine: sonnet@medium
```

The adapter checks the project file before the user file. See the [role lookup rules](./skills/anyharness/references/harness-adapter.md#2-find-the-roles-line) and [example settings](./skills/anyharness/examples/anyharness-models.md).

## automations

pstack also ships a dormant [benny automation pack](./automations/benny/). benny triages slack issue reports, then reproduces confirmed bugs with real ui evidence and may prepare a small draft fix. its files are not registered as slash skills.

to set it up, point your agent at [`FOR_AGENTS.md`](./automations/benny/FOR_AGENTS.md). setup copies the pack into the target repository at `.agents/automations/benny/`, enables pstack there for shared skills, and keeps user configuration outside the copied pack. benny needs a scheduled agent runner (claude code scheduled agents, or any cron-driven job that invokes your CLI).

## contributor checks

Only collaborators can open pull requests in this repository. You can fork PStack to adapt it for your own use. [CONTRIBUTING.md](./CONTRIBUTING.md#contributor-checks) covers local checks, Git hooks and CI.

## license

MIT
