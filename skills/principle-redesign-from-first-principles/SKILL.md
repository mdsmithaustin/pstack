---
name: principle-redesign-from-first-principles
description: "Apply when integrating a new requirement into an existing design. Keep the design when the requirement fits cleanly."
disable-model-invocation: true
---

Before continuing, read [harness-adapter.md](../anyharness/references/harness-adapter.md) if it is not already in this conversation, then apply it fresh for this invocation.

# Redesign From First Principles

Read the affected code and ask what you would build if the new requirement had been there from day one. If the current design handles it cleanly, keep that design.

When the change would bolt a special case onto the old path, rethink the part that owns the decision. Deliver the change incrementally and update affected callers, types, tests, docs, and examples. Preserve every behavior the requirement leaves unchanged.
