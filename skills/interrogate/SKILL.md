---
name: interrogate
description: "Use for \"interrogate\", \"adversarial review\", \"multi-model review\", \"challenge this\", \"stress test this code\", \"find blind spots\", or \"tear this apart\". Adversaries try to break a change or design, and only findings proven by a run survive."
disable-model-invocation: true
---

Before continuing, read [harness-adapter.md](../anyharness/references/harness-adapter.md) if it is not already in this conversation, then apply it fresh for this invocation.

# Interrogate

Adversaries try to break a change or a design. A finding survives only when a run proves it. Report the findings. Do not apply fixes.

## Frame

The scope is what the user names. Otherwise it is the branch diff from its merge base with the base branch, through the working tree. State the intent with $in-your-own-words, from the user's message, the commits, and the PR description. %ask the user when the intent is unclear.

## Fan out

Run Phase A step 3 and Phase B of $arena, with three changes. Spawn @default@interrogate-reviewers in place of the arena runners. Copy the scope's uncommitted changes into each worktree. In place of the arena task and rationale, give each adversary the scope, the intent, and this brief:

> Break this change. Prove each finding with a run against the real code, such as a failing test, a repro script, or command output that shows the wrong behavior. For a design or plan, run a prototype or probe the current tree. Keep repros in your own worktree. Report each finding with a title, the exact command, the output it printed, and the output the intent requires. Leave out anything you did not run. That covers style, naming, structure, and risks that need a future change to matter. No findings is a valid result.

When the scope's context declares threats, add each declared threat to the brief and ask the adversaries to break its mitigation.

## Verify

Verify each finding per arena Phase F by rerunning its command. Keep a finding when the output shows the failure and the failure breaks the intent. Drop the rest. Before you merge anything, state which models the adversaries ran on and count arms that shared a model as one adversary. Merge findings that share a root cause.

Skip arena Phases C, D, and E. Adversaries find different failures, so the verdict keeps every verified finding, not one adversary's list.

## Output

- **Intent**: the restatement.
- **Findings**: for each verified finding, the command, its output, how it breaks the intent, and the adversaries that found it. Say "no verified findings" when none survive.
- **Threats**: when the context declares threats, reconcile each with mitigation evidence or an explicit disposition.
- **Dropped**: for each adversary, the count of dropped findings and why.
