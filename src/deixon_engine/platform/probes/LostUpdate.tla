------------------------------ MODULE LostUpdate ------------------------------
\* Probe for the database platform modules: two transactions increment one counter
\* by reading it and writing the value read plus one. Under READ COMMITTED an update
\* can be lost; under SERIALIZABLE the second writer cannot commit.
EXTENDS Naturals

CONSTANTS Txns

VARIABLES db, valid, rowlock, pc, seen, committed

Db == INSTANCE Db_ReadCommitted WITH Keys <- {"c"}, Vals <- 0..2

vars == <<db, valid, rowlock, pc, seen, committed>>

TypeOK == /\ Db!DbTypeOK
          /\ pc \in [Txns -> {"idle", "read", "done"}]
          /\ seen \in [Txns -> 0..2]
          /\ committed \in 0..2

Init == /\ Db!DbInit([k \in {"c"} |-> 0])
        /\ pc = [t \in Txns |-> "idle"]
        /\ seen = [t \in Txns |-> 0]
        /\ committed = 0

Read(t) == /\ pc[t] = "idle"
           /\ Db!DbRead(t, "c")
           /\ seen' = [seen EXCEPT ![t] = db["c"]]
           /\ pc' = [pc EXCEPT ![t] = "read"]
           /\ UNCHANGED committed

Write(t) == /\ pc[t] = "read"
            /\ IF Db!DbCanWrite(t, "c")
                  THEN Db!DbWrite(t, "c", seen[t] + 1) /\ committed' = committed + 1
                  ELSE UNCHANGED <<db, valid, rowlock, committed>>
            /\ pc' = [pc EXCEPT ![t] = "done"]
            /\ UNCHANGED seen

\* @saturation
Done == /\ \A t \in Txns : pc[t] = "done"
        /\ UNCHANGED vars

Next == \/ \E t \in Txns : Read(t) \/ Write(t)
        \/ Done

Spec == Init /\ [][Next]_vars

\* Every committed increment is in the counter.
NoLostUpdate == db["c"] = committed
=============================================================================
