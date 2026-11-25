--------------------------- MODULE DuplicateDelivery ---------------------------
\* Probe: a consumer processes a message on receipt and acknowledges it afterwards.
\* Queue_AtLeastOnce admits processing it twice; Queue_AtMostOnce excludes that.
EXTENDS Naturals

CONSTANTS MaxTimeouts

VARIABLES queued, inflight, processed, timeouts

Q == INSTANCE Queue_AtLeastOnce WITH Msgs <- {"m"}

vars == <<queued, inflight, processed, timeouts>>

TypeOK == /\ Q!QueueTypeOK
          /\ processed \in [{"m"} -> 0..(MaxTimeouts + 1)]
          /\ timeouts \in 0..MaxTimeouts

Init == /\ Q!QueueInit({"m"})
        /\ processed = [m \in {"m"} |-> 0]
        /\ timeouts = 0

\* The side effect happens on receipt.
Receive(m) == /\ Q!QueueDeliver(m)
              /\ processed' = [processed EXCEPT ![m] = @ + 1]
              /\ UNCHANGED timeouts

Ack(m) == /\ Q!QueueAck(m)
          /\ UNCHANGED <<processed, timeouts>>

\* @bound MaxTimeouts timeouts
Timeout(m) == /\ timeouts < MaxTimeouts
              /\ Q!QueueTimeout(m)
              /\ timeouts' = timeouts + 1
              /\ UNCHANGED processed

\* @saturation
Done == /\ queued = {}
        /\ inflight = {}
        /\ UNCHANGED vars

Next == \/ \E m \in {"m"} : Receive(m) \/ Ack(m) \/ Timeout(m)
        \/ Done

Spec == Init /\ [][Next]_vars

\* No message's side effect happens twice.
ProcessedAtMostOnce == \A m \in {"m"} : processed[m] <= 1
=============================================================================
