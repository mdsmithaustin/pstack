---
name: principle-encode-lessons-in-structure
description: "Apply when you repeat the same instruction or correction. Look for a common cause and weigh the cost of prevention against the risk of another miss."
disable-model-invocation: true
---

Before continuing, read [harness-adapter.md](../anyharness/references/harness-adapter.md) if it is not already in this conversation, then apply it fresh for this invocation.

# Encode Lessons in Structure

A demonstrated failure earns a repair. A recurring burden earns consideration for automation. An interesting possibility earns neither.

When an instruction or correction repeats, look for a common cause. Two briefs can need the same instruction even when both agents follow it.

- Remove the cause first. One source of truth can eliminate both a synchronization mistake and the reminder to check for it.
- Reuse an existing type, test, or check when it can protect the requirement. Add enforcement only when the cost or risk of another miss justifies maintaining it. A credible risk of serious loss can warrant prevention before the first failure.
- Choose the simplest mechanism that reliably protects the requirement. Verify it catches the mistake and permits valid work before removing any instruction it replaces.
- Keep judgment calls with the person or agent making the decision. Give a concrete example when it clarifies the choice.
