# Test an installed Workshop skill

Run these commands here with Node 26.13.1 on Apple silicon or Linux x64. Stop on a nonzero exit. Expect the browser to save and reopen the same edit.

```sh
npm ci --ignore-scripts --no-audit --no-fund
npx playwright install chromium --only-shell
npm test
```

The tests install a temporary copy of the skill and fetch its pinned release.
To use an archive you already have, run `node prebuilt.mjs /absolute/path/to/archive`.
Set `CHROME` to an existing browser executable to skip the browser installation.

The [preparation guide](../../docs/integration-build.md#prepare-workshop-before-going-offline) covers manual sessions.
The [Workshop application tests](https://github.com/mdsmithaustin/pstack-builds/tree/main/tests/workshop) run in PStack Builds.
