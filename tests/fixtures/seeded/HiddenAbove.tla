---- MODULE HiddenAbove ----
\* Planted: the defect (NoOverflow) is reachable only one step above the initial bound.
EXTENDS Naturals

\* @bound Max x
CONSTANT Max

VARIABLES x, done
vars == <<x, done>>

Init == x = 0 /\ done = FALSE

Step == x < Max /\ x' = x + 1 /\ UNCHANGED done

Close == x = Max /\ ~done /\ done' = TRUE /\ UNCHANGED x

\* @saturation
Done == done /\ UNCHANGED vars

Next == Step \/ Close \/ Done

Spec == Init /\ [][Next]_vars

TypeOK == x \in 0..Max /\ done \in BOOLEAN

NoOverflow == x # 4
====
