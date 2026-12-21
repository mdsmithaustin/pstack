# Rebuild PStack Gatekeeper from local inputs

Use this pilot recipe from the PStack checkout on Linux amd64 or macOS arm64.
Put Python 3.12 or later, Git and exactly Go 1.25.0 on `PATH`.
Online collection also needs curl.
Use a new directory for each output. Its parent must exist. Keep the build
output outside the input directory.

## Collect while online

```sh
work=$(mktemp -d)
python3 -IB tools/integrations/gate.py collect --output "$work/inputs"
```

Collection uses curl for the pinned source and the public Go proxy for modules.
It checks the archive digest and uses Go to verify modules against the archived
`go.sum`. A checksum error or a change to either module file stops collection.

Keep the complete input directory, the matching PStack checkout and the
toolchain together. Protect `inventory.json` with the rest of your trusted
recovery media. Its hashes detect file changes. They cannot authenticate a
replacement inventory.

## Rebuild the legacy gate offline

Before either offline build, disconnect external networking. Allow local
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
`"$binary" axi run --help` to inspect the options. The installed wrapper
selects the legacy build for trial plans.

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

Use both offline outputs for local staging only. Both commands use temporary
caches. When the rehearsal exits, its temporary wrapper and disposable
registration are removed. For live repositories, the installed wrapper
selects the legacy gate. Follow the
[existing setup procedure](../../docs/integration-build.md).

## Test with retained archives

Export `PSTACK_GATE_MEDIA` with the path to a directory containing
`no-mistakes.tar.gz` and `modules.tar.gz`. To create these from a collection,
copy `inputs/no-mistakes.tar.gz` and archive the contents of `inputs/proxy`
at the root of `modules.tar.gz`.
The tests unpack a copy and use `collect --archive FILE --proxy DIRECTORY`
to replace both online sources. Supply both options together or omit both.

```sh
python3 -m unittest discover -s tools -p test_offline_gate.py -v
python3 -m unittest discover -s tools -p test_gatekeeper_candidate.py -v
```

The legacy test activates a copy of the rebuilt binary and verifies a complete
inventory for `main` in a disposable repository with no runs, then deactivates
the copy. The candidate test checks that identical input inventories produce
the same build ID and a distinct inventory produces a different ID. It runs
the upgrade rehearsal for each build and checks attribution, the packaged
license and file hashes, and the removed commands. It checks acceptance and
rejection of profiles in both modes, and verifies private trial initialization
with `--skip-user-skill`, branch inventory, and preservation of agent skills.
The trial test checks that `daemon stop` removes the private daemon socket
before deleting the fixture. If shutdown fails, the test retains the fixture.

The trial guide test runs even without retained archives. It prepares a
disposable clone and records the documented launch with an inert executable.
It checks the committed feature branch, clean working tree, nonempty external
intent file, selected executable, `NM_HOME`, and publication exclusions.

A nonzero exit, zero tests or a skip leaves the rehearsal incomplete.
