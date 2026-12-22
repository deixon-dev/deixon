# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> Engine design: the language-neutral facts contract (V1 → V2)

Developer reference for how deixon turns five languages' code
into one facts contract before any spec is generated. User-facing
documentation lives in `docs/user-manual/`. This file
describes the mechanism as it stands after the V2 cutover (V1 and
V2 both predate Node; Node joined through raw v2), with
the V1 design it replaced and an honest account of what is still
per-language.

## V1: the shape of the engine

    Python source ──► index/python.py (in-process AST walk) ──────────────┐
    Java source ──► extractors/java (out-of-process) ──► dxfacts_raw v1 ──► │ ──► Inputs ──► propose / skeleton /
    Go source ──► tools/go-extract (out-of-process) ──► dxfacts_raw v1 ──► facts/raw.py ┘   (dxfacts v1)    confirm / review

Detection is `src/deixon_engine/layout.py` with java > go >
python precedence; every MCP tool enters through one funnel,
`_inputs_for(root)` in `src/deixon_engine/mcp/server.py`,
which returns `(Inputs, language)` or `(None, None)` for Python.

### Common format 1: dxfacts_raw v1 (extractor output)

Java and Go each have an out-of-process extractor
(`extractors/java/src/main/java/dev/deixon/extract/Main.java`,
`tools/go-extract/main.go`) that emits the same JSON document:
`{"dxfacts_raw": 1, "language", "functions", "classes",
"calls"}`. Function rows are keyed by dotted name (q) and carry
file, accesses (state reads/writes with locks held), calls,
acquires, and similar; class rows carry name and bases. Python
predates this layer and bypasses it — its in-process AST walk
builds the index directly.

### Common format 2: dxfacts v1 / Inputs (everything downstream reads this)

`src/deixon_engine/facts/raw.py` is the single funnel that
turns a raw document into `Inputs`
(`src/deixon_engine/facts/contract.py`). The striking
design choice: `index` is a `CodeIndex` — the dataclass defined
in `src/deixon_engine/index/python.py`, reused verbatim
for Java and Go, distinguished only by its `language` field.
Likewise `facts` is the shared `ConcurrencyFacts` from
`src/deixon_engine/index/concurrency.py` (contexts, race
candidates, sharing questions), plus a `_derived` dict
(closures, MRO, handoffs) standing in for what Python computes
live from its AST. `src/deixon_engine/facts/contract.py`
adds a tagged JSON codec (`dump`/`load`) so Inputs is a
serializable interchange format, not just in-memory objects.

Every consumer downstream is written against these shared types:

- `src/deixon_engine/survey/slices.py` ranks slices from
  CodeIndex + facts, branching on language only where semantics
  genuinely differ (GIL switch points vs the Go/Java memory
  models, history availability).
- `src/deixon_engine/skeleton/tla.py` builds TLA+ skeletons
  from CodeIndex + the slice record (functions, writers, state);
  `src/deixon_engine/skeleton/alloy.py` does the same for
  Alloy, re-extracting raw for Java/Go/Lean field types when needed.
- Confirmation shares one orchestration core with per-language
  query classes answering reachability/lock questions; census,
  coverage, review, and guard all read the same CodeIndex.

### Where the seams still show (V1)

The unification is real but not total, and the gaps are
documented, not hidden. CodeIndex still carries Python-shaped
concepts (`py2_files`, dotted modules) that Java/Go/Lean fill by
convention; Java field symbols ride in an `_members` index
extra; Go package-level variables have no resolvable symbol
(the GRUN-filed gap that left 5 real caddy findings
model-level). The TLA+ skeleton's `_Source` helper parses
Python AST, so on Java/Go/Lean trees it degrades to prose-plus-TODO
in places rather than resolving. In short: slices are converted
to language-neutral Inputs before any spec is generated, but a
handful of `index.language` branches remain where the languages
genuinely differ.

