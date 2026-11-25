---------------------------- MODULE Inventory_Iface ----------------------------
\* Published interface of shop.inventory. PARTIAL: reserve only.
\* What other modules may rely on: a reservation takes one unit from the stock row and
\* counts it as sold, and only a reservation changes either.
EXTENDS Naturals

CONSTANTS InitialStock

VARIABLES db, sold

IVars == <<db, sold>>

ITypeOK == /\ db \in [{"stock"} -> 0..InitialStock]
           /\ sold \in 0..InitialStock

IInit == /\ db = [k \in {"stock"} |-> InitialStock]
         /\ sold = 0

\* @code InventoryService.reserve
IReserve == /\ db["stock"] >= 1
            /\ db' = [db EXCEPT !["stock"] = @ - 1]
            /\ sold' = sold + 1

ISpec == IInit /\ [][IReserve]_IVars
=============================================================================
