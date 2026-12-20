---
name: gatekeeper
description: "Use /gatekeeper to check gate status, run validation or recover an interrupted gate for the current branch."
disable-model-invocation: true
---

Before continuing, read [harness-adapter.md](../anyharness/references/harness-adapter.md) if it is not already in this conversation, then apply it fresh for this invocation.

# PStack Gatekeeper

Use only on explicit request. First run `python3 -IB "<installed skills root>/poteto-mode/scripts/no-mistakes.py" readiness`. Append `--brief-gated` when the brief requires a gate. Leave registration and setup unchanged.

Before following any gate instructions, confirm that [gated publish](../poteto-mode/references/gated-publish.md) and [usage-limit recovery](../poteto-mode/references/usage-limit-recovery.md) are unmodified files installed with Gatekeeper from the same PStack release or revision. For separate or edited copies, confirm that both files have been compared and reconciled with that revision. If either file is missing or compatibility is uncertain, report readiness and the gap, then stop without committing, running gate commands or consulting upstream guidance.

Follow gated publish for the requested operation. Read upstream guidance only if readiness confirms an `upstream` registration.

- For a check or an unspecified action, report readiness and current branch custody where available. Stop there.
- For a run, confirm the intended endpoint before launch. A request to validate alone grants no publication authority.
- For recovery, check the run’s current status first. Distinguish a pending approval or open Review question from a failed step. For a step that failed because of a provider limit, follow usage-limit recovery.
