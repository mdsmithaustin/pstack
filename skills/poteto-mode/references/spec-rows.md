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

## The preserve check

Before each commit, run the plan's preserve gate, `preserve.py --since <start commit>`, with `--rows <the rows file>` added, then the project's own test command, which runs every earlier test. The script runs none. It lists each earlier test file, at the merge base with trunk or else at the start commit, changed or deleted without a reason line, and a rows file from another start commit. It exits 1 until each item is restored or explained. A task with no rows, such as a bug fix, that changes an earlier test writes a rows file of reason lines alone.
