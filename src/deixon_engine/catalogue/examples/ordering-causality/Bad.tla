---- MODULE Bad ----
\* Catalogue example, ordering-causality, with a deliberate flaw: a producer publishes N events for one key, each caused
\* by the one before it (created, then updated, ...); a consumer applies them. The channel
\* guarantees per-key order, so the consumer always takes the oldest event in flight.
EXTENDS Naturals

CONSTANT N

Events == 1..N

VARIABLES sent, inflight, applied
vars == <<sent, inflight, applied>>

Init == sent = 0 /\ inflight = {} /\ applied = {}

Publish == /\ sent < N
           /\ sent' = sent + 1
           /\ inflight' = inflight \cup {sent + 1}
           /\ UNCHANGED applied

\* FLAW: the channel has no ordering guarantee (events for one key spread over partitions),
\* so any event in flight may be delivered first: the guard "\A f \in inflight : e <= f" is gone.
Deliver(e) == /\ e \in inflight
              /\ inflight' = inflight \ {e}
              /\ applied' = applied \cup {e}
              /\ UNCHANGED sent

\* @saturation
Done == sent = N /\ inflight = {} /\ UNCHANGED vars

Next == Publish \/ (\E e \in Events : Deliver(e)) \/ Done

Spec == Init /\ [][Next]_vars

TypeOK == /\ sent \in 0..N
          /\ inflight \subseteq Events
          /\ applied \subseteq Events

CausedBy(e2, e1) == e2 = e1 + 1
Applied(e) == e \in applied

\* Template: CausalOrder == \A e1, e2 \in <Events> : <CausedBy>(e2, e1) /\ <Applied>(e2) => <Applied>(e1)
\* An effect is never applied before its cause.
CausalOrder == \A e1, e2 \in Events : CausedBy(e2, e1) /\ Applied(e2) => Applied(e1)
====
