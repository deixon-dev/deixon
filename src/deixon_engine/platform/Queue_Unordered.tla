----------------------------- MODULE Queue_Unordered -----------------------------
\* Platform module: a queue that may hand messages to consumers in
\* any order (several partitions, competing consumers, SQS standard queues).
\*
\* Trust statement: assumes every published message is eventually available to take;
\* promises nothing about order. Stronger sibling: Queue_OrderedPerPartition (same
\* operators; only the oldest message can be taken).
EXTENDS Naturals, Sequences

CONSTANTS OMsgs, MaxLen

VARIABLES oq

OQueueVars == <<oq>>

OQueueTypeOK == /\ oq \in Seq(OMsgs)
                /\ Len(oq) <= MaxLen

OQueueInit == oq = <<>>

OQueuePublish(m) == /\ Len(oq) < MaxLen
                    /\ oq' = Append(oq, m)

\* Any queued message can be taken.
OQueueTake(m) == \E i \in 1..Len(oq) :
                    /\ oq[i] = m
                    /\ oq' = [j \in 1..(Len(oq) - 1) |-> IF j < i THEN oq[j] ELSE oq[j + 1]]
=============================================================================
