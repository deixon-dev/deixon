---- MODULE SeatMapHolder ----
\* @origin agent
\* Slice sl-48e0f05a58 (SeatMap.holder). Two booking-pool threads call reserve for the same seat, for two
\* customers. reserve reads containsKey, then puts. Since the fix, reserve is synchronized: lock is SeatMap's
\* monitor, taken at the check and released after the put. Property: a seat is granted to at most one customer.
EXTENDS Integers, FiniteSets

VARIABLES
    \* @origin agent
    \* @code com.example.tix.SeatMap.holder
    \* the seat's holder: 0 free, else the thread whose customer holds it
    holder,
    \* @origin agent
    \* @ghost
    \* the threads whose reserve returned true
    granted,
    \* @origin agent
    \* @ghost
    \* whether each thread saw the seat free
    sawFree,
    \* @origin agent
    \* @code monitor:com.example.tix.SeatMap
    \* the thread holding SeatMap's monitor (synchronized), 0 none
    lock,
    pc

\* @origin agent
Threads == {1, 2}

vars == <<holder, granted, sawFree, lock, pc>>

\* @origin agent
TypeOK == holder \in 0..2 /\ lock \in 0..2 /\ granted \subseteq Threads /\ sawFree \in [Threads -> BOOLEAN]
          /\ pc \in [Threads -> {"check", "put", "release", "done"}]

\* @origin agent
Init == holder = 0 /\ lock = 0 /\ granted = {} /\ sawFree = [t \in Threads |-> FALSE] /\ pc = [t \in Threads |-> "check"]

\* @origin agent
\* @code com.example.tix.SeatMap.reserve
\* @at src/main/java/com/example/tix/SeatMap.java: if (holder.containsKey(seat)) { within SeatMap.reserve
Check(t) == pc[t] = "check" /\ lock = 0 /\ lock' = t /\ sawFree' = [sawFree EXCEPT ![t] = (holder = 0)]
            /\ pc' = [pc EXCEPT ![t] = IF holder = 0 THEN "put" ELSE "release"] /\ UNCHANGED <<holder, granted>>

\* @origin agent
\* @code com.example.tix.SeatMap.reserve
\* @at src/main/java/com/example/tix/SeatMap.java: holder.put(seat, customer); within SeatMap.reserve
Put(t) == pc[t] = "put" /\ holder' = t /\ granted' = granted \cup {t} /\ pc' = [pc EXCEPT ![t] = "release"]
          /\ UNCHANGED <<sawFree, lock>>

\* @origin agent
\* @code com.example.tix.SeatMap.reserve
\* @at src/main/java/com/example/tix/SeatMap.java: return true; within SeatMap.reserve
Release(t) == pc[t] = "release" /\ lock' = 0 /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED <<holder, granted, sawFree>>

\* @origin agent
Done == (\A t \in Threads : pc[t] = "done") /\ UNCHANGED vars

\* @origin agent
Next == (\E t \in Threads : Check(t) \/ Put(t) \/ Release(t)) \/ Done

\* @origin agent
Spec == Init /\ [][Next]_vars

\* @origin agent
\* A seat is granted to at most one customer.
OneHolder == Cardinality(granted) <= 1
====
