---------------------------- MODULE Counter ----------------------------
\* confapp.counters.Counter.incr run by two threads: read self.val into v, then write v + 1.
\* Catalogue: lost update. The tests make variants of this spec for the other classes.
EXTENDS Naturals

VARIABLES
    \* @code Counter.val
    val,
    \* @code Counter.incr.v
    tmp,
    \* per-thread program counter
    pc

Threads == {"a", "b"}

vars == <<val, tmp, pc>>

TypeOK == /\ val \in 0..2
          /\ tmp \in [Threads -> 0..2]
          /\ pc \in [Threads -> {"read", "write", "done"}]

Init == /\ val = 0
        /\ tmp = [t \in Threads |-> 0]
        /\ pc = [t \in Threads |-> "read"]

\* @code Counter.incr
\* @at confapp/counters.py: v = self.val within Counter.incr
Read(t) == /\ pc[t] = "read"
           /\ tmp' = [tmp EXCEPT ![t] = val]
           /\ pc' = [pc EXCEPT ![t] = "write"]
           /\ UNCHANGED val

\* @code Counter.incr
Write(t) == /\ pc[t] = "write"
            /\ val' = tmp[t] + 1
            /\ pc' = [pc EXCEPT ![t] = "done"]
            /\ UNCHANGED tmp

\* @saturation
Done == /\ \A t \in Threads : pc[t] = "done"
        /\ UNCHANGED vars

Next == \/ \E t \in Threads : Read(t) \/ Write(t)
        \/ Done

Spec == Init /\ [][Next]_vars

\* Catalogue: lost update. Once both threads finished, both increments are counted.
NoLostUpdate == (\A t \in Threads : pc[t] = "done") => val = 2
=============================================================================
