# Workshop journey verification

Run `npm run test:journeys` from `tests/workshop`. The ordinary `npm test` suite remains separate. Use the Workshop browser test setup and an installed Playwright Chromium, or point `CHROME` at a compatible browser. The checker uses Java 25 and TLC 1.7.4 from mise. To supply them directly set `TLA2TOOLS` to the absolute path of tla2tools.jar and optionally `JAVA` to a Java executable. The checker does not install Java or TLC.

The models and tests use synthetic inputs. No hosted model, Figma credentials, publication, merge, or live user session is required. The launcher may prepare the usual Workshop dependencies on first use. For a short run use `node journeys/check.mjs` for TLC plus witness replays or `node journeys/matrix.mjs` for the browser grid.

## What the checker covers

| Model | Finite scope | Safety checks |
| --- | --- | --- |
| Workshop | One active decision, two content states, one objection and focused finding, three saves, two agent requests | Pick freshness, exact return packet, dissent preservation, reply identity, no return while work is pending |
| Exchange | One remote document, two content classes, three local generations, preview, comparison, write and receipt | Current comparison, single use, verified body and local generation at receipt |
| Lifecycle | Four caller classes, new/existing/mixed starting points and two revisions | Return via Alignment to the same caller, evidence and unresolved gaps, acceptance bound to a revision, independent build, publish and merge grants |

Each normal run must exhaust its queue without an invariant failure. The checker then introduces 19 faults one by one. Each run must fail on the expected invariant. It replays the six Workshop counterexamples against the real browser and session commands, expecting the product to resist those faults. Three more traces exercise a completed review, stale finding and exact text restoration. The last test distinguishes content equality from revision identity. Restoring the same basis can match an earlier finding again. Editing prose clears prior picks.

The intentionally false properties beginning with No in the witness calls are reachability tests. A merge at revision two is only a modeled witness. AtomicWrite is a known limitation witness. A teammate can write between the last comparison and our write. A receipt can detect a visible mismatch but cannot reliably identify an overwritten intermediate edit. See `../native-figma.test.mjs` for provider tests including a stale local revision, read-only access, lost confirmation and changed content.

## Browser grid

Eight synthetic work items in `cases.json` each take both answer branches for all three starting points and four routes. A route uses local stickies, a Spec plus local stickies, FigJam alone, or both tools. Spec and board tests load saved connector responses. The browser exercises the editor, objection capture, proposal review, focused Grill and return. Every row checks the calling playbook, preserved facts or hypothesis, the chosen outcome, dissent, open questions, source links where applicable, the exact Markdown digest and the Alignment watch event. Some choices deliberately represent undesirable behavior. Passing means Workshop represented the choice faithfully.

The three state graphs are independent abstractions. The tests sample implementation traces and exhaust the declared case grid. They do not prove refinement, liveness, real service behavior, team consensus, or execution of downstream playbooks.
