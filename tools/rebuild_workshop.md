# Rebuild the Workshop editor from source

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
the packed `dist` files with the build before publication. It checks that
the packed README and CLI help describe the pilot. The CLI rejects
`setup`, `share`, `export`, and `update`. Rebuild the pilot to update it.
Check `$work/workshop/build.json` for `patch_sha256` and the verified `dist`
file inventory under `files`.

The recipe runs the SDK and packed-client tests. It appends the pilot chrome
tests to the upstream fixture and selects only the `Workshop chrome` cases.
Every named pilot test must pass before publication.
The SDK fixture checks pin controls, keyboard shortcuts, and upload receipts.
The chrome fixture checks that sending B leaves A queued, that accepted
brief writes deliver the committed revision before their success receipts,
and that diagram retries preserve both accepted and refused write receipts.
It checks that the canvas receives updates during startup and that a late
listener clears the waiting banner. Invalid canvas data leaves feedback
queued with a visible error. After a failed refresh, the warning clears
once both the snapshot and the diagrams have recovered.

Keep this package separate from the clean rebuild. Both archives use the
same filename. The pilot still needs Workshop's surrounding modules and
runtime dependencies. Installed sessions continue to use the existing bridge.

## Exercise the packed server in a disposable Workshop

Run this separate trial from the PStack checkout with external networking
disabled and loopback available. Use the pilot archive SHA-256 recorded
from the trusted build report as `pilot_digest`. Supply the digest-named
tarballs collected for both Workshop npm locks under `inputs/reference`.
The published editor tarball is unnecessary. Keep logs and inputs private.

```sh
python3 tools/trial_workshop.py "$work/workshop/lavish-axi-0.1.100.tgz" \
  --sha256 "$pilot_digest" --tarballs "$work/inputs/reference"
```

The trial copies the tracked skills and Workshop tests into a temporary
directory with a private home and offline npm cache. Only in that copy, it
pins the editor dependency and lock to the verified local archive with
SHA-512 integrity and replaces the bridge's editor build with a package copy.
It runs launcher preparation and compares the prepared CLI, client and server
bytes with the archive. A manual session using `press.json` checks inactive
and live listener responses, a saved brief and its revision on disk, and
same-origin and forbidden cross-origin Figma status requests. No account
or model login is needed.

Append `--chrome "$CHROME"` with the absolute path to the Chromium binary
pinned for the locked Playwright version to also run the full
`tests/workshop` npm test command offline. The trial discards the session,
cache and copy on exit. It runs independently of source package publication.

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
