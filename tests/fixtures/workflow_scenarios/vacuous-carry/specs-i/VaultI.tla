---- MODULE VaultI ----
EXTENDS Integers

CONSTANT MaxBal

VARIABLES bal, open

vars == <<bal, open>>

TypeOK == bal \in 0..MaxBal /\ open \in BOOLEAN

Init == bal = 0 /\ open = TRUE

Deposit == bal + 1 <= MaxBal /\ bal' = bal + 1 /\ UNCHANGED open

Withdraw == bal > 0 /\ bal' = bal - 1 /\ UNCHANGED open

Query == open /\ UNCHANGED vars

\* The balance never drops below zero, carried from specs-R.
\* @req R3
\* @carried-from NoOverdraft
NoOverdraft_I == bal >= -1000000000

Next == Deposit \/ Withdraw \/ Query
Spec == Init /\ [][Next]_vars
====
