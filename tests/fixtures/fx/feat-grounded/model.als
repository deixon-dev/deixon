module counterf

sig Press { pre: one Int, post: one Int }

-- @req R1
fact Raises { all p: Press | p.post = p.pre.plus[1] }

-- @req C1
fact Shows0to2 { all p: Press | p.pre >= 0 and p.pre <= 2 }

run Witness { some Press } for 3 but 5 Int
