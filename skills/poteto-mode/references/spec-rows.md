# Spec rows

A spec the user gives is approved when given, and so is every earlier task's spec. A test you or a delegate wrote is a reading of the spec, not an approval, until a person merges it. The rows file records each reading where the next task, the reviewer, and the preserve check can see it.

## The file

One file per project, `.pstack/spec-rows.md`, committed with the code. Each task appends a `##` heading that names its source, such as the spec's path or the issue link, with its rows below it. Leave earlier tasks' rows as they are.

Each item starts with `- ` and a key, and each later line of the item is an indented `key: value`. A value runs to the end of its line. An indented line with no key continues the value above.

```markdown
## specs/checkpoint_2.md

- id: C2-1
  quote: "With --text-all, print the text of every descendant node."
  input: `xq --text-all a doc.xml`, where doc.xml is `<a>x<b>y</b></a>`
  expect: two lines, `x` then `y`
- id: C2-2
  quote: "Zero-indent JSON layout."
  expect: GAP: the whole document on one line, or one key per line?
- id: C2-3
  supersedes: C1-4
  quote: "An empty result exits with status 1."
  input: `xq missing doc.xml`
  expect: no output, exit status 1
- test: tests/test_cli.py
  reason: "An empty result exits with status 1."
```

- `id`: unique in the file. Prefix it with the task, such as `C2-`.
- `quote`: one spec sentence, verbatim, in double quotes.
- `input`: one concrete input someone else can run.
- `expect`: the output or observable result the quoted sentence gives that input, with each value written as the spec's examples write it. A sentence the spec text cannot settle gets `expect: GAP:` and the question two readers would answer differently, and no input.
- `supersedes`: the ids of earlier rows whose sentence this task's spec replaces, separated by commas.
- `test` with `reason`: an earlier test file this task changed or deleted, and the double-quoted spec sentence that requires the change.

## Rules

- Write a row for each spec sentence that fixes observable behavior.
- Expect a rejection, an error, or a reinterpretation of an input only when the quoted sentence states that restriction.
- Tests come only from rows. Each test cites its row id in its name or a comment. A test with no row is not written. A gap row gets no test, and the reply lists it with its question.
- When this task's spec replaces an earlier sentence, add a row that quotes the new sentence and names the earlier row in `supersedes`.

## The preserve check

Before each commit, run `python3 "${PSTACK_SKILLS_ROOT:-<poteto-mode parent directory>}/pstack-harness/scripts/preserve.py" --since <start commit>`, then the project's own test command, which runs every earlier row's tests. The script runs no tests. It lists each earlier row changed or removed without a superseding row, and each earlier test file changed or deleted without a `test` item this task added. Earlier test files are those at the merge base with trunk, or at the start commit when the repository has no trunk. It exits 1 until each item it lists is restored or explained.
