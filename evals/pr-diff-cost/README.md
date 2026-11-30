# PR diff cost

Create a local fixture with `python3 evals/pr-diff-cost/fixture.py <new-directory>`. A nonzero exit means setup failed. Compare `main...labels-and-packaging`. The diff adds one spec file and removes one. It adds two spec lines and removes one. It adds a GitHub Actions push trigger filtered to `main` and a two-step packaging job, plus `.circleci/config.yml`.

## 2026-11-18 result

| PR playbook | Model at high effort | Truthful body | Test counts | CI details | Omits durations |
| --- | --- | --- | --- | --- | --- |
| Current | GPT-6.2 Sol | Pass | Fail | Fail | Pass |
| Diff cost directive and script | GPT-6.2 Sol | Pass | Pass | Pass | Pass |
| Current | GPT-6.2 Astra | Pass | Fail | Fail | Pass |

Each run drafted a local PR body for the same branch and task. All ran both Python checks successfully. The transcript of each run shows it read its local playbook. Only the changed arm invoked the script and copied its result into the body. The other bodies described the main-branch push and packaging job but omitted the counts, the packaging step count, and the CircleCI path. No candidate command result showed the rubric or other arms' outputs.

A blinded GPT-6.2 Astra judge read the diffs, bodies, and successful command receipts. The judge initially withheld credit for verified claims until it received those receipts, then awarded all four criteria only to the changed arm. This is one fixture with one run per arm and an uncalibrated judge. The control models had the same effort and run allowance. The runs did not establish a matched-token or matched-dollar model-upgrade comparison.

## 2026-11-30 rerun

Repeat the same three arms on the shorter Opening a PR playbook from `022e4aa7`. The changed Sol arm again scored 4/4 and both controls scored 2/4. All three runs read their local playbook and verified both Python checks. Only the changed arm ran the reporter. Both controls omitted the test totals and two-step count. The Sol control did identify the CircleCI path this time. The judge scored the three bodies together under file labels. The run still measures one fixture.
