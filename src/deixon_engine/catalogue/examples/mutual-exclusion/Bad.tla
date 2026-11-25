---- MODULE Bad ----
\* Catalogue example, mutual-exclusion, with a deliberate flaw: the worker checks the lock and
\* takes it in two separate steps (if not locked: ... locked = True), so another worker can
\* run between the check and the act.
EXTENDS Naturals

CONSTANT N

Procs == 1..N

VARIABLES pc, lock
vars == <<pc, lock>>

Init == pc = [p \in Procs |-> "idle"] /\ lock = 0

\* FLAW: check ...
Check(p) == /\ pc[p] = "idle"
            /\ lock = 0
            /\ pc' = [pc EXCEPT ![p] = "checked"]
            /\ UNCHANGED lock

\* ... then act, without checking again.
Take(p) == /\ pc[p] = "checked"
           /\ lock' = p
           /\ pc' = [pc EXCEPT ![p] = "cs"]

Release(p) == /\ pc[p] = "cs"
              /\ lock' = 0
              /\ pc' = [pc EXCEPT ![p] = "done"]

\* @saturation
Done == (\A p \in Procs : pc[p] = "done") /\ UNCHANGED vars

Next == (\E p \in Procs : Check(p) \/ Take(p) \/ Release(p)) \/ Done

Spec == Init /\ [][Next]_vars

TypeOK == /\ pc \in [Procs -> {"idle", "checked", "cs", "done"}]
          /\ lock \in 0..N

InCritical(a) == pc[a] = "cs"

\* Template: MutualExclusion == \A a, b \in <Actors> : a # b => ~(<InCritical>(a) /\ <InCritical>(b))
MutualExclusion == \A a, b \in Procs : a # b => ~(InCritical(a) /\ InCritical(b))
====
