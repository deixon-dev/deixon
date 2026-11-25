------------------------------- MODULE OutOfOrder -------------------------------
\* Probe: a producer publishes a, then b; a consumer takes both.
\* Queue_Unordered admits b before a; Queue_OrderedPerPartition excludes it.
EXTENDS Naturals, Sequences

VARIABLES oq, published, consumed

Q == INSTANCE Queue_Unordered WITH OMsgs <- {"a", "b"}, MaxLen <- 2

vars == <<oq, published, consumed>>

TypeOK == /\ Q!OQueueTypeOK
          /\ published \in Seq({"a", "b"}) /\ Len(published) <= 2
          /\ consumed \in Seq({"a", "b"}) /\ Len(consumed) <= 2

Init == /\ Q!OQueueInit
        /\ published = <<>>
        /\ consumed = <<>>

PublishA == /\ published = <<>>
            /\ Q!OQueuePublish("a")
            /\ published' = <<"a">>
            /\ UNCHANGED consumed

PublishB == /\ published = <<"a">>
            /\ Q!OQueuePublish("b")
            /\ published' = <<"a", "b">>
            /\ UNCHANGED consumed

Take == \E m \in {"a", "b"} :
           /\ Q!OQueueTake(m)
           /\ consumed' = Append(consumed, m)
           /\ UNCHANGED published

\* @saturation
Done == /\ Len(consumed) = 2
        /\ UNCHANGED vars

Next == PublishA \/ PublishB \/ Take \/ Done

Spec == Init /\ [][Next]_vars

\* Messages are consumed in the order they were published.
InPublishOrder == consumed = SubSeq(published, 1, Len(consumed))
=============================================================================
