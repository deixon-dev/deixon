---- MODULE Good ----
\* Catalogue example, sequential-invariant: one order object, driven by one actor, moves through
\* the transitions its class writes: add items to the cart, pay, ship, or cancel (refunding a
\* paid order). Only a paid order can ship.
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

\* Shipping is allowed only from "paid".
Ship == /\ status = "paid"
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
