--------------------------- MODULE Db_SyncReplicaRead ---------------------------
\* Platform module: reads are served by a replica that is updated in
\* the same step as the primary (synchronous replication, or reads from the primary).
\*
\* Trust statement: assumes the database acknowledges a write only once the replica that
\* serves reads holds it. The stronger sibling of Db_AsyncReplicaRead, with the same
\* operators; ReplCatchUp is never enabled because the copies never differ.
EXTENDS Naturals

CONSTANTS Keys, Vals

VARIABLES primary, replica

ReplVars == <<primary, replica>>

ReplTypeOK == /\ primary \in [Keys -> Vals]
              /\ replica \in [Keys -> Vals]

ReplInit(init) == /\ primary = init
                  /\ replica = init

ReplWrite(k, v) == /\ primary' = [primary EXCEPT ![k] = v]
                   /\ replica' = [replica EXCEPT ![k] = v]

ReplRead(k) == replica[k]

ReplCatchUp == /\ replica # primary
               /\ replica' = primary
               /\ UNCHANGED primary
=============================================================================
