----------------------------- MODULE Payments_Iface -----------------------------
\* Published interface of payments: check that an order is reserved, then charge it.
EXTENDS Naturals

CONSTANTS OrderIds

VARIABLES status, checked, charged

PVars == <<status, checked, charged>>

PTypeOK == /\ checked \subseteq OrderIds
           /\ charged \subseteq OrderIds

PInit == /\ checked = {}
         /\ charged = {}

\* @code payments.charge
PCheck(o) == /\ status[o] = "reserved"
             /\ o \notin checked
             /\ checked' = checked \cup {o}
             /\ UNCHANGED <<status, charged>>

\* @code payments.charge
PCharge(o) == /\ o \in checked
              /\ status[o] = "reserved"
              /\ o \notin charged
              /\ charged' = charged \cup {o}
              /\ status' = [status EXCEPT ![o] = "paid"]
              /\ UNCHANGED checked

PSpec == PInit /\ [][\E o \in OrderIds : PCheck(o) \/ PCharge(o)]_PVars
=============================================================================
