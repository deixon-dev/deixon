------------------------------- MODULE StaleRead -------------------------------
\* Probe: a client writes, then reads its own write back from where reads are served.
\* Db_AsyncReplicaRead admits a stale read; Db_SyncReplicaRead excludes it.
EXTENDS Naturals

VARIABLES primary, replica, pc, got

Repl == INSTANCE Db_AsyncReplicaRead WITH Keys <- {"k"}, Vals <- 0..1

vars == <<primary, replica, pc, got>>

TypeOK == /\ Repl!ReplTypeOK
          /\ pc \in {"write", "read", "done"}
          /\ got \in 0..1

Init == /\ Repl!ReplInit([k \in {"k"} |-> 0])
        /\ pc = "write"
        /\ got = 0

Write == /\ pc = "write"
         /\ Repl!ReplWrite("k", 1)
         /\ pc' = "read"
         /\ UNCHANGED got

Read == /\ pc = "read"
        /\ got' = Repl!ReplRead("k")
        /\ pc' = "done"
        /\ UNCHANGED <<primary, replica>>

CatchUp == /\ Repl!ReplCatchUp
           /\ UNCHANGED <<pc, got>>

\* @saturation
Done == /\ pc = "done"
        /\ UNCHANGED vars

Next == Write \/ Read \/ CatchUp \/ Done

Spec == Init /\ [][Next]_vars

\* The client sees what it wrote.
ReadYourWrites == pc = "done" => got = 1
=============================================================================
