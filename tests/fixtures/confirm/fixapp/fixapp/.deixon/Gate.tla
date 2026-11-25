---------------------------- MODULE Gate ----------------------------
\* fixapp.gates.Gate.offer (thread a) against Gate._close (thread b): a checks the state is not
\* closed, b closes, a appends to the queue of a closed gate. The early-return arm of offer writes
\* the state too, but it is not on the path from the check to the append.
EXTENDS Naturals

VARIABLES
    \* @code Gate.state
    state,
    \* @code Gate.queue
    queue,
    \* per-thread program counter
    pc

Threads == {"a", "b"}

vars == <<state, queue, pc>>

TypeOK == /\ state \in {"open", "closed"}
          /\ queue \in 0..1
          /\ pc \in [Threads -> {"check", "act", "close", "done"}]

Init == /\ state = "open"
        /\ queue = 0
        /\ pc = [t \in Threads |-> IF t = "a" THEN "check" ELSE "close"]

\* @code Gate.offer
\* @at fixapp/gates.py: if self.state == "closed": within Gate.offer
Check(t) == /\ pc[t] = "check"
            /\ pc' = [pc EXCEPT ![t] = IF state = "closed" THEN "done" ELSE "act"]
            /\ UNCHANGED <<state, queue>>

\* @code Gate.offer
Act(t) == /\ pc[t] = "act"
          /\ pc["b"] = "done"
          /\ queue' = queue + 1
          /\ pc' = [pc EXCEPT ![t] = "done"]
          /\ UNCHANGED state

\* @code Gate._close
Close(t) == /\ pc[t] = "close"
            /\ pc["a"] = "act"
            /\ state' = "closed"
            /\ pc' = [pc EXCEPT ![t] = "done"]
            /\ UNCHANGED queue

\* @saturation
Done == /\ \A t \in Threads : pc[t] = "done"
        /\ UNCHANGED vars

Next == \/ \E t \in Threads : Check(t) \/ Act(t) \/ Close(t)
        \/ Done

Spec == Init /\ [][Next]_vars

\* Nothing is queued on a closed gate.
NothingQueuedWhenClosed == state = "closed" => queue = 0
=============================================================================
