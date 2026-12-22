---
name: principle-subtract-before-you-add
description: "Apply when sequencing an addition, refactor, or rewrite. Remove dead weight in the code you change and leave it easier to maintain."
disable-model-invocation: true
---

Before continuing, read [harness-adapter.md](../anyharness/references/harness-adapter.md) if it is not already in this conversation, then apply it fresh for this invocation.

# Subtract Before You Add

When evolving a system, remove complexity first, then build. Default to subtraction.

**Boy Scout Rule.** Leave the code you change easier for the next person or agent to understand and modify. For example, clarify a misleading local name or remove a redundant check. Keep cleanup within scope and verify that it preserves behavior. Leave clean code and unrelated work alone.

- Sequence removal before construction
- Cut before you polish (get to the minimum before investing in quality)
- Design for observed usage, not speculative edge cases
- No speculative validators, parsers, or guards beyond what the spec demands
- Simplify prompts (remove redundant instructions, excessive templates)
- When a reference has no novel content, delete it rather than leaving a stub
