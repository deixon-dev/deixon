module c8

sig Step {}
sig Test {}

abstract sig Verdict {}
one sig Pass, Refuse extends Verdict {}

-- @req R1
sig Gate {
  guards: one Step,
  negativeTest: lone Test
}

-- @req R2
sig GateRun {
  gate: one Gate,
  verdict: one Verdict
}

-- @req R3
sig RefusingGate in Gate {}

-- @req R3
fact RefusingGatesHaveNegativeTests {
  all g: RefusingGate | some g.negativeTest
}

-- @req R3
assert NoRefusingGateWithoutNegativeTest {
  no g: RefusingGate | no g.negativeTest
}

run Witness { some RefusingGate and some GateRun } for 4
check NoRefusingGateWithoutNegativeTest for 4
