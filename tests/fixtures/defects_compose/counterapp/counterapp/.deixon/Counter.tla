---------------------------- MODULE Counter ----------------------------
\* counterapp.counter.Counter used under a caller-held lock: each incr is one atomic step.
EXTENDS Naturals, FiniteSets

VARIABLES val, pc

Threads == {"a", "b"}

vars == <<val, pc>>

TypeOK == /\ val \in 0..2
          /\ pc \in [Threads -> {"idle", "done"}]

Init == /\ val = 0
        /\ pc = [t \in Threads |-> "idle"]

\* @code Counter.incr
Incr(t) == /\ pc[t] = "idle"
           /\ val' = val + 1
           /\ pc' = [pc EXCEPT ![t] = "done"]

\* @saturation
Done == /\ \A t \in Threads : pc[t] = "done"
        /\ UNCHANGED vars

Next == \/ \E t \in Threads : Incr(t)
        \/ Done

Spec == Init /\ [][Next]_vars

\* Catalogue property (lost update): every finished call is counted. Checked by Counter_counted.cfg.
AllCounted == val = Cardinality({t \in Threads : pc[t] = "done"})
=============================================================================
