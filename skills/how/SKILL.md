---
name: how
description: "Use for \"how does X work\", code walkthroughs before changing something, and placement / ownership / layering questions (\"where should this live\", \"which package owns this\", \"is this the right layer\"). Explains subsystem architecture, runtime flow, onboarding mental models. Use why for motivation."
---

Before continuing, read [harness-adapter.md](../anyharness/references/harness-adapter.md) if it is not already in this conversation, then apply it fresh for this invocation.

# How

Explore the codebase to answer "how does X work?" questions. Produce architectural explanations at the level of a senior engineer onboarding onto a subsystem, enough to build a working mental model, not so much that it reads like annotated source code.

Every spawn is a read-only `general-purpose` subagent. Each explorer is a @default@how-explorer spawn, and each explainer is a @default@how-explainer spawn.

## 1. Assess complexity

If the scope is ambiguous, state your interpretation and explore. The user can redirect.

- **Simple** (a single module, a small utility, a narrow question such as "how does function X work"): no explorers. Spawn one explainer that explores and explains in one pass, built from [explainer-prompt.md](references/explainer-prompt.md) with the Direct exploration instructions. Omit Explorer Findings and Synthesis. Go to step 4.
- **Complex** (a subsystem spanning multiple files or services, a cross-cutting feature, a full architectural overview): go to step 2.

When in doubt, take the simple path.

## 2. Explore (complex only)

Use [code search](references/code-search.md) to identify starting points. Leave the detailed traces to the explorers. Decompose the question into 2 to 4 angles, each a distinct slice of the subsystem. Spawn all explorers in a single message, each with [explorer-prompt.md](references/explorer-prompt.md), its angle and any relevant starting points filled in. Omit the starting points when you have none.

## 3. Synthesize (complex only)

Once all explorers have returned, spawn one explainer with [explainer-prompt.md](references/explainer-prompt.md), every explorer's findings, and the Synthesis instructions filled in. Omit Direct exploration.

## 4. Present

Present the explainer's output. Light edits for clarity or context from the conversation are fine. Do not substantially rewrite it.

## Output format

The explanation uses the sections the explainer prompt defines, dropping any that do not apply: Overview, Key Concepts, How It Works, Where Things Live, Gotchas.
