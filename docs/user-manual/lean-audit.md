# Auditing Lean code

deixon reads Lean packages the way it reads Python, Java, Go, and Node:
extract facts, propose slices, model them in TLA+/Alloy, check with real
model checkers, confirm findings against the code. This page is the
workflow; the engine differences are small and all named below.

Prerequisites: an elan Lean toolchain (`MIN_LEAN` in `prereqs.py`, currently
4.36) and a Lake package you have built yourself: run `lake build` first.
The engine never builds — building runs the package's own code — it only
reads your oleans and sources (importing oleans runs no initializers,
probed). An unbuilt tree, a tree edited without rebuilding, or a tree
pinned to a toolchain outside the engine's range refuses with the
recovering step.

## 1. Extract and read the trust inventory

Point the run at the package root. The extractor (a dependency-free
metaprogram, `tools/lean-extract/Main.lean`, run with `lean --run`)
walks the elaborated environment and emits the raw facts plus
`lean_trust`: every `sorry`, axiom use (direct and transitive), `unsafe`
and `partial` definition, `native_decide`, and `@[extern]` declaration
with its C symbol, arity, and parameter types.

Read the inventory before anything else. On Lean core Init (66,150
declarations, extracted in under two minutes) it reports, among others:
0 sorrys, 27,330 axiom users (mostly the standard axioms), 100 unsafe,
32 `partial`s (31 true, 1 syntax declaration matched by name), 683
externs, 2 task spawns, and 4 files mentioning `native_decide` in code
(2 real tactic uses, the tactic's own declaration, 1 name literal;
prose and fenced examples inside doc comments correctly ignored).
A generated-Lean audit starts here: sorrys and unexpected axioms are
findings before any model is written.

## 2. Check the C seam

`check_extern_seam(root)` pairs each `standard`-backend extern with its C
function and checks arity plus basic type families (objects vs scalar
ints vs floats vs void). The gate fails on arity/type mismatch, an
extern with no C definition, or a doubly-defined C symbol. Non-C
backends, `adhoc`/`inline`/`opaque` entries, instance arguments, and
callbacks land in `needs_human`, counted, never silent; the C parse is
regex-grade, so varargs, function pointers, K&R, and multi-line
signatures land in `unsupported_c`, also counted. C++ overloads are
recognized (same name, different signature) and `static` is scoped per
translation unit; templates and namespaces parse as `suspicious`, not as
code. The Lean toolchain ships no C++ runtime sources, so a runtime-wide
seam measurement is future work; the bucket behavior above is covered by
tests on constructed C/C++ samples.

## 3. Propose and model slices

Slices propose as usual. A `Task`/`IO.Ref` race proposes like any
cross-context race: two tasks sharing one ref yield a lost-update
candidate with the ref's spelling as the state key (same spelling
aliases; the s-expression of the ref argument). TLA+ and Alloy skeletons
generate directly: structures map to Alloy signatures with their fields
(co-write is not yet attributed, so only parent-link and invariant-doc
candidates fire), inductives other than structures are not candidates in
v0 (their Alloy shape is algebraic, a follow-up).

## 4. Check and confirm

Write the spec, `module_check` it with TLC, `confirm_counterexample` the
trace. Confirmation runs the shared query-driven checks through
`LeanQueries` under the Lean memory model (no interpreter lock; Tasks
preempt freely). Four v0 facts shape the verdicts:

- Access rows are declaration-granular (elaborated terms carry no
  spans), so confirm windows widen to whole functions: matching is
  same-function, and the pass reasons cite the real site lines.
- State keys are spellings, so `@code` cites the key (`VAR(r)`), and
  the index carries state symbols for the lint to resolve.
- Task joins are rows: `Task.get`, `IO.wait`, `IO.waitAny` and
  `IO.waitAny'` applications emit `task_joins` rows, and `blocking_at`
  answers them by function (the same declaration-granular matching as
  windows). A thread parked in a joiner confirms a deadlock, with the
  assumption that the join is in the function but not necessarily at
  the line, and that a join on an already-finished task returns at
  once. Joins are unpaired: no happens-before edges yet.
- Match/if guards are not read, and there are no unresolved-call rows.

The fixture race (`incr`/`readCounter` over one `IO.Ref`) goes through
the whole loop: one proposal (`cross-context VAR(r)`, lost update),
a hand-written two-thread spec with a stale-value abstraction (`\E stale
\in 0..counter`, sound because the counter only grows), a TLC invariant
violation, and a statically `confirmed` verdict with per-thread
locations resolved to the `r.get`/`r.set` lines.

## Limits (v0, all counted or refused, never silent)

Whole-file items: no happens-before edges (joins are rows, unpaired);
proof-term edges included (erasure unmodeled); private declarations,
recursors, and quotients not modeled; structures-only structural track;
`native_decide` is a comment-stripped line scan; `partial` is syntactic
(well-founded definitions elaborate identically, so the keyword decides);
syntax and macro declarations take fallback positions; command spans end
where isolated parsing gives up, so trailing lines (non-builtin notation,
`termination_by`) can fall outside a declaration's span.
