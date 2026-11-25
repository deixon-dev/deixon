---- MODULE FeatureCheck ----
EXTENDS Naturals
VARIABLES n

I == INSTANCE CounterI

Init == n = 0
Next == I!Inc
Spec == Init /\ [][Next]_n

\* R1, checked against the interface's real behaviour.
Rising == [][n' >= n]_n
====
