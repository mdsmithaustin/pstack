# Integration input inventory

Run `mise run integrations-inventory` or `python3 tools/integrations/inventory.py` from the PStack repository root. The command reads the working bytes of tracked files and writes canonical JSON to stdout. Stage new inputs, including verification inputs, before regenerating. It needs no network, cache, or installed integration.

Run `python3 tools/integrations/inventory.py --write` to update both skill records.

- `skills/poteto-mode/scripts/no-mistakes/build-inputs.json`
- `skills/workshop/scripts/build-inputs.json`

Run the same command with `--check` to verify them without writing files. Both modes reject symlinked record paths, including their parent directories. A nonzero exit means generation or verification failed. Review and commit the regenerated records with their source changes.

The inventory validates required tracked inputs, reviewed version pins, and platform targets. It checks compatible locked versions for required dependencies and installed peers, along with the recorded registry URLs and SHA-512 integrity fields. Archive contents require separate verification.

## Format

The stdout record has a `schema_version` of 1 and a `components` map keyed by `pstack-gatekeeper` and `pstack-workshop`. Each component contains these fields.

- `product` identifies the distribution by name and upstream repository.
- `inputs` contains the component ID, pinned source, file hashes, toolchain pins, runtime requirements, and packaging revision. Gatekeeper uses the pinned source archive SHA-256. Workshop uses the npm source tarball and SHA-512 integrity from its lockfile.
- `recipe_sha256` hashes the canonical `inputs` object. File hashes cover the reviewed wrapper, patch, recipe scripts, and Workshop's copied source and grilling reference.
- `targets` maps the normalized OS and architecture to the platform record, unresolved input requirements, and candidate identities for local and prebuilt modes. Workshop includes the Node ABI. The full identity digest hashes the object `{schema_version, recipe_sha256, target, build_mode}`. The first 24 hex characters form the candidate build ID.
- `evidence` lists additional skill, installer, template, test, and CI inputs. Workshop evidence includes the recorded npm tarball versions, URLs, and integrity values from both Workshop locks. These inputs accompany the build but do not affect the recipe digest independently of the files and pins in `inputs`.

Canonical JSON uses Python's `json.dumps` with `sort_keys=True`, `separators=(',', ':')`, and `ensure_ascii=True`, encoded as UTF-8. Hash the bytes without the final newline. Files use repository-relative POSIX paths. Generated `build-inputs.json` and `releases.json` files are excluded from all hashes.

The checked-in [toolchain lock](toolchain-lock.json) records reviewed target and ABI mappings. Current CI pins Go and Node to exact versions, Python to a minor version, and Java to a major version. Unresolved entries identify inputs whose exact retained bytes or platform baseline still need review. Qualifying a build for a release requires completing those pins and verifying the listed archives. Candidate identities alone describe the selected inputs and build mode.

Each generated skill record contains its component object without `evidence`. The legacy runtime cache and build identifiers remain in use during the inventory pilot.
