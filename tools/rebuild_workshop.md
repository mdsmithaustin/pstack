# Rebuild the PStack Workshop editor from source

This probe exercises Lavish 0.1.100 at its npm release commit.
Use Python 3.12 or later, Node 26.13.1 with npm, and curl.
The initial targets are Ubuntu 24.04 x86-64 and macOS arm64.
On Ubuntu 24.04 the Node binary also needs `libatomic1`.
Use a separate input directory per OS and architecture. Each command
requires a fresh output path under an existing writable parent directory.
The probe stages files privately and publishes the completed directory atomically
after the operation and standard output flush succeed. It preserves destinations
that already exist or appear during the trial. On failure, the probe discards
its staged output. Correct the cause and retry with the same path if it is still free.

## Collect inputs online

Run these commands from the repository root.

```sh
work=$(mktemp -d)
python3 tools/rebuild_workshop.py collect "$work/inputs"
```

The collector checks the source archive against its pinned SHA-256,
the npm release's gitHead against the source revision, and the pnpm
11.1.1 archive and npm tarballs against SHA-512 integrity values.
It retains all tarballs in both npm locks and the pnpm store for the
current target. The source archive and store include the build assets
and whiteboard fonts. The reference inputs include a snapshot of Workshop's
scripts, assets, manifests and both npm locks. Collection requires every
file listed in `tools/rebuild_workshop_inputs.json` and checks its SHA-256
against that manifest before emitting the reference inventory.
After successful collection, save both input subdirectories and record the two
printed inventory digests separately in trusted recovery metadata.

## Rebuild offline

Use the same Node version, npm version, Node ABI, OS and architecture
as during collection. On macOS, the probe reads the Node version, platform,
ABI, and `npm --version` before applying network isolation. It then runs
package installation and build commands under `sandbox-exec` with network
access denied. On Linux, run the probe
inside a network-disabled container. Set `work` to the path of a writable
output directory inside the container. Mount the source inputs read-only
at `$work/inputs/source` and the recipe read-only under `tools/`. The probe
refuses Linux containers with active external network interfaces and checks
that DNS and external TCP connections fail before installation.

Set `digest` to the store inventory SHA-256 recorded during collection.

```sh
python3 tools/rebuild_workshop.py source "$work/inputs/source" \
  --store-digest "$digest" "$work/rebuilt"
```

This checks the store inventory and every store file, copies the
store into a temporary directory, installs with pnpm's frozen
offline lock and builds the unmodified source with lifecycle scripts
disabled. It checks the CLI version and produces
`lavish-axi-0.1.100.tgz` and `build.json` with the revision, toolchain,
Node ABI, target, inventory and archive digests, and `dist` file inventory.
The npm reference archive is not an input to this command. A nonzero exit
or missing archive means the rebuild failed.

## Build the Workshop pilot offline

Use the same source inputs and network restrictions. Install Git before
you disconnect. Keep `tools/workshop.patch`, `tools/workshop-pins.js`, and
`tools/workshop-chrome.js` beside the recipe. Keep the working directory,
recovery inputs, and evidence private. The pilot publishes its archive and
build report in an owner-only directory.

```sh
python3 tools/rebuild_workshop.py workshop "$work/inputs/source" \
  --store-digest "$digest" "$work/workshop"
```

A nonzero exit or missing archive means the trial failed. The recipe verifies
the patch digest before applying it to the temporary source tree. It removes
the single upstream setup help entry in that tree before the build. The pilot
builds from source without the published npm reference archive and omits
upstream `plugin.json` and `skills/` from its package. The recipe compares
the packed `dist` files with the build before publication. It requires the
PStack Workshop name in the packed README and top-level help and rejects
the former `Lavish Editor` name in both help outputs. It checks the README,
top-level help, and poll help for the hidden layout inbox. It also scans
that guidance and packed JavaScript under `dist` for literal `/lavish` invocations
and `npx` commands that select the upstream `lavish-axi` package. The scan
recognizes the npm name, aliases, registry tarballs, and GitHub package
references to `kunchenguid/lavish-axi` in shorthand, `github:`, and
Git HTTPS forms, with optional refs and package-name prefixes. It decodes
common literal JavaScript escapes, including two-digit hex and four-digit
Unicode escapes, without executing the scanned scripts. The check is limited
to literal instructions in the pilot. General shell and JavaScript
interpretation are outside its scope. Dynamically assembled commands and
deprecated npm option abbreviations can escape detection.
The CLI rejects
`setup`, `share`, `export`, and `update`. Rebuild the pilot to update it.
Check `$work/workshop/build.json` for `patch_sha256` and the verified `dist`
file inventory under `files`.

The recipe runs the SDK and packed-client tests. It appends the pilot chrome
tests to the upstream fixture and selects only the `Workshop chrome` cases.
Every named pilot test must pass before publication.
The SDK fixture checks pin controls, keyboard shortcuts, and upload receipts.
The chrome fixture checks that sending B leaves A queued and that a successful
brief-write receipt follows delivery of the committed revision or a newer one.
If neither revision can be loaded, the receipt
confirms the save and asks the reviewer to reload before editing again.
Diagram retries preserve both accepted and refused write receipts.
The tests also check that the canvas receives the newest startup revision
when ready and that a late listener clears the waiting banner. Invalid
canvas data leaves feedback queued with a visible error. Overlapping
refresh tests cover retries and out-of-order snapshot and diagram reads,
including retries started after another refresh begins. The refresh warning
clears when failed snapshot and diagram reads recover.
Other warnings, such as a server upgrade, persist independently.

