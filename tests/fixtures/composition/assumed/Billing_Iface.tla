------------------------------ MODULE Billing_Iface ------------------------------
\* ASSUMED by orders (billing is not in this clone): each order is invoiced at most once.
EXTENDS Naturals

CONSTANTS OrderIds

VARIABLES invoices

BVars == <<invoices>>

BInit == invoices = [o \in OrderIds |-> 0]

BInvoice(o) == /\ invoices[o] = 0
               /\ invoices' = [invoices EXCEPT ![o] = 1]

BSpec == BInit /\ [][\E o \in OrderIds : BInvoice(o)]_BVars
=============================================================================
