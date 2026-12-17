--------------------------- MODULE Lifecycle ---------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLE s

\* The caller owns everything after the return. These are modeled grants,
\* never instructions to perform external actions. The model follows the
\* code-change branch only when an independent implementation grant exists.
Init == /\ s \in {[stage |-> "mode", baseline |-> b, evidence |-> FALSE,
                 unknown |-> TRUE, key |-> 1, reviewed |-> 0, accepted |-> 0,
                 build |-> 0, proven |-> 0, publish |-> 0, merge |-> 0,
                 origin |-> c, owner |-> c] :
                 b \in {"new","existing","mixed"},
                 c \in {"feature","bug","investigation","plan"}}
Advance(a,b) == s.stage = a /\ s' = [s EXCEPT !.stage = b]
Align == Advance("mode","alignment")
Workshop == Advance("alignment","workshop")
Resolve == s.stage = "workshop" /\ s' = [s EXCEPT !.unknown = FALSE]
Evidence == s.stage = "workshop" /\ s' = [s EXCEPT !.evidence = TRUE]
Return == /\ s.stage = "workshop"
          /\ s' = [s EXCEPT !.stage = IF Fault = "skip" THEN "caller" ELSE "checking",
                    !.owner = IF Fault = "route" THEN "feature" ELSE @]
Verify == /\ s.stage = "checking" /\ (~s.unknown \/ Fault = "gap")
          /\ (s.baseline = "new" \/ s.evidence \/ Fault = "baseline")
          /\ s' = [s EXCEPT !.stage = "owner", !.reviewed = s.key]
Rework == Advance("checking","workshop")
Accept == /\ s.stage = "owner"
          /\ s' = [s EXCEPT !.stage = "caller", !.accepted = s.key]
Revise == /\ s.key = 1 /\ s.stage \notin {"mode","alignment","merged"}
          /\ s' = [s EXCEPT !.stage = "workshop", !.key = 2,
                   !.unknown = TRUE, !.evidence = FALSE]
NotesOnlySave == /\ s.key = 1 /\ s.stage = "caller"
                 /\ s' = [s EXCEPT !.key = 2,
                            !.stage = IF Fault = "renew" THEN @ ELSE "workshop"]
Plan == Advance("caller","planned")
GrantBuild == s.stage = "planned" /\ s' = [s EXCEPT !.build = s.key]
Build == (s.build = s.key \/ Fault = "auto") /\ Advance("planned","built")
Repair == Advance("built","planned")
Prove == /\ s.stage = "built"
         /\ s' = [s EXCEPT !.stage = "proven", !.proven = s.key]
GrantPublish == s.stage = "proven" /\ s' = [s EXCEPT !.publish = s.key]
Publish == (s.publish = s.key \/ Fault = "push") /\ Advance("proven","published")
GrantMerge == s.stage = "published" /\ s' = [s EXCEPT !.merge = s.key]
Merge == (s.merge = s.key \/ Fault = "land") /\ Advance("published","merged")
Stop == s.stage \in {"caller","planned","proven","published","merged"} /\ UNCHANGED s

Next == Align \/ Workshop \/ Resolve \/ Evidence \/ Return \/ Verify \/ Rework \/ Accept
        \/ Revise \/ NotesOnlySave \/ Plan \/ GrantBuild \/ Build \/ Repair \/ Prove \/ GrantPublish
        \/ Publish \/ GrantMerge \/ Merge \/ Stop

OwnerPreserved == s.owner = s.origin
EvidenceFirst == s.reviewed = s.key => (s.baseline = "new" \/ s.evidence)
NoOpenGap == s.reviewed = s.key => ~s.unknown
Accepted == s.stage \in {"caller","planned","built","proven","published","merged"}
            => (s.accepted = s.key /\ s.reviewed = s.key)
MayBuild == s.stage \in {"built","proven","published","merged"} => s.build = s.key
MayPublish == s.stage \in {"published","merged"} => s.proven = s.key /\ s.publish = s.key
MayMerge == s.stage = "merged" => s.merge = s.key
NoSecondMerge == ~(s.stage = "merged" /\ s.key = 2 /\ s.baseline = "mixed")
========================================================================
