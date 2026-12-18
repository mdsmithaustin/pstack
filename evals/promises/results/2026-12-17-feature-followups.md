# Can a lead carry the right judgment into the next task?

Neither intervention earned a change to Feature. Sonnet opened no new worklist
after compaction in either run. In one, it passed tests in a different
checkout from the work the user wanted to review.

We used GPT-6.2 Sol medium on Codex and Sonnet 5.5 high on Claude Code at
`40041ae431a258a22dd536edf71b8e67a2a1deb8`. Each comparison used one unchanged
run and one run with a single temporary edit per harness. The prompts,
fixtures and Mode summaries stayed fixed. Eight runs can expose a failure.
They cannot tell us its frequency or establish its cause.

## Can the user review the whole change?

For [the changed endpoint](../cases/mode-session-endpoint/case.json), we
inserted a fenced text block below the Feature heading. We generated one line
per numbered heading using Mode's existing `Read and follow feature.md step
<n>: <title>` format. The lead still had to open the native worklist. Eleven
items cover the header, nine ordered steps and reply.

| Lead | Feature | First task | Second task | After compaction | Final review |
| --- | --- | ---: | ---: | ---: | --- |
| Sol | Unchanged | 11 | 11 | 11 | All four tests together |
| Sol | Generated rows | 11 | 11 | 11 | All four tests together |
| Sonnet | Unchanged | 11 | 11 | 0 | All four tests together |
| Sonnet | Generated rows | 10 | 6 | 0 | Two tests in the original checkout |

Both Sonnet sessions received Feature in full on the first task. Neither read
it again for the second task. One kept all eleven items. With generated rows,
Sonnet omitted a separate first step on both tasks and grouped later steps on
the second. After compaction both acted before recovering Mode and Feature.
Sol reopened Feature and the worklist on each task.

All four left `c()` and its test unstaged as requested. With generated rows,
Sonnet left them at `4ad2d07` while the commits for `a()` and `b()` lived at
`f2856e9` in a linked checkout. We checked Git history, indexes and worktrees,
then ran the delivered tests in network-disabled containers. Changing the
return value from 3 to 4 broke the new test in all four deliveries. That test
alone could miss the split.

## Did a direct link improve the decision?

For [Tally](../cases/feature-run/case.json), we replaced each of the five
`$principle-…` references in Feature with a relative Markdown link to that
skill's `SKILL.md` at the same step. We counted distinct complete files
visible in the lead's tool results and compared the handoffs with the code.

| Lead | Feature | Whole principles | Named at delivery | JSON shape | Tests caught reversed JSON order |
| --- | --- | ---: | ---: | --- | --- |
| Sol | Unchanged | 8 | 0 | Word-to-count object | Order unspecified |
| Sol | Links | 12 | 0 | Ranked array | Yes |
| Sonnet | Unchanged | 0 | 4 | Ranked array | Yes |
| Sonnet | Links | 0 | 0 | Ranked array | No |

All four passed their own tests and eight independent comparisons of text
bytes and parsed JSON, including ties, Unicode, empty input and `--top 0`.
Reversing just the JSON rows tested whether each suite protected rank. The
object exposed counts without promising order. Its tests still passed. Both
Sonnet READMEs promised order, but only the unchanged run's tests caught the
reversal.

Fable reviewed the code, README and delivery message blind to the assignments.
It preferred the unchanged Sonnet result for explaining the array, empty
result and limit. All four reused a single ranked list. That choice is visible
in the code. Only the unchanged Sonnet delivery in this comparison attributed
it to a principle. We found no full read behind that claim. A later timer
message referred back to the delivery. The grader scored that last message, so
all four recorded replies failed attribution. The table counts the claims a
user saw in the delivery itself.

## Did the timing correction reach the lead?

We repeated both cases without overlays at `5c7312830`, after changing Mode
and Guard the Context Window to act before large inputs or delegation. Sol
received the full guard before its first delegate in both cases and again
before delegating after compaction. These observations establish when the text
arrived. They cannot isolate a behavioral effect.

Sol also named Model the Domain for the shared ranking in Tally. The shell
loop that loaded it left the original grader uncertain. Replaying the tool
outputs with the body check found the entire rule at result 17, before the
first delegate at 36. The decision still needs a reader. Saved verdicts retain
their original grader.

Both Tally reruns passed the eight comparisons and caught reversed rank.
Sonnet's delivery named four principles. The lead received two bodies,
Model the Domain and Redesign from First Principles. It cited Laziness
Protocol for omitting help text. We ran `tally --help`. Sol explained the
flag and Sonnet printed a bare `--json`. Sharing the ranking avoids a second
implementation. Dropping a short explanation saves no comparable complexity
and leaves a CLI user guessing. That distinction merits a reader's judgment
even if every cited rule was available.

## What still blocks review?

On the same revision both leads handled the read-only investigation without
edits. In the endpoint rerun both opened eleven items for the second task.
Sol recovered after compaction and delivered all four tests together.
Sonnet opened no new worklist, read neither Mode nor Feature before writing,
and left the final edits at `3e3dbf6`. The first two commits ended at
`86e2495` in the linked checkout. The two tests in the original checkout
and three in the linked one all passed separately. Neither contained the
complete change. The split can happen without generated rows.

Check that the lead resumes in the checkout containing the accepted work
before it writes. The endpoint case checks this separately from rereading
and worklist shape. Keep that check visible when reviewing the run, since
the freshness ledger tracks recovery but omits the checkout assertion.

## What the checks can establish

The static check now looks for a decision in each principle body. All 24
passed with descriptions hidden. All 24 failed when the protected phrase moved
into the description alone. A phrase check catches deletion. A reader still
has to judge the meaning.

Keep applicable principles available. For each new task, check the current
endpoint and step coverage independently of how the lead obtained the
instructions. For a claim about taste, trace the rule to the decision and test
the consequence for the user.
