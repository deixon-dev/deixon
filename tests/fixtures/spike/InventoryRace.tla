---- MODULE InventoryRace ----
\* Model of tests/fixtures/spike/inventory.py: two threads each call reserve() once.
\* Read and Write are separate steps because the code reads and writes qty separately.
EXTENDS Naturals

CONSTANT Initial

Threads == {"A", "B"}

VARIABLES qty, reservations, pc, seen
vars == <<qty, reservations, pc, seen>>

Init == /\ qty = Initial
        /\ reservations = 0
        /\ pc = [t \in Threads |-> "read"]
        /\ seen = [t \in Threads |-> 0]

\* @code Inventory.reserve
Read(t) == /\ pc[t] = "read"
           /\ seen' = [seen EXCEPT ![t] = qty]
           /\ pc' = [pc EXCEPT ![t] = IF qty > 0 THEN "write" ELSE "done"]
           /\ UNCHANGED <<qty, reservations>>

\* @code Inventory.reserve
Write(t) == /\ pc[t] = "write"
            /\ qty' = seen[t] - 1
            /\ reservations' = reservations + 1
            /\ pc' = [pc EXCEPT ![t] = "done"]
            /\ UNCHANGED seen

\* @saturation
Done == (\A t \in Threads : pc[t] = "done") /\ UNCHANGED vars

Next == (\E t \in Threads : Read(t) \/ Write(t)) \/ Done

Spec == Init /\ [][Next]_vars

TypeOK == /\ qty \in 0..Initial
          /\ reservations \in 0..2
          /\ pc \in [Threads -> {"read", "write", "done"}]
          /\ seen \in [Threads -> 0..Initial]

NoOversell == reservations <= Initial
====
