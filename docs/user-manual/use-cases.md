# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> deixon use-cases

*Level L1 · Audience: anyone evaluating the fit · Time: 15 min · Prereqs: none · Next: [field-guide.md](field-guide.md)*

## Introduction

deixon (Ancient Greek **δεῖξον**, *"show!"*, said DAYK-son) is lightweight
neurosymbolic verification and regression guarding for coding agents, over
MCP. Model what you have, or what you plan to build: it has found **temporal
bugs** (race conditions, deadlocks, lost updates, ordering violations,
liveness failures) and **structural bugs** (missing guards, bad defaults,
unchecked cross-component assumptions) in Python and Java code, by modelling
small slices as formal specs — the agent writes the models, the checkers
judge them — and running real model checkers (TLC for TLA+, the Alloy Analyzer)
over them. You never read the specs: the tool reports **findings in the
language of your code** — function names, states, and the interleaving or
the configuration that breaks. The loop itself is shared with neighbours;
what deixon adds is the discipline around it — confirmation against the real
source, refusal gates, and graded evidence
([where deixon stands](key-concepts.md#where-deixon-stands)).

One workflow serves every change, entered at one of four entries and leaving
through a golden copy. The stages run S1–S5 in order for the entry (a stage
the entry skips is omitted, not stubbed):

| entry | when | stages | ends at |
|---|---|---|---|
| E0 adoption (§1) | existing code, no requirements document, no golden copy | triage, depth, confirm; requirements recovered from code | the first golden copy, bootstrapped from code |
| E1 new system (§2) | empty folder, prose description | S1 requirements, S2 hand-off, S3 drift, S4 resolution, S5 golden | the first golden copy |
| E2 change (§3 bug fix, §4 capability/feature) | a bug report, a feature, a requirement change | the delta, grounded; S1–S5 | an updated golden copy |
| E3 check-in (§5) | a commit, a PR, a self-check | the diff against the golden copy | an updated golden copy |

Each entry below keeps its walkthrough and examples; the entry label says
where it sits in the workflow.

### What every entry feels like

The four gates differ in what you bring; the experience inside is the same:

- **One question starts it.** `begin_run` asks "What are we doing?" (or, in an
  empty folder, whether to describe a new system) and routes your answer into
  the workflow. The specs stay behind the scenes; the English acceptance
  scenarios are the contract you read.
- **Every finding names its evidence.** Confirmed or model-level, each finding
  says how strong its verification was and what would falsify it. Static
  scope means nothing is demonstrated by running your code: sketched tests
  are outlines, never executed verdicts.
- **You decide; the agent never disposes for you.** The decisions wear
  different names per gate — E0 asks you to accept or drop each recovered
  stub, E1 asks you to accept scenarios and answer questions, E2 resolves
  drift with you, E3 asks you to accept each golden property — but the shape
  is one shape: the tool proposes, you say yes, and only your yes moves it.
  Waiving a property, removing a seen requirement, and blessing a new
  golden all need that yes; an agent's say-so is refused.
- **Nothing lands silently.** The post-commit hook reports and never gates;
  the review refuses only when an approved property newly confirms a defect,
  and that refusal blocks neither a push nor a landing — CI runs neither today.
  A change becomes the new golden only through your explicit step.

### The machinery all four share

One router, one skill set, one store:

- `begin_run` (`src/deixon_engine/refine/begin.py`) picks the entry from
  your goal and hands the run to the `workflow` skill; the entry sections
  below are that skill's chapters.
- `src/deixon_engine/workflow/` runs stages S1–S5: requirements and
  specs-R, the hand-off the coding agent sees, the drift check, resolution
  with you, and the carry into specs-I.
- The golden store (`src/deixon_engine/guard/jit.py`) holds the curated
  properties every entry leaves behind and guards every later change
  against; the review gate (`src/deixon_engine/review/diff.py`) checks
  each diff against the slices and properties it touches.

Learn one entry and you know the moves in the other three; only what you
bring through the door changes.

Examples below are **hypothetical**: small invented systems that isolate one
bug shape. Each names the shape it shows, so you can match it to your own code.

## Motivation

Temporal and structural bugs share one property: **the code is wrong on a
path the author never imagined** — an interleaving, a restart order, a
configuration combination. Consequences:

- They escape code review, because each thread/task in isolation looks fine.
- They can escape tests, because the failing interleaving or config can be a
  rare one; a test suite can pass many times before failing in production.
- They are expensive: a 3 a.m. deadlock, a silently lost firmware update, a
  double charge. The debugging cost dwarfs the fix, which is often 3 lines.

Model checking explores the interleavings of a model systematically rather
than sampling them, within the bound the model covers. deixon's job is to
make that usable for real code: it builds the models from your code, checks
them within stated bounds, and translates counterexamples back into
code-level findings and fix recommendations.

## The no-tool baseline

What teams do today, and what each practice is designed to surface (illustrative, not measured):

| practice | what it is designed to surface | what it can miss (illustrative example) |
|---|---|---|
| Code review | obvious missing locks, style | Interleavings across files. A reviewer sees `get_register` and `set_register` in the same driver file and still misses that two threads can interleave them; the fix is a mutex added after the fact. |
| Unit tests | single-threaded logic | Any bug needing a specific thread order. A test that starts two threads and joins them exercises one schedule out of thousands. |
| Stress / soak tests | frequent races | Rare interleavings and restart-order bugs. A motor controller that leaves its endstops armed across a reconnect needs a *reconnect* mid-job to fail; soak tests rarely restart the controller. |
| Staging environments | config drift, integration | Production-only interleavings (different core counts, timing) and production-only configs (a `clock_freq` defaulting to 0 divides by zero only with a config that omits the frequency). |
| Postmortems + hardening | the exact bug that just bit | Siblings. After fixing one missing guard, the three identical missing guards nearby stay. An unconstrained axis speed is the kind of bug that recurs once per machine geometry. |
| Static linters | syntax-level patterns | Anything semantic: lock *ordering* across three threads, barrier placement (a wait-for-moves barrier missing before a filament-runout script), yield points in a long read loop. |

A model check covers the interleavings of the model within its stated bounds,
where testing samples schedules; it is not a comparison of effectiveness. The
rest of this guide walks the four entries in order.

## E0: adopt deixon on existing code (discover)

**You have:** a codebase you suspect (or just inherited).
**You run:** a symptoms hunt, then a first-look over the ranked slices.
**You get:** two ranked lists — **fix-priority** (strong suspects: cheap to
confirm by reading, fix directly) and **deep-eval priority** (weak-signal
suspects worth model-checking precisely because a human would dismiss them).

The unit of work is the **slice**: one state item (an attribute, a global, a
slot) plus every function that reads or writes it, across every thread,
task, callback, and process that can reach it. The tool ranks slices by
evidence (cross-context access, missing synchronization intent, history)
and, for each slice, recommends an action: fix now, spec-and-check, or
dismiss with a recorded reason.

### Walkthrough

1. Install deixon in the project's clone and run the hunt. It surveys the
   code (imports, threads, locks, callbacks, loops) and proposes slices.
2. Read the fix-priority list top-down. Each entry names the state, the
   racing functions, and the concrete remedy ("guard with the existing
   `self.lock`", "move the join outside the lock", "add a barrier").
3. For entries you cannot confirm by reading, run the deep check: the tool
   generates a TLA+/Alloy spec of the slice and model-checks the property
   (mutual exclusion, no lost update, ordering). A counterexample becomes a
   finding with a reproduction sketch; a pass raises confidence.
4. Dismissed slices record why (deployment config says single-threaded,
   lock held by caller, etc.), so the next run does not re-surface them.

### Examples

**1a. Hypothetical: missing mutex (race-mutex).** A machine controller's
UART driver exposes `get_register`/`set_register`, which talk to
stepper-driver chips over one shared serial line. Two threads interleave a
get between a set's write and read; the response is attributed to the wrong
request. The slice (UART state + get/set + callers) ranks high on
cross-thread access with no lock in either function. Recommended action:
fix now — wrap both in a mutex. Deep-check alternative: a 2-process TLA+
spec with a "no response mismatch" invariant fails in seconds and shows the
exact interleaving.

**1b. Hypothetical: starved event loop (liveness-yield).** A
print-from-file handler reads in a tight loop without yielding, so other
event-loop events (temperature checks, endstop watches) stall during long
reads. The slice ranks on loop-without-yield plus cross-task state.
Recommended action: spec-and-check — the fix (pause after each read)
changes timing for every other event; the model is checked for the property
that no event starves past its deadline.

**1c. Hypothetical: cross-component assumption (missing-check).** In a
motion controller, the endstop steppers must share one microcontroller, but
nothing checks it; a config that splits them across controllers silently
mis-homes. This is structural, not temporal: no interleaving, just an
unchecked relation. The pattern slice (state: stepper→controller mapping;
writers: config parsing + homing) flags "relation assumed, never
validated". Recommended action: fix now — add the check at config time.

**1d. Hypothetical: asyncio response cache.** A web service caches,
per-request, the current user's permissions in a module-global dict keyed
by task name, cleared in a `finally`. Under `asyncio.gather` with two
requests, task A's `finally` clears task B's entry mid-request; B proceeds
with empty permissions and fails closed — or, one refactor later, fails
open. The slice (global dict + readers/writers + task contexts) ranks high:
shared mutable state across tasks with lifetime tied to task scheduling.
Recommended action: fix now — use `contextvars`. Deep check would show the
gather-interleaving that empties B's entry.

**1e. Hypothetical: Java executor shutdown.** A service submits jobs to a
fixed pool and, on shutdown, calls `shutdown()` then immediately closes the
database pool the jobs write to. Usually the jobs finish first; under load,
a job writes to a closed pool and the update is lost (or throws, and the
throwable is swallowed by the executor). The slice (db-pool state + job
write + shutdown path) flags lifecycle-vs-worker ordering. Recommended
action: spec-and-check — model `shutdown`/`awaitTermination`/close against
job completion and verify "no write after close" before choosing between
`awaitTermination`, a gate, or a drain.

**1f. Hypothetical: config-reload race.** A daemon reloads YAML config on
SIGHUP by swapping a global reference; readers grab the reference once per
request. Safe — until someone adds a "last modified" timestamp updated in a
separate statement. Now a reader can pair the new config with the old
timestamp (or vice versa) and skip a rotation it should have done. The
slice flags the two-item group (config + timestamp) as jointly-accessed
state with a torn update. Recommended action: fix now — publish an
immutable pair.

### To the first golden copy

Triage ends; adoption does not. Confirmed properties become numbered
requirement stubs (`recover_requirements`), and you accept each stub in
your own words or drop it with a reason — both recorded, both yours.
Only then are the confirming specs curated into the first golden copy,
which guards every later change. An undisposed stub, or an accepted stub
whose confirming spec is not among the approved pairs, blocks approval.

## E1: build a new system from prose

**You have:** an empty folder and a description in your own words.
**You do:** refine prose into numbered requirements and specs-R, hand a
specs-free package to any coding agent, check the code against specs-R,
resolve drift with the tool, and carry the requirements into the golden
specs-I.
**You get:** a system whose requirements are machine-checked twice —
before anything is built, and against the code as shipped.

The full run is [greenfield-run.md](greenfield-run.md); the shape in one
paragraph: S1 drafts requirements, models them in Alloy and TLA+, and
closes every gap with you (scenarios accepted, questions answered,
NFRs recorded). S2 hands the coding agent requirements, scenarios, and a
prompt — never the specs. S3 checks the returned code per action
(binding, guards, writes, atomicity). S4 resolves each drift candidate
with you (fix the code, or change the requirement through its own
acceptance). S5 translates each `@req` property into specs-I, shows it
holding and falsifiable there, and only then archives specs-R.

## E2: fix a bug with guardrails (property TDD)

**You have:** a bug report — a deadlock trace, a flaky failure, a wrong
result under concurrency.
**You do:** model the suspect code (deixon reads it, never runs it to reach a verdict) → verify candidate fixes
*before* implementing → land the fix with its spec as a durable regression
artifact.
**You get:** certainty the fix addresses the root cause (not a symptom),
certainty it introduces no sibling violation, and a spec that fails if the
bug ever returns.

This is property-based test-driven development: the "test" is a temporal or
structural property ("no lost update", "token cleared only by its owner",
"restart always resets"), checked exhaustively over the model rather than
sampled over runs.

As an E2 entry the flow is report → requirement and property → the
fails-before/holds-after gate (the property must fail on the pre-fix code,
confirmed statically, before any fix is accepted) → implementation from the
hand-off → the same S3/S4/S5 as E1, ending in an updated golden copy.

### Walkthrough

1. Describe the symptom in prose (or link the tracker issue). The tool hunts
   the suspect area (a package is enough to start) and proposes the
   highest-likelihood slices for a deep dive.
2. It generates a spec of the slice **as the code is today** and checks the
   property the bug violates. The counterexample **pinpoints the root
   cause**: the exact interleaving/order/config the report only hints at.
3. You sketch the fix (often in the spec first: add the lock, the guard, the
   barrier). The tool re-checks: property holds, and no *other* property of
   the slice newly fails (sibling check).
4. Only then do you implement. The spec and its properties are committed
   beside the code as durable artifacts; the guard re-checks them. If a later
   refactor reintroduces the shape, the gate fires before merge.

### Examples

**2a. Hypothetical: lost response (race-response-loss).** Symptom:
occasional "no response" from a motor controller under load. Suspect area:
the serial retry layer. The spec of `send_with_response` (send, event wait,
callback) against two concurrent senders shows the loss: sender A's
callback consumes sender B's response. Root cause pinpointed without
guessing. Candidate fix (a mutex around the send/response pairing)
re-checks clean; the durable property is "every response is consumed by its
sender".

**2b. Hypothetical: restart that doesn't (missing-guard).** Symptom: the
controller's RESTART command sometimes leaves it in the old state. The spec
of the restart path shows the missing reset edge: one state variable
survives. Property: "after restart, all controller state equals boot
state". The fix adds the reset; the artifact guards every future
restart-path edit.

**2c. Hypothetical: divide-by-default (init-value).** The `clock_freq`
setting defaults to 0; any clock computation divides by zero unless the
config sets a frequency. Symptom: crash on a minimal config. The structural
spec (config schema × initialization order × uses) shows the 0 reaching the
division. Property: "every divisor is nonzero on every config path". Fix:
default to 1. The artifact now rejects any future zero-able default that
flows into arithmetic.

**2d. Hypothetical: payment double-charge.** Symptom: rare duplicate
charges. Suspect: the charge path (check ledger → call gateway → record).
The spec over two concurrent requests for the same order shows the
check-then-act interleaving: both see "uncharged", both charge. Candidate
fixes compare in-model: unique idempotency key (holds), row lock (holds but
serializes all charges), in-process lock (fails: two replicas). The team
picks the key *because the model proved the lock insufficient* — a decision
no test could justify. Durable property: "one ledger row per order id".

**2e. Hypothetical: token stranger-clear.** Symptom: a distributed lock
sometimes "sticks" held after its owner died. Suspect: the release path.
The spec of two acquirers sharing a namespace shows it: owner A's `release`
clears the token *after* owner B already stored theirs — B's token is
erased and nobody holds a valid one, yet everyone thinks B does. Property:
"a clear only removes its own token". Fix: compare-and-clear on identity.
Durable artifact included.

**2f. Hypothetical: shutdown hang.** Symptom: service occasionally hangs on
SIGTERM. Suspect: the worker/shutdown handshake. The spec (workers ×
shutdown flag × queue drain) finds the order: shutdown sets the flag while
a worker is blocked pushing to a full queue nobody drains anymore — classic
join-while-holding / wait-while-blocked cycle. The fix (drain before join,
or bounded push with flag check) is verified in-model, including the
previously-hanging schedule. Property: "shutdown completes on every
schedule".

### Which proof counts

"Fails before, holds after" can be shown four ways, in this precedence: the
E2 bugfix gate (`property_fails_on_golden`, run at fix time on the fix's own spec)
decides; the E3 lazy check across base and head (`confirm_on_both`, class
`fixed`), the change review (`review_diff`, "restored"), and the golden
guard (`golden_run`, cleared) corroborate but never override it. When they
disagree, re-run the gate — the later proofs re-check, they don't re-judge.

## E2: add a capability or feature (grounded delta)

E2 has two sub-routes that share S2–S5. A **capability** starts from stated
intent with no requirements document: declare each intent item (your yes is
recorded per item), receive its guardrails, implement, and run the gate —
an item the agent marks itself BLOCKs. A **feature** starts from
requirements: its own delta requirements plus the existing behaviour it
relies on as context requirements, grounded against the checked system
(`check_grounding` refuses context the code contradicts). Both end in an
updated golden copy.

**You have:** a feature to build or a change to make in a concurrent system.
**You do:** declare the intent → receive the change's guardrails → implement
and run the gate.
**You get:** formal temporal/structural guardrails in place *before* the
change is conducted, so subtle side-effects cannot creep in unnoticed.

The mechanism is **change-slices**: the tool maps the intended diff to the
slices it touches, matches the change shape against a **catalogue of
change-shape bundles** (`new-thread`, `new-callback`, `new-lock`, … — each
bundle names the guardrails its shape historically needs, mined from real
bug history), and attaches the resulting properties to the change. The
gate (`gate_change`) reports PASS or BLOCK with the guardrails the change
still has to discharge. It runs no checker itself; a BLOCK stands until a
later PASS over the same diff or your explicit override, and completion
refuses while one stands. You or your agent check the guardrails on the
new code (`golden_run`, `confirm_on_both`) and decide. `gate_hook` prints
a pre-push hook that only warns.

#### Refining the intent first

Before the gate, the intent itself can be refined: `refine_intent` reads the
intent record and reports each statement as a `gap` (a symptom with no
invariant, or a feature with no bound), a `contradiction`, `already-true`,
`vacuous`, or `unformalizable` (tested; no real-world use reported yet).
Each finding goes to the person through `ask_user` in their words; an
unanswered `gap` or `contradiction` blocks completion rather than becoming
an assumed spec, and an `unformalizable` item counts only with the person's
recorded yes.

Each refined item then binds to at least one falsifiable property before the
gate, and `gate_change` reports PASS or BLOCK per item from that property's
verdict — an item with no binding reads BLOCK `unrefined`. In the review,
the three-way comparison (`head ⊆ base ∪ delta`) reports a head behaviour
outside base-plus-delta as a `side-effect-candidate` labelled `unrequested
change`. The step-by-step agent procedure lives in the `change-guard` skill;
this section states only what the person sees.

### Walkthrough

1. Write the intent in prose ("add a background indexer", "parallelize the
   parsers", "add a second homing speed"). The tool fills a structured
   template with you: which states, which contexts (threads/tasks/callbacks),
   which synchronization you plan.
2. It maps the intent to slices and matches change-shape bundles from the
   catalogue (universal core) plus your system's overlay (patterns mined
   from *your* history in an explicit, reviewable phase 0 — never silently).
3. Each matched bundle contributes guardrails as checkable properties
   ("the new thread's writes are visible before the join reads them",
   "the new callback cannot run while the object is half-constructed",
   "the new lock is ordered consistently with these three existing locks").
4. You implement, then run the gate on the diff and check each guardrail it
   lists on the changed code. A guardrail that fails comes with its
   counterexample; the checked properties stay as durable artifacts of the
   change. Nothing stops a merge that skips this.

### Examples

**3a. Hypothetical: background indexer (new-thread bundle).** Intent: "index
uploads in a background thread; the request path reads the index." Touched
slices: the index map, the upload counter, the shutdown flag. The
`new-thread` bundle contributes: visibility (writes before join/publish),
shutdown (thread joined before resource teardown — cf. the 1e/2f shape),
and teardown ordering. Implementation detail the guardrails surface: the first
draft publishes the index reference *before* the final batch is written
(constructor-publishes-early shape); the gate's counterexample shows a
request reading a half-built index. Fixed before merge.

**3b. Hypothetical: parallel parsers (new-thread + shared-buffer bundle).**
Intent: "parse the 8 shards concurrently into per-shard buffers, then
merge." The bundle asks the question the author skipped: who owns the merge
— and is the merge barrier (join-all before read-any) actually on every
path, including the error path? First draft returns early on a shard error
while other threads still write; the gate shows the use-after-teardown.
Fix: join in a `finally`, merge after. Property kept: "no buffer read
before its producer joined, on every path".

**3c. Hypothetical: render hooks (new-callback bundle).** Intent: "let users
register render hooks called during refresh." The `new-callback` bundle
contributes re-entrancy ("a hook may call back into the renderer — is
refresh re-entrant?"), registration lifetime ("hooks added/removed while a
refresh is in flight"), and lock discipline ("the refresh lock is held
during the callback — can the callback take it again?"). The gate models
the plausible bug the author never considered: unregistering a hook from
*inside* that hook while the dispatcher iterates the list.

**3d. Hypothetical: second lock (new-lock bundle + ordering).** Intent:
"add a per-connection lock alongside the existing global pool lock." The
`new-lock` bundle's core guardrail is ordering: every acquisition of both
locks, on every path, in the same order. The map of touched slices shows
one path (error cleanup) taking pool→connection while the fast path takes
connection→pool. The gate produces the two-thread deadlock cycle. Fix:
reorder the cleanup path. Durable artifact: the documented lock order,
checked on every future change that touches either lock.

**3e. Hypothetical: second homing speed (domain bundle).**
Intent: "add `second_homing_speed` to a new machine geometry." The system's
overlay, mined from its own history, knows this shape bit twice before:
unconstrained speeds and stale limits after homing. Guardrails: the new
speed is constrained on every config path; the limit state is cleared
after homing completes. The author, who never saw those two bugs, inherits
their lessons as checked properties.

**3f. Hypothetical: cache layer in front of a client (structural bundle).**
Intent: "cache GET responses in-process." Touched slices: the cache map,
TTL state, the invalidation hook. Guardrails: invalidation reaches every
entry the write path affects (no stale survivors); concurrent
read-while-invalidate returns old-or-new, never torn; memory bounded (the
liveness cousin: unbounded growth is a slow leak). The gate models the
classic: invalidation keyed by URL path while reads are keyed by path +
query — one family of entries never invalidates.

## E3: check in (review the change)

E3 has two shapes. **On request**, you pick "Review a change" and name the
change (working tree, commit range, or PR): the agent exports its two trees
and reviews the diff against the golden copy. **Automatic**, the
post-commit hook reviews every commit (see below) — on by default once
installed, advisory, time-boxed. Both shapes end in an updated golden copy.
Each review also carries the golden's own judgement: it is the review, not the
hook, that refuses when an approved property newly confirms a defect.

**You have:** a pull request — a bug fix or a feature — ready for review.
**You do:** nothing extra once a CI job runs the guard on the PR. **There is
no hosted CI and no merge gate.** You or your agent run the guard by hand, or
a local post-commit hook runs it advisory-only after each commit. See
"Running it today" below.
**You get:** one report block on the PR naming, per affected slice, what
changed in temporal/structural semantics, and — only over properties a
human has curated and approved — a refusal of the review, not a merge gate:
nothing here blocks a push or a landing by itself.

### Walkthrough

1. On PR submission the guard regenerates slices from the changed
   regions, builds before/after specs just-in-time (no stored spec to
   go stale), and compares them.
2. The report separates three tiers. `WARN`: a new writer appeared for
   existing state, or a new slice appeared — a reviewer looks, and if
   the change is intended, approves it as the new golden baseline.
   `FYI`: drift worth recording, no action. `BLOCKING`: a curated
   property that held before now confirms a violation — a finding to
   reproduce, not yet a proven bug; the review refuses and nothing else
   blocks.
3. Silence is a result: renames and refactors that touch no modelled
   state produce "no temporal or structural change in modelled slices",
   so an empty report means something.
4. If the report is silent on a change you suspect, you can hand-pick
   the slice and ask for full spec generation and model checking; the
   ranked cutoff is configurable, and never a boundary on what can be
   checked — only on what is checked by default.

### Running it today

**There is no hosted CI and no merge gate.** Nothing blocks a merge. The
walkthrough above is what a hosted CI job would do. Today there are two ways
to run the guard:
- **after every commit**, with the local hook below;
- **by hand**, with three tools on the
deixon MCP server, which your agent calls. There is no shell form: the
person steps need elicitation, so they run inside an agent session.
Each takes
`repo` (the repository path), `pkg` (the package directory to model) and
`store` (the golden store file, e.g. `golden.json`; you choose where it
lives and whether to commit it).

1. **`golden_review` — decide which properties guard the code.** Curated
   properties live in `<pkg>/.deixon/`: temporal ones as
   `"Spec.tla:Spec.cfg"` in `properties`, structural ones as
   `"Model.als:Check"` in `alloy_properties`. Called without `decision`, it
   presents each candidate: its English claim, its verdict on the code at
   `ref`, and any counterexample. You read the sheet and decide; your agent
   does not decide for you. `decision: "accept"` records the property in the
   store as a baseline, and is refused if a property has no English claim
   comment above its definition, or if accepting it would exceed a
   per-domain limit. `revise` and `reject` record nothing.
2. **`golden_approve` — snapshot the approved revision.** It records every
   modelled slice's canonical hash at `ref`, plus every property accepted in
   the store, each re-checked at `ref`. It also records the input it derived
   from: a digest of the exported archive's members (each path, its kind and the
   hash of its bytes or of its link target, so an attribute, an `export-subst`
   rule or a line-ending setting moves the name where the package's git tree id
   would not), the digest of the engine files that produced the slices, the
   interpreter and the language. Two approvals of one input must give the same
   slices, so a store whose slices moved while its input did not is refused
   rather than written, since that set would report phantom changes on every
   later run. The check compares the four fields it records, and refuses only
   for Python; for Java and Go (and Node, until its audit lands) the runtime the
   derivation uses is not one of them, so a moved set is written and noted on
   every later run. If you can name the difference and accept it,
   `golden_approve` asks you; your yes covers exactly the ids it listed, and the
   store records it, printed on every later run. You do not need to list properties
   again; one you do pass must already be accepted through `golden_review`, or
   nothing is written. A property leaves the store only when you name
   it in `drop_properties` or `drop_alloy_properties`; one whose spec or model
   file is gone at `ref` is refused until you drop it. Use `temporal_limit` and `structural_limit` to set how many
   properties each domain may hold.
3. **`golden_run` — guard a change.** With `base` (e.g. the PR's merge base)
   and `head`, it regenerates the modelled slices on both, compares them,
   re-checks every stored property against `head`, and returns the ranked
   `report` (BLOCKING / WARN / FYI, or the silent line) with `stats`.
   `exit` is 0 unless you pass `gate: true` and a property that held at
   approval now confirms a defect; then it is 1. Without curated properties,
   nothing can block.

When a WARN is intended, re-run `golden_approve` at the PR's head; that
makes the after-state the new golden.

How long a run takes depends on what changed:
- **Nothing under `pkg` changed:** no slice is re-derived, and the run is instant (well
  under a second on a package deixon's own size). Its two archives are read to confirm
  the package's bytes really are the same, which is a fraction of a second on a package
  this size.
- **Something under `pkg` changed:** each revision not already derived is derived once
  and cached under the archive view's digest, the interpreter and the engine's digest.
  After each commit, the hook derives only the new head, because its base is the
  previous commit's head.
  On a package deixon's own size that is about 1.5 minutes. A run that must
  derive both revisions takes about 3 minutes. The first run after upgrading derives
  once more, because the cache key changed.
- **The engine itself changed** (as when deixon guards its own package): a cached
  derivation records the engine files it depends on, which are the engine modules loaded when it
  was stored, the engine's data files, the `dxshim` modules it ran, the Go extractor's
  sources and the YAML parser's version. It stays valid while those are unchanged.
  An edit to engine code a derivation never loads keeps the base's derivation and skips
  most of the re-derivation cost.
- **Properties:** a property whose inputs are those it was approved on reuses its approval
  verdict, with no checker run. For an Alloy property, the inputs are its model files. For
  a TLA property, they also include every Python file in the repository, because its
  confirmation indexes the whole tree, and the root `pyproject.toml`, `setup.cfg` and `setup.py`,
  which decide the Python version the confirmation models. Once checked, a verdict is cached under the
  property, its inputs, the engine code the check ran, the checkers and the Python version. Any later run
  with the same inputs reuses it in milliseconds (tens of seconds → milliseconds on
  a typical property). Timeouts and refusals are never cached.

The local hook below runs the guard as an advisory check, not a merge gate. The review it runs beside the
guard refuses on its own when an approved property newly confirms a defect — the review, not the hook, is
where a curated property answers for a change, and that refusal blocks neither a push nor a landing.

### The local post-commit hook

The advisory job runs locally, because a local repository has no PR to attach to:

```bash
PYTHONPATH=src python3 -m deixon_engine.guard.hook install --repo . --pkg <pkg> --store <store>
```

After each commit, the hook starts `golden_run` over `<commit>^1..<commit>` plus an E3
change review (subprocess, 600 s cap) in the background and exits at once. A commit never
waits for the guard and never fails because of it.
- **Reports** go to `.git/deixon-guard/<sha12>.txt`: the commit, its parent, the time
  taken, the ranked report, and `stats`. `latest.txt` holds the report for the current
  `HEAD`. The full review JSON lands beside the report as `<sha12>-review.json`. The one
  report under another name is a run the budget stopped while it was still queued for
  another run's lock: it writes `<sha12>.queued.txt`, says it never read the parent, and
  leaves `latest.txt` alone, so a commit's own report cannot lose its verdict to a run that
  never looked at the commit.
- **Bounded:** the background run carries a wall-clock budget — `--budget`, 1800 s unless you
  set one. A run that passes it is stopped, the processes it started with it, and its report
  says so: `budget:  stopped after 1800.02s in phase 'E3 review' (the run's budget is 1800s);
  finished: guard, touched proposals`. The report keeps what had already finished.
  Either way the commit has already returned.
- **Advisory only:** the hook never gates and never re-approves. Making a change the new
  golden stays your step (`golden_approve`).
- **To skip it for one commit:** set `DEIXON_GUARD=0`. To skip the review once:
  `DEIXON_REVIEW=0`; to install without it: `hook install --no-review`.
- **To remove it:** `hook uninstall`. The installer refuses to replace or remove a
  `post-commit` hook it did not write, and in a hook it wrote itself it keeps the blocks it did
  not write: a hand-maintained reminder beside the guard survives a re-install byte for byte, and
  `uninstall` takes out the guard block alone. The block is identified by the lines it writes, not
  by its first line's text: a hand-written comment that happens to open the same way is kept, with
  everything under it. Two shapes are refused, file untouched, rather than half-done: a hook whose
  own earlier `exit` would leave the guard where it never runs, and a hook file that cannot be read
  or written (the message names the file). A hook whose lines end CRLF keeps its endings for the
  bytes the installer did not write; the block itself is written LF, so a hook that was CRLF
  throughout comes out mixed.
- **Where the registration goes, and what it refuses:** `install` also writes the repository's
  pointer, `<pkg>/.deixon/golden.json`, so every later review finds the same store. That path is
  also where you may keep the store itself, so `install` refuses — naming the path and leaving
  everything untouched — when the pointer's path already holds a store, and refuses to register a
  store path that is the pointer's own. Pass `--pkg` for the package the store covers, or move the
  store and install again with its new path.

This repository runs it over `src/deixon_engine`, against the committed store
`.deixon/golden.json`. The store sits outside the package, so re-approving it does not
look like a package change. The full test suite stays on demand:
`python3 -m pytest`.

The separate release gate is a *different* hook, and it is the one that needs a
verifier. `install-pre-push` writes a `pre-push` block that checks a release receipt
before a tag push, and **the install is refused when no verifier is configured** —
nothing is guessed, because a hook that cannot name the program that checks a
receipt checks nothing. Name it with `--verifier PATH` on `install-pre-push`
(or the `DEIXON_VERIFIER` environment variable); name the receipt itself with
`--receipt PATH` (or `DEIXON_RELEASE_RECEIPT`), defaulting to `RELEASE-OK.json`
beside the verifier. The post-commit `install` above needs neither: it succeeds
with no verifier set. Remove the release gate with `uninstall-pre-push`. Two checks sit behind that receipt today: the publish decision travels as a release asset beside the wheel, so what was approved is what was published; and claim/evidence lockstep trailers are checked in CI, so a claim row and its evidence cannot drift apart silently.

### Blends: when instructions are part of the tree

One review-root can be read as a blend of agent instructions (skills and tool
declarations included) and code (tested; no real-world use reported yet). The
instruction share of non-blank lines is measured, and both poles — code-only
and instruction-only — are refused with a construct-scope note, never read as a
verdict about the tree. An obligation is reported only against one quoted
instruction line and one located code path, with no correspondence between the
two claimed or checked. This is an E3-shaped read of an agentic tree, not a
second checker: it can be asked for, and it reports composition beside the join.

### Skeleton drift and graduation

Modelled slices get before/after verdicts on every change. Unmodelled code gets a
tripwire instead: the review regenerates each touched proposal's skeleton on both trees
and compares shapes — `drifted` (shape changed, with a capped diff), `identical` (code
moved, shape stable), `new` (no base proposal), or `unavailable`. Regeneration is
on demand, so there is no stored copy to go stale. A drifted flag is a proposal, not a
finding: no checker has judged it yet.

Graduating a drifted slice means giving it specs on both sides: the agent completes the
head spec for head code, authors the same slice for base code (usually a copy with the
drifted parts adapted — the skeleton diff says what moved), and compares the two
verdicts (`diff_check_slice`): the change breaks, restores, or leaves the property, or
the failure predates it. The pair stays model-level until the failing side's
counterexample is confirmed against the code; only then is it a defect or a fix, and
only then does the head spec become a golden property.

A headless run — the post-commit hook — has no agent to do that work, so its follow-up
is mechanical only: it queues the drifted slices (`skeleton drift: N flagged` in the
report) and the next interactive session drains the queue (`drift_queue`) and graduates
each. A queued slice shows as `drift-queued` in later reviews until a screening record
resolves it.

### Examples

**4a. Hypothetical: a refactor that changes who writes shutdown state.**
A "rework shutdown handling" commit in a machine controller reports three
new-writer WARNs (`build_handlers` now writes `command_handlers`;
`connect`/`do_shutdown` now write `is_ready`;
`invoke_shutdown` now writes `state_message`), two new-slice WARNs,
and a collapsed tail of drifted slices. The reviewer's job is minutes:
confirm the three new writers are the intended design, approve, and
the after-state becomes the golden. Without the guard, "who writes
shutdown state changed" is exactly the kind of semantic drift that
passes review unnoticed because every individual diff hunk looks
mechanical.

**4b. Hypothetical: a limit that exists only on paper.** A connection
pool with `limit=1` is supposed to check out at most one resource at a
time. The check (`len(self._dirty) >= limit`) and the bookkeeping
(`_dirty.add`) are separate statements with no lock between them, so two
threads can both pass the check and both check out — the pool silently
runs at twice its limit. This is the class of finding the guard exists to
protect once curated: put the property "never more checked out than
the limit" in the golden store, and any future PR that re-opens the
window gets a refused review instead of a warning.

**4c. Hypothetical: a deadlock hiding in a callback.** A progress
tracker's `start_task` calls the caller-supplied `get_time` while holding
the progress lock. If a user's `get_time` takes its own lock, and another
thread holds that lock across a call that needs the progress lock, both
threads wait forever — yet every line of library code looks correct in
isolation; the cycle exists only between the library and its caller.
Modelled with the caller's lock as declared environment state, the
model checker confirms the deadlock. As a PR guard, this is the
"slice touched by a change to `start_task`" report: the changed
writer set on the progress lock is the WARN, and the curated
deadlock-freedom property is what would make it a BLOCKING finding at review.

**4d. Hypothetical: the innocent-looking helper extraction.** A PR
extracts a `release_if_owned()` helper used by three call sites. The
guard reports one new-writer WARN: the helper now writes the pool's
`_locked` flag on a path where previously only the owner's finally
block did. Reading the named line shows the helper runs *before* the
owner's check in one call site, clearing a flag the owner still
needs. No test failed; the interleaving that loses a release needs
two threads and a specific pause. The fix is a two-line reorder,
found because the report named the state, the new writer, and
nothing else.

## Limitations, in one place

These are stated where they bite, in the pages cited; collected here so a reader
need not hunt for them. None of them is softened by repetition elsewhere.

- **Bounded checks, never whole-tree proof.** A check covers its model within
  stated bounds; a timeout keeps a *bounded hold* to the stated length and never
  flows downstream dressed as exhaustive (`key-concepts.md`: "a bounded hold
  never flows downstream dressed as exhaustive").
- **Unmodelled code gets a tripwire, not a verdict.** The review regenerates a
  touched proposal's skeleton on both trees and compares shapes; "a drifted flag
  is a proposal, not a finding: no checker has judged it yet" (above,
  *Skeleton drift and graduation*).
- **Abstentions are listed, not hidden.** Branch properties report verdicts over
  the modelled guards only; guards the abstraction abstains on "are listed as
  not modelled" (`key-concepts.md`), with no whole-function cover claimed.
- **Languages are uneven.** Pattern kinds differ by language — Python 19, Java 9,
  Go 5, Node.js 4, Lean 0 detector kinds — so depth
  varies with the tree you bring.
- **No merge gate, no hosted CI for the guard today.** "There is no hosted CI and
  no merge gate" (above, *Running it today*): the hook is advisory, and a review
  refusal blocks neither a push nor a landing.
- **Silence is not "safe".** An empty report means "no temporal or structural
  change in modelled slices" (above, *Walkthrough* step 3) — renames and refactors
  that touch no modelled state produce that line, which is a statement about the
  modelled slices, not about the whole tree.

## Reading guide

- New to the concepts: Motivation → the no-tool baseline → 1a, 2a, 3a.
- Evaluating for a team: the no-tool baseline (what you keep) → the entry
  walkthroughs (what changes in your process) → 1d–1f, 2d–2f, 3a–3f (the
  shapes that recur across systems).
- Already designing with Google's
  [Elephant-Goldfish Model](https://github.com/google/elephant-goldfish-model):
  [egm-and-fresh-readers.md](egm-and-fresh-readers.md) for starting from its design
  docs, feeding its reviewers, and the fresh readers borrowed from it.
- Weighing a security category claim: [security-admission.md](security-admission.md)
  for the six gates a slice must pass before any CWE category is named, and what a
  6/6 claim prints beside its sentence.
- Contributing bundles or overlays: what becomes universal core vs a
  per-system overlay is decided in an explicit, reviewable tuning step —
  never silently — with human-review gates on both.

