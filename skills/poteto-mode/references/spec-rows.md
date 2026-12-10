# Spec rows

A spec the user gives is approved when given, and so is every earlier task's spec. A test you or a delegate wrote is a reading of the spec, not an approval, until a person merges it. The rows file records one task's readings. Its tests carry them to the next task, so a sentence an earlier test quotes holds unless this task's spec replaces it.

## The file

Each task writes `.audit/<task-slug>/spec-rows.tsv` before any code, in the checkout you deliver from, never in a delegate's worktree, and records its absolute path in the worklist. The slug is the spec file's name without its extension, or `issue-<number>`. In a project with no git repository, first run `git init` in the directory that holds the project's files. Leave the file out of git, as show-me-your-work does `.audit/`: add `.audit/` to the file `git rev-parse --git-path info/exclude` prints, not to `.gitignore`.

The first line records the source and the full start commit, then a header, then one row per line. Separate cells with tabs, and write a line break inside a cell as `\n`.

```tsv
# source: specs/checkpoint_2.md	start: 4c46682dbe168f90fcfdb8903295df6119c44b78
id	quote	input	expect
C2-1	"Strip each result and collapse internal whitespace runs to single spaces."	xq --text a doc.xml, where doc.xml is <r><a> x  y </a></r>	x y
C2-2	"`--text-all`: descendant text extraction from matched elements."		GAP: one line per text node, or one per matched element? DEFAULT: one line per matched element, per "Strip each result and collapse internal whitespace runs to single spaces."
test:tests/test_cli.py::test_text_keeps_spacing	"Strip each result and collapse internal whitespace runs to single spaces."	xq --text a doc.xml, where doc.xml is <r><a>x  y</a></r>	
```

- `id`: unique in the file, prefixed with the task, such as `C2-`.
- `quote`: one spec sentence, verbatim, in double quotes.
- `input`: one concrete input someone else can run.
- `expect`: what the quoted sentence gives that input, written as the spec's examples write it.
- A gap row holds a sentence the spec text cannot settle, no input, and an `expect` of `GAP: <the question two readers would answer differently> DEFAULT: <the reading the build implements>, per "<sentence>"`. The default is the reading the nearest explicit sentence in the same spec gives, quoted verbatim. Where no sentence applies, write `per no sentence`, and the default keeps every input earlier tasks accepted and adds no rejection.
- A reason line explains one earlier test this task changed or removed, per **The preserve check**.

When this task's path already holds a file, read its first line. This task's start commit means an interrupted task resumed: continue it. Any other start commit means a leftover: leave it, and start a fresh file at `.audit/<task-slug>-<short start commit>/spec-rows.tsv`. Never read another task's rows as a constraint.

## Rules

- Write a row for each spec sentence that fixes observable behavior.
- Each edge the **spec-probes** edge probe raises becomes a row when a quoted sentence, or an earlier test's, settles it, and a gap row otherwise. Never settle a gap from your own reading. Its default follows a quoted sentence.
- Expect a rejection, an error, or a reinterpretation of an input only when the quoted sentence states that restriction.
- Tests come only from rows. Each test's comment or docstring carries its row id and its quoted sentence, verbatim, and the test expects its row's value. A test with no row is not written. A gap row gets no test, and the reply lists it with its question and its default.
- When this task's spec replaces an earlier sentence, change the earlier test to carry the new row, and add a reason line for that test. The reply and the pull request give each reason.

## Build from rows

The builder writes the tests from the rows file: the delegate whose brief names it, or you under a spawn-rule exception. You write no test while you write the rows.

- A builder's brief names the spec by path and the rows file by absolute path as the success criteria, with the plan's data shape and structure, its files, and its workstream, and starts with the clauses [delegation](delegation.md) names plus `--rows <rows file>`.
- The builder implements each gap row's default, writes the tests per **Rules**, and extends or replaces an earlier test before adding a test file. Each duplicate test it removes counts as work.
- Bring each builder's diff and tests into the checkout you deliver from, the tests where the project's test runner finds them and never under `.audit/`, and check that each test expects its row's value.

## Review from rows

The independent review is one `@trail-reviewer@trail reviewer` spawn whose brief never shows the reviewer your rows, so its rows are a second reading of the spec. Start it with the clauses [delegation](delegation.md) names plus `--no-commits --rows-review`.

- Copy the checkout you deliver from and delete the copy's `.audit/`: `cp -R <checkout> <copy> && rm -rf <copy>/.audit`. The brief names the spec by path, the copy, how to run the result there, and `.audit/<task-slug>/review-rows.tsv` in the copy for the reviewer's rows. It never names your rows file or its contents.
- The reviewer writes its rows from the spec alone per **The file** and **Rules**. It runs each row that is not a gap against the result, and returns its rows file's path and each row whose `expect` the result does not produce, with the value it got. It probes no input the spec does not mention.
- Then compare its rows with yours by quoted sentence. Each row the result fails is a finding. So is a sentence its rows and yours expect different values for, or give different gap defaults. Settle it from the spec text, or make your row a gap row and name both readings in the reply. List in the reply each sentence only one of the two files has a row for.

The review is one pass. After you repair a finding that traces to a spec sentence, a reviewer rechecks that repair alone.

## The preserve check

Before each commit, run the preserve check, `python3 "<poteto-mode base directory>/scripts/preserve.py" --since <start commit>`, with `--rows <the rows file>` added, then the project's own test command, which runs every earlier test. The script runs none. It compares the earlier test files, at the merge base with trunk or else at the start commit, with the working tree. In a Python test file it names each test, and each fixture, helper, or module value the tests share, that changed or was removed. It lists any other test file, or a Python file that does not parse, whole. A test only added needs nothing. It also lists a rows file with no first line or from another start commit, and it exits 1 until each item is restored or explained.

A reason line explains one listed item. For a test, its id is `test:<path>::<name>`, its `input` holds the input that earlier test sent, and its `quote` holds the spec sentence that forbids that input or replaces its result. A whole file's line is `test:<path>` and its quote. One line never explains many tests. A task with no rows, such as a bug fix, that changes an earlier test writes a rows file of reason lines alone. A start commit of `no commits` has nothing earlier to preserve.

The script cannot judge a quoted sentence, so judge each reason line yourself before you write it. The sentence must forbid that input itself, or give it a new result. A sentence that makes a field required does not cover rejecting the field's values, and "the schema changed" covers nothing. When no sentence does, restore the test and remove the rejection.
