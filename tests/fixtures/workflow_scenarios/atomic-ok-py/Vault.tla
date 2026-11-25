---- MODULE Vault ----
EXTENDS Integers

CONSTANT MaxBal

VARIABLES
    \* @code vault.Vault.bal
    bal,
    \* @code vault.Vault.open
    open

vars == <<bal, open>>

TypeOK == bal \in 0..MaxBal /\ open \in BOOLEAN

Init == bal = 0 /\ open = TRUE

\* @req R1
\* @local: a deposit touches only the vault's own balance
\* @code vault.Vault.deposit
\* @at vault.py: self.bal += 1 within Vault.deposit
Deposit == bal + 1 <= MaxBal /\ bal' = bal + 1 /\ UNCHANGED open

\* @req R2
\* @local: a withdrawal touches only the vault's own balance
\* @code vault.Vault.withdraw
\* @at vault.py: if self.bal > 0: within Vault.withdraw
\* @at vault.py: self.bal -= 1 within Vault.withdraw
Withdraw == bal > 0 /\ bal' = bal - 1 /\ UNCHANGED open

\* @req R4
\* @local: a query only reads the vault's own balance
\* @code vault.Vault.query
\* @at vault.py: return self.bal within Vault.query
Query == open /\ UNCHANGED vars

\* @req R1 R2 R3 R4
NoOverdraft == bal >= 0

\* @inputs none: the vault is closed; nothing comes from outside
Next == Deposit \/ Withdraw \/ Query
Spec == Init /\ [][Next]_vars
====
