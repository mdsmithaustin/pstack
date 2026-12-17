------------------------ MODULE Readback ------------------------
EXTENDS Naturals, FiniteSets
CONSTANT Fault
VARIABLE r

\* The digest is represented by revision and the identities of all
\* received reviewers. The app additionally hashes their exact wording.
Init == r = [revision |-> 1, voices |-> {}, alignment |-> 0, caller |-> 0,
             seen |-> {}, received |-> {}, owner |-> "feature"]
LateReview == \E who \in {"support", "press"} \ r.voices :
              r' = [r EXCEPT !.voices = @ \cup {who},
                       !.alignment = IF Fault = "late" THEN @ ELSE 0,
                       !.caller = IF Fault = "retain" THEN @ ELSE 0]
Review == /\ r.alignment = 0
          /\ \E snapshot \in SUBSET r.voices :
                /\ (snapshot = r.voices \/ Fault = "stale")
                /\ r' = [r EXCEPT !.alignment = r.revision, !.seen = snapshot]
Return == /\ r.caller = 0 /\ (r.alignment = r.revision \/ Fault = "early")
          /\ r' = [r EXCEPT !.caller = r.revision, !.received = r.voices,
                      !.owner = IF Fault = "route" THEN "incident" ELSE @]
Revise == /\ r.revision = 1
          /\ r' = [r EXCEPT !.revision = 2, !.voices = {}, !.alignment = 0,
                       !.caller = IF Fault = "replay" THEN @ ELSE 0]
Stop == r.caller = r.revision /\ UNCHANGED r
Next == LateReview \/ Review \/ Return \/ Revise \/ Stop
EvidenceCurrent == r.alignment # 0 => r.seen = r.voices
CallerCurrent == r.caller # 0 => (r.alignment = r.revision /\ r.caller = r.revision /\ r.received = r.voices)
SameOwner == r.owner = "feature"
NoLateRecovery == ~(r.caller = 2 /\ Cardinality(r.voices) = 2)
================================================================
