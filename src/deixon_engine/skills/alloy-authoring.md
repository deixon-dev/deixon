# Skill: writing an Alloy model

You write the model; the deixon tools check it. The rules below are obligations: a MUST
here is a must-do. Where a rule can be checked, the tools also refuse a model that breaks
it — so a model that "passes" only because a rule was skipped will not get a verdict.

## Every formula's kind is decided by its source

1. **Facts are what must hold**: in requirements mode, a requirement rule; in code mode, what the
   code enforces — and then the fact MUST carry `-- @code <symbol>` naming the enforcing
   schema constraint, validator or type (**checked**: `check_alloy` refuses an unsourced fact).
2. **Asserts are what should follow** from the facts. An assert MUST NOT restate a fact
   (**checked**: `check_alloy` refuses a restating assert).
3. **Predicates are scenarios or uncertain constraints.** A predicate becomes a fact only
   through `promote_to_fact` with an enforcing source; the tool refuses a promotion that
   would make a checked assert circular.

## Tags

- Put `-- @req R<n>` directly above every sig, fact, assert or run that carries
  requirement R<n>. Use IDs only; never copy the requirement's sentence into a comment.
- Put `-- @question <the question, in the user's words>` above a `run` that shows a
  situation the requirements neither require nor forbid ("is this allowed?").

## Generated models

- A model the generators wrote is refused on the refuting surfaces (`verify_external_finding`,
  `verify_fix`) until one element is yours: every element still carries `-- @origin generated`
  and none is the agent's. A hand-added element (untagged) lifts the refusal, as does retagging
  an element `-- @origin agent` once it models what the property needs.
- Editing a generated element in place without retagging leaves the refusal standing: the tag,
  not the bytes, says who wrote it. `check_alloy` still checks such a model; only a refuting
  verdict on it is refused.

## Structure

- Domain types become sigs; helpers do not. One `extends` chain; interface-like
  supertypes as abstract sigs.
- Multiplicity from the source: collection `set`, optional `lone`, required `one`,
  non-empty `some`.
- Several flags that encode one mode become one status field over an enum.
- Opaque atoms (`sig AccountId {}`) unless arithmetic matters. With `Int`: set the
  bitwidth (`but 5 Int`); use `plus[]`/`minus[]`, never `+`/`-` on numbers.
- Order over time belongs in TLA+, not Alloy.

## Commands

- Every model MUST have a witness `run` (for example `run Witness { some Loan } for 3`)
  that exercises the core sigs (**checked**: `check_alloy` refuses a model with none).
  It must be satisfiable; if it is not, the tool reports
  which facts contradict — that is a finding, not something to fix by deleting a fact.
- Small scopes (`for 3` or `for 4`); exact scopes only where the design fixes a
  cardinality. A requirement with a number ("at most two") needs a scope that can exceed
  it, or it can never be violated.

## Branch-condition models

A model built from branch guards (`survey.branch_properties`) keeps the same shape: one
`run` witness per guard, facts that link each guard's membership to its condition, and
`assert`/`check` pairs for any cover, disjointness or implication claim. A claim with no
witness run is refused before it is checked, and a guard whose witness is unsatisfiable is
reported with its contradicting facts rather than as a pass. Guards the abstraction does
not carry are named as not modelled; the verdicts speak only for the guards in the model.

## When a check fails

- A counterexample to an assert is either a missing fact or a real gap: find out which
  from the source (the requirement text, or the code), never by judging plausibility.
- In code mode, a violated check MUST be confirmed with `confirm_alloy_instance` before
  it is filed (**checked**: `report_finding` refuses the status without the confirmation id),
  since an unconfirmed counterexample is a model-level finding, never a structural defect.
- Never delete or weaken a fact to make a witness satisfiable or a check pass.
