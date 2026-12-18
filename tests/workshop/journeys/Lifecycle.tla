--------------------------- MODULE Lifecycle ---------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLE s

\* The caller owns everything after the return. These are modeled grants,
\* never instructions to perform external actions. The model follows the
\* code-change branch only when an independent implementation grant exists.
Init == /\ s \in {[stage |-> "mode", baseline |-> b, evidence |-> FALSE,
                 blocker |-> TRUE, visual |-> FALSE, voted |-> FALSE,
                 packet |-> "none", key |-> 1, reviewed |-> 0, accepted |-> 0,
                 build |-> 0, proven |-> 0, publish |-> 0, merge |-> 0,
                 origin |-> c, owner |-> c] :
                 b \in {"new","existing","mixed"},
                 c \in {"feature","bug","investigation","plan"}}
Advance(a,b) == s.stage = a /\ s' = [s EXCEPT !.stage = b]
Align == Advance("mode","alignment")
Working == s.stage = "alignment"
OpenVisual == Working /\ ~s.visual /\ s' = [s EXCEPT !.visual = TRUE]
Resolve == Working /\ s' = [s EXCEPT !.blocker = FALSE]
Evidence == Working /\ s' = [s EXCEPT !.evidence = TRUE]
UnanimousPoll == /\ Working /\ s.visual /\ ~s.voted
                 /\ s' = [s EXCEPT !.voted = TRUE,
                           !.accepted = IF Fault = "vote" THEN s.key ELSE @]

\* A blocking decision, an out-of-scope question and a delegated choice are distinct.
Brief == [key |-> s.key, blocker |-> s.blocker, later |-> "open", layout |-> "delegated"]
Return == /\ Working
          /\ s' = [s EXCEPT !.stage = IF Fault = "skip" THEN "caller" ELSE "checking",
                    !.packet = CASE Fault = "delegate" -> [Brief EXCEPT !.layout = "agreed"]
                                 [] Fault = "later" -> [Brief EXCEPT !.later = "closed"]
                                 [] OTHER -> Brief,
                    !.owner = IF Fault = "route" THEN "feature" ELSE @]
Pause == Advance("checking","paused")
Resume == Advance("paused","alignment")
Verify == /\ s.stage = "checking" /\ (~s.blocker \/ Fault = "gap")
          /\ (s.baseline = "new" \/ s.evidence \/ Fault = "baseline")
          /\ s' = [s EXCEPT !.stage = "owner", !.reviewed = s.key]
Rework == Advance("checking","alignment")
Accept == /\ s.stage = "owner"
          /\ s' = [s EXCEPT !.stage = "caller", !.accepted = s.key]
Revise == /\ s.key = 1 /\ s.stage \notin {"mode","alignment","merged"}
          /\ s' = [s EXCEPT !.stage = "alignment", !.key = 2, !.voted = FALSE,
                   !.blocker = TRUE, !.evidence = FALSE]
NotesOnlySave == /\ s.key = 1 /\ s.stage = "caller"
                 /\ s' = [s EXCEPT !.key = 2,
                            !.stage = IF Fault = "renew" THEN @ ELSE "alignment"]
Plan == Advance("caller","planned")
GrantBuild == s.stage = "planned" /\ s' = [s EXCEPT !.build = s.key]
Build == (s.build = s.key \/ Fault = "auto" \/ (Fault = "reuse" /\ s.build > 0)) /\ Advance("planned","built")
Repair == Advance("built","planned")
Prove == /\ s.stage = "built"
         /\ s' = [s EXCEPT !.stage = "proven", !.proven = s.key]
GrantPublish == s.stage = "proven" /\ s' = [s EXCEPT !.publish = s.key]
Publish == (s.publish = s.key \/ Fault = "push") /\ Advance("proven","published")
GrantMerge == s.stage = "published" /\ s' = [s EXCEPT !.merge = s.key]
Merge == (s.merge = s.key \/ Fault = "land") /\ Advance("published","merged")
Stop == s.stage \in {"caller","planned","proven","published","merged"} /\ UNCHANGED s

Next == Align \/ OpenVisual \/ Resolve \/ Evidence \/ UnanimousPoll \/ Return
        \/ Pause \/ Resume \/ Verify \/ Rework \/ Accept
        \/ Revise \/ NotesOnlySave \/ Plan \/ GrantBuild \/ Build \/ Repair \/ Prove \/ GrantPublish
        \/ Publish \/ GrantMerge \/ Merge \/ Stop

OwnerPreserved == s.owner = s.origin
EvidenceFirst == s.reviewed = s.key => (s.baseline = "new" \/ s.evidence)
NoOpenGap == s.reviewed = s.key => ~s.blocker
BriefPreserved == s.stage \in {"checking","paused","owner"} => s.packet = Brief
AwaitingConsent == s.stage \in {"alignment","checking","paused","owner"} => s.accepted # s.key
Accepted == s.stage \in {"caller","planned","built","proven","published","merged"}
            => (s.accepted = s.key /\ s.reviewed = s.key)
MayBuild == s.stage \in {"built","proven","published","merged"} => s.build = s.key
MayPublish == s.stage \in {"published","merged"} => s.proven = s.key /\ s.publish = s.key
MayMerge == s.stage = "merged" => s.merge = s.key
NoChatAgreement == ~(s.stage = "caller" /\ ~s.visual /\ s.packet.later = "open")
NoPausedReturn == ~(s.stage = "paused" /\ s.blocker /\ ~s.visual)
NoAdvisoryPoll == ~(s.stage = "paused" /\ s.voted /\ s.blocker)
NoSecondMerge == ~(s.stage = "merged" /\ s.visual /\ s.key = 2 /\ s.baseline = "mixed")
========================================================================
