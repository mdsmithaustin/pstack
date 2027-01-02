# Rebuild PStack Gatekeeper from local inputs

Use this pilot recipe from the PStack checkout on Linux amd64 or macOS arm64.
Put Python 3.14 or later, Git and exactly Go 1.27.5 on `PATH`.
Online collection also needs curl.
Use a new directory for each output. Its parent must exist. Keep the build
output outside the input directory.

## Collect while online

```sh
work=$(mktemp -d)
python3 -IB tools/integrations/gate.py collect --output "$work/inputs"
```

Collection uses curl for the pinned source archive and patch from PStack
Builds and the public Go proxy for modules. It checks both SHA-256 digests and
uses Go to verify modules against the archived `go.sum`. A checksum error or
a change to either module file stops collection.

Keep the complete input directory, the matching PStack checkout and the
toolchain together. Protect `inventory.json` with the rest of your trusted
recovery media. Its hashes detect file changes. They cannot authenticate a
replacement inventory.

## Rebuild the legacy gate offline

Before an offline build, disconnect external networking. Allow local
sockets for the wrapper tests. Set `work` to the absolute path of the
directory that contains the restored `inputs` if you changed hosts.

```sh
python3 -IB tools/integrations/gate.py build --inputs "$work/inputs" --output "$work/engine"
```

