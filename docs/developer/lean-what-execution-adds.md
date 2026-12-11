# What Lean execution adds

deixon reads Lean as text by default. This page is about the read it does not take itself — the one that sees the
elaborated environment a Lean build produces — and about what that read adds when a person's own build writes it
out and `DX_LEAN_EXTRACT` points at the file (the manual's
[Option D step 2](../user-manual/lean-audit.md#option-d-step-2-elaborated-facts-you-export) section gives the
command). The trust table in
[lean-audit.md](../user-manual/lean-audit.md) lists the gaps a Lean proof leaves. This page explains why several of
those gaps cannot be closed by reading the sources, whatever the reader does with them.

One word about the title: the elaboration happens in a Lean build, not in deixon. deixon never starts `lean`, `lake`
or `elan` on a tree it reads; the elaborated environment would reach it as facts a person's own build writes out. So
"execution" here means the build that produces those facts, not a step deixon takes.

## Why this is deixon's question, and not Lean's

deixon's purpose is a **temporal and structural** guardrail, and both of those live below the surface of a file. A structural claim ("this property is bound to this definition", "this proof rests on this axiom",
"this type is too weak for the property claimed") is a statement about resolved types, bodies and axiom sets. A temporal claim ("this timeout races this publication", "this state machine cannot commit
twice") is a statement about a model, and the model is built from definitions and their bodies. **Reading sources supplies neither.** So for a tool whose subject is temporal and structural
representation, the elaborated environment is not a nice-to-have: it is the only input from which that representation can be built.

That makes the difference one of **kind, not degree**:

| what deixon reads | what it can then do |
|---|---|
| the sources | **propose**. A candidate is stated and cannot be confirmed, because the term it would be confirmed against is not in hand. |
| the elaborated environment | **decide**. The term, its axioms and its seams are in hand, so a finding can be confirmed or refused with a reason. |

The second column is the whole reason the first is not enough, and it is also why today's Lean findings are proposals and are labelled as such.

## What the kernel establishes

A proof term checks against a statement, relative to its definitions and axioms. That is the whole of what Lean's
kernel establishes: the statement follows from the definitions and the axioms it names. Everything else is outside
it — that the statement is the one you wanted, that the definitions describe the code that ships, that the axioms
are true, that the code is under a theorem at all — and that "everything else" is deixon's territory.

Six aspects sit between "the proof checks" and "the program is correct". Each is visible either from the **text** of
the sources or only from the **elaborated environment**: the types, bodies, axioms and attributes the build carries,
which is what an `.olean` holds.

| # | Aspect | What the kernel leaves open | Visible from text | Visible from the elaborated environment |
|---|---|---|---|---|
| 1 | Statement versus code binding | the theorem is about a model; nothing ties the statement to the implementation that ships | an `@[extern]` declaration and its symbol name; no arity, no types | arity, parameter and result types, attributes — enough to pair each declaration with the C function beside it (**execution-level**) |
| 2 | Holes the kernel accepts | `sorry`, `axiom`, `unsafe`, `partial` and `native_decide` are legitimate and not proof-checked | the keyword, and an over-approximate list of users from name-resolved calls | the declaration the keyword really belongs to after expansion, and the set of declarations whose proofs rest on it (**partly text, fully execution-level**) |
| 3 | Vacuity | a theorem whose hypotheses can never hold is true and useless; so is one about a trivial definition | the hypothesis as written — a proposition among others | the definitions behind it, so the hypothesis can be compared with the states the code can reach (**execution-level**) |
| 4 | Weak types | a type too weak for the property (`Nat` where a bound mattered): the proof says nothing about the property you care about | type names as spelled; no field types, no bodies | inferred types and bodies, so the shape of the statement can be compared with the property claimed (**execution-level**) |
| 5 | Temporal and concurrent behaviour | Lean proves pure functions; it says nothing about task interleavings, FFI calls or IO | `Task`/`IO.Ref` spellings and spawn targets on one line; no joins, no happens-before edges | typed refs, resolved spawn targets, join rows — the facts the TLA+ bridge needs, after which the question is model-checked (**execution-level, then model-checked**) |
| 6 | Coverage | plenty of code has no theorem at all | which declarations exist, and which no proof names | nothing further: the text already answers it, and it is what makes "verified" misleading (**text alone**) |

## Why only the elaborated environment surfaces some of it

The text of a Lean file says what was written. The elaborated environment says what Lean *understood*: macros
expanded, names resolved, types inferred, and the axiom set a theorem actually rests on. Items 2, 3 and 4 are
properties of that understanding, not of the spelling:

- a `sorry` behind a macro is one word in a macro body and no word at all at the theorem that uses it;
- a vacuous hypothesis looks like any other hypothesis;
- a type that is too weak looks like a type.

The seam works the same way. `@[extern]` is an attribute Lean records and trusts; neither the kernel nor the
elaborator compares the declaration with the C function that implements it. Only an elaborated read gives the arity
and the types there are to compare.

## The honest boundary

deixon cannot check the kernel. It does not re-implement type theory, so it can neither accept a proof Lean rejected
nor reject one Lean accepted. A wrong kernel, or a trusted oracle answering `native_decide` wrongly, is outside
every check on this page.

What deixon can support is the narrower claim: *Lean proved this; here is what the proof does not cover, and where
code and statement could diverge.* Never *Lean's proof is right.*

## Today, and the condition for the rest

deixon reads Lean as text. On that read it extracts facts, proposes slices and generates skeletons, and every result
is graded weak. Confirmation, drift, the extern seam check and Alloy generation refuse on a text read, because weak
facts are not enough — no arity, no types, no bodies, no closed axiom sets. `lean-audit.md` states the refusals
(§2–§4), and every refusal names the facts it wants.

So the execution-level column above is reachable exactly as far as that ingestion reaches, and no further: the
facts file is read in place of the text, and everything below it in this page still applies. The line that had to
be crossed is **elaborated facts ingested**, and it is crossed by a file, not by deixon running anything.

When that read exists, the aspects become answerable in the order of what they need: the seam asks only for arity and
types, the holes for what the elaborated environment resolves and closes over, vacuity and weak types for bodies, and
the concurrency aspects for the model built on the same facts. Coverage needs none of it: it is answerable from text,
and it is the aspect that should stop a reader taking "Lean proved this" as "this code is verified".

## Three shapes, three reports

Three constructed examples — not taken from any project — one per aspect that needs the understanding rather than
the spelling. Each says what the text shows, what the elaborated environment shows, and what deixon could then
report.

### 1. A `sorry` reached through a macro

```lean
-- Tactics.lean
macro "admit_goal" : tactic => `(tactic| exact sorry)

-- Size.lean
theorem size_nil : size [] = 0 := by
  admit_goal
```

**Text.** The word `sorry` is spotted in `Tactics.lean`, unattributed — a macro body is not a named declaration, so
it has no users. `size_nil` carries no trust marker of its own, and no name-resolved call edge leads from it to the
macro. If the macro came from a dependency, the word does not appear in the tree at all.

**Elaborated environment.** `size_nil`'s proof term is `sorryAx`, and so is the proof term of every theorem that
uses `size_nil`, whether or not any of them mentions `admit_goal`.

**deixon could then report.** "`size_nil` rests on `sorryAx`, and so do the theorems listed below it; the `sorry`
entered through the macro `admit_goal` at `Tactics.lean:2`." Today's text read reports the macro body and nothing
downstream of it.

### 2. A hypothesis nothing satisfies

```lean
def depth {α : Type} (xs : List α) : Nat := xs.length

theorem depth_zero (xs : List α) (h : depth xs < 0) : depth xs = 0 := by
  omega
```

**Text.** A theorem called `depth_zero`: a hypothesis that looks like any other bound, and a conclusion about
`depth`. The statement reads as if it said something about every list.

**Elaborated environment.** `depth` returns `Nat`, so `depth xs < 0` is a proposition no term inhabits. The theorem
is true because its hypothesis is false for every list, and it establishes nothing about any list.

**deixon could then report.** "The hypothesis `depth xs < 0` is unsatisfiable — `depth` returns `Nat` and no `Nat` is
below zero — so the theorem is vacuous. The bound was probably meant as an assumption about a caller, or `depth`
was meant to return `Int`."

### 3. A `Boolean` where a bound mattered

```lean
structure Account where
  balance : Nat
  ok      : Bool

def withdraw (a : Account) (n : Nat) : Account :=
  { a with balance := a.balance - n }

theorem withdraw_keeps_ok (a : Account) (n : Nat) (h : a.ok = true) :
    (withdraw a n).ok = true := by
  simp [withdraw, h]
```

**Text.** The type names as spelled (`Nat`, `Bool`), a function, and a preservation theorem: `ok` true before, `ok`
true after. Read as a claim, it looks like an invariant, and the field's name says which one.

**Elaborated environment.** `ok` is a stored `Bool` with no definition in terms of `balance`, and `withdraw` copies
it unchanged. The subtraction is `Nat.sub`, which floors at zero: withdrawing more than the balance silently lands
at zero and the flag stays `true`. The theorem is true and constrains no bound, because the bound is not in the
statement — a `Boolean` stood in for it.

**deixon could then report.** "`withdraw_keeps_ok` preserves a flag, not a bound: `ok` is not derived from
`balance`, so no theorem about `ok` constrains the balance, and an over-withdrawal floors at zero with `ok` still
true. State the property you need — `n ≤ a.balance` before the call, `a.balance - n ≤ limit` after — or define `ok`
from `balance`."

## What this does not change

The elaborated read widens what deixon can see, not what it is: it will still be a reader that proposes and reports,
with the kernel's verdict taken as given. It cannot turn code with no theorem into verified code, it cannot make a
true-but-vacuous theorem useful, and it cannot make a proof about a model a proof about the artifact. The claim on this page keeps the
same shape now that the door is open — Lean proved this; here is what that does not cover.
