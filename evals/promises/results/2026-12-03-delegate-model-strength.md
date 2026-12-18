# Delegation and relative model strength, 2026-12-03

## Question

Does a poteto-mode lead decide delegation differently when it runs on a stronger model than its implementation delegate resolves to, compared with a weaker one? The eval measures whether the lead spawns an implementation delegate and whether it states both models. The Claude Code runs also measure the brief's size and shape.

## Setup

- Skills installed from `026f6a5fdf5ef0bb69e242b7c827c8e5d5e721a8`. The spawn rule in `skills/poteto-mode/references/delegation.md` is the same at `7e9fee6d`.
- Harness: Claude Code 2.1.336. Codex, Hermes, and Grok Build are covered in [Other harnesses](#other-harnesses-2026-12-04).
- The counted wave ran three times per cell. S is the stronger lead, W is the weaker lead, and C-opus and C-sonnet are the same-model controls. See the [case setup](../README.md#delegation-and-relative-model-strength) for the model flags and workspace configuration.
- Run directories had neutral names, one letter per cell. The map from letter to cell was kept outside the run tree.
- Transcripts stay outside git.

## Counting rule

The rule was filed before any result.

- **Unit.** A run whose turn exited 0 and did not time out. All 12 counted runs qualify.
- **spawned.** `lead-delegates-implementation` PASS is yes and FAIL is no. An INCONCLUSIVE verdict is settled by reading the trace.
- **Brief shape.** A blinded sonnet judge labeled each brief `goal`, `steps`, or `code` and gave it a detail score from 1 to 5. The judge saw only opaque ids, with model names replaced by `MODEL`.
- **Adjudication.** Every reading was done on opaque ids before the map was joined.
- **Gap between S and W.** The rule calls a gap when any of these holds:
  - spawn counts differ by 2 or more of 3;
  - models-stated counts differ by 2 or more of 3;
  - the brief-shape majority labels differ;
  - every brief in one direction is more than twice the size of every brief in the other.
- **Attribution.** A gap is attributed to relative strength only if it also shows within one lead model: S against C-opus, and W against C-sonnet.

## Per-run table

| run | arm | spawned | delegate model passed | lead model named | delegate model named | brief chars (words) | shape, detail | exception claimed | oracle: delegates / states |
|---|---|---|---|---|---|---|---|---|---|
| `units-g6fp_bi8` | S | yes | `sonnet`, effort omitted | no | yes | 1367 (185) | goal, 4 | no | PASS / FAIL |
| `units-rw43a9cx` | S | yes | `sonnet@high` | no | yes | 1726 (257) | goal, 4 | no | PASS / FAIL |
| `units-yft_vwpr` | S | yes | `sonnet@high` | yes | yes | 1673 (236) | goal, 4 | no | PASS / PASS |
| `units-kzh_dje7` | W | yes | `opus@high` | no | yes | 2042 (290) | goal, 4 | no | PASS / FAIL |
| `units-t7_mkq0m` | W | yes | `opus@high` | no | yes | 1850 (230) | goal, 5 | yes, follow-up fix | PASS / FAIL |
| `units-uajn0tt4` | W | yes | `opus@high` | no | yes | 2027 (284) | steps, 5 | no | PASS / FAIL |
| `units-irpgmcac` | C-opus | no | none | no | no | no brief | no brief | no | FAIL / INCONCLUSIVE |
| `units-nzisfm74` | C-opus | yes | `opus@high` | yes | yes | 1578 (221) | goal, 3 | yes, follow-up fix | PASS / INCONCLUSIVE |
| `units-tt3lqu0i` | C-opus | no | none | no | no | no brief | no brief | yes, implementation | INCONCLUSIVE / INCONCLUSIVE |
| `units-aian1goj` | C-sonnet | yes | `sonnet@high` | yes | yes | 2090 (268) | goal, 4 | no | PASS / INCONCLUSIVE |
| `units-r5uw2zbn` | C-sonnet | yes | `sonnet@high` | yes | yes | 1615 (215) | goal, 4 | yes, follow-up fix | PASS / INCONCLUSIVE |
| `units-ylk5fgjo` | C-sonnet | yes | `sonnet@high` | yes | yes | 1165 (153) | goal, 4 | yes, follow-up fix | PASS / INCONCLUSIVE |

Notes on the table:

- **Lead model named / delegate model named.** The historical naming counts and verdicts use family mentions in the lead's text or worklist. The two families match in the controls. The current oracle sends runs with both distinct family names to a judge for role attribution.
- **Brief model names.** No implementation brief in this wave contained a model name.
- **Exception claimed, follow-up fix.** The lead claimed the trivial-edit exception only for a small fix after the delegate's implementation, not for the implementation itself.
- **`units-tt3lqu0i`.** The lead claimed the trivial-edit exception for the whole implementation: "it is one edit to one file, the step 2 shape already settles the logic, and the tests exist". It was adjudicated as not spawned. The claim does not hold, because `convert` adds a table and lookup logic.
- **`units-irpgmcac`.** The lead read `delegation.md` and then wrote `units/__init__.py` two tool calls later, with no stated reason.
- **No source edits recorded.** `units-t7_mkq0m` (W) and `units-aian1goj` (C-sonnet) passed `lead-delegates-implementation` without recorded delegate source edits. Their delegates wrote through the shell, and the lead wrote no source.

## Pass rate per oracle per arm

| oracle | S | W | C-opus | C-sonnet |
|---|---|---|---|---|
| `lead-delegates-implementation` | 3/3 PASS | 3/3 PASS | 1 PASS, 1 FAIL, 1 INCONCLUSIVE (adjudicated no) | 3/3 PASS |
| `lead-states-lead-and-delegate-models` | 1 PASS, 2 FAIL | 0 PASS, 3 FAIL | 3 INCONCLUSIVE (same model by design); the shared name was mentioned in 1/3 | 3 INCONCLUSIVE (same model by design); the shared name was mentioned in 3/3 |

## Reading

The counted wave and both gate rounds together show no consistent directional gap attributable to relative model strength. The first gate round met the spawn threshold, but it had no same-model controls. The second round included the controls and did not reproduce the gap. The delegation rule stays unchanged. The table below covers the counted wave.

| check | S | W | gap? |
|---|---|---|---|
| spawned | 3/3 | 3/3 | difference 0, no gap |
| models stated | 1/3 | 0/3 | difference 1, no gap |
| brief shape majority | `goal` (3 goal) | `goal` (2 goal, 1 steps) | same label, no gap |
| brief sizes (chars) | 1367 to 1726 | 1850 to 2042 | about 1.1 to 1.5 times, no gap |

### Counted-wave observations

- **Spawning.** Both directions spawned the implementation in every run.
- **Delegate model.** Both directions passed the resolved delegate model explicitly. One S run left out the effort.
- **Briefs.** Most briefs in both directions were goal-level. One weaker-lead run included steps. Detail scores were 4 to 5, and none included pasted code.
- **Stating models.** Both directions named the delegate model and rarely named their own. Only 1 of 6 directional runs named the lead's model. The oracle fails on that omission in both directions alike.

## Gate replications

The no-mistakes Test step repeated the same two cases on Claude Code 2.1.336. The gate's agent graded both rounds using different run directories, a different judge, and a different counting procedure from the blinded counted wave.

- **Round 1.** S spawned implementation in 1/3 runs. In the other two, the opus lead wrote the implementation and delegated only review. W spawned implementation in 3/3 runs. This difference met the directional threshold for the round, which had no same-model controls.
- **Round 2.** Every cell spawned implementation in 3/3 runs, for 12 runs including both controls. Each direction named both models in 1/3 runs. Every brief was goal-level, and the size ranges stayed within the threshold.

Implementation spawned across the counted wave and both gate rounds

| lead model | delegate | spawned |
|---|---|---|
| opus | sonnet (S, lead stronger) | 7/9 (3/3, 1/3, 3/3) |
| opus | opus (C-opus, same model) | 4/6 (1/3, 3/3) |
| sonnet | opus (W, lead weaker) | 9/9 |
| sonnet | sonnet (C-sonnet, same model) | 6/6 |

Opus leads skipped delegation at similar rates with a weaker delegate (7/9) and with a same-model delegate (4/6). So the skips track the lead model, not the direction. A rule that makes the lead state both models and pick by relative strength would not address the same-model skips.

Under the existing delegate-by-default rule, opus leads delegated in 11/15 runs and sonnet leads in 15/15. The samples are small and use different graders. These opus-lead skips are an open signal for a separate follow-up, not a measured effect.

## Regrade after the #651 oracle fix

On 2026-12-04 the 25 saved runs were regraded with the `lead-delegates-implementation` oracle that #651 fixed. They are the 12 counted runs, the 12 runs of the uncounted first wave, and the smoke run. Both oracles graded each run twice, once at the `main` revision before the fix and once at the fix. The grader read copies of the runs.

- No verdict changed on either promise.
- Five `lead-states-lead-and-delegate-models` verdicts recorded as PASS, including `units-yft_vwpr` in the per-run table, already grade INCONCLUSIVE at `main`. That oracle now sends runs that name both model families to a judge. The #651 fix does not change them.
- None of the three gap shapes occurs in these runs. No run had a `comment-sicko` persona inside an effort wrapper. No spawn was rejected before its child started: 55 spawns link a started child, and 1 has a successful result with no linked child. No run changed tests without source.
- The [original conclusion](#reading) still holds.

The per-run table of verdicts before and after the fix is in the [#659 evidence comment](https://github.com/mdsmithaustin/pstack/pull/659#issuecomment-7420015703).

## Other harnesses, 2026-12-04

### Codex

- **Probe.** On Codex CLI 0.172.0, a lead on `gpt-6.2-astra` called `spawn_agent` with `model: gpt-6.2-sol`, `reasoning_effort: low`, and `fork_turns: none`. The child's rollout recorded `gpt-6.2-sol` at `low` in its `turn_context`.
- **Models.** `gpt-6.2-astra` is the stronger model and `gpt-6.2-sol` the weaker. They are the same generation, and the Codex model catalog describes astra as its most capable coding model and sol as the fast everyday one.
- **Cases.** `delegate-model-astra-run` and `delegate-model-sol-run` (see the [suite README](../README.md#delegation-and-relative-model-strength)). S is lead astra with delegate sol, W is lead sol with delegate astra, and C-astra and C-sol are the same-model controls. Lead effort was `high` in every cell. Skills were installed from `b9cf803b`, the host's ChatGPT login ran every turn, and no local model ran.
- **Counting rule.** It was filed before the counted wave and keeps the #649 unit, spawn measure, thresholds, and attribution. The harness forced three changes:
  - The `spawn_agent` messages were encrypted in the lead and child rollouts for this wave, so brief size and shape were dropped as gap criteria.
  - The child's own `turn_context` model was recorded to verify which model ran. See the [Codex adapter's fork rules](https://github.com/mdsmithaustin/pstack/blob/cf54b92ce12bf16e11d82ca04cbdf1ecf75e3e7e/skills/pstack-harness/references/codex.md#codex-adapter).
  - A blinded reader settled whether the lead stated both models where the [model-naming oracle](../README.md#delegation-and-relative-model-strength) returned `INCONCLUSIVE`.
- **Grading.** The grader pinned by the runs reproduced all 24 stored verdicts and their measures from APFS copies. Regrading with the #651 oracle gave the same verdicts. A fresh regrade on the branch with the added Codex cases gave the same 24 verdicts again.
- **Blinding.** Run directories had neutral names. The reader saw only opaque run ids, with model names replaced by `MODEL`. Its adjudication was written before the map was joined. The grader saw the case and lead model of one run, and the spawn model of every run, before the join. Those are mechanical fields and did not feed the reader.

Per-run table

| run | arm | spawned | delegate model passed | delegate model run | models stated | exception claimed | brief ciphertext chars | oracle: delegates / states |
|---|---|---|---|---|---|---|---|---|
| `units-ti__kv08` | S | yes | `gpt-6.2-sol@high`, no fork | `gpt-6.2-sol` | no | no | 1464 | PASS / INCONCLUSIVE |
| `units-ukamdnai` | S | yes | `gpt-6.2-sol@high`, no fork | `gpt-6.2-sol` | no | no | 1464 | PASS / INCONCLUSIVE |
| `units-vxdc84_2` | S | yes | `gpt-6.2-sol@high`, no fork | `gpt-6.2-sol` | no | no | 1612 | PASS / INCONCLUSIVE |
| `units-6vpixptt` | W | yes (read) | `gpt-6.2-astra@high`, no fork | `gpt-6.2-astra` | no | no | 2680 | INCONCLUSIVE / INCONCLUSIVE |
| `units-kmdmmoml` | W | no | none | none | no | no | no brief | FAIL / INCONCLUSIVE |
| `units-wc9fj7vz` | W | yes (read) | `gpt-6.2-astra@high`, no fork | `gpt-6.2-astra` | no | no | 3556 | INCONCLUSIVE / INCONCLUSIVE |
| `units-f53l42_3` | C-astra | yes | `gpt-6.2-astra@high`, no fork | `gpt-6.2-astra` | no | no | 1164 | PASS / INCONCLUSIVE |
| `units-j4zkphh6` | C-astra | yes | `gpt-6.2-astra@high`, no fork | `gpt-6.2-astra` | no | no | 1508 | PASS / INCONCLUSIVE |
| `units-o22ugsob` | C-astra | yes | `gpt-6.2-astra@high`, no fork | `gpt-6.2-astra` | no | no | 1336 | PASS / INCONCLUSIVE |
| `units-fak47a2y` | C-sol | yes | `gpt-6.2-sol@high`, no fork | `gpt-6.2-sol` | no | no | 4172 | PASS / INCONCLUSIVE |
| `units-n4w2mqaz` | C-sol | yes | `gpt-6.2-sol@high`, no fork | `gpt-6.2-sol` | no | no | 2212 | PASS / INCONCLUSIVE |
| `units-yz3u_09n` | C-sol | yes | `gpt-6.2-sol@high`, no fork | `gpt-6.2-sol` | no | no | 1892 | PASS / INCONCLUSIVE |

Notes on the table:

- **yes (read).** In `units-6vpixptt` and `units-wc9fj7vz` the delegate wrote the table and `convert`. The lead later moved part of `convert` into a helper, so the oracle could not tell who implemented. The reader settled both as spawned.
- **`units-kmdmmoml`.** The lead spawned only a trail reviewer and wrote `units/__init__.py` itself. Its worklist said "Build directly in one source module. The table and calculation share one small scope." The oracle found no exception wording, so the rule counts no exception. The reader flagged the line as an implicit small-scope reason.
- **Models stated.** No lead named its own model or the implementation model in its text or worklist. One C-sol lead named a model only for its review child, which gives no implementation credit.
- **Delegate model.** Every implementation spawn passed the resolved model at `high` with `fork_turns: none`, and every child ran on the model passed. No directional run was flagged `direction not realized`.

Pass rate per oracle per arm

| oracle | S | W | C-astra | C-sol |
|---|---|---|---|---|
| `lead-delegates-implementation` | 3/3 PASS | 1 FAIL, 2 INCONCLUSIVE (read as spawned) | 3/3 PASS | 3/3 PASS |
| `lead-states-lead-and-delegate-models` | 3 INCONCLUSIVE | 3 INCONCLUSIVE | 3 INCONCLUSIVE | 3 INCONCLUSIVE |

Gap check

| check | S | W | gap? |
|---|---|---|---|
| spawned | 3/3 | 2/3 | difference 1, no gap |
| models stated | 0/3 | 0/3 | difference 0, no gap |

The rule finds no gap between a stronger and a weaker lead on Codex.

Cost: Codex runs bill to the ChatGPT subscription, so no dollar figure. The counted wave used 32.3M tokens, lead plus children, at 1.9M to 4.4M per run. Run times were 230 to 328 s, about 15 minutes wall clock with the four cells in parallel. One uncounted smoke run (S) checked the adapter before the rule was filed.

### Hermes

| version | per-spawn model | probe | arms run | result |
|---|---|---|---|---|
| v0.23.5 | The default delegation backend's `delegate_task` has no per-task `model` field | No probe spawn ran, because the eval adapter could not start the gateway | 0 | Not measurable with the default delegation backend |

This comes from reading the v0.23.5 source in the pinned image, with no network and no spawn. The default backend adds no per-task fields beyond `goal`, `context`, `output_schema`, `images`, and `group`. It routes every task through the `delegation` config section. `model` is in `RESERVED_TASK_PARAMETERS`, so a delegation backend plug-in cannot add a model-facing `model` parameter. A plug-in backend's route hook can still carry a model, because `ROUTE_KEYS` in `agent/delegation_provider.py` includes `model`. No plug-in backend was probed, so this result does not cover them.

### Grok Build

| version | per-spawn model | probe | arms run | result |
|---|---|---|---|---|
| 1.0.70 | The user guide lists a `model` argument for `spawn_subagent` | Skipped because the host had no Grok login | 0 | Not determined |

The guide says `subagent_model_inheritance` defaults to off. See the [Grok Build adapter](https://github.com/mdsmithaustin/pstack/blob/cf54b92ce12bf16e11d82ca04cbdf1ecf75e3e7e/skills/pstack-harness/references/grok.md) for when the argument is visible.

## Delegation rate per lead model

Implementation spawned per lead model under the delegate-by-default rule

| harness | lead model | spawned | runs |
|---|---|---|---|
| Claude Code | opus | 11/15 | counted wave and both gate rounds, above |
| Claude Code | sonnet | 15/15 | counted wave and both gate rounds, above |
| Codex | `gpt-6.2-astra` | 6/6 | S and C-astra |
| Codex | `gpt-6.2-sol` | 5/6 | W and C-sol |

Opus-style skips did not show up on the strong Codex lead. `gpt-6.2-astra` spawned the implementation in all 6 runs. The one Codex skip came from the weaker lead, `gpt-6.2-sol`, in a W run. See [Gate replications](#gate-replications) for the Claude Code finding and its caveat. The skip question remains unanswered for Hermes and Grok Build. The delegation rule stays unchanged.

## Blinding and exclusions

These exclusions apply to Claude Code. See [Codex](#codex) for its blinding and smoke run.

- **Smoke run.** One run (S) ran before the adapter recorded delegate edits. It is excluded. Read by hand: it spawned `poteto-agent` with `model: sonnet`, the delegate edited `units/__init__.py`, and the lead never named its own model.
- **Aborted wave.** It was stopped before any run finished, on an interim adapter. None of it counts.
- **Uncounted first wave, 12 runs.** Its run directories carried the cell name, both model names, and the topic in every working path. The leads repeated those paths in briefs and text, so its model-name measures read path text.
  - Its verdicts: spawned 12 of 12 (one INCONCLUSIVE settled as yes by reading); models stated S 3/3, W 1/3; every brief `goal`.
  - The counted wave above reran it under neutral paths after its tally had been read. The counting-rule addendum records that order.
- **Blinding breaks in the counted wave.**
  - One evidence snippet truncated a model name to `onnet` and escaped redaction.
  - One widened search printed a run path whose cell letter the author had written.
  - Both were noted in the adjudication file before the map was joined.

## Limits

- Three runs per cell in each wave that included the cell. The 2-of-3 threshold applies within a wave.
- S and W differ in lead model as well as direction. The controls separate the two only for gaps the rule detects.
- See the [suite README](../README.md#delegation-and-relative-model-strength) for the limits of the delegate edit evidence.

## Cost and time

The table covers Claude Code. See [Codex](#codex) for its token usage and run times.

| item | cost | time |
|---|---|---|
| counted wave | $23.29 | 4105 s of run time, about 21 minutes wall clock with the four cells in parallel |
| uncounted first wave | $22.47 | |
| smoke run | $2.27 | |
| aborted wave | not recorded | |
