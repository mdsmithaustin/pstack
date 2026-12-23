---
name: principle-build-the-lever
description: "Apply when work repeats, a manual mistake would be costly, or a result would be costly to reproduce or recover. Reuse existing tools first."
disable-model-invocation: true
---

Before continuing, read [harness-adapter.md](../anyharness/references/harness-adapter.md) if it is not already in this conversation, then apply it fresh for this invocation.

# Build the Lever

Use an existing command, check, or skill when it does the job. Build a small tool when the work it saves or the risk it removes justifies the cost of building and maintaining it. A single migration can repeat the same edit hundreds of times.

- Verify a new script on one known example before applying it widely. Run it again to check that repeating it is safe.
- Prefer a deterministic tool for mechanical work. When you fan out, give delegates one shared recipe, verification contract, and set of limits they cannot edit.
- Preserve expensive work where the next person or agent can find it. A command and its inputs may be enough. Rerun required checks against the current result. If an observation cannot be recreated, keep the relevant evidence in the work record.
- Commit a tool when future runs, review, or recovery depend on it. A one-off script can stay temporary.
