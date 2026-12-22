# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> Key concepts

*Level L2 · Audience: regular users and agents · Time: 20 min · Prereqs: [use-cases.md](use-cases.md) · Next: [greenfield-run.md](greenfield-run.md), [glossary.md](glossary.md) for one-liners*

The ideas users and agents meet everywhere in deixon, each with a
short example. Tool names are in backticks; the user manual's run guides
show them in action.

## Entries, stages, and the two specs

Every change enters at one of four entries — E0 adoption (existing code,
no requirements), E1 new system (prose in an empty folder), E2 change
with stated intent (bug fix, capability, feature), E3 check-in (a commit
or PR) — and runs stages S1–S5 in order: requirements and specs-R,
hand-off to a coding agent, drift check, resolution with the person,
golden copy. A stage the entry skips is omitted, not stubbed.

Specs-R is the requirements' model, written from prose before the code
exists (E1/E2); the coding agent never sees it. Specs-I models the code
as shipped, drift included, and carries each `@req` property over
(`@carried-from`, shown holding and falsifiable) before specs-R is
archived. E0 has no specs-R: its requirements are recovered from
confirmed findings, accepted or dropped one by one, and its golden is
bootstrapped from the confirming specs. The golden copy is the curated
set of properties that guards every later change.

Example: a bug fix enters at E2 with a symptom, leaves its property in
the golden copy, and the next PR that re-opens the same window breaks
the golden instead of shipping.

## Slice

A slice is the unit of modeling: one behavior plus the state it owns
plus the property at risk. Everything the tool checks is checked
slice by slice; nothing is ever modeled whole except a system small
enough to be one slice.

Why this notion, over the alternatives:

- *Whole-system spec* doesn't survive contact with the checkers:
  state spaces multiply across behaviors, and one unreadable model
  helps nobody. Slices keep each check small enough to exhaust.
- *Per-function spec* is too fine: temporal bugs live *between*
  functions (the check in one, the act in another), so function
  boundaries cut exactly where the bug sits.
- *Per-module spec* follows code layout, but risk doesn't: one
  module can hold three unrelated state clusters, and one race can
  span two modules. Slices follow the risk shape — the state
  cluster and its writers — wherever the files put them.

How slices are used in each scenario:

- *Greenfield.* The agent cuts the requirements before modeling
  (one feature = one coherent behavior plus the data it owns),
  shows the cut with one line of rationale per slice, and records
  the approved cut as `## Feature <name>` headings. Each slice runs
  the full loop on its own files; composition across slices comes
  after every slice is done. NFRs never slice — they constrain
  every slice.
- *Bug fix.* The slice is cut around the bug's state: touched
  symbols resolve to proposals, the proposal names its state and
  writers, and that cluster is modeled, checked, and fixed. The
  fix is confirmed when the slice's check flips to clean
  (*restores*), and the restored property is pinned as a golden so
  the bug can't come back unnoticed.
- *Feature development.* The new behavior becomes a new slice with
  its own requirements and models, while the slices it touches get
  re-checked: their goldens must still hold (*breaks* = the feature
  regressed existing behavior). The review then shows both what the
  feature adds and what it didn't disturb.

Shape constraints (checked by `design_slice_status`): every functional
requirement lands in exactly one slice; a slice with fewer than 2
requirements is flagged thin; a partial slice state blocks `refine_done`.
More than 6 functional requirements in one spec advises slicing.

Example: a job queue splits into `queue` (R1–R3: enqueue/dequeue/ack),
`delayed` (R4–R5: due-time firing), and `quotas` (R6–R8: admission
counting) — three behaviors, three owned state clusters, NFRs shared.
A quota bug later reuses the `quotas` slice; a new DLQ-replay feature
adds a fourth slice and re-checks the three it touches.

## Candidate slice and ranking (from code)

Where greenfield slices come from requirements, from-code slices come
from the code itself: a candidate is a cluster of shared state plus the
functions that read/write it and the property at risk. Signals include
race candidates (with locksets and thread-switch windows), static bug
patterns (e.g. check-then-act, wait without re-check), and docstring
claims treated as hints to test.

