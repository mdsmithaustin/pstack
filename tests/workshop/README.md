# PStack Workshop

Run `node tests/workshop/verify.mjs` with Node 22 or later. Use a private test cache. On the source build path, the test prepares the editor and renderer with npm. On a release path, `verify.mjs` and `coexist.test.mjs` require a ready cache before they run preparation.

## Prepare a test cache

For a release, set `archive` to the absolute path of the pinned local archive described in the Workshop preparation guide for [macOS](../../docs/integration-build.md#prepare-the-macos-release-offline) or [Linux](../../docs/integration-build.md#prepare-the-linux-release-offline). From the repository root, run

```sh
XDG_CACHE_HOME=$(mktemp -d) && export XDG_CACHE_HOME &&
node skills/workshop/scripts/workshop.mjs prepare --prebuilt "$archive" &&
node skills/workshop/scripts/workshop.mjs readiness
```

Stop if any command exits nonzero or readiness reports a status other than `ready`. Keep the same `XDG_CACHE_HOME` for the tests. The browser suite still needs npm for its test dependencies and the stock Lavish coexistence check.

With native Node 26.13.1 on Apple silicon or Linux x64, run `node prebuilt.mjs "$archive"` in this directory after installing the browser test dependencies. It serves the pinned archive for your platform in place of the release download. It checks failed downloads, offline editing and reuse, incomplete cache refusal and refusal of a changed skill. `node --test source-routes.test.mjs` checks with installer stubs which edited skills refuse and which select the source build on each release target.

## Manual sessions

For manual sessions, follow the [Workshop readiness and preparation guide](../../docs/integration-build.md#prepare-workshop-before-going-offline), using `skills/workshop/scripts/workshop.mjs` from the repository root. For editor updates, follow the [dependency update procedure](../../docs/integration-build.md#review-dependency-updates).

Use `node skills/workshop/scripts/workshop.mjs open /path/to/new-session tests/workshop/orders.json` to explore the original order lab. Only this demonstration selects the returns policy tools. Use the example beside the launcher for an unrelated invitation design. Actual requests supply their own model. The Workshop skill resolves the optional `alignment-workshop` role using Anyharness. Append the resulting flags to `open`, for example `--harness codex --model gpt-6.2-sol --effort medium`. Omitting the flags leaves a new session in manual mode. The local listener runs after the launch command exits. A completed round or feedback requiring interpretation starts a fresh model call. The launcher bundles the shared grilling reference with the listener. CLI tool restrictions vary by harness. Use sanitized examples and a trusted local session. Check `status`, use `pause` for manual review and `close` when finished.

## Reopen an Alignment Workshop draft

Prepare both versions with the same private cache. Set `previous` to the absolute path of `skills/workshop/scripts/workshop.mjs` in a checkout at `5e6451bc`. After installing the browser test dependencies, run `node tests/workshop/rename.mjs "$previous"` from the current repository root. A nonzero exit means the check failed. The test creates a disposable draft with the previous editor, reopens it in PStack Workshop, accepts an edit and checks the exported text.

## Conversation and review

For a Grilling round, switch focus in the agenda, say yes in Conversation, then answer several questions in one message. Revise one, discuss a different one and inspect the provisional answers in the brief. Resize a layout and check that opening the panel preserves a local draft. Compare the same entries in Preview and Markdown. Step through a sequence and switch between States, Preview and Code without changing the step or selecting an answer. Only **Next round** or an explicit request to continue starts review. A simple conversational round can carry unanswered questions forward. A replay with dependent rules needs its inputs settled first.

For a branching example, try an action from the chart and another from the prototype. Ask Conversation to show the same example as inline code, then as a state chart. Check the event trace, including any retry that stays in the same state. Switching labels must preserve which actions are possible, even when two states share a label. Resetting the example must leave the answer alone. The browser checks in `brief-first.mjs` also exercise dependent agenda items, live source edits, held changes, repeat notices and custom inputs.

## Visual interview

Open `tests/workshop/waitlist.json` with the launcher. Choose **Keep waitlist priority** and **Next question**. Move the offer between 4:59 and 5:00. The strip shows times that give Bo different outcomes. Pick **Cap her offer at 5:05**, select **Review answers**, check **Save both** and choose **Send answers**. Use **Change** to revisit the first decision. An inactive check needs review.

**Open to everyone** leads straight to review. **Other** accepts a custom answer through the same review controls. Try `Q2: Other — Give Ana an undo window. How long?` in Conversation. Check that neither listed option is picked and the next question carries the intent. Find **Replay saved scenario** under **All tools**.

Switch to **Text** and reply in Conversation with `Q1: B`, then `Q2: A`. The same picks in Visual use **Keep waitlist priority** and **Honor the original deadline**. A live listener checks the brief and the active decisions once for the submitted round. All independent follow-ups arrive together, unpicked. Visual steps through them individually. Text shows the complete round and accepts several answers in one message, one per line. A partial answer survives reload without another model call. Expand updated examples to see the added steps and revisit their source answers. The lead receives private project checks with `watch DIR 90` and supplies evidence with `resolve DIR finding.json`. The listener resumes automatically. See [supervision](../../skills/workshop/references/interactive-workshop.md#supervise-the-interview). A proposal is never acceptance.

Without a comparison experiment the interview searches for the shortest sequence that changes state, permission or event. It cannot infer missing rules. A comparison with three or four options can yield a tie for a particular choice.

## Independent ballots

Add `"reviewers": ["Instructor", "Front desk"]` to the top level of a copy of the input. From **Poll reviewers**, start a poll, download one HTML ballot per slot and open them separately. Choose different answers and explain why. **Prepare response** produces text or a JSON file to return. Import both and close the poll. The operator still has to choose. Only the selected question and example go in the ballot. No session link, other votes, source images or authorization travel with it.

The grilling test exercises generated scenarios, replay against the originating example, a private evidence check and a lead handoff. Watch for a single event with `signal DIR` or read the private request with `watch DIR 90`. Check `status DIR` after a pause.

## Idea lab

Run `node ideas.mjs` for a headless interview with the waitlist fixture. It verifies fast local lookups, scoped alternatives, a mix of results, a prediction, a field test through reload, the Markdown record and an unsent custom answer. The temporary CLI fails if called.

To try it by hand, send `Q1: B`, open **Idea lab** on Q2 and vary who can book at 4:48 and 4:59. Check the result against both original options. Add a situation of your own and try **Draft as Other**. Check the answer in Decisions before sending.

## Figma decisions

Use the [capture format](../../skills/workshop/references/workshop-design.md#reference-for-a-decision) and [refresh and transfer steps](../../skills/workshop/references/interactive-workshop.md#refresh-and-transfer-a-decision). For live MCP see [live frame links](../../skills/workshop/references/interactive-workshop.md#live-figma-frames). `node live-figma.mjs` uses simulated tool results to test intake, deduplication, changed evidence, incomplete reads and lost permissions. No Figma account or MCP connection is needed by the regression suite. `node snapshots.mjs` checks frame matching, data and image changes, stale keys, discard, offline transfer and tampering in disposable sessions. `node --test figma.test.mjs` covers the separate review path.

For browser regression tests, run `mise exec -- npm ci --ignore-scripts` (or `npm ci --ignore-scripts` without mise), `node_modules/.bin/playwright install chromium` and `npm test` in this directory. Set `CHROME` to use an installed Chromium binary instead of downloading one. The tests use disposable loopback sessions and scripted replies. It requires no model login.

## One review and walkthrough

Run `node frame-review.mjs` to test a selected passage, a chat link, paste into the brief’s frame dialog, failed reads, discard, duplicate links, stale revisions, unchanged checks and portable replay. It uses a disposable Codex transport double and local Chromium. The exported walkthrough must navigate offline without changing the session.
