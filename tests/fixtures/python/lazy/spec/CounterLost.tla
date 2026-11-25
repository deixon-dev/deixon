---- MODULE CounterLost ----
\* Lazy-check fixture: the worker and the caller each read the counter, then write it plus one (a lost update).
EXTENDS Integers

VARIABLES
    \* @code cnt.counter.Counter.count
    count,
    \* @ghost
    seen,
    \* @ghost
    pc

vars == <<count, seen, pc>>

Threads == {"worker", "caller"}

Init == count = 0 /\ seen = [t \in Threads |-> 0] /\ pc = [t \in Threads |-> "read"]

\* @code cnt.counter.Counter._work
\* @at cnt/counter.py: v = self.count within Counter._work
WorkRead == pc["worker"] = "read" /\ seen' = [seen EXCEPT !["worker"] = count]
            /\ pc' = [pc EXCEPT !["worker"] = "workwrite"] /\ UNCHANGED count

\* @code cnt.counter.Counter._work
\* @at cnt/counter.py: self.count = v + 1 within Counter._work
WorkWrite == pc["worker"] = "workwrite" /\ count' = seen["worker"] + 1
             /\ pc' = [pc EXCEPT !["worker"] = "done"] /\ UNCHANGED seen

\* @code cnt.counter.Counter.bump
\* @at cnt/counter.py: v = self.count within Counter.bump
BumpRead == pc["caller"] = "read" /\ seen' = [seen EXCEPT !["caller"] = count]
            /\ pc' = [pc EXCEPT !["caller"] = "bumpwrite"] /\ UNCHANGED count

\* @code cnt.counter.Counter.bump
\* @at cnt/counter.py: self.count = v + 1 within Counter.bump
BumpWrite == pc["caller"] = "bumpwrite" /\ count' = seen["caller"] + 1
             /\ pc' = [pc EXCEPT !["caller"] = "done"] /\ UNCHANGED seen

Done == (\A t \in Threads : pc[t] = "done") /\ UNCHANGED vars

Next == WorkRead \/ WorkWrite \/ BumpRead \/ BumpWrite \/ Done

Spec == Init /\ [][Next]_vars

\* No bump is lost: once both have run, the counter is 2.
NoLostBump == (\A t \in Threads : pc[t] = "done") => count = 2
====