## V2: one raw format, one default path

    Python source ──► facts/pyemit.py (in-process transcribe) ──┐
    Java source ──► extractors/java (out-of-process) ───────────┼──► dxfacts_raw v2 ──► facts/raw.py ──► Inputs ──► propose / skeleton / confirm / review
    Go source ──► tools/go-extract (out-of-process) ───────────────┘            (union)      (dxfacts v1)

Node (in-process tree-sitter) and Lean (the `lean_text` reader, emitting v3 rows) feed the same funnel; the diagram draws only the three v2 paths.

Since the cutover, `_inputs_for` routes Python through raw v2
rows by default. `DEIXON_NATIVE_PYTHON=1` restores the
legacy direct pipeline per-process; reverting the single S1
commit reverts fully. The direct pipeline still exists and
still serves the tools that need a live analysis (below).

### Raw v2: union, not intersection

`dxfacts_raw: 2` is additive over v1 (`READ_VERSIONS = (1, 2, 3)`
in `src/deixon_engine/facts/raw.py`); old documents keep
working, and v3 adds the Lean text reader's rows. Beyond v1's functions/classes/calls, v2 carries the
rows each language needs to describe itself completely:

- `vars`: Go package-level variables (phase 2), so
  `@code pkg.Var` resolves through the shared `_members`
  machinery — this closed the GRUN-filed caddy gap.
- `contracts`: stated thread-safety contracts — Java JCIP
  annotations (`ThreadSafe`, `Immutable`, `NotThreadSafe`,
  `GuardedBy`, with values) and Go doc phrases
  (`concurrent-safe`, `exclusive-use`, with phrases).

The Python emitter (`src/deixon_engine/facts/pyemit.py`)
is in-process by design: it runs the full native pipeline
and transcribes its outputs — facts, patterns, census risk,
and the whole `_derived` dict — into v2 rows verbatim
(transcribe, never recompute). The Java/Go extractors stay
out-of-process; they emit v2 rows natively. The Node producer is
in-process (tree-sitter, zero toolchain) and emits the same v2 rows;
its rows additionally carry the loop/worker/deferral evidence the
Node pairing arms read (`awaits`/`switch_points` on fn rows, top-level
`deferred` edges, worker/threading rows), plus listener-removal and
destroy rows feeding Node's own pattern track
(`facts/node_patterns.py`: uneven listener removal, sibling teardown
sharing, destroy-then-redrive).

### Inputs unchanged at v1; `_derived` carries the union

`Inputs` is still `contract.py`'s `VERSION = 1` triple
(CodeIndex, ConcurrencyFacts, patterns, census risk) with
the same tagged JSON codec. What grew is `_derived`, now
a union key set every language reads (phase 3a):

| key | Python producer | Java/Go/Node/Lean producer |
|---|---|---|
| `function_contexts`, `intent`, handoff/blocking tables, `contexts`, `mro`, `subclasses` | `derive()` (J0) | `_Build` from rows |
| `docstring_claims` | `derive()` | `{}` (no equivalent) |
| `structural` | `python_structural` | `java/go/lean_structural`; Node `{}` (no deriver — the N3 Alloy arm reads rows directly) |
| `containers` | none (Java-only) | `r.containers()` |
| `preconditions` | none (Java-only) | Java extractor; Go and Node `{}` |
| `usage` (phase 3b) | `family_tables` (`deploy/usage.py`) | `{}` (the Java, Go and Node families live in `deploy/java_usage.py`, `deploy/go_usage.py`, `deploy/node_usage.py`) |
| `canon` (phase 3b) | alias map | `{}` (no equivalent) |
| `contracts` (phase 3c) | none (claims ride `docstring_claims`) | normalized extractor rows (Java/Go; Node and Lean emit none, the consumer is generic) |
| `provenance` (option D) | absent (engine-direct reads) | raw `provenance` verbatim when present (Lean text/D2; absence is engine-direct) |

### The `_engine` collapse (phase 3b)

Python facts used to carry a live `_engine` (the analysis)
that consumers queried directly; engine-less facts
(through-raw, Java/Go, loaded contracts) got empty answers.
Each consumer now reads `_derived`, with the engine path
kept byte-identical where it exists:

