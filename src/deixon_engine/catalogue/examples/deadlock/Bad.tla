---- MODULE Bad ----
\* Catalogue example, deadlock, with a deliberate flaw: N threads each need all the locks in Locks
\* (say an account lock and a ledger lock) to do their work, and each code path takes them in
\* its own order.
EXTENDS Naturals

CONSTANTS N, L

Threads == 1..N
Locks == 1..L

VARIABLES owner, pc
vars == <<owner, pc>>

Init == owner = [l \in Locks |-> 0] /\ pc = [t \in Threads |-> "acquiring"]

Held(t) == {l \in Locks : owner[l] = t}

\* FLAW: no global lock order. Thread 1 takes the lowest-numbered lock it still needs first,
\* every other thread the highest-numbered: thread 1 holds lock 1 and waits for lock 2 while
\* thread 2 holds lock 2 and waits for lock 1.
Acquire(t, l) == /\ pc[t] = "acquiring"
                 /\ owner[l] = 0
                 /\ l \notin Held(t)
                 /\ \A k \in Locks \ Held(t) : IF t = 1 THEN l <= k ELSE l >= k
                 /\ owner' = [owner EXCEPT ![l] = t]
                 /\ UNCHANGED pc

Work(t) == /\ pc[t] = "acquiring"
           /\ Held(t) = Locks
           /\ pc' = [pc EXCEPT ![t] = "working"]
           /\ UNCHANGED owner

ReleaseAll(t) == /\ pc[t] = "working"
                 /\ owner' = [l \in Locks |-> IF owner[l] = t THEN 0 ELSE owner[l]]
                 /\ pc' = [pc EXCEPT ![t] = "done"]

\* @saturation
Done == (\A t \in Threads : pc[t] = "done") /\ UNCHANGED vars

Next == (\E t \in Threads : Work(t) \/ ReleaseAll(t) \/ \E l \in Locks : Acquire(t, l)) \/ Done

Spec == Init /\ [][Next]_vars

TypeOK == /\ owner \in [Locks -> 0..N]
          /\ pc \in [Threads -> {"acquiring", "working", "done"}]

WaitsFor(a, b) == pc[a] = "acquiring" /\ \E l \in Locks \ Held(a) : owner[l] = b

\* Template: \* TLC's deadlock check (no CHECK_DEADLOCK FALSE), plus where useful:
\*           NoWaitCycle == ~\E a, b \in <Actors> : a # b /\ <WaitsFor>(a, b) /\ <WaitsFor>(b, a)
NoWaitCycle == ~\E a, b \in Threads : a # b /\ WaitsFor(a, b) /\ WaitsFor(b, a)
====
