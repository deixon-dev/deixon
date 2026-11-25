module KeyStruct
-- @origin agent
-- t-s2 KeyStore and Tokens: every live token's key is in the store.

open util/ordering[State]

sig Key {}
sig Token {}

sig State {
  keys: set Key,
  uses: Token -> lone Key
}

pred init[s: State] {
  no s.keys
  no s.uses
}

-- KeyStore.add: a new signing key
pred Op_addKey[s, s2: State, k: Key] {
  k not in s.keys
  s2.keys = s.keys + k
  s2.uses = s.uses
}

-- Tokens.issue: a token signed with a live key
pred Op_issue[s, s2: State, t: Token, k: Key] {
  k in s.keys
  no t.(s.uses)
  s2.uses = s.uses + t -> k
  s2.keys = s.keys
}

-- KeyRotation.run: removes an old key
pred Op_rotate[s, s2: State, k: Key] {
  k in s.keys
  s2.keys = s.keys - k
  s2.uses = s.uses
}

pred step[s, s2: State] {
  (some k: Key | Op_addKey[s, s2, k]) or (some t: Token, k: Key | Op_issue[s, s2, t, k]) or (some k: Key | Op_rotate[s, s2, k])
}

-- @code s2.KeyStore.add s2.Tokens.issue s2.KeyRotation.run
-- the state changes only through these operations, from init
fact Trace {
  init[first]
  all s: State - last | step[s, s.next]
}

run Witness { some s: State | s != first } for 5 State, 2 Key, 2 Token

-- Every token's key is still in the store, so it can be verified.
assert Holds {
  all s: State | Token.(s.uses) in s.keys
}
check Holds for 5 State, 2 Key, 2 Token