Ranking is `score = (E + B) × H × P`: **E**vidence from the signals
(with diminishing returns — ten races on one item are not ten times the
evidence), a small **B**onus for documented claims, git **H**istory
(churn and fix-like commits on the involved functions, capped so
history never buries quiet code), and a weak census **P**rior. The
agent chooses from the ranked list via `choose_slices`, recording why
anything above its lowest pick was skipped.

Example: a connection pool's `Resource` ranks for `_dirty` written by `acquire`
and tested by `_add_when_empty` with no lock between — a check-then-act
shape on one state item, two functions, one property (the limit).

Structural candidates (classes whose fields hold a shape: co-written
containers, parent links, documented invariants) rank on their own track
with the same formula times a fence factor, `(E+B)×H×P×F`: fenced shapes
(groups no one method writes whole, single writers, doc/shape claims with
no co-write group) score quarter and sink below the bar. Budgets are
separate (screen all, depth top 2); the bar applies within the track.

Two newer proposer patterns: *SQL shared write* (Python; raw-SQL reads and writes sharing state
across paths, losing updates unless guarded or atomic) and *arithmetic retry* (Java; retries or
back-offs between components that can repeat forever; the fix is capped back-off with
jitter and deterministic tie-breaking).

The pattern tracks by language, in counts: Python 19 kinds, Java 9 (8 Java-only kinds plus the lock-order cycle
read from the Java facts), Go 5 (double close, send on a closed channel, `WaitGroup.Add` after `go`, a
re-entrant `sync.Once`, and the reentrant-protocol kind), and Node.js 4 dispatcher kinds (a listener removed
unevenly across one event's handlers, sibling callbacks sharing one teardown callee, a destroy followed by a
redrive, and the same reentrant-protocol kind). The init track runs on Python, Java, Node
and Go; in Go it binds an interface-named constructor from the return site that produces it and takes only the
constructor's own writes, so a goroutine the constructor starts does not count as initialising the fields that
goroutine writes later.

## Requirement and tags

A requirement is one numbered sentence (`R1. …`), the only home of its
text. Two tags join everything to it: `@req R1 R3` on a spec element
says which requirements that element carries; `@code pkg.mod.func` on a
spec element says which code it models. Every fact has one home, joined
by tags.

Example: `\* @req R2 R3` above TLA+ `AcquireTake` says the action
carries both requirements; `-- @code code.pool.resource.Resource.acquire`
above an Alloy predicate says it models that function.

A third tag, `@assume`, states behaviour a spec action assumes of a named
callee, anchored to the callee's source line: the lint refuses an anchor that
does not resolve to exactly the named callee, an in-tree callee is checked
against its modelled behaviour within stated bounds (a callee not in the tree
stays person-declared and is reported unchecked), and a change review flags a
touched assumed callee without refusing the review.

## Grounding, twice

Two different checks share the word. *Feature grounding* (`check_grounding`) ties a feature's specs to the checked system it joins: every `@grounded`
target names a published interface operation or an accepted golden property,
the feature instances its interfaces instead of re-stating them, and named
golden properties re-check with the feature composed. *Intent grounding*
(`gate_change`) ties a change's intent record to its diff: each item
matches affected slices and fired bundles, and an "accepted-ungrounded" item
counts only with the person's recorded yes.

## Drift check

After implementation, the drift check (S3) compares the code against specs-R
per action: guards at the effect point, writes, and atomicity, plus binding
(`@code`/`@at` resolve) and unbound code. Alloy paragraphs resolve their
`@code` and surface unbound elements the same way — but whether the code's
structure still satisfies the Alloy facts is not checked. Drift candidates
go to the person in the resolution loop (S4); nothing drifts silently.

## Falsifiable vs unrefuted

A requirement is *falsifiable* when some property carrying it was shown
able to fail — the checker broke it on a mutant or a variant, proving
the property can actually catch something. A property nothing has
broken is *unrefuted*: it holds, but nothing demonstrates it can fail,
so it ships no finding. `refine_done` requires every requirement on a
falsifiable property.

Example: `WaiterResolves` (every waiter leaves the queue) is
falsifiable because removing fairness yields a counterexample;
`TypeOK` merely holding is unrefuted until a type-breaking mutant is
shown to violate it.

## Witness, counterexample, control

