---- MODULE Reservation ----
\* Clean control: written to the plan's TLA+ authoring rules. Every lint must accept it.
EXTENDS Naturals

\* @bound MaxStock reserved
CONSTANT MaxStock

VARIABLES stock, reserved, done
vars == <<stock, reserved, done>>

Init == stock = MaxStock /\ reserved = 0 /\ done = FALSE

\* @code InventoryService.reserve
Reserve == /\ reserved < MaxStock
           /\ reserved' = reserved + 1
           /\ stock' = stock - 1
           /\ UNCHANGED done

\* @code InventoryService.close
Finish == /\ reserved = MaxStock
          /\ ~done
          /\ done' = TRUE
          /\ UNCHANGED <<stock, reserved>>

\* End: every unit is reserved and the run is closed.
\* @saturation
Done == done /\ UNCHANGED vars

Next == Reserve \/ Finish \/ Done

Spec == Init /\ [][Next]_vars /\ WF_vars(Reserve) /\ WF_vars(Finish)

TypeOK == /\ stock \in 0..MaxStock
          /\ reserved \in 0..MaxStock
          /\ done \in BOOLEAN

\* @req R1
Conserved == stock + reserved = MaxStock

\* @req R2
EventuallyClosed == <>done
====
