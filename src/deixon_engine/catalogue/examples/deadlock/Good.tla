---- MODULE Good ----
\* Catalogue example, deadlock: N threads each need all the locks in Locks (say an account lock
\* and a ledger lock) to do their work. Every thread takes the locks in one global order,
\* lowest id first, so no two threads can each hold a lock the other is waiting for.
EXTENDS Naturals

CONSTANTS N, L

Threads == 1..N
Locks == 1..L

VARIABLES owner, pc
vars == <<owner, pc>>

Init == owner = [l \in Locks |-> 0] /\ pc = [t \in Threads |-> "acquiring"]

Held(t) == {l \in Locks : owner[l] = t}

\* Take the lowest-numbered lock still needed, when it is free (a blocking acquire()).
Acquire(t, l) == /\ pc[t] = "acquiring"
                 /\ owner[l] = 0
                 /\ l \notin Held(t)
                 /\ \A k \in Locks \ Held(t) : l <= k
                 /\ owner' = [owner EXCEPT ![l] = t]
                 /\ UNCHANGED pc

Work(t) == /\ pc[t] = "acquiring"
           /\ Held(t) = Locks
           /\ pc' = [pc EXCEPT ![t] = "working"]
           /\ UNCHANGED owner

ReleaseAll(t) == /\ pc[t] = "working"
                 /\ owner' = [l \in Locks |-> IF owner[l] = t THEN 0 ELSE owner[l]]
                 /\ pc' = [pc EXCEPT ![t] = "done"]

\* End: every thread has done its work. Any other state with no step is a deadlock.
\* @saturation
Done == (\A t \in Threads : pc[t] = "done") /\ UNCHANGED vars

Next == (\E t \in Threads : Work(t) \/ ReleaseAll(t) \/ \E l \in Locks : Acquire(t, l)) \/ Done

Spec == Init /\ [][Next]_vars

TypeOK == /\ owner \in [Locks -> 0..N]
          /\ pc \in [Threads -> {"acquiring", "working", "done"}]

\* a waits for b: a still needs a lock that b holds.
WaitsFor(a, b) == pc[a] = "acquiring" /\ \E l \in Locks \ Held(a) : owner[l] = b

\* Template: \* TLC's deadlock check (no CHECK_DEADLOCK FALSE), plus where useful:
\*           NoWaitCycle == ~\E a, b \in <Actors> : a # b /\ <WaitsFor>(a, b) /\ <WaitsFor>(b, a)
NoWaitCycle == ~\E a, b \in Threads : a # b /\ WaitsFor(a, b) /\ WaitsFor(b, a)
====