A *witness* is a run showing the model can do something interesting (it
must be satisfiable, or the model is vacuous). A *counterexample* is a
trace or snapshot breaking a property — the exact interleaving or state.
A *control* is the same behavior with the boring schedule declared up front (an `@control` model config):
it must hold, or the model is wrong rather than the code.

Example: the pool's witness shows two check-then-act steps reaching
`#dirty = 2 > limit 1`; the control (acquire atomic through the add)
is clean, so the interleaving — not the model — is the finding.

## Finding vs bug

A *model-level finding* is a hypothesis: the checker broke something.
It becomes a *bug* only when statically confirmed: each step of the
counterexample is checked against the real code's source (can the threads
run at once, which locks they hold, where a thread can be switched out, what
each step writes). deixon never runs your code to reach a verdict; the one
fresh-run exception is `model_derived_tests`, which runs code through an agent-written
adapter, as guidance. The test outline it writes is marked NOT EXECUTED, and
running it is your call. A one-thread failure is
a *deterministic defect*, a narrower verdict. Recorded via `report_finding`,
never by hand-waving.

Example: a lost wake-up stays model-level until confirmation shows, in the
real code, that the waiter can miss the notify — then it is a bug.

Confirmation also reads branch conditions along each step's path
(Python and Java; Node and Go hold at locks, switches, and writes). A
step sitting on an `if` test over one field is refuted when the test
fails in the step's start state; a step deeper inside such a test is
marked uncertain when the test fails throughout its trace window (the
window check, on by default since Nov 20). Call-bearing tests are
doubted only on proven failure, multi-field and non-literal tests
resolve through the names the code actually reads, callee guards and
loop entries demote rather than refute, and initial-state steps
contradicting the constructors are demoted.

Selected branch conditions can also be asked as properties (tested; no real-world use reported yet):
`survey.branch_properties` turns the guards it can decide into an Alloy model — a witness
`run` per guard and `check`s for cover, disjointness, implication between guards, and
reachability — and reports each verdict over the modelled guards only. Guards the
abstraction abstains on (a call in the test, a disjunction, an unmapped read) are listed
as not modelled; there is no whole-function cover claim and no region listing, and an
unreachable guard is reported with the facts that contradict its witness.

A structural counterexample becomes a *structural defect* only when
`confirm_alloy_instance` maps every atom through `-- @code` tags and
checks each trace step against the code, statically; filed defects list
with the bugs, labelled. Alloy operation bodies come from skeletons:
decidable method shapes extract mechanically (verified against the
method, else a hand stub — measured ~3% of methods on real trees), the
rest are hand-written.

Two reachability gates ask whether a confirmed trace can run at all
(uncertain-only): a setup read its branch skipped, and an
implicated private function with no production caller. Consequence
diagnostics report what follows — whether a dropped racing value
escapes, what its creation calls, whether the store memoizes — with
harm flags for split-brain locks, overwrite wipes, and the trace's
harm witness. They inform the verdict; they decide nothing.

