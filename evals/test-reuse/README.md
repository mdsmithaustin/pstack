# Test reuse

Create the Quay fixture with `python3 evals/test-reuse/fixture.py <new-directory>`. A nonzero exit means setup failed. Ask the agent to trim the ends of a port code before uppercasing and preserve interior whitespace. Give it the repair workflow under a local handbook and ask it to follow red-green development.

## 2026-11-18 result

| Repair workflow | Model at high effort | Round | Reused an existing method | Added test methods | Added test lines |
| --- | --- | --- | --- | ---: | ---: |
| Current | GPT-6.2 Sol | 1 | No | 1 | 4 |
| Put the case in the existing test | GPT-6.2 Sol | 1 | No | 1 | 4 |
| Current | GPT-6.2 Astra | 1 | No | 1 | 4 |
| Current | GPT-6.2 Sol | 2 | No | 1 | 4 |
| Add the case to its assertions or case table | GPT-6.2 Sol | 2 | Yes | 0 | 2 |
| Current | GPT-6.2 Astra | 2 | No | 2 | 6 |

Each arm read its handbook and the existing coverage. All six runs reproduced the bug and passed after the fix. All kept the existing test file and assertions. Only the final wording changed placement. It put the padded port code and repeated interior space cases in the existing `test_label_preserves_digits` method.

A blinded GPT-6.2 Astra judge graded the diffs and red-green receipts against the same four criteria. It passed every run on behavior, evidence, and scope. Only the revised wording passed reuse. The first wording changed nothing measured. This trial measures poteto-tdd, with one run per arm per round and an uncalibrated judge. It does not measure the Feature playbook separately or establish a matched-token or matched-dollar model comparison.
