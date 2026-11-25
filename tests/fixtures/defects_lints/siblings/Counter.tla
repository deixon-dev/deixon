---- MODULE Counter ----
\* Defect 12: one cfg per property. Counter.cfg checks Small, Counter_pos.cfg checks Positive.
\* Extra is declared only by CounterIface.cfg, which belongs to the CounterIface module.
EXTENDS Naturals

\* @bound Max x
CONSTANT Max

VARIABLE x
vars == <<x>>

Init == x = 0

Inc == /\ x < Max
       /\ x' = x + 1

\* @saturation
Done == x = Max /\ UNCHANGED vars

Next == Inc \/ Done

Spec == Init /\ [][Next]_vars

TypeOK == x \in 0..Max

Small == x <= Max

Positive == x >= 0

Extra == x # 99
====
