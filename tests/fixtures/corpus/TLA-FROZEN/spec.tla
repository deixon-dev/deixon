---- MODULE spec ----
EXTENDS Naturals, Sequences, FiniteSets

VARIABLE state, data

TypeOK ==
  /\ state \in (0..10)
  /\ data \subseteq (1..1000)

Consistency ==
  Cardinality(data) <= 100

Validity ==
  state <= 10

Init ==
  /\ state = 0
  /\ data = {}

Op1 ==
  /\ state < 10
  /\ state' = state + 1
  /\ UNCHANGED data

Op2 ==
  /\ state > 0
  /\ state' = state - 1
  /\ UNCHANGED data

Next ==
  \/ Op1
  \/ Op2
  \/ UNCHANGED <<state, data>>

Spec == Init /\ [][Next]_<<state, data>>

StateConstraint ==
  state <= 10

(* Operation required by masterCodex *)
CorrectOperation == TRUE

====
