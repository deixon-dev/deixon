module shelf

sig Key {}
sig Shelf { keys: set Key }

-- @req R1
fact Stores4 { some s: Shelf | #s.keys = 4 }

-- @req C1
fact ShelfHolds3 { all s: Shelf | #s.keys <= 3 }

run Witness { some Shelf } for 4
