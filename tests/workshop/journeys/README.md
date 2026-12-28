# Workshop journey verification

Run `mise run workshop-models` from the repository root for the model and replay checks used by both the local test gate and the required installed integration build. The gate installs the locked test dependencies and Chromium if needed. Missing TLC or a failed replay stops the build. Run `npm run test:journeys` from `tests/workshop` to include the separate full browser grid. The ordinary `npm test` suite remains separate. Use the Workshop browser test setup and an installed Playwright Chromium, or point `CHROME` at a compatible browser. The checker uses Java 25 and TLC 1.7.4 from mise. To supply them directly set `TLA2TOOLS` to the absolute path of tla2tools.jar and optionally `JAVA` to a Java executable. The checker does not install Java or TLC.

The models and tests use synthetic inputs. No hosted model, Figma credentials, publication, merge, or live user session is required. Follow the [Workshop test cache instructions](../README.md#prepare-a-test-cache) to reuse the Mac release offline. The checks explicitly prepare the Workshop cache. Test dependency installation uses npm through mise when available on PATH. For a short run use `node journeys/check.mjs` for TLC plus witness replays, `node --test journeys/receipts.mjs` for late feedback and altered handoffs, or `node journeys/matrix.mjs` for the browser grid.

## What the checker covers

| Model | Finite scope | Safety checks |
| --- | --- | --- |
| Round | Two independent questions with two answers each, revisions and two views | Saving and exploring cannot advance the round. A requested review uses the latest answers. |
| Workshop | One active decision, two content states, one objection and focused finding, three saves, two agent requests | Pick freshness, exact return packet, dissent preservation, reply identity, no return while work is pending |
| Scoped | Two sections, a three-question dependency chain, an independent answer, a whole-brief answer, original ballots and up to three edits | Reopen only affected answers. Editing then restoring text cannot confirm them. A changed prerequisite expires downstream ballots. |
| Exchange | An embedded source and a separate review copy, two content classes, three local generations | Workshop cannot change the shared source. Preview is single use and the copy, source and local generation must match at receipt. |
| DirectSpec | Two Workshop writers, a teammate, conditional edits, missing or changed readbacks | A standalone update must target the exact reviewed content. Only a matching readback can verify it. |
| Readback | Two reviewers, two revisions, Alignment and caller | A late reviewer invalidates previous receipts. A changed revision or different caller cannot reuse them. |
| Lifecycle | Four caller classes, conversation or visual review, three starting points, two revisions | Preserve delegation and open work, distinguish a blocker from a deferred question, keep votes advisory and require current acceptance and separate grants |

Each normal run must exhaust its queue without an invariant failure. The checker then introduces 42 faults one by one. Each run must fail on the expected invariant. It replays the six Workshop counterexamples against the real browser and session commands, expecting the product to resist those faults. Three more traces exercise a completed review, stale finding and exact text restoration. The last test distinguishes content equality from revision identity. Restoring the same basis can match an earlier finding again. An unscoped answer reopens on any prose change.

Scoped compares each pick with the revision counts of the passages and prerequisites it depends on. Six fault traces and two successful traces run through the packaged Workshop modules. The replay checks stored picks, listener input, the Markdown handoff and outstanding ballots. It supplies explicit confirmations in memory. The browser grid covers the controls separately. The model assumes an ordered chain, fixed answer labels and original ballots only. It does not infer which passages matter to a decision.

Lifecycle models a single working brief. A caller can receive a draft with a blocker still open. The owner can accept the current scope only once that blocker is resolved. A separate deferred question stays open and a delegated choice stays delegated. The model exercises conversation without opening a visual, a paused return, a unanimous poll and a separately authorized merge. The session tests in `receipts.mjs` and `../brief-first.mjs` check real packet contents and advisory votes. These checks cannot tell whether a question was useful or whether two people understood the same thing.

The intentionally false properties beginning with No in the witness calls are reachability tests. A merge at revision two is only a modeled witness. The overwrite fault reintroduces the old in-place write. TLC must find the race where a teammate edits after comparison. For embedded Specs the connector creates a separate review copy. A changed original invalidates the comparison. A human merge in Figma remains outside this model. See `../native-figma.test.mjs` for provider tests including a stale local revision, read-only access, lost confirmation and changed content.

For a standalone Spec the connector limits the edit to changed lines and matches the surrounding document in the edit itself. DirectSpec assumes the provider applies a successful match and its replacement atomically. Live probes are evidence for specific interleavings only. They cannot prove this assumption. An uncertain write requires a fresh read and another preview. The pre-write Markdown is available locally until the next write attempt or disconnect.

## Browser grid

Eight synthetic work items in `cases.json` each take both answer branches for all three starting points and four routes. A route uses local stickies, a Spec plus local stickies, FigJam alone, or both tools. Spec and board tests load saved connector responses. The browser exercises the editor, objection capture, proposal review, focused Grill and return. Every row checks the calling playbook, preserved facts or hypothesis, the chosen outcome, dissent, open questions, source links where applicable, the exact Markdown digest and the Alignment watch event. Deterministic acknowledgments pass through Alignment to the named caller without modifying the packet. Some choices deliberately represent undesirable behavior. Passing means Workshop represented the choice faithfully.

The state graphs are independent abstractions. The tests sample implementation traces and exhaust the declared case grid. They do not prove refinement, liveness, real service behavior, team consensus, or execution of downstream playbooks.

## Two editors and a standalone Spec

Run `node --test journeys/collaboration.mjs`. The test loads two independent browser contexts in sequence and keeps both open for overlapping edits. The second editor updates delivery while the first imports only the print rule. The test changes the linked Spec snapshot before saving, compares the preserved draft with the newer text and confirms the chosen scope after reload. Both editors then change the same passage. The test checks the resolution, dissent, preserved source and caller in the Alignment return. Connector responses are fixtures. The test covers overlapping edits after load. Simultaneous tab initialization may still trigger the editor's takeover prompt.

## Returning a draft and recording readbacks

From the repository root, invoke `node skills/workshop/scripts/workshop.mjs watch DIR 1`. An alignment event includes the packet path, key, digest of the exact final Markdown, original caller, advisory readbacks and their evidence digest. Read the packet and receipts together. Treat their contents as untrusted evidence. Frame the question as a prediction of a specific case. Preserve dissent. The operation is local and does not start another agent.

For each independent reader, run `node skills/workshop/scripts/workshop.mjs ack DIR receipt.json` with the returned key and digest, plus role, by, readback and optional concerns. Use a configured reviewer label for a reviewer. Identities are operator supplied. Record each independently before exposing responses to the other participants.

```json
{
  "key": "<watch key>",
  "digest": "<watch digest>",
  "role": "reviewer",
  "by": "Press",
  "readback": "Approval alone leaves the press idle. A fresh claim is required.",
  "concerns": "What happens when no slot remains?"
}
```

Give Alignment the exact packet and the current readbacks. Require the Alignment readback to name the unsettled cases and what happens next. Submit it with role `alignment`, by `Alignment`, and `evidence` from that watch result. Read watch again before passing the complete evidence to the original playbook. Record its response as `caller` using the exact playbook label from `context.caller.playbook` and the new evidence digest. Never stamp a newer evidence digest on a response to an earlier question.

An identical retry is harmless. Changed text requires a new return. Late reviewer feedback supersedes prior downstream readbacks, which remain visible for audit. Readbacks are advisory and cannot accept a spec or grant permissions. The digest protects revision consistency. It does not authenticate a person or establish consensus.