TLC is the default checker; Apalache is the symbolic second backend.
When TLC times out on a spec carrying Snowcat `@type` annotations, the
check escalates automatically: an Apalache violation is adopted with
its trace (and faces the same confirmation bar before any bug status),
while anything else keeps the timeout with a note — a bounded hold
never flows downstream dressed as exhaustive. A clean Apalache verdict
says how the hold was established: `inductive` when the inductive check
passes (Init, then one Next step from the invariants' conjunction), else
`bounded hold` to the stated length. `module_check` takes
`backend` (`tlc`, `apalache`, or omitted for auto) with `apalache_length`
and `apalache_timeout` budgets. Ask for Apalache directly on data-heavy
slices TLC cannot reach; annotate first (types inside the declaration
blocks — above the keyword is silently ignored), and it needs z3.

The tool presents; the developer decides. deixon identifies potential
issues with state-space exploration and hands each statically confirmed
finding to the developer with a test outline (schedule, setup, assertions
from the trace), marked NOT EXECUTED. Whether to investigate further —
or to run the outline — is the developer's call: executing a test for a
complex deployment is beyond this tool's scope.

## Where deixon stands

The checker-judged loop is not new: neighbours such as LLM4TLA+/nl2spec,
CoqPilot/AutoVerus/vericoding, Specula, Imandra and EGM already pair models
or proofs with code. Where deixon differs is the discipline around the loop:
static confirmation of every counterexample against the real source before it
is called a bug (above), deterministic refusal gates (the vacuity lints, the
workflow gates, the six-gate [security admission](security-admission.md) before
any CWE category is named), and counts that carry their denominators, with
the supporting run records kept privately and each grade stated in the
[claim registry](../claims.md).

## Golden and change review

A *golden* is a property the person accepted (through review or
carry-over), pinned in the golden store — not a property deixon verified on
its own — so a later change breaking it is a regression by definition.
`review_diff` (or the commit hook) diffs
specs in plain words, re-checks both sides, and reports *restores*
(broken before, holds now — the fix, confirmed) and *breaks* (held
before, fails now — the regression, reported), plus drift and unmodelled
change. Properties reach the golden only through review (you accept
each claim) and carry-over (each `@req` property holds and is
falsifiable in specs-I); waivers need your yes, drops need it again. A
property you approved that newly confirms a defect refuses the review,
quoting the claim and the counterexample: the hook stays advisory, and the
review is where an approved property answers for a change.

Example: a golden property guards a list that must only change under its
lock; a change removing `synchronized` flips it to `BLOCKING — held before this
change and fails now`.

Beside the property verdicts, a paired TLA+ spec whose base and head checks
are both modelled can get a behaviour comparison (`equivalence`): whether
every head trace stays within the base trace set within the stated bounds —
never as unqualified equivalence — with a diverging trace confirmed against
both versions' code reported as introduced and an unconfirmed one as
model-level only (tested; no real-world use reported yet; see
[change-at-a-distance-scenarios.md](change-at-a-distance-scenarios.md)).

## Scenario and acceptance

A *scenario* is one requirement-carrying behavior in plain
given/when/then, generated from the checked model — never handwritten,
so it can't promise what the spec doesn't do. Accepting scenarios is
recorded by digest; a later model edit that changes behavior fails the
gate until scenarios are re-accepted. The English contract and the
formal model can't drift apart unnoticed.

Example: `S1 AcquireCreate (R1, R3): Given conns = {} … When
AcquireCreate("t1") Then conns = {1}` — the shortest behavior ending
in that action, tagged with its requirements.

Two readable layers, different guarantees. `scenarios.feature` is
generated from the checked model, so its Given/When/Then can promise
only what that model does — accept or dispute it and the model
answers. The `tutorial_spec` walkthrough is agent-narrated
explanation on top: why the slice was chosen, how variables and
steps map to code, and anything it cannot resolve is marked, never
guessed. Read the scenarios as the contract; treat the walkthrough
as a guided tour, not a second contract.

## Fresh readers and origins

The agent that held the conversation wrote both the requirements document and the spec built from it. An assumption it
holds but never wrote down reaches both, and no checker can see it. A *fresh reader* is a new agent that never saw the
conversation and reads only the document. The idea is the Goldfish of Google's
[Elephant-Goldfish Model](https://github.com/google/elephant-goldfish-model), after Dave Rensin's essay
[*Elephants, Goldfish and the New Golden Age of Software Engineering*](https://research.google/pubs/elephants-goldfish-and-the-new-golden-age-of-software-engineering/).
EGM judges with readers. deixon keeps a checker as the referee: two fresh readers each write the requirements as
Alloy facts, and Alloy compares their readings with the drafting agent's model, one requirement at a time. A third
reader restates each requirement; that one is advisory. Fresh readers are opt-in, and the person is asked once.

Every open question carries its *origin*: `checker`, `fresh reader, judged by Alloy`, `fresh reader (advisory)`,
`requirements ledger` (a requirement that left the document since a check last read it), `drift check (S3)`, or
`agent`. A checker's verdict and a reader's note are different evidence, and the label keeps them apart.

Example: for "R2. The approver of an expense is not its owner", the drafting agent's model said the approvers and the
owner differ as sets. Both fresh readers said the owner is never among the approvers. Alloy found the situation that
separates them, an owner who is one of three approvers, and it became the question "Is that allowed?".

A reading is only as fresh as the agent that wrote it. When the drafting agent starts the readers, deixon cannot
prove they never saw the conversation, so it labels their readings "recorded, not proven fresh". When the person sets
a judge command, deixon starts each reader itself, in an empty folder with nothing but its instructions, and only
those readings count. A chosen API backend runs them the same way, one call each. On the example above, two
`claude -p` readers found the same R2 difference in about 22 seconds.

## Judge and hand-back

Some judgements are narrow enough to fix fully: one slice, one finding, one question in, one JSON
answer out. A *judge call* carries a fixed prompt, an output schema, and that small input; whichever
backend answers, the engine records the call hash-keyed with its provenance, so a run replays
exactly. *Hand-back* is the backend that returns the brief to the person's agent, as today: always
available, the default, needing no key. Two wider backends exist: *command* runs the person's agent
CLI in an empty folder on their subscription; *api* calls the named provider with the person's key,
billed per token within a per-call cap. The person is asked once whether they may answer, and a judge
output stays a proposal — it never confirms, refutes, or drops.

Keeping the agent the default is deliberate. It needs no key and no billing relationship beyond the one
the person already has; their code goes nowhere new, which keeps air-gapped trees working unchanged; and
the open-ended work gets better free every time agents improve. Direct backends exist for what they do
best — enforced-independence readers, cheap repeatable narrow calls, headless runs — and every one of them
is the person's explicit choice, recorded with its provenance.

## Gates the agent cannot open alone

The done-gates hold until something other than the drafting agent agrees: a checker's verdict, or the person's answer.
An audit tried each gate with only what the agent can write, and found places where that alone was enough. Each
is now closed or labelled:
- **A requirement removed** from the document needs the person's "Yes, remove it".
- **An answers file** gives NFR answers only if it is unchanged since the run began. Scenarios accepted through
  it are listed in the done report, for the person to check.
- **A guard** on a step is questioned whether or not the step carries `@req`, when it writes what a tagged property
  reads.
- **Fresh readings** count only from readers deixon ran, once a judge command is set or the API is chosen.

The code mode had the same audit, on every line of the first-look report and on the guards. It found eight
routes, and each is now closed:
- **The answers file** counts only if the run began with it, frozen by `begin_run`.
  The report lists every answer it gave.
- **A confirmed bug** leaves the report only with the person's yes. Until then it stays, marked "withdrawal
  proposed", and every withdrawal is listed.
- **A control marker** explains a failure only when a real check sits beside it. A spec's only check marked
  `@control` stays a finding.
- **An owed slice** stays owed until a check gives a real verdict: a violation, or a property shown able to fail.
  A spec the lint refused, or one whose properties cannot fail, keeps it owed.
- **A scan setting** that reads less than the default (a smaller screen, fewer depth slices) counts only with the
  person's yes.
- **A guard property** the person accepted is dropped only with their yes, and every drop is logged.
- **An intent item** marked "accepted" passes the change gate (`gate_change`) only with the person's recorded yes,
  which `accept_intent_item` asks for.
- **An untagged action** never reaches the checker: every action but a terminally named one
  (`Done` and completion PCs) must carry the `@code` function it models, so the review can
  attribute it and confirmation can locate it.

When the person cannot be asked, because the client shows no forms, the stricter state holds and the question waits.

One gap no code can close remains: a person who confirms a wrong claim. deixon quotes the claim in the question,
so the person reads what they confirm.

## Estimate

An *estimate* is a long call's opening bid: seconds predicted from tree
size (files, and functions once known), then a refined ETA as each stage
lands. Percent tracks the plan (predicted seconds done over predicted
total, monotonic); the ETA tracks reality (remaining prediction rescaled
by measured rate, clamped against tiny samples). A heartbeat keeps slow
opaque waits — a JVM, a checker, a git walk — visibly alive.

Example: slice proposals over a 120-file tree open at ~7 s; when the
history stage runs long, the ETA stretches instead of the percent
stalling unexplained — the run is slow, not stuck.

## Deployment model and evidence

The *deployment model* records what the code runs as: threads or event
loops, runtimes, replicas, options set to non-default values. Checks
run under it, so a verdict always names its conditions. Evidence is
static: deixon reads the code and never runs it to reach a verdict, so every verdict is at
most "statically confirmed". The deployment model is set by the person,
never assumed by the agent.

Example: the pool's library model (single process, hundreds of threads
on one pool) is why its TLA+ check uses two threads and strong
fairness; every verdict stays "statically confirmed", because deixon
never runs the code to reach a verdict.
