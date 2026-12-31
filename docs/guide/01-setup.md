# Set up pstack

In this page you install the skills, pick which models pstack uses, and run your first task. Setup is one command plus a short conversation.

## Install the skills

### Skill dependencies

[Anyharness](../../skills/anyharness/SKILL.md) includes its own [adapter](../../skills/anyharness/references/harness-adapter.md). Most other PStack skills read that adapter. The rest, such as [Bro](../../skills/bro/SKILL.md), work without it. The adapter defines how to load skills, include files, and delegate tasks across the supported agent CLIs.

[Unslop](../../skills/unslop/SKILL.md) needs only Anyharness. [Technical Writing](../../skills/technical-writing/SKILL.md) also needs Unslop.

For model and tool checks or prose edits, see [how to install Anyharness alone or with Unslop](../../README.md#install-anyharness-alone-or-with-unslop).

The remaining setup steps assume you install the full suite.

### Install the full suite

From your project root, run:

```sh
npx skills add mdsmithaustin/pstack
```

For Hermes 1.0.7, [choose one project skill directory](../../README.md#install) with `hermes-agent` alone or the Codex target for mixed projects. The installer delivers the skills and bundled personas. Hermes requires trust for project skills, and its project link can be skipped when `.hermes` does not exist. Grok Build skips project skills in a folder it does not trust. For global Hermes use, install into its native skills directory or configure `skills.external_dirs` for the shared `~/.agents/skills` directory. Some skills don't load from their description. They load when you type their name or when another pstack skill tells the agent to use them. An agent that lists the skills folder can still open one of these skills by its folder name. The [promise suite's known gap](../../evals/promises/README.md#run-live-cases) explains this limitation and links the observed results. In the 2026-10-03 run of the guide-promise evals, Hermes and Grok Build loaded such a skill without being asked. Confirm discovery in your installed version.

## Pick your models

Run:

```text
/setup-pstack
```

[`/setup-pstack`](../../skills/setup-pstack/SKILL.md) runs [Anyharness](../../skills/anyharness/SKILL.md), registers agents for installed copies of Claude Code and Codex, and checks local code search. Setup preserves existing user-managed agent files. `npx skills update` does not refresh registered agent files, so rerun `/setup-pstack` after an update.

Full setup registers agents at user scope. For project registration, the [registration script](../../skills/poteto-mode/scripts/subagents.py) accepts a project directory instead. It can also supply the agent brief when native registration is unavailable.

Anyharness checks Claude Code's task tools and Codex's plan tool. When one is off, setup shows you the exact setting and writes it only if you say yes. For Codex, check the reported `multi_agent_v2` and `multi_agent` settings before approving a change.

For disposable trials with the isolated package, [check PStack Gatekeeper settings offline](../gatekeeper.md) before approving activation or team policy.

## Model settings

Only `anyharness-models.md` controls delegation. During an [upgrade](../../README.md#upgrading-a-global-installation), full `/setup-pstack` checks for `pstack-models.md` in both `~/.agents/` and the project's `.agents/` before running Anyharness. Review the [current role names and model formats](../../skills/anyharness/examples/anyharness-models.md) for each directory separately. Specify an effort for each bare model name.

Setup offers to archive the old file as `pstack-models.md.bak` only after you confirm the replacement. Keep the old file if other tools still read it.

If the user file is missing, Anyharness creates `~/.agents/anyharness-models.md` with `default: inherit-parent` for each installed harness. For an existing file, the [setup instructions](../../skills/anyharness/SKILL.md) tell the agent to report invalid lines and leave the file unchanged. A `## codex` section holds the picks that apply only on Codex, so one file serves every CLI you use.

To override a role for one project, add it under the appropriate harness in `.agents/anyharness-models.md` in that project. Config changes apply the next time pstack resolves a role for a spawn. See the [role lookup rules](../../skills/anyharness/references/harness-adapter.md#2-find-the-roles-line) and [example settings](../../skills/anyharness/examples/anyharness-models.md). Use `routine` for short read-only checks and `swarm-workers` for workers that run commands and report results.

On Grok, setup copies effort agents to `~/.grok/agents/`. For Hermes in Docker, edit `~/.hermes/home/.agents/anyharness-models.md` on the host. Provider-specific routes need `advanced-delegation`. [Hermes setup](../../skills/anyharness/references/hermes-setup.md) backs up `config.yaml` before changing routes. Start a new Hermes session to use them.

## Choose a verification skill

If your project lacks a way to exercise the app, run [`/create-verification-skill`](../../skills/create-verification-skill/SKILL.md). It writes `.agents/skills/verify-<app>/`, a project-local skill that teaches agents to drive your app the way a user does. It proves the skill works once before handing it over. [Verify and ship](./06-verify-and-ship.md#create-a-project-verification-skill) covers it in depth.

For state machines or retries, try [`/create-formal-verification-skill`](../../skills/create-formal-verification-skill/SKILL.md). A formal verification skill checks one key property of your code, such as "a job never runs twice at once", in every case within a stated scope.

Codex project agents also require project trust. After registering native agents, start a fresh session and confirm that its live agent catalog lists them. Setup does not change trust settings.

## Keep the cost in check

pstack spends extra tokens on subagents and review panels. That's the price of the rigor. To spend fewer:

- Choose a less expensive model for routine checks in your models file.
- Set a role to `inherit-parent` to use the current session's model and effort.
- Shorten a panel list to run fewer reviewers.
- Save `/poteto-mode` for work that needs rigor. A small, obvious edit doesn't.

## Run your first task

Pick something real but small, and describe it the way you'd describe it to a colleague:

```text
/poteto-mode add a --json flag to this command. text output stays byte-identical. verify both.
```

Watch the todo list, or the numbered list in chat that `/poteto-mode` requires when the task tools are off. The mode's [worklist and completion rules](../../skills/poteto-mode/SKILL.md#playbooks) define its items for the matched playbook, Feature for this prompt. The [Feature playbook](../../skills/poteto-mode/playbooks/feature.md) keeps a skipped design step on the list with its reason. The [retained runs](../../PORTING.md#guide-promise-fixes) met the full fallback requirement in only 1 of 3 Claude Code runs and did not show reliable compliance on Hermes. Check the endpoint in the plan to see where this run will stop. Add "no PR" to the prompt to stop at local commits, as [Open the PR](./06-verify-and-ship.md#open-the-pr) explains.

From here you can type normal follow-ups. `/poteto-mode` is sticky. It stays on for the conversation until you opt out by saying so. See the [README](../../README.md#usage) for continuation after compaction and what to do if the mode stops applying.

Next: [Route work through `/poteto-mode`](./02-poteto-mode.md).