- Census scope mapping: `_module_dotted(index)`
  (`survey/census.py`) replaces the engine table.
- Sharing owners: `_cached_facts`
  (`mcp/server.py`) sets `_owners` for Python too;
  `resolve_question` (`src/deixon_engine/sharing.py`) prefers it.
- F2 usage (`public_families`, `user_reach`, loop
  questions): precomputed unscoped tables; the deployment
  scope still applies at read time (it postdates
  derivation).
- `canonical()`: the transcribed must-alias map, so the
  skeleton merges aliases on every path.
- Answers-driven deployment: proven placed verbatim
  (differential over answers variants); the engine reads
  run only inside native `run()`.

Deliberately NOT converged (recorded exceptions, each
with a tractability reason): Python confirm refuses
engine-less facts explicitly (`ConfirmRefused`, no
analysis to query); the F1 options extractor and the
bug-patterns provider are AST-deep; `accesses()` needs
Access objects designed over rows (phase-4 work).

### Contract consumers (phase 3c) and the init seam (phase 3d)

- Java/Go contract rows feed the same two paths as Python
  docstring claims (Node emits no contract rows, so nothing feeds):
  every contract hints + scores
  (thread-relevance, `+CLAIM_EACH`, zero new constants);
  only positive kinds (`ThreadSafe`, `Immutable`,
  `GuardedBy`, `concurrent-safe`) save from the
  `NO_INTENT` demotion (`_CONTRACT_POLARITY` in
  `survey/slices.py`, feed in `contract_claims`). Contracts never feed sharing answers: answers
  are user facts, contracts are claims to test.
- The init track's R1/R2/R3 rules moved to
  `_init_rule_candidates`
  (`index/patterns.py`) over a fact-provider seam;
  Python's AST reader, Java's tree-sitter reader (`<init>`
  baseline), Node's tree-sitter reader (`constructor`
  baseline, TypeScript parameter properties) and Go's
  tree-sitter reader (`NewT` baseline, or the interface-named
  constructor resolved from its return-site literal)
  (`index/init_providers.py`) are providers.
  The Lean provider is future work: there is no init-shaped
  ground truth for it yet.

### Routing: what goes through raw, what stays native

Routed by default (proven identical tool-by-tool in
`tests/test_v2_switch_parity.py`): facts dumps, coverage,
propose, skeleton, module check, confirm's index,
usage/F2 questions, and the cached question/answer paths.
Two narrow carve-outs stay native: `concurrency_facts`
with `bundle=` (bundle filtering needs whole-tree
analysis) and `usage_questions` on answered trees
(`derived_report` needs `accesses()`). Staying native by
construction, verified unaffected: F1, census report,
data-model check, reproduce, bug patterns, temporal's
index, and confirm's facts.

## V1 vs V2

| Aspect | V1 | V2 (cutover) |
|---|---|---|
| Default Python path | Bypasses raw (direct AST walk) | Through raw v2 (emitter transcribes the direct pipeline); native on escape hatch |
| Raw format | v1 (functions/classes/calls) | v2 additive union (+`vars`, `contracts`); reads 1, 2 and 3 (v3: Lean text rows) |
| `Inputs` / dxfacts | v1 triple + thin `_derived` | Same v1 triple; `_derived` is the union above |
| Go package vars | Unresolvable | Resolved via shared `_members` |
| F2 usage on raw paths | Empty (no engine) | Served from `_derived["usage"]` |
| Aliases on raw paths | Identity (unmerged) | Merged via `_derived["canon"]` |
| Stated contracts | Did not exist | Emitted and consumed (hints + demotion, Java/Go; Node and Lean emit none) |
| Init rules | Python AST, inline | Same behavior behind a provider seam |
| Confirm without engine | Would crash or half-answer | Refuses explicitly, tested |
| Unchanged seams | `py2_files`/dotted modules, `_Source` Python-AST, per-language branches where semantics differ | Same — plus the recorded exceptions above |

What the cutover did NOT do: bump the dxfacts version,
touch the Java/Go extractors' architecture, converge
confirm/F1/patterns onto rows, or change how slices are
ranked (`propose_slices` is called directly and never
routes).

