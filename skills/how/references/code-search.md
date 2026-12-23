# Trace a code path

Start with the current source. Use native references or `rg` to find definitions, direct callers and tests. Follow aliases, re-exports and wrappers to the public entry points. Check where registration, configuration or a launch mode selects a different implementation. Read the binding and the selected code. When a build or launcher names hidden or generated paths, check those paths explicitly.

For a syntax pattern, use ast-grep if available. For a repeated pattern across files, use Semgrep if you have it and a trusted local rule. Set `rules` to the rule file, `scope` to the directory to check and `SEMGREP_LOG_FILE` to the system null device. Run from the checkout and inspect matches, errors and skipped files. If a tool fails or leaves gaps, search those paths directly.

```sh
SEMGREP_LOG_FILE=/dev/null semgrep scan --config "$rules" --metrics=off --disable-version-check --verbose --json "$scope"
```

## Cross-module calls

If you only know the behavior, search for a route, command name or message that triggers it. Trace the entry point to the implementation. For a known symbol, check each caller against the definition it imports. Report any link you cannot verify.

Leave optional code intelligence tools unused until the operator explicitly opts in, including checks of tool availability and version. With opt-in, consult an already available, permissively licensed tool approved for the project, such as [CodeGraph](https://github.com/colbymchenry/codegraph), if an overlooked consumer or check could change an example, scope, or verification. Treat results as leads. Check freshness against the current checkout, including local edits. Confirm leads in current source and consult existing contracts where relevant. Continue with ordinary source search, including when results are stale or unavailable. Use the request and accepted decisions for intent and scope. Use the existing verification checks to prove behavior and report any gaps in coverage.

When delegating, give each delegate a distinct question and any relevant paths. Ask them to verify the entry point and callers in source and cite the files and symbols they followed.

## Checking a change

When assessing a change, compare each distinct behavior at risk with the intended outcome. Use the owning step’s existing repro, pin or review check. Include a representative input and a relevant boundary case. Check equivalent inputs when identity or caching matters.

For edits, capture the baseline before changing code and replay the inputs through the real entry point afterward. Cite what confirms or rules out the effect and say what remains unresolved.

For a review, trace the reviewed base and head in source, keep the checkout untouched and execute code only when authorized in an isolated environment.
