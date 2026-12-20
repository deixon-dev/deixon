module c1b

sig Structure {}
sig Requirement {}

sig Model {
  structures: set Structure
}

-- @req R1
sig Check {
  model: one Model
}

-- @req R2
sig Finding {
  checkedBy: one Check,
  violates: one Requirement,
  at: one Structure
}

-- @req R3
fact FindingsAreInModel {
  all f: Finding | f.at in f.checkedBy.model.structures
}

-- @req R4
sig Pattern {
  appliedBy: one Check
}

-- @req R3
assert FindingStructuresAreInModel {
  no f: Finding | f.at not in f.checkedBy.model.structures
}

run Witness { some Finding and some Pattern } for 4
check FindingStructuresAreInModel for 4
