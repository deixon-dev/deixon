module c6

sig Contract {}
sig Grade {}

-- @req R1
sig Language {
  contract: one Contract,
  grade: one Grade
}

-- @req R2
fact EveryContractServesALanguage {
  all c: Contract | some contract.c
}

-- @req R3
fact GradesAreShared {
  all g: Grade | some grade.g
}

-- @req R2
assert NoContractUnserved {
  no c: Contract | no contract.c
}

run Witness { some Language } for 4
check NoContractUnserved for 4
