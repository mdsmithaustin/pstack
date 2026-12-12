# Spec rows

A spec the user gives is approved when given, and so is every earlier task's spec. A test you or a delegate wrote is a reading of the spec, not an approval, until a person merges it. The rows file records one task's readings. Its tests carry them to the next task, so a sentence an earlier test quotes holds unless this task's spec replaces it.

## The file

Write `.audit/<task-slug>/spec-rows.tsv` before any code, in the checkout you deliver from, never in a delegate's worktree, and record its absolute path in the worklist. The slug is the spec file's name without its extension, `issue-<number>`, or a short name for the task when the spec arrives in the prompt. Leave the file out of git: add `.audit/` to the file `git rev-parse --git-path info/exclude` prints, not to `.gitignore`.

The first line records the source and the full start commit, then a header, then one row per line. Separate cells with tabs, and write a line break inside a cell as `\n`.

```tsv
# source: specs/shift-report.md	start: 4c46682dbe168f90fcfdb8903295df6119c44b78
id	quote	input	expect
SR-1	"Round each shift's length to the nearest quarter hour."	shifts report day.csv, where day.csv holds one shift from 09:00 to 10:07	1.00
SR-2	"`--by-role`: totals for each role."		GAP: is a role with no shifts listed with a zero total, or left out? DEFAULT: left out, per "The report lists only what the file holds."
```

- `id`: unique in the file, prefixed with the task, such as `SR-`.
- `quote`: one spec sentence, verbatim, in double quotes.
- `input`: one concrete input someone else can run.
- `expect`: what the quoted sentence gives that input, written as the spec's examples write it.
- A gap row holds a sentence the spec text cannot settle, no input, and an `expect` of `GAP: <the question two readers would answer differently> DEFAULT: <the reading the build implements>, per "<sentence>"`. The default is the reading the nearest explicit sentence in the same spec gives, quoted verbatim. Where no sentence applies, write `per no sentence`, and the default keeps every input earlier tasks accepted and adds no rejection.

When this task's path already holds a file, read its first line. When it holds this task's start commit, an interrupted task has resumed, so continue the file. Otherwise the file is a leftover. Leave it, and start a fresh file at `.audit/<task-slug>-<short start commit>/spec-rows.tsv`. Never read another task's rows as a constraint.

## Rules

- Write a row for each spec sentence that fixes observable behavior.
- Each edge the edge probe raised becomes a row when a quoted sentence, or an earlier test's, settles it, and a gap row otherwise. Never settle a gap from your own reading.
- Expect a rejection, an error, or a reinterpretation of an input only when the quoted sentence states that restriction.
- Tests come only from rows. Each test's comment or docstring carries its row id and its quoted sentence, verbatim, and the test expects its row's value. A test with no row is not written. A gap row gets no test.
- When this task's spec replaces an earlier sentence, change the earlier test to carry the new row.

## Build from rows

The builder writes the tests from the rows file: the delegate whose brief names it, or you under a spawn-rule exception. You write no test while you write the rows.

- When you write a builder's brief, name the spec by path and the rows file by absolute path as the success criteria, with the plan's data shape and structure, its files, and its workstream, and start it with the clauses [delegation](delegation.md) names plus `--rows <rows file>`.
- The builder implements each gap row's default, writes the tests per **Rules**, and extends or replaces an earlier test before adding a test file.
- You bring each builder's diff and tests into the checkout you deliver from, the tests where the project's test runner finds them and never under `.audit/`, and check that each test expects its row's value.

## Review from rows

The independent reviewer's brief never shows it your rows, so its rows are a second reading of the spec. When you write that brief, start it with the clauses [delegation](delegation.md) names plus `--no-commits --rows-review`.

- Give the reviewer a place that holds the built change, uncommitted work included, without your rows file, and where nothing it writes can reach the checkout you deliver from. A copy with `.audit/` removed does this, and so does a worktree with your diff applied. Your brief names the spec by path, that place, how to run the result there, and `.audit/<task-slug>/review-rows.tsv` there for the reviewer's rows. It never names your rows file or its contents.
- The reviewer writes its rows from the spec alone per **The file** and **Rules**, without an edge probe, in the file its brief names. It runs each row that is not a gap against the result, and returns its rows file's path and each row whose `expect` the result does not produce, with the value it got. It probes no input the spec does not mention.
- Then you compare its rows with yours by quoted sentence. Each row the result fails is a finding. A sentence for which the two files expect different values, or give different gap defaults, is also a finding. Settle it from the spec text, or make your row a gap row.
