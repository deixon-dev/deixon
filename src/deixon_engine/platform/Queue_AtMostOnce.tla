---------------------------- MODULE Queue_AtMostOnce ----------------------------
\* Platform module: a queue that acknowledges on delivery; a message
\* whose consumer fails is gone.
\*
\* Trust statement: assumes the queue never delivers a message twice. Same operators as
\* Queue_AtLeastOnce; QueueTimeout drops the message instead of requeueing it, so a
\* consumer failure loses it. Stronger than Queue_AtLeastOnce for duplicates only.
EXTENDS Naturals

CONSTANTS Msgs

VARIABLES queued, inflight

QueueVars == <<queued, inflight>>

QueueTypeOK == /\ queued \subseteq Msgs
               /\ inflight \subseteq Msgs

QueueInit(ms) == /\ queued = ms
                 /\ inflight = {}

QueueDeliver(m) == /\ m \in queued
                   /\ queued' = queued \ {m}
                   /\ inflight' = inflight \cup {m}

QueueAck(m) == /\ m \in inflight
                /\ inflight' = inflight \ {m}
                /\ UNCHANGED queued

\* The consumer failed: the message is lost, never redelivered.
QueueTimeout(m) == /\ m \in inflight
                    /\ inflight' = inflight \ {m}
                    /\ UNCHANGED queued
=============================================================================
