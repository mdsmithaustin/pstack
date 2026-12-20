# Rebuild the Workshop editor from source

This probe exercises Lavish 0.1.100 at its npm release commit.
Use Python 3.12 or later, Node 26.13.1 with npm, and curl.
On Ubuntu 24.04 the Node binary also needs `libatomic1`.
Use a separate input directory per OS and architecture.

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
scripts, assets, manifests and both npm locks. Collection verifies these
70 files against the Git blob contents pinned in `tools/rebuild_workshop_inputs.json`.
Restore accepts only regular files in the two flat project directories.
Save both input subdirectories
and record the two printed inventory digests separately in trusted recovery
metadata.

## Rebuild offline

On macOS, the probe runs package managers and builds under
`sandbox-exec` with network access denied. On Linux, run the probe
inside a network-disabled container with the same toolchain and
target as collection. Mount just the source inputs and the recipe
read-only, and mount a separate output directory. The probe refuses
Linux containers with active external network interfaces and checks that DNS
and external TCP connections fail before installation.

Set `digest` to the store inventory SHA-256 recorded during collection.

```sh
python3 tools/rebuild_workshop.py source "$work/inputs/source" \
  --store-digest "$digest" "$work/rebuilt"
```

This checks the store inventory and every store file, copies the
store into a temporary directory, installs with pnpm's frozen
offline lock and builds the unmodified source with lifecycle scripts
disabled. It checks the CLI version and produces
`lavish-axi-0.1.100.tgz` and `build.json`. The npm reference archive
is not an input to this command. A nonzero exit or missing archive
means the rebuild failed.

## Compare against the npm reference

In the same offline environment, mount the reference inputs read-only.
Set `reference_digest` to the reference inventory SHA-256 from collection.

```sh
python3 tools/rebuild_workshop.py reference "$work/inputs/reference" \
  --reference-digest "$reference_digest" "$work/reference"
python3 tools/rebuild_workshop.py compare "$work/inputs/reference" \
  "$work/rebuilt/lavish-axi-0.1.100.tgz" "$work/comparison"
```

The reference command verifies the staged snapshot, target and every
npm tarball against the collected inventory and locks, seeds a clean npm
cache, installs both locks offline with scripts disabled, and runs
Workshop's existing `build.mjs`. It produces the existing private
editor and `editor.json` with file hashes, modes, toolchain, Node ABI and
target. The comparison command records archive
digests, tar member metadata, file modes, and file digests in
`comparison.json`. It exits nonzero for unexplained differences.
The published CLI embeds two analytics defaults from upstream's
release workflow. The clean source build leaves those values empty.
Only the recorded release and clean-build SHA-256 pair is accepted, so
changes to tar encoding or gzip metadata also fail comparison.

Run the source command again into a fresh directory and compare the
archive SHA-256 values to check byte reproducibility. Missing or
modified inputs must fail before the build.

The recipe is a source reconstruction trial. Platform images, restored
browser checks, the source port of Workshop's bridge, and independent
backup qualification are subsequent work.
