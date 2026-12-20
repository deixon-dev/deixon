module c9

sig Timeout {}
sig Budget {}
sig Bound {}

-- @req R1
sig Run {
  timeout: one Timeout,
  budget: one Budget
}

-- @req R2
sig Verdict {
  produced: one Run,
  bound: one Bound
}

-- @req R3
fact OneVerdictPerRun {
  all r: Run | lone produced.r
}

-- @req R3
assert RunYieldsAtMostOneVerdict {
  no disj v1, v2: Verdict | v1.produced = v2.produced
}

run Witness { some Run and some Verdict } for 4
check RunYieldsAtMostOneVerdict for 4
