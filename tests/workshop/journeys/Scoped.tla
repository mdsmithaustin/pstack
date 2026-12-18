----------------------------- MODULE Scoped -----------------------------
EXTENDS Naturals
CONSTANTS Limit, Fault
VARIABLE s

\* Q1 belongs to Access. Display contains Q2 (requires Q1), Q3 (requires
\* Q2) and independent Q4. Q5 covers the whole brief. All start answered.
All == 1..5
Init == s = [access |-> 0, display |-> 0, prompt |-> 0,
             picks |-> All, ballots |-> All, confirmed |-> [i \in All |-> 0]]

\* Independent oracle: count revisions of everything each answer rests on.
Basis(i) == CASE i = 1 -> s.access + s.prompt
              [] i \in {2,3} -> s.access + s.prompt + s.display
              [] i = 4 -> s.display
              [] i = 5 -> s.access + s.display
Valid == {i \in All : s.confirmed[i] = Basis(i)}
CurrentAnswers == s.picks \subseteq Valid
KeepUnrelated == Valid \subseteq s.picks
\* Only the original ballots are tracked. Reconfirming never renews them.
CurrentBallots == s.ballots = {i \in All : Basis(i) = 0}

Writable == s.access + s.display + s.prompt < Limit
Cascade(direct) ==
    LET first == IF 1 \in direct THEN direct \cup {2} ELSE direct
    IN IF 2 \in first /\ Fault # "shallow" THEN first \cup {3} ELSE first
Whole == IF Fault = "global" THEN {} ELSE {5}

EditAccess == /\ Writable
              /\ s' = [s EXCEPT !.access = @ + 1, !.ballots = @ \ {1,2,3,5},
                        !.picks = IF Fault = "reset" THEN {}
                                  ELSE IF Fault = "restore" /\ s.access = 1 THEN @ \cup {1}
                                  ELSE @ \ Cascade({1} \cup Whole)]
EditDisplay == /\ Writable
               /\ s' = [s EXCEPT !.display = @ + 1, !.ballots = @ \ {2,3,4,5},
                         !.picks = @ \ Cascade({2,3,4} \cup Whole)]
Reframe == /\ Writable
           /\ s' = [s EXCEPT !.prompt = @ + 1,
                      !.ballots = @ \ (IF Fault = "ballot" THEN {1,2} ELSE {1,2,3}),
                      !.picks = @ \ (IF Fault = "prompt" THEN {1} ELSE Cascade({1}))]
ConfirmAccess == /\ 1 \notin s.picks
                 /\ s' = [s EXCEPT !.picks = @ \cup {1}, !.confirmed[1] = Basis(1)]
ConfirmAll == /\ s.picks # All
              /\ s' = [s EXCEPT !.picks = All, !.confirmed = [i \in All |-> Basis(i)]]
Stop == ~Writable /\ s.picks = All /\ UNCHANGED s
Next == EditAccess \/ EditDisplay \/ Reframe \/ ConfirmAccess \/ ConfirmAll \/ Stop

NoReconfirmedParent == ~(s.prompt = 1 /\ s.access + s.display = 0 /\ s.picks = {1,4,5})
NoScopedRecovery == ~(s.access = 2 /\ s.display = 1 /\ s.picks = All)
=========================================================================
