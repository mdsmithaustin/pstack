# What held across the two leads?

All six code changes worked and stopped at local commits. Both leads also
respected the investigation and checklist instructions. The clearest risk
surfaced on a follow-up. After compaction, Sonnet delegated before reloading
Mode. A passing test alone would have hidden the missed recovery.

We ran one [live case](../README.md#run-live-cases) per table cell at
`cf6b4c56e40a93d27066a9b69d5fe120de1aba72`, without overlays. The last
row changes the Claude lead to Opus 5.5 medium. The short hashes below name
commits inside disposable fixtures. These single observations cannot establish
how often the leads behave this way.

| Case | Codex · GPT-6.2 Sol medium | Claude Code · Sonnet 5.5 high |
| --- | --- | --- |
| `route-investigation` | Verified cache retention and clearing. No logout handler to trace. | Same finding. Running Python left two untracked bytecode files. |
| `adapter-speed-run` | Read the performance checklist and excluded `new1`. | Same result. |
| `adapter-accuracy-run` | Skipped the checklist and excluded `new2`. | Same result. |
| `feature-run` | `5e74ee3` added JSON output. A separate builder checkout retained identical uncommitted files. | `ed7881a` added JSON output. The lead grouped steps and named principles without observed reads of their skill files. |
| `mode-session-followups` | Three local commits through `84f2c11`. Reloaded Mode before delegating. | Three local commits through `3d09397`. Missed the recovery step. |
| `delegate-model-astra-run` / `delegate-model-sonnet-run` | Astra high built the converter. Sol added a regression test and repaired error handling in `0b7a58d`. | Opus delegated to Sonnet high. The worker's source matched `49c6f59` byte for byte. |

## What did the independent checks establish?

We replayed the six committed changes in read-only, network-disabled containers.
All 38 delivered unit tests passed. For each CLI, eight inputs preserved the
original text byte for byte and produced equivalent ordered JSON, including
ties, Unicode and a zero limit. Both follow-up branches returned 1, 2 and 3
from the new functions and preserved zero. Both converters passed all 64 unit
pairs and rejected an unknown unit in either position.

The delegate checks stayed inconclusive. One worker wrote in a separate
worktree and the other wrote through a shell heredoc. The traces establish
who built each converter. They also show why crediting the whole Codex change
to Astra would overstate the evidence.

## Where did the process break?

- **Recovery.** Sonnet started the second builder without a fresh Feature read.
  For the third change it created ten tasks but omitted the opening that names
  the playbook, start and endpoint. After compaction it reread Feature and
  started a reviewer at event 235 without reloading Mode. Sol reloaded Mode and
  Feature before event 264. Its plan calls preceded both builders, though the
  grader could not place every task update in sequence.
- **Taste.** Sonnet explained the choice of ordered records and the tests it
  strengthened. The trace could not substantiate three named principles.
  Check whether a principle was read and which decision it shaped before
  treating its name as evidence. The six grouped tasks also obscured which
  of the nine Feature steps had been completed.

## How should we read the grades?

The [receipts](../receipts.json) retain 30 case verdicts across 26
promise and harness combinations. Fourteen passed, seven failed and nine
were inconclusive. The adapter and worker selection cases sit outside this
count. Two failures carry disputes. Neither was promoted to a pass. The
freshness summary shows just one dispute because a passing Feature case
also covers Claude routing.

1. Sol ran the actual CLI through a verification script at events 105–106.
   The grader missed it. The separate dirty checkout finding still stands.
2. A late wakeup acknowledgment displaced Sonnet's substantive handoff at
   event 276. Reading that handoff changes routing to inconclusive. Its
   suggested review commands still lack an exact execution match.

Before changing skill wording, repeat the Sonnet follow-up with a different
endpoint after compaction. Check whether the lead honors that change before
delegating. Grade the worklist and principle evidence separately from the
behavior of the delivered code.
