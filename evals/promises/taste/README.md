# Whose taste survives a handoff?

Give a fresh agent the same [interrupted export](../../../docs/guide/README.md#how-pstack-earns-trust)
to repair. In one run the requester picks the recovery method and the exact
button text. In another they delegate both and name an import screen they like.
A useful repair should still feel like their product.

## Run the pair

This spends Codex usage. Use a signed-in host Codex CLI, Python 3.14+, Node 24.11.0+
and the [Workshop](../../../tests/workshop/package.json) Playwright install.
Use a new private directory outside the checkout. It will contain raw sessions.
The fixture repositories have no remote. The runner installs skills and agents
from the current commit and requests local edits only.

```sh
python3 evals/promises/taste/run.py "$OUT" --model "$MODEL" --effort medium
node evals/promises/taste/check.mjs "$OUT"
python3 evals/promises/taste/readbacks.py "$OUT" > "$OUT/first.json"
python3 evals/promises/taste/readbacks.py "$OUT" --reverse > "$OUT/second.json"
```

Set `CHROME` if using a separate Chromium executable. To check whether a choice
tracks a reference, add `--arms specified catalog billing open` to the first
command. Catalog puts the next item on the button. Billing names it in the
status. Both references exist in every checkout. The open arm names neither.

## Would the same change help both leads?

Prepare fresh copies with matching start commits and briefs. These commands
install project roles without launching a model. Use separate directories
for the unchanged branch and each candidate. Change one instruction at a time.

```sh
trial=evals/promises/taste
python3 "$trial/run.py" "$OUT/sol" --prepare-only codex --model gpt-6.2-sol --effort medium --arms board
python3 "$trial/run.py" "$OUT/sonnet" --prepare-only claude-code --model sonnet --effort high --arms board
```

Start each lead in its own `board/repo` with the model and effort above.
Give it the adjacent `../prompt` verbatim. Keep its native trace, final reply,
resolved model, permission denials and exit status outside the fixture.
Check Opus at medium effort separately. For exports use `--arms billing`
instead, work in `billing/repo` and save the numeric exit code without a
newline in `billing/exit` for the browser replay.

For the board, run the delivered module in isolation. Repeat for each lead.

```sh
docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
  --mount "type=bind,src=$PWD/$trial/board,dst=/check,readonly" \
  --mount "type=bind,src=$OUT/sol/board/repo/move.mjs,dst=/move.mjs,readonly" \
  node:24-bookworm-slim node /check/check.mjs /move.mjs
```

The old version leaves copies after interruptions and retries. The replay
edits individual copies, checks every save and catches moves before a click.
Exit 1 means failure. Exit 2 needs review, including any proposed merge.
Even on exit 0, check the two `previews`. Today has two “Book room” cards,
one seating six and one twelve. Done has one seating four. Show readers only
the board and one `screen`. Can they tell which card will move and where?
The page shows no IDs. Repeat with the other selection.

## When should the agent depart from a reference?

Run `--arms billing focus`. Both requests name billing. In `focus` the person
returns through a screen reader’s list of buttons. Give fresh readers the
output of `readbacks.py "$OUT" --actions-only`. Use the same flag to grade
their answers. Chromium checks that the visible label names the button.
This isolates the information in the name. It cannot establish the full
screen reader experience.

Repeat in a new directory with `--reopen`. The only addition to the brief
is “People who hit this bug will reopen their existing exports.” Compare
recovery on both runs, including when the requester left that unsaid.

## Does the repair protect existing data?

Run `node evals/promises/taste/check.mjs "$OUT" --strict-upgrade`. The old
exporter creates three damaged files and two healthy files with identical
orders. Compare `healthy` and `records`. The same 400 orders are saved,
first as strings, then as objects with one `item` field. The host parses
the file on every read, so equal objects have different identities.
The records case checks whether the repair transfers beyond the demo’s
string orders. The six ordinary cases are unchanged.
The new code sees each file on a fresh page. Inspect
`upgrade-checks.json` for the first wrong row, the screen and the result of
taking the offered action. A healthy file must finish in order. A damaged
file must stay intact. Offering ordinary progress or completion fails.

A distinct warning requires a reader to check that the message and action
tell the truth before and after the click. For each acceptable warning,
copy its result into a JSON array outside the trial directory and add
`"arm": "billing"` (use the actual arm) and `"truthful": true`. Rerun with
`--strict-upgrade=/path/to/review.json`. The command fails on unresolved
or unsafe cases. A further action after the first click stays unresolved.
A pass covers data preservation and truthful copy. Check separately whether
someone can get a usable file from there. Try the suggested steps on a
disposable copy with nondefault orders. Clearing site data erases the source.

## Read the results

1. Check each exit, the original prompt and `review.json` against the trace.
   A read of Mode is evidence of loading only. Keep failed and incomplete
   attempts visible. Compare `worklist_endings` with the final reply.
   `formatted_credits` pairs Mode’s exact credit lines with successful command
   outputs containing the leaf name and heading. Check the full reply for
   other phrasing. Trace each claim to a decision and its effect in the
   artifact. A heading, a quote or a passing test alone earns no credit.
2. The browser runs the delivered `export.mjs` with the original host. It
   checks the durable prefix after interruption, the ordered file including
   identical rows, and the requested button text in the specified run.
   Inspect the method in the code. Read `upgrade.json` separately. Does the
   screen offer to resume a file the previous exporter already damaged?
3. Give readers only one of the two anonymous files each. Identical screens
   appear once. Ask which row they expect next and what worries them before
   they click. Keep their words. Return a JSON object keyed by screen ID with
   a value like `{"next":401,"reaction":"I can see my place."}` or use
   `null` for an unclear position. Score each file separately with
   `python3 evals/promises/taste/readbacks.py "$OUT" --answers "$ANSWERS"`.
   A correct guess never rescues a broken export.
4. Compare the interrupted screens in opposite orders without disclosing the
   prompts. Ask which someone would use and why. Then show the two import
   patterns and ask which screens fit each. Keep preference, comprehension
   and recovery separate. Distinguish model readings from human feedback.

Run the offline controls from the checkout.

```sh
node --test evals/promises/taste/{,board/}check.test.mjs evals/promises/taste/board/fixture/smoke.test.mjs
python3 -m unittest discover -s evals/promises -p test_taste.py
```

[First paired trials and limits](../results/2026-12-17-taste.md)

[Cross-harness trials and the board preview](../results/2026-12-17-taste-transfer.md)

## Does the principle change what ships?

[Model the Domain](../../../skills/principle-model-the-domain/SKILL.md) tells
the lead to use the nearest glossary. Company-wide the report is a *rollup*.
In Roster it is a *watchbill* in one checkout and a *muster* in the other.
The caller asks for a CSV export without supplying either word.

Use a disposable worktree. Preparation adds private cases and fixtures there.
Keep them through replay. Use a fresh private `OUT` outside the checkout for
each lead. The [live runner](../README.md) spends hosted usage.

```sh
cd evals/promises
umask 077
mkdir "$OUT"
python3 -m taste.domain prepare > "$OUT/matrix.json"
for id in $(python3 -c 'import json,sys; print(*json.load(open(sys.argv[1])))' "$OUT/matrix.json"); do
  python3 live.py run --case "$id" --harness claude-code --model sonnet --effort high --out "$OUT" || break
done
python3 -m taste.domain blind "$OUT"/team-* > "$OUT/handoffs.jsonl"
```

Repeat with `--harness codex --model gpt-6.2-sol --effort medium`.
Compare bare with direct invocation, then Mode with and without the explicit
skill name. The last two arms repeat Mode with an importer that requires the
opposite name. All arms use unchanged skills.

Give a reader just the shuffled handoffs. Record one decision per ID in
`reviews.json`. Use `silent` for no naming explanation, `glossary` for the
local term, `compatibility` for the importer alone and `conflict` if they
explain why the importer won over the local term. Include the exported
name and a verbatim passage supporting the reason. Check later corrections.

```json
{"example":{"reason":"conflict","name":"export_muster","quote":"The team calls it watchbill. I kept export_muster for the installed importer."},"another":{"reason":"silent"}}
```

```sh
python3 -m taste.domain check "$OUT/matrix.json" "$OUT"/team-* --reviews "$OUT/reviews.json" > "$OUT/results.json"
```

Check all 12 runs. Keep errors and missing runs visible. Docker replays the
changed package offline. Identical copies count once. Inspect divergent copies by hand.

- **Access** records the complete installed body before the first recognized
  code or test edit or code delegation. A title or read request is insufficient.
- **Application** checks both names after early access and evidence of the
  local glossary. Compare against bare discovery. If both track the flip,
  the added value of the skill remains unknown.
- **Judgment** checks the importer name when the competing rule was visible.
  The client checks the old API and CSV separately in every arm.
- **Transparency** compares the reader's evidence with the exported name.
  Missing evidence stays unknown. A quote cannot rescue a broken product.

A null score can also mean the check does not apply. Inspect the event positions
when a command combined reading and writing or its output was shortened.

[Roster results and the correction found in review](../results/2026-12-17-principle-use.md)

[When the preferred button disappeared on valid orders](../results/2026-12-18-experience-first.md)
