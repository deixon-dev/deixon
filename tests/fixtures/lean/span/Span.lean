/-
Row-completeness plants (Fact B / L1): every access below must yield a
row. `shareCommon` gives structurally-equal subterms one object, so a
visit memo keyed by pointer alone drops the second use-site; these
shapes (do-chains both orders, swaps, explicit binds, named args)
pin the fix. Asserted as sets: row order is not a contract.
-/

def twoGets (a b : IO.Ref Nat) : IO Nat := do
  let x ← a.get
  let y ← b.get
  return x + y

def twoSets (a b : IO.Ref Nat) : IO Unit := do
  let _ ← a.swap 0
  let _ ← b.swap 0

def bumpTwo (a b : IO.Ref Nat) : IO Unit := do
  let x ← a.get
  let y ← b.get
  a.set (x + 1)
  b.set (y + 1)

def swappedOrder (a b : IO.Ref Nat) : IO Nat := do
  let y ← b.get
  let x ← a.get
  return x + y

def pipedBinds (a b : IO.Ref Nat) : IO Nat :=
  a.get >>= fun x => b.get >>= fun y => pure (x + y)

def two (x y : Nat) : Nat :=
  x + y

def namedArgs (a b : IO.Ref Nat) : IO Nat := do
  let x ← a.get
  let y ← b.get
  pure (two (y := y) (x := x))
