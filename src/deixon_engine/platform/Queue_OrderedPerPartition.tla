------------------------- MODULE Queue_OrderedPerPartition -------------------------
\* Platform module: one partition of a log (Kafka, Kinesis, a FIFO
\* queue group) consumed in order.
\*
\* Trust statement: assumes the broker keeps publish order within a partition and that
\* one consumer reads the partition at a time. Models a single partition; messages in
\* different partitions are unordered (use Queue_Unordered for them). The stronger
\* sibling of Queue_Unordered, with the same operators.
EXTENDS Naturals, Sequences

CONSTANTS OMsgs, MaxLen

VARIABLES oq

OQueueVars == <<oq>>

OQueueTypeOK == /\ oq \in Seq(OMsgs)
                /\ Len(oq) <= MaxLen

OQueueInit == oq = <<>>

OQueuePublish(m) == /\ Len(oq) < MaxLen
                    /\ oq' = Append(oq, m)

\* Only the oldest message can be taken.
OQueueTake(m) == /\ oq # <<>>
                 /\ Head(oq) = m
                 /\ oq' = Tail(oq)
=============================================================================
