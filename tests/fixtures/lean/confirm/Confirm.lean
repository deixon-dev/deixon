/-
Committed fixture for the Lean pipeline tests (extractor, queries,
structural, seam, confirm): one sorry, one axiom (+ user), unsafe/partial defs,
native_decide, three `@[extern]` decls (good / arity-mismatch / missing;
stubs in `c/`), two silent structures, one invariant-doc struct, one
self-linked struct, a Task/IO.Ref race, four Task joins, one via-helper.
-/

namespace Confirm

def sorryNum : Nat :=
  sorry

axiom myAx : Nat → Nat

theorem usesAx : myAx 0 = myAx 0 :=
  rfl

unsafe def unsafeWrite (s : String) : IO Unit :=
  IO.println s

partial def ploop (n : Nat) : Nat :=
  ploop (n + 1)

def wfLog : Nat → Nat
  | 0 => 0
  | n + 1 => if n + 1 < 2 then 0 else wfLog ((n + 1) / 2) + 1
termination_by n => n

def badWF : Nat → Nat
  | 0 => 0
  | n + 1 => badWF (n / 2) + 1
termination_by n => n
decreasing_by sorry

example : 2 + 2 = 4 := by
  native_decide

@[extern "lean_confirm_good"]
def goodExt (n : Nat) : Nat :=
  n + 1

@[extern "lean_confirm_arity"]
def arityExt (a b : Nat) : Nat :=
  a + b

@[extern "lean_confirm_missing"]
def missingExt (n : Nat) : Nat :=
  n * 2

structure Acct where
  owner : String
  bal : Nat

/-- The ledger total always equals the sum of its bookings: every update
keeps the whole structure consistent. -/
structure Ledger where
  total : Nat
  n : Nat

structure Chain where
  next : Option Chain
  val : Nat

def mkCounter : IO (IO.Ref Nat) :=
  IO.mkRef 0

def incr (r : IO.Ref Nat) : IO Unit := do
  let v ← r.get
  r.set (v + 1)

def readCounter (r : IO.Ref Nat) : IO Nat :=
  r.get

def race : IO Nat := do
  let r ← mkCounter
  let t ← IO.asTask (incr r) 0
  let _ ← IO.ofExcept t.get
  readCounter r

def awaitTask (t : Task Nat) : Nat :=
  Task.get t

def waitTask (t : Task Nat) : BaseIO Nat :=
  IO.wait t

-- single-line: isolated parsing sees builtins only, so a command span ends where
-- recovery gives up; with `<`/`>` notation in the signature a body on the next
-- line would fall outside the span (as `termination_by` lines already do).
def waitAnyTask (ts : List (Task Nat)) (h : ts.length > 0) : BaseIO Nat := IO.waitAny ts h

def waitRestTask (ts : List (Task Nat)) (h : 0 < ts.length) : BaseIO (Nat × List (Task Nat)) := IO.waitAny' ts h

def runAwait (t : Task Nat) : Nat :=
  awaitTask t

end Confirm
