### Feature

**You own the design. Plan, review, verify.** Each step opens with its required outcome. Keep unmet outcomes pending. Only Proven's review handoff permits publication before an outcome closes: with human PR review as its scrutiny, run Landed and Published to deliver an authorized reviewable PR while Proven stays open. Skip a step only as the Playbooks paragraph of the poteto-mode skill allows, and mark it `skipped: <reason>` with a reason that covers that step alone. Where a step says how to run in a new project, run it that way instead of skipping it.

1. **Preserved.** Everything the task does not explicitly change still behaves as it does today, for every caller of each shared piece the change extends, and the step records what that is, with the start commit.
   - Trace the affected subsystem, and list the components, hooks, helpers, and UI patterns the repository already has for this job, the tests that already cover this behavior, and the inputs the program accepts today. Reuse them in the design and in every brief. Give the reason for each new one.
   - Call the Skill tool with `principle-redesign-from-first-principles`.
   - Read the earlier tests that cover this behavior.
   - In an empty or new project, record `no existing code` as the outcome and keep the step `completed`.
2. **Shaped.** The data shape is named, with the structure that organizes it, before any logic is written. Call the Skill tool with `principle-model-the-domain` to choose that structure.
3. **Designed.** The shape of the change is chosen, and when the change crosses two or more source files and admits several plausible shapes, the alternatives were compared before any code. When the change crosses two or more source files and admits several plausible shapes, call the Skill tool with `architect` for the comparison. A small, self-contained change, or one with a single plausible shape, keeps this step with `skipped: <reason>`.
4. **Specified.** Each spec sentence that fixes observable behavior has a row in this task's rows file, `.audit/<task-slug>/spec-rows.tsv` in the checkout you deliver from, and each sentence the spec text cannot settle is a gap row. Read [spec rows](../references/spec-rows.md), then write the file.
   - Call the Skill tool with `spec-probes` and run its edge probe on each new requirement.
5. **Planned.** The work is split before anyone builds, with gates before fan-out, independent streams named, shared writes separated, and the smallest safe decomposition chosen, each as its own throughput-checkpoint item in the worklist, done or marked `skipped: <reason>`.
   - **Blocking first steps.**
   - **Independent workstreams.** Disjoint files, services, or layers parallelize. Shared writes serialize.
   - **Shared mutable state.** Call the Skill tool with `principle-separate-before-serializing-shared-state`.
   - **Smallest safe decomposition.** If one worker is best, name why.
6. **Built.** A delegate built the change, or you did under a spawn-rule exception you recorded, and the checkout you deliver from holds a test file, outside `.audit/` and where the project's test runner finds it, with a passing test for each row that is not a gap, the preserve check exits 0, and the project's tests pass.
   - Read [delegation](../references/delegation.md). Call the Skill tool with `pstack-harness`, then follow its **Spawn a role** section to resolve the `feature` role. Brief each builder per [spec rows](../references/spec-rows.md#build-from-rows). Disjoint file sets get one delegate each, spawned in one message. Coupled work gets one owner whose brief names the split it may make.
   - When higher-priority instructions or actual tool limits prevent the spawn, own the diff with the same review separation and record the prohibition or limit.
   - When materially different implementation shapes remain unresolved, call the Skill tool with `arena` to delegate instead, so the runners surface the alternatives and the cross-judge guards the pick.
   - Parent-level fan-out also covers slices that produce independent artifacts (audits, cross-subsystem investigations, competing experiments). Rewrite the checkpoint at phase boundaries.
7. **Proven.** The integrated result works on the surface the user will use, and every departure from the code around it is named. Call the Skill tool with `principle-prove-it-works`. Run the feature on its surface and read the actual value. Save the output, screenshot, or recording that shows it, for the PR.
   Brief the independent reviewer per [spec rows](../references/spec-rows.md#review-from-rows).
   Then check the integrated diff against the existing code for departures. Look for:
   - a new component, hook, helper or test helper where one already does the job;
   - a hand-built version of a shared UI piece;
   - a visual choice that differs from nearby screens, such as button variant, row layout, spacing, color or empty/error/loading state;
   - a show/hide or focus behavior that differs from what the replaced or neighboring UI did.

   Search the repository for each. An existing pattern records an earlier taste decision, so overruling one has to be visible. If the design is contested, call the Skill tool with `interrogate` before shipping.
8. **Landed.** The change sits in small, ordered commits on a branch, each one green on its own. Call the Skill tool with `principle-sequence-verifiable-units`, building, verifying, and committing each small unit before the next. Rebase into the principle's order. Stack follow-ups. Keep the step 6 branch, per the worktree rule in `playbooks/opening-a-pr.md`.
9. **Published.** The reply gives the pull request link, or the branch and how to review it when the endpoint stops short of a pull request. Run **Opening a PR**.

**Reply:** what you built, what you chose and why, the gap rows with their questions and defaults, each changed earlier test with its input and quoted reason, omitted actions and reasons, the throughput checkpoint when used, open decisions, and **Departures from existing patterns**. For each departure, give the pattern it overrules, where that pattern lives, and why the change overrules it, or write None. Carry the same section into the PR body. Tables for design alternatives.
