module PermsStruct
-- @origin agent
-- t-s5 Perms: authorize reads the cache, which must agree with the stored grants.

open util/ordering[State]

sig User {}
sig Perm {}

sig State {
  granted: User -> Perm,
  cached: User -> Perm
}

pred init[s: State] {
  no s.granted
  no s.cached
}

-- Perms.grant: stores the grant and refreshes the cache
pred Op_grant[s, s2: State, u: User, p: Perm] {
  s2.granted = s.granted + u -> p
  s2.cached = s.cached + u -> p
}

-- Perms.revoke: deletes the grant (new); the cache is not touched
pred Op_revoke[s, s2: State, u: User, p: Perm] {
  u -> p in s.granted
  s2.granted = s.granted - u -> p
  s2.cached = s.cached
}

pred step[s, s2: State] {
  (some u: User, p: Perm | Op_grant[s, s2, u, p]) or (some u: User, p: Perm | Op_revoke[s, s2, u, p])
}

-- @code s5.Perms.grant s5.Perms.revoke
-- the state changes only through these operations, from init
fact Trace {
  init[first]
  all s: State - last | step[s, s.next]
}

run Witness { some s: State | s != first } for 4 State, 1 User, 1 Perm

-- The cache allows exactly what is granted: a revoked permission is no longer allowed.
assert Holds {
  all s: State | s.cached = s.granted
}
check Holds for 4 State, 1 User, 1 Perm
