---- MODULE Bad ----
\* Catalogue example, progress, with a deliberate flaw (a lost wakeup): N waiters wait for a "ready"
\* flag that one notifier sets once. The waiter checks the flag without holding the
\* condition's lock (if not ready: cond.wait()), so the notify can fall between its check and
\* its wait, and it then sleeps forever.
EXTENDS Naturals

CONSTANT N

Waiters == 1..N

VARIABLES pc, ready
vars == <<pc, ready>>

Init == pc = [w \in Waiters |-> "check"] /\ ready = FALSE

SeeReady(w) == /\ pc[w] = "check"
               /\ ready
               /\ pc' = [pc EXCEPT ![w] = "served"]
               /\ UNCHANGED ready

\* FLAW: check ...
Check(w) == /\ pc[w] = "check"
            /\ ~ready
            /\ pc' = [pc EXCEPT ![w] = "checked"]
            /\ UNCHANGED ready

\* ... then wait, without checking again.
Sleep(w) == /\ pc[w] = "checked"
            /\ pc' = [pc EXCEPT ![w] = "wait"]
            /\ UNCHANGED ready

Notify == /\ ~ready
          /\ ready' = TRUE
          /\ pc' = [w \in Waiters |-> IF pc[w] = "wait" THEN "served" ELSE pc[w]]

\* @saturation
Done == ready /\ UNCHANGED vars

Next == Notify \/ (\E w \in Waiters : SeeReady(w) \/ Check(w) \/ Sleep(w)) \/ Done

Spec == Init /\ [][Next]_vars /\ WF_vars(Notify) /\ \A w \in Waiters : WF_vars(SeeReady(w)) /\ WF_vars(Sleep(w))

TypeOK == /\ pc \in [Waiters -> {"check", "checked", "wait", "served"}]
          /\ ready \in BOOLEAN

Waiting(x) == pc[x] # "served"
Served(x) == pc[x] = "served"

\* Template: Progress == \A x \in <Waiters> : <Waiting>(x) ~> <Served>(x)
\* Nobody waits forever for service.
Progress == \A x \in Waiters : Waiting(x) ~> Served(x)
====
