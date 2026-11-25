------------------------------- MODULE ShopSystem -------------------------------
\* Composition spec: the orders and payments interfaces together, and a property
\* neither module owns.
EXTENDS Naturals

CONSTANTS OrderIds

VARIABLES status, cancelled, checked, charged

O == INSTANCE Orders_Iface
P == INSTANCE Payments_Iface

vars == <<status, cancelled, checked, charged>>

TypeOK == /\ O!OTypeOK
          /\ P!PTypeOK

Init == /\ O!OInit
        /\ P!PInit

Cancel(o) == /\ O!OCancel(o)
             /\ UNCHANGED <<checked, charged>>

Check(o) == /\ P!PCheck(o)
            /\ UNCHANGED cancelled

Charge(o) == /\ P!PCharge(o)
             /\ UNCHANGED cancelled

\* @saturation
Done == /\ \A o \in OrderIds : status[o] \in {"cancelled", "paid"}
        /\ UNCHANGED vars

Next == \/ \E o \in OrderIds : Cancel(o) \/ Check(o) \/ Charge(o)
        \/ Done

Spec == Init /\ [][Next]_vars

\* @req R5
\* A cancelled order is never charged.
CancelledNeverCharged == cancelled \cap charged = {}
=============================================================================
