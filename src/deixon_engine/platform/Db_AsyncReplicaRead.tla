--------------------------- MODULE Db_AsyncReplicaRead ---------------------------
\* Platform module: writes go to the primary; reads are served by a
\* replica that catches up asynchronously, at any later time.
\*
\* Trust statement: assumes replication eventually copies the primary to the replica
\* and that a replica never shows a value the primary did not hold. Models one replica
\* and whole-state catch-up; lag is unbounded within the model's steps. A client that
\* reads its own write from the replica can see the old value.
\* Stronger sibling: Db_SyncReplicaRead (same operators; the replica is updated in the
\* same step as the primary).
EXTENDS Naturals

CONSTANTS Keys, Vals

VARIABLES primary, replica

ReplVars == <<primary, replica>>

ReplTypeOK == /\ primary \in [Keys -> Vals]
              /\ replica \in [Keys -> Vals]

ReplInit(init) == /\ primary = init
                  /\ replica = init

\* A write commits on the primary only.
ReplWrite(k, v) == /\ primary' = [primary EXCEPT ![k] = v]
                   /\ UNCHANGED replica

\* What a read returns: the replica's value.
ReplRead(k) == replica[k]

\* Replication catches up, whenever it happens to.
ReplCatchUp == /\ replica # primary
               /\ replica' = primary
               /\ UNCHANGED primary
=============================================================================
