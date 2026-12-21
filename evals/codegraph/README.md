# Compare caller discovery with and without CodeGraph

Use the offline tests to check scheduling, scoring, and replay. Run this command
from the repository root. A nonzero exit or zero tests means the check failed.

```sh
python3 -m unittest discover -s evals/codegraph -v
```

## Run the hosted trial

This one-time experiment sends public source to hosted Codex in 120 read-only
sessions. It uses the existing ChatGPT login and a separate CodeGraph 1.6.7
executable. It installs nothing in the project.

1. Set `inputs` to a directory containing local clones named `click` and `flask`.
   Use pallets/click 8.2.1 and pallets/flask 3.1.1. The trial reads the pinned
   commits in `trial.py` and copies only the package's Python files.
2. Set `binary` to the absolute path of the CodeGraph executable.
3. Set `out` to a new directory under a private local directory outside version
   control. Keep the prompts, source excerpts, events, and answers there.
4. Run the trial one task at a time. A nonzero exit or missing decision means
   the comparison is incomplete.

```sh
python3 evals/codegraph/trial.py "$inputs" "$out" "$binary"
```

To rescore the saved answers without model calls, run the following command.
A nonzero exit or missing decision means the report failed.

```sh
python3 evals/codegraph/trial.py "$out"
```

## Interpret the decision

Each task runs three times per arm with gpt-6-luna at medium effort. The first
pair starts with the source guide alone. Subsequent pairs rotate order by task
and repeat. The second arm adds the CLI caller list to the same guide. The
synthetic repository changes after indexing to expose stale results.

The original study ran the first task alone and the remaining tasks with up
to four workers. Replaying those 120 sessions preserves the original timings.
The different timing conditions preclude a speedup claim.

An answer outside the requested JSON format counts as incorrect.
The key counts distinct invocation lines, including decorators and statically
bound indirect calls. Check each key excerpt and any unexpected claims against
the source before accepting a result. A task gains callers if the graph arm
finds more verified locations in at least two of three pairs.

A `go` requires gains on at least two tasks. Any new incorrect claim or loss
of a verified caller on a stale case blocks adoption. Each cold index must
finish within 60 seconds. For exact answers, the report lists minimum, median,
and maximum elapsed seconds and input tokens, including cached tokens.
Warm time includes the CLI query and hosted session. Neither median may exceed
110% of the source median. A `stop` ends the CodeGraph pilot.
