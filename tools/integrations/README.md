# Integration input inventory

Run `mise run integrations-inventory` or `python3 tools/integrations/inventory.py` from the PStack repository root. The command reads the working bytes of tracked files and writes canonical JSON to stdout. Stage new inputs, including verification inputs, before regenerating. The inventory requires Git and Python 3.14 or later. You can run it offline without installing Python packages or integrations.

Run `python3 tools/integrations/inventory.py --write` to update `skills/poteto-mode/scripts/no-mistakes/build-inputs.json`.

Run the same command with `--check` to verify it without writing files. Both modes reject symlinked record paths, including their parent directories. A nonzero exit means generation or verification failed. Review and commit the regenerated record with its source changes.

## Workflow parser

The inventory vendors parser modules from the [PyYAML 6.0.3 source archive](https://files.pythonhosted.org/packages/05/8e/961c0007c59b8dd7729d542c61a4d537767a59645b82a0b521206e1e25c2/pyyaml-6.0.3.tar.gz) with SHA-256 `d76623373421df22fb4cf8817020cbb7ef15c725b9d5e45f17e189bfc384190f`.
The inventory requires the local node loader, all nine modules listed below and the license to be Git-tracked. All three modes reject a required file missing from the Git index, even if it remains in the working tree. The inventory hashes the tracked files in `tools/integrations/pyyaml/` as verification evidence. The installed skills omit this directory.

To reproduce the parser, verify the archive digest and extract the archive. Copy the [license](pyyaml/LICENSE) from the archive root into `tools/integrations/pyyaml/`. Copy the following modules from `lib/yaml/` into the same directory unchanged. Keep the local [node loader](pyyaml/__init__.py).

```text
composer.py  error.py     events.py   nodes.py  parser.py
reader.py    resolver.py  scanner.py  tokens.py
```

## Validation

The inventory validates required tracked inputs, reviewed version pins, and platform targets. The toolchain lock must declare the integer `schema_version` 1.

Every external `uses` reference in the integration workflow's jobs and steps must specify a full 40-character commit hash. The YAML parser requires scalar mapping keys and rejects duplicates by their decoded text. It rejects recursive aliases and explicit non-string tags on scalar values. Plain scalar values retain their text, including `run: true` and unquoted dates in step environments. The workflow must include exactly one checkout, upload-artifact, setup-python, setup-go, and setup-node action from the `actions` owner. Action owner and repository names are case-insensitive. Each setup step must specify a single version string in its `with` inputs. Use a Python major.minor or major.minor.patch version and exact three-part Go and Node versions. Quote versions in YAML. The parser rejects an unquoted, untagged Python major.minor version pin. Version-file inputs are rejected. Comments and shell examples do not supply pins. The selective Gatekeeper install step and the shared installer probe must pin the same exact version of `skills`.

The inventory requires both [Gatekeeper reference compatibility digests](../../CONTRIBUTING.md#contributor-checks) to match the tracked Poteto Mode reference files.

The inventory validates the [Gatekeeper release contract](../../skills/poteto-mode/scripts/no-mistakes/gatekeeper.json), including asset names, SHA-256 digests and build keys. Each target's compressed notices must be tracked and their decompressed bytes must match the contract's digest. The inventory derives the source asset URL in the generated record from the contract.

PStack validates the [Workshop tests](../../tests/workshop/) that run in the integration workflow. [PStack Builds](https://github.com/mdsmithaustin/pstack-builds/tree/main/workshop) maintains the application inventory and rebuild checks.

The test manifest must pin Playwright and match its version 3 lockfile. Remove any sibling `npm-shrinkwrap.json` because npm gives it precedence. Pin all direct dependencies, peers and overrides to exact versions. A root optional dependency cannot also appear in the dependency, development or peer declarations. Root peer metadata must match the lock. Omit `engines` in both files or declare Node `>=24.11.0` in both.

Each dependency must resolve to a compatible locked version. A transitive optional peer can be absent. Required dependency paths must support Linux x64 with glibc and macOS arm64. Use each package's registry tarball URL and SHA-512 integrity. Each URL must identify one digest and vice versa. Archive contents require separate verification.

## Format

The stdout record has a `schema_version` of 1 and a `components` map with one entry, `pstack-gatekeeper`. It contains these fields.

- `product` identifies the distribution by name and upstream repository.
- `inputs` contains the component ID, pinned source, file hashes, toolchain pins, runtime requirements, and packaging revision. Gatekeeper includes the pinned source archive SHA-256 and the [retained-input recipe](gate.md). Its toolchain records the recipe’s exact Go requirement in `retained_go` and the CI version in `go`.
- `recipe_sha256` hashes the canonical `inputs` object. The inventory hashes `tools/rebase_integrations.py`, including its retained archive URLs. File hashes also cover the offline Gatekeeper recipe, wrapper, managed gate module, Gatekeeper release contract, target notices, both candidate patches, license, and build tools under `tools/integrations/gatekeeper/`, including the package builder, launcher template, and isolation tool and patches. They also cover the isolation fixture under `tests/tools/integrations/gatekeeper/`.
- `targets` maps the normalized OS and architecture to the platform record, unresolved input requirements, and candidate identities for local and prebuilt modes. The full identity digest hashes the object `{schema_version, recipe_sha256, target, build_mode}`. The first 24 hex characters form the candidate build ID.
- `evidence` records verification inputs. Evidence entries affect the recipe digest only when their underlying files or pins are also in `inputs`.
  - `files` contains hashes of skill, installer, template, test, and CI inputs. The inventory includes the shared patch replay, integration CI, and inventory test suites. It also includes the pin checker and scanner that the integration CI tests load. Gatekeeper includes its candidate, retained-input, release, wrapper, readiness, review, and managed gate tests. It also includes the legacy recipe fixture, candidate launch guide, upgrade verification, gate configuration and PR template. Its selective installation evidence includes the root README, the install test, the Gatekeeper reference checker, and the Gatekeeper invocation policy. The shared installation checks cover the Workshop skill and its tests.
  - `tools` records the skills installer and the verification Node version.
  - `test_prerequisites_documented` is a boolean. It indicates whether the [contributor test-tier prerequisites](../../CONTRIBUTING.md#contributor-checks) name Git and Python and link to this inventory reference in the same paragraph. The check ignores HTML comments and paragraph line wrapping.
  - `npm_tarballs` records versions, URLs and integrity values for the Workshop test lock.

Canonical JSON uses Python's `json.dumps` with `sort_keys=True`, `separators=(',', ':')`, and `ensure_ascii=True`, encoded as UTF-8. JSON output and generated records end with one newline. Hash canonical objects without this newline. Hash file bytes as read and use repository-relative POSIX paths as keys. Generated `build-inputs.json` and `releases.json` files are excluded from all hashes.

The checked-in [toolchain lock](toolchain-lock.json) records reviewed targets. Each platform record has the fields `os`, `arch`, and `baseline`. CI pins Go and Node to exact versions and Python to a minor version. Each target's `unresolved` list combines the common and component-specific gaps from the lock and adds `OS baseline` when the baseline is null. Qualifying a build for a release requires completing those pins and verifying the listed archives. Candidate identities alone describe the selected inputs and build mode.

The generated skill record contains the component object without `evidence`. The `--check` mode validates the inventory and compares the record byte for byte. Valid changes confined to evidence, such as prose edits to the root README, leave the candidate identities and generated record identical. Candidate identities are reserved for the rollout. The existing runtime cache and build identifiers, including the build ID from the [offline Gatekeeper rehearsal](gate.md#rehearse-a-gatekeeper-upgrade-offline), remain in use during the inventory pilot.
