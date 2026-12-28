### Research

**You own the decision's evidence.** Use for external, domain, or dependency questions whose answer informs a decision. For current code behavior, use [Investigation](investigation.md). For historical motivation, run $why. No PR for the research answer itself.

When another playbook's step runs this, record the evidence and its limits on that step's existing worklist item. Add no worklist items for the Research steps below. Leave the decision and implementation to the calling playbook.

1. **Framed.** The question, the freshness it needs, the evidence that would answer it, and the stopping point are written down. Answer a single lookup directly. Only when separate readers would help, use $swarm to split independent domains.
2. **Sourced.** Every material claim cites a primary source at the place it appears, with its version, date, and conditions. When the user asks for an independent reading, spawn @trail-reviewer@trail-reviewer for it, following the brief order in [delegation](../references/delegation.md) with `--read-only`. Read primary sources before relying on summaries. Check the relevant version, date, and conditions. State limits that could change the decision. Count independent observations, not pages that repeat one origin.
3. **Challenged.** The conclusion has survived a search for evidence that could overturn it, and the contradictions and unknowns are still on the page. Preserve contradictions and unknowns using the confidence and contradiction guidance in [Why's epistemics reference](../../why/references/epistemics.md). A failed lookup or missing metadata does not establish that a capability is absent. Support a negative claim with an explicit statement or a check that could disprove it, and name its scope.
4. **Settled.** The findings answer the framed question, or the remaining gap and what would close it are named. Compare findings against the framed question. Resolve conflicts where the evidence permits. Report any that remain. Stop when the evidence answers the decision or further progress needs unavailable evidence.
5. **Written.** The reader can make the decision from the brief alone. Give the answer or recommendation, supporting sources, tradeoffs, and material uncertainties. Keep facts distinct from inference. Clean the brief with $unslop. When later work needs a saved brief, default to `.audit/<task-slug>/research.md` under [working records](../../anyharness/references/task-records.md).

**Reply:** the decision, evidence, limits, and brief path when saved.
