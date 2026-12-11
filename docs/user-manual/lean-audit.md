# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> Auditing Lean code

deixon reads Lean packages as text, with no toolchain: it extracts
facts, proposes slices, and generates skeletons, all graded weak.
Confirmation, seam checks, and drift need elaborated facts and refuse
on text reads; elaborated facts arrive as a person-exported file
(option D step 2, not yet available), and every weak-grade refusal names it.

## What a Lean proof doesn't cover

A proof covers logic. It says nothing about trust markers, concurrency, foreign code, or the
artifact that ships. Each row: the gap, what goes wrong visibly, and what deixon reports —
text-read, weak: proposes, never confirms.

| Gap | Visible consequence | Deixon today |
|---|---|---|
| `sorry` | anything downstream ungrounded; silently wrong behavior | spotted with file, line, declaration, plus transitive users |
| Axioms | a wrong axiom voids every proof that uses it | spotted with users over-approximated through name-resolved calls |
| `partial` | maybe-nonterminating definitions hang | spotted by keyword |
| `unsafe` | unchecked operations crash or miscompute | spotted by keyword |
| `native_decide` | a trusted oracle; a wrong one means false confidence | spotted with file, line, declaration |
| `IO.Ref`/`Task` interleavings | lost updates, races, deadlocks | race slices proposed (receiver-name spelling); joins not rows, no happens-before edges |
| `@[extern]` C code | segfaults, ABI breakage | decl+symbol spotted; seam check refuses on text, needs exported facts |
| Proved model vs shipped code | the proof holds of a model the artifact drifted from | slices propose from the shipped sources; confirmation needs exported facts |

Why several of these rows cannot be closed by reading the text, and what an elaborated read would add:
[what Lean execution adds](../developer/lean-what-execution-adds.md).

## Prerequisites

None beyond the sources: point the run at the package root. No
`lean`, `lake`, or `elan` is started, nothing is built, and
`DX_LEAN_EXTRACT` is unread, so nothing project-supplied can run. The
module walk skips dot-folders, `.lake`, and the manifest's packages
dir, so dependencies and build outputs are never read as project
code.

## 1. Extract and read the trust spots

The text reader (`index/lean_text.py`, stdlib only) tokenizes sources
(comments and strings stripped, nesting tracked), splits top-level
commands by keyword-anchored lines, tracks namespaces, and spots
declarations, imports, trust markers, ref/task operator mentions, and
calls by name. Trust shapes are open-world (`*_spotted`): lists of
what was found, never counts of what is absent, so no absence claim
can be misread from them.

On Lean core Init (2,591 files, 78,260 declarations, about half a
minute) it spots, among others: 0 sorrys, 13 axioms with some 74,000
transitive users (over-approximated through name-resolved call
edges), 269 `unsafe`-modified and about 1,600 `partial` definitions
of all declaration kinds (the earlier elaborated numbers counted
unsafe defs only, and lost most partials to parse recovery, so the
two are not comparable), 4 files mentioning `native_decide`, about
1,000 externs, and 63 task spawns, 60 of them untargeted closures.
A generated-Lean audit starts here: spotted sorrys and unexpected
axioms are findings before any model is written.

## 2. The seam refuses on text

`check_extern_seam` refuses text-read trees outright: extern spots
carry names and symbols but no arity or types, and an empty pairing
would otherwise pass vacuously. The refusal names the person-exported
facts it needs. The C-side bucket behavior (mismatch, unpaired,
needs-human, unsupported) is unchanged and still covered by tests on
constructed C/C++ samples.

## 3. Propose and model slices

Slices propose as usual, every proposal labeled weak. A `Task`/`IO.Ref`
race proposes like any cross-context race: two tasks sharing one ref
yield a lost-update candidate with the receiver-name spelling as the
state key. Rows are line-exact but unelaborated — the converse of
elaborated rows. TLA+ skeletons generate directly; invariant-doc
candidates fire (empty-state, fenced) from doc comments, while Alloy
generation refuses until typed fields land. Parent-link stays silent
(fields are untyped in text) and inductives other than structures are
not candidates (their Alloy shape is algebraic, a follow-up).

## 4. Confirmation refuses on text

`confirm_counterexample` refuses weak inputs before touching the run:
a counterexample can only be confirmed against elaborated facts. The
shared query-driven checks, the Lean memory model, and the deadlock
reasoning all still apply — to person-exported facts, when step 2
lands. The full loop (proposal, hand-written spec, TLC trace,
`confirmed` verdict) is exercised in tests on committed person-export
fixtures, which is also how the exporter itself is regression-tested.

## Release status

The Lean stack shipped in 0.6.0: the release block on it was lifted for that release on a fresh reviewer's
condition-3 evidence — six sentinels on one platform (macOS arm64, Lean 4.36.0) and one constructed toy project,
which is why the grade stays Experimental and the coverage claim stops at that one platform. The dormant
`_ensure_build` path an older, Lake-based reader used
is still in the tree, invoked by nothing, and a test fails if any product code calls it
(`tests/test_lean_nospawn.py::test_no_product_code_calls_ensure_build`); the text reader described below is the only
path a run takes.

## Limits (text-weak: proposes only)

- Names resolve by spelling (shadowing conflates, generated code is
  invisible); same-name declarations across files shadow (last file
  wins), counted, and private names use source spellings.
- Ref identity is the receiver-name spelling: a `.get`/`.set`
  counts only for receivers bound to `Ref`-typed names (or `mkRef`),
  so other `.get` calls are silent rather than spurious; `variable`
  Ref binders apply file-wide (as refs only, never suppressing calls).
  Ref types with parentheses are missed in `(...)` binders only.
- Spawn targets resolve to the action head on the same line;
  closures and multi-line actions miss, counted as untargeted.
- Joins are not rows on text reads, and there are no happens-before edges; person-exported
  elaborated facts carry `task_joins` rows answered through blocking queries.
- Calls, accesses and spawns come from named declaration spans
  only; anonymous blocks, metacommands and `#...` lines contribute
  trust spots, not edges.
- Trust lists spot words, never absence; `sorry` outside named
  declarations is spotted unattributed (file and line), with no
  transitive users.
- `partial` is syntactic (the keyword decides, as before);
  `native_decide` is the same comment-stripped word scan.
- Nested `where`-definitions are missed; lines with
  antiquotations (`$x`, `$(...)`) are skipped as macro templates;
  string interpolation containing quotes may mis-split spans.

## Triage checklist

Run, read the spots, disposition each:

1. `sorry` — fix it or fence it: every transitive user is ungrounded until then.
2. Axioms — justify each, or remove it: list what would break if it were false.
3. `partial` — bound it or fence it: name the inputs that must terminate.
4. `unsafe` — audit each use: name what the checker cannot see.
5. `native_decide` — re-check each call: the kernel trusts the oracle's answer.
6. Externs — confirm each symbol exists in the C it ships with; expect the seam
   check to refuse until exported facts arrive.
7. Concurrency spots — read each proposed race against the code; spawns with
   closures and multi-line actions miss, so absence from the list proves nothing.

Known silent misses (check by hand): Ref types in parentheses, skipped lines
(macro templates, antiquotations), closures and multi-line spawn actions,
anonymous blocks and metacommands, generated code.
