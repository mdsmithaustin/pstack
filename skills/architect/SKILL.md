---
name: architect
description: "Sketch types, signatures, and module structure before code, then stay in the loop while implementation fills in. Use for /architect, 'architect this', 'design this', or non-trivial work where jumping to code would lock in the wrong shape."
disable-model-invocation: true
---

Before continuing, read [harness-adapter.md](../anyharness/references/harness-adapter.md) if it is not already in this conversation, then apply it fresh for this invocation.

# Architect

When a caller asks for a design comparison only, return the alternatives, recommendation, deciding criterion and unresolved assumptions, then stop.

Before writing code, trace every system the change touches, then sketch two different shapes for it (types, signatures, module boundaries) and pick the one where each piece of state has one owner, each task has one way to do it, and callers need to know least. Record the criterion that decided the pick. When implementing, build first the piece that could invalidate the rest, per $principle-sequence-verifiable-units. Redesign instead of patching if workarounds repeat.

For a large or contested design, run $arena instead of sketching alone. Until arena returns its synthesized design, do not start implementing, yourself or through a delegate.
