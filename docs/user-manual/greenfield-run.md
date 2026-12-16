# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> Guide: building a system from scratch (greenfield)

*Level L2 · Audience: users building a new system · Time: 30–60 min · Prereqs: [getting-started.md](getting-started.md), [key-concepts.md](key-concepts.md) · Next: [m2-end-to-end-run.md](m2-end-to-end-run.md)*

**Goal:** take a prose description of a system that does not exist yet, slice it into
features, refine each feature's requirements into Alloy and TLA+ specs with the person's
approval at every step, collect the deployment assumptions that shape the specs, and compose
everything into one checked system spec. The person never reads Alloy or TLA+.

The example below is real: a two-feature queue (`enqueue`, `dequeue`) plus one system-wide
bound, run through the actual tools. Every verdict quoted was produced by them.

## 0. Slice the document into features

Write the prose as one numbered document, then propose the cut: one feature is one coherent
behavior plus the data it owns, and every functional requirement lands in exactly one slice.
When the person gives a line or two instead of a document, draft the numbered requirements
as guesses and confirm them in small batches — never demand the document first.
NFR requirements stay system-wide. Show the cut with one line of rationale per slice and get
approval (`ask_user`, the cut as the proposed answer), then record it as `## Feature`
headings:

```markdown
## Feature enqueue

R1. Producers enqueue items.
R2. The queue holds every enqueued item.

## Feature dequeue

R3. Consumers dequeue the oldest item.
R4. A dequeued item is not held.

NFR-1. The queue holds at most 3 items.
```

