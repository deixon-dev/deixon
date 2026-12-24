---- MODULE Bad ----
\* Catalogue example, interleaving, with a deliberate flaw: N buyers race for Stock items. Each buyer
\* reads the stock, and, if it is positive, writes it back decremented in a second statement
\* (if item.stock > 0: item.stock -= 1; item.save()), or gives up when the item is sold out.
EXTENDS Integers

CONSTANTS N, Stock

Buyers == 1..N

VARIABLES stock, pc
vars == <<stock, pc>>

Init == stock = Stock /\ pc = [t \in Buyers |-> "start"]

\* FLAW: check ...
Check(t) == /\ pc[t] = "start"
            /\ stock > 0
            /\ pc' = [pc EXCEPT ![t] = "checked"]
            /\ UNCHANGED stock

\* ... then act, after other buyers may have taken the last item.
Take(t) == /\ pc[t] = "checked"
           /\ stock' = stock - 1
           /\ pc' = [pc EXCEPT ![t] = "done"]

GiveUp(t) == /\ pc[t] = "start"
             /\ stock <= 0
             /\ pc' = [pc EXCEPT ![t] = "done"]
             /\ UNCHANGED stock

\* @saturation
Done == (\A t \in Buyers : pc[t] = "done") /\ UNCHANGED vars

Next == (\E t \in Buyers : Check(t) \/ Take(t) \/ GiveUp(t)) \/ Done

Spec == Init /\ [][Next]_vars

TypeOK == /\ stock \in (-N)..Stock
          /\ pc \in [Buyers -> {"start", "checked", "done"}]

\* Template: <Invariant> == <StatePredicateThatMustAlwaysHold>
\* The stock never drops below zero.
StockNonNegative == stock >= 0
====
