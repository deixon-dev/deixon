---- MODULE Bad ----
\* Catalogue example, consensus, with a deliberate flaw: N nodes each vote once for a proposed value; a node decides a
\* value once a majority (a quorum) has voted for it. Two majorities share a node, and a node
\* votes once, so no two nodes can decide differently. Failure model: none (no crashes).
EXTENDS Naturals, FiniteSets

CONSTANT N

Nodes == 1..N
Values == 0..2
Proposed == {0, 1}
NoValue == 3

VARIABLES vote, decision
vars == <<vote, decision>>

Init == vote = [n \in Nodes |-> NoValue] /\ decision = [n \in Nodes |-> NoValue]

CastVote(n, v) == /\ vote[n] = NoValue
                  /\ v \in Proposed
                  /\ vote' = [vote EXCEPT ![n] = v]
                  /\ UNCHANGED decision

\* FLAW: the quorum is not a majority: a node decides as soon as any one node has voted for v,
\* so two nodes can decide on two different single votes.
Decide(n, v) == /\ decision[n] = NoValue
                /\ Cardinality({m \in Nodes : vote[m] = v}) >= 1
                /\ decision' = [decision EXCEPT ![n] = v]
                /\ UNCHANGED vote

\* @saturation
Done == (\A n \in Nodes : decision[n] # NoValue) /\ UNCHANGED vars

Next == (\E n \in Nodes, v \in Values : CastVote(n, v) \/ Decide(n, v)) \/ Done

Spec == Init /\ [][Next]_vars

TypeOK == /\ vote \in [Nodes -> Values \cup {NoValue}]
          /\ decision \in [Nodes -> Values \cup {NoValue}]

Decided(n) == decision[n] # NoValue
Value(n) == decision[n]

\* Template: Agreement == \A a, b \in <Nodes> : <Decided>(a) /\ <Decided>(b) => <Value>(a) = <Value>(b)
\* Any two deciders settle on the same outcome.
Agreement == \A a, b \in Nodes : Decided(a) /\ Decided(b) => Value(a) = Value(b)
\* Template: Validity  == \A n \in <Nodes> : <Decided>(n) => <Value>(n) \in <Proposed>
\* Nothing is settled that nobody put forward.
Validity == \A n \in Nodes : Decided(n) => Value(n) \in Proposed
====
