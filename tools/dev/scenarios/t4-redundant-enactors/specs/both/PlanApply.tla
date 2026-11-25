---- MODULE PlanApply ----
\* @origin agent
\* Two workers apply plans 1 and 2. Each checks that its plan is newer than the applied one, then writes it.
\* Property: the applied generation never goes backwards.
EXTENDS Integers

VARIABLES
    \* @origin agent
    \* @code t4.Dns.applied
    applied,
    \* @origin agent
    \* @ghost
    \* the highest generation ever applied
    high,
    pc

\* @origin agent
Workers == {1, 2}

vars == <<applied, high, pc>>

\* @origin agent
TypeOK == applied \in 0..2 /\ high \in 0..2 /\ pc \in [Workers -> {"check", "write", "done"}]

\* @origin agent
Init == applied = 0 /\ high = 0 /\ pc = [w \in Workers |-> "check"]

\* @origin agent
\* @code t4.Dns.apply
\* @at src/main/java/t4/Dns.java: if (generation > applied) { within Dns.apply
Check(w) == pc[w] = "check" /\ pc' = [pc EXCEPT ![w] = IF w > applied THEN "write" ELSE "done"]
            /\ UNCHANGED <<applied, high>>

\* @origin agent
\* @code t4.Dns.apply
\* @at src/main/java/t4/Dns.java: applied = generation; within Dns.apply
Write(w) == pc[w] = "write" /\ applied' = w /\ high' = (IF w > high THEN w ELSE high) /\ pc' = [pc EXCEPT ![w] = "done"]

\* @origin agent
Done == (\A w \in Workers : pc[w] = "done") /\ UNCHANGED vars

\* @origin agent
Next == (\E w \in Workers : Check(w) \/ Write(w)) \/ Done

\* @origin agent
Spec == Init /\ [][Next]_vars

\* @origin agent
\* The plan in effect is the newest one ever applied.
NeverBackwards == applied = high
====
