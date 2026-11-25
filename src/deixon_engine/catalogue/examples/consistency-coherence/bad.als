module orders_bad
-- Catalogue example: consistency-coherence (meta-pattern 21), BAD model.
-- Same model as good.als with one deliberate flaw: deleting an order does not cascade.
--
-- Template (catalogue consistency-coherence):
--   assert NoDangling { all c: <Child> | some c.<ref> }
--   assert NoOrphan   { all x: <Owned> | some <Owner> <: <owns>.x }

sig Order { items: set LineItem }
sig LineItem { order: lone Order }

fact ItemsMirrorOrderId { items = ~order }
-- FLAW: line_items.order_id has no ON DELETE CASCADE and Order.delete removes only the order
-- row, so its items survive with an order_id that resolves to nothing. The fact that every
-- item lives in an order (ItemsLiveInAnOrder in good.als) no longer holds and is dropped.

assert NoDangling { all c: LineItem | some c.order }
assert NoOrphan   { all x: LineItem | some Order <: items.x }

run Witness { some o: Order | #o.items > 1 } for 3
check NoDangling for 4
check NoOrphan for 4
