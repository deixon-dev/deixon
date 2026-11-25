---------------------------- MODULE Wait ----------------------------
\* A client library's AsyncResult before its lost-wakeup fix.
\* Written by an author who had read the fix: it pins the hang check, and says
\* nothing about how well an author who has not seen the fix would model it.
\* Slice: one thread sets the result, one waits for it with no timeout.
EXTENDS Naturals

VARIABLES ready, waiting, pc

Threads == {"setter", "waiter"}

vars == <<ready, waiting, pc>>

TypeOK == /\ ready \in BOOLEAN
          /\ waiting \in BOOLEAN
          /\ pc \in [Threads -> {"start", "waiting", "done"}]

Init == /\ ready = FALSE
        /\ waiting = FALSE
        /\ pc = [t \in Threads |-> "start"]

\* @code AsyncResult.set
\* Under the condition: store the value, then notify_all wakes every waiter.
Set(t) == /\ t = "setter"
          /\ pc[t] = "start"
          /\ ready' = TRUE
          /\ waiting' = FALSE
          /\ pc' = [pc EXCEPT ![t] = "done"]

\* @code AsyncResult.wait
\* Under the condition: self._condition.wait(timeout) with timeout None. It waits for a
\* notification whether or not the result is already set.
Wait(t) == /\ t = "waiter"
           /\ pc[t] = "start"
           /\ waiting' = TRUE
           /\ pc' = [pc EXCEPT ![t] = "waiting"]
           /\ UNCHANGED ready

\* @code AsyncResult.wait
\* Woken by notify_all: wait() returns.
Wake(t) == /\ t = "waiter"
           /\ pc[t] = "waiting"
           /\ ~waiting
           /\ pc' = [pc EXCEPT ![t] = "done"]
           /\ UNCHANGED <<ready, waiting>>

\* @saturation
Done == /\ \A t \in Threads : pc[t] = "done"
        /\ UNCHANGED vars

Next == \/ \E t \in Threads : Set(t) \/ Wait(t) \/ Wake(t)
        \/ Done

Spec == Init /\ [][Next]_vars

\* Catalogue property (lost wakeup): nobody waits for a notification that already happened.
NoWaitOnReady == pc["waiter"] = "waiting" /\ waiting => ~ready
=============================================================================
