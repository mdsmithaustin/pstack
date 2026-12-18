--------------------------- MODULE Workshop ---------------------------
EXTENDS Naturals
CONSTANTS Limit, Fault
VARIABLE w

\* One decision, one team objection and optional Spec staging.
\* A fresh key is minted on a saved change, including a notes-only save.
\* Prose can return to identical content. Its generation cannot go backwards.
Init == w = [key |-> 0, prose |-> 0, picked |-> FALSE, pickAt |-> 0,
             flow |-> "idle", request |-> 0, received |-> <<0,0>>,
             finding |-> "none", basis |-> "none",
             objection |-> FALSE, raised |-> FALSE, packet |-> "none",
             atReturn |-> "idle", recAt |-> 0]

Idle == w.flow = "idle"
Writable == w.key < Limit
Basis == <<w.prose % 2, w.picked>>
Outdated == w.finding = "decision" /\ w.basis # Basis
Brief == <<w.key, w.prose, w.picked, w.finding, Outdated, w.objection>>
Save(x) == [x EXCEPT !.key = w.key + 1, !.flow = "idle",
                    !.packet = IF Fault = "retain" THEN w.packet ELSE "none"]

Pick == Idle /\ w' = [w EXCEPT !.flow = "local"]
Submit == w.flow = "local" /\ w' = [w EXCEPT !.flow = "proposal"]
Keep == /\ w.flow = "proposal" /\ Writable
        /\ w' = Save([w EXCEPT !.picked = TRUE, !.pickAt = w.prose])
Reject == /\ w.flow \in {"local","proposal","staged"}
          /\ w' = [w EXCEPT !.flow = "idle", !.objection = w.objection /\ Fault # "lose"]
Ask == Idle /\ w.request < 2 /\ w' = [w EXCEPT !.flow = "asking", !.request = @ + 1]
Reply == /\ w.request > 0
         /\ \E id \in 1..w.request :
             IF (w.flow = "asking" /\ id = w.request) \/ Fault = "reply"
             THEN w' = [w EXCEPT !.received = <<id, IF w.flow = "asking" THEN w.request ELSE 0>>,
                                  !.flow = "idle"]
             ELSE UNCHANGED w
Record == /\ Idle /\ Writable
          /\ \E outcome \in {"decision","open"} :
               w' = Save([w EXCEPT !.finding = outcome, !.basis = Basis, !.recAt = w.prose])
BringObjection == /\ Idle /\ Writable /\ ~w.objection
                  /\ w' = Save([w EXCEPT !.objection = TRUE, !.raised = TRUE])

\* Staging is a local edit. Only saving it changes the brief.
StageSpec == Idle /\ w' = [w EXCEPT !.flow = "staged"]
Edit == /\ w.flow \in {"idle","staged"} /\ Writable
        /\ w' = Save([w EXCEPT !.prose = @ + 1, !.picked = w.picked /\ Fault = "pick"])
Return == /\ Idle \/ Fault = "pending"
          /\ w' = [w EXCEPT !.packet = IF Fault = "leak" /\ w.received[1] > 0
                                THEN <<Brief, w.received>> ELSE Brief,
                          !.atReturn = w.flow]

Next == Pick \/ Submit \/ Keep \/ Reject \/ Ask \/ Reply \/ Record
        \/ BringObjection \/ StageSpec \/ Edit \/ Return

FreshPick == w.picked => w.pickAt = w.prose
CurrentPacket == w.packet = "none" \/ w.packet = Brief
Dissent == w.raised => w.objection
RequestIdentity == w.received[1] = w.received[2]
ReviewOnly == w.atReturn = "idle"

\* Asking TLC to refute these yields short positive traces for runtime replay.
NoRoundTrip == ~(w.packet # "none" /\ w.picked /\ w.objection /\ w.finding = "decision" /\ ~Outdated)
NoRecheck == ~(w.packet # "none" /\ Outdated /\ w.prose > 0 /\ w.key = 2)
NoRematch == ~(w.packet # "none" /\ w.finding = "decision" /\ ~Outdated /\ w.prose = w.recAt + 2)
=======================================================================