**Starting from an EGM design.** If the folder holds design docs from Google's
[Elephant-Goldfish Model](https://github.com/google/elephant-goldfish-model) and the person said yes to using them,
`read_egm_source` labels each section *what*, *how* or *unsure*. Only the *what* sections are numbered; the *how*
stays in the EGM doc, and each *unsure* heading is asked.

**Starting from a Lean package.** If the folder is a Lean package and the person chose Lean as the requirements
input (`set_integration(name="lean", enabled=true)`), call `read_lean_source(root, path=None)`: read grade and trust
first, number the public theorem/lemma candidates it returns (never axioms or definitions), use context rows as
vocabulary or `C` context, and ask the person about any missing or ambiguous sentence. Put `Source: Lean <root>`
above the requirements and a trailing `@lean <anchor>` on each numbered line; never edit the Lean files. A weak text
read proposes only; elaborated facts are read only from a person-exported file (see
[lean-audit.md](lean-audit.md)).

**Starting from a review thread.** A discussion thread — several voices, a long proposal pasted inside it — is
evidence, not a requirements document. Ask the person first, record it with
`set_integration(name="thread", enabled=true)`, then read it with
`read_thread_source(root, path, proposal=...)`: one row per message, quoting its own text verbatim and counting it
(the id, author, byte range, first own line, its slice ids, `repeats` and `later_same_words`), never a paraphrase
the tool wrote. `proposal=` names the message carrying the proposal; that message's range is the only one sliced.
A proposal big enough that its slice index would not fit the answer reports the index capped to its first entries
with `slices_count` and `slices_omitted` beside it, and the region is still read by byte range (`slice={"start": n,
"end": m}`), so one long paste cannot refuse the whole read.
Cite `Source: thread <file>#<message-id> <slice-id>` above each requirement and copy nothing back into the thread,
and cite a synthetic id with `(positional)` beside it. A rejected alternative is the sentence the row's
`rejected` list quotes, never the tool's summary of it.

A functional requirement under no heading is a slicing gap: re-slice, never model it twice
or drop it. Each feature then runs the usual refine loop (skill: refine-requirements, steps
1–8) on its own files: its slice plus the system-wide NFRs.

## 1. Collect the spec-shaping assumptions (NFR pass)

Call `nfr_questions`. With no code to read from, it creates an all-unknown greenfield
proposal and lists every owed assumption with what it shapes in the specs (17 dimensions on
a fresh system: the 13 deployment facts plus `critical_flows`, `step_bounds`, `placement`
and `recovery`).

Work defaults-first: for each owed dimension, state your guess, its basis (a doc quote, or
a stated convention such as "none" for infra the doc never mentions) and its impact, then
ask through `ask_deployment_question` and record the person's answer or correction. Ask in
whatever units the person thinks in, but record only values that shape specs: raw users,
req/s, nines and milliseconds are never stored. Name the stack as R0 ("The system is built
in Python": the switch and memory-model rules follow it). A dimension the person will not
settle is answered `deferred: <reason>`: recorded, visible, and it passes the done-gate. Answers given ahead of the run in an
answers file count only if the file is unchanged since `begin_run`: an answers file written or edited mid-run answers
nothing here.

The answers feed the `nfr:` encodings. With `step_bounds` of
`enqueue: 4 steps, then fail; dequeue: 4 steps, then retry`, the deadline pattern renders as:

```
\* nfr:deadlines (enqueue: 4 steps, then fail).
\* A step counter: set enqueue_due when the request starts, tick it down per step, fire the
\* timeout action at zero. Bound counts model steps, not wall clock.
Timeout_enqueue == \* TODO(agent): fail the enqueue request and release its resources
    /\ enqueue_due = 0
    /\ enqueue_due' = 0  \* TODO(agent): replace with the fail effect
```

Bound counts model steps, never wall clock. Segments the tools cannot parse go back to the
person. Confirm the model when nothing is owed.

## 2. Refine each feature, then pin it

**Outside inputs.** In each feature's TLA+ spec, the agent tags every step that depends on an
outcome from outside the system, such as a database connection, a payment, or a lookup:

```
\* @req R1 R3
\* @input dbconnect: opening a new database connection
AcquireCreate(t) == ...
```

`analyse_behaviour` (with `root`) then asks the person: "If opening a new database connection is
unavailable or fails, what should happen?" The choices are Stop and tell the caller, Wait until it
is back, or Go ahead anyway. For Stop or Wait, the spec needs a step tagged `@unknown dbconnect` that
fires, and its acceptance scenario shows the person what was modelled. Until the answer is modelled,
`refine_done` is not done. Inputs the person enters, and the system's own clock, are not tagged.

Every other step with a requirement says, on its own, why it needs nothing from outside:

```
\* @req R2 R3
\* @local: a thread takes a connection the pool already holds
AcquireTake(t, c) == ...
```

Each step's why is its own (the lint refuses the same why twice). A spec with no outside inputs also
says so on `Next`: `\* @inputs none: every step works on state the pool holds itself`. Until every
step with a requirement carries `@input`, `@unknown` or `@local`, and the spec has either a tag or the
`none` line, `refine_done` gives the reason `inputs-undeclared`, naming each step still to look at.
`refine_done` reports each step's why under `inputs`, as `local`.

Either way, the person confirms the claim. The agent asks, by `inputs-confirm`, "The spec says nothing
here comes from outside, like a database, lookup or payment: "every step works on state the pool holds
itself". Right?", or, for a tagged spec, whether anything else comes from outside besides the inputs it
names. `refine_done` holds until the person confirms. Any other answer goes back to the agent to tag, and a
changed claim is asked again. `refine_done` reports the claim and the answer under `inputs`. Each `@local`
step is confirmed on its own too: the person is asked, step by step, whether the step's quoted why holds
("Approve says it uses nothing outside: ... Right?"), and `done` holds until every step is confirmed.

Each feature's model must pass `done_check` on its own files. In the example both features
came back clean:

```
enqueue [] (True, [])
dequeue [] (True, [])
```

(On the way there the tools caught two honest mistakes in the draft models: a tautological
fact that excluded nothing, and an integer literal outside Alloy's bitwidth.) Pin each done
feature with `pin_feature`: the pair becomes its regression golden.

**Fresh readers (optional).** If the person chose them, two new agents that never saw the conversation each write
the feature's requirements as Alloy facts. `compare_readings` has Alloy compare them with the agent's model, and a
third reader restates each requirement (`record_reading`). A requirement read two ways becomes a `reading-differs`
question, and `done_check` waits for the current document to be read. The idea is EGM's Goldfish; the referee is
Alloy. With a judge command set (`DEIXON_JUDGE_COMMAND`, for example `claude -p`; `DEIXON_READER_COMMAND`
still works for readers) or the API chosen, `run_fresh_readers` has deixon start the readers itself, in empty
folders, and only those readings count; otherwise the done report labels the readings "recorded, not proven
fresh". The queue example above predates this step and did not use it.

## 2b. What the requirements checks ask you about

The checkers produce facts; you answer the questions. The kinds you will meet, in the person's terms:

| the finding | what it means | what you are asked |
|---|---|---|
| `contradiction` | no situation satisfies the requirements named | which requirement gives way |
| `never-applies` | a rule's trigger cannot happen under the other requirements, so the rule checks nothing | what would make the trigger possible, or whether the rule goes |
| `gap` | a rule's trigger, and nothing else in the requirements, causes it | when it does happen |
| `allowed` | the requirements permit a situation they neither require nor forbid | is this allowed? (with an example) |
| `consequence` | an expected implication is missing from the requirements | is it intended? |
| `vacuous` / `uncovered` | a requirement excludes nothing as written / nothing carries it | fix the model, not the text |
| `unknown-input` on a timed document | the document names times and no step tags a clock or timer | what measures these times, and who must meet them? |
| `inputs-confirm` on an actor claim | steps are tagged `@actor` (an outside party starts them, and nothing of the outcome comes from outside) | "An outside party starts these steps: … Right?" |

Three behaviours worth knowing, because they decide what you are *not* asked:

- **A rule that can never apply is classified before it is asked.** The engine reads the unsat core of the failed
  trigger: when the core names requirements other than the rule's own, the finding is reported as a contradiction
  between those requirements instead of a dead rule; otherwise it stays `never-applies`. At most 10 extra core
  runs are spent per pass, and a trigger left over the cap keeps `never-applies` rather than being guessed at.
- **Timing words raise one question per document, not one per sentence.** "within 3 days", "for 2 hours",
  "promptly", "instantly" and "immediately" name no clock, so nothing downstream depends on one; the question stops
  once a step tags a clock or timer input, whose unavailability then draws its own `unknown-input` question. A bare
  `within` counts only with a duration: "the agent operates within the building" asks nothing. A bare `after` is
  event sequencing, never timing. The `for <n> <unit>` form reads hours and days only, so "for 30 minutes" or "for
  2 weeks" stays silent; the duration forms beside `within` cover seconds through years.
- **An actor step draws no input question.** A step an outside party only starts is tagged `@actor <who>` instead
  of `@input`; every actor step shares one confirmation, and a "No, the system starts some" answer sends the agent
  back to tag those steps.

On the TLA+ side the same pass is cheaper and more complete: all non-type invariants are explored in one run (plus
one re-run per violation), and the guard questions (`unstated-guard`) are asked even when an interaction, a
never-served request or a deadlock was found first, instead of being deferred behind it.

## 3. Compose

Merge the edited per-feature requirements back under their `## Feature` headings (an id
edited in two features, or one the composed doc never defined, refuses: re-slice). Author
the merged model reusing the per-feature paragraphs and run the analysis on the merged pair.
Requirements two feature models carry are the composition hotspots — in the example,
`{'NFR-1': ['dequeue', 'enqueue']}`: the shared bound, confirmed deliberately. Resolve
cross-feature findings with the person like any other.

## 4. Regress

`check_pins` before starting each new feature and after any composition edit:

```
{'ok': True, 'checked': ['dequeue', 'enqueue'], 'broken': [], 'moved': []}
```

A breakage names the offending feature: fix forward in the new work, and re-pin only to
bless intended new bytes, never to silence a breakage.

## 5. Implement against the scenarios

The specs are guardrails; now build the system inside them. The person already approved
`scenarios.feature` — the given/when/then contract in their words — so implement that,
in the project's stack (R0), with the specs beside it.

1. Write the code, then write the adapter: a small module mapping each spec action to
   the code call that performs it.
2. Run `model_derived_tests` on the composed pair through the adapter. It runs every
   transition (positive), every forbidden step in reachable states (negative), plus the
   acceptance scenarios. All three must pass.
3. On a failure, fix the code first. When the code cannot satisfy a scenario, the
   requirement changes — with the person, remodelled and re-approved like any other
   edit. Never quietly edit a scenario to match broken code.
4. For concurrent code, the tests cover behavior but not interleavings: `model-slice`
   the shared-state interactions and confirm them, as a bug-fix run would.

**Handing over to EGM (optional).** If the person chose EGM downstream, `export_for_egm` writes
`deixon-constraints.md` into EGM's artifact directory. It lists requirement ids, what carries each and its
scenarios, without copying a sentence, so `/egm-review` can check a design against them.

The specs, the adapter, and the scenarios stay as the regression set: the pins already
golden the specs, and `model_derived_tests` re-runs the conformance on every later
change.

## Done

The system is done when the merged pair passes `done_check` and `refine_done` — no open
question, no contradiction, no owed NFR assumption, no undeclared or unmodelled outside input, no owed fresh reading (when chosen), no requirement removed without the person's yes, every requirement carried by a property
shown able to fail, every scenario accepted, every pin green — and the implementation
passes `model_derived_tests` with its slices confirmed.

## A feature in an existing system

In a folder with code, `begin_run` offers "New feature", which runs this guide
per feature. The feature's files live under `.deixon/features/<name>/`, apart from
code mode's slice specs. Its document has a `## Context` section numbering the existing
behaviour the feature relies on (`C1`, `C2`, …), each confirmed with the person like any
requirement; the models carry them as facts, so a new rule contradicting stated behaviour
fails as a contradiction. `refine_done` and `done_check` list every context requirement as
assumed — stated by the person, not checked against the code. Where a published
module interface or an accepted golden property covers relied-on behaviour, mark
it `@grounded <interface>:<operation>` or `@grounded golden:<property>` on the
requirement and run `check_grounding`: it refuses unknown targets, refuses a
spec that re-states an interface instead of instancing it, re-checks named
goldens with the feature composed, automatically verifies unlisted goldens
too, and discloses partial coverage per target.
