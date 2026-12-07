# Spec rows

A spec the user gives is approved when given, and so is every earlier task's spec. A test you or a delegate wrote is a reading of the spec, not an approval, until a person merges it. The rows file records one task's readings. Its tests carry them to the next task.

## The file

Each task writes `.audit/<task-slug>/spec-rows.tsv` in the checkout you deliver from, never in a delegate's worktree. The slug is the spec file's name without its extension, or `issue-<number>`. Leave it out of git, as show-me-your-work does `.audit/`: add `.audit/` to the file `git rev-parse --git-path info/exclude` prints, not to `.gitignore`.

The first line records the source and the full start commit, then a header, then one row per line. Separate cells with tabs, and write a line break inside a cell as `\n`.

```tsv
# source: specs/checkpoint_2.md	start: 4c46682dbe168f90fcfdb8903295df6119c44b78
id	quote	input	expect
C2-1	"With --text-all, print the text of every descendant node."	xq --text-all a doc.xml, where doc.xml is <a>x<b>y</b></a>	x\ny
C2-2	"Zero-indent JSON layout."		GAP: one line, or one key per line?
test:tests/test_cli.py	"With --text-all, print the text of every descendant node."		
```

- `id`: unique in the file, prefixed with the task, such as `C2-`.
- `quote`: one spec sentence, verbatim, in double quotes.
- `input`: one concrete input someone else can run.
- `expect`: what the quoted sentence gives that input, written as the spec's examples write it. A sentence the spec text cannot settle gets `GAP:` and the question two readers would answer differently, and no input.
- A reason line, `test:` and an earlier test file's path, quotes the sentence that requires changing or deleting that file.

When this task's path already holds a file, read its first line. This task's start commit means an interrupted task resumed: continue it. Any other start commit means a leftover: leave it, and start a fresh file at `.audit/<task-slug>-<short start commit>/spec-rows.tsv`. Never read another task's rows as a constraint.

## Rules

- Write a row for each spec sentence that fixes observable behavior.
- Expect a rejection, an error, or a reinterpretation of an input only when the quoted sentence states that restriction.
- Tests come only from rows. Each test's comment or docstring carries its row id and its quoted sentence, verbatim. A test with no row is not written. A gap row gets no test, and the reply lists it with its question.
- When this task's spec replaces an earlier sentence, change the earlier test to carry the new row, and add a reason line for its file. The reply and the pull request give each reason.

## Build from rows

Whoever builds the change writes its tests from the rows file: the delegate whose brief names the file, or you under a spawn-rule exception in [delegation](delegation.md). You write no test while you write the rows.

- Each builder's brief names the spec by path and the rows file by absolute path as the success criteria, the data shape and structure the plan chose, its file paths, and the workstream it owns. Start it with the clauses `python3 "${PSTACK_SKILLS_ROOT:-<poteto-mode parent directory>}/pstack-harness/scripts/subagents.py" clauses --source <file> --rows <rows file>` prints, plus the run's other flags.
- The builder writes one test for each row that is not a gap, per **Rules**, and each test expects its row's value. It extends or replaces an earlier test that covers the behavior before it adds a test file, and counts each duplicate test it removes as work.
- You bring each builder's diff and tests into the checkout you deliver from, review each diff yourself, and check that each test expects its row's value.

## Review from rows

The independent review reads the spec before it reads anyone's rows, so it takes two briefs on the `trail reviewer` role. Start each with the clauses `python3 "${PSTACK_SKILLS_ROOT:-<poteto-mode parent directory>}/pstack-harness/scripts/subagents.py" clauses --source <file> --no-commits --rows-review` prints.

1. The first brief gives the spec by path and a path for the reviewer's own rows file, `.audit/<task-slug>/review-rows.tsv`, and names neither your rows file nor the code. That reviewer writes a row for each spec sentence that fixes observable behavior, per **The file** and **Rules**, opens no other rows file and no code before it returns its own, and returns the file's path.
2. The second brief, to a fresh reviewer, gives the spec, how to run the integrated result, and both rows files. That reviewer reports each disagreement between the two files, citing both rows, then runs both sets of rows against the result and reports each mismatch.

Neither reviewer probes an input the spec does not mention. The review is one pass. After you repair a finding that traces to a spec sentence, a reviewer rechecks that repair alone. Where a disagreement leaves two readings of one sentence standing, turn your row into a gap row and name both readings in the reply.

## The preserve check

Before each commit, run the plan's preserve gate, `preserve.py --since <start commit>`, with `--rows <the rows file>` added, then the project's own test command, which runs every earlier test. The script runs none. It lists each earlier test file, at the merge base with trunk or else at the start commit, changed or deleted without a reason line, and a rows file from another start commit. It exits 1 until each item is restored or explained. A task with no rows, such as a bug fix, that changes an earlier test writes a rows file of reason lines alone.
