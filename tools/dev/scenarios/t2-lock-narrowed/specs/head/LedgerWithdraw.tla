---- MODULE LedgerWithdraw ----
\* @origin agent
\* Two payment-pool threads withdraw 60 each from a balance of 100. Property: no withdrawal is lost (two successful
\* withdrawals of 60 are impossible, and every success is reflected in the balance).
EXTENDS Integers

VARIABLES
    \* @origin agent
    \* @code t2.Ledger.balance
    balance,
    \* @origin agent
    \* @ghost
    \* what each thread read
    seen,
    \* @origin agent
    \* @ghost
    \* the withdrawals that returned true
    paid,
    pc

\* @origin agent
Threads == {1, 2}

vars == <<balance, seen, paid, pc>>

\* @origin agent
TypeOK == balance \in -20..100 /\ seen \in [Threads -> 0..100] /\ paid \in 0..2
          /\ pc \in [Threads -> {"read", "write", "done"}]

\* @origin agent
Init == balance = 100 /\ seen = [t \in Threads |-> 0] /\ paid = 0 /\ pc = [t \in Threads |-> "read"]

\* @origin agent
\* @code t2.Ledger.withdraw
\* @at src/main/java/t2/Ledger.java: seen = balance; within Ledger.withdraw
Read(t) == pc[t] = "read" /\ seen' = [seen EXCEPT ![t] = balance]
           /\ pc' = [pc EXCEPT ![t] = IF balance < 60 THEN "done" ELSE "write"] /\ UNCHANGED <<balance, paid>>

\* @origin agent
\* @code t2.Ledger.withdraw
\* @at src/main/java/t2/Ledger.java: synchronized (lock) { within Ledger.withdraw occurrence 2
Write(t) == pc[t] = "write" /\ balance' = seen[t] - 60 /\ paid' = paid + 1 /\ pc' = [pc EXCEPT ![t] = "done"]
            /\ UNCHANGED seen

\* @origin agent
Done == (\A t \in Threads : pc[t] = "done") /\ UNCHANGED vars

\* @origin agent
Next == (\E t \in Threads : Read(t) \/ Write(t)) \/ Done

\* @origin agent
Spec == Init /\ [][Next]_vars

\* @origin agent
\* Every successful withdrawal is taken from the balance.
NoLostWithdrawal == balance = 100 - 60 * paid
====
