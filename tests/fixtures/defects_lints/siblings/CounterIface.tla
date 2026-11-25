---- MODULE CounterIface ----
EXTENDS Naturals
VARIABLE x
vars == <<x>>
Init == x = 0
Next == x' = x
Spec == Init /\ [][Next]_vars
TypeOK == x \in 0..0
Extra == x = 0
====
