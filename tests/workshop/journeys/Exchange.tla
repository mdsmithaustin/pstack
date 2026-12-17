--------------------------- MODULE Exchange ---------------------------
EXTENDS Naturals
CONSTANT Fault
VARIABLE x

\* Equality classes for local and remote content. Remote versions are
\* deliberately not assumed: a teammate can restore identical Markdown.
Init == x = [phase |-> "idle", key |-> 0, remote |-> 0,
             seen |-> 0, base |-> 0, checks |-> 0, atCheck |-> 0,
             keyAtCheck |-> 0, keyAtReceipt |-> 0, received |-> 0,
             proposal |-> 0, team |-> 0, sourceAtReceipt |-> 0, readOnly |-> FALSE, pending |-> FALSE]

Preview == /\ x.phase \in {"idle","confirmed","preview"}
           /\ ~x.pending
           /\ x' = [x EXCEPT !.phase = "preview", !.checks = 0,
                   !.seen = x.remote, !.base = x.key]
TeamEdit == x' = [x EXCEPT !.remote = 1 - @, !.team = 1 - @]
ReviewEdit == x.phase = "verifying" /\ x' = [x EXCEPT !.proposal = 1 - @]
LocalSave == x.key < 2 /\ x' = [x EXCEPT !.key = @ + 1]
Permission == x' = [x EXCEPT !.readOnly = ~@]
Agent == x' = [x EXCEPT !.pending = ~@]
Compare == /\ (x.phase = "preview" \/ (Fault = "reuse" /\ x.phase = "confirmed"))
           /\ ~x.pending /\ ~x.readOnly
           /\ (x.key = x.base \/ Fault = "key")
           /\ (x.remote = x.seen \/ Fault = "remote")
           /\ x' = [x EXCEPT !.phase = "writing", !.checks = @ + 1,
                     !.keyAtCheck = x.key, !.atCheck = x.remote]
Write == /\ x.phase = "writing" /\ ~x.readOnly
         /\ x' = [x EXCEPT !.phase = "verifying", !.proposal = x.base % 2,
                 !.remote = IF Fault = "overwrite" THEN x.base % 2 ELSE @]
Receipt == /\ x.phase = "verifying"
           /\ x' = [x EXCEPT !.keyAtReceipt = x.key, !.received = x.proposal, !.sourceAtReceipt = x.remote,
                   !.phase = IF ~x.pending /\ (x.key = x.base \/ Fault = "finish")
                              /\ (x.remote = x.seen \/ Fault = "drift")
                              /\ (x.proposal = x.base % 2 \/ Fault = "readback")
                             THEN "confirmed" ELSE "uncertain"]
Lost == x.phase \in {"writing","verifying"} /\ x' = [x EXCEPT !.phase = "uncertain"]
Read == x.phase \notin {"writing","verifying"} /\ x' = [x EXCEPT !.phase = "idle"]
Next == ReviewEdit \/ Preview \/ TeamEdit \/ LocalSave \/ Permission \/ Agent \/ Compare \/ Write \/ Receipt \/ Lost \/ Read
FreshKey == x.checks > 0 => x.keyAtCheck = x.base
Inspected == x.checks > 0 => x.atCheck = x.seen
SingleUse == x.checks <= 1
VerifiedBody == x.phase = "confirmed" => x.received = x.base % 2
VerifiedRevision == x.phase = "confirmed" => x.keyAtReceipt = x.base
SourcePreserved == x.remote = x.team
VerifiedSource == x.phase = "confirmed" => x.sourceAtReceipt = x.seen
=======================================================================
