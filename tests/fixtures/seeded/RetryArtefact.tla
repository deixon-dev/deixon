---- MODULE RetryArtefact ----
\* Planted: the call succeeds on its third attempt, but the bound allows only two, so
\* EventuallyOk fails at the bound. Raising the bound by one makes it hold: a bound artefact.
EXTENDS Naturals

\* @bound Max attempt
CONSTANT Max

VARIABLES attempt, ok
vars == <<attempt, ok>>

Init == attempt = 0 /\ ok = FALSE

Try == /\ attempt < Max
       /\ ~ok
       /\ attempt' = attempt + 1
       /\ ok' = (attempt + 1 >= 3)

\* @saturation
Done == (attempt = Max \/ ok) /\ UNCHANGED vars

Next == Try \/ Done

Spec == Init /\ [][Next]_vars /\ WF_vars(Try)

TypeOK == attempt \in 0..Max /\ ok \in BOOLEAN

EventuallyOk == <>ok
====
