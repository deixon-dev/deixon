------------------------------- MODULE Inventory -------------------------------
\* Module spec for shop.inventory. PARTIAL: models reserve only.
\* Slice: no oversell (catalogue: lost update on state with several writers).
\* Deployment: Instances copies of in-process state, each with its own lock; the
\* database's isolation is the platform module instantiated below (set per profile).
EXTENDS Naturals

CONSTANTS Instances, Threads, InitialStock

VARIABLES db, valid, rowlock, pc, seen, lockedBy, sold

Txn == 1..Threads

Db == INSTANCE Db_ReadCommitted WITH Keys <- {"stock"}, Vals <- 0..InitialStock, Txns <- Txn

vars == <<db, valid, rowlock, pc, seen, lockedBy, sold>>

\* Thread t runs in copy InstOf(t); with one copy every thread shares one lock.
InstOf(t) == ((t - 1) % Instances) + 1

TypeOK == /\ Db!DbTypeOK
          /\ pc \in [Txn -> {"idle", "read", "done"}]
          /\ seen \in [Txn -> 0..InitialStock]
          /\ lockedBy \in [1..Instances -> {0} \cup Txn]
          /\ sold \in 0..Threads

Init == /\ Db!DbInit([k \in {"stock"} |-> InitialStock])
        /\ pc = [t \in Txn |-> "idle"]
        /\ seen = [t \in Txn |-> 0]
        /\ lockedBy = [i \in 1..Instances |-> 0]
        /\ sold = 0

\* @code InventoryService.reserve
\* Takes this copy's in-process lock and reads the stock row.
Read(t) == /\ pc[t] = "idle"
           /\ lockedBy[InstOf(t)] = 0
           /\ Db!DbRead(t, "stock")
           /\ lockedBy' = [lockedBy EXCEPT ![InstOf(t)] = t]
           /\ seen' = [seen EXCEPT ![t] = db["stock"]]
           /\ pc' = [pc EXCEPT ![t] = "read"]
           /\ UNCHANGED sold

\* @code InventoryService.reserve
\* Checks the stock it read, writes the decremented value, releases the lock.
Write(t) == /\ pc[t] = "read"
            /\ IF seen[t] >= 1 /\ Db!DbCanWrite(t, "stock")
                  THEN /\ Db!DbWrite(t, "stock", seen[t] - 1)
                       /\ sold' = sold + 1
                  ELSE UNCHANGED <<db, valid, rowlock, sold>>
            /\ lockedBy' = [lockedBy EXCEPT ![InstOf(t)] = 0]
            /\ pc' = [pc EXCEPT ![t] = "done"]
            /\ UNCHANGED seen

\* @saturation
Done == /\ \A t \in Txn : pc[t] = "done"
        /\ UNCHANGED vars

Next == \/ \E t \in Txn : Read(t) \/ Write(t)
        \/ Done

Spec == Init /\ [][Next]_vars

\* Catalogue property (lost update): every unit sold left the stock.
NoOversell == db["stock"] + sold = InitialStock
=============================================================================