## Beyond the facts contract: gates, guards, and miners

Mechanisms every engine change must respect that are not part of the facts contract.

### Check-time gates

Six refusals fire before or during checking, each with a negative test: `require_claims`
(properties need an English claim sentence), `require_scope_covered` (clean verdicts over
unmodelled slice writers are refused), the revisit gate (`require_no_pending_revisits`),
the reason lint (hedged falsified verdicts refused), `require_classified` (variables
classified or `@unclassifiable`), and `require_code_tags` (every action but a terminally
named one carries the `@code` function it models).

### The review tripwire

`review/baseline.py` regenerates each touched proposal's skeleton on both trees and diffs
shapes the proposal digest cannot see: `drifted` (with a capped diff), `identical`, `new`,
or `unavailable`. Nothing is stored — proposal ids are content-stable, so baselines
regenerate on demand, and only flagged proposals cost anything. Structural proposals
are skipped.

### The golden store in the review

`review/golden.py` judges the change against the approved golden, so the review's evidence
can carry the fact a reviewer wants first instead of leaving it to the post-commit hook beside it.
`review_diff`, `review_commits` and `check_review_report` take `store` (a file path); without it
the review reads the repository's registered pointer, `<pkg>/.deixon/golden.json`, written by
`guard.hook install --store`. `install` refuses to register over a file that already holds a store,
because that path is also the store's documented home (`docs/user-manual/use-cases.md`): a
whole-tree registration (`--pkg ""`) would otherwise overwrite the baseline it names and leave a
pointer that resolves to itself. The post-commit hook's review half is the one caller that never
leaves that choice open: it is handed the store its guard half judged, and when the guard half judged
none it is told so outright (`review.golden.NO_STORE`) rather than left to resolve a pointer the guard
never read — one report cannot carry the guard's "no golden store at `<path>`" beside the review's
claim about the registered one.

Every result carries a top-level `golden` block: `state` (`absent`,
`slices-only`, `current`, `behind`, `unrelated`, `unverified`), the sha256 `digest` of the store's
bytes and the `ref` it was approved at, `source`, `pkg`, the `claim` it may make (`"none"` unless
the approval is current or behind with a digest and a ref), `properties_checked`,
`properties_reused`, and one item per curated property, per slice, for the package tree and for
each logged drop. The `digest` names the bytes the review actually read, so the post-commit hook's
path stages the parent's committed store as the blob git holds it — `parent_store` reads it as bytes,
not text, so no trailing newline is lost and no CRLF becomes LF — and there the digest equals
`sha256(git show <ref>:<store>)`: a recorded review can be re-checked with the bytes it was made with.
Nothing consumes the digest today: no tool takes one as an input and none is compared, so it is a
name a person hashes rather than a check the engine runs.

Three states refuse the review: a curated property that held at approval and confirms a defect at
head with a clean base (the guard's BLOCKING narrowed to a clean base — the same rule, not a second
one, so the two halves of one post-commit report cannot disagree about what a broken approved
property is; the guard describes a break wherever it finds it, the review refuses only one it can
place in the change), a curated property whose file is gone at head and whose drop the store does
not log, and a store approved for another package. The first two assert that *this change* did it,
so a store whose approval cannot be placed in the change — no git history, or a ref that is not a
sha — reports them FYI and withholds its claim; a package mismatch is decidable without ancestry and
refuses either way. A store that does not parse, or holds neither `slices` nor `properties`, is
refused rather than reported as a baseline that never existed, and a stale or absent one withholds
the claim (`golden.claim == "none"`) instead of letting a clean-looking review be read as "clean
against the golden".

Slices are checked for presence and identity, never re-derived: a store key is a proposal's state
key, so presence is free, and identity is one git fact (`git rev-parse <ref>:<pkg>`). The canonical
derivation stays `golden_run`'s. The review writes no store and re-approves nothing — that is the
person's step — and a refusal is the review's verdict, not a filed finding.

### Static-only confirmation

