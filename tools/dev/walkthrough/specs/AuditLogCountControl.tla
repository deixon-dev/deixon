---- MODULE AuditLogCountControl ----
\* @origin agent
\* CONTROL: no thread loads while another is between its load and its store (the race removed).
\* Slices sl-99aaa749c7 and sl-d9a5e59d73 (AuditLog.count, AuditLog.entries). The booking service's audit thread
\* and the new refund pool both call append. count = count + 1 loads count, then stores it. Property: once both
\* appends return, count is 2 (no update is lost).
EXTENDS Integers

VARIABLES
    \* @origin agent
    \* @code com.example.tix.AuditLog.count
    count,
    \* @origin agent
    \* @ghost
    \* the value each thread loaded
    loaded,
    pc

\* @origin agent
Threads == {1, 2}

vars == <<count, loaded, pc>>

\* @origin agent
TypeOK == count \in 0..2 /\ loaded \in [Threads -> 0..2] /\ pc \in [Threads -> {"load", "store", "done"}]

\* @origin agent
Init == count = 0 /\ loaded = [t \in Threads |-> 0] /\ pc = [t \in Threads |-> "load"]

\* @origin agent
\* @code com.example.tix.AuditLog.append
\* @at src/main/java/com/example/tix/AuditLog.java: entries.add(entry); within AuditLog.append
Load(t) == pc[t] = "load" /\ \A u \in Threads : pc[u] # "store" /\ loaded' = [loaded EXCEPT ![t] = count] /\ pc' = [pc EXCEPT ![t] = "store"]
           /\ UNCHANGED count

\* @origin agent
\* @code com.example.tix.AuditLog.append
\* @at src/main/java/com/example/tix/AuditLog.java: count = count + 1; within AuditLog.append
Store(t) == pc[t] = "store" /\ count' = loaded[t] + 1 /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED loaded

\* @origin agent
Done == (\A t \in Threads : pc[t] = "done") /\ UNCHANGED vars

\* @origin agent
Next == (\E t \in Threads : Load(t) \/ Store(t)) \/ Done

\* @origin agent
Spec == Init /\ [][Next]_vars

\* @origin agent
\* Once both appends have returned, both are counted.
NoLostCount == (\A t \in Threads : pc[t] = "done") => count = 2
====
