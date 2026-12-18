# Spec rows

Use the user's requirements and accepted revisions. A draft cannot replace either. A test you or a delegate wrote is a reading of the spec, not an approval, until a person merges it. The rows file records one task's readings. Its tests carry them to the next task, so a sentence an earlier test quotes holds unless this task's spec replaces it.

## The file

Write `.audit/<task-slug>/spec-rows.tsv` before any code, in the checkout you deliver from, never in a delegate's worktree, and record its absolute path in the worklist. The slug is the spec file's name without its extension, `issue-<number>`, or a short name for the task when the spec arrives in the prompt.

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
- For each non-gap row, write a test that expects the row's value. Put the row id and verbatim quote in the test's comment or docstring.
- You may also pin current behavior or reproduce a defect without a row. Cite the behavior at the start commit or the failing repro in the test. A gap's default alone never justifies a test.

## Build from rows

The builder is the delegate whose brief names the rows file, or the lead under a spawn-rule exception. The lead writes no test while writing the rows.

The builder implements each gap row's default and adds tests per **Rules**. New cases may share an existing test file.

Delegated builders must leave earlier tests, helpers, fixtures, snapshots and test selection unchanged. Report needed changes to the lead.
Only the lead may change them, within the playbook’s limits. First record one reason line per change in the worklist.
Name the affected test. Cite the replacement row, show how the test contradicts a requirement or asserts a reproduced defect, or explain how maintenance preserves the check.

## Second reading

A second reader writes its own rows from the spec alone, before anything is built, so a wrong reading is caught while it is cheap to change. It writes them per **The file** and **Rules**, without an edge probe, in the file its brief names, before it opens any file under `.audit/` other than the spec and its own rows, and returns that file's path.
