# Distributing pstack integrations with npx skills

The suite is distributed through the fork. Merging a pull request into the default branch changes what the ordinary install fetches.

```sh
npx skills add mdsmithaustin/pstack
```

A suite tag names one reviewed commit, including its wrappers and dependency pins. For a repeatable installation use the tag as a Git ref. For example, if the fork had a tag named `v1.2.3`, the command would be

```sh
npx skills add 'mdsmithaustin/pstack#v1.2.3'
```

The version in `npx skills@1.11.0` selects the installer. The ref after `#` selects pstack. Use the same suite ref for related skills. To change a pinned installation deliberately, select the new ref and check the project's `skills-lock.json`.

## What travels with the suite

| Skill | Install contents | When the dependency is prepared |
| --- | --- | --- |
| Workshop | Launcher, Mac and Linux release pins, source pin, optional Pi watcher, design example and Grilling reference with its license | Only on explicit `workshop.mjs prepare`, directly or through setup |
| Poteto Mode | Private no-mistakes wrapper, [platform release pins](#prepare-and-activate), source and patch digests, license and notices | On request, even outside Git. [Activation](#prepare-and-activate) is separate. |

Poteto Mode also ships a [generated build input record](../tools/integrations/README.md#format) for the inventory pilot.

## Prepare Workshop before going offline

Ask `/setup-pstack` to check Workshop readiness or prepare Workshop for offline use. A request limited to Workshop skips the rest of setup. A check reads local files without installing dependencies. On Apple silicon, Linux x64 and Linux ARM64 with native Node 26.13.1, the matching skill uses the pinned PStack release for that platform. Other targets use the source build. Text interviews need no Workshop cache.

To check directly, use Node 24.11.0 or later and the installed path for your harness. For example, in a Codex project with Workshop installed locally, run

```sh
node .agents/skills/workshop/scripts/workshop.mjs readiness
```

A nonzero exit means the check failed. Otherwise read the JSON `status` and `cache` path.

- `ready` means the expected local files are present. You can reuse this build without npm. The check does not test browser startup, hosted models or remote services.
- `not-prepared` means the current runtime is absent. If the cache directory name starts with `prebuilt-`, preparation downloads the platform's release from PStack Builds on GitHub. Find the exact release URL and SHA-256 in `releases` in the [Workshop launcher](../skills/workshop/scripts/workshop.mjs) at your installed suite revision. A failed download or SHA-256 mismatch stops preparation without a source build. Retry or use a local archive for [macOS](#prepare-the-macos-release-offline) or [Linux](#prepare-the-linux-release-offline). The archive includes the editor and renderer. This path needs no upstream Lavish access, npm or compiler.
- For a source build, the `mise` and `npm` fields report executables on PATH. Preparation downloads the retained PStack Builds release asset pinned in `source` in the launcher, checks its SHA-256 and extracts `workshop/app` with tar. On Windows, tar must be on PATH. Preparation uses `mise exec -- npm ci` when mise is present and direct `npm ci` otherwise. Both use the lockfile with install scripts disabled. A failed mise invocation stops preparation. Check the npm installation selected by mise before retrying.
- `incomplete` lists missing files. Leave that cache intact. To prepare elsewhere, set `XDG_CACHE_HOME` to a fresh absolute directory for both preparation and subsequent Workshop sessions.

To prepare a missing cache while online, run

```sh
node .agents/skills/workshop/scripts/workshop.mjs prepare
```

A nonzero exit means preparation failed. Repeat the readiness check and confirm `ready` at the printed path. Recheck after a suite or Node update. Use an absolute cache path. The cache, pstack, Workshop and build directories must be real directories owned by the current user without group or world write access on POSIX. The source cache key depends on the source archive digest, platform, architecture and Node module ABI. Matching installations share one cache.

### Release cache

Plain `prepare` reuses a complete release cache under the same digest offline. When installing a missing cache, both preparation methods verify the archive SHA-256 before extraction. The local command checks the supplied archive even when the cache is ready. Stop on a nonzero exit and confirm `ready` at the printed `prebuilt-` path before opening a session. Session commands never download or build the runtime. Preserve older caches for rollback.

On every release target, `prepare` uses only the pinned release. A visual session passes the installed `references/grilling.md` to the runtime. Editing the reference does not change the cache key. To switch versions, update the skill, check readiness and prepare the new cache before going offline.

### Prepare the macOS release offline

Use native Node 26.13.1 on Apple silicon. Substitute the path to the pinned archive.

```sh
node .agents/skills/workshop/scripts/workshop.mjs prepare --prebuilt /path/to/pstack-workshop-darwin-arm64.tar.gz
node .agents/skills/workshop/scripts/workshop.mjs readiness
```

Use the archive URL and SHA-256 from the launcher's `darwin-arm64` release entry. Extraction uses macOS tar. Follow the [release cache guidance](#release-cache).

Preserve the pilot's `.selected` file for rollback. To return to the pilot, restore the previous skill and its cache location and run the local archive command again.

### Prepare the Linux release offline

Use native Node 26.13.1 on Linux x64 or Linux ARM64. Substitute the path to the pinned archive for your architecture, `pstack-workshop-linux-x64.tar.gz` or `pstack-workshop-linux-arm64.tar.gz`.

```sh
node .agents/skills/workshop/scripts/workshop.mjs prepare --prebuilt /path/to/pstack-workshop-linux-x64.tar.gz
node .agents/skills/workshop/scripts/workshop.mjs readiness
```

Use the archive URL and SHA-256 from the launcher's `linux-x64` or `linux-arm64` release entry. Extraction uses `/usr/bin/tar`. Follow the [release cache guidance](#release-cache).

### Reopen existing drafts

After preparing PStack Workshop, you can reopen drafts created with Alignment Workshop. New walkthroughs, ballots, and architect briefs use the PStack Workshop name. Your original draft text, including any use of the former name, is preserved.

If another Lavish or Workshop installation occupies a session's saved port, `close` and `reopen` report the conflict without exposing the other installation's local paths. Retry the same command when the port is free.

Workshop saves its Conversation panel preference separately from Lavish in the same browser, even when the editors reuse a loopback port. An older shared panel preference no longer applies to Workshop.

Installing the suite and preparing Workshop leave no-mistakes alone. Neither registers a gate nor starts a daemon. Repository opt-in stays separate.

## Check no-mistakes for one checkout

Full setup checks the PStack Gatekeeper pilot unless you ask to skip it. For the check alone, ask `/setup-pstack` to check Gatekeeper readiness. For a branch status check, see the optional [Gatekeeper shortcut](../README.md#install-gatekeeper).

For a direct check, run the following from a checkout with a project-local Codex installation. For other installations, replace `.agents/skills` with the installed skills directory.

```sh
python3 -IB .agents/skills/poteto-mode/scripts/no-mistakes.py readiness
```

Outside Git, use the installed script's absolute path and replace `readiness` with `build-status`. This returns only `private_build` and `offer`. A nonzero exit from either command means the check failed. Never substitute `build-status` for a failed checkout check.

When present, `private_build` gives the pinned `revision`, build `key` and cache status. The `release` field indicates whether that key matches the pinned executable. `cached` requires an executable file. Neither the binary nor its immediate directory can be a symlink. A cached build says nothing about registration. See [wrapper offers](../skills/poteto-mode/references/wrapper-offers.md) for the choices and how to restore prompts. Muting offers leaves required gates in force.

For `readiness`, read `status` and `reason`. Check `warnings` and `unchecked` when present. Stop on `route: hold`, even when `status` is `off`. By default, the check reads local Git metadata and files without running the gate engine. Keep results private because they can contain local paths and model names.

| Status | What to do |
| --- | --- |
| `off` | Use ordinary publication only when there is no hold or gate requirement. An installed CLI alone does not enroll a repository. |
| `upstream` | Keep the existing registration. Use the returned `upstream_binary` only after confirming it belongs to your trusted independent upstream installation. Daemon health and active runs remain unverified. |
| `managed` | Use the returned binary and environment for this checkout. Compare the active build with the suite before upgrading. |
| `trial` | Use only the disposable trial workflow. A private trial cannot plan publication. |
| `required` | A brief or committed policy calls for a gate. Hold publication until the host has a registration. |
| `conflict` | Hold publication and keep the current registration in place while you investigate. See [offline recovery](#inspect-and-recover-a-checkout-offline). |
| `host` or `outer-run` | Return control to the host or the active validation run. |

Linked worktrees must agree on gate routing. The pilot checks `.no-mistakes.yaml` at HEAD and the locally cached `origin/HEAD`. A missing cached reference leaves the default policy unknown. Treat a difference as a reason to inspect both revisions. If either revision contains `.pstack-gatekeeper.yaml`, the pilot holds publication because it cannot enforce that policy. The check does not resolve effective YAML settings or verify live branch protection. When the brief requires a gate, follow [gated publish's `--brief-gated` rule](../skills/poteto-mode/references/gated-publish.md) for readiness and plan calls, even without a tracked file.

An upstream registration without a verified `upstream_binary` blocks publication. Readiness rejects executables in any checkout of the repository, private pilot binaries, and executables named `pstack-gatekeeper`. It also rejects hard-linked executables. Setup can run `--version` with the trusted absolute path readiness returns.

For managed publication, `readiness` checks for one credential-free `origin` URL. It rejects a leading `-`, control characters below U+0020, queries and fragments. It allows `@` only in the prefixes `git@` and `ssh://git@`. The configured URL and the effective fetch and push URLs must match exactly across all registered worktrees.

If that check fails, `readiness` omits `publication` and offers neither activation nor transition. For `off` or `required`, setup can still offer to prepare a missing binary for the host. An existing managed registration reports `conflict`.

`readiness` can show `publication` without offering activation or transition. Both require a checked-out branch with a commit and a locally cached `origin/HEAD` that resolves to a commit. Transition also requires `upstream_cli` to be true.

Before preparing a gate, confirm that `publication.push` and `publication.pr` both name the intended `origin`. Other remotes, including `upstream`, can track other projects. With status `upstream`, these fields describe the proposed managed destinations. Check the existing gate's actual targets separately. If either destination is unclear or you push to a fork and open PRs against its parent, keep your existing workflow.

For a model preview append `--harness codex --builder feature` for a Codex Feature task. Use the actual launching environment and builder role. Supply `--provider` for an ambiguous session and `--parent model@effort` for inheritance. Read `models.reviewer`, `models.builder` and `models.prose` for the planned model selections. Each role needs one Claude, Codex or Grok provider selection with explicit supported effort. A valid Anyharness choice can exceed these limits. Read `models.issue` even after exit zero. The preview leaves upstream settings unchanged. It cannot prove model access or independent sessions.

## Manage a private gate

Ask `/setup-pstack` to activate no-mistakes for this checkout. Use the same skill to upgrade, roll back or deactivate it. A change here applies to all linked worktrees of this clone. Other clones keep their registrations.

### Switch gates

For an attended switch on an idle clone, ask `/gatekeeper switch this repository to Gatekeeper` or `/setup-pstack switch this repository to NoMistakes`. Either skill can switch in either direction using the [switch procedure](../skills/setup-pstack/references/managed-no-mistakes.md#switch-gates). Keep the standalone NoMistakes installation available and prepare the Gatekeeper build before switching to it. A transition offer only previews a switch.

Finish outstanding runs, return branch custody and ensure that no work exists only in the gate. When leaving Gatekeeper, [stop its private daemon](#upgrade-or-roll-back) once idle. Leave the shared NoMistakes daemon running. Keep all linked worktrees idle until verification finishes. Review the current gate, replacement, worktrees, cached default branch and publishing destinations before confirming. Removing the NoMistakes registration deletes the clone's gate repository, local run records and run directories, including contents outside Git's worktree inventory. Follow the switch procedure's preservation checks before confirming. Either gate can start with empty history, even when you switch back. Reviews do not carry over.

If the switch stops, pause publication. Check the owner with `/gatekeeper check gate status` in each worktree. If the original gate still owns the clone, resolve the reported issue there. If neither gate owns it, the switch stops after recovery guidance. Make a separate request to set up the intended gate or restore the previous one. Resume only after every worktree reports the same expected gate. Never [remove the Git remote by hand](./stock-handoff-probe.md).

### Prepare and activate

To prepare only the binary, ask `/setup-pstack` to prepare no-mistakes or run `prepare` with the same script you used for the check. Choose a trusted suite revision. Use Python 3.14 or later for preparation. Substitute `python3.14` below if `python3` is older. Plain `prepare` reuses an executable cached for `private_build.key` offline. It does not hash the cached executable. Inspect an invalid cache before retrying.

The wrapper reads the installed [Gatekeeper contract](../skills/poteto-mode/scripts/no-mistakes/gatekeeper.json) offline. Its `version` selects one [PStack Builds](https://github.com/mdsmithaustin/pstack-builds/releases) tag `gatekeeper-v<version>` for every listed platform and the source build inputs. The contract pins the upstream `revision`, `go` version, and the names and SHA-256 digests of the retained `source` and `patch` assets. Under `targets`, use `darwin-arm64` on Apple silicon, `linux-arm64` on Linux ARM64 and `linux-amd64` on Linux x86-64. The wrapper reads both `aarch64` and `arm64` as ARM64 and `x86_64` as x86-64. Each target lists the executable's name and SHA-256 under `binary`, the matching `notices`, the release `key` and the `source_key`.

For a listed target, `private_build.release` is true. On a cache miss, `prepare` downloads only the executable with curl. Installation needs neither Git nor Go. The wrapper verifies the downloaded executable and the skill's copy of the notices against the contract. If the executable download or verification fails, retry or [use a local copy](#prepare-a-gatekeeper-release-offline). If the notice file is missing or invalid, restore the matching skill data before retrying. Preparation adds `THIRD-PARTY-NOTICES.txt` beside the cached executable and `LICENSE`, including in older caches. New activations and upgrades for these targets include the notices even if you use an older cache directly.

Skill and Python wrapper edits alone keep the same build key. For the listed Linux targets, `private_build.cached` checks the release key, which differs from the source key. If a new contract selects a different release key, prepare the new build if its cache is missing. A managed gate keeps its registered executable until you approve a lifecycle change.

For other targets, `private_build.release` is false. A cache miss needs curl, Git and a compatible local Go toolchain. The wrapper downloads the retained source archive and patch from the same Builds release, verifies both SHA-256 digests, applies the patch, tests and compiles the source. The cache key for these targets depends on the platform, machine, source digest and patch digest. Expect one rebuild when upgrading from an older wrapper that used the patch bytes in its cache key. Existing caches and registrations stay in place.

For a project-local Codex installation, run these commands at the checkout root. Stop on any nonzero exit.

```sh
wrapper=.agents/skills/poteto-mode/scripts/no-mistakes.py
python3 -IB "$wrapper" readiness &&
python3 -IB "$wrapper" prepare &&
python3 -IB "$wrapper" readiness
```

Outside Git, use `build-status` for both checks. Confirm `private_build.cached` is true for the original key. For preparation alone, stop here. Preparation leaves any existing gate in place.

#### Prepare a Gatekeeper release offline

Set `wrapper` as above. Check that `private_build.release` is true. Substitute the path to a copy of the platform's pinned `binary` asset in the contract. A copy from an older tag works if its digest matches.

```sh
python3 -IB "$wrapper" prepare --prebuilt /path/to/release-asset &&
python3 -IB "$wrapper" readiness
```

The command checks the same SHA-256 without network access, even when a valid cache exists, and keeps that cache. The wrapper refuses `--prebuilt` for other build keys. Stop on a nonzero exit. Confirm `private_build.cached` is true for the original key. Outside Git, use `build-status` in place of `readiness` again.

For an offline engine build, follow the [offline Gatekeeper build recipe](../tools/integrations/gate.md). To package the launcher with its private engine, see [Build and use the local Gatekeeper package](#build-and-use-the-local-gatekeeper-package).

#### Activate a prepared gate

To preview activation, use a POSIX host with a standard main checkout. Check the [activation requirements](#check-no-mistakes-for-one-checkout) and confirm that `readiness` reports `off` or `required`.

```sh
python3 -IB "$wrapper" activate
```

In the activation or upgrade preview, compare both destinations with the ones you confirmed during readiness. Check the default branch, checkout, intended version, state location and effect. To apply exactly that change, replace the quoted placeholder with the returned digest.

```sh
python3 -IB "$wrapper" activate --accept '<digest>'
python3 -IB "$wrapper" readiness
```

For routing refusals during preview or acceptance, see [lifecycle routing checks](#lifecycle-routing-checks).

Confirm `managed` and the selected generation. Activation copies the prepared binary and creates a database, configuration, bare repository and Git receive hooks. The hooks run in that repository. Activation leaves coding agent hooks untouched. It sets the local `no-mistakes` remote. It leaves the upstream CLI, user skills, service manager, tracked files and `origin` unchanged. A private daemon starts on demand. The local registration cannot prevent a direct push to origin.

### Upgrade or roll back

For a managed gate, setup can offer an upgrade when the active `build` differs from `private_build.key`. [Build selection](#prepare-and-activate) can change the key at the same upstream revision. A difference alone does not tell you which build is newer. An upgrade with the same build identifier refuses different executable or license contents or a different upstream revision.

1. Finish the current work, return branch custody and stop the private daemon before switching. Set shell variables `binary` and `home` from the managed readiness fields `binary` and `environment.NM_HOME`. Check with `NM_HOME="$home" "$binary" daemon status`. Once idle, use `NM_HOME="$home" "$binary" daemon stop`. Never stop the stock daemon. If the gate reports pending work or a conflicting owner, hold the change.
2. For an upgrade, install the desired suite revision and prepare its pinned build. Keep the same state location. The default is `~/.local/state/pstack/nm`. An absolute `XDG_STATE_HOME` changes the base. Keep it private and short enough for a Unix socket. See [lifecycle routing checks](#lifecycle-routing-checks) for state placement.
3. Replace `activate` in both activation commands with the requested operation. Preview the new effect and use its own digest. A stale preview requires a new decision. An `unchanged` result needs no action.
4. Check readiness again with the original flags, including `--brief-gated` when applicable. `upgrade` registers a new gate with fresh history. Review credit stays with the prior version. `rollback` restores the preceding version with its own data. Rollbacks follow the history backwards. Upgrading again creates a fresh generation even for a previously used build. Its earlier history stays in the retained directory. With no previous version, rollback removes the registration. `deactivate` removes the managed registration directly. The result is `off` or `required` depending on team policy and any gate requirement in the brief.

Before changing the origin URL, deactivate the gate. If the URL already changed, restore the original URL first. After the change, check readiness and activate a new gate if desired.

Before a switch, the wrapper holds the daemon lock and asks Gatekeeper with `pstack-custody` whether the gate still owns work. Gatekeeper checks its own database layout and run states. The wrapper stops if the command fails or gives an answer it does not recognize. A gate from before Gatekeeper 0.2.0 cannot answer, so the active newer gate or the prepared build reads its state. To deactivate such a gate, or to roll it back to another early one, prepare the pinned build first. Gatekeeper holds even an older unpublished run if it cannot verify that custody was returned. Inspect the reported run and branch before proceeding. A newer successful run alone is insufficient. The generation manifest, files listed in it, database and daemon lock must be regular files without symbolic or hard links.

Retained versions consume disk and include private run data. Removing a registration leaves them on disk. Keep the state directory intact for recovery. Avoid deleting a gate or its lock files to clear a refusal.

### Check coexistence with stock no-mistakes on macOS

This opt-in developer check runs on Apple silicon with Python 3.14 or later. It runs the real stock CLI and PStack Gatekeeper at the same time under one account. It uses disposable repositories, linked worktrees, a fresh `HOME`, separate private state and local origins. From the PStack checkout, supply three inputs. `--stock` is a copy of the installed stock executable. `--release` is the pinned `darwin-arm64` asset from the [Gatekeeper contract](../skills/poteto-mode/scripts/no-mistakes/gatekeeper.json). `--next` is a directory holding the next release's `gatekeeper.json` and the `darwin-arm64` asset it names. The next contract must select a different build key and keep the upstream revision and the notice digest.

```sh
python3 -IB tools/check_mac_coexist.py --stock /path/to/no-mistakes \
  --release /path/to/pstack-gatekeeper-darwin-arm64 --next /path/to/next
```

The check copies the inputs and this checkout's Gatekeeper, Poteto Mode and Anyharness skills into the fixture. It copies the client and its manifest a second time with the next contract, then installs the next release through the supported `prepare --prebuilt` command. Disabled `claude` and `codex` executables stand in for agents and exit with an error if called, so no model runs. All pipeline steps are skipped. Git operations use only the fixture's local repositories and remotes.

The check passes only when it prints `RESULT passed` and exits 0. A nonzero exit means a check failed or could not run. Read the log lines in order.

- `STOCK` lines show a new completed stock run on the same daemon PID before Gatekeeper activation and after activation, upgrade, rollback and deactivation. The stock remote and Git settings must stay unchanged.
- `ROUTING` shows each repository's owner. The main checkout and linked worktree of each repository must agree on its gate and report their own checked-out branches. The two gates must differ.
- `CONCURRENT` shows both daemons running at once with a completed managed run.
- `SHORTCUT` shows the `/gatekeeper` reference check and wrapper readiness for each checkout. The check runs `axi status` with the selected binary and environment and verifies the repository ID and branch in the status scope, accepting quoted numeric repository IDs.
- `REFUSED` shows stock `init` refusing the managed linked worktree and managed activation refusing the stock linked worktree. Both leave the routes unchanged.

On macOS, stock starts its daemon as a launchd agent in your login session. The fixture's agent has its own label, and its plist stays in the fixture `HOME`. The check records the host's no-mistakes launchd labels at the start and stops only the daemons it started. Cleanup checks each daemon's executable and home against the fixture and verifies the stock launchd agent. It uses `daemon stop --force` for a verified running managed daemon and `daemon uninstall --force` for a verified running stock agent, even with unfinished runs. If the fixture's stock agent is loaded without a running PID, cleanup verifies its launchd program and arguments and runs `daemon uninstall` without `--force`. If its label is absent, stock cleanup is skipped. The check attempts each cleanup and the final label comparison independently, preserving the first error. A cleanup failure or changed labels cause a nonzero exit, even after `RESULT passed`. The check leaves your own stock registration, daemon and user skills unchanged.

## Build and use the local Gatekeeper package

This opt-in developer workflow uses the [offline build recipe](../tools/integrations/gate.md). Follow its checkout, native toolchain, and input collection requirements. Use a native Python interpreter that matches the Go build target. After the `collect` command, record the SHA-256 of `inventory.json` separately from the input directory.

```sh
python3 -IB -c 'import hashlib, sys; from pathlib import Path; print(hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest())' "$work/inputs/inventory.json"
```

After restoring the collection offline, set `work` to the physical absolute path of the directory holding `inputs`. From the matching PStack checkout, replace the digest placeholder with the value recorded at trusted collection time. The output directory must be new, outside the inputs, with an existing parent and no symbolic links in its path.

```sh
python3 -IB tools/integrations/gatekeeper/package-gatekeeper.py \
  --inputs "$work/inputs" \
  --inventory-sha256 '<recorded digest>' \
  --output "$work/package"
```

Stop on a nonzero exit from either command. Packaging prints the path to the new launcher. Keep the complete package, including `receipt.json` and `libexec/`, for offline recovery. Packaging leaves the existing setup and registration in place.

The command above packages the current pilot. To package the isolated trial engine, add `--isolated` and choose a separate output directory. For a fresh local registration through the launcher, follow [Rehearse activation and team policy separately](#rehearse-activation-and-team-policy-separately). The [isolated engine recipe](../tools/integrations/gate.md#build-the-isolated-engine-for-disposable-trials) covers direct engine trials. For an existing pilot registration, use the pilot package for inspection and recovery or follow the [isolated upgrade rehearsal](../tools/integrations/gate.md#rehearse-the-switch-to-the-isolated-package) in a disposable clone.

Use the absolute launcher path under your chosen output directory to select the build. Keep native `python3` and Git on `PATH` for offline use. The launcher verifies the package receipt and file hashes and checks its target against the host before using the package. Keep the package at a real path without symbolic or hard links to its files.

```sh
launcher="$work/package/bin/pstack-gatekeeper"
"$launcher" --version
```

The version command works outside Git and prints PStack Gatekeeper, the local distribution version, the build ID, and the upstream revision. Stop if it exits nonzero.

For a disposable trial, set `launcher` to the trusted absolute path for that trial's package. Append `--launcher "$launcher"` to the [wrapper readiness command](#check-no-mistakes-for-one-checkout). On a host outside an active gate run, the wrapper calls the launcher's `status` and returns an inspection with `route: hold`. Stop on `host` or `outer-run`, or if the result lacks `launcher`. Use the returned launcher for offline inspection and recovery. If the package is missing or invalid, restore it at its original path before retrying.

### Inspect and recover a checkout offline

Run these commands inside the checkout or a linked worktree. Use the original state directory for that registration.

```sh
"$launcher" status
"$launcher" recover
```

Both commands work without the optional Gatekeeper skill. They inspect local files without changing the checkout, starting a daemon, or downloading dependencies. The JSON uses the [readiness statuses](#check-no-mistakes-for-one-checkout) with `owner` set to `pstack-gatekeeper` for `managed`, `upstream` for `upstream`, or null otherwise. It includes `worktrees` and `reason`, with `offer` always null. `recover` adds `next` with recovery guidance. Check the returned status even on exit zero. A `conflict` or a nonzero exit with `route` set to `hold` calls for investigation before publication or a gate switch.

The packaged inspection checks gate routing across registered worktrees and requires readable regular Git configuration files without symbolic or hard links. A verified checkout can use a separate Git directory, including a submodule or a worktree backed by a bare repository. Managed activation still requires a standard main checkout. If the main checkout cannot be identified from a separate Git directory, retry from the main checkout or check `core.worktree`. Clear Git environment overrides if the check reports them.

If pilot readiness reports `conflict` with a retained pilot registration and a `pstack-gatekeeper` remote, check the owner with `readiness --launcher "$launcher"` using the trusted isolated package. Run `recover` with the returned launcher before changing any routing. An approved isolated upgrade keeps the pilot registration for rollback.

For an ambiguous or interrupted upgrade to the isolated package or rollback to the pilot, compare the active remote and owner with the saved registration using the [isolated upgrade recovery procedure](../tools/integrations/gate.md#recover-an-interrupted-switch). For a switch between standalone NoMistakes and Gatekeeper, follow the recovery guidance in [Switch gates](#switch-gates). In other cases, verify the saved managed registration before restoring a missing or misconfigured remote.

When inspecting an initialized isolated trial, set `PSTACK_GATEKEEPER_HOME` to the absolute home with the exact final directory name `pstack-gatekeeper-trial`. A `trial` status with a null `owner` requires a registration matching the checkout, gate ID, and origin destinations. Both effective receive hooks must match the package. If the trial remote is missing, a retained bare repository or database registration for a linked checkout can still block publication. This also applies to a legacy trial selected by `NM_HOME`. Verify the retained state and restore its original routing for recovery. Keep the trial package at its original path after initialization because the hooks refer to its engine.

If `NM_HOME` points to the isolated trial, verify the original `pstack-gatekeeper` remote and restore it if missing or renamed. Preserve the existing home and registration. Set `home` to that trial’s absolute path and unset `NM_HOME` only for each isolated invocation, including wrapper readiness with `--launcher`. For example, run `env -u NM_HOME PSTACK_GATEKEEPER_HOME="$home" "$launcher" recover`. Confirm the status is `trial` before continuing with offline inspection.

For disposable trials with the isolated package, [check PStack Gatekeeper settings offline](gatekeeper.md) before approving activation or team policy.

To check the isolated package against the guide, run this command at the PStack source root. Set `launcher` to the absolute path of the isolated launcher first. Keep `bun` on `PATH` for the rendered navigation checks.

```sh
PSTACK_GATEKEEPER_LAUNCHER="$launcher" python3 -m unittest -v tests/skills/gatekeeper/test_help.py
```

A nonzero exit, a skip, or zero tests leaves verification incomplete.

Read `requirements` for the policy filenames found at HEAD and the cached `origin/HEAD`. Either `.pstack-gatekeeper.yaml` or `.no-mistakes.yaml` can require a gate in an unregistered clone. Finding both filenames across these revisions produces a conflicting-requirements hold. Requirements found in readable trees remain visible even if trusted settings are invalid or another tree is unreadable. The isolated `status` and `recover` commands also recognize either requirement. A missing cached default branch can leave an unregistered checkout at `off` when HEAD has no policy. Unreadable policy trees cause `status` and `recover` to hold even in a registered trial.

An unavailable cached default branch, invalid trusted policy, or malformed local configuration can leave dependent settings unknown while other settings remain known. If trusted policy is unavailable, restore it before choosing which file to edit.

For `ci.rebase_behind` and `ci.carry_review_on_replay`, check the registration before changing settings.

- In an unregistered clone without a selected home, there is no local file to edit. Preview a team change with `draft` or propose an edit to the existing team policy.
- For a direct engine trial, select its private `pstack-gatekeeper-trial` home with `PSTACK_GATEKEEPER_HOME`. Use `config explain` before editing. The launcher advises a local edit only if the setting has no team override. The existing `config.yaml` must be writable, or the trial home must allow creation of the missing file. Otherwise, follow the team policy or recovery advice. Rerun `config show` after editing.
- In an isolated managed generation, `config.yaml` is read-only. Propose CI changes in team policy on the default branch.

If you edited the managed file, stop publication. Even a whitespace change can cause `conflict` and block new previews. Restore the exact original bytes from a trusted copy of that generation. Leave its manifest intact. Run `"$launcher" status` and verify `managed` ownership by `pstack-gatekeeper`. Then check `"$launcher" config show` and request a fresh preview. If you lack a trusted copy or the conflict persists, keep the package and registration intact for recovery.

Evidence options report their publication destinations separately from their local opt-in values. Check `destination_reason` if a destination is unknown. Missing or disputed origin routing leaves the destinations unknown. Media attachment destinations also require a supported hosting service.

Check `holds` even on exit zero. An unverifiable configured `origin` produces a routing hold even when `status` is `off` and `requirements` is empty. Both `config` commands report that hold. If the cached default branch is missing, refresh it from the disposable origin. If a policy is invalid or routing is disputed, resolve the reported holds and inspect again.

At run start and recovery, the isolated engine checks policy against the trusted default revision and the run's head. At run start it rechecks the default revision even when the checkout has an older cached revision. Invalid trusted policy blocks run start and recovery. Feature-branch policy cannot select a new trusted lint command or PR template. `publish_intent` is always false for new runs, even when both intent settings allow publication. `test.evidence.store_in_repo` and `test.evidence.attach_media` default to false and require local opt-in. An upstream requirement blocks Gatekeeper publication, including evidence branch storage when Push, PR, and CI are skipped. Private validation with valid competing policies can proceed and resume after a restart when Push, PR, and CI are skipped and evidence branch storage is off.

For an upgraded pilot, follow the [rollback procedure in the isolated upgrade rehearsal](../tools/integrations/gate.md#rehearse-the-switch-to-the-isolated-package).

If an isolated upgrade or rollback stops early, follow [interrupted switch recovery](../tools/integrations/gate.md#recover-an-interrupted-switch) before you retry.

For a fresh isolated registration, confirm that `"$launcher" status` reports `managed` and owner `pstack-gatekeeper` in every worktree. Check that `git remote get-url --all pstack-gatekeeper` and `git remote get-url --push --all pstack-gatekeeper` each return the same single absolute gate path. Confirm the path matches the approved registration and generation. Stop on a mismatch or a failed command.

Use the directory two levels above that bare repository as `home`. The engine is `"$home/pstack-gatekeeper"`. Return branch custody and finish all work before stopping the private daemon.

```sh
PSTACK_GATEKEEPER_HOME="$home" "$home/pstack-gatekeeper" daemon status
PSTACK_GATEKEEPER_HOME="$home" "$home/pstack-gatekeeper" daemon stop
```

Stop on a nonzero exit or if the daemon remains active. Preview deactivation with the isolated launcher.

```sh
"$launcher" deactivate
```

Review the preview and its effect, then repeat the command with `--accept '<digest>'` using the returned digest. With no previous generation, `rollback` also removes the registration and retains its data.

### Resume an interrupted isolated trial

This manual procedure is for the human trial operator. The Gatekeeper shortcut stops after inspection. The launcher's `recover` command gives guidance and does not resume a run.

Use this procedure only for a disposable [direct engine trial](../tools/integrations/gate.md#build-the-isolated-engine-for-disposable-trials) interrupted at Review. Keep the original local origin and offline test environment, with external networking disconnected. Stop on any error, missing evidence or mismatch. Never initialize another trial or substitute another gate.

1. Return to the original worktree. From your trial records, set `package` to the trusted package's original absolute directory and `home` to its existing absolute `pstack-gatekeeper-trial` directory. Set `branch` and `run_id` to the original branch name and run ID. Use a dedicated trial shell without `NM_HOME`. Verify the package and registration before starting the trial daemon.

   ```sh
   export PSTACK_GATEKEEPER_HOME="$home"
   launcher="$package/bin/pstack-gatekeeper"
   "$launcher" status
   "$launcher" recover
   ```

2. Require `trial` with a null owner and the expected worktrees in both results. Confirm the original launcher verified the receipt and that the build matches your records. Follow the [offline settings check](gatekeeper.md#read-the-preview) and confirm that `test.evidence.store_in_repo` and `test.evidence.attach_media` are both `false`. Set `origin` to the verified local bare origin's absolute path. Record its refs with `git -C "$origin" show-ref` and compare them with your original trial records. Set `build` to the `build` field in `"$package/receipt.json"`. Use only the engine that initialized this trial.

   ```sh
   binary="$package/libexec/$build/pstack-gatekeeper"
   "$binary" daemon status
   ```

3. If the private daemon is stopped, run `"$binary" daemon start`. Leave a running daemon alone. Check custody and the original run.

   ```sh
   "$binary" axi status --branch "$branch"
   "$binary" axi status --run "$run_id"
   ```

4. Require a complete inventory with the original run newest and no other active run. Check the repository, branch and full head against your records. Require a clean checkout, `branch_sync.state` of `pipeline_owned` and `branch_sync.next_action.code` of `continue_active_run`. Confirm that Review awaits approval on that run and that Push, PR and CI are all `skipped`.

5. Read every finding and check `"$binary" axi respond --help`. Keep all [existing approval requirements](../skills/poteto-mode/references/gated-publish.md). Leave the run parked unless the operator explicitly approves this exact Review. Only after that approval, repeat both status checks and confirm nothing changed before responding.

   ```sh
   "$binary" axi respond --run "$run_id" --step review --action approve
   "$binary" axi status --run "$run_id"
   ```

6. Repeat the run status check until the run reaches a terminal state or another approval gate. Stop at any new gate and follow the existing approval requirements before continuing. Review approval grants no Test exception. Stop on failure or cancellation. Confirm that the same run completed successfully, with Test and Lint completed and Push, PR and CI skipped. Confirm that `git -C "$origin" show-ref` still matches the refs recorded before recovery. Follow the [trial shutdown instructions](../tools/integrations/gate.md#build-the-isolated-engine-for-disposable-trials) only after all runs finish.

### Lifecycle routing checks

Both the installed pilot and the packaged launcher check gate and origin routing across registered worktrees. Before changing a registration, they verify that Git will use the proposed gate path for fetch and push in every worktree, including when rolling back to a retained generation. A conditional `includeIf.hasconfig:` Git include blocks lifecycle previews and acceptance because changing the gate remote can change publication routing. Keep managed state outside every linked checkout, including when selecting `XDG_STATE_HOME`. Stop on refusal or a stale preview. After an approved change, rerun the same inspection and verify the expected state.

### Rehearse activation and team policy separately

Use only the isolated package in a fresh disposable clone with a local origin and a cached `origin/HEAD`. Keep the pilot on live repositories. Start without a registration. Unset `PSTACK_GATEKEEPER_HOME` and `GIT_INDEX_FILE`. Choose a short, private, absolute `XDG_STATE_HOME` outside every linked checkout. Activation refuses an explicitly selected trial home.

Both commands preview offline. Check the current settings and their sources, the linked worktrees, the cached default commit, and both publication destinations. Use `--pr-target URL` on either command to require the same exact destination as `origin`. Separate push and PR targets, unknown hosting providers, unresolved routing, conditional `includeIf.hasconfig:` Git includes, and conflicting gate requirements block enrollment. Check `holds` even on exit zero. A single upstream policy can hold publication while you prepare an isolated registration or policy import.

1. Run `"$launcher" activate`. Review `proposed.add_remote` for the Git configuration edit and planned fetch and push URLs. Review every destination in `proposed.create`, including the new configuration, engine, database, bare repository, receive hooks, license, build marker, daemon lock, manifest, and registration marker. The `{generation}` placeholder represents eight hexadecimal digits generated on acceptance. Acceptance checks that Git will use the generated URLs in every linked worktree. The proposed local values for intent publication, repository evidence storage, and media attachment uploads are false.
2. To decline activation, skip acceptance. To register locally, repeat the command with `--accept '<digest>'` from that preview. Run `"$launcher" status` and `"$launcher" config show` to confirm `managed` status, the `pstack-gatekeeper` owner, and installed settings. Check that the `pstack-gatekeeper` remote points to the approved path with the returned generation substituted. The daemon stays stopped. Activation leaves tracked files and `origin` unchanged.

You can draft team policy before activation, after activation, or decline it independently. In an unregistered clone, you can set `PSTACK_GATEKEEPER_HOME` to inspect a separate trial's settings during draft review. Use a separate approval for the draft.

1. Run `"$launcher" draft`. Review the diff, which starts with the team settings suggested by `config show`. To choose a PR appendix, add `--appendix minimal`, `--appendix collapsed`, or `--appendix full`. Set either CI option with `--rebase-behind` or `--carry-review-on-replay`, or its `--no-` form. Without an explicit choice or imported value, the draft omits that CI setting.
2. Review the valid templates from the cached default branch. Automatic discovery checks project-level `pull_request_template.md` and `pull_request_template/*.md` paths at the repository root, in `docs/`, and in `.github/`, regardless of case. Without an imported choice, the launcher selects a single candidate automatically and requires a choice if several qualify. Select one with `--template PATH` or use `--no-template` to omit the team key. A local repository override can still select a template. Check the effective path and source with `config explain pr.template`.
3. If the cached branch's `mise.toml` defines a usable `lint` task, the preview suggests `mise run lint`. Otherwise it checks for `gate-lint`. To include the suggestion, confirm its exact command with `--lint`, for example `--lint 'mise run lint'`. Without confirmation, the draft omits the command. Discovery never runs the task.
4. For a one-time import, preview `draft --import-policy`. Review protections, PR settings, CI choices and the lint suggestion from the cached default branch's `.no-mistakes.yaml`. Import preserves an explicit `pr.publish_intent` value and proposes `false` if the value is absent or null. An imported lint command takes precedence over a discovered task and still requires confirmation with `--lint`. An imported template can use a valid path outside the discovery locations. If a valid policy names a missing template file, choose a discovered template with `--template PATH` or omit the team key with `--no-template` as in step 2. Neither option overrides an invalid policy, such as a template path of `../wrong.md`. Correct the policy on the trusted default branch and refresh the cached default revision before retrying. The original policy file stays intact. Resolve competing gate requirements with the team before publication.
5. To write the new `.pstack-gatekeeper.yaml`, repeat the selected draft options with `--accept '<digest>'` from that diff. The launcher refuses to replace an existing file or a policy already in the index, HEAD, or cached default branch. Check that the file remains untracked. Committing, pushing and opening a PR require separate approval.

Stop on any nonzero exit. If the default commit, registration, worktrees, routing, selected local configuration, or choices change, resolve any conflicts and review a fresh preview before acceptance. The approval binds the selected configuration path (`local_config`) and file hash (`local_config_sha256`, null if absent), even when a configuration edit leaves the effective settings identical. Activating a gate invalidates a draft preview taken before activation, even if the proposed diff remains identical. Neither preview fetches from the origin.

### Check before removing the package

Keep the package while any managed registrations or retained generations exist. Run the removal check for each relevant checkout and state directory.

```sh
"$launcher" check-removal
```

Run the check on the host outside any active gate run. This command checks the current checkout and its linked worktrees, if any, and the selected `XDG_STATE_HOME` (or the default state directory). It refuses active registrations, retained generations, and unresolved managed routing. A nonzero exit with `route` set to `hold` means you should keep the package and investigate. An `empty` status covers only the checked locations. Verify every other state directory and checkout before removing the package. The check deletes no files.

For the isolated package, also run the check with `PSTACK_GATEKEEPER_HOME` set to each absolute trial home. The check refuses a checkout with isolated gate routing or a selected home that contains a retained repository directory, registration database, socket, or daemon PID file. Removing the local remote or stopping the daemon can leave that state in place. Keep the package until all dependent trial state has been disposed of.

## Plan one review

Use the same `no-mistakes.py` entry point for `plan`, `inspect` and `measure`. Existing `gate-review.py` commands delegate to it. No plan runs a pipeline or credits a review.

- For ordinary work, `plan --endpoint local` keeps pstack review. For a contemplated push or PR, use `plan --endpoint push` or `plan --endpoint pr`. In a registered upstream checkout, a supplied reviewer or resolved model preview can trigger CLI help and branch inventory probes. These probes are separate from the setup audit.
- For upstream planning, follow the [gated publication procedure](../skills/poteto-mode/references/gated-publish.md) to set `gate` to the verified executable path and check the candidate. With either `no-mistakes.py` or `gate-review.py`, supply `--upstream-binary "$gate"` and either `--reviewer provider/model@effort` or the Anyharness inputs above. Only the reviewer is forwarded. Upstream candidates do not use `--accept` digests. A `pstack` review decision never waives a required publication gate. A `hold` needs investigation.
- For a managed gate use `plan --endpoint pr --harness codex --builder feature` for a Codex Feature PR. Substitute the actual endpoint, harness and role. Confirm the model selections and both [publication destinations](#check-no-mistakes-for-one-checkout) in the plan before repeating the command with `--accept '<digest>'`. Check any policy difference before approving a run. If a tracked project model file differs from the cached default, resolve the difference first. The linked and main checkouts must also agree on model file presence and the selected harness definitions. A plan does not authorize publication. Follow [gated publish](../skills/poteto-mode/references/gated-publish.md) for launch, including the final custody check, and recovery.
- In a disposable private trial using the legacy build, set `NM_HOME` to the absolute trial home with the exact final directory name `pstack-nm-trial`. Use `plan --endpoint trial` with the Anyharness inputs. The plan uses the binary prepared for `private_build.key`. Legacy trial commands that omit the endpoint still select the trial. Only a confirmed trial digest returns trial arguments. Keep Push, PR and CI excluded in local trials.
- With an [explicit launcher selection](#build-and-use-the-local-gatekeeper-package), `plan --launcher "$launcher"` holds publication and exits 2 even when the launcher finds an `off` or `managed` checkout. For local engine validation, follow the recipe for the [isolated trial](../tools/integrations/gate.md#build-the-isolated-engine-for-disposable-trials) or the [legacy trial](../tools/integrations/gate.md#select-the-command-for-a-disposable-checkout) that owns the registration.

## Required build before distribution

The [lint workflow](../.github/workflows/lint.yml) calls [Build optional integrations](../.github/workflows/integration-build.yml) once in the required `skills` check. Before the installation probe, CI checks the generated Gatekeeper build input record for drift. Follow the [inventory regeneration instructions](../tools/integrations/README.md) when updating reviewed build inputs.

The installation probe exercises copies and symlinks for Codex, Claude Code and Hermes, checks the integration files against the source, and checks the ordinary route in a fresh repository. The workflow also runs the [Gatekeeper installation and routing tests](../CONTRIBUTING.md#contributor-checks). The build applies the pinned no-mistakes patch, runs Go checks and compiles the trial. It also runs the [Workshop tests](../tests/workshop/) against the installed skill and the pinned Linux x64 release in Chromium.

For pinned Gatekeeper builds, the build tool fetches the original source archive and patch from the release in the installed contract. It verifies both SHA-256 digests. The [legacy source map](../tools/rebase_integrations.py) supplies retained archives for PR bases that predate the contract. Missing inputs, a digest mismatch, a changed license, a patch conflict or a failed check block the required build.

When a pull request changes the build a managed gate would run, the same build compares the installed copy with the PR base commit. A change to the no-mistakes revision or the selected build key triggers the round trip, including a new release key for the runner's platform. It builds both versions from retained source. For either version whose release key differs from its source build key, the check also prepares the pinned release from PStack Builds and runs it in the round trip. It activates the old gate in a disposable repository, upgrades, checks branch inventory and rolls back with an empty cache. It verifies the original database and Git settings and checks that the candidate refuses to replace an upstream gate. The comparison uses the files from the base commit, and a base without the wrapper fails the build. Read `upgrade` in `verified.json` for the result. Its `previous_build` and `candidate_build` name the builds the gates ran. An unchanged build skips the round trip.

Keep branch protection requiring successful `skills` and `skill-checks` checks on an up-to-date pull request. The CI job has read access to repository contents. It never merges, makes tags or publishes packages.

Before merging a new Gatekeeper release pin, a maintainer verifies the published PStack Builds release and the live executable download on each supported platform in a disposable checkout. Set `XDG_CACHE_HOME` to a new absolute directory inside that checkout for the preparation and readiness commands. Confirm `private_build.release` is true and `private_build.cached` is false before running plain `prepare`. Confirm the same key and a cached build afterward. Keep this check separate from gate activation.

For a named distribution, select a green default-branch commit, verify that its skill trees match the tested revision, and record the integration versions from the successful pinned build. If separately authorized, create one protected, annotated `vMAJOR.MINOR.PATCH` tag on that commit. Never move a released tag. Consumers tracking the default branch receive changes when they install or update, independently of tags.

## Review dependency updates

Dependabot checks GitHub Actions, the Bun projects, the scanner and the Workshop test manifest weekly. [PStack Builds](https://github.com/mdsmithaustin/pstack-builds/tree/main/workshop) owns the Workshop application, npm dependencies, build recipe and release tests. For a Workshop update, verify every release archive in the launcher's `releases` table and retain the original source archive for the reviewed Builds commit as a PStack Builds release asset. Download the published asset and verify its SHA-256 against the reviewed archive before updating the launcher. Update the pins in [the launcher](../skills/workshop/scripts/workshop.mjs) and the installed test assertions. Run the installed checks and verify preparation on a source target.

PStack Builds owns the Gatekeeper engine patch and versioned release. For a Gatekeeper update, verify the complete release. Set `release` to the verified directory of release assets. Copy the generated contract into [the wrapper data directory](../skills/poteto-mode/scripts/no-mistakes/). If the notice names and digests match the previous contract, keep the existing compressed notices. Otherwise regenerate the notice files from the release.

```sh
set -eu
data=skills/poteto-mode/scripts/no-mistakes
cp "$release/gatekeeper.json" "$data/"
```

When the notices change, run the following commands in the same shell.

```sh
names=$(jq -er '.targets[].notices.name' "$data/gatekeeper.json")
printf '%s\n' "$names" | while read -r name; do
    gzip -n -9 -c "$release/$name" > "$data/$name.gz"
done
```

Stop on any nonzero exit. Keep the existing `LICENSE` unless the source license changes. Review any license change. Stage the data and [regenerate the inventory](../tools/integrations/README.md). For a compatible release with unchanged notices and license, updating the contract selects the new engine. If the upstream revision changes, Gatekeeper's `TestPstackCustody` tests must pass on it before release. They cover its database layout and custody rules.

[Check external pins](../.github/workflows/external-pins.yml) compares the no-mistakes pin with upstream HEAD weekly. It also checks ast-grep and Semgrep setup examples, the skills installer, skill-ci, the uv pin, and the versions in [`toolchain.json`](../toolchain.json) that PStack Builds also holds. Review warnings in the job summary. A lookup failure fails that separate job. The report is read-only and never installs tools.

[Update skill-ci](../.github/workflows/update-skill-ci.yml) runs daily at 10:37 UTC in `mdsmithaustin/pstack`. You can also run it manually on `main`. [The updater](../tools/update_skill_ci.py) checks only skill-ci and selects its newest stable version tag without executing upstream code. A failed lookup fails the job. If the newest stable tag is newer than the pin, the workflow changes only `version` in `.skill-ci.toml` and opens or updates one pull request from `automation/update-skill-ci`. Otherwise the pin stays unchanged. Reserve that branch for the bot.

The workflow needs **Allow GitHub Actions to create and approve pull requests** under Settings > Actions > General. Keep the repository's default workflow permissions read-only. The update job requests its own contents and pull request write permissions. It never approves or merges a PR. Review the diff and release notes. If GitHub requests approval for CI, select **Approve workflows to run**. Merge only after the required checks pass.

[Scan changed skills](../.github/workflows/skill-security.yml) compares local Cisco Skill Scanner results for each changed skill in the PR base and the proposed tree. Inspect new warnings in the PR and the complete findings in the job summary. Findings are advisory. A scanner error fails the scan job. The installer uses a local source with telemetry off, so its public repository audit cannot assess this diff.

The [credential disclosure rule](../tools/skill-scan/rules/signatures/disclosure.yaml) flags direct requests in Markdown to send credentials to a URL or for validation. It checks a single line at a time and can miss indirect or wrapped requests. The same rule runs on both revisions. The job tests it on sample instructions before scanning the diff. Findings stay advisory and the report omits matching text.

The scanner runs only in CI. To change its version, edit `tools/skill-scan/requirements.in`. From that directory, run the command in the header of `requirements.txt` and review the resulting pins and hashes. Add `--upgrade-package NAME` to refresh one transitive dependency. Commit the input and lock together. CI accepts only wheels matching the lock and checks the scanner version against the input.

## Trial an upstream update

Use **Build optional integrations** under Actions on a trusted revision. A blank field keeps its current pin. Supply a full no-mistakes commit and the independently checked SHA-256 of its archive at `https://codeload.github.com/kunchenguid/no-mistakes/tar.gz/<commit>`. A different no-mistakes revision uses its upstream archive, with the retained current revision as the patch base. Run candidate code only in isolation without signing or publishing credentials.

The build reconstructs the no-mistakes patch on the verified old source, uses Git's three-way merge and reapplies the result to a clean extraction. The artifact contains `verified.json` with the source commit, pins and digests. A successful version change also produces `candidate.patch` for review against the new upstream source in PStack Builds. Before proposing the candidate through normal review, follow the [dependency update review](#review-dependency-updates) and [inventory regeneration instructions](../tools/integrations/README.md). The required build then tests the newly committed pins.

For local testing use Python 3.14 or later, Go 1.27.5, Node 26.13.1, npm, Git, jq and curl. Use a fresh output directory. Set `CHROME` to an existing Chromium executable or let Playwright install a temporary headless shell. Run these commands at the fork root. Stop on a nonzero exit or a missing `verified.json`.

```sh
set -eu
trial=$(mktemp -d)
python3 tools/probe-subagent-install.py > "$trial/installs.json"
installed=$(jq -er '.cases[] | select(.mode == "copy") | .installed' "$trial/installs.json")
python3 tools/rebase_integrations.py --installed-skills "$installed" --output "$trial/verified"
```

For the selective Gatekeeper installation check, follow [Contributor checks](../CONTRIBUTING.md#contributor-checks).

For a local round trip, add `--base "$(git rev-parse origin/main)"` to the build command. Use the actual PR base if it differs. A manual `--revision` trial generates a draft patch. Check that Gatekeeper's `TestPstackCustody` tests pass on that revision and still read databases from earlier releases. Test the resulting pin in a PR.

Pass `--revision` and `--sha256` together. Omitting `--installed-skills` tests the source checkout directly.
