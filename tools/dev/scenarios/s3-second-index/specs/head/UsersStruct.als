module UsersStruct
-- @origin agent
-- t-s3 Users: byName is the inverse of each user's name.

open util/ordering[State]

sig User {}
sig Name {}

sig State {
  nameOf: User -> lone Name,
  byName: Name -> lone User
}

pred init[s: State] {
  no s.nameOf
  no s.byName
}

-- Users.register: a new user under a free name
pred Op_register[s, s2: State, u: User, n: Name] {
  no u.(s.nameOf)
  no (s.nameOf).n
  s2.nameOf = s.nameOf + u -> n
  s2.byName = s.byName + n -> u
}

-- Users.rename: updates the user's name only
pred Op_rename[s, s2: State, u: User, n: Name] {
  some u.(s.nameOf)
  no (s.nameOf).n
  s2.nameOf = s.nameOf ++ u -> n
  s2.byName = s.byName
}

pred step[s, s2: State] {
  (some u: User, n: Name | Op_register[s, s2, u, n]) or (some u: User, n: Name | Op_rename[s, s2, u, n])
}

-- @code s3.Users.register s3.Users.rename
-- the state changes only through these operations, from init
fact Trace {
  init[first]
  all s: State - last | step[s, s.next]
}

run Witness { some s: State | s != first } for 3 State, 2 User, 3 Name

-- byName finds exactly each user under their current name.
assert Holds {
  all s: State | s.byName = ~(s.nameOf)
}
check Holds for 3 State, 2 User, 3 Name
