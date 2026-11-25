-------------------------------- MODULE OrdersMod --------------------------------
\* Module spec of orders (partial): cancelling an order also returns its stock.
EXTENDS Naturals

CONSTANTS OrderIds

VARIABLES status, cancelled, restocked

vars == <<status, cancelled, restocked>>

TypeOK == /\ status \in [OrderIds -> {"reserved", "cancelled", "paid"}]
          /\ cancelled \subseteq OrderIds
          /\ restocked \subseteq OrderIds

Init == /\ status = [o \in OrderIds |-> "reserved"]
        /\ cancelled = {}
        /\ restocked = {}

\* @code orders.cancel_order
Cancel(o) == /\ status[o] = "reserved"
             /\ status' = [status EXCEPT ![o] = "cancelled"]
             /\ cancelled' = cancelled \cup {o}
             /\ UNCHANGED restocked

\* @code orders.cancel_order
Restock(o) == /\ o \in cancelled
              /\ o \notin restocked
              /\ restocked' = restocked \cup {o}
              /\ UNCHANGED <<status, cancelled>>

\* @saturation
Done == /\ \A o \in OrderIds : o \in restocked
        /\ UNCHANGED vars

Next == \/ \E o \in OrderIds : Cancel(o) \/ Restock(o)
        \/ Done

Spec == Init /\ [][Next]_vars

RestockedWereCancelled == restocked \subseteq cancelled
=============================================================================
