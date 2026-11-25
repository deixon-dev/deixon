module TierTreeStruct
-- @origin agent
-- com.example.tix.TierTree (pattern: hierarchy-containment). parentOf maps each tier but "base" to its parent.
-- reparent's comment requires the new parent not to be the tier or below it. Promotions.end moves a tier under
-- "base", which always meets it. TierImporter.apply moves a tier under any listed parent, which reparent does not
-- check. Scopes are exact: 5 State is 4 steps.

open util/ordering[State]

sig Tier {}
one sig Base extends Tier {}

sig State {
  tiers: set Tier,
  parentOf: Tier -> lone Tier
}

pred init[s: State] {
  s.tiers = Base
  no s.parentOf
}

-- TierTree.addTier: a new tier under an existing one
pred Op_addTier[s, s2: State, t, p: Tier] {
  p in s.tiers
  t not in s.tiers
  s2.tiers = s.tiers + t
  s2.parentOf = s.parentOf + t -> p
}

-- Promotions.end calls TierTree.reparent(tier, "base"), the only call of reparent
pred Op_endPromotion[s, s2: State, t: Tier] {
  t in s.tiers - Base
  s2.tiers = s.tiers
  s2.parentOf = s.parentOf ++ t -> Base
}

-- TierImporter.apply calls TierTree.reparent(tier, parent) for each line: reparent checks both exist, nothing more
pred Op_importMove[s, s2: State, t, p: Tier] {
  t in s.tiers - Base
  p in s.tiers
  s2.tiers = s.tiers
  s2.parentOf = s.parentOf ++ t -> p
}

pred step[s, s2: State] {
  (some t, p: Tier | Op_addTier[s, s2, t, p]) or (some t: Tier | Op_endPromotion[s, s2, t])
    or (some t, p: Tier | Op_importMove[s, s2, t, p])
}

-- @code com.example.tix.TierTree.addTier com.example.tix.Promotions.end com.example.tix.TierImporter.apply
-- the tiers change only through addTier, Promotions.end and TierImporter.apply, from "base" alone
fact Trace {
  init[first]
  all s: State - last | step[s, s.next]
}

run Witness { some s: State | some s.parentOf } for 5 State, 4 Tier

-- Following parents from any tier reaches base: no tier is its own ancestor.
assert ProperTree {
  all s: State, t: s.tiers | t not in t.^(s.parentOf)
}
check ProperTree for 5 State, 4 Tier
