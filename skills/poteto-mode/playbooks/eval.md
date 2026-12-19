### Eval

**You own the experiment design. Plan, blind, run, synthesize.** Scale the design to the change: skip full evals for mechanical fixes, and use only the controls that can change the merge decision.

When another playbook's step runs this, test the change and return the evidence and recommendation to that playbook for its decision on publication.

When a skill needs a rubric for subjective criteria, supply only the criterion and calibration guidance in **Frame** and leave the judging to that skill.

**Non-negotiables for blinding:**

- No `eval`, `test`, `judge`, `experiment`, `rubric`, `score`, `compare`, `benchmark`, `candidate`, or `arena` in any directory, file, or prompt the candidate sees.
- The candidate prompt looks like an organic user request. State the goal, not the meta.
- No chain-eliciting cues. Don't ask the candidate to list which skills, principles, or files they applied. Ask for design notes generally and grade chain-following from code shape, not self-report.
- Sanitize directory and slug names. Use project-shaped names a user might pick.
- Don't tell the candidate other candidates exist.
- The judge can know it's judging but sees outputs by sanitized label only, never by model name.
- Comparing two variants: one judge scores both sets in a single pass on one scale, blind to which set each output came from. For pairwise judging, swap A/B order across two passes (count order flips as ties) to cancel position bias, and check whether winners are simply longer (verbosity bias).

**Steps:**

1. **Frame and preregister.** Freeze the variants, tasks, grading checks, exclusion rule, and promote threshold before running. State what variant is under test and what behavior counts as success. Pair the variant against an unmodified control arm on identical `(task, model)` cells. Add a negative-control task when the edit could over-trigger or bloat unrelated work. For multi-part edits, run an ablation (minimal subset or leave-one-out) so dead clauses do not ride along. Define deterministic behavioral checks first. Write a rubric (3-6 concrete criteria) only for subjective dimensions a judge must score. For each rubric criterion, give a passing behavior, a failing behavior, and the evidence or measurement that distinguishes them.
   - Check subjective judges against independently labeled examples, with effort proportional to the decision. If calibration is unavailable, label the verdict uncalibrated and limit the recommendation to the available evidence.
   - Hold the checks, rubric, and calibration examples back from candidates.
2. **Set up sanitized environments.** Per-candidate working dir with the variant in place. Plant any context an organic task would have: a project skeleton, the skills the candidate would naturally read.
3. **Author organic prompts.** Use what a user would type. No leakage of what's being measured. Pilot the baseline once to rule out ceiling or floor effects before scaling up.
4. **Spawn N parallel candidates** for the arms planned in Frame. Use $arena to spawn the planned arms. Each works in its own sanitized dir with the same prompt per `(task, model)` cell. Run `k >= 2` independent trials per cell when stochastic variance could flip the verdict, report spread or `pass^k`, and call gaps inside noise inconclusive.
5. **Grade deterministically first, then spawn one blinded judge** on a different model family or tier. Skip the judge when deterministic checks decide the outcome. Use $arena to select and spawn the judge. Judge sees outputs by sanitized label and the subjective rubric only, never a model name.
6. **Verify manipulation adherence and zero contamination from transcripts, not self-report.** Read each candidate's local transcript from this workspace's session store. Locate it per [transcripts](../../anyharness/references/transcripts.md). Do not read other workspaces' stores. That crosses workspace boundaries and reads private chats from unrelated projects. Verify exposure by a file read or confirmed full-body harness injection. A listing alone is insufficient. Flag leaks from sibling variants, other runs, or Git history. If history matters, give both arms identical task history stripped of variant clues. Grade chain-following from verified exposure and the resulting work, never from self-report. When dropouts or non-adherence occur, report intention-to-treat totals over all assigned runs before any per-protocol slice.
7. **Read every candidate output yourself** end to end. Compare to the judge's verdict. Disagreement means a model is biased or the rubric is ambiguous. When output quality is human-read prose or judgment, include blinded baseline-vs-variant pairs so the operator can judge quality directly. Synthesize. Account for each planned dimension as measured, partially measured, or unmeasured, per $principle-prove-it-works. A missing measurement is not a pass, per $principle-explain-the-number.

**Reply:** variant under test, checks and rubric, per-candidate notes, judge's verdict (if run), blinded pairs (when prose or judgment matters), your synthesis, and a recommendation for whether to promote, trim, or reject the variant.
