module c14

sig Reproduction {}
sig Approval {}
sig Bundle {}

-- @req R1
sig Finding {
  reproduction: one Reproduction
}

-- @req R2
sig Filing {
  finding: one Finding,
  approval: one Approval,
  bundle: one Bundle
}

-- @req R3
sig Redacted in Bundle {}

-- @req R3
fact FilingsUseRedactedBundles {
  all f: Filing | f.bundle in Redacted
}

-- @req R3
assert NoFilingWithUnredactedBundle {
  no f: Filing | f.bundle not in Redacted
}

run Witness { some Filing and some Redacted } for 4
check NoFilingWithUnredactedBundle for 4
