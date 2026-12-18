### Visual parity

**You own pixel-exact equivalence. The baseline is the spec. You do not touch it.** Equivalence is verified by image diff, not by eye.

When another playbook's step runs this, capture the baseline before the build and verify by image diff afterward, leaving the build and publishing to that playbook.

1. **Baselined.** Establish the baseline first, before any migration: a visual regression harness that screenshots the current component across its states, plus the target when matching two implementations. Until you capture that baseline, do not start or delegate the affected build or claim parity. If capture fails, report what blocked it and keep that build on hold.
2. **Shortcuts barred.** Anti-shortcut clauses, stated and held: no harness modifications, no baseline tampering, no component restructuring to make a diff pass. If the baseline looks wrong, stop and ask, don't edit it.
3. **Migrated.** Migrate one component at a time. Parallelize across worktrees, one owner per component, per $principle-separate-before-serializing-shared-state. Shared primitives migrate first as a blocking phase.
4. **Verified.** Verify each component against its baseline via image diff on the matching surface via the control skill. A nonzero diff is a fail. Investigate the pixel delta. Use %loop per component until the diff is zero.
5. **Published.** When the endpoint is a pushed branch, a reviewable PR or merge, run [Opening a PR](opening-a-pr.md) per component or per safe batch.

**Reply:** components migrated, the diff result for each, the baseline harness location, what's left.
