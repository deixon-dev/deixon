---------------------------- MODULE Db_ReadCommitted ----------------------------
\* Platform module: a relational database at READ COMMITTED.
\*
\* Trust statement: assumes the database honours its declared isolation level. Models
\* single-statement reads of the latest committed value and autocommitted writes. No
\* write-write conflict is detected, so a read-modify-write spread over two statements
\* by two transactions can lose an update. Row locks (SELECT ... FOR UPDATE) are
\* modelled by DbLock / DbUnlock.
\*
\* A client spec declares the variables Db_db, Db_valid and Db_rowlock, and instantiates this
\* module with its own Keys, Vals and Txns. Its actions call DbRead in the step that
\* copies db[k], and DbWrite in the step that writes; DbCanWrite says whether the write
\* commits. The sibling Db_Serializable has the same operators and refuses a write whose
\* earlier read another transaction has since overwritten.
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

\* SELECT k: the client copies db[k] in the same step.
DbRead(t, k) == /\ rowlock[k] \in {NoTxn, t}
                /\ valid' = [valid EXCEPT ![t][k] = TRUE]
                /\ UNCHANGED <<db, rowlock>>

\* READ COMMITTED checks nothing at write time.
DbCanWrite(t, k) == rowlock[k] \in {NoTxn, t}

\* UPDATE k = v, autocommitted. Every other transaction's read of k is now stale.
DbWrite(t, k, v) == /\ rowlock[k] \in {NoTxn, t}
                    /\ db' = [db EXCEPT ![k] = v]
                    /\ valid' = [o \in Txns |-> IF o = t THEN valid[o] ELSE [valid[o] EXCEPT ![k] = FALSE]]
                    /\ UNCHANGED rowlock

\* SELECT ... FOR UPDATE: take k's row lock (blocks while another transaction holds it).
DbLock(t, k) == /\ rowlock[k] = NoTxn
                /\ rowlock' = [rowlock EXCEPT ![k] = t]
                /\ valid' = [valid EXCEPT ![t][k] = TRUE]
                /\ UNCHANGED db

DbUnlock(t, k) == /\ rowlock[k] = t
                  /\ rowlock' = [rowlock EXCEPT ![k] = NoTxn]
                  /\ UNCHANGED <<db, valid>>
=============================================================================