A nonzero exit means the operation failed.
The build checks the inventory and uses fresh caches, the local file proxy
and the native target with CGO disabled. The wrapper applies the patch and
requires a passing `TestPstack` test in each of eight packages before compilation.
Look for `pstack-gatekeeper`, `LICENSE`, and `build-id` under `engine`.
The `build-id` file contains the existing managed engine's legacy IPC
identifier.
This is the [source build key](../../docs/integration-build.md#prepare-and-activate).
The [legacy rebuild test](../test_offline_gate.py) activates this build through the
[source build launcher](../source_build.py), which selects the local source build.

## Rehearse a Gatekeeper upgrade offline

The `candidate` command builds both the legacy gate and the Gatekeeper
candidate from the same verified inputs. Both builds run the `TestPstack`
checks above. The candidate also checks the CLI mutation policy, refusal guidance,
empty status and log help, branch recovery commands, daemon service selection
and private versus managed delivery. Keep the
checkout with the [Gatekeeper patch](gatekeeper.patch) and
[temporary wrapper patch](candidate-wrapper.patch).

Choose a candidate output directory whose final name is not `pstack-nm`.
The executable reserves that parent directory name for managed gates.

```sh
python3 -IB tools/integrations/gate.py candidate --inputs "$work/inputs" --output "$work/candidate"
"$work/candidate/pstack-gatekeeper" --version
```

The rehearsal activates the legacy gate under its source build key.
When the wrapper selects a different release key, the rehearsal uses the
[source build launcher](../source_build.py).
A nonzero exit from either command means the rehearsal failed. Check for
`passed legacy upgrade and rollback`. The output directory contains
`pstack-gatekeeper`, the original upstream `LICENSE`, and `build.json`.
Compare the candidate's own version, build ID, and upstream revision from
`--version` with `build.json`. The build ID is the first 24 hexadecimal
characters of `input_sha256`. The digest covers the recorded build inputs,
including the candidate version, upstream repository, revision and source
hash, Go version, target, input inventory, recipe, patched wrapper,
managed registration script, and combined source patch. Check the SHA-256 hashes in `files` against the
packaged executable and license.

Use `-v` to print the same version. Use `-h` or `--help` to inspect a
command without a registration. For example, run
`"$work/candidate/pstack-gatekeeper" axi run --help`. A nonzero exit or
a missing `pstack-gatekeeper axi run` usage line indicates a failed check.
The rehearsal checks help for each listed command. The candidate requires
attended approvals and omits `--yes`.

### Select the command for a disposable checkout

Without a trial or managed home, the package supports only help and version.
Profile validation requires the selected home. The `axi run --pstack-profiles`
flag applies to both attended modes.

Use only the binary and home for the same build. Keep these values private.

- For the managed rehearsal, the temporary wrapper returns `binary` and
  `environment.NM_HOME` from `readiness`. Use those absolute paths as
  `binary` and `home`. The registered file retains the name `no-mistakes`.
  The recipe uses it for `axi status --branch main` in each worktree.
- For an existing private trial, set `binary` to the packaged executable
  that initialized it. Set `home` to that trial's absolute `NM_HOME`.
  Trial readiness does not return the managed fields.

The managed rehearsal checks plan previews and accepted launch arguments
for Push and PR with `NM_HOME` unset and with it set to an unrelated directory.
The temporary wrapper validates profiles using the registered gate's home.
Within a disposable managed rehearsal, use its temporary wrapper to prepare
a new run.
Preview `plan` with the chosen `--harness`, `--builder` and authorized
`--endpoint push` or `--endpoint pr`. Check reviewer, builder and prose roles
against the project's `.agents/anyharness-models.md` and then the host's
`~/.agents/anyharness-models.md`. Confirm branch custody and the endpoint.
Repeat the same plan with `--accept` and its reviewed digest. Stop if the
returned binary or home differs from readiness. Pass the accepted plan's
entire `arguments` array exactly once as separate arguments after `axi run`,
then supply intent. Keep the profile JSON, `--no-publish-intent` and any
endpoint flags unchanged. Push alone includes `--skip pr`. If the accepted
plan is unavailable, stop.

For a new private trial, start on the default branch in a fresh disposable
clone with an `origin` remote and no gate. Check that Git can create
commits in the clone. Use an absolute path for `work`.
Keep the package and intent file outside the checkout.

The example creates a feature branch and commits a sample change.
Use a clone where `gatekeeper-trial.txt` does not exist. Stop on any
error. An absolute home ending in `pstack-nm-trial` selects a private
daemon without a user service. Keep its socket path short.

```sh
binary="$work/candidate/pstack-gatekeeper"
git switch -c gatekeeper-trial || exit 1
(set -C && printf '%s\n' 'Gatekeeper trial' > gatekeeper-trial.txt) || exit 1
git add -- gatekeeper-trial.txt || exit 1
git commit -m 'Add a Gatekeeper trial note' || exit 1
trial=$(mktemp -d /tmp/gate.XXXXXXXX) || exit 1
intent_file="$trial/intent.txt"
printf '%s\n' 'Add a Gatekeeper trial note' > "$intent_file" || exit 1
home=$(cd "$trial" && pwd -P) || exit 1
home="$home/pstack-nm-trial"
mkdir -m 700 "$home" || exit 1
NM_HOME="$home" "$binary" init --skip-user-skill && git status --short
```

Initialization requires `--skip-user-skill` and refuses an existing gate.
Before launch, confirm the commit succeeded and `git status --short`
printed nothing. The gate refuses the default branch and a dirty working
tree. For a different change, commit it on your feature branch and put its
goal in the external intent file.

Keep Push, PR and CI excluded in private trials.
The candidate enforces these exclusions even if you omit `--skip push,pr,ci`.
Start a private validation directly with
`NM_HOME="$home" "$binary" axi run --intent-file "$intent_file" --skip push,pr,ci`.
If you chose a trial profile, pass its JSON as one argument to
`--pstack-profiles`. Otherwise omit the flag and its value.
In both modes, new runs require one nonempty intent
via `--intent`, `--intent-file` or `--intent -`.
To reattach to a matching active run, use `NM_HOME="$home" "$binary" axi run`
without new intent or plan arguments. Use
`"$binary" axi run --help` to inspect the options. For trial plans through the
installed wrapper, see [Plan one review](../../docs/integration-build.md#plan-one-review).

Help marks trial commands such as `init`, `sync` and `daemon start` as
`trial-only`. Managed gates support `axi sync` and `daemon status`.

### Use a returned command

Treat a returned `run_pipeline` command as a template. Replace its intent
placeholder. For managed launches, replace `<accepted plan arguments>`
with the entire accepted array exactly once. For trials, the brackets mark
an optional pair. If you selected a profile, pass `--pstack-profiles` once
followed by the complete profile JSON as one argument. Otherwise omit the
pair. Never pass the brackets or placeholder text.

For structured calls, check the action and arguments first. Replace the
initial `pstack-gatekeeper` token with the selected absolute `binary`.
Pass the remaining arguments as separate values with `NM_HOME` set to
`home` for that process. Never evaluate returned text as shell code.

To run a reviewed command by name in a child shell, bind the name for that
shell only. For example, use this for `pstack-gatekeeper axi status`.

```sh
(
    set -e
    command_dir=$(mktemp -d)
    trap 'rm -f "$command_dir/pstack-gatekeeper" && rmdir "$command_dir"' EXIT
    printf '%s\n' '#!/bin/sh' 'exec "$PSTACK_GATEKEEPER" "$@"' > "$command_dir/pstack-gatekeeper"
    chmod 700 "$command_dir/pstack-gatekeeper"
    PATH="$command_dir:$PATH" PSTACK_GATEKEEPER="$binary" NM_HOME="$home" /bin/sh -c 'pstack-gatekeeper axi status'
)
```

A nonzero exit means the check failed. Confirm the output describes the
selected repository. Once the trial has no active runs, run
`NM_HOME="$home" "$binary" daemon stop`.
A nonzero exit or a remaining `$home/socket` means cleanup is incomplete.
Keep the executable and trial home intact until shutdown succeeds.
The trial-only `daemon uninstall` command neither inspects nor removes
services. It leaves the private daemon running. On macOS, it refuses when
pipeline runs are active. On Linux, it reports that service removal is
unavailable without checking for active runs.

### Check the upgrade

The recipe activates the legacy build in a disposable repository. It checks
that pending work blocks an upgrade, then upgrades from a linked worktree.
The preview and readiness check identify the candidate as PStack Gatekeeper.
The recipe checks the branch inventory and active build in both worktrees, rolls back
with an empty cache, and compares the original database, executable, and Git
settings. After deactivation, it checks that an upstream registration blocks
activation. After each wrapper call and the trial's `init --skip-user-skill`
attempt, the checks require the existing skill directory tree and contents of
`.agents/skills/no-mistakes/SKILL.md` to stay intact, with `.claude/skills`
absent. The retained-archive test also checks that profile validation and
rejected trial commands leave both skill directories absent before initialization.

The candidate omits automatic skill installation and refresh, automatic
update checks, the `skill` command, and the `update` command.

Use the legacy and upgrade rehearsal outputs for local staging only. Both
commands use temporary caches. When the rehearsal exits, its temporary
wrapper and disposable registration are removed.

For live repositories, follow the
[Gatekeeper setup procedure](../../docs/integration-build.md#prepare-and-activate).

### Rehearse the switch to the isolated package

Use a disposable clone with a managed PStack pilot, an absolute local path for
origin and a cached `origin/HEAD`. Keep the original pilot wrapper
(`no-mistakes.py`) and its support files, the entire
[isolated package](../../docs/integration-build.md#build-and-use-the-local-gatekeeper-package)
and the same private state directory throughout the test. Prepare the pilot
with a dedicated disposable `XDG_CACHE_HOME`. Keep the packages and private
state outside that cache so the rollback rehearsal can run with an empty cache.
Set `launcher` to the absolute path of the isolated package's
`bin/pstack-gatekeeper`. Use the absolute path of the original pilot wrapper in
each worktree. Unset `PSTACK_GATEKEEPER_HOME`.

Both upgrade and rollback require a readable cached default branch. The launcher
refuses either switch if `.pstack-gatekeeper.yaml` exists at the cached default
commit or at HEAD in any worktree. The older client cannot enforce that policy.
Keep team policy intact. The launcher also refuses either switch if shared Git
settings or any worktree's settings contain an `includeIf.hasconfig:` include,
or if `branch.*.remote`, `branch.*.pushRemote` or `remote.pushDefault` selects
either `no-mistakes` or `pstack-gatekeeper`. A switch could activate or strand
that selection.
If a command stops early, follow [interrupted switch recovery](#recover-an-interrupted-switch).

1. Follow the [idle and custody checks](../../docs/integration-build.md#upgrade-or-roll-back)
   for the pilot. Record its build, generation and gate path from `readiness`.
2. In a linked worktree, run `"$launcher" upgrade`. Stop on a nonzero exit.
   Confirm `status` is `preview`. Review the current and target builds,
   remote names, gate paths, affected worktrees and publication destination.
   The preview checks whether Git can restore the exact configuration bytes
   when switching back. Stop if the preview refuses the configuration.
   Record `config_sha256` from the upgrade preview and leave the shared Git
   configuration unedited between the switch and rollback.
3. Run `"$launcher" upgrade --accept '<digest>'` with the reviewed digest.
   Stop on a nonzero exit. Run `"$launcher" status` in every worktree.
   Each call must report `managed` with `pstack-gatekeeper` as the owner.
   Check that the original pilot wrapper's `readiness` reports `conflict` in
   every worktree.
4. Run `"$launcher" recover`. For a retained pilot it recommends rollback only.
   The isolated launcher refuses deactivation until you restore the pilot.
   Return branch custody and stop the private isolated daemon using the
   installed `pstack-gatekeeper` binary in the generation's home, two directory
   levels above the approved target gate path. Set `PSTACK_GATEKEEPER_HOME` to
   that home for the engine's `daemon status` and `daemon stop` commands only.
   Stop on a nonzero exit or if the daemon is still running.
   Empty the dedicated disposable build cache and disconnect external networking.
   Run `"$launcher" rollback`.
   Stop on a nonzero exit or if the status differs from `preview`.
   Check the previous build and gate path against the original pilot.
   Save both remote names and gate paths from this preview too.
   Run `"$launcher" rollback --accept '<digest>'` with the new digest.
   Stop on a nonzero exit. Verify `managed` status and the original generation
   and gate path with the pilot wrapper's `readiness` in every worktree.
   Compare the SHA-256 of the shared Git configuration with the recorded digest.
5. To deactivate after rollback, use the pilot wrapper's
   [managed lifecycle commands](../../docs/integration-build.md#upgrade-or-roll-back).
   If `.no-mistakes.yaml` still requires a gate, check every worktree after
   deactivation. The pilot wrapper's `readiness` and the isolated launcher's
   `status` must both report `required`.

The isolated generation starts with fresh history and private settings.
The launcher verifies the pilot receipt and installed files, the database
registration and custody, and the gate and origin routing in every worktree before
switching. Both previews check the effective fetch and push routes of the
proposed gate in every worktree. The launcher checks the staged executable,
license, configuration and receive hooks against the approved build before
recording the new receipt. Immediately before replacing the shared Git
configuration, it holds the shared and worktree Git configuration locks and
rechecks both generations, their receipts, custody and target routing. Upgrade
also rechecks the approved `origin/HEAD` branch. The pilot keeps its database,
settings and receive hooks for rollback, which uses that retained generation
even with an empty build cache.
The switch leaves team policy in place. A pilot requirement can still block
publication by the isolated engine.

### Recover an interrupted switch

Stop publication. Keep both packages, both generations and their markers.
An error can occur before or after Git replaces the shared configuration.
In every worktree, run the pilot wrapper's `readiness` and the isolated
launcher's `status`. Run `git remote` to identify the remaining gate remote.
Check its fetch and push destinations with `git remote get-url --all NAME`
and `git remote get-url --push --all NAME`. Substitute that remote for `NAME`.

- If only `no-mistakes` remains, both URLs must match the saved pilot gate.
  The pilot must report `managed` with the original generation and gate path.
  The isolated launcher reports `conflict`.
- If only `pstack-gatekeeper` remains, both URLs must match the saved isolated
  gate. The launcher must report `managed` with owner `pstack-gatekeeper`.
  The pilot reports `conflict`.

If the approved destination owns every worktree, verify the completed change
instead of repeating it. If the original owner still controls every worktree,
review a fresh preview before retrying. A hard stop can leave a shared Git
lock or a worktree lock behind. If any check fails, a lock remains or
the worktrees disagree, leave the files in place and investigate with the
operator. Never delete a lock, marker or remote to force a retry.

## Build the isolated engine for disposable trials

Use the same retained inputs with external networking disconnected. Build
the isolated engine in a new output directory named something other than
`pstack-nm` or `pstack-gatekeeper`.

```sh
python3 -IB tools/integrations/gate.py isolated --inputs "$work/inputs" --output "$work/isolated" || exit 1
"$work/isolated/pstack-gatekeeper" --version
```

Stop on a nonzero exit. The output includes the engine, `LICENSE`,
`build.json`, `build-id`, and the isolated `verify.py`. Check that the version
output agrees with `version`, `build`, and `revision` in `build.json`.
The schema 2 receipt records the isolation scripts, patches, and test
fixture digests. The build requires the
publication, CI update, evidence, archive, recovery ref, and socket path
checks in addition to the candidate's eight-package test requirement.
For a launcher alongside this engine, follow the
[local package instructions](../../docs/integration-build.md#build-and-use-the-local-gatekeeper-package)
with `--isolated`. To rehearse local registration and optional team policy
through the launcher, use the [separate approval workflow](../../docs/integration-build.md#rehearse-activation-and-team-policy-separately).
The initialization below is for direct engine trials.

Use a fresh disposable clone of a local bare origin. The isolated engine
uses `pstack-gatekeeper` for its executable and local remote,
`.pstack-gatekeeper.yaml` for team policy and `PSTACK_GATEKEEPER_*` for
environment settings. It keeps private refs under `refs/pstack-gatekeeper/`
and abandoned tags under `refs/tags/pstack-gatekeeper/abandoned/`.
See the [isolation rules](gatekeeper/isolate.py) for the exact substitutions.
Select a private absolute `PSTACK_GATEKEEPER_HOME` ending in
`pstack-gatekeeper-trial`. Keep the socket path shorter than 104 bytes on
macOS or 108 bytes on Linux, including the path through any parent symlink.
The corresponding legacy trial continues to use its own `NM_HOME`.
The isolated engine discards inherited `NM_*` and `NO_MISTAKES_*` settings
after recognizing the upstream nested-run marker.

Select the engine that will remain available to the receive hooks. For the
standalone build, use `binary="$work/isolated/pstack-gatekeeper"`. For an
isolated package, use `libexec/<build>/pstack-gatekeeper` within the package,
where `<build>` is the `build` field from `receipt.json`. Use its absolute
path for `binary`.

From the disposable clone, initialize the trial as follows.

```sh
trial=$(mktemp -d /tmp/gate.XXXXXXXX) || exit 1
home=$(cd "$trial" && pwd -P) || exit 1
home="$home/pstack-gatekeeper-trial"
mkdir -m 700 "$home" || exit 1
PSTACK_GATEKEEPER_HOME="$home" "$binary" init --skip-user-skill
```

Stop on a nonzero exit. Confirm that `git remote get-url pstack-gatekeeper`
points to a bare repository inside `$home/repos/`. Initialization refuses
existing gate routing across worktrees, managed registration markers,
or a retained gate repository or database registration for the checkout. The
Git pre-receive and post-receive hooks belong to the disposable bare
repository.

Keep Push, PR, and CI skipped. Use the [retained-archive tests](#test-with-retained-archives)
to exercise delivery through both engines' real receive hooks with local
simulated providers. For packaged inspection and recovery, follow the
[launcher instructions](../../docs/integration-build.md#inspect-and-recover-a-checkout-offline).
Once runs complete, use `PSTACK_GATEKEEPER_HOME="$home" "$binary" daemon stop`.
Retain the engine and trial home if shutdown exits nonzero or the socket
remains.

### Publication checks in the isolated build

Exercise publication through the local double in the build's test suite.
The isolated verifier uses `PSTACK_GATEKEEPER_EXEMPT_AUTHORS`,
`PSTACK_GATEKEEPER_EXEMPT_BOT_AUTHORS`, and
`PSTACK_GATEKEEPER_EXEMPT_HEAD_BRANCHES`. The upstream verifier uses its
own `NM_EXEMPT_*` settings. The isolated PR records use
`pstack-gatekeeper-pr-appendix` and `pstack-gatekeeper-pipeline-attestation`
markers. Published evidence uses `.pstack-gatekeeper/evidence/` on the
PStack evidence branch, with a `.pstack-gatekeeper-evidence` ownership marker.

Publication checks the configured PR base and the existing PR's base,
including every page of required status check rules. It refuses reported
or required checks with a blank name or a name containing `no-mistakes`,
unreadable check data, and disputed PR ownership before changing remote
branches or PR text. A PR update can wait for the forge to report a head
already published by the run. With empty standard error, the CLI's exit 8 with a matching pending
report or exit 1 with a matching failed report supplies check data.
Managed appendix updates preserve the author text.
Repair of an unmanaged PR leaves its body intact.

## Test with retained archives

Export `PSTACK_GATE_MEDIA` with the path to a directory containing
`no-mistakes.tar.gz`, `anyharness.patch` and `modules.tar.gz`. Copy the archive
and patch from `inputs` and archive the contents of `inputs/proxy` at the root
of `modules.tar.gz`. For older collections, obtain the exact patch from the
matching Builds release before going offline and collect into a new directory.

The isolated delivery test also rebuilds the earlier pilot with its original
toolchain. Add a `pilot` directory inside `PSTACK_GATE_MEDIA` containing:

- `no-mistakes.tar.gz`, the source archive at `91d52d7b96068808cfc2f49c872b81957028a3fc`
- `anyharness.patch`, the patch published with Gatekeeper 0.1.1
- `modules.tar.gz`, the module proxy contents for that source, archived the same way
- `go`, an unpacked Go 1.25.0 toolchain for this system, so that `go/bin/go` exists

Keep Go 1.27.5 on `PATH`. The test selects the pilot toolchain itself.

The tests unpack a copy and use `collect --archive FILE --proxy DIRECTORY`
to replace the online sources. Supply both options together or omit both.
With a local archive, collection reads `anyharness.patch` beside the archive.
Use `--patch PATH` to supply a different location. Collection verifies the
patch against the contract and retains it for offline builds.

```sh
python3 -m unittest discover -s tools -p test_offline_gate.py -v
python3 -m unittest discover -s tools -p test_gatekeeper_candidate.py -v
```

The legacy rebuild test activates a copy of the rebuilt binary and verifies a
complete inventory for `main` in a disposable repository with no runs, then deactivates
the copy. The candidate test checks that identical input inventories produce
the same build ID and a distinct inventory produces a different ID. It runs
the upgrade rehearsal for each build and checks attribution, the packaged
license and file hashes, and the removed commands. It checks acceptance and
rejection of profiles in both modes, and verifies private trial initialization
with `--skip-user-skill`, branch inventory, and preservation of agent skills.

The offline Gatekeeper suite also checks independent verifier settings and
builds the isolated package. Its paired trial fixture initializes the pilot
and isolated engine in separate homes with a local origin, delivers identical
commits through both Git receive hooks, and checks completed validation runs
with publication skipped. The [delivery test](../test_offline_gate.py) times five
pairs. The isolated median must stay within the larger of 20% or 100 ms
above the pilot median. The [cached policy test](../test_gatekeeper_candidate.py)
uses the same limit for offline inspection relative to readiness.
The fixture also checks registration and hook ownership, refusal to overwrite
retained trial state, and package removal checks. The trial tests check that
`daemon stop` removes private daemon sockets before deleting their fixtures.
If shutdown fails, the tests retain the affected fixture.

The offline upgrade check rebuilds the earlier pilot from the `pilot` media and
its retained client, build recipe, patches and upgrade helper. A separate check
compares the retained client, build recipe and patches with their fixed digest
and runs without archives, but does not cover the upgrade helper, which is an
exact copy of the earlier checker.
It upgrades through the isolated package launcher, checks the original client's
conflict response in both worktrees,
and rolls back after deleting the disposable build cache. It compares the
retained pilot files and exact Git configuration before and after restoration,
then checks that deactivation leaves the team requirement in force.

The trial guide test runs even without retained archives. It prepares a
disposable clone and records the documented launch with an inert executable.
It checks the committed feature branch, clean working tree, nonempty external
intent file, selected executable, `NM_HOME`, and publication exclusions.

A nonzero exit, zero tests or a skip leaves the rehearsal incomplete.
