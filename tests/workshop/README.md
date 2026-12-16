# Alignment Workshop

Run `node tests/workshop/verify.mjs` with Node 22+ and npm. The launcher prepares a private editor and renderer under the user cache. The first build needs the locked npm packages. Use `node skills/poteto-mode/scripts/workshop.mjs prepare` to warm a machine before offline use. Updating the editor requires checking each patch against the pinned build, renewing notices and repeating browser verification.

Use `node skills/poteto-mode/scripts/workshop.mjs open /path/to/new-session tests/workshop/orders.json` to explore the original order lab. Only this demonstration selects the returns policy tools. Use the example beside the launcher for an unrelated invitation design. Actual requests supply their own model. The lead keeps the listener active during the interview. No provider starts implicitly.

## Follow-up with the Figma integration

Coordinate with the separate Figma workstream. Its future integration should consume a specifically reviewed revision, its decisions and examples, retain stable links back to the working spec, and bring proposed edits back through review. A browser snapshot, an unsent local exercise and a kept draft do not establish operator acceptance. Keep access optional for personal and enterprise use across harnesses. This release has no Figma writes, public share or generic HTML export.

For browser regression tests, run `npm ci`, `npx playwright install chromium` and `npm test` in this directory. Set `CHROME` to use an installed Chromium binary instead of downloading one. The test uses two disposable loopback sessions and scripted replies. It requires no model login.
