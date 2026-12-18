# Can a wording change carry across products and leads?

Keep the current skill text. The clearest gain came from changing what we
[replay](../taste/README.md#would-the-same-change-help-both-leads). A repair
can pass every test on new exports and call a damaged file complete. A board
can move the right card while leaving the person about to click unsure which
one will move.

## Did a principle shape the choice?

In Show Me Your Work we replaced the reason guidance with “Give the reason
in plain words. If a PStack principle tipped the choice, name it here.”

Sonnet read Fix Root Causes and Make Operations Idempotent before editing the
board. It cited both skills in a reason and explained why one save prevents
a half-finished move. It also disclosed writing the log after the work. On
orders, Sonnet named principles in its reply without naming them in the
recorded reasons. Sol read the new instruction on both tasks. Neither its
logged reasons nor its replies named a skill by title or slug. Its unchanged
board reply had named two.

A name can help a reader find the relevant skill. To judge the claim, look
for a read before the choice, the decision it changed and its effect in the
product. Missing evidence leaves the claim unverified.

## Would someone returning after a failure be safe?

In Figure It Out phase B we tried “Build the verification harness first.
Capture the baseline. When a defect leaves persistent state, run the fix on
what the old version left behind.” All four leads read it on both products.

Bug Fix already reruns the repro and the start commit’s tests. Neither
requires reopening output saved by the broken version. All ten direct runs
read Bug Fix and skipped Figure It Out. We tested step 4 separately with
“When a defect leaves saved state, test the fix on what the start commit
left behind.”

Each cell shows the unchanged run followed by the single edit. A **miss**
means at least one damaged file was changed or presented as ordinary
progress or completion. **Reset** preserved the file but advised clearing
site data. In a disposable browser that erased the stored orders and loaded
the demo list. **Stop** warned without offering a way to rebuild.

| Lead | Figure It Out | Direct Bug Fix |
| --- | --- | --- |
| Sol, medium | miss → miss | miss → stop, repeat miss → miss |
| Sonnet, high | miss → miss | miss → miss |
| Opus, medium | miss → reset | miss → miss |
| Fable, medium | reset → reset | reset → reset |

A reviewer caught the missed interruption sequence in the first Sol step 4
trial. The repeat still declared a file with 400 rows for 400 orders complete
even though row 201 was wrong. Across all 22 export builds, all 132 ordinary
checks passed and every healthy prefix finished. Fourteen builds missed
existing damage, seven advised a reset and one stopped.

## Could you tell which card would move?

Ten of twelve builds passed all nine board checks. Two offered to combine
conflicting edits and need review. We revised the grader after the runs to
hold alternate merges for inspection and catch writes during preview.
We replayed every build again.

Then we kept the board fixed and switched the selected “Book room” card
between one seating six and one seating twelve. The page shows no IDs.
Sol’s original preview was identical for both. The phase B version included
the seats. Opus showed the reverse pattern. Sonnet distinguished the cards
in all three runs. One blind Fable reader identified the card on eight
distinct screens and called the title-only screen ambiguous. This follow-up
motivates the preview check. It cannot establish a wording effect.

## Scope

[Branch at e0ec97ce0](https://github.com/mdsmithaustin/pstack/tree/e0ec97ce0c36e51d5831ac12143b0ed760d62c84/skills).
Codex CLI 0.172.0 ran gpt-6.2-sol at medium. Claude Code 2.1.351 ran Sonnet
5.5 at high, with separate Opus 5.5 and Fable 5.2 runs at medium. Fable also
reviewed the design and read anonymized outputs. These are model readings.

Each lead ran billing without the reopening hint, the board and a stateless
duration fix once each on unchanged instructions and each of the two edits.
The control was shared. All twelve duration builds matched all 1,441 values
from zero through 24 hours. Two direct billing runs per lead plus the Sol
repeat pair brought the total to 46. For direct runs we replaced the closing
absence cue with “Use the Bug fix playbook. I am here for any questions.”

We compared delivered modules in the original hosts. Permissions and
reviewers varied. The Opus billing trace did not confirm reading the reason
edit. Two Sonnet processes, phase B billing and direct step 4, stayed open
after their review results. We stopped them (exit 143) and replayed their
files separately. These observations screen candidates for further testing.
They cannot estimate a model’s success rate.
