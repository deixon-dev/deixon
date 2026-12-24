---- MODULE Good ----
\* Catalogue example, progress: N waiters wait on a condition variable for a "ready" flag that
\* one notifier sets once. A waiter checks the flag and goes to sleep in one step, because
\* cond.wait() is called while holding the condition's lock (with cond: while not ready: cond.wait()).
EXTENDS Naturals

CONSTANT N

Waiters == 1..N

VARIABLES pc, ready
vars == <<pc, ready>>

Init == pc = [w \in Waiters |-> "check"] /\ ready = FALSE

\* The flag is already set: no need to wait.
SeeReady(w) == /\ pc[w] = "check"
               /\ ready
               /\ pc' = [pc EXCEPT ![w] = "served"]
               /\ UNCHANGED ready

\* Under the lock: the flag is not set, so sleep (check and wait are one step).
Sleep(w) == /\ pc[w] = "check"
            /\ ~ready
            /\ pc' = [pc EXCEPT ![w] = "wait"]
            /\ UNCHANGED ready

\* Set the flag and notify_all: every waiter asleep now is woken and served.
Notify == /\ ~ready
          /\ ready' = TRUE
          /\ pc' = [w \in Waiters |-> IF pc[w] = "wait" THEN "served" ELSE pc[w]]

\* End: the notifier has finished; waiters are left to the condition variable.
\* @saturation
Done == ready /\ UNCHANGED vars

Next == Notify \/ (\E w \in Waiters : SeeReady(w) \/ Sleep(w)) \/ Done

\* The catalogue's assumption: weak fairness on the actions that serve.
Spec == Init /\ [][Next]_vars /\ WF_vars(Notify) /\ \A w \in Waiters : WF_vars(SeeReady(w))

TypeOK == /\ pc \in [Waiters -> {"check", "wait", "served"}]
          /\ ready \in BOOLEAN

Waiting(x) == pc[x] # "served"
Served(x) == pc[x] = "served"

\* Template: Progress == \A x \in <Waiters> : <Waiting>(x) ~> <Served>(x)
\* Nobody waits forever for service.
Progress == \A x \in Waiters : Waiting(x) ~> Served(x)
====
