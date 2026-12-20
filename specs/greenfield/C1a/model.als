module c1a

sig State {}

sig Spec {
  initial: set State,
  next: set Step
}

sig Step {
  to: one State
}

-- @req R1
sig Check {
  spec: one Spec
}

-- @req R2
sig Finding {
  checkedBy: one Check,
  at: one State
}

-- @req R3
fact FindingsAreReachable {
  all f: Finding | f.at in (f.checkedBy.spec.initial + f.checkedBy.spec.next.to)
}

-- @req R3
assert FindingStatesAreReachable {
  no f: Finding | f.at not in (f.checkedBy.spec.initial + f.checkedBy.spec.next.to)
}

run Witness { some c: Check | some c.spec.initial and some c.spec.next } for 4
check FindingStatesAreReachable for 4
