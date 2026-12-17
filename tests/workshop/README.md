# Alignment Workshop

Run `node tests/workshop/verify.mjs` with Node 22+ and npm. The launcher prepares a private editor and renderer under the user cache. The first build needs the locked npm packages. Use `node skills/workshop/scripts/workshop.mjs prepare` to warm a machine before offline use. Updating the editor requires checking each patch against the pinned build, renewing notices and repeating browser verification.

Use `node skills/workshop/scripts/workshop.mjs open /path/to/new-session tests/workshop/orders.json` to explore the original order lab. Only this demonstration selects the returns policy tools. Use the example beside the launcher for an unrelated invitation design. Actual requests supply their own model. The Workshop skill resolves the optional `alignment-workshop` role using Anyharness. Append the resulting flags to `open`, for example `--harness codex --model gpt-6.2-sol --effort medium`. Omitting the flags leaves a new session in manual mode. The local listener runs after the launch command exits. Only submitted feedback requiring interpretation starts a model call. CLI tool restrictions vary by harness. Use sanitized examples and a trusted local session. Check `status`, use `pause` for manual review and `close` when finished.

## Visual interview

Open `tests/workshop/waitlist.json` with the launcher. Choose **Keep waitlist priority** and **Next question**. Move the offer between 4:59 and 5:00. The strip shows times that give Bo different outcomes. Pick **Cap her offer at 5:05**, select **Review answers**, check **Save both** and choose **Send answers**. Use **Change** to revisit the first decision. An inactive check needs review.

**Open to everyone** leads straight to review. **I'd answer differently** sends a proposed alternative to the listener for consideration. The operator can still change the answer. Find **Replay saved scenario** under **All tools**.

Without a comparison experiment the interview searches for the shortest sequence that changes state, permission or event. It cannot infer missing rules. A comparison with three or four options can yield a tie for a particular choice.

## Figma decisions

Use the [capture format](../../skills/workshop/references/workshop-design.md#reference-for-a-decision) and [refresh and transfer steps](../../skills/workshop/references/interactive-workshop.md#refresh-and-transfer-a-decision). For live MCP see [live frame links](../../skills/workshop/references/interactive-workshop.md#live-figma-frames). `node live-figma.mjs` uses simulated tool results to test intake, deduplication, changed evidence, incomplete reads and lost permissions. No Figma account or MCP connection is needed by the regression suite. `node snapshots.mjs` checks frame matching, data and image changes, stale keys, discard, offline transfer and tampering in disposable sessions. `node --test figma.test.mjs` covers the separate review path.

For browser regression tests, run `npm ci`, `npx playwright install chromium` and `npm test` in this directory. Set `CHROME` to use an installed Chromium binary instead of downloading one. The tests use disposable loopback sessions and scripted replies. It requires no model login.