The `reproduce_*` tools and `choose_evidence_policy` are retired: confirmation reads the
real code's source step by step and never runs it to reach a verdict. Generated test outlines are marked
NOT EXECUTED. The one fresh-run exception is `model_derived_tests`, which runs code through an
agent-written adapter, as guidance, not as a verdict; the recorded-call replay (`DEIXON_REPLAY`)
is the other path that can run code, and SECURITY.md owns that inventory.

### MCP-only enforcement

Rule 11: the engine is an MCP server, with no shell CLIs (`mcp/cli.py` and
`mcp/tty_prompt.py` are deleted) and `tests/test_mcp_only.py` enforcing it.

### Capability map and lockstep

`docs/developer/capability-map.yaml` is the join between capabilities and their
code, tests, docs, claims and pins — by reference only: it stores no claim
wording, grades, counts or results, and its header states its canonical-home
rule. `tools/dev/change_impact.py` verifies that every reference resolves and
that every changed code path is mapped (default-deny).
`docs/developer/capability-exceptions.yaml` holds the owner's timed waivers
(`waives`, each with an `expires` date; an expired waiver is reported, not
honoured silently). Separately, CI checks claim/evidence lockstep trailers
(`tools/dev/check_lockstep_trailers.py`), so a claim change and its evidence
change land together.

### The checker process lifecycle

A checker is a child process (a JVM for TLC and Alloy), and 0.6.0 closed the ways one could outlive its parent or
pass a timeout off as a verdict (`checker/process.py`, `tests/test_checker_lifecycle.py`):

- **Every JVM starts through a launcher** (`tools/DxeLauncher.java`) that calls the real main in the same JVM and
  exits on its own deadline or when its stdin reaches end of input. The parent hands it a pipe it never writes to,
  so the pipe closes when the parent dies by any means, SIGKILL included — the parent-death signal macOS does not
  have. A command that is not a JVM gets the same watch from a supervisor passed to `python -c`.
- **The group is killed on every exit path**, not only on a timeout, and a run reported as timed out always ends
  in a group kill. Output is drained with `communicate` before the kill, so a descendant holding the inherited
  pipe can no longer discard the stream and the deadline marker (an emptied Alloy run used to be able to read as
  clean).
- **The reaper compares a monotonic deadline as well as the wall clock**, so a clock step or a suspend cannot make
  a live checker look expired; it matches the recorded process start time, so a reused pid is never touched, and
  its stale-temp sweep touches only deixon's own folder names.
- **The first checker launch in a process reaps recorded groups past their deadline** and removes stale temp
  folders, so a crashed earlier run leaves nothing running.

### Shipped data (package data)

Everything the engine reads at run time ships in the wheel: the pattern catalogue and its examples, the
change-shape bundles (`catalogue/bundles.yaml`), the platform modules and probes, the skills, the Java extractor jar
and the Go/Lean extractor sources. An earlier 0.6.0 build omitted `catalogue/bundles.yaml`, so `load_bundles()` raised
`FileNotFoundError` from an installed wheel (reached from `mine_history` and the bundle-overlay gate path) while the
source tree passed; the 0.6.0 wheel carries it, and `tests/test_packaging.py` now builds the wheel and asserts the
shipped set — including a test that walks the package for runtime data and fails when a new file is not declared in
`[tool.setuptools.package-data]`.

### The fix-history miner

The `mine_history` tool scans a repo's fix-like commits for bundle×fix co-occurrence,
trigger-idiom candidates, calibration inputs, and frozen baseline snapshots. Outputs are
candidates, never adoptions: a person reviews before anything feeds the engine.

## Working on the engine (pointers)

- The byte-identity gate is the `tests/test_v2_*.py` family
  (native vs through-raw Inputs): a failure is
  stop-and-reflect — fix the emitter or the arms, never
  weaken the comparison.
- The routing gate is `tests/test_v2_switch_parity.py`
  (every routed tool, native vs default).
- Judgement backends (the judge interface, `choose_judge`,
  `judge_setup`) read `Inputs` but never alter facts; their
  design lives in
  [judge-backends-plan.md](judge-backends-plan.md).

