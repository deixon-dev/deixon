module OrderStruct
-- @origin agent
-- t-s1 Order: total counts the items (each priced 1 here). addItem keeps them together.

open util/ordering[State]

sig Item {}

sig State {
  items: set Item,
  total: Int
}

pred init[s: State] {
  no s.items
  s.total = 0
}

-- Order.addItem: adds the item and its price to the total
pred Op_addItem[s, s2: State, i: Item] {
  i not in s.items
  s2.items = s.items + i
  s2.total = plus[s.total, 1]
}

-- OrderImport.load: adds the item to the order's list directly
pred Op_importItem[s, s2: State, i: Item] {
  i not in s.items
  s2.items = s.items + i
  s2.total = s.total
}

pred step[s, s2: State] {
  (some i: Item | Op_addItem[s, s2, i]) or (some i: Item | Op_importItem[s, s2, i])
}

-- @code s1.Order.addItem s1.OrderImport.load
-- the state changes only through these operations, from init
fact Trace {
  init[first]
  all s: State - last | step[s, s.next]
}

run Witness { some s: State | s != first } for 4 State, 3 Item, 4 Int

-- The total is the number of items: an invoice sums what the order holds.
assert Holds {
  all s: State | s.total = #s.items
}
check Holds for 4 State, 3 Item, 4 Int
