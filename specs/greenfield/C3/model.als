module c3

sig Sentence {}

-- @req R1
sig Requirement {
  sentence: one Sentence
}

-- @req R2
fact SentencesAreUnique {
  all s: Sentence | lone sentence.s
}

-- @req R3
sig Answer {
  question: one Question
}

-- @req R4
sig Question {
  about: one Requirement
}

-- @req R2
assert SentenceBelongsToAtMostOneRequirement {
  no disj r1, r2: Requirement | r1.sentence = r2.sentence
}

run Witness { some Requirement and some Answer } for 4
check SentenceBelongsToAtMostOneRequirement for 4
