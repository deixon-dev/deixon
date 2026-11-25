---- MODULE TwoCounterPlain ----
\* Same shape as TwoCounter, deliberately WITHOUT Snowcat annotations:
\* the Apalache path must stay silent on it (no opt-in, no attempt).
EXTENDS Naturals

CONSTANTS Max

VARIABLES pc, x

vars == <<pc, x>>

Txn == 1..2

TypeOK == /\ pc \in [Txn -> {"idle", "done"}]
          /\ x \in 0..Max

Init == /\ pc = [t \in Txn |-> "idle"]
        /\ x = 0

Inc(t) == /\ pc[t] = "idle"
          /\ x < Max
          /\ x' = x + 1
          /\ pc' = [pc EXCEPT ![t] = "done"]

\* @saturation
Done == /\ \A t \in Txn : pc[t] = "done"
        /\ UNCHANGED vars

Next == (\E t \in Txn : Inc(t)) \/ Done

Spec == Init /\ [][Next]_vars

Small == x <= Max
====
