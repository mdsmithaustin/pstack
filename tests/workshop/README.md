# Alignment Workshop

Run `node tests/workshop/verify.mjs` with Node 22+ and npm. The launcher prepares a private editor and renderer under the user cache. The first build needs the locked npm packages. Use `node skills/workshop/scripts/workshop.mjs prepare` to warm a machine before offline use. Updating the editor requires checking each patch against the pinned build, renewing notices and repeating browser verification.

Use `node skills/workshop/scripts/workshop.mjs open /path/to/new-session tests/workshop/orders.json` to explore the original order lab. Only this demonstration selects the returns policy tools. Use the example beside the launcher for an unrelated invitation design. Actual requests supply their own model. The Workshop skill resolves the optional `alignment-workshop` role using Anyharness. Append the resulting flags to `open`, for example `--harness codex --model gpt-6.2-sol --effort medium`. Omitting the flags leaves a new session in manual mode. The local listener runs after the launch command exits. Only submitted feedback requiring interpretation starts a model call. CLI tool restrictions vary by harness. Use sanitized examples and a trusted local session. Check `status`, use `pause` for manual review and `close` when finished.

## Visual interview

Open `tests/workshop/waitlist.json` with the launcher. Choose **Keep waitlist priority** and **Next question**. Move the offer between 4:59 and 5:00. The strip shows times that give Bo different outcomes. Pick **Cap her offer at 5:05**, select **Review answers**, check **Save both** and choose **Send answers**. Use **Change** to revisit the first decision. An inactive check needs review.

**Open to everyone** leads straight to review. **I'd answer differently** sends a proposed alternative to the listener for consideration. The operator can still change the answer. Find **Replay saved scenario** under **All tools**.

Without a comparison experiment the interview searches for the shortest sequence that changes state, permission or event. It cannot infer missing rules. A comparison with three or four options can yield a tie for a particular choice.

## Follow-up with the Figma integration

Coordinate with the separate Figma workstream. Its future integration should consume a specifically reviewed revision, its decisions and examples, retain stable links back to the working spec, and bring proposed edits back through review. A browser snapshot, an unsent local exercise and a kept draft do not establish operator acceptance. Keep access optional for personal and enterprise use across harnesses. This release has no Figma writes, public share or generic HTML export.

For browser regression tests, run `npm ci`, `npx playwright install chromium` and `npm test` in this directory. Set `CHROME` to use an installed Chromium binary instead of downloading one. The tests use disposable loopback sessions and scripted replies. It requires no model login.
