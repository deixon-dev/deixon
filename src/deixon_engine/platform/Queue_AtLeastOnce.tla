---------------------------- MODULE Queue_AtLeastOnce ----------------------------
\* Platform module: a queue that redelivers a message whose consumer
\* did not acknowledge it (consumer crash, visibility timeout, rebalance).
\*
\* Trust statement: assumes a message is never lost once published and that an
\* acknowledged message is never delivered again. A message delivered but not yet
\* acknowledged may be delivered again, so a consumer can process it twice.
\* Stronger sibling for duplicates: Queue_AtMostOnce (same operators; an unacknowledged
\* message is dropped, not redelivered — no duplicates, but messages can be lost).
EXTENDS Naturals

CONSTANTS Msgs

VARIABLES queued, inflight

QueueVars == <<queued, inflight>>

QueueTypeOK == /\ queued \subseteq Msgs
               /\ inflight \subseteq Msgs

QueueInit(ms) == /\ queued = ms
                 /\ inflight = {}

\* Hand m to a consumer.
QueueDeliver(m) == /\ m \in queued
                   /\ queued' = queued \ {m}
                   /\ inflight' = inflight \cup {m}

QueueAck(m) == /\ m \in inflight
                /\ inflight' = inflight \ {m}
                /\ UNCHANGED queued

\* The consumer did not acknowledge in time: m goes back on the queue.
QueueTimeout(m) == /\ m \in inflight
                    /\ inflight' = inflight \ {m}
                    /\ queued' = queued \cup {m}
=============================================================================
