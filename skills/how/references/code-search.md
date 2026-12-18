# Trace a code path

Start with the current source. Use native references or `rg` to find definitions, direct callers and tests. Follow aliases, re-exports and wrappers to the public entry points. Check where registration, configuration or a launch mode selects a different implementation. Read the binding and the selected code. When a build or launcher names hidden or generated paths, check those paths explicitly.

For a syntax pattern, use ast-grep if available. For a repeated pattern across files, use Semgrep if you have it and a trusted local rule. Set `rules` to the rule file, `scope` to the directory to check and `SEMGREP_LOG_FILE` to the system null device. Run from the checkout and inspect matches, errors and skipped files. If a tool fails or leaves gaps, search those paths directly.

```sh
SEMGREP_LOG_FILE=/dev/null semgrep scan --config "$rules" --metrics=off --disable-version-check --verbose --json "$scope"
```

## Cross-module calls

If you lead a cross-module trace, including one you delegate, and `gitnexus` is on PATH, run this from the checkout even when there is no `.gitnexus` directory. An external index can be local to the host. The sandbox needs access to both the registry and the index. For each GitNexus command set `GITNEXUS_LBUG_EXTENSION_INSTALL=load-only` and `GITNEXUS_NO_UPDATE_NOTIFIER=1`.

```sh
gitnexus status --json
```

Match the repository, branch or detached HEAD, and both commit IDs to the version you are tracing. Require `status` to be `up-to-date` and `contentDrift.status` to be `current`. Check uncovered files from source. If the result is missing, stale or uncertain, continue without the graph. Never build or refresh it during a trace.

For a verified index and a known symbol, set `symbol` to its name and `file` to its defining path relative to the checkout. Run from that checkout. Check the returned target and follow candidates in the source.

```sh
gitnexus impact "$symbol" --file "$file" --depth 8 --include-tests
```

With a verified index but only a concept to start from, try `gitnexus query "<concept>"`. Keyword search can fail while graph traversal works. Empty, partial or failed results leave the path open. If delegating, pass relevant paths and a distinct question to each delegate. Delegates verify their paths in source and leave graph queries to the lead.

## Checking a change

When assessing a change, compare each distinct behavior at risk with the intended outcome. Use the owning step’s existing repro, pin or review check. Include a representative input and a relevant boundary case. Check equivalent inputs when identity or caching matters.

For edits, capture the baseline before changing code and replay the inputs through the real entry point afterward. Cite what confirms or rules out the effect and say what remains unresolved.

For a review, trace the reviewed base and head in source, keep the checkout untouched and execute code only when authorized in an isolated environment.
