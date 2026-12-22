# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> Auditing Lean code

deixon reads Lean packages as text by default, with no toolchain: it
extracts facts, proposes slices, and generates skeletons, all graded weak.
Confirmation, seam checks, and drift need elaborated facts and refuse on
text reads. You can supply those facts yourself: build and export with your
own toolchain, point `DX_LEAN_EXTRACT` at the file, and the same tools read
the elaborated rows ([Option D step 2](#option-d-step-2-elaborated-facts-you-export)).
deixon does not run, offer or script that export. The grade boundary for Lean code findings is the claim registry's: deixon can propose findings in Lean code, and can confirm from a facts file the person exports (tested; no real-world use reported yet) — nothing stronger is claimed for Lean code today.

## Lean as a requirements input

A Lean package can be the requirements input (tested; no real-world use reported yet), beside SDD, EGM and review-thread sources. When the
person chose it (`set_integration(name="lean", enabled=true)`), `read_lean_source(root, path=None)` reads the
package through the existing Lean facts path described on this page (the text reader by default, or your verified
export through [Option D step 2](#option-d-step-2-elaborated-facts-you-export)); `path` narrows the view to one
relative `.lean` file or subdirectory. deixon never edits your Lean files, and deixon does not run, offer or script
the export.

The reading order is fixed: grade, facts reader, limits and the whole-tree trust inventory come first; then the
module files with their hashes; then public `theorem`/`lemma` candidates in source order (with their attached
`/-- ... -/` doc comment, source statement and proof/trust status); then definitions, structures, inductives,
classes, instances and abbrevs as context/vocabulary; finally the trust markers as rows. A package with modules
and no public theorem returns no candidates and refuses only when it has no Lean modules. Caps (`READ_CAP`,
`ROWS_MAX`) are never silent: omitted files or rows sit beside the true counts, and `next` says the view is partial.

Each candidate and context row carries one anchor token:

```
lean:<relative-path>:<line>:<qualified-name>#<sha16>
```

`<line>` is the declaration keyword line, and `<sha16>` is the first 16 hex of SHA-256 over the declaration's
source lines including its attached doc block; editing either changes the anchor. Number a theorem's sentence only
after the person confirms it, put `Source: Lean <root>` above the requirements, and write a trailing
`@lean <anchor>` on each numbered line. Both `refine_done` and `done_check` hold while any marker is stale,
unknown, malformed, or while the `lean` choice is not recorded.

A weak text read proposes only: its candidates say `proof_basis: "weak"` and `grounded: null`, never a proof claim.
An elaborated read reports what your Lean build's environment says: `proof_basis: "lean-kernel-reported"` for
a theorem with a declaration row in the export, absent from the sorry closure and depending only on Lean's
standard axioms (`propext`, `Classical.choice`, `Quot.sound`; listed in the candidate's `standard_axioms`
note). A theorem depending on a non-standard axiom (including `Lean.ofReduceBool`, the `native_decide`
oracle) or with no declaration row in the export is `"ungrounded"` and carries an empty
`standard_axioms`; the trust inventory still lists every axiom row unchanged. Candidates carry warnings for
`native_decide`, `unsafe`, `partial` and referenced
`@[extern]` rows. deixon still does not check the kernel, the statement's intent or vacuity, and does not
check that generated code implements a theorem: the "Proved model vs shipped code" row below stays the
named gap. Trust meanings and export refusals live on this one page
([the trust gap table](#what-a-lean-proof-doesnt-cover), [refusal meanings](#refusal-meanings)).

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

None beyond the sources: point the run at the package root. Nothing is
built by deixon, and no `lean`, `lake` or `elan` process is started on the
project it reads. The module walk skips dot-folders, `.lake`, and the
manifest's packages dir, so dependencies and build outputs are never read
as project code.

Option D step 2 has one door, and only you open it: `DX_LEAN_EXTRACT` naming
a facts file you exported yourself (below). That file is input, not a
command: nothing in it is executed, and deixon neither offers to run the
export nor tells an agent to.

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
facts it needs. With an export it pairs the closed `@[extern]` list
against the tree's `c/` (or the `c_dirs` you name) and returns `passed`
plus the buckets. The C-side bucket behavior (mismatch, unpaired,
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
a counterexample can only be confirmed against elaborated facts. Point
`DX_LEAN_EXTRACT` at your export and the same call runs: the shared
query-driven checks, the Lean memory model, and the join rows the export
carries. The full loop (proposal, hand-written spec, TLC trace,
`confirmed` verdict) is exercised in tests through the shipped tool on a
constructed package, and the exporter is regression-tested against the
committed fixtures it regenerates.

## Option D step 2: elaborated facts you export

This is the only way elaborated facts reach deixon, and it is your act, not
the tool's. deixon stays static-only: it reads a JSON file and runs nothing
on the path.

### Two decisions, made for you

1. Your own build and export, outside deixon. The file you point at is
   untrusted input; deixon reads it as data. Nothing in it is executed, and
   the variable is a file path, never a command: an executable named there
   is read as bytes and refused as "not JSON".
2. No silent downgrade. If the file does not match the tree, deixon refuses
   with the mismatch and reads nothing in its place. It never falls back to
   the text grade behind your back.

### The command

Run this in the package you are auditing, with your own toolchain. Every
step is yours; `lake build` runs your package's own code.

```sh
cd /path/to/your-package
lake build                                     # your build, not deixon's

LIB="$(lean --print-prefix | head -1)/lib/lean" # the toolchain's shipped oleans
BUILD="$PWD/.lake/build/lib/lean"               # your package's oleans
export LEAN_PATH="$BUILD:$LIB"

deixon=$(python3 -c 'import deixon_engine, pathlib; print(pathlib.Path(deixon_engine.__file__).parent)')
mods=$(cd "$BUILD" && find . -name '*.olean' | sed -e 's|^\./||' -e 's|\.olean$||' -e 's|/|.|g')

lean --run "$deixon/tools/lean-extract/Main.lean" . --target-lib "$BUILD" $mods > facts.json
DX_LEAN_EXTRACT="$PWD/facts.json" python3 -m deixon_engine.mcp   # the server you already run
```

`LEAN_PATH` must cover both directories or module resolution fails.
`--target-lib` keeps only your package's constants. The module list is the
built module set, which is the same walk deixon makes (dot-directories,
`.lake` and the manifest's packages dir pruned, the lakefile skipped); if
the two disagree, the refusal names the modules that differ.

### What is checked, and what it costs

The document must parse, carry a `dxfacts_raw` this engine reads, and carry
`source_hashes`: one `%016x` per source file, computed with Lean's own
`ByteArray` hash of the bytes read, which deixon recomputes. Beyond that:

- its `files` must be exactly this tree's module set, both ways: a module
  the export lacks and a module the export invents are both refusals;
- every `source_hashes` entry must equal the hash of the current bytes on
  disk, keyed by exactly the sources listed;
- no gaps and no extras: a files row with no hash, a hash with no files row,
  and a path that escapes the tree all refuse.

The export is re-verified on every load, not only when the cache is cold, so
a warm entry cannot answer for a tree the export no longer matches. The
facts source is part of the cache key, so naming an export after a text read
re-reads, and unsetting it goes back to text.

The whole check costs about one pass over your sources instead of a read of
them, and the export is the same document the tool would emit. The build is
yours and happens once.

### The trust boundary

Consume only exports you produced, from the tree you are auditing. The
hashes bind a specific tree revision. They bind staleness, not intent: the
hasher is public, so a hand-edited export whose hashes agree with the tree
is accepted. That is outside the model, and stated rather than defended. The
person who writes the facts file already runs the same build unsandboxed.

### What changes once the export is read

- `confirm_counterexample` and `confirm_alloy_instance` stop refusing a Lean
  tree on the weak grade. Confirmation runs over elaborated rows, with
  `task_joins` answered through the blocking queries.
- `check_extern_seam` pairs the closed `@[extern]` list with your C, arity
  and type families checked. It still compiles and links nothing.
- Drift, splits and the review surfaces get `LeanQueries` over elaborated
  rows instead of a refusal.
- `confirm_composition_counterexample` takes the elaborated path.
- `confirm_alloy_instance` stays refused on Lean: the model's atoms have no
  Lean `Op_` bodies to map through, and that track is still v0.

What does **not** change: joins arrive as rows but unpaired, so
happens-before still does not exist and no deadlock reasoning is gained;
Alloy skeletons for a Lean structure still depend on the v0 fields and
bodies; there are still zero Lean detector kinds.

### Refusal meanings

| Message says | Means |
|---|---|
| `which is not a JSON facts document` | the path holds bytes that are not a dxfacts document, or holds a program |
| `carries no source_hashes` | the export predates per-source hashes, so staleness cannot be judged |
| `is stale on <source>` | a source changed since the export; export again from the tree under audit |
| `lists modules this tree does not have` / `is missing modules this tree has` | the two walks disagree: dependencies under a custom packages dir, a dot-file `.lean` module, or a module outside every `lean_lib` glob in the build |
| `names a source outside the tree` | a `files` path is absolute or uses `..` |
| `has a source_hashes key with no files row` (or the reverse) | the two lists are not the same set |
| `is not a document this engine reads` | the `dxfacts_raw` version is newer than this engine |

Two known sharp edges, both refusing loudly rather than guessing: a source
that is not valid UTF-8 (the exporter hashes what it read as text), and a
module with no build output, which cannot appear in the export.

## Release status


The Lean stack shipped in 0.6.0: the release block on it was lifted for that release on a fresh reviewer's
condition-3 evidence — six sentinels on one platform (macOS arm64, Lean 4.36.0) and one constructed toy project,
which is why the claim is only tested, with no real-world use reported yet, and the coverage claim stops at that one platform. The dormant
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
