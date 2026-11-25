---------------------------- MODULE Wait ----------------------------
\* waitapp.result.Result: one thread sets the result, one waits for it with no timeout.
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

\* @code Result.set
\* Under the condition: store the value, then notify_all wakes every waiter.
Set(t) == /\ t = "setter"
          /\ pc[t] = "start"
          /\ ready' = TRUE
          /\ waiting' = FALSE
          /\ pc' = [pc EXCEPT ![t] = "done"]

\* @code Result.wait
\* Under the condition: Condition.wait() whether or not the result is already set.
Wait(t) == /\ t = "waiter"
           /\ pc[t] = "start"
           /\ waiting' = TRUE
           /\ pc' = [pc EXCEPT ![t] = "waiting"]
           /\ UNCHANGED ready

\* @code Result.wait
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
=============================================================================
