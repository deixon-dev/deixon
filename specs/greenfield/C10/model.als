module c10

sig FaultClass {}

-- @req R1
sig Detector {
  catches: set Fault
}

-- @req R1
fact DetectorsCatchSomething {
  all d: Detector | some d.catches
}

-- @req R2
sig Fault {
  class: one FaultClass
}

-- @req R3
fact EveryFaultIsCaught {
  all f: Fault | some catches.f
}

-- @req R3
assert NoFaultUncaught {
  no f: Fault | no catches.f
}

run Witness { some d: Detector | some f: Fault | f in d.catches } for 4
check NoFaultUncaught for 4
