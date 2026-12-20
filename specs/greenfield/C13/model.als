module c13

sig Jar {}
sig Backend {}

-- @req R2
sig CheckerRun {
  jar: one Jar,
  backend: one Backend
}

-- @req R1
sig Verdict {
  produced: one CheckerRun
}

-- @req R3
sig PresentBackend in Backend {}

-- @req R3
fact VerdictsNeedPresentBackends {
  all v: Verdict | v.produced.backend in PresentBackend
}

-- @req R3
assert NoVerdictFromAbsentBackend {
  no v: Verdict | v.produced.backend not in PresentBackend
}

run Witness { some Verdict and some PresentBackend } for 4
check NoVerdictFromAbsentBackend for 4
