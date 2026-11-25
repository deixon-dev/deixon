---- MODULE Good ----
\* Catalogue example, termination: N workers each run one job with a bounded retry loop
\* (for attempt in range(MaxAttempts): try ... except: continue; else give up).
EXTENDS Naturals

\* @bound MaxAttempts attempts
CONSTANTS N, MaxAttempts

Workers == 1..N

VARIABLES pc, attempts
vars == <<pc, attempts>>

Init == pc = [t \in Workers |-> "trying"] /\ attempts = [t \in Workers |-> 0]

Succeed(t) == /\ pc[t] = "trying"
              /\ attempts[t] < MaxAttempts
              /\ attempts' = [attempts EXCEPT ![t] = @ + 1]
              /\ pc' = [pc EXCEPT ![t] = "done"]

Fail(t) == /\ pc[t] = "trying"
           /\ attempts[t] < MaxAttempts
           /\ attempts' = [attempts EXCEPT ![t] = @ + 1]
           /\ UNCHANGED pc

GiveUp(t) == /\ pc[t] = "trying"
             /\ attempts[t] = MaxAttempts
             /\ pc' = [pc EXCEPT ![t] = "done"]
             /\ UNCHANGED attempts

\* @saturation
Done == (\A t \in Workers : pc[t] = "done") /\ UNCHANGED vars

Next == (\E t \in Workers : Succeed(t) \/ Fail(t) \/ GiveUp(t)) \/ Done

\* The catalogue's assumption: weak fairness (WF_vars), or the check proves nothing.
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)

TypeOK == /\ pc \in [Workers -> {"trying", "done"}]
          /\ attempts \in [Workers -> 0..MaxAttempts]

\* Template: Termination == <>(\A t \in <Actors> : <Finished>(t))
\* @origin agent
Finished(t) == pc[t] = "done"

\* @origin agent
Termination == <>(\A t \in Workers : Finished(t))
====
