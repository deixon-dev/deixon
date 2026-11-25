---------------------------- MODULE Counter_Iface ----------------------------
\* Published interface of counterapp: Counter.incr at statement granularity (read, then write).
EXTENDS Naturals

CONSTANTS Callers

VARIABLES val, tmp, pc

CVars == <<val, tmp, pc>>

CInit == /\ val = 0
         /\ tmp = [t \in Callers |-> 0]
         /\ pc = [t \in Callers |-> "read"]

\* @code Counter.incr
CRead(t) == /\ pc[t] = "read"
            /\ tmp' = [tmp EXCEPT ![t] = val]
            /\ pc' = [pc EXCEPT ![t] = "write"]
            /\ UNCHANGED val

\* @code Counter.incr
CWrite(t) == /\ pc[t] = "write"
             /\ val' = tmp[t] + 1
             /\ pc' = [pc EXCEPT ![t] = "done"]
             /\ UNCHANGED tmp

CSpec == CInit /\ [][\E t \in Callers : CRead(t) \/ CWrite(t)]_CVars
=============================================================================
