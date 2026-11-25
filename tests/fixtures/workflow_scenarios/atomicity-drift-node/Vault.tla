---- MODULE Vault ----
EXTENDS Integers

CONSTANT MaxBal

VARIABLES
    \* @code vault.bal
    bal,
    \* @code vault.open
    open

vars == <<bal, open>>

TypeOK == bal \in 0..MaxBal /\ open \in BOOLEAN

Init == bal = 0 /\ open = TRUE

\* @req R1
\* @local: a deposit touches only the vault's own balance
\* @code vault.deposit
\* @at vault.js: bal += 1 within vault.deposit
Deposit == bal + 1 <= MaxBal /\ bal' = bal + 1 /\ UNCHANGED open

\* @req R2
\* @local: a withdrawal touches only the vault's own balance
\* @code vault.withdraw
\* @at vault.js: const n = bal within vault.withdraw
\* @at vault.js: bal = n - 1 within vault.withdraw
Withdraw == bal > 0 /\ bal' = bal - 1 /\ UNCHANGED open

\* @req R4
\* @local: a query only reads the vault's own balance
\* @code vault.query
\* @at vault.js: return bal within vault.query
Query == open /\ UNCHANGED vars

\* @req R1 R2 R3 R4
NoOverdraft == bal >= 0

\* @inputs none: the vault is closed; nothing comes from outside
Next == Deposit \/ Withdraw \/ Query
Spec == Init /\ [][Next]_vars
====
