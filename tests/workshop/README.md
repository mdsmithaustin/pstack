# Test an installed Workshop skill

Run these commands here with npm and Node 26.13.1 on Apple silicon, Linux x64 or Linux ARM64. Stop on a nonzero exit. Expect the browser to save and reopen the same edit.

```sh
npm ci --ignore-scripts --no-audit --no-fund
npx playwright install chromium --only-shell
npm test
```

The release check installs a temporary copy of the skill and fetches its pinned release. It also checks that the listener receives the installed Grilling reference. On source targets, `npm test` runs the launcher tests and skips the release check.
To use an archive you already have, run `node prebuilt.mjs /absolute/path/to/archive`.
If you set `CHROME` to an existing Chromium executable, omit the Playwright install command.

The [preparation guide](../../docs/integration-build.md#prepare-workshop-before-going-offline) covers manual sessions.
The [Workshop application tests](https://github.com/mdsmithaustin/pstack-builds/tree/main/tests/workshop) run in PStack Builds.
