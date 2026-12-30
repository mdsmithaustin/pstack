### Alignment

**Reach a common understanding with the operator about what they want.** The operator and the next owner should be able to walk through the same example and predict the same result.

When another skill or playbook runs this, return the working brief, any workshop, agreed outcomes, supporting examples and unresolved questions. Leave dividing the work and starting the next task to the caller.

When the operator is unavailable, leave unanswered questions open with your recommendations in the brief. Keep revisions awaiting acceptance unapproved.

When a premise fails, return to the earliest affected choice. Preserve the evidence and unaffected decisions. Revise the affected examples, artifacts and tasks. Set aside a failed approach without discarding operator work.

When a Figma source or reviewer enters the interview, use [Figma in Alignment](../references/figma-alignment.md). Link permitted comps, component states and library evidence to the passage or decision they inform. Use `--figma` for a decision with a frame link. Poll only existing questions. Handle intake, check for changes on review and export the kept draft for the next harness. Compare returned edits with the shared and current revisions. Carry objections and affected examples to the task owner. Keep votes separate from acceptance.

1. **Grounded.** Reopen the working brief or start one in chat. When saving, follow [working records](../../anyharness/references/task-records.md). Capture what the operator wants, what matters to them and which choices they delegate. Recover the relevant design principles, patterns, decisions and goals from the existing system. Follow behavior across repositories when necessary. Distinguish deliberate choices from observed conventions and inferred intent. Identify how success is measured and which existing outcomes must be preserved. Link its sources. Keep accepted decisions whose premises still hold. Separate what happens today, what the sources require and what you infer. Show conflicts with an example. Keep proposed changes to a fixed spec separate. Leave code intelligence tools unused unless the operator explicitly opts in. With opt-in, use [code intelligence hints](../../how/references/code-search.md#cross-module-calls) if they could change an example, scope, or verification.
2. **Choices settled.** Use $workshop on that brief in conversation or visually. Carry forward settled and delegated choices. Reopen only what changed. Use [Prototype](prototype.md) when a choice needs to be experienced.
   - When plausible designs change what the operator can rely on, use $architect for a design comparison only.
   - Show which answers shaped each design decision. Let the operator revisit an answer, see what changes and try the revised design.
   - Keep the brief to what helps you and the operator predict the same outcome. Link existing evidence when a reason matters.
   - When a consequential decision depends on an uncertain assumption, examine existing evidence first. If necessary, run the smallest experiment that could change the decision. Look for evidence that challenges the proposed approach. Explain what the evidence establishes and what remains uncertain.
3. **Specified.** Say who needs what, what changes, what stays the same and what is out of scope. Write examples that give the expected result without the conversation or workshop. Name the reviewed revision and which details must match exactly. Apply $spec-probes. Reopen affected questions when an example exposes a gap.
4. **Divided.** For a standalone alignment, group the outcomes into independently verifiable tasks. Give each its result, dependencies, sources, decisions and acceptance examples. Record which tasks to revisit if a decision changes.
5. **Agreed.** Show the operator the current revision, any resulting tasks and examples where the choices matter. Show what changed since the last review. Record which revision the operator accepts. Work that depends on a decision stays blocked until the operator accepts the revision that settles it. Agreement alone does not authorize implementation.

**Reply:** the brief and its acceptance status, the workshop and its [interactive walkthrough](../../workshop/references/interactive-workshop.md#interactive-walkthrough) if opened, the decisions and examples, any tasks in dependency order and the questions still open.
