module orders
-- Catalogue example: consistency-coherence (meta-pattern 21), GOOD model.
-- An order system: each line item stores its order (line_items.order_id), and the ORM keeps the
-- order's `items` collection as the other side of that same reference. The model is a snapshot
-- of the tables: an item whose order row is gone has no `order` atom, so the reference is `lone`.
--
-- Template (catalogue consistency-coherence):
--   assert NoDangling { all c: <Child> | some c.<ref> }
--   assert NoOrphan   { all x: <Owned> | some <Owner> <: <owns>.x }
-- Placeholders: <Child> = <Owned> = LineItem, <ref> = order, <Owner> = Order, <owns> = items.

sig Order { items: set LineItem }
sig LineItem { order: lone Order }

-- source: the ORM relationship back_populates, so the collection is the inverse of the FK
fact ItemsMirrorOrderId { items = ~order }
-- source: items are only created through Order.add_item, and line_items.order_id is
-- REFERENCES orders ON DELETE CASCADE, so deleting an order deletes its items
fact ItemsLiveInAnOrder { LineItem in Order.items }

assert NoDangling { all c: LineItem | some c.order }
assert NoOrphan   { all x: LineItem | some Order <: items.x }

run Witness { some o: Order | #o.items > 1 } for 3
check NoDangling for 4
check NoOrphan for 4
