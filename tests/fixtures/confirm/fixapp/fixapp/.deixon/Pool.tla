---------------------------- MODULE Pool ----------------------------
\* fixapp.gates.Pool.stop (thread a) with the ticker (thread b) beating in between. The model pops a
\* worker at Reap, anchored at `worker.join()`; the code pops it on the line before, in the code a
\* runs after Halt. tests/test_confirm_fixes.py also makes a variant whose b grows the pool instead.
EXTENDS Naturals

VARIABLES
    \* @code Pool.running
    running,
    \* @code Pool.workers
    workers,
    \* @code Pool.beats
    beats,
    \* per-thread program counter
    pc

Threads == {"a", "b"}

vars == <<running, workers, beats, pc>>

Init == /\ running = TRUE
        /\ workers = 1
        /\ beats = 0
        /\ pc = [t \in Threads |-> IF t = "a" THEN "halt" ELSE "beat"]

\* @code Pool.stop
Halt(t) == /\ pc[t] = "halt"
           /\ running' = FALSE
           /\ pc' = [pc EXCEPT ![t] = "reap"]
           /\ UNCHANGED <<workers, beats>>

\* @code Pool._beat
Beat(t) == /\ pc[t] = "beat"
           /\ pc["a"] = "reap"
           /\ beats' = beats + 1
           /\ pc' = [pc EXCEPT ![t] = "done"]
           /\ UNCHANGED <<running, workers>>

\* @code Pool.stop
Reap(t) == /\ pc[t] = "reap"
           /\ pc["b"] = "done"
           /\ workers' = workers - 1
           /\ pc' = [pc EXCEPT ![t] = "done"]
           /\ UNCHANGED <<running, beats>>

\* @saturation
Done == /\ \A t \in Threads : pc[t] = "done"
        /\ UNCHANGED vars

Next == \/ \E t \in Threads : Halt(t) \/ Beat(t) \/ Reap(t)
        \/ Done

Spec == Init /\ [][Next]_vars

\* A stand-in property that the schedule halt, beat, reap violates once both threads finish.
NotBothDone == ~(\A t \in Threads : pc[t] = "done")
=============================================================================