Keep this package separate from the clean rebuild. Both archives use the
same filename. The pilot still needs Workshop's surrounding modules and
runtime dependencies. Installed sessions continue to use the existing bridge.

## Exercise the packed server in a disposable Workshop

Run this separate trial from the PStack checkout with external networking
disabled and loopback available. Set `pilot_digest` to `archive_sha256`
from the trusted pilot build report. Supply the digest-named
tarballs for the Workshop runtime lock under `inputs/reference`.
The published editor tarball is unnecessary. Keep logs and inputs private.

```sh
python3 tools/trial_workshop.py "$work/workshop/lavish-axi-0.1.100.tgz" \
  --sha256 "$pilot_digest" --tarballs "$work/inputs/reference"
```

The trial copies the Workshop launcher, its modules, the grilling reference
and `tests/workshop/press.json` into a temporary directory with a private
home and offline npm cache. Only in that copy, it
pins the editor dependency and lock to the verified local archive with
SHA-512 integrity and replaces the bridge's editor build with a package copy.
It runs launcher preparation and compares the prepared CLI, client and server
bytes with the archive. A manual session using `press.json` checks inactive
and live listener responses, a saved brief and its revision on disk, and
same-origin and forbidden cross-origin Figma status requests. No account
or model login is needed.

The trial closes the session and discards the session, cache and copy on
exit. If startup fails after writing session state, it attempts shutdown
before discarding the copy. Full browser verification runs separately.

## Package the offline Mac pilot

Use a clean checkout on Apple silicon with native arm64 Python and Node
and the Mac inputs collected above.
Set `digest` to the source store inventory SHA-256. The builder uses the
locked Workshop tarballs from `inputs/reference` except the published editor.
It rebuilds the editor and prepares the runtime in a temporary directory.

```sh
archive="$work/pstack-workshop.tar.gz"
sandbox-exec -p '(version 1) (allow default) (deny network*)' \
  python3 tools/package_workshop.py "$work/inputs/source" --store-digest "$digest" \
  --tarballs "$work/inputs/reference" "$archive"
```

A nonzero exit or missing archive means the build failed.
Save the printed SHA-256 with the archive. The included `editor-build.json`
records the editor build, macOS version and Node ABI.

For the browser check, install the [Workshop test dependencies](../tests/workshop/README.md#figma-decisions)
on the builder and set `CHROME` to your Chromium executable.
The check runs a fresh copy with only Node on its path.

```sh
sandbox-exec -p '(version 1) (allow default) (deny network*)
  (allow network-inbound network-bind (local ip "localhost:*"))
  (allow network-outbound (remote ip "localhost:*"))' \
  node tests/workshop/package.mjs "$archive"
```

A nonzero exit or a missing `reopen` result means verification failed.
Check that both results show the same edit and editor client hash.

For the pinned archive accepted by the installed Workshop launcher, repeat
the browser check with `node tests/workshop/prebuilt.mjs "$archive"` in place
of `package.mjs`. The test intercepts the release request and serves the supplied bytes.
It checks download errors, offline reuse, recovery and incomplete cache refusal.

Transfer the archive privately to one reviewer. For the existing Workshop
skill, follow the [offline preparation guide](../docs/integration-build.md#prepare-the-macos-release-offline).
For the standalone sample, have the reviewer run
`tar -xzf pstack-workshop.tar.gz` in a fresh directory and follow
[the included guide](workshop/README.md) in `pstack-workshop/README.md`.

## Compare against the npm reference

In the same offline environment, mount the reference inputs read-only
at `$work/inputs/reference`.
Set `reference_digest` to the reference inventory SHA-256 from collection.

```sh
python3 tools/rebuild_workshop.py reference "$work/inputs/reference" \
  --reference-digest "$reference_digest" "$work/reference"
python3 tools/rebuild_workshop.py compare "$work/inputs/reference" \
  "$work/rebuilt/lavish-axi-0.1.100.tgz" "$work/comparison"
```

The reference command accepts only regular files in the two flat project
directories. It checks the staged snapshot and toolchain against the
collected inventory, and every npm tarball against the locks, before
seeding a clean npm cache. It installs both locks offline with scripts
disabled and runs Workshop's existing `build.mjs`. It writes the private
editor to `$work/reference/workshop/editor` and records file hashes, modes,
toolchain, Node ABI and target in `$work/reference/editor.json`.
On success, the comparison command publishes `comparison.json` with archive
digests, tar member metadata, file modes, and file digests. For unexplained
differences, it prints the report as JSON to standard error and exits nonzero.
The published CLI embeds two analytics defaults from upstream's
release workflow. The clean source build leaves those values empty.
Only the recorded release and clean-build SHA-256 pair is accepted, so
changes to tar encoding or gzip metadata also fail comparison.

Run the source command again into a fresh directory and compare the
archive SHA-256 values to check byte reproducibility. Missing or
modified inputs must fail before the build.

The recipe is a source reconstruction trial. Platform images, restored
browser checks, the installer switch, and independent
backup qualification are subsequent work.
