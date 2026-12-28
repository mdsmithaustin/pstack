---
name: figure-it-out
description: "Design an auditable playbook when no narrower one fits: a large migration, an ambitious multi-part change, or work a human reviews after stepping away. Scales rigor to the task, runs a hypothesis loop, and logs decisions. Use for /figure-it-out or 'figure it out'."
disable-model-invocation: true
---

Before continuing, read [harness-adapter.md](../anyharness/references/harness-adapter.md) if it is not already in this conversation, then apply it fresh for this invocation.

# Figure it out

Design the workflow for the task before writing code. Unless the caller asks only for a queue, execute it. Scale rigor to the task, apply the scientific method, and leave a decision trail a human can audit after stepping away.

## Start

Open a %worklist whose first item is to read the Principles section of the poteto-mode skill. Record the start commit, the endpoint, the budget and, when the work commits, the work location in that item. Then add the phases below as items.

## Phase A: Frame

Ground first, then commit. Don't start the run until you can state:

- The definition of done as a falsifiable predicate, per $principle-prove-it-works.
- Scope, quantified: rough units and effort, plus the blockers grounding surfaced.
- The rigor level, biased high. One-way doors and high blast radius get more. Reversible low-stakes steps get less. Rigor is gates and artifacts, not "try harder".

When the operator asks to align on what should happen, or grounding leaves multiple plausible definitions of success and choosing wrong would be costly to undo, run [Alignment](../poteto-mode/playbooks/alignment.md).

Present the framing and tradeoffs before committing to a long run. Reversible work proceeds, but a multi-hour run earns one checkpoint, per $principle-never-block-on-the-human.

## Phase B: Design the workflow

Decompose into atomic, independently-landable units. Sequence riskiest-unknown-first. Scaffold and verification come before features, per $principle-foundational-thinking.

- Build the verification harness before the work, with the baseline captured from the pre-change state, so the check reads as "old value vs new value".
- For one-way design decisions, run $architect. Skip architect for mechanical work with a known shape. Skip a second arena on a settled design, per $principle-laziness-protocol.
- Decide what fans out. Parallelize only across seams, and give each worker its own worktree or branch, per $principle-separate-before-serializing-shared-state. Don't over-fan.
- Show the phase list in chat for review. When saving it, follow [working records](../anyharness/references/task-records.md).

When the caller asks only for a queue, return the designed units, one per PR, and stop here. Otherwise execute the design. Add its steps to the worklist as concrete items between the Phase C and Phase D entries. Run each under the Phase C loop discipline, and weave the Phase D log through them, a row as each step lands, rather than saving the whole trail for the end.

## Phase C: Run the loop

Before each unit, and whenever new evidence changes what the work requires, reconsider which playbook in poteto-mode’s Playbooks section fits the next unit. Follow it when one fits. Otherwise design the unit yourself. Update the remaining workflow as you learn.

Each unit is an experiment. State the hypothesis, make the smallest change, measure against the predicate on the real artifact, keep it if it advanced, revert it if it didn't.
Per $principle-sequence-verifiable-units, verify each unit before starting the next instead of batching checks at the end.

- Verify by inspecting the artifact, never a self-report. When something passes too easily, suspect the observation method before the system.
- Pair delegated work with a judge. If a worker games the gate, reset and harden the contract. If the gate itself is wrong, fix the gate in its own change rather than routing around it.
- A verdict is VERIFIED, NOT VERIFIED, or INCONCLUSIVE. Inconclusive is not a pass. Don't hide a negative.

## Phase D: Keep the audit trail

Use $show-me-your-work to log the run. Give its trail reviewer the diff too, so one independent review covers the change and the trail.

## Phase E: Verify and hand back

Check the whole against the Phase A predicate on the real product, not just the harness. When a correction recurs, use $principle-encode-lessons-in-structure to decide what prevention is worth maintaining.

**Reply:** the playbook you designed, the rigor level and why, the decision-trail path, what's verified against the predicate, and what's still open.
