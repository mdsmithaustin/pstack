---
name: gatekeeper
description: "Use /gatekeeper to check gate status, switch gates, run the gate for an authorized push or PR, or recover an interrupted gate on the current branch."
disable-model-invocation: true
---

Before continuing, read [harness-adapter.md](../anyharness/references/harness-adapter.md) if it is not already in this conversation, then apply it fresh for this invocation.

# PStack Gatekeeper

Use only on explicit request. If a dependency is missing or incompatible, stop. Explain how to restore the missing link or install matching Gatekeeper, Poteto Mode, and Anyharness skills together. Preserve local edits.

After the adapter, run this command alone before any inspection or compatibility check. Wait for its result.

`python3 -IB "<installed skills root>/poteto-mode/scripts/no-mistakes.py" readiness`

Append `--brief-gated` when the brief requires a gate. Leave registration and setup unchanged except for an explicit switch below. Only for an explicit disposable trial, append `--launcher "/absolute/package/bin/pstack-gatekeeper"`. Use the trusted path the operator supplied. On failure, stop without trying another gate.

Next, run only this check. It verifies both local references without searching installed skills or comparing versions.

`python3 -IB "<installed skills root>/gatekeeper/scripts/check-references.py"`

If the check cannot run or exits nonzero, report readiness and the error. Stop without committing, running gate commands or inspecting other skills.

Only after a match, select the requested action. For checks, runs and recovery, follow [gated publish](../poteto-mode/references/gated-publish.md) for owner verification and the requested operation.

- For a check or an unspecified action, report readiness and current branch custody where available. Stop there.
- For an explicit request to switch this checkout between stock no-mistakes and PStack Gatekeeper, read `<installed skills root>/setup-pstack/references/managed-no-mistakes.md` in full. Follow its **Switch gates** section with this readiness result. If the file is missing, stop and explain how to install the matching Setup PStack skill.
- For a run, confirm the intended endpoint before launch. A request to validate alone grants no publication authority.
- For recovery, check the run’s current status first. Distinguish a pending approval or open Review question from a failed step. For a step that failed because of a provider limit, follow [usage-limit recovery](../poteto-mode/references/usage-limit-recovery.md).
