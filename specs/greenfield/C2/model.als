module c2

sig Tree {}
sig Property {}
sig Slice {}

-- @req R1
sig Review {
  base: one Tree,
  head: one Tree
}

-- @req R2
sig GoldenEntry {
  property: one Property,
  slice: one Slice
}

-- @req R3
sig Finding {
  review: one Review,
  touches: one Slice
}

-- @req R4
fact GoldenPinsAreUnique {
  all p: Property | lone property.p
}

-- @req R4
assert PropertyPinnedAtMostOnce {
  no disj e1, e2: GoldenEntry | e1.property = e2.property
}

run Witness { some Review and some GoldenEntry } for 4
check PropertyPinnedAtMostOnce for 4
