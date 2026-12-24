---- MODULE Good ----
\* Catalogue example, interleaving: N buyers race for Stock items. Each buyer takes an item with
\* one conditional update (UPDATE item SET stock = stock - 1 WHERE stock > 0), or gives up when
\* the item is sold out. Whatever order the buyers' steps take, stock never goes negative.
EXTENDS Integers

CONSTANTS N, Stock

Buyers == 1..N

VARIABLES stock, pc
vars == <<stock, pc>>

Init == stock = Stock /\ pc = [t \in Buyers |-> "start"]

\* Check and decrement in one step (a conditional UPDATE).
Buy(t) == /\ pc[t] = "start"
          /\ stock > 0
          /\ stock' = stock - 1
          /\ pc' = [pc EXCEPT ![t] = "done"]

GiveUp(t) == /\ pc[t] = "start"
             /\ stock <= 0
             /\ pc' = [pc EXCEPT ![t] = "done"]
             /\ UNCHANGED stock

\* @saturation
Done == (\A t \in Buyers : pc[t] = "done") /\ UNCHANGED vars

Next == (\E t \in Buyers : Buy(t) \/ GiveUp(t)) \/ Done

Spec == Init /\ [][Next]_vars

TypeOK == /\ stock \in (-N)..Stock
          /\ pc \in [Buyers -> {"start", "done"}]

\* Template: <Invariant> == <StatePredicateThatMustAlwaysHold>
\* The stock never drops below zero.
StockNonNegative == stock >= 0
====
