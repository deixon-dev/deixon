---- MODULE TwoCounter ----
\* Two threads count to Max and stop. Annotated for Snowcat (Apalache path).
EXTENDS Naturals

CONSTANTS
    \* @type: Int;
    Max

VARIABLES
    \* @type: Int -> Str;
    pc,
    \* @type: Int;
    x

\* @type: <<Int -> Str, Int>>;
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
