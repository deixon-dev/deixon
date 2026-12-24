---- MODULE Bad ----
\* Catalogue example, livelock, with a deliberate flaw: two polite workers want one resource. Each raises its "wants"
\* flag, checks the other's, and backs off when both want it.
EXTENDS Naturals

Actors == {1, 2}
Other(a) == 3 - a

VARIABLES flag, pc
vars == <<flag, pc>>

Init == flag = [a \in Actors |-> FALSE] /\ pc = [a \in Actors |-> "idle"]

Raise(a) == /\ pc[a] = "idle"
            /\ flag' = [flag EXCEPT ![a] = TRUE]
            /\ pc' = [pc EXCEPT ![a] = "check"]

\* The other does not want it: use the resource, finish, lower the flag.
Enter(a) == /\ pc[a] = "check"
            /\ ~flag[Other(a)]
            /\ flag' = [flag EXCEPT ![a] = FALSE]
            /\ pc' = [pc EXCEPT ![a] = "done"]

\* FLAW: no tie-breaker (the guard "a = 2" is gone): both workers yield, both lower their flags,
\* both retry, and the dance can repeat for ever with every step fairly taken.
Yield(a) == /\ pc[a] = "check"
            /\ flag[Other(a)]
            /\ pc' = [pc EXCEPT ![a] = "backoff"]
            /\ UNCHANGED flag

BackOff(a) == /\ pc[a] = "backoff"
              /\ flag' = [flag EXCEPT ![a] = FALSE]
              /\ pc' = [pc EXCEPT ![a] = "wait"]

\* Retry once the other has lowered its flag.
Retry(a) == /\ pc[a] = "wait"
            /\ ~flag[Other(a)]
            /\ pc' = [pc EXCEPT ![a] = "idle"]
            /\ UNCHANGED flag

\* @saturation
Done == (\A a \in Actors : pc[a] = "done") /\ UNCHANGED vars

Next == (\E a \in Actors : Raise(a) \/ Enter(a) \/ Yield(a) \/ BackOff(a) \/ Retry(a)) \/ Done

\* The scheduler is weakly fair to every step of every worker.
Spec == Init /\ [][Next]_vars /\ \A a \in Actors : WF_vars(Raise(a) \/ Enter(a) \/ Yield(a) \/ BackOff(a) \/ Retry(a))

TypeOK == /\ flag \in [Actors -> BOOLEAN]
          /\ pc \in [Actors -> {"idle", "check", "backoff", "wait", "done"}]

SomeoneCompletes == \E a \in Actors : pc[a] = "done"

\* Template: NoLivelock == []<>(<SomeoneCompletes>)
\* Some participant eventually completes its work.
NoLivelock == []<>(SomeoneCompletes)
====
