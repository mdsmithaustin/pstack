---
name: gatekeeper
description: "Use /gatekeeper to check gate status, run validation or recover an interrupted gate for the current branch."
disable-model-invocation: true
---

Before continuing, read [harness-adapter.md](../anyharness/references/harness-adapter.md) if it is not already in this conversation, then apply it fresh for this invocation.

# PStack Gatekeeper

Use only on explicit request. First run the wrapper readiness check in [gated publish](../poteto-mode/references/gated-publish.md) and read upstream guidance only if it confirms an `upstream` registration. Follow that local procedure for the requested operation. Leave registration and setup unchanged.

- For a check or an unspecified action, report readiness and current branch custody where available. Stop there.
- For a run, confirm the intended endpoint before launch. A request to validate alone grants no publication authority.
- For recovery, check the run’s current status first. Distinguish a pending approval or open Review question from a failed step. For a step that failed because of a provider limit, follow [usage-limit recovery](../poteto-mode/references/usage-limit-recovery.md).
