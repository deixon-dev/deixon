---- MODULE Good ----
\* Catalogue example, mutual-exclusion: a tiny in-process lock that N workers take with one
\* atomic test-and-set (threading.Lock.acquire), use, and release.
EXTENDS Naturals

CONSTANT N

Procs == 1..N

VARIABLES pc, lock
vars == <<pc, lock>>

Init == pc = [p \in Procs |-> "idle"] /\ lock = 0

\* Test and set in one step: the lock is free, and this worker takes it.
Acquire(p) == /\ pc[p] = "idle"
              /\ lock = 0
              /\ lock' = p
              /\ pc' = [pc EXCEPT ![p] = "cs"]

Release(p) == /\ pc[p] = "cs"
              /\ lock' = 0
              /\ pc' = [pc EXCEPT ![p] = "done"]

\* End: every worker has used the resource once.
\* @saturation
Done == (\A p \in Procs : pc[p] = "done") /\ UNCHANGED vars

Next == (\E p \in Procs : Acquire(p) \/ Release(p)) \/ Done

Spec == Init /\ [][Next]_vars

TypeOK == /\ pc \in [Procs -> {"idle", "cs", "done"}]
          /\ lock \in 0..N

InCritical(a) == pc[a] = "cs"

\* Template: MutualExclusion == \A a, b \in <Actors> : a # b => ~(<InCritical>(a) /\ <InCritical>(b))
MutualExclusion == \A a, b \in Procs : a # b => ~(InCritical(a) /\ InCritical(b))
====
