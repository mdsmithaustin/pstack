# Historical harness loading measurements

The worklist route fell from 25,150 to 7,568 source bytes. The [nine receipts](pstack-harness-loading-paths.json) list the files and UTF-8 byte counts for worklist, question, loop, runtime spawns and transcript lookup. Each compares the baseline with the revision in `measured_at`. Later edits do not change these results.

The counts include the shared guide and every file selected by the [historical action and runtime tables](https://github.com/mdsmithaustin/pstack/blob/5888efea1e21d67f110bb5a56984c52d4bc02d0a/skills/pstack-harness/SKILL.md#select-the-action), including conditional links in selected rows. They exclude conditional reads outside those tables and external files such as model configuration and a persona's own skill. They measure neither actual agent reads nor provider tokens, billing, cache behavior or task quality.

## Reproduce a receipt

Use a Git checkout of `5888efea1e21d67f110bb5a56984c52d4bc02d0a` (the receipts’ `measured_at`) with the baseline commit in its history. From that checkout’s root, run the historical script with Python 3 and Git on PATH.

```sh
python3 skills/pstack-harness/scripts/loading-path.py --action worklist --baseline d3d8fd4d1354385390050a4e18e8cd579c565f75
```

For each other receipt, replace `worklist` with its `action`, add `--runtime` with the recorded runtime when present, and add `--persona` when `persona` is true. Keep `--baseline` to obtain both counts. A nonzero exit means the comparison failed. Compare the reported file lists and totals with `before` and `after` in the receipt.
