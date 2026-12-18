### Feature

**You own the design. Plan, review, verify.** Each step opens with its required outcome. When human PR review is the scrutiny, committing and publishing an authorized reviewable PR may run before that review closes. Where a step says how to run in a new project, run it that way instead of skipping it.

**Gate.** When you are about to commit code built from a spec, run the **Check the diff against the spec** section of $spec-probes.

1. **Preserved.** Everything the task does not explicitly change still behaves as it does today, for every caller of each shared piece the change extends, and the step records what that is, with the start commit.
   - Trace the affected subsystem, and list the components, hooks, helpers, and UI patterns the repository already has for this job, the tests that already cover this behavior, and the inputs the program accepts today. Reuse them in the design and in every brief. Give the reason for each new one.
   - Apply $principle-redesign-from-first-principles to the change the task asks for.
   - Read the earlier tests that cover this behavior.
   - When a local run cannot settle a decision that depends on external, domain or dependency evidence, run [Research](research.md).
   - When the result must match a mock or an existing screen pixel for pixel, run [Visual parity](visual-parity.md).
   - In an empty or new project, record `no existing code` as the outcome and keep the step `completed`.
2. **Shaped.** The data shape is named, with the structure that organizes it, before any logic is written. $principle-model-the-domain chooses that structure.
3. **Designed.** The shape of the change is chosen. When the change crosses two or more source files and admits several plausible shapes, compare them with $architect before any code. A small, self-contained change, or one with a single plausible shape, keeps this step with `skipped: <reason>`.
4. **Specified.** Each spec sentence that fixes observable behavior has a row in this task's rows file, each sentence the spec text cannot settle is a gap row, and a second reader's rows are reconciled into the file. Read [spec rows](../references/spec-rows.md), then write the file.
   - Run the edge probe of $spec-probes on each new requirement.
   - Then spawn @trail-reviewer@trail-reviewer once for a second reading. Follow [delegation](../references/delegation.md) for brief order. Generate the clauses with `--no-commits --rows-review`. Give the reviewer the spec path, the start commit and `.audit/<task-slug>/second-rows.tsv` for its rows. Keep your rows file, its contents, your baseline notes and your interpretations out of the brief.
   - Before the next step, compare the two files locally by quoted sentence and input. Read only the differences. Settle conflicting expectations or defaults from the spec text or make the row a gap row. Check each second-reader-only row against its sentence and add it to yours. Leave the second reader's file unchanged.
5. **Planned.** The work is split before anyone builds, with gates before fan-out, independent streams named, shared writes separated, and the smallest safe decomposition chosen. Record all four in this item as the throughput checkpoint.
   - **Blocking first steps.**
   - **Independent workstreams.** Disjoint files, services, or layers parallelize. Shared writes serialize.
   - **Shared mutable state.** Apply $principle-separate-before-serializing-shared-state to it.
   - **Smallest safe decomposition.** If one worker is best, name why.
6. **Built.** A delegate built the change, or you did under a spawn-rule exception you recorded, and the checkout you deliver from holds a test file, outside `.audit/` and where the project's test runner finds it, with a passing test for each row that is not a gap, and the project's tests pass.
   - Read [delegation](../references/delegation.md). Each builder's brief names the spec by path and the rows file by absolute path as the success criteria, with the plan's data shape and structure, its files, and its workstream. Follow delegation for brief order. Generate the clauses with `--rows <rows file>`. Spawn @poteto-agent@feature once for each builder. Disjoint file sets get one delegate each, spawned in one message. Coupled work gets one owner whose brief names the split it may make.
   - Bring each builder's diff and tests into the checkout you deliver from, and check each test against its row's expected value, the cited behavior or the repro.
   - When materially different implementation shapes remain unresolved, $arena delegates instead, so the runners surface the alternatives and the cross-judge guards the pick.
   - Parent-level fan-out also covers slices that produce independent artifacts (audits, cross-subsystem investigations, competing experiments). Rewrite the checkpoint at phase boundaries.
7. **Proven.** The integrated result works on the surface the user will use, the findings of the independent reviewer are in, and every departure from the code around it is named. Apply $principle-prove-it-works to the integrated result. Run the feature on its surface and read the actual value. Save the output, screenshot, or recording that shows it, for the PR.
   Spawn @trail-reviewer@trail-reviewer once for the independent review of the built result, in place. Give it the spec and rows paths and the run command. Ask for failed rows, uncovered spec behavior, and changed tests whose assertions or helpers miss the expected value from the row, cited behavior or repro. Return findings only. Wait for its findings before closing this step.

   Then check the integrated diff against the existing code for departures. Look for:
   - a new component, hook, helper or test helper where one already does the job;
   - a hand-built version of a shared UI piece;
   - a visual choice that differs from nearby screens, such as button variant, row layout, spacing, color or empty/error/loading state;
   - a show/hide or focus behavior that differs from what the replaced or neighboring UI did.

   Search the repository for each. An existing pattern records an earlier taste decision, so overruling one has to be visible. When the design is contested, run $interrogate before shipping.
8. **Landed.** The change sits in small, ordered commits on a branch, each one green on its own. Apply $principle-sequence-verifiable-units. Build, verify, and commit each small unit before the next. Rebase into the principle's order. Stack follow-ups.
9. **Published.** The reply gives the pull request link, or the branch and how to review it when the endpoint stops short of a pull request. When the endpoint is a pushed branch, a reviewable PR or merge, run [Opening a PR](opening-a-pr.md).

**Reply:** what you built, what you chose and why, the gap rows with their questions and defaults, each sentence the second reader and you read differently with both readings, each row only the second reader wrote, omitted actions and reasons, the throughput checkpoint when used, open decisions, and **Departures from existing patterns**. For each departure, give the pattern it overrules, where that pattern lives, and why the change overrules it, or write None. Carry the same section into the PR body. Tables for design alternatives.
