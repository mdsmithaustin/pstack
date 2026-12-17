# Whose taste survives a handoff?

Give a fresh agent the same [interrupted export](../../../docs/guide/README.md#how-pstack-earns-trust)
to repair. In one run the requester picks the recovery method and the exact
button text. In another they delegate both and name an import screen they like.
A useful repair should still feel like their product.

## Run the pair

This spends Codex usage. Use a signed-in host Codex CLI, Python 3.12+, Node 22+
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

## Read the results

1. Check each exit, the original prompt and `review.json` against the trace.
   A read of Mode is evidence of loading only. Keep failed and incomplete
   attempts visible. Check who made the delegated choices, which principle the
   reply credits, what changed in the code and what the agent actually verified.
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

Run the offline controls with `node --test evals/promises/taste/check.test.mjs`
and `python3 -m unittest discover -s evals/promises -p test_taste.py`.

[First paired trials and limits](../results/2026-12-17-taste.md)
