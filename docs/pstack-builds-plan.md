# PStack Builds implementation plan

PStack Gatekeeper gets its own configuration, Git names, operator help and recovery path. PStack Workshop can ship independently. This is a plan. The [current guide](integration-build.md) applies until rollout.

Use [Poteto Mode](../skills/poteto-mode/SKILL.md) across both repositories. Give each Gatekeeper owner this plan, the [operator requirements and examples](pstack-gatekeeper-plan.md) and the [handoff results](stock-handoff-probe.md). This plan accounts for PStack `2d96462b` and PStack Builds `15ccd2e`.

## Gatekeeper PR order

Follow the table in landing order. G1 through G11 cover Gatekeeper. A, B and C are the PStack release PRs in steps 5 and 6. The dependencies below govern parallel work. [Section 3](#3-pstack-gatekeeper-delivery) assigns files and acceptance checks. G1 and G2 start independently on PStack trunk. G8 can run alongside G6 in its own worktree. Coordinate shared launcher code and recheck against the first merged change. G10 starts on PStack Builds trunk. All other PRs target PStack.

| PR | Wait for | Outcome |
| --- | --- | --- |
| G1 | Trunk | Reproduce ownership conflicts and report unsupported versions. |
| G2 | Trunk | Ship a launcher that works before activation. |
| G3 | G2 | Isolate engine names, Git objects and private state. |
| G4 | G3 | Resolve trusted policy and report effective values. |
| G5 | G4 | Preview local activation and team policy separately. |
| G6 | G5 | Explain every choice in installed help and the operator guide. |
| G7 | G6 | Route setup, status, publishing and recovery through the launcher. |
| G8 | G5 | Upgrade and restore older PStack installations. |
| G9 | G1, G7, G8 and proven exclusion | Switch owners safely in both directions. Currently blocked. |
| A | G9 and steps 1 and 2 | Prepare the opt-in release candidate. |
| G10 | Merged candidate PR A | Qualify the package in PStack Builds. |
| B | G10 and approved signed publication | Pin the qualified package for opt-in use. |
| C | B and verified recovery of its exact installation | Change the preparation default after operator approval. |
| G11 | Approved rollout PR C | Adopt the policy in PStack through a separate team decision. |

The Gatekeeper release sequence in steps 5 and 6 fits between G9 and G11. Merge the candidate in PR A. Qualify its exact bytes in G10 before public release. PR B pins those bytes for opt-in use. PR C changes defaults after a separate rollout review.

**Operator review before merge** applies to G2, G3, G4, G5, G6, G7, G8, G9, A, C and G11. Require the same review if another PR changes an interaction.

## Distribution names

The first independent releases will ship as **PStack Gatekeeper** and **PStack Workshop**. Use these names in setup, help, version output, release notes, downloads and recovery instructions. The names identify the distributions PStack maintains. Keep upstream authorship, licenses and exact source revisions visible in every release.

| Distribution | Purpose | Packaged command and component ID | Example release tag | Upstream |
| --- | --- | --- | --- | --- |
| PStack Gatekeeper | Review, test, repair and publish changes | `pstack-gatekeeper` | `pstack-gatekeeper/v1.0.0` | Pinned upstream gate in the source inventory |
| PStack Workshop | Run interactive design and review sessions | `pstack-workshop` | `pstack-workshop/v1.0.0` | `kunchenguid/lavish-axi` |

Version each distribution independently of its upstream and of the PStack suite. Name archives by component, distribution version and target, for example `pstack-gatekeeper-v1.0.0-linux-amd64.tar.gz` and `pstack-workshop-v1.0.0-darwin-arm64-node-abi-<abi>.tar.gz`. Substitute the tested numeric ABI when packaging. The versions illustrate the format.

## Agent skills

PStack owns the agent instructions as well as the executables. Ship skills from `mdsmithaustin/pstack` through the existing skills installer. Keep PStack Builds responsible for runtime packages and recovery archives. Neither distribution installs a second copy of a skill.

| Distribution | PStack skill | Upstream behavior to replace |
| --- | --- | --- |
| PStack Gatekeeper | Keep [the Gatekeeper skill](../skills/gatekeeper/SKILL.md) for `/gatekeeper` or `$gatekeeper` | Keep the upstream installer out of the package. Gatekeeper works without the upstream skill. |
| PStack Workshop | Keep [the existing Workshop skill](../skills/workshop/SKILL.md) for `/workshop` or `$workshop` | [Upstream Lavish](https://github.com/kunchenguid/lavish-axi/blob/952b80866d6076773667e1b2ff2abe22eb79fd97/README.md) supplies `/lavish` and an internal `lavish-design` skill. Exclude both from distribution. |

Do not register upstream names as aliases. Leave independently installed skills, plugins and user edits intact. Document the new commands in setup and explain which installation handles each request when both are present. Preserve original skills and notices in the archived source for recovery and attribution, outside agent discovery paths.

## Same-host coexistence

All four products and their skills can be installed under the same user account, in either order. Installing, upgrading or removing a PStack distribution must leave upstream binaries, skills, configuration, sessions and services intact. Keep PStack executables, caches, state and update checks separate. Use explicit executable paths and per-process environment settings. Never rely on which executable appears first on `PATH`.

| Scope | Required behavior |
| --- | --- |
| Different repositories on one host | Repository A can use the upstream gate while repository B uses Gatekeeper. Changing A must leave B operational. |
| One local Git repository | At most one gate owns publication across the main checkout and every linked worktree. Key selection by the resolved Git common directory. Separate clones of the same origin choose independently. |
| One working directory | Lavish and Workshop can run concurrently with separate sessions, ports and storage. Neither takes over the other's session. No repository selection is needed for the editors. |

Show the selected gate and affected worktrees in setup and status. Installation alone never enrolls a repository. A request for the inactive gate reports the active owner and offers a preview only for a supported pair. For an unsupported pair, explain the blocker and keep the verified owner active. Never switch automatically, start a competing run or silently bypass a required gate.

## What counts as Level 4

An operator starts with a clean machine, an independently stored recovery copy and a trusted verification key. With external networking disabled, they can **build Gatekeeper and Workshop from source, run the integration checks and install the results in a fresh checkout**. They need neither upstream maintainers nor access to GitHub, Go proxies, npm, package registries or hosted CI. A successful restore of yesterday's binaries proves availability only.

Qualify each component, release and target separately. Start with Linux x86-64 on Ubuntu 24.04 to match CI, then macOS arm64 to cover the development host. Start Workshop with Node 26.13.1. Record the exact OS baseline and Node ABI tested. Keep existing source preparation available on other supported configurations. Make no Level 4 claim for them until they pass the same drill.

Assume working hardware, an approved host OS and a way to load the recovery media. Retain the build environment and verification tools. Live model providers, live Figma access, the public installer service and the ability to publish while GitHub is down are outside the rebuild test. Use local doubles for external services.

## Ownership

| Location | Responsibility |
| --- | --- |
| `mdsmithaustin/pstack` | Own the upstream pins, source patches, recipes, tests, launchers, compatibility rules and reviewed download digests. Keep PR verification read-only. |
| `mdsmithaustin/pstack-builds` | Run those recipes at a reviewed PStack commit. Own input collection, platform images, independent release histories, signing, recovery tools, retention and restore reports. Keep large files outside Git. |
| Independent backup under maintainer control | Hold the complete recovery copy outside GitHub with separate credentials. Keep a second, offline copy of the trusted verification key and bootstrap instructions. |

No permanent upstream forks are needed. Keep the source patches and the commands that apply them in one PStack change.

## Delivery sequence

Steps 1 and 2 describe shared requirements. Reuse the existing pilot and close its gaps before qualification. Run steps 3 and 4 independently. Start the step 7 drill with each candidate. Prepare step 5 with empty manifests before qualification. Publish and promote only qualified targets. G11 follows rollout approval.

### 1. PStack PR to define the inputs and split fetching from building

- Define both distribution names, component IDs and upstream mappings once in the PStack build schema. Use them in both repositories. Give each packaged command a `--version` response with the product name, distribution version, build ID and upstream revision. Keep the existing skill entry points. Preparation must never replace a user's upstream executable or modify their global `PATH`.
- Inventory upstream skill files, embedded installer payloads, generated CLI guidance, plugin manifests and discovery hooks at each pin update. Review newly introduced entry points before promotion. Record the PStack skill revision and supported runtime versions in the release evidence. Include the matching skills and their dependencies in every recovery copy.
- Extend `tools/integrations/` with versioned schemas, a deterministic inventory generator and recipe entry points. Read existing pins and locks directly. Record missing pins in a reviewed toolchain lock, including exact patch versions, target-specific downloads and digests. Reject floating refs, ambiguous targets and unverified inputs.
- Generate a compact `build-inputs.json` in each skill's `scripts/` directory. Ship the recipe fingerprint, target mapping, toolchain pins and expected input hashes there. CI regenerates and checks the files. The installed skill must identify a matching build without the repository's `tools/` directory. Exclude this generated record and release manifests from their own inputs.
- Define the new identity before collecting artifacts. Preserve the gate's existing ID for legacy caches and running registrations. For new builds use the first 24 hex characters of the versioned input hash including build mode, normalized target and toolchain. Embed it in IPC and store the full digest in the cache receipt. Separate prebuilt and local paths. Introduce the new default only at rollout. A changed ID at the same pin still needs an explicit upgrade preview and acceptance. Preserve the existing rollback chain.
- Refactor [rebase_integrations.py](../tools/rebase_integrations.py) to accept a local input directory and component selection. Preserve the combined default, PR-base comparison, candidate replay and `verified.json`. Add separate operations for collecting inputs online, building offline, testing the resulting installation and packaging it. Run the same recipes locally and in both repositories.
- Add proposed mise tasks `integrations-inventory`, `integrations-rebuild` and `integrations-verify`. Also document the underlying commands for recovery without mise. Extend [integration CI tests](../tools/test_integration_ci.py) for a missing pin, bad digest, unsupported target, empty cache and an attempted download during offline mode.

**Exit.** Two inventories of the same tree match. Changing a patch, build recipe, toolchain or lock changes the affected input digest. A docs-only edit leaves it unchanged unless the file ships in the build. The existing [required integration workflow](../.github/workflows/integration-build.yml) still passes. New offline options must reject missing inputs before falling back to curl, npm or a remote Go proxy. Leave default preparation unchanged during the pilot.

### 2. Bootstrap PStack Builds and archive before publishing

- Verify protection of the default branch and release tags, and require CI. Extend the existing `collect.yml`, `rebuild.yml`, `restore.yml`, `tools/restore` and recovery runbook. Keep publishing disabled. Allow a manual request for a full PStack commit verified as merged to the protected default branch with successful required checks. Record the tested PR tree and verify the integration inputs match the selected commit.
- Archive both repositories' exact tracked source and the Git history needed for the selected base and previous release. Include the installer, its dependency graph, test fixtures, licenses, operating system libraries, compilers, verification tools and dependency files. Exclude credentials, user caches, sessions and gate databases. Use a content-addressed store with a signed inventory of names, sizes, digests, origins, licenses and component references.
- Define a portable recovery directory with `inventory.json`, a detached signature, `objects/sha256/`, an environment image and a short bootstrap guide. Start with a maintainer-held signing key and a standard offline verifier. Verify the inventory and restore tool with a trusted copy of the verifier before executing restored code. Keep the offline rebuild independent of signing access. Sign its evidence afterward.
- Save a loadable Linux image including its layers, with a pinned build definition. On macOS retain a restorable native environment or machine image under permitted terms. Identify host prerequisites and preserve the SDK, toolchain and browser needed for each target. Block qualification if a required input cannot be retained. Review redistribution separately before making any input archive public.
- Write an independently restorable copy outside GitHub. Verify by reading it back. Retain every promoted release and its dependencies, including prior gate generations needed for rollback. Garbage-collect only unreferenced trial data. Measure storage and elapsed restore time during the pilot.

**Exit.** An operator can verify and unpack one complete candidate from the backup without credentials for GitHub. Corrupted, missing and substituted objects are rejected before execution. A runner cache, a registry URL or a container digest alone cannot satisfy this check.

### 3. PStack Gatekeeper delivery

Use [Poteto Mode](../skills/poteto-mode/SKILL.md) for each PR. Give each owner the [operator requirements](pstack-gatekeeper-plan.md), the [handoff evidence](stock-handoff-probe.md), the assigned checklist below and the approved endpoint. Preserve the operator's request in the work brief.

#### What changes for an operator

The launcher and the private engine have separate lifetimes. Install the launcher in the package's `bin/` directory and resolve the matching engine from its verified receipt. Keep the launcher available for status and recovery without an active engine or skill directory. Keep PStack's skill installer independent. The [shortcut](../skills/gatekeeper/SKILL.md), [offline recipe](../tools/integrations/gate.md) and Linux rehearsal already exist. Extend them.

Use **PStack Gatekeeper** throughout skills, prompts, setup, diagnostics and generated text. Call a separately installed owner **the upstream gate**. Limit upstream product credit to README and help. Preserve licenses, provenance, immutable source references and private legacy identifiers. Keep legacy detection in one adapter. Preserve existing names in place only for previously installed generations and their recovery. Never create a placeholder remote under the old name.

| PStack-owned item | New name or rule |
| --- | --- |
| CLI and skills | `pstack-gatekeeper`, `/gatekeeper`, `$gatekeeper`. Keep `/setup-pstack` for setup. |
| Team policy and local remote | `.pstack-gatekeeper.yaml` and `pstack-gatekeeper`. A policy can require a gate. Only approved local registration selects an owner. |
| Git preference and environment | `pstack.gatekeeperOffer` and `PSTACK_GATEKEEPER_*`. Detect nested runs and sandbox restrictions before filtering inherited variables. |
| State and cache | Use `pstack/gatekeeper/` under separate state and cache roots. Key private state by Git common directory and generation. Check socket path limits. |
| Git objects | Use `refs/pstack-gatekeeper/`, archive tags under `refs/tags/pstack-gatekeeper/` and the optional `pstack-gatekeeper/evidence` branch. Leave user branches and PStack snapshot conventions alone. |
| Generated records | Give checks, PR ownership markers, attestations and evidence markers distinct identities. Verify readers before enabling writers. Preserve existing PR text and evidence or refuse an ambiguous update. |

#### Configuration choices

Offer these choices at enrollment. Installation, upgrades and status checks never enroll a clone or regenerate policy. Activation leaves the service stopped until needed. A team file requires a separate decision to write it and separate authority to publish it. The [help draft](pstack-gatekeeper-plan.md) explains consequences and alternatives.

| Choice | Recommendation for a fresh setup |
| --- | --- |
| `intent.publish_intent` locally and `pr.publish_intent` for the team | Set both to false when creating their respective configurations. Retain per-run omission. |
| `test.evidence.store_in_repo` and `test.evidence.attach_media` | Set both to false locally. Show effective overrides and destinations before publication. |
| `pr.appendix` | Suggest `minimal` in the team draft. Preview `collapsed` and `full`. |
| `protected_paths` | Include the policy itself. Suggest `.github/workflows/**` and `.github/rulesets/**` on GitHub. Preserve existing protections. |
| `pr.template` | Suggest one valid template from the trusted default branch. Ask if several qualify. Omit if none qualify. |
| `commands.lint` | Suggest the project's own task from CI or a task definition. Show the exact command and source. Require confirmation. |
| `ci.rebase_behind` and `ci.carry_review_on_replay` | Offer independently. Both start off in a clean installation. Omit both from the starter file and show inherited values. |

Use only the selected engine's settings. If both files exist, flag contradictory requirements and hold publication until resolved. Never silently merge or synchronize policies. If only the other engine's requirement exists, preserve it. Require that engine or a team-approved equivalent before publication. New settings on a feature branch cannot authorize their own use.

#### Rules for every PR

- Start each independent root on current trunk. Start dependent work after its listed predecessors merge. Keep each writer in a separate worktree. Each checklist names the permitted files or directories in PStack unless it names PStack Builds.
- Run the matching Poteto Mode playbook. Before reporting code ready, rebase onto current trunk through the authorized workflow. Let the active gate handle published branches. Preserve required CI and record the tested head, commands, expected outcomes, actual results and evidence paths.
- Check unit, live and performance results separately. Require the expected exit status and evidence that every required scenario ran. For G1, exit 1 with a reproduced blocker proves the diagnostic only. Exit 2 leaves the probe incomplete. A missing result, skip or empty run fails verification. For an expected refusal require the specified refusal and unchanged protected state.
- **Proposed performance budget.** For each named probe, measure trunk first on the same host, fixture and cache conditions. Compare medians of five runs per revision. Fail if the median exceeds the greater of 1.20 times the trunk median and the trunk median plus 100 ms. Record both medians and the limit.
- Follow the [Swarm-verify once rule](../skills/poteto-mode/playbooks/autopilot-full.md) at the code-ready head. Rerun required checks, exercise the real interaction, audit the diff and compare with trunk. Check the evidence. Use one verifier after a rebase, conflict resolution or minor repair. Repeat the full pass for new behavior, a redesign or a large new diff. Track nonblocking findings as follow-ups. Take security, privacy, authentication, data and permission findings directly to the operator.
- PRs marked **Operator review** require the operator to inspect the interaction and approve it before merge. Publication and merge each require the applicable authority. The plans below grant neither. Keep the installed default path working throughout the pilot. Test new registrations only in disposable checkouts until G9 proves exclusion and the release steps qualify the target. Keep the new skill route opt-in until its launcher is available. Missing components must never trigger an automatic fallback to the other gate.

#### Handoff proof required before G9

The [current probe](stock-handoff-probe.md) found that the old bare repository can still accept pushes and the old CLI can start reruns after remote removal. The probe did not establish whether those jobs can publish. Separate names remove a collision that currently discourages a second registration. A PStack-only lock cannot exclude the other daemon.

1. Run G1 against each candidate upstream version. Require a supported way to suspend just one repository reversibly while another repository uses the same daemon. Reject patches to the installed upstream binary, direct database edits, destructive removal and stopping the shared daemon.
2. In a disposable test pause after admission, then attempt upstream initialization from a linked worktree. If it succeeds, resume and require PStack to stop before writing, identify the owner and refuse the next run. Compare origin refs and PR writes. Repeat for an update, queued retry and daemon restart.
3. Race registration against an in-progress push and PR write. Show that the engines exclude competing writes throughout each operation. Test both starting owners, direct CLI calls, retained hooks, bare pushes and old jobs. A check immediately before a write leaves a race during the write.
4. Record a pass per version and target or the exact missing capability. **Blocked on the current pin.** The G1 diagnostic can merge with this result. Keep G9 and subsequent Gatekeeper release work on hold until the proof passes. Workshop proceeds independently.

For G9, preview the selected owner, both verified binaries and versions, state paths, affected worktrees, policy, destinations and recovery plan. Check all branches for held pushes, active runs, monitors and unpublished work. Reject split routing. Support starting with either product, including no previous upstream registration.

The proposed `pstack-gatekeeper migrate --to gatekeeper` and `pstack-gatekeeper migrate --to upstream` operations only preview. Require `--accept <preview-digest>` for the exact plan. Stage the destination privately. Recheck both owners and idle state under mutual exclusion. Save routing and hook fingerprints outside the checkout. Suspend the source before enabling the destination. Verify ownership in every worktree. After interruption, block publication until explicit resume or verified restoration. Retain histories and rollback chains separately. Never switch as part of ordinary activation.

#### Offline inputs for G3, G8 and G10

Retain the original source archive at `91d52d7b96068808cfc2f49c872b81957028a3fc`, its SHA-256, license, patch, prior versions and the unmodified comparison binaries. Include Go 1.25.0, Python, Git and the module proxy verified against `go.sum`. Use fresh caches, `GOTOOLCHAIN=local`, `GOWORK=off`, read-only module files, native target and CGO disabled. Run the [offline recipe](../tools/integrations/gate.md) against local archives. Require a passing `TestPstack` in all eight packages and the expected IPC identifier. Archive the launcher, help, engine, license and full build receipt. Verify the branch inventory on the installed package.

#### G1. Reproduce competing ownership

The [probe merged in #699](https://github.com/mdsmithaustin/pstack/pull/699) starts with each owner and checks the unrelated repository on the shared daemon. It shows that the upstream gate can still accept work after its remote is removed. Extend that probe to cover downstream writes and the remaining cases below.

- [ ] **Depends on** Trunk.
- [ ] **Files** `tools/check_stock_handoff.py`, `tools/test_stock_handoff.py`, `docs/stock-handoff-probe.md`.
- [ ] **Change** Extend the existing probe to record which engine can accept work and which can write to an instrumented test origin and PR service.
- [ ] **Result** Report observed writes, accepted runs, refused attempts and untested paths separately for each version. A reproducible refusal to qualify is a valid probe result.
- [ ] **Unit** Distinguish blocked, incomplete and proven outcomes. A missing job, skipped scenario or unreachable service cannot count as exclusion.
- [ ] **Live** Use unmodified upstream binaries, two repos sharing a daemon, a separate clone and a linked worktree. Reproduce the pinned rerun and bare-push failures. Verify the unrelated repo still runs. Retain refs, run IDs and daemon identity.
- [ ] **Performance** Time the existing Linux handoff probe with warm build inputs. Compare the same original cases under the new recorder. Apply the shared budget.
- [ ] Run `$deslop` once on the whole diff before independent review. Credit the builder's recorded pass.
- [ ] Open through [Opening a PR](../skills/poteto-mode/playbooks/opening-a-pr.md). Use [Gated publish](../skills/poteto-mode/references/gated-publish.md) for a gated checkout.

#### G2. Give the launcher a stable home

Coordinate with the paused PRs for the [reviewed build inputs (#702)](https://github.com/mdsmithaustin/pstack/pull/702) and [offline candidate packaging and upgrade rehearsal (#705)](https://github.com/mdsmithaustin/pstack/pull/705). Reuse their inventory, candidate build identity and packaging work once reviewed and integrated. Agree on ownership of `tools/integrations/gate.py` with #705 before editing it. Retain the launcher acceptance checks below.

- [ ] **Depends on** Trunk. **Operator review** before merge.
- [ ] **Files** `skills/poteto-mode/scripts/`, `tools/integrations/gate.py`, `tools/integrations/gatekeeper/`, `tools/test_gate_readiness.py`, `tools/test_offline_gate.py`.
- [ ] **Change** Package the Python lifecycle launcher beside its verified private engine. Consolidate legacy detection there. Resolve binaries by verified path independently of shell search order or the optional skill.
- [ ] **Result** Version, status and recovery work before activation and after skill removal. Refuse removal that would strand an active checkout. Keep existing status codes and muted offers.
- [ ] **Unit** Cover off, required, trial, upstream, older managed, conflicting and nested-run states. Reject changed receipts, mismatched targets and unsafe paths.
- [ ] **Live** Reverse the executable search order in a fresh home. Query a linked worktree and an upstream-only checkout offline. Remove the shortcut and read status again. Require the same owner, no downloads, no daemon start and no writes.
- [ ] **Performance** Time warm status against current wrapper readiness on the same checkout. Apply the shared budget.
- [ ] Run `$deslop` once on the whole diff before independent review. Credit the builder's recorded pass.
- [ ] Open through [Opening a PR](../skills/poteto-mode/playbooks/opening-a-pr.md). Use [Gated publish](../skills/poteto-mode/references/gated-publish.md) for a gated checkout.

#### G3. Isolate engine names and storage

- [ ] **Depends on** G2. **Operator review** before merge.
- [ ] **Files** `skills/poteto-mode/scripts/`, `tools/integrations/gate.py`, `tools/integrations/gatekeeper/`, `tests/tools/integrations/gatekeeper/`, `tools/test_managed_gate.py`, `tools/test_offline_gate.py`.
- [ ] **Change** Move new engine readers and writers to the [new names](#what-changes-for-an-operator). Cover hooks, the daemon, nested calls, recovery, evidence, generated commits and PR ownership. Remove embedded upstream skill installation and refresh paths.
- [ ] **Result** A disposable checkout produces only PStack-owned names. An occupied remote, incompatible check or disputed PR marker causes a refusal before any overwrite.
- [ ] **Unit** Round-trip every generated name. Check hook targets, environment isolation, socket length, marker ownership, attestation consumers and the existing trial installation guard.
- [ ] **Live** Build the patched engine. Run against a local origin with both products installed. Exercise evidence publication against a local double, recovery and a PR update. Compare refs, tags, comments, logs and upstream files. Preserve author text and foreign evidence.
- [ ] **Performance** Time a local hook delivery with simulated providers against the previous engine on identical commits. Apply the shared budget.
- [ ] Run `$deslop` once on the whole diff before independent review. Credit the builder's recorded pass.
- [ ] Open through [Opening a PR](../skills/poteto-mode/playbooks/opening-a-pr.md). Use [Gated publish](../skills/poteto-mode/references/gated-publish.md) for a gated checkout.

#### G4. Resolve trusted policy and explain each value

- [ ] **Depends on** G3. **Operator review** before merge.
- [ ] **Files** `tools/integrations/gatekeeper/`, `tools/integrations/gate.py`, `tools/integrations/inventory.py`, the generated inventory, `tests/tools/integrations/gatekeeper/policy-test.patch`, `tools/test_gatekeeper_candidate.py`, `docs/integration-build.md`.
- [ ] **Change** Give setup and the engine one policy resolver. Separate gate requirements, selected owner, effective settings and proposed edits. Keep the local preview offline. Revalidate the trusted default branch when a run starts.
- [ ] **Result** Each option reports its value, source and scope. Missing cached facts show as unknown. Invalid or contradictory requirements hold publication. Existing policy takes precedence over suggestions.
- [ ] **Unit** Cover every row in the configuration table, both policy files, missing registration, unavailable trusted policy, local overrides, explicit false values and a feature branch that tries to loosen controls.
- [ ] **Live** Change the trusted branch after preview in a test origin. Start a run with a conflicting feature-branch lint command and template. Observe only approved inputs or an explicit hold. Confirm a protected edit pauses the entire automatic commit.
- [ ] **Performance** Time cached policy inspection in a linked worktree against trunk readiness with the same policy fixture. Apply the shared budget.
- [ ] Run `$deslop` once on the whole diff before independent review. Credit the builder's recorded pass.
- [ ] Open through [Opening a PR](../skills/poteto-mode/playbooks/opening-a-pr.md). Use [Gated publish](../skills/poteto-mode/references/gated-publish.md) for a gated checkout.

#### G5. Separate activation from drafting team policy

- [ ] **Depends on** G4. **Operator review** before merge.
- [ ] **Files** `skills/poteto-mode/scripts/`, `tools/test_managed_gate.py`, `tools/test_gate_readiness.py`.
- [ ] **Change** Offer a local activation preview and a separate optional team diff. Bind each approval to its exact inputs. Give existing teams a reviewed one-time import. Leave a draft outside the worktree until requested.
- [ ] **Result** Show owner, worktrees, state, default branch, push and PR destinations, current values and proposed changes. A refusal, stale approval or unsupported route changes nothing. An upgrade never regenerates policy.
- [ ] **Unit** Test no template, multiple templates, invalid paths, a confirmed project task, an unknown provider, separate fork targets and independent approvals. Discovery executes no candidate command.
- [ ] **Live** In a disposable clone decline both choices, then approve activation alone. Compare Git config and tracked files. Request a draft, change the default branch and verify stale acceptance fails. Apply a fresh approved diff and confirm no commit, push or PR.
- [ ] **Performance** Time the local preview against trunk activation preview with the same prepared cache. Apply the shared budget.
- [ ] Run `$deslop` once on the whole diff before independent review. Credit the builder's recorded pass.
- [ ] Open through [Opening a PR](../skills/poteto-mode/playbooks/opening-a-pr.md). Use [Gated publish](../skills/poteto-mode/references/gated-publish.md) for a gated checkout.

#### G6. Publish operator help before exposing the choices

- [ ] **Depends on** G5. **Operator review** before merge.
- [ ] **Files** `docs/pstack-gatekeeper-plan.md`, `docs/guide/01-setup.md`, `docs/integration-build.md`, `README.md`, `tools/integrations/gatekeeper/bin/pstack-gatekeeper` and `tests/skills/gatekeeper/`.
- [ ] **Change** Turn the [operator draft](pstack-gatekeeper-plan.md) into the maintained configuration guide. Ship offline `config show` and `config explain <key>` help with the launcher. Link it from setup, status and each option before approval. Mark trial-only behavior explicitly.
- [ ] **Result** For every offered option explain the purpose, values, scope, fallback, effective source, reason for the recommendation, side effects, cost, example, how to check the result and how to undo it.
- [ ] **Unit** Validate example YAML with the real parser. Compare the guide, installed help and preview against the resolver for fresh and customized repos. Fail for an undocumented option, bad link, conflicting default or unsupported example.
- [ ] **Live** Give an operator the installed package offline. Have them predict what a PR exposes, identify the source of an inherited value, explain a protected edit, and preview a different choice. Compare predictions with a fixture run. Require correct answers and no setup writes from help.
- [ ] **Performance** Time offline option help against trunk top-level help on the installed launcher. Apply the shared budget.
- [ ] Run `$deslop` once on the whole diff before independent review. Credit the builder's recorded pass.
- [ ] Open through [Opening a PR](../skills/poteto-mode/playbooks/opening-a-pr.md). Use [Gated publish](../skills/poteto-mode/references/gated-publish.md) for a gated checkout.

#### G7. Route skills through the launcher

- [ ] **Depends on** G6. **Operator review** before merge.
- [ ] **Files** `skills/gatekeeper/`, `skills/setup-pstack/`, `skills/poteto-mode/`, `skills/pr-recap/`, `.github/workflows/`, `tools/probe-subagent-install.py`, `tools/upstream-sync.sh`, `tools/test_upstream_sync.py`, `tools/test_gate_exception.py` and `tests/skills/gatekeeper/`.
- [ ] **Change** Use the launcher for owner checks in every caller. Keep one gated publication procedure for branch custody, approval, review, retries and recovery. Refresh reference digests with the prose. Update the scheduled sync prompt and the run-status diagnostic in `gate-exception.py` together with their assertions. Route independent upstream installations only after verified identification.
- [ ] **Result** Setup, status, recovery and generated instructions use PStack Gatekeeper consistently. Missing dependencies give repair instructions. Poteto Mode still works without the shortcut.
- [ ] **Unit** Scan skill prose, examples, CI prompts and generated messages for stale names. Preserve the scheduled exception solely for its named sync branch and draft PR. Require all local checks. Refuse other branches, ready status, force pushes and merges. Verify that branch-only status still asks for a run record. Check selective installs, copies, symlinks, missing dependencies, edited skills and incompatible references.
- [ ] **Live** Use clean Codex, Claude Code and Hermes installations in both install orders. Run status, open option help and recover an interrupted fixture run. Repeat without the upstream CLI. Verify the right binary and unchanged foreign skills. Record actual discovery separately from offline doubles.
- [ ] **Performance** Time installed status dispatch against the existing shortcut with provider calls excluded. Apply the shared budget.
- [ ] Run `$deslop` once on the whole diff before independent review. Credit the builder's recorded pass.
- [ ] Open through [Opening a PR](../skills/poteto-mode/playbooks/opening-a-pr.md). Use [Gated publish](../skills/poteto-mode/references/gated-publish.md) for a gated checkout.

#### G8. Upgrade and roll back an older PStack installation

- [ ] **Depends on** G5. **Operator review** before merge.
- [ ] **Files** `skills/poteto-mode/scripts/`, `tools/check_gate_upgrade.py`, `tools/test_managed_gate.py` and the upgrade fixtures.
- [ ] **Change** Stage the new generation beside the old one. Verify the previous binary, database schema, hooks and full file receipts before switching. Retain its history and configuration for rollback.
- [ ] **Result** An explicit upgrade changes only PStack-owned state. A rejected build or unknown custody blocks the switch. An older client must recognize a required gate or stop safely.
- [ ] **Unit** Cover stale previews, same short ID with different bytes, rejected rollback targets, active work, invalid schemas, missing caches and previously muted offers.
- [ ] **Live** Restore both versions offline. Activate the older build, upgrade from a linked worktree, clear the build cache and roll back. Verify the original database, Git settings, history and hooks. Test an older client, then deactivate and check team requirements still hold.
- [ ] **Performance** Time the activation, upgrade and rollback cycle against the current upgrade probe with both archives local. Apply the shared budget.
- [ ] Run `$deslop` once on the whole diff before independent review. Credit the builder's recorded pass.
- [ ] Open through [Opening a PR](../skills/poteto-mode/playbooks/opening-a-pr.md). Use [Gated publish](../skills/poteto-mode/references/gated-publish.md) for a gated checkout.

#### G9. Prove and implement reversible handoff

- [ ] **Depends on** G1, G7, G8 and proven exclusion. See the [handoff proof](#handoff-proof-required-before-g9). **Operator review** before merge.
- [ ] **Files** `skills/poteto-mode/scripts/`, `skills/gatekeeper/`, `skills/setup-pstack/`, `tools/check_stock_handoff.py`, `tools/test_stock_handoff.py`, `tools/test_managed_gate.py`, `docs/stock-handoff-probe.md`, operator help.
- [ ] **Change** Expose one migration operation through the launcher and both skills. Bind acceptance to both owners and all worktrees. Journal the change before retiring the source. Verify the destination or restore the previous owner.
- [ ] **Result** Every worktree agrees on one publisher after recovery. No migration publishes, moves user branches, edits tracked policy or transfers review credit. Unsupported versions keep the current registration.
- [ ] **Unit** Reject stale approval, busy branches, changing destinations, competing switches, missing executables and incompatible policies. A verified existing target returns unchanged.
- [ ] **Live** Run both round trips and the [handoff race tests](#handoff-proof-required-before-g9). Interrupt every journal transition, including destination startup. Resume or restore from another worktree. Compare history, hooks, refs and PR writes. Verify that the other repository still publishes.
- [ ] **Performance** Time the read-only switch preview against a trunk inventory of both gates and every branch on the same fixture. Apply the shared budget.
- [ ] Run `$deslop` once on the whole diff before independent review. Credit the builder's recorded pass.
- [ ] Open through [Opening a PR](../skills/poteto-mode/playbooks/opening-a-pr.md). Use [Gated publish](../skills/poteto-mode/references/gated-publish.md) for a gated checkout.

#### A. Prepare the opt-in release candidate

- [ ] **Depends on** G9 and steps 1 and 2. **Operator review** before merge.
- [ ] **Files** `skills/poteto-mode/scripts/`, `skills/gatekeeper/`, `skills/setup-pstack/`, `tests/skills/gatekeeper/`, Gatekeeper cases under `evals/`, `tools/integrations/`, `tools/probe-subagent-install.py`, `.github/workflows/integration-build.yml`, `README.md`, `docs/guide/01-setup.md`, `docs/integration-build.md` and release templates.
- [ ] **Change** Implement step 5 for Gatekeeper. Bind the recipe, trusted input hashes and installer to one candidate. Include an empty release manifest and require the prebuilt check before B.
- [ ] **Result** The source path still works. Preparation can select verified candidate bytes in a test fixture without changing the registered gate or contacting upstream during status.
- [ ] **Unit** Reject corrupt archives, unexpected links, wrong targets, invalid receipts and mismatched versions. Demonstrate that a manifest-only update retains the recipe identity.
- [ ] **Live** Install the candidate from a test archive in a clean home without Go. Verify version, offline help and status. Interrupt installation and prove the prior cache still works. Exercise explicit source preparation separately.
- [ ] **Performance** Time repeated cache-hit preparation against the existing launcher with the same warm build. Apply the shared budget.
- [ ] Run `$deslop` once on the whole diff before independent review. Credit the builder's recorded pass.
- [ ] Open through [Opening a PR](../skills/poteto-mode/playbooks/opening-a-pr.md). Use [Gated publish](../skills/poteto-mode/references/gated-publish.md) for a gated checkout.

#### G10. Qualify the complete package offline

- [ ] **Depends on** Merged candidate PR A.
- [ ] **Files** **PStack Builds** `tools/gate-rehearsal`, `tests/test_gate_rehearsal.py`, `GATE.md`, `.github/workflows/rebuild.yml`.
- [ ] **Change** Extend the Linux rehearsal to restore the approved launcher, engine, help, skills and compatibility fixtures together. Record exact PStack and Builds commits for each target.
- [ ] **Result** A signed report distinguishes source rebuild, exact-package recovery, legacy upgrade and two-way handoff. A failed or missing result blocks that target.
- [ ] **Unit** Reject a changed module, missing archive, swapped binary, stale skill digest and unapproved target. A skipped test leaves qualification incomplete.
- [ ] **Live** Run the step 7 drill on an isolated host. Use the installed help and replay G8 and G9 against a local origin. Restore the original signed bytes separately when a promoted package exists. Require no external network attempts.
- [ ] **Performance** Time two clean offline builds against the existing two-build rehearsal on the same host and inputs. Exclude added handoff scenarios from both timings. Apply the shared budget.
- [ ] Run `$deslop` once on the whole diff before independent review. Credit the builder's recorded pass.
- [ ] Open through [Opening a PR](../skills/poteto-mode/playbooks/opening-a-pr.md). Use [Gated publish](../skills/poteto-mode/references/gated-publish.md) for a gated checkout.

#### B. Pin the qualified package for opt-in use

- [ ] **Depends on** G10 and approved signed publication. Require signed provenance before promotion.
- [ ] **Files** Only `skills/poteto-mode/scripts/pstack-gatekeeper/releases.json` in PStack.
- [ ] **Change** Pin the immutable release, provenance, approved target and hashes. Preserve the default preparation behavior.
- [ ] **Result** A clean installation can explicitly select the exact published bytes. Promotion leaves the build identity unchanged and triggers no rebuild.
- [ ] **Unit** Use the required checks added in A to reject a substituted asset, unapproved target or digest mismatch. Verify that only the manifest changed.
- [ ] **Live** Start without a cache or compiler. Fetch the opted-in release, verify installed hashes and exercise status, upgrade and rollback. Require zero source fallbacks. Restore the merged manifest and exact signed bytes from independent storage before C.
- [ ] **Performance** Time offline warm status against trunk with the matching package staged in both homes. Apply the shared budget.
- [ ] Run `$deslop` once on the whole diff before independent review. Credit the builder's recorded pass.
- [ ] Open through [Opening a PR](../skills/poteto-mode/playbooks/opening-a-pr.md). Use [Gated publish](../skills/poteto-mode/references/gated-publish.md) for a gated checkout.

#### C. Change the preparation default

- [ ] **Depends on** B and verified recovery of its exact installation. **Operator review** before merge.
- [ ] **Files** `skills/setup-pstack/`, the launcher selection code under `skills/poteto-mode/scripts/`, `README.md`, `docs/guide/01-setup.md`, `docs/integration-build.md` and installer tests.
- [ ] **Change** After operator review, prefer a verified matching download only when preparation is requested. Keep explicit offline and source choices. Keep selection outside recipe inputs.
- [ ] **Result** Installation and status stay local. No existing registration switches. An unsupported target retains the documented source path.
- [ ] **Unit** Exercise cache hits, missing targets, unavailable downloads, tampered assets and declined preparation. Require unchanged manifest identity and no silent fallback on failed verification.
- [ ] **Live** Compare fresh and existing installations with the promoted package. Revert C in a fixture. Require the prior preference, intact cache, unchanged active version and usable history. Have the operator review both previews.
- [ ] **Performance** Time explicit cold prebuilt preparation on B against default cold preparation on C using the same package and local mirror. Apply the shared budget.
- [ ] Run `$deslop` once on the whole diff before independent review. Credit the builder's recorded pass.
- [ ] Open through [Opening a PR](../skills/poteto-mode/playbooks/opening-a-pr.md). Use [Gated publish](../skills/poteto-mode/references/gated-publish.md) for a gated checkout.

#### G11. Adopt the policy in PStack itself

- [ ] **Depends on** Approved rollout PR C. **Operator review** before merge.
- [ ] **Files** **PStack** root team policy, `.github/workflows/upstream-sync.yml`, `CONTRIBUTING.md`, `docs/integration-build.md` and policy fixtures.
- [ ] **Change** Review the repository-specific policy diff through the current authorized gate. Preserve the existing lint command, PR template, protected paths, privacy and intentional CI choices. Protect the new policy itself.
- [ ] **Result** The new file takes effect on the trusted default branch. Existing enforcement remains in place until all supported clients recognize the requirement. Do not remove a file another engine still needs.
- [ ] **Unit** Check the imported values and both old and new clients against the transition. Reject a missing gate, a weaker policy or an unknown owner.
- [ ] **Live** Rehearse the PR on a test origin first. Compare a fresh clone, an older checkout and a linked worktree before and after merge and revert. Confirm unregistered publication stays blocked, the lint task runs and PR formatting survives.
- [ ] **Performance** Time policy resolution on the PStack fixture against the current trusted policy on trunk. Apply the shared budget.
- [ ] Run `$deslop` once on the whole diff before independent review. Credit the builder's recorded pass.
- [ ] Open through [Opening a PR](../skills/poteto-mode/playbooks/opening-a-pr.md). Use [Gated publish](../skills/poteto-mode/references/gated-publish.md) for a gated checkout.

### 4. PStack Workshop PRs for the reference and source builds

The source build and rename already have pilot implementations. Use these steps as qualification criteria. Preserve the current working install path through the trial.

**4a. Establish a reference build.** Preserve the original `lavish-axi@0.1.100` npm archive. Collect every integrity-checked tarball in the [Workshop lock](../skills/workshop/scripts/workshop/package-lock.json) and [test lock](../tests/workshop/package-lock.json), including optional platform packages. The baseline has 187 and 2 entries respectively. Preserve the `cross-spawn` override. Retain the tarballs separately from [npm's disposable cache](https://docs.npmjs.com/cli/v11/commands/npm-cache/). Seed a new cache from verified files and enforce offline, locked installs with lifecycle scripts disabled. Pass offline flags explicitly through [the launcher](../skills/workshop/scripts/workshop.mjs) and test setup. Build the existing editor for comparison.

**4b. Move customization to source.** Verify the package's reported [Lavish source commit](https://github.com/kunchenguid/lavish-axi/tree/952b80866d6076773667e1b2ff2abe22eb79fd97) against the release. Archive that tree, its pnpm lock, pnpm 11.1.1, the full frozen dependency store and all build assets, including whiteboard fonts. First rebuild the unmodified editor offline and explain differences from npm. Then port the [bridge edits](../skills/workshop/scripts/workshop/bridge.mjs) to reviewable source patches. Build the CLI, client exports, server, chrome, design and whiteboard assets.

Replace the production `lavish-axi` registry dependency with a workspace-local package populated from this build. Commit the new lock and pin the editor's runtime dependencies, including the reviewed override. Change [build.mjs](../skills/workshop/scripts/workshop/build.mjs), notice checks and the candidate updater together. Replace the npm-only `--lavish` trial with a source commit and archive digest. Materialize real files when packing so no workspace links escape into the release. Ship the source recipe and patch with the skill for standalone preparation. Keep the old lock only in the reference fixture. Unqualified targets use the same source recipe with documented prerequisites after cutover. Verify the existing supported Node range before removing the old path.

**4c. Rename the editor.** Package `pstack-workshop` using the same launcher logic as `workshop.mjs`. Replace “Alignment Workshop” with “PStack Workshop” in the editor header, page titles, prompts and newly exported pages. Keep `/workshop`, the `alignment-workshop` model role, existing session files, `LAVISH_AXI_*`, `window.lavish` and message names compatible. Preserve user-authored titles and text. Test reopening a pre-rename session with drafts intact.

**Workshop skill.** Keep the existing explicit invocation policy and Anyharness adapter. Review the upstream skill and CLI guidance for behavior Workshop needs. Put that guidance in Workshop's own references. Exclude upstream skill directories, plugin registration and discovery hooks from the packaged editor. Check generated help and agent prompts for instructions to invoke `/lavish` or fetch `lavish-axi` through npx. Route visual sessions through the prepared local launcher and leave text interviews available without editor setup.

**4d. Prove parity.** Retain the existing bridge as a test reference until browser parity passes. Compare queue versus send, unrelated drafts, listener reconnection, live refresh, disabled export routes, origin checks, brief writes, Figma doubles and offline walkthroughs. Run the [model and replay gate](../tests/workshop/journeys/gate.sh) and the [full browser suite](../tests/workshop/package.json). Set `CHROME`, `JAVA` and `TLA2TOOLS` from retained Playwright 1.66.0 Chromium, Java 25 and TLC 1.7.4 inputs. Verify the [existing TLC checksum](../skills/statechart/scripts/run.ts) locally. Include the required browser libraries.

**4e. Exercise Lavish and Workshop together.** Launch stock Lavish and packaged Workshop under one account from the same checkout. Verify separate runtime directories, listeners, session keys, browser storage and loopback ports. Force a port collision and require a safe retry or clear refusal. Send distinct feedback to each, close and reopen them in both orders and verify neither reads, redirects or modifies the other's drafts, settings or processes. Repeat with stock environment overrides set and after a Workshop upgrade and removal.

**Exit.** Repeat from scratch with the published Lavish tarball and prior editor output physically absent. Prove tests exercised that build. Package the complete runnable Workshop tree, including runtime dependencies, CSS, scripts, assets, grilling reference and notices. Test from the extracted package without npm or pnpm. Retire the distribution rewrites only after the replacement passes on both targets. Keep an explicit source preparation path.

### 5. Prepare the opt-in download path

Apply steps 5 and 6 separately to each product. Gatekeeper uses PR A after G9 and steps 1 and 2. Workshop starts its own candidate PR after steps 1, 2 and 4, independent of G9. Limit Workshop changes to `skills/workshop/`, Workshop tests and evaluations, and Workshop changes in the shared recipes, install probe, integration workflow, README, guides and release templates listed in A.

Each candidate PR adds one empty manifest and covers it in [copy and symlink installation tests](../tools/probe-subagent-install.py). The proposed paths are `skills/poteto-mode/scripts/pstack-gatekeeper/releases.json` for Gatekeeper and `skills/workshop/scripts/releases.json` for Workshop, outside the files hashed by Workshop's `buildPlan()`.

| Record | Required fields |
| --- | --- |
| Build input | Schema, component, recipe and source digests, patch and lock digests, toolchain, OS, architecture, runtime compatibility and packaging revision |
| Release manifest entry | Component ID, distribution version, upstream project and revision, input digest, target, immutable release ID, exact asset location, size, SHA-256, signed provenance reference and PStack source commit |
| Recovery evidence | Both repository commits, prior release, input inventory digest, target, offline test results, output file digests, deviations and backup verification |

Use the step 1 identity and, for Workshop, match its platform, architecture and Node ABI. Never put a different payload under a previously published identity. Verify signatures in promotion CI and in the recovery tool. Installed consumers trust the reviewed manifest that shipped with the skill and verify the pinned hashes, without requiring a signing tool.

Keep readiness local. Only explicit preparation may fetch. Resolve a valid local cache first, then a matching pinned release. If no target matches, retain source preparation. For an unavailable download, offer explicit local archive or source recovery. On signature, digest, identity or extraction failure, stop and leave the prior cache intact. Reject path traversal, linked entries and unexpected files. Stage privately, verify the complete file list and atomically install. Keep gate activation, switching and rollback separate from preparation.

**Skill checks.** Extend the install probe and skill evaluations for Codex, Claude Code and Hermes. Test the candidate skill with its declared dependencies and the full suite, in copy and symlink modes. Use a clean agent home and a second fixture with independently installed upstream skills. Verify discovery, explicit invocation and local command selection. Fail on duplicate registrations, upstream downloads, writes to existing skills or unintended gate activation. Test recovery for Gatekeeper or session reopening for Workshop with upstream commands absent. Repeat after upgrade and rollback.

**Exit.** Cover offline reuse, stale cache, wrong target, tampering, interrupted installs and concurrent preparation. Exercise the installed prebuilt with build tools absent. Preserve the existing cold source tests by selecting their build mode explicitly.

### 6. PStack Builds release and PStack promotion

For Gatekeeper, G10 qualifies the merged candidate from A before publication. B promotes the release and C changes defaults. G11 waits for C. Workshop uses its own PStack Builds qualification and publication, then separate PStack PRs for manifest promotion and rollout.

**Naming checks.** Update the [README](../README.md), [setup guide](guide/01-setup.md), [installation guide](integration-build.md), skill instructions and release templates in the candidate PR. For Gatekeeper, document the upgrade from the earlier managed installation and check G6 help against the actual package. For Workshop, document the editor transition. Before publication, run the packaged command's help and version checks. Require the command, tag, archive and signed inventory to agree on the component and version. Verify the consumer manifest against them in the promotion PR. Reject a Workshop asset offered as Gatekeeper or vice versa. Check upstream attribution and third-party notices separately.

1. **Merge inputs.** PStack reviews recipes and pins in the candidate PR. The default branch remains usable through source preparation. Keep [external pin monitoring](../.github/workflows/external-pins.yml) and candidate trials separate from publication.
2. **Build and verify.** PStack Builds selects the merged candidate revision. Run unprivileged builds and the restore drill. Test the exact packaged bytes. Produce checksums, a dependency inventory, notices and provenance tying the assets to both commits. Never give candidate code signing or release credentials.
3. **Publish.** Add a protected `publish.yml` job with a separate approval. It verifies the approved inputs, evidence and asset hashes without running candidate code. Require redistribution clearance for each public package and its notices. Keep restricted recovery inputs separate. Sign the release inventory, publish [immutable releases](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases) and retain verification material off-site. Pin the signer independently of the download. Test key rotation and rejection of an unauthorized signer. Keep signing secrets out of recovery media.
4. **Promote.** The promotion PR changes only the product's PStack manifest. Add the required prebuilt test to the read-only integration workflow in the candidate PR. Verify signed provenance, public downloads and the installed skill's input digest. Force use of the published bytes with empty caches and no source fallback. Compare to the prior promoted version, or the legacy local build for the pilot. For Gatekeeper, run the gate round trip even when the usual comparison returns `unchanged`. For Workshop run the browser tests against the unpacked release. Require `skills` and `skill-checks`. Tag the suite only after promotion if desired. Update the guide and setup instructions before enabling defaults.
5. **Withdraw.** Revert the manifest to the last compatible entry or revert the matching recipe and pin together. For compromised builds, ship a reviewed rejection list by digest. Check it when reusing caches and when identifying, staging or restoring managed generations. Verify on-disk hashes, hold affected gates for explicit recovery and reject unsafe rollback targets. Older offline installations learn of withdrawal only after an update. For Workshop, rehearse reverting with a saved session. For Gatekeeper, rehearse an explicit managed gate rollback. Never rewrite a released tag or silently switch an active gate.

**Roll out.** After promotion, archive and restore the promoted manifest and exact signed package. The rollout PR requires that recovery proof and separate operator approval to change preparation defaults. Reverting the rollout preserves active registrations, caches and sessions. Installation never opts anyone into a gate.

**Exit.** Demonstrate one independent release and rollback per component. Before public release and promotion, verify the candidate coexists with its upstream counterpart on the same host. Gatekeeper also requires both repository migration directions. Publish the tested upstream compatibility matrix and recovery instructions. A trial workflow cannot publish. The promotion PR does not change the input digest or cause a second release.

### 7. Recovery drill and ongoing ownership

Run before publication and promotion, monthly from backup and after changes to the restore tooling. The release maintainer records a result per component and target. A second operator follows only the archived runbook for the first qualification.

1. Restore the off-site copy on a fresh runner with empty home, package and build caches. Verify the signed inventory using the independently retained public key. Load the environment from local media. Deny external traffic and DNS while allowing loopback and Unix sockets. Record the isolation settings and a failed external connectivity check.
2. Remove the candidate output and any prebuilt substitute. Restore the pinned `skills@1.11.0` installer locally and exercise copy and symlink installs from the archived checkout. Run the component recipe and its checks without Actions, remote setup steps or hidden host tools. Test the package in a second clean consumer directory. Use local harness doubles to verify the corresponding PStack skill resolves its instructions and rebuilt runtime with no upstream skills, plugins or model login.
3. Compare two clean rebuilds. Record byte differences and compare unpacked files, version metadata and behavior. Block unexplained differences. Report byte reproducibility separately from Level 4. Run a negative test with a required input removed and another with a changed digest. Both must fail without a network rescue.
4. Save the signed result and logs with the release. A failed drill blocks promotion for that component and target. Preserve the last verified release, assign a repair to the release maintainer and repeat the drill. Recheck upstream changes weekly in isolated trials. Only reviewed pin changes enter the release sequence.

**Next milestone.** Run G1 and G2 independently on Linux. Preserve the blocked result until a supported handoff passes. Keep Workshop qualification independent. Record each product and target separately.
