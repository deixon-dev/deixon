---------------------------- MODULE Counting ----------------------------
\* Composition: two callers of counterapp's Counter.incr. Property no single caller owns:
\* every completed call is counted.
EXTENDS Naturals

VARIABLES val, tmp, pc

Threads == {"a", "b"}

vars == <<val, tmp, pc>>

C == INSTANCE Counter_Iface WITH Callers <- Threads

TypeOK == /\ val \in 0..2
          /\ tmp \in [Threads -> 0..2]
          /\ pc \in [Threads -> {"read", "write", "done"}]

Read(t) == C!CRead(t)

Write(t) == C!CWrite(t)

\* @saturation
Done == /\ \A t \in Threads : pc[t] = "done"
        /\ UNCHANGED vars

Next == \/ \E t \in Threads : Read(t) \/ Write(t)
        \/ Done

Spec == C!CInit /\ [][Next]_vars

\* Catalogue property (lost update): once both calls returned, both were counted.
AllCounted == (\A t \in Threads : pc[t] = "done") => val = 2
=============================================================================
