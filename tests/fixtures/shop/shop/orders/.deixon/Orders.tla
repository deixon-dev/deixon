-------------------------------- MODULE Orders --------------------------------
\* Module spec for shop.orders. PARTIAL: models place_order only.
\* Relies on shop.inventory through its published interface, never a copy of it.
EXTENDS Naturals, FiniteSets

CONSTANTS InitialStock, OrderIds

VARIABLES db, sold, status

Inv == INSTANCE Inventory_Iface

vars == <<db, sold, status>>

TypeOK == /\ Inv!ITypeOK
          /\ status \in [OrderIds -> {"new", "reserved", "rejected"}]

Init == /\ Inv!IInit
        /\ status = [o \in OrderIds |-> "new"]

\* @code shop.orders.service.place_order
Place(o) == /\ status[o] = "new"
            /\ Inv!IReserve
            /\ status' = [status EXCEPT ![o] = "reserved"]

\* @code shop.orders.service.place_order
Reject(o) == /\ status[o] = "new"
             /\ db["stock"] = 0
             /\ status' = [status EXCEPT ![o] = "rejected"]
             /\ UNCHANGED <<db, sold>>

\* @saturation
Done == /\ \A o \in OrderIds : status[o] # "new"
        /\ UNCHANGED vars

Next == \/ \E o \in OrderIds : Place(o) \/ Reject(o)
        \/ Done

Spec == Init /\ [][Next]_vars

\* Catalogue property (conservation): every reserved order holds exactly one sold unit.
ReservedMatchesSold == Cardinality({o \in OrderIds : status[o] = "reserved"}) = sold

\* Relied on from shop.inventory's interface: no order is reserved beyond the stock.
SoldWithinStock == sold <= InitialStock
=============================================================================
