---------------------------- MODULE Round ----------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLE r
Init == r = [answers |-> [i \in 1..2 |-> 0], view |-> 0, requested |-> FALSE,
             reviewing |-> FALSE, sent |-> [i \in 1..2 |-> 0], edited |-> FALSE]
Complete(a) == \A i \in 1..2 : a[i] # 0
Save == /\ ~r.reviewing
        /\ \E i \in 1..2, v \in 1..2 :
             LET next == [r.answers EXCEPT ![i] = v] IN
             /\ r.answers[i] # v
             /\ r' = [r EXCEPT !.answers = next,
                         !.edited = @ \/ Complete(r.answers),
                         !.reviewing = Fault = "auto" /\ Complete(next)]
Explore == /\ ~r.reviewing
           /\ r' = [r EXCEPT !.view = 1 - @,
                       !.reviewing = Fault = "explore" /\ Complete(r.answers)]
Advance == /\ ~r.reviewing /\ (\E i \in 1..2 : r.answers[i] # 0)
           /\ r' = [r EXCEPT !.requested = TRUE, !.reviewing = TRUE,
                       !.sent = IF Fault = "old" /\ r.edited THEN @ ELSE r.answers]
Next == Save \/ Explore \/ Advance
Intentional == r.reviewing => r.requested
Latest == r.requested => r.sent = r.answers
NoPartialRound == ~(r.requested /\ ~Complete(r.answers))
NoEditedRound == ~(r.edited /\ r.requested /\ r.view = 1)
======================================================================
