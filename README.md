# pstack

You should be able to hand an agent a task and trust it to solve the right problem, meet your standards for quality and stop where you agreed.

Start with an idea, an issue or a spec you already have. You decide how much to settle up front. A brief can capture what matters to you and what you’re leaving to the agent. You don’t need to write a technical spec.

## How PStack earns trust

[Poteto Mode](./skills/poteto-mode/SKILL.md) coordinates the skills and agents that do the work. The [smallest loop](./docs/guide/README.md#how-pstack-earns-trust) takes one task from your intent to an [agreed endpoint](./skills/poteto-mode/references/endpoint.md). That might be an answer backed by evidence, a local fix or a pull request ready for review. When loops run in parallel or inside a larger task, the agent still has to check the combined result.

```mermaid
flowchart TD
    accTitle: How PStack earns trust
    accDescr: You set the goal, the limits and where to stop. Poteto Mode brings principles, a playbook, skills and agents together to check the result against your intent and standards before stopping at the agreed endpoint.
    P["Principles<br/>Your taste in practice"] --- M
    H(["Your intent<br/>Goal, limits and endpoint"]) <--> M("/poteto-mode<br/>Keep the work aligned")
    B["Playbook<br/>Minimum rigor"] --- M
    M <--> S["Skills and agents<br/>Design, build and verify"]
    M --> E{"Does the work meet<br/>your goal and standards?"}
    E -->|Not yet| M
    E -->|Evidence confirms it| A(["Agreed endpoint<br/>Result and evidence"])
    classDef mode fill:#193655,color:#ffffff,stroke:#6386ac,stroke-width:2px
    classDef human fill:#d7f4e9,color:#123e37,stroke:#358879
    classDef guide fill:#fff0d6,color:#553407,stroke:#bd863f
    class M mode
    class H,A human
    class P,B guide
```

- **[Principles](./docs/guide/08-principles.md)** guide judgment across tasks. They give the agent a way to apply your taste within your constraints. Taste is craft, attention to detail and care for how the work makes someone feel. Sometimes that means leaving out an unnecessary step.
- **[Playbooks](./docs/guide/02-poteto-mode.md)** set the minimum rigor for a task. Their steps protect your intent through design, implementation and verification. The agent can go further within the limits you set.

When a principle shapes a decision, the agent should [explain the choice](./skills/poteto-mode/SKILL.md#writing-the-reply) and show how it checked the result. Consider this request.

> When I open **More** on a second row, the first menu stays open. Fix it locally so I can try it before we push.

Making you close the first menu yourself would satisfy a “one menu at a time” rule and still get in your way. Applying [Experience First](./skills/principle-experience-first/SKILL.md) here means letting you switch rows in one action and keeping keyboard focus on the row you chose.

The [bug fix playbook](./skills/poteto-mode/playbooks/bug-fix.md) calls for reproducing the problem and verifying the fix where it happened. Here the agent should show the same two-row sequence before and after the fix, using both mouse and keyboard, then leave the commits local for you to try.

## About this port

This independent community port adapts [Poteto's Cursor plugin](https://github.com/cursor/plugins/tree/main/pstack) for [six harnesses](#what-this-port-adds) and installs with [`npx skills`](https://skills.sh). We aim to stay in sync with upstream. Poteto is unaffiliated with this port and does not maintain or endorse it. See [what changed](./PORTING.md) and [how we evaluate the work](./evals/framework.md).

This README mixes Poteto’s original writing with our edits. We wrote some of the first-person lines below, including parts of the introduction.

i'm [poteto](https://x.com/poteto). i'm not a president or ceo, but i've worked with millions of lines of code at Meta, Netflix, and Cursor. i'm also on the react core team where i help build and maintain react compiler.

there's a growing sense that ai writes too much slop code. i agree. i don't want to ship like a team of twenty slop artists. throughput without quality is not a goal i aspire to. if you want to go fast, go deep first. 

**pstack is my answer.** these are the same skills i use every day to ship high quality code. this turns your coding agent into a real engineering team. the goal is not to maximize loc, in fact it's the opposite. pstack helps you write less, but higher quality code.

**pstack gives you fearless parallelism.** when you can go deep on one agent and trust it to write good, verifiable code, you can truly parallelize with confidence. start multiple agents up with `poteto-mode` and trust that they'll apply rigorous engineering principles to their work.

**every frontier model has its strengths and weaknesses.** use any model with pstack. in fact, many of my skills use multi-model workflows to take advantage of each model's unique strengths (a fresh install runs every role on your session's model. assign other models to roles in [make it yours](#make-it-yours). until you do, arena skips its cross-judge and interrogate counts its adversaries as one model).

fork it. improve it. make it yours. PRs are welcome! 

## what this port adds

Upstream pstack is a Cursor plugin. This port keeps Poteto's workflows and goes further in six places. [PORTING.md](./PORTING.md) records every change.

- **Six harnesses.** [Anyharness](./skills/anyharness/SKILL.md) keeps one models file and one [adapter](./skills/anyharness/references/harness-adapter.md) for Claude Code, Codex, Grok Build, fx, Hermes and pi. Our [live trials](./evals/promises/README.md#harness-coverage) span all six, from a single Workshop request to multi-step coding tasks.
- **Other additions.** [`/deslop`](./skills/deslop/SKILL.md), [`/pr-recap`](./skills/pr-recap/SKILL.md), [`/documentation-impact`](./skills/documentation-impact/SKILL.md), [`/verify-commands`](./skills/verify-commands/SKILL.md), [`/spec-probes`](./skills/spec-probes/SKILL.md), and [`/runtime-probes`](./skills/runtime-probes/SKILL.md).
- **Additional playbooks.** [Alignment](./skills/poteto-mode/playbooks/alignment.md) turns open questions into a working brief. [Research](./skills/poteto-mode/playbooks/research.md) gathers outside evidence for a decision. [Code review](./skills/poteto-mode/playbooks/code-review.md) reviews someone else's branch without editing it.
- **[Workshop](./skills/workshop/SKILL.md)** lets you compare outcomes, record disagreements and bring a draft back to Alignment for review.
- **Shipping.** [Babysit](./skills/poteto-mode/playbooks/babysit.md) follows review feedback and checks. [Shipping](./skills/poteto-mode/playbooks/shipping.md) verifies a stack before landing it. Set the [endpoint](./skills/poteto-mode/references/endpoint.md) to tell the agent where to stop.
- **Promises that are tracked.** Each sentence in the [guide](./docs/guide/README.md) that promises a behavior is tracked in a [ledger](./evals/promises/README.md), and each tracked claim names a static, script, install, or live check. A named check is not a passing run. Most live checks have [no current run recorded](./evals/promises/README.md#keep-live-evidence-aligned-with-changes), and the [evaluation contract](./evals/framework.md) says what is still unmeasured.

## install

```bash
npx skills add mdsmithaustin/pstack
```

pick the targets you use at the prompt, including `hermes-agent` for hermes. `-g` installs user-level instead of per-project.

### upgrading a global installation

use discovery to install new skills while updating the ones you already have.

```sh
npx skills@1.11.0 update -g --source mdsmithaustin/pstack --discover
```

plain `update -g` misses `anyharness` and `workshop`. in a terminal, accept removal of `pstack-harness` and `make-bot-ui` only if they're unmodified copies from this source. noninteractive updates skip removal. in that case, after checking both copies, run `npx skills@1.11.0 remove -g pstack-harness make-bot-ui`.

check that your agents can open both new skills beside `setup-pstack`. if links are missing, add the two skills for the agents you use. this example targets Claude Code, Codex and Grok Build.

```sh
npx skills@1.11.0 add mdsmithaustin/pstack -g -s anyharness workshop -a claude-code codex grok --symlink
```

start a fresh session and run `/setup-pstack` to review old model choices and refresh registered agents.

### tools

check the tools you need for your workflow:

- **python3.** runs agent registration, delegate briefs and the code search check. the optional [no-mistakes gate](./skills/setup-pstack/references/managed-no-mistakes.md) builds a private binary, which also needs Python 3.12 or later, git, curl, a Go toolchain and network access.
- **bun.** runs the GitHub PR watcher and the merge gate. if the watcher cannot run, see the [`gh` status fallback in Babysit](./skills/poteto-mode/playbooks/babysit.md#babysit). PR recap can [run bun through npx](./skills/pr-recap/references/sketch.md#setup) to draw sketches, and node can run the attachment helper.
- **node.** a visual [Workshop](./skills/workshop/references/interactive-workshop.md) needs Node 22 or later. it uses npm on first launch unless `/setup-pstack` already prepared the pinned editor and renderer. a text interview needs neither. its live Figma check uses the Codex CLI's signed-in Figma MCP connection, and local captures work without it. on native Windows, follow the [statechart instructions for Node](./skills/statechart/SKILL.md#run). on POSIX systems, the [statechart launcher](./skills/statechart/scripts/statechart) accepts a supported version of Node or Bun, or Deno 2.0 or newer.
- **gh.** the default CLI for opening, watching, and landing GitHub pull requests. the playbooks use the Origin CLI when it can resolve the repository.

notes by CLI. confirm discovery in your installed version:

- **hermes.** project skills require project trust. for global use, install into its native skills directory or add the shared `~/.agents/skills` directory to `skills.external_dirs`. the installer may skip a project hermes symlink when `.hermes` does not exist.
- **grok build.** it skips project skills in a folder it does not trust.

## get started

two steps:

1. run [`/setup-pstack`](./skills/setup-pstack/SKILL.md). it creates the models file if you have none, checks your harness settings, registers agents for Claude Code and Codex, and checks local code search. it also offers to prepare Workshop for offline use and to check a no-mistakes gate for the checkout.
2. use [`/poteto-mode`](./skills/poteto-mode/SKILL.md) whenever you're doing anything that requires rigor.

new here? the [pstack guide](./docs/guide/README.md) walks you through a first real task, from setup and prompting through verification and overnight runs. stuck, or unsure which skill fits? ask [`/poteto-help`](./skills/poteto-help/SKILL.md).

a fresh install runs every role on your session's model. to choose a different model for a particular role, see [make it yours](#make-it-yours).

## usage

use [`/poteto-mode`](./skills/poteto-mode/SKILL.md) at the start of a task. it reads your request, picks from a set of playbooks, and runs the other skills as the steps need them.

### just use [`/poteto-mode`](./skills/poteto-mode/SKILL.md)

this skill is the main shortcut. i use it whenever i need the agent to do rigorous engineering work. it comes with twenty-five playbooks:

```
/poteto-mode this pr has a subtle bug where the scroll drifts every 750ms even when idle. repro
first, then fix and verify.
```

```
/poteto-mode i'm going to bed. land the stack even if ci flakes. i want everything merged by
morning.
```

<details>
<summary>the twenty-five playbooks</summary>

| playbook | for |
|---|---|
| [investigation](./skills/poteto-mode/playbooks/investigation.md) | a read-only question about current code or its history. how does x work, why was y built this way, are we sure. |
| [research](./skills/poteto-mode/playbooks/research.md) (port addition) | external, domain, or dependency evidence for a decision, with sources and explicit gaps. |
| [alignment](./skills/poteto-mode/playbooks/alignment.md) | settle open questions with examples and return the brief to the calling playbook. |
| [code review](./skills/poteto-mode/playbooks/code-review.md) (port addition) | review someone else's pr, branch, or diff for design and correctness before it merges, with the review lens and no edits to their branch. |
| [bug fix](./skills/poteto-mode/playbooks/bug-fix.md) | reproduce a defect, root-cause it, and fix with runtime evidence. |
| [perf](./skills/poteto-mode/playbooks/perf-issue.md) | trace a measured slowness and improve it against a baseline. |
| [hillclimb](./skills/poteto-mode/playbooks/hillclimb.md) | sustained, scientific improvement of one metric against a target, looping hypotheses with before/after measurement and one commit per accepted win. |
| [runtime forensics](./skills/poteto-mode/playbooks/runtime-forensics.md) | diagnose a live symptom (leak, idle-cpu spin, glitch) from instrumentation. |
| [trace forensics](./skills/poteto-mode/playbooks/trace-forensics.md) | diagnose a captured profiling artifact (cpuprofile, trace, spindump, heap snapshot). |
| [feature](./skills/poteto-mode/playbooks/feature.md) | new or changed behavior, built from a named data shape. |
| [refactoring](./skills/poteto-mode/playbooks/refactoring.md) | a behavior-preserving change to structure or shape. |
| [prototype](./skills/poteto-mode/playbooks/prototype.md) | a throwaway sketch to make a design or behavioral decision cheaply, or to settle an empirical fork by observing it. |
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
| [worktree cleanup](./skills/poteto-mode/playbooks/worktree-cleanup.md) | reclaim disk by pruning merged or abandoned worktrees and stale ios simulators, safety-gated. |
| [opening a pr](./skills/poteto-mode/playbooks/opening-a-pr.md) | open a ready pr from small ordered commits with a conventional commits title and a briefing-style body, when the matched playbook produces a pr. |

</details>

when invoked it:

1. matches your task to a [playbook](./skills/poteto-mode/playbooks/) and tracks progress under the mode's [worklist and completion rules](./skills/poteto-mode/SKILL.md#playbooks).
2. shows where work will stop. you can ask for a plan, local commits, a pushed branch or a pull request. the [endpoint rules](./skills/poteto-mode/references/endpoint.md) cover the defaults.
3. follows the playbook steps and records why it skipped any step.
4. leads with what changed for you and follows the mode's [writing rules](./skills/poteto-mode/SKILL.md#writing-the-reply).

[`/poteto-mode`](./skills/poteto-mode/SKILL.md) stays on for the conversation until you opt out. each deliverable is a task with its own playbook and worklist. a request that comes after a task's reply starts a new task, even a short follow-up, and the lead opens the new worklist before it reads code. implementation goes to a delegate by default. the [spawn rule](./skills/poteto-mode/references/delegation.md#delegate-a-playbook-unit) lists the three cases the lead keeps. the [design target](./evals/framework.md#lead-model-floor-and-subtraction) is for a mid-tier model at medium effort to lead every playbook. no evaluation here has established that yet.

after compaction or truncation, the mode's [recovery procedure](./skills/poteto-mode/references/recovery.md) tells the agent to find its place in the worklist and reload the mode and the current playbook before it acts. leads do not always do this. in the [live follow-up runs](./evals/promises/results/2026-12-17-feature-followups.md), the Codex lead reopened the playbook and worklist on each task, and the Sonnet lead on Claude Code skipped the playbook read on the second task and opened no new worklist after compaction. if the mode stops applying, type `/poteto-mode` again.

[`/poteto-mode`](./skills/poteto-mode/SKILL.md) works extremely well with a loop mechanism (claude code's `/loop`, or any re-invoking heartbeat). you can make your agent work for many hours without sacrificing rigor.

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
| [`/sharpen`](./skills/sharpen/SKILL.md) | you want a prompt made deeper, not bigger, before you send it. hands back the rewritten prompt, which asks the agent to prototype any choice an experiment can settle and leaves product and preference choices to you. doesn't do the task. |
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
| [`/setup-pstack`](./skills/setup-pstack/SKILL.md) | create the models file, check your harness settings, register agents and check code search. optionally prepare Workshop for offline use or check a no-mistakes gate. |
| [`/anyharness`](./skills/anyharness/SKILL.md) | check each harness’s tools and the model assigned to each role. |
| [`/workshop`](./skills/workshop/SKILL.md) | compare options for an idea or spec and record decisions in a brief. |
| [`/reflect`](./skills/reflect/SKILL.md) | a long task landed and you want the recipe captured as a skill edit. |
| [`/correct`](./skills/correct/SKILL.md) | you keep correcting agents for the same mistakes. mines history for mistake classes and fixes each at the highest level that works, from architecture down to docs. |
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

mostly i type [`/poteto-mode`](./skills/poteto-mode/SKILL.md) at the start of a task and let it route to a playbook. the other skills fire as the steps need them. a few i reach for directly.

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
overnight run:     /poteto-mode i'm going to bed. land the stack even if ci flakes. i want
                   everything merged by morning.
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

[`/setup-pstack`](./skills/setup-pstack/SKILL.md) registers the agents on Claude Code and Codex. When a named agent is unavailable, the [adapter](./skills/anyharness/references/harness-adapter.md#spawn-agents-subagents-and-delegation) supplies its brief to the default agent.

## principles

twenty-four short skills, one principle each. [poteto-mode](./skills/poteto-mode/SKILL.md#principles) lists the conditions that call for them. see the [principles guide](./docs/guide/08-principles.md) for examples.

<details>
<summary>all twenty-four principles</summary>

| principle | group | rule |
|---|---|---|
| [laziness-protocol](./skills/principle-laziness-protocol/SKILL.md) | core | Bias toward deletion and simplicity in the resulting design. |
| [foundational-thinking](./skills/principle-foundational-thinking/SKILL.md) | core | Apply before writing logic: choosing core types and data structures, sequencing scaffold-vs-feature work, asking what concurrent actors share. Get the data structures right so downstream code becomes obvious. |
| [redesign-from-first-principles](./skills/principle-redesign-from-first-principles/SKILL.md) | core | Redesign as if the requirement had been a foundational assumption from day one, instead of bolting it on, and keep every behavior the requirement does not explicitly change. |
| [attack-the-premise](./skills/principle-attack-the-premise/SKILL.md) | core | Apply when two or more fixes that share one premise have failed the same gate. Write the premise down and test it directly before you write another fix that assumes it. |
| [subtract-before-you-add](./skills/principle-subtract-before-you-add/SKILL.md) | core | Remove dead weight, redundant validators, and stub references first, then build on the simpler base. |
| [minimize-reader-load](./skills/principle-minimize-reader-load/SKILL.md) | core | Count layers between question and answer, and hidden state in the reader's head; collapse one-caller wrappers and shrink mutable scope. |
| [outcome-oriented-execution](./skills/principle-outcome-oriented-execution/SKILL.md) | core | Apply during planned rewrites and migrations with explicit phase boundaries. Converge on the target architecture; don't preserve smooth intermediate states with throwaway compatibility code. |
| [experience-first](./skills/principle-experience-first/SKILL.md) | core | Choose user delight over implementation convenience; ship fewer polished features over more rough ones. |
| [exhaust-the-design-space](./skills/principle-exhaust-the-design-space/SKILL.md) | core | Build 2-3 competing prototypes and compare side by side before committing. |
| [build-the-lever](./skills/principle-build-the-lever/SKILL.md) | core | Apply to any non-trivial work, not just bulk work: edits, migrations, analyses, checks. Build the tool that does it or proves it (codemod, script, generator, or a skill your subagents follow) instead of working by hand. The tool is the artifact a reviewer can rerun. |
| [model-the-domain](./skills/principle-model-the-domain/SKILL.md) | architecture | Encode the domain in a structure instead of scattered conditionals. |
| [boundary-discipline](./skills/principle-boundary-discipline/SKILL.md) | architecture | Concentrate guards at system boundaries (CLI, config, network, external APIs); trust internal types and keep business logic in pure functions. |
| [type-system-discipline](./skills/principle-type-system-discipline/SKILL.md) | architecture | Make illegal states unrepresentable, brand semantic primitives, parse external data at boundaries, refuse to lie to the compiler, exhaust variants, derive from authoritative schemas. |
| [make-operations-idempotent](./skills/principle-make-operations-idempotent/SKILL.md) | architecture | Converge to the same end state regardless of partial prior runs. |
| [migrate-callers-then-delete-legacy-apis](./skills/principle-migrate-callers-then-delete-legacy-apis/SKILL.md) | architecture | Migrate callers and delete the old API in the same wave instead of preserving compatibility layers. |
| [separate-before-serializing-shared-state](./skills/principle-separate-before-serializing-shared-state/SKILL.md) | architecture | Eliminate the sharing first; serialize structurally only when one shared writer is a real invariant. |
| [prove-it-works](./skills/principle-prove-it-works/SKILL.md) | verification | Apply after completing a task, before declaring done. Verify against the real artifact (run the feature, read the actual value, inspect the diff), not a proxy, self-report, or 'it compiles.'. |
| [fix-root-causes](./skills/principle-fix-root-causes/SKILL.md) | verification | Trace each symptom back to the first place the system went wrong and fix it there. A guard is a fix only when the state it handles is legitimate. |
| [sequence-verifiable-units](./skills/principle-sequence-verifiable-units/SKILL.md) | verification | Apply to multi-step work (sweeps, migrations, runs of similar edits) and to how you stack commits and PRs. Break work into small units that each end in a verifiable state, check each before the next, and order delivery so the sequence proves itself to a reviewer. |
| [test-behavior-not-implementation](./skills/principle-test-behavior-not-implementation/SKILL.md) | verification | Apply when you write, change, or keep a test. Assert what the code's users can observe, so the test fails when that behavior breaks and keeps passing when only the internals change. |
| [explain-the-number](./skills/principle-explain-the-number/SKILL.md) | verification | Apply before you measure, and before you trust, report, or act on a number you measured: a speedup, a regression, a throughput, a latency, or an eval result. Find what limits it, and rule out that it measured something other than the work you think. |
| [guard-the-context-window](./skills/principle-guard-the-context-window/SKILL.md) | delegation | Route bulk to subagents; keep summaries in the main thread, not raw payloads. |
| [never-block-on-the-human](./skills/principle-never-block-on-the-human/SKILL.md) | delegation | Proceed, present the result, let the human course-correct after the fact. For irreversible actions, follow [authorization](./skills/poteto-mode/references/authorization.md). |
| [encode-lessons-in-structure](./skills/principle-encode-lessons-in-structure/SKILL.md) | meta | Encode the rule as a lint, metadata flag, runtime check, or script instead of more text. |

</details>

## differences from upstream

upstream leans on cursor-only pieces. this port swaps them for self-contained equivalents:

- `/deslop` (upstream's `cursor-team-kit`) → the port-owned [`/deslop`](./skills/deslop/SKILL.md) skill. its rules draw on three MIT-licensed skill sets, credited in [`skills/deslop/CREDITS.md`](./skills/deslop/CREDITS.md).
- `control-cli` / `control-ui` (also `cursor-team-kit`) → the project-local `verify-<app>` skill generated by [`/create-verification-skill`](./skills/create-verification-skill/SKILL.md).
- cursor's built-in `/create-skill` → the [authoring-a-skill playbook](./skills/poteto-mode/playbooks/authoring-a-skill.md). if your CLI ships a built-in `/babysit`, the [babysit playbook](./skills/poteto-mode/playbooks/babysit.md) supersedes it for pr-status requests.
- upstream's `disable-model-invocation` flag → each gated skill also ships `agents/openai.yaml` with `policy.allow_implicit_invocation: false` for Codex.

[PORTING.md](./PORTING.md) has the full substitution map.

## why are there no planning skills?

your CLI already has a plan mode which works great with pstack. but personally, i don't believe in planning. the best spec is code. if you do want to make a plan, [`/poteto-mode`](./skills/poteto-mode/SKILL.md) covers it, but it's not a default. 

## make it yours

`poteto-mode` is my style. you may not want exactly that.

type [`/automate-me`](./skills/automate-me/SKILL.md). it mines your recent transcripts, drafts a `<your-name>-mode` skill from how you've actually worked, and routes through pstack underneath. you keep pstack as the base and end up with your own routing skill alongside `poteto-mode`.

upgrading from `pstack-models.md`? [transfer your custom roles](./docs/guide/01-setup.md#model-settings) before running a task.

run [`/anyharness`](./skills/anyharness/SKILL.md) to check your settings. if you have no user models file, setup creates `~/.agents/anyharness-models.md` with `default: inherit-parent` for each installed harness. every role inherits the session's model and effort. until you assign different models, arena skips the cross-judge and the lead picks the base.

to override a role in one project, edit `.agents/anyharness-models.md` there. for example, to use Sonnet for routine work in Claude Code:

```md
## claude-code
routine: sonnet@medium
```

the adapter looks in the project file before the user file. see the [role lookup rules](./skills/anyharness/references/harness-adapter.md#2-find-the-roles-line) and [example settings](./skills/anyharness/examples/anyharness-models.md).

## automations

pstack also ships a dormant [benny automation pack](./automations/benny/). benny triages slack issue reports, then reproduces confirmed bugs with real ui evidence and may prepare a small draft fix. its files are not registered as slash skills.

to set it up, point your agent at [`FOR_AGENTS.md`](./automations/benny/FOR_AGENTS.md). setup copies the pack into the target repository at `.agents/automations/benny/`, enables pstack there for shared skills, and keeps user configuration outside the copied pack. benny needs a scheduled agent runner (claude code scheduled agents, or any cron-driven job that invokes your CLI).

## contributor checks

PRs are welcome. [CONTRIBUTING.md](./CONTRIBUTING.md#contributor-checks) covers the local gate (`tools/gate-check.sh lint` and `tools/gate-check.sh test`), the git hooks, and how they relate to CI.

## license

MIT
