---- MODULE VaultIBuggy ----
EXTENDS Integers, FiniteSets

CONSTANT MaxBal

VARIABLES
    \* @code buggy.Vault.bal
    bal,
    pc

Threads == {"t"}

vars == <<bal, pc>>

TypeOK == bal \in -1..MaxBal /\ pc \in [Threads -> {"run", "done"}]

Init == bal = 0 /\ pc = [t \in Threads |-> "run"]

\* @req R2
\* @code buggy.Vault.withdraw
\* @at buggy.py: self.bal -= 1 within Vault.withdraw
WithdrawBuggy == bal >= 0 /\ bal' = bal - 1 /\ pc' = [t \in Threads |-> "done"]

\* @req R1
\* @code buggy.Vault.deposit
\* @at buggy.py: self.bal += 1 within Vault.deposit
Deposit == bal + 1 <= MaxBal /\ bal' = bal + 1 /\ UNCHANGED pc

\* @req R3
\* No overdraft: the balance never drops below zero.
NoOverdraft == bal >= 0

Next == Deposit \/ WithdrawBuggy
Spec == Init /\ [][Next]_vars
====
