---- MODULE Once ----
\* Defect 16: Fire is built only from a guard and an interface operator, so its text has no prime.
EXTENDS Naturals

VARIABLE runs

vars == <<runs>>

R == INSTANCE Runner

Init == R!RInit

Fire == /\ runs < 1
        /\ R!Dispatch

\* @saturation
Done == /\ runs = 1
        /\ UNCHANGED vars

Next == Fire \/ Done

Spec == Init /\ [][Next]_vars /\ WF_vars(Fire)

TypeOK == runs \in 0..3

AtMostOnce == runs <= 1

EventuallyRan == <>(runs = 1)
====
