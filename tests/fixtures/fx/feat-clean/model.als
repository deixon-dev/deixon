module labels

sig Box {}
sig Label { box: lone Box }

-- @req R1
fact EveryLabelNames { all l: Label | some l.box }

-- @req C1
fact BoxesArriveSingly { all b: Box | lone box.b }

run Witness { some Label } for 3
