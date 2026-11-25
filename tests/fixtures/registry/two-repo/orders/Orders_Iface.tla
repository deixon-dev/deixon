------------------------------ MODULE Orders_Iface ------------------------------
\* Published interface of orders: an order that is still reserved can be cancelled.
EXTENDS Naturals

CONSTANTS OrderIds

VARIABLES status, cancelled

OVars == <<status, cancelled>>

OTypeOK == /\ status \in [OrderIds -> {"reserved", "cancelled", "paid"}]
           /\ cancelled \subseteq OrderIds

OInit == /\ status = [o \in OrderIds |-> "reserved"]
         /\ cancelled = {}

\* @code orders.cancel_order
OCancel(o) == /\ status[o] = "reserved"
              /\ status' = [status EXCEPT ![o] = "cancelled"]
              /\ cancelled' = cancelled \cup {o}

OSpec == OInit /\ [][\E o \in OrderIds : OCancel(o)]_OVars
=============================================================================
