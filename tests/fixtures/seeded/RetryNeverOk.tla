---- MODULE RetryNeverOk ----
\* Planted: the call never succeeds, whatever the bound. The counterexample also ends in the
\* saturation step, but raising the bound does not remove it: a real bug, not an artefact.
EXTENDS Naturals

\* @bound Max attempt
CONSTANT Max

VARIABLES attempt, ok
vars == <<attempt, ok>>

Init == attempt = 0 /\ ok = FALSE

Try == /\ attempt < Max
       /\ ~ok
       /\ attempt' = attempt + 1
       /\ ok' = FALSE

\* @saturation
Done == (attempt = Max \/ ok) /\ UNCHANGED vars

Next == Try \/ Done

Spec == Init /\ [][Next]_vars /\ WF_vars(Try)

TypeOK == attempt \in 0..Max /\ ok \in BOOLEAN

EventuallyOk == <>ok
====
