# Contributing to pstack

This page covers the local checks, the git hooks, and how they relate to CI. For what the port changes and how to sync from upstream, see [PORTING.md](./PORTING.md). For the eval suites, see the [evals guide](./evals/README.md).

[Agent instructions are source code](./AGENTS.md). Classify, review and test changes by their effect on agent behavior, regardless of file extension.

## Contributor checks

CI uses Python 3.14, Bun 1.4.0, and Node 24.11.0 with its bundled npm 11.6.1. The integration job uses Node 26.13.1, which the prebuilt Workshop release needs. [`toolchain.json`](./toolchain.json) holds every minimum and pin. Change a version there first, then run `python3 -m unittest discover -s tools -p test_toolchain.py`. It names each file that disagrees and fails until all match. The weekly [external pins check](.github/workflows/external-pins.yml) warns when a value differs from PStack Builds. For the git hooks, create the local virtual environment in the main checkout, install the `skill-ci` command, and install the hooks. The gate selects its interpreter separately, as described below.

```sh
python3 -m venv .venv
uv tool install git+https://github.com/mdsmithaustin/skill-ci.git
lefthook install
```

Run the local gate tiers from the repository root:

```sh
tools/gate-check.sh lint
tools/gate-check.sh test
```

The [gate script](./tools/gate-check.sh) lists the checks in each tier. Lint checks local Markdown links, skill references, the [harness-adapter line](#harness-adapter-line), the [mode entry byte budget](./tools/check-mode-entry-size.py), personal paths, the agent bundle and promise evidence. The test tier runs the Workshop launcher checks, tools and promise suites, Bun tests and type checks. Run both tiers before submitting a change.

Run `mise run workshop-test` for the Workshop checks alone. A nonzero exit means a check failed. See the [Workshop test guide](tests/workshop/README.md) for release targets, prerequisites and application tests.

The statechart suite runs its TLC-dependent tests only when `TLA2TOOLS` names `tla2tools.jar`, and skips them otherwise. `JAVA` names the Java binary and defaults to `java` on `PATH`. The `skills-bun` job in `lint.yml` runs the suite on every pull request. It has no TLC, so it skips those tests. The `statechart-tlc.yml` job runs the suite again with TLC, only when a change touches `skills/statechart/`, `tests/skills/statechart/`, `tools/ci-tlc.sh` or that workflow. It downloads the jar that `TLC_TOOL` in `skills/statechart/scripts/run.ts` pins, checks its sha256, sets `TLA2TOOLS` to the jar and `JAVA` to the runner's Java of the version `JAVA_TOOL` pins, and fails when no test runs or when a test skips for lack of TLC. The render tests install Pele and Mermaid with npm into `~/.cache/statechart`, so they need the network. That job is not a required check, because a path-filtered workflow that does not run would leave a required check pending. The live Lean tests in `tests/skills/statechart/scripts/test/lean-live.test.ts` run only when `LEAN_SYSROOT` names a Lean v4.34.1 toolchain root, and skip otherwise. The `statechart-lean.yml` job runs them for changes to `skills/statechart/`, `tests/skills/statechart/` or the Lean workflow itself. It downloads the Linux x86_64 Lean release that `skills/statechart/scripts/lean/toolchain.ts` pins, checks its sha256, sets `LEAN_SYSROOT` to the unpacked root, runs only `lean-live.test.ts`, and fails when no test runs or any test skips. It is not a required check, for the same reason as the TLC job. Run those tests with `LEAN_SYSROOT` set before a change to `skills/statechart/scripts/lean/Extract.lean` when you want the result before pushing.

`python3 tools/check-personal-paths.py` scans the names and current contents of every Git-tracked file for concrete account names below `/Users/<account>` or `/home/<account>`. It scans symlink target spelling without following the link, skips contents containing NUL bytes as binary, and decodes other bytes with UTF-8 replacement. Filenames are checked even for binary files. Exact file-scoped content exceptions cover existing synthetic fixtures. An unused exception fails the default working-tree check used by the gate and CI. Index and pushed-tip modes suppress exact known synthetic matches without requiring every fixture to exist in each snapshot. Diagnostics redact account names and identify the file and line without printing source contents. Line 0 identifies a filename finding. Exit 1 means a personal path was found. Exit 2 means file acquisition or exception validation failed, or no tracked text files were inspected. A successful scan exits 0 and reports the number of tracked text files checked. Pre-push exits 0 without scanning when Git supplies no nondeleted local tips. The `skills-tools` job in `lint.yml` runs this checker explicitly, alongside the shared skill-ci checks.

The script needs neither mise nor the main checkout's `.venv`. It selects `PSTACK_GATE_PYTHON` when set to a Python executable, then `$HOME/.local/share/mise/installs/python/3.14.7/bin/python3.14`, then `uv` on PATH with Python 3.14. It exits 2 without running a check if that interpreter is older than the minimum. Otherwise the checks also get it as `python3`. This gate runner choice uses the environment's `HOME`. The native evaluators derive their confined runtime paths from the operating system account database, as documented in [the promise suite README](./evals/promises/README.md#run-the-model-free-checks). The native version pin is deliberate because Python 3.12 fails the native fsmonitor control on the reviewed host. The test tier also needs Bun, Node, `rg`, `jq`, `gh`, and `openssl` on `PATH`. For the integration inventory tests, see the [Git and Python prerequisites](tools/integrations/README.md). `mise run gate-lint` and `mise run gate-test` wrap the same script.

Run `python3 -m unittest tools.test_subagents tools.test_brief_clauses` to check installed personas and delegate briefs as CI does. A nonzero exit or zero tests means the check failed.

`.no-mistakes.yaml` runs the `lint` tier and then `skill-ci check` as the gate's Lint step. It leaves the Test step to the pipeline's targeted checks, because no-mistakes reserves `commands.test` for targeted validation of the change, not a full suite that mirrors CI. Run the `test` tier yourself before a large change. GitHub CI remains authoritative and additionally runs the Docker oracle and maintained canon suites, the [optional integration builds](docs/integration-build.md#required-build-before-distribution), the Linux worktree-audit job, and, for statechart changes, the statechart TLC and Lean jobs. Those checks stay outside the local gate tiers. The required `skills` check is a gate job in `lint.yml` that runs after the parallel `skills-*` jobs and passes only when every one of them succeeds. Add a new CI test group as another `skills-*` job and list it in the gate's `needs`; `tools/test_repository_hardening.py` fails when one is missing. CI cancels superseded pull-request runs of `lint.yml`, `skill-checks.yml`, `statechart-tlc.yml`, and `statechart-lean.yml`; runs on main never cancel. `lint.yml` does not run on pushes to main. The required checks are strict, so a merged tree is the tree its pull request already passed; `lint.yml` instead runs the full suite on main daily at 09:17 UTC and on manual dispatch, which also catches drift in unpinned inputs such as the skill-ci install. `skill-checks.yml`, `statechart-tlc.yml`, and `statechart-lean.yml` still run on pushes to main. The gate fills PR bodies from `.github/pull_request_template.md` through `pr.template`, omits intent from them, keeps a minimal appendix with the risk line and head attestation, and protects `.github/workflows/**` and `.github/rulesets/**` from automatic repairs.

The repository also enables CI repair for green GitHub PRs that are behind main. No-mistakes carries Review approval only when it proves a pure replay.

To reproduce the Docker suites and installation probe manually, use the commands below. Follow the [application and grader instructions](./evals/canon/README.md) for their prerequisites.

```sh
docker pull python:3.12-slim@sha256:229a2c5bfa27522db7815ea81f9bed70af17ccb9de9fc7ad142b1877b5830d36
(cd evals/verify-commands/oracles && python3 -m unittest -v test_check_plan)
(cd evals/canon && python3 -m unittest -v)
.venv/bin/python tools/probe-subagent-install.py
```

Each command exits nonzero on failure. Each unittest command must report tests, not a zero-test success.

Run the selective Gatekeeper installation tests from the repository root with the same pinned installer as CI. Keep only scripts the skill needs at runtime in its directory. Put Gatekeeper build tools in `tools/integrations/gatekeeper/`. The tests check for build files in copies and symlinks, missing dependency links, and incompatible references.

```sh
npm exec --yes --package=skills@1.11.0 -- python3 -m unittest -v tests/skills/gatekeeper/test_install.py
```

A nonzero exit or a summary without all five tests means the check failed.

Run the Gatekeeper routing checks from the repository root. They cover owner selection, linked worktrees, recovery holds, and the exclusions for disposable trials.

```sh
python3 -m unittest -v tests/skills/gatekeeper/test_routing.py
```

A nonzero exit or a zero-test summary leaves the routing check incomplete.

When you change `gated-publish.md` or `usage-limit-recovery.md` under `skills/poteto-mode/references/`, update the corresponding SHA-256 digest in [Gatekeeper’s reference check](skills/gatekeeper/scripts/check-references.py). Run the installation tests to catch stale digests.

The pre-commit hook runs the cross-suite-reference and personal-path checks with the main checkout's `.venv/bin/python`, from any worktree, and `skill-ci check --fast`, which runs the frontmatter, trigger declaration coverage, content, and staged PII checks. The personal-path pre-commit check uses `--source index` to inspect staged blobs, even when unstaged edits differ. The pre-push hook uses `--source pre-push` with Lefthook stdin forwarding to inspect each nondeleted local tip supplied by Git, and runs the [harness-adapter line](#harness-adapter-line) check and the full `skill-ci check`. The personal-path check scans tip snapshots, not published base history. The default working-tree mode remains the gate and CI interface. For the full skill checks, hook configuration check, and whitespace check:

```sh
skill-ci check
lefthook validate
git diff --check
```

Each command exits nonzero when its check fails.

For guide-promise checks and general live playbook evals, see the [suite guide](evals/promises/README.md).

Behavioral eval manifests and their oracles live at the repository root under `evals/<skill>/`, never inside a skill directory. `npx skills` copies a skill directory verbatim to every consumer and offers no exclude mechanism, so eval material placed there would ship to everyone who installs the skill. `tools/test_eval_artifacts.py` fails if an `evals` or `eval-runs` directory appears under `skills/`. The same reasoning keeps tests out: they live under `tests/`, mirroring their path under `skills/` (`tests/skills/poteto-mode/scripts/`, and `tests/skills/setup-pstack/scripts/`), and the same test fails if a tracked file under `skills/` matches a test-file pattern. The `.gitignore` rules `**/evals/**/runs/` and `**/eval-runs/` keep raw run transcripts out of git wherever a run writes them.

Keep development-only package scripts, dependencies, and compiler configuration under `tests/` as well. Keep runtime dependency manifests and their lockfiles with the skills that use them.

To run the Poteto Mode and PR Recap Bun checks separately, first run `bun install --frozen-lockfile` in `skills/poteto-mode/scripts/`, `tests/skills/poteto-mode/scripts/`, and `skills/pr-recap/scripts/sketch/`. Run `bun run test` in `tests/skills/poteto-mode/scripts/` and `tests/skills/pr-recap/`. Run `bun run typecheck` in `tests/skills/poteto-mode/scripts/` to compile both the watcher source and its tests in strict mode without emitting files.

`.skill-ci.toml` pins the skill-ci release used by GitHub Actions, the git hooks, the no-mistakes Lint step, the mise tasks, and the manual development comparisons. The `skill-ci` command reads that pin and runs that version from any checkout or worktree, and it needs `uv` on your PATH. `skill-ci check` runs the frontmatter and trigger declaration coverage check, the content check with `tools/skill-content-conventions.json`, and the whole-tree PII scan. `evals_dir` points it at the manifests, so for every `evals/**/shared-benchmark.json` it also runs `skill-benchmark validate --strict-leakage` and then `skill-benchmark audit-manifest --fail-on-blockers --strict-judge`, skipping the audit when the manifest has no cases. It runs the harness that the pinned skill-ci release installs, never whatever `skill-benchmark` is on your PATH.

Use `skill-ci review` to compare skills and discuss changes locally. When local review history is available, `skill-ci check` warns about open comments on changed Markdown files in the review target. These warnings leave the exit status unchanged.

The repository pin updates the runner. If you installed the v1.5.0 launcher, upgrade it separately to get the review command and warnings.

```sh
uv tool install --force git+https://github.com/mdsmithaustin/skill-ci.git
```

`mise.toml` adds a one-line task for each check and run command, such as `skill-check` for `skill-ci check`. A mise older than 2026.8.9 asks you to run `mise trust` once.

```sh
mise run skill-lint
mise run skill-validate
mise run skill-audit
```

Local runs and CI read the same pin, and each run prints `skill-ci <version> (<commit>)` first, so the two logs show the commit they ran. Check for an existing PR from the [daily updater](./docs/integration-build.md#review-dependency-updates) before running `skill-ci update` to move the pin manually.

The pinned skill-ci runner validates declared `skill_paths`. Both `skill-ci validate` and `skill-ci audit` reject a manifest if an entry does not exist inside the manifest's skill root. `tools/test_eval_artifacts.py` also fails when any manifest under `evals/` names a path that is not a file.

`skill-audit` is stricter than CI on one point. CI skips `audit-manifest` for a manifest with no cases, and the task audits every manifest it finds, so an empty manifest fails locally and passes in CI. Nothing in this repository has one today.

`skill-ci trigger <skill>` and `skill-ci run <skill>` spend model budget on your own logins and never run in CI. Both write to a new directory under `<checkout>.eval-runs/<skill>/`, beside the checkout. Pass `--out` to write under `evals/` instead. skill-ci refuses an output directory inside the skill package.

```sh
skill-ci run skills/unslop --out evals/unslop/runs/$(date +%Y%m%d-%H%M%S)
```

`evals_dir` in `.skill-ci.toml` points every command at `evals/`. Delete it and `check`, `validate`, and `audit` search `skills/`, find no manifest, and still exit 0, so `tools/test_eval_artifacts.py` pins its value.

`tools/skill-trigger-cases.json` checks deterministic trigger declaration coverage. It confirms that every shipped skill has a realistic request, literal description anchors, and the expected invocation policy. `implicit_allowed` is false exactly for the skills whose `agents/openai.yaml` sets `allow_implicit_invocation: false`. It does not measure model-routing accuracy.

### Harness-adapter line

A skill has the line that reads [harness-adapter.md](skills/anyharness/references/harness-adapter.md) only when it needs the adapter. `python3 tools/skill-references.py --adapter-line` prints each problem and exits 1 in these cases:

- A skill has no such line, but it or a file it loads uses a `$<name>`, `%<tool>` or `@<agent-name>@<role>` token, a relative Markdown link, or `<installed skills root>`.
- A skill has the line, but neither it nor a file it loads uses any of those.
- The line comes after the first use or after the first file whose load leads to one, or appears twice.

A loaded file is any tracked Markdown file under `skills/` that the text names by path, except another skill's `SKILL.md`. Tokens and links in code font or code blocks don't count. Paths there do.

Some skills keep the line because their prose relies on a rule the adapter defines, such as how to brief a delegate. List such a skill in `RELIES_ON_ADAPTER` in [skill-references.py](tools/skill-references.py), with the passage that relies on the adapter and the reason. The check fails when an entry's passage or line is gone, when the passage appears only in code font or a code block, when the passage comes before the line, or when the skill gains a token, link or path that needs the adapter anyway.

The pre-push hook runs this check on the working tree. `tools/test_skill_references.py` repeats it in the lint tier and in CI. `skill-ci check` does not run it.
