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

Disconnect external networking. Allow local sockets for the wrapper tests.
Set `work` to the directory that contains the restored `inputs` if you changed hosts.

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
empty status and log help, and branch recovery commands. Keep the
checkout with the [Gatekeeper patch](gatekeeper.patch) and
[temporary wrapper patch](candidate-wrapper.patch).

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

For a new private trial, start in a fresh disposable checkout with an
`origin` remote and no existing gate. Use a short temporary path for the
daemon socket. The candidate starts a private daemon without installing
a user service. Stop it before you discard the checkout.

```sh
binary="$work/candidate/pstack-gatekeeper"
trial=$(mktemp -d /tmp/gate.XXXXXXXX) || exit 1
home=$(cd "$trial" && pwd -P) || exit 1
home="$home/pstack-nm-trial"
mkdir -m 700 "$home" || exit 1
NM_HOME="$home" NM_TEST_START_DAEMON=1 "$binary" init --skip-user-skill
```

Stop on a nonzero exit. Initialization requires `--skip-user-skill`.
It refuses an existing gate. Keep Push, PR and CI excluded in private trials.
The candidate enforces these exclusions even if you omit `--skip push,pr,ci`.
A new validation requires `--intent` or an intent file. Use
`"$binary" axi run --help` to inspect the options. The installed wrapper
selects the legacy build for trial plans.

Help marks trial commands such as `init`, `sync` and `daemon start` as
`trial-only`. Managed gates support `axi sync` and `daemon status`.

### Use a returned command

For structured calls, check the action and arguments first. Replace the
initial `pstack-gatekeeper` token with the selected absolute `binary`.
Pass the remaining arguments as separate values with `NM_HOME` set to
`home` for that process. Never evaluate returned text as shell code.

To run a reviewed command by name in a child shell, bind the name for that
shell only. For example, use this for `pstack-gatekeeper axi status`.

```sh
(
    set -e
    commands=$(mktemp -d)
    trap 'rm -f "$commands/pstack-gatekeeper" && rmdir "$commands"' EXIT
    printf '%s\n' '#!/bin/sh' 'exec "$PSTACK_GATEKEEPER" "$@"' > "$commands/pstack-gatekeeper"
    chmod 700 "$commands/pstack-gatekeeper"
    PATH="$commands:$PATH" PSTACK_GATEKEEPER="$binary" NM_HOME="$home" /bin/sh -c 'pstack-gatekeeper axi status'
)
```

A nonzero exit means the check failed. Confirm the output describes the
selected repository. After a private trial, run
`NM_HOME="$home" NM_TEST_START_DAEMON=1 "$binary" daemon stop`.
A nonzero exit or a remaining `$home/socket` means cleanup is incomplete.

### Check the upgrade

The recipe activates the legacy build in a disposable repository. It checks
that pending work blocks an upgrade, then upgrades from a linked worktree.
The preview and readiness check identify the candidate as PStack Gatekeeper.
The recipe checks the branch inventory and active build in both worktrees, rolls back
with an empty cache, and compares the original database, executable, and Git
settings. After deactivation, it checks that an upstream registration blocks
activation. Each wrapper call checks that the fixture's operator-edited
`.agents/skills/no-mistakes/SKILL.md` stays intact and `.claude/skills` stays
absent.

The candidate omits automatic skill installation and refresh, the `skill`
command, and the `update` command.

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

A nonzero exit, zero tests or a skip leaves the rehearsal incomplete.
