module c12

sig Tool {}
sig Refusal {}

-- @req R1
-- @req R2
sig Skill {
  server: one Server,
  names: set Tool
}

-- @req R3
sig Server {
  serves: set Tool
}

-- @req R3
fact SkillsNameServedTools {
  all s: Skill | s.names in s.server.serves
}

-- @req R4
sig Must {
  skill: one Skill,
  refusal: one Refusal
}

-- @req R3
assert SkillsNameOnlyServedTools {
  no s: Skill | s.names not in s.server.serves
}

run Witness { some Skill and some Must } for 4
check SkillsNameOnlyServedTools for 4
