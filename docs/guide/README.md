# The pstack guide

pstack works best when you stop micromanaging the agent. You describe what you want and how you'll know it's done. `/poteto-mode` picks the playbook, runs the other skills as the steps need them, and shows you the evidence. This guide teaches that habit with realistic prompts.

Here's what you'll learn:

1. [Set up pstack](./01-setup.md). Install the skills and pick your models.
2. [Route work through `/poteto-mode`](./02-poteto-mode.md). Give it a goal and watch it pick a playbook.
3. [Understand the code](./03-understand.md). A read-only investigation, then `/how`, `/why`, `/poteto-teach`, and `/recall` before you edit anything.
4. [Design the change](./04-design.md). `/architect`, `/arena`, `/swarm`, `/interrogate`, prototypes, and plans before code locks in a shape.
5. [Build and clean the change](./05-build-and-clean.md). The build playbooks, `/poteto-tdd`, `/unslop`, and `/no-comments`.
6. [Verify and ship](./06-verify-and-ship.md). Prove behavior on the real app, formally verify what tests rarely reach, vet numbers with `/benchmark-checklist`, then open a focused PR and drive it to merged.
7. [Run work while you sleep](./07-overnight.md). Trust before loops, an overnight contract, a decision log you can audit, and the coordinator chats and automations that scale past one agent.
8. [Steer with principle names](./08-principles.md). The 24 names that redirect an agent mid-task.
9. [Make it yours](./09-make-it-yours.md). Your own mode, `/correct` for repeated mistakes, and how to test a skill change.
10. [Recipes and pitfalls](./10-recipes-and-pitfalls.md). Prompts to copy and mistakes to skip.

Read the pages in order the first time. After that, each page stands alone.

When you're stuck, or can't tell which skill fits, type [`/poteto-help`](../../skills/poteto-help/SKILL.md) with your question:

```text
/poteto-help which skill should i use to review this branch?
```

It answers, hands you a prompt to send, and links the skill or guide page the answer came from. It doesn't start the work, because a pstack run spends real tokens, so you send the prompt when you're ready. It doesn't load from its description (on Claude Code, once `/setup-pstack` sets the skill listing), so type `/poteto-help`.

## If you only remember one thing

Give the agent a goal and a way to check it, in your own words:

```text
/poteto-mode the export writes duplicate rows when a retry lands mid-run. repro first, then fix and verify.
```

You don't need to name a playbook or list skills. "repro first" and a checkable outcome are all the routing signal `/poteto-mode` needs. It matches the Bug fix playbook, tracks progress under the mode's [worklist and completion rules](../../skills/poteto-mode/SKILL.md#playbooks), and calls the right skills as each step fires.

## How PStack earns trust

The smallest loop is one task, from your intent to an [agreed endpoint](../../skills/poteto-mode/references/endpoint.md). Loops can run in parallel or inside a larger task. The agent is responsible for checking the combined result against your original intent.

You choose how much to settle up front. The agent can recommend working through a risky choice together. You can ask for more detail or give it room to decide.

A **brief** captures the outcome you want, what matters to you and what you leave open. A **technical spec** describes how the solution should work. For the export above, the brief might say “Let me resume without duplicating an order.” The technical spec might define when a batch counts as written and how to recover after a crash. You can authorize the build and delegate those decisions in the same request. Approving a brief alone doesn’t authorize a build.

```mermaid
flowchart TD
    accTitle: How PStack earns trust
    accDescr: Mode keeps the work aligned with human intent. You decide what to settle and what to delegate. Principles carry your taste into those decisions. A playbook sets the minimum rigor. Skills and agents help Mode check the work against your intent at the agreed endpoint.
    P["Principles<br/>Your taste in practice"] --- M
    H(["Your intent<br/>Limits and open choices"]) <--> M("/poteto-mode<br/>Keep the work aligned")
    B["Playbook<br/>Minimum rigor"] --- M
    M <--> S["Skills and agents<br/>Design, build and verify"]
    M --> E{"Does the work reflect<br/>your intent and taste?"}
    E -->|Not yet| M
    E -->|Evidence confirms it| A(["Agreed endpoint<br/>What you can trust"])
    classDef mode fill:#193655,color:#ffffff,stroke:#6386ac,stroke-width:2px
    classDef human fill:#d7f4e9,color:#123e37,stroke:#358879
    classDef guide fill:#fff0d6,color:#553407,stroke:#bd863f
    class M mode
    class H,A human
    class P,B guide
```

**Alignment** means you and the agent predict the same result in a hard case. Two real orders can produce identical rows. Removing duplicate lines after a retry would lose one of them.

**Taste** is craft, attention to detail and care for how the work makes someone feel. You might insist on the exact words “Resume at row 401” or ask for the same quiet reassurance you like in your import screen. [Principles](./08-principles.md) guide those choices, down to what to leave out. A clear name for the last safely written row helps the next maintainer, too.

**Rigor** protects alignment through each handoff to the agreed endpoint. A [playbook](./02-poteto-mode.md) sets the minimum safeguards and leaves room to improve the result within your constraints. Even when you delegate the design, the agent has to justify the word “Resume.” What if the export crashes after writing row 400 but before saving its progress?

**Trust** rests on evidence. The agent should interrupt the export at that point, check where it actually resumes and compare the file with the original orders.

### What to look for in the reply

When a principle changes a decision, [Mode’s reply rule](../../skills/poteto-mode/SKILL.md#writing-the-reply) calls for the principle and the choice it changed. Here’s how that might read if you left the design to the agent.

> **Experience First.** I followed your import screen and put the next row on the button so you can resume without a second prompt.
>
> **Prove It Works.** I compared each exported order with the original because a row count could hide a missing order and a duplicate. After I interrupted the export at row 400, it resumed at 401 and kept both identical rows.

For new features, the [Feature playbook](../../skills/poteto-mode/playbooks/feature.md) also asks the agent to name any pattern it departed from, show where it lives and explain why.

Next: [Set up pstack](./01-setup.md).
