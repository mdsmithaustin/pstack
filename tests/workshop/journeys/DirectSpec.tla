----------------------- MODULE DirectSpec -----------------------
CONSTANT Fault
VARIABLES body, phase, seen, prior, receipt
Writers == {"a", "b"}
Init == /\ body = "initial"
        /\ phase = [i \in Writers |-> "ready"]
        /\ seen = [i \in Writers |-> ""]
        /\ prior = seen /\ receipt = seen

Preview(i) == /\ phase[i] = "ready"
              /\ seen' = [seen EXCEPT ![i] = body]
              /\ phase' = [phase EXCEPT ![i] = "preview"]
              /\ UNCHANGED <<body, prior, receipt>>
Read(i) == /\ phase[i] = "preview"
           /\ phase' = [phase EXCEPT ![i] = IF body = seen[i] THEN "writing" ELSE "conflict"]
           /\ UNCHANGED <<body, seen, prior, receipt>>

\* A teammate or the other writer may act between Read and Apply.
\* Atomic pattern matching and replacement is a provider assumption.
Apply(i) == /\ phase[i] = "writing"
            /\ LET ok == body = seen[i] \/ Fault = "blind" IN
               /\ body' = IF ok THEN i ELSE body
               /\ prior' = [prior EXCEPT ![i] = IF ok THEN body ELSE ""]
               /\ phase' = [phase EXCEPT ![i] = IF ok THEN "checking" ELSE "conflict"]
            /\ UNCHANGED <<seen, receipt>>
Verify(i) == /\ phase[i] = "checking"
             /\ \E result \in {body, "lost"} :
                 /\ receipt' = [receipt EXCEPT ![i] = result]
                 /\ phase' = [phase EXCEPT ![i] =
                      IF result = i \/ Fault = "assume" THEN "verified" ELSE "uncertain"]
             /\ UNCHANGED <<body, seen, prior>>
Team == /\ body' = "team"
        /\ UNCHANGED <<phase, seen, prior, receipt>>
Next == Team \/ (\E i \in Writers : Preview(i) \/ Read(i) \/ Apply(i) \/ Verify(i))
AppliedOnMatch == \A i \in Writers : prior[i] = "" \/ prior[i] = seen[i]
ReceiptVerified == \A i \in Writers : phase[i] = "verified" => receipt[i] = i
================================================================
