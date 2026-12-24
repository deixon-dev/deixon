---- MODULE Bad ----
\* Catalogue example, reentrant-resource-lifecycle, with a deliberate flaw: the reentrant Reset
\* clears the in-flight item without cancelling it, so the item is dropped (assigned but neither
\* delivered nor cancelled).
EXTENDS Naturals, FiniteSets

CONSTANT N, M

Workers == 1..(2*N)
Items == 1..M

VARIABLES live, assigned, delivered, cancelled, pos, inflight
vars == <<live, assigned, delivered, cancelled, pos, inflight>>

Init == /\ live = {1}
        /\ assigned = [i \in Items |-> 0]
        /\ delivered = [i \in Items |-> 0]
        /\ cancelled = [i \in Items |-> 0]
        /\ pos = 0
        /\ inflight = 0

\* Assign the next item to the pool (put it in flight).
Assign == /\ inflight = 0
          /\ pos < M
          /\ assigned' = [assigned EXCEPT ![pos + 1] = 1]
          /\ inflight' = pos + 1
          /\ UNCHANGED <<live, delivered, cancelled, pos>>

\* Deliver the in-flight item (at most once); it stays in flight until Advance resolves it.
Deliver == /\ inflight # 0
           /\ delivered[inflight] = 0
           /\ delivered' = [delivered EXCEPT ![inflight] = @ + 1]
           /\ UNCHANGED <<live, assigned, cancelled, pos, inflight>>

\* Resolve the delivered in-flight item and move on.
Advance == /\ inflight # 0
           /\ delivered[inflight] = 1
           /\ pos' = inflight
           /\ inflight' = 0
           /\ UNCHANGED <<live, assigned, delivered, cancelled>>

\* A reentrant Reset clears the in-flight item without cancelling it: the item is dropped.
Cancel == /\ inflight # 0
          \* FLAW: no cancelled' update -- the reset drops the in-flight item instead of cancelling it.
          /\ inflight' = 0
          /\ UNCHANGED <<live, assigned, delivered, cancelled, pos>>

\* Grow the fleet, only while under the configured bound.
Spawn == /\ Cardinality(live) < N
         /\ live' = live \cup {Cardinality(live) + 1}
         /\ UNCHANGED <<assigned, delivered, cancelled, pos, inflight>>

\* @saturation
Done == /\ inflight = 0
        /\ pos = M
        /\ UNCHANGED vars

Next == Assign \/ Deliver \/ Advance \/ Cancel \/ Spawn \/ Done
Spec == Init /\ [][Next]_vars

TypeOK == /\ live \in SUBSET Workers
          /\ assigned \in [Items -> 0..1]
          /\ delivered \in [Items -> 0..2]
          /\ cancelled \in [Items -> 0..1]
          /\ pos \in 0..M
          /\ inflight \in 0..M

\* Template: PoolCardinality == Cardinality(<Workers>) <= <Configured>
PoolCardinality == Cardinality(live) <= N
\* Template: NoDuplicateDelivery == \A i \in <Items> : <TimesDelivered>(i) <= 1
NoDuplicateDelivery == \A i \in Items : delivered[i] <= 1
\* Template: NoLostItem == \A i \in <Items> : <Assigned>(i) => <Delivered>(i) \/ <Cancelled>(i)
\* No assignment disappears silently.
NoLostItem == \A i \in Items : (assigned[i] = 1 /\ inflight # i) => delivered[i] = 1 \/ cancelled[i] = 1
====
