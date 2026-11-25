----------------------------- MODULE Db_Serializable -----------------------------
\* Platform module: a relational database at SERIALIZABLE.
\*
\* Trust statement: assumes the database honours its declared isolation level. Same
\* operators as Db_ReadCommitted; the difference is DbCanWrite: a transaction whose read
\* of k another transaction has since overwritten cannot commit a write to k (the
\* database aborts it with a serialization failure). The client decides what an abort
\* does — typically the operation fails.
EXTENDS Naturals

CONSTANTS Keys, Vals, Txns

VARIABLES db, valid, rowlock

DbVars == <<db, valid, rowlock>>

NoTxn == 0

DbTypeOK == /\ db \in [Keys -> Vals]
            /\ valid \in [Txns -> [Keys -> BOOLEAN]]
            /\ rowlock \in [Keys -> Txns \cup {NoTxn}]

DbInit(init) == /\ db = init
                /\ valid = [t \in Txns |-> [k \in Keys |-> FALSE]]
                /\ rowlock = [k \in Keys |-> NoTxn]

DbRead(t, k) == /\ rowlock[k] \in {NoTxn, t}
                /\ valid' = [valid EXCEPT ![t][k] = TRUE]
                /\ UNCHANGED <<db, rowlock>>

\* First committer wins: a write commits only if t's read of k is still current.
DbCanWrite(t, k) == /\ rowlock[k] \in {NoTxn, t}
                    /\ valid[t][k]

DbWrite(t, k, v) == /\ rowlock[k] \in {NoTxn, t}
                    /\ db' = [db EXCEPT ![k] = v]
                    /\ valid' = [o \in Txns |-> IF o = t THEN valid[o] ELSE [valid[o] EXCEPT ![k] = FALSE]]
                    /\ UNCHANGED rowlock

DbLock(t, k) == /\ rowlock[k] = NoTxn
                /\ rowlock' = [rowlock EXCEPT ![k] = t]
                /\ valid' = [valid EXCEPT ![t][k] = TRUE]
                /\ UNCHANGED db

DbUnlock(t, k) == /\ rowlock[k] = t
                  /\ rowlock' = [rowlock EXCEPT ![k] = NoTxn]
                  /\ UNCHANGED <<db, valid>>
=============================================================================
