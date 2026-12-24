---- MODULE Bad ----
\* Catalogue example, sequential-invariant, with a deliberate flaw: one order object, driven by one actor, moves through
\* the transitions its class writes: add items to the cart, pay, ship, or cancel (refunding a
\* paid order).
EXTENDS Naturals

\* @bound MaxItems items
CONSTANT MaxItems

VARIABLES status, items, paid
vars == <<status, items, paid>>

Init == status = "cart" /\ items = 0 /\ paid = FALSE

AddItem == /\ status = "cart"
           /\ items < MaxItems
           /\ items' = items + 1
           /\ UNCHANGED <<status, paid>>

Pay == /\ status = "cart"
       /\ items > 0
       /\ status' = "paid"
       /\ paid' = TRUE
       /\ UNCHANGED items

\* FLAW: an unlisted transition: ship() checks only that the order is not cancelled, so an
\* unpaid cart can ship.
Ship == /\ status \in {"cart", "paid"}
        /\ status' = "shipped"
        /\ UNCHANGED <<items, paid>>

Cancel == /\ status \in {"cart", "paid"}
          /\ status' = "cancelled"
          /\ paid' = FALSE
          /\ UNCHANGED items

\* @saturation
Done == status \in {"shipped", "cancelled"} /\ UNCHANGED vars

Next == AddItem \/ Pay \/ Ship \/ Cancel \/ Done

Spec == Init /\ [][Next]_vars

\* Template: TypeOK  == <EveryVariableInItsType>
TypeOK == /\ status \in {"cart", "paid", "shipped", "cancelled"}
          /\ items \in 0..MaxItems
          /\ paid \in BOOLEAN

\* Template: <Inv>   == <InvariantAfterEveryOperation>
\* Nothing ships unless it is paid for.
ShippedOnlyIfPaid == status = "shipped" => paid /\ items > 0
====
