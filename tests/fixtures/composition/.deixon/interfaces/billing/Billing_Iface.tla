------------------------------ MODULE Billing_Iface ------------------------------
\* Published interface of billing: an order is invoiced, and may be re-invoiced once
\* (a corrected invoice).
EXTENDS Naturals

CONSTANTS OrderIds

VARIABLES invoices

BVars == <<invoices>>

BInit == invoices = [o \in OrderIds |-> 0]

BInvoice(o) == /\ invoices[o] < 2
               /\ invoices' = [invoices EXCEPT ![o] = @ + 1]

BSpec == BInit /\ [][\E o \in OrderIds : BInvoice(o)]_BVars
=============================================================================
