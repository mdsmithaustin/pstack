# Integration input inventory

Run `mise run integrations-inventory` or `python3 tools/integrations/inventory.py` from a PStack Git checkout. The command reads the working bytes of tracked files and writes canonical JSON to stdout. Stage new recipe inputs before regenerating. It needs no network, cache, or installed integration.

Run `python3 tools/integrations/inventory.py --write` to update both skill records. Run the same command with `--check` to verify them. The integration CI workflow runs this check. A nonzero exit means the inventory could not be generated or the metadata drifted. Review changes to the metadata with their source changes.

## Format

Schema 1 has a `components` map keyed by `pstack-gatekeeper` and `pstack-workshop`. Each component contains these fields.

- `product` identifies the distribution by name and upstream repository.
- `inputs` contains the component ID, pinned source, file hashes, toolchain pins, runtime requirements, and packaging revision. Gatekeeper uses the pinned source archive SHA-256. Workshop uses the npm source tarball and SHA-512 integrity from its lockfile.
- `recipe_sha256` hashes the canonical `inputs` object. File hashes cover the reviewed wrapper, patch, recipe scripts, and Workshop's copied source and grilling reference.
- `targets` maps the normalized OS and architecture to the platform record, unresolved input requirements, and candidate identities for local and prebuilt modes. Workshop includes the Node ABI. The full identity digest hashes the object `{schema_version, recipe_sha256, target, build_mode}`. The first 24 hex characters form the candidate build ID.
- `evidence` lists additional skill, installer, template, test, and CI inputs. It includes the integrity-checked npm tarball entries from both Workshop locks. These inputs accompany the build but do not affect the recipe digest independently of the files and pins in `inputs`.

Canonical JSON uses Python's `json.dumps` with `sort_keys=True`, `separators=(',', ':')`, and `ensure_ascii=True`, encoded as UTF-8. Hash the bytes without the final newline. Files use repository-relative POSIX paths. Generated `build-inputs.json` and `releases.json` files are excluded from all hashes.

The checked-in [toolchain lock](toolchain-lock.json) records reviewed target and ABI mappings. Current CI pins Go and Node to exact versions, while Python and Java have version ranges. Unresolved entries identify inputs whose exact retained bytes or platform baseline still need review. Treat any nonempty `unresolved` list as a release blocker. A candidate ID is not evidence of a qualified build. Release collection must verify the listed archives and complete those pins before claiming reproducibility.

The generated per-skill records omit `evidence` so a copied or symlinked skill can read the recipe and target metadata independently of this checkout. The legacy runtime cache and build identifiers remain in use during the inventory pilot.
