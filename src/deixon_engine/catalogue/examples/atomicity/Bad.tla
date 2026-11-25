---- MODULE Bad ----
\* Catalogue example, atomicity, with a deliberate flaw: N transfer threads each move 1 from account a to account b in
\* two statements (a -= 1; b += 1) while holding a lock; an auditor thread reads both balances
\* (observed = a + b) and must never see the money in flight.
EXTENDS Naturals

CONSTANT N

Transfers == 1..N
Total == 2 * N
NotObserved == Total + 1

VARIABLES a, b, lock, pc, observed
vars == <<a, b, lock, pc, observed>>

Init == /\ a = N /\ b = N
        /\ lock = 0
        /\ pc = [t \in Transfers |-> "start"]
        /\ observed = NotObserved

Debit(t) == /\ pc[t] = "start"
            /\ lock = 0
            /\ lock' = t
            /\ a' = a - 1
            /\ pc' = [pc EXCEPT ![t] = "mid"]
            /\ UNCHANGED <<b, observed>>

Credit(t) == /\ pc[t] = "mid"
             /\ b' = b + 1
             /\ lock' = 0
             /\ pc' = [pc EXCEPT ![t] = "done"]
             /\ UNCHANGED <<a, observed>>

\* FLAW: the auditor reads both balances without taking the lock (the guard "lock = 0" is
\* missing), so it can read between a transfer's debit and its credit.
Audit == /\ observed' = a + b
         /\ UNCHANGED <<a, b, lock, pc>>

\* @saturation
Done == (\A t \in Transfers : pc[t] = "done") /\ UNCHANGED vars

Next == Audit \/ (\E t \in Transfers : Debit(t) \/ Credit(t)) \/ Done

Spec == Init /\ [][Next]_vars

TypeOK == /\ a \in 0..N
          /\ b \in N..Total
          /\ lock \in 0..N
          /\ pc \in [Transfers -> {"start", "mid", "done"}]
          /\ observed \in 0..NotObserved

MidOperation(t) == pc[t] = "mid"
\* The state a transfer leaves between its two statements: the total, one unit short.
PartialState(t) == Total - 1
ObservedByOthers(s) == observed = s

\* Template: NoTornState == \A t \in <Actors> : <MidOperation>(t) => ~<ObservedByOthers>(<PartialState>(t))
NoTornState == \A t \in Transfers : MidOperation(t) => ~ObservedByOthers(PartialState(t))
====
