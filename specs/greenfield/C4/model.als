module c4

sig Evidence {}
sig Bound {}

-- @req R1
sig Claim {
  evidence: one Evidence
}

-- @req R2
fact EvidenceBacksOneClaim {
  all e: Evidence | lone evidence.e
}

-- @req R3
sig Verdict {
  bound: one Bound
}

-- @req R2
assert EvidenceBacksAtMostOneClaim {
  no disj c1, c2: Claim | c1.evidence = c2.evidence
}

run Witness { some Claim and some Verdict } for 4
check EvidenceBacksAtMostOneClaim for 4
