# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> Security admission

*Level L2 · Audience: anyone weighing a security category claim deixon reports · Time: 10 min · Prereqs: none · Next: [what-deixon-stores.md](what-deixon-stores.md)*

The security admission (0.7.0) is the part of deixon that decides whether a slice's temporal
defect may be reported with a **CWE category** at all. It is six gates, each binary, and one
rule: **6/6 or temporal-only**. A slice that passes all six yields one exact sentence with six
limits beside it; a slice that passes fewer is reported `temporal-only` and no CWE is
attributed.

The registered public claim is the `C-SEC-1` row of [claims.md](../claims.md) (efficacy,
Demonstrated (thin)). This page explains the mechanism behind that row, and says nothing
beyond it.

## What a security slice is

A *security slice* is a [temporal slice](key-concepts.md#slice) plus three things the temporal
slice alone never establishes:

- an **adversary** — a hostile actor drives the schedule (here, a remote SSH peer);
- a **security invariant** — the state the actor must not reach;
- a **consequence** at that actor's boundary.

The profile states those as *obligations*: facts about the pinned code that a person can check
one by one. Its *controls* are variants of the same model the property must distinguish. A
slice that meets them all is admitted for its category; one that meets some is reported
temporal-only.

0.7.0 carries one profile, **`peer-kex-race`**: an inbound peer message racing a deferred
completion listener, before the exchange it drives is assigned. It is a CWE-362 key-exchange
race to a null exchange (CWE-476), property `SafeRemoteKex`, over the two actions `StartKex`
and `ReceivePeerKexMessage`.

The four obligations G2 reads, and the abort fact G3 reads:

| obligation | what it asks |
|---|---|
| `peer-origin` | the message the slice races is the peer's: the manifest's pinned peer-message entry reaches the fault site over calls the extractor resolved to code inside the project's own tree (calls out of the project, into libraries, the JDK and the network framework, are not followed). That the transport calls that entry is the manifest's pin; the facts do not show it. |
| `async-transport` | the assignment runs later, on a completion callback: the writer of the racing field is a listener registered on a future, and nothing the publisher does at or after the registration is recorded as a wait. A publisher that makes any call after the registration on a tree that records no blocking facts is refused rather than passed, and a publisher that touches any state after the registration is refused on any tree, whether or not it records blocking facts: an undecidable fact is a refusal, not a pass. |
| `publish-before-assign` | the state the reader validates is published before the field exists: a write to that state is on a line before the listener registration, reached by a call the publisher itself makes before it, read by the path to the fault site before the use, and is not the field the fault line reads. The assignment to that field is the window itself, not a publication before it. |
| `null-sink` | the read at the fault line is unguarded: nothing between the sink's entry and the use tests the field for null, so the use is the null dereference |
| `abort-path` (G3) | the fault is not swallowed: the throwable leaves the message handler, an exception handler takes it, and that handler closes the session |

## The six gates

Each gate is binary, and a refusal names what is missing, so a 5/6 says which gate is open and
why.

| gate | what it reads |
|---|---|
| **G1** — frozen vulnerable input and external fix match | the manifest's 40-hex tree commit, the frozen snapshot's 64-hex digest and where the frozen bytes are, the external fix commit (40 hex) and a fix `match` of `exact` |
| **G2** — non-vacuous actual peer reachability | the four static peer-origin facts above, each answered from the tree's facts and recorded with its evidence. A record that passes while quoting no evidence is refused, and a fact the tree cannot decide is refused rather than passed |
| **G3** — confirmed null/unready fault and abort semantics | a confirmation at the manifest's exact `file:line` sink, with verdict `confirmed`; when the confirmation record carries an `id`, it is read from the tree's own confirmation log (a record with no `id` skips the log lookup); plus the answered abort path: the throwable leaves the handler and the session closes |
| **G4** — controls and patched fix hold, negative conditions distinguished | the main model and its controls, each with its expected polarity: `causal` (violated — the main model itself), `synchronised` (clean), `sync-transport` (clean), `patched` (clean — the upstream fix's readiness wait, which must close the model's window or the model is not modelling the defect), `temporal-only` (violated on `NoNullExchange`, with a local caller instead of a remote peer), `non-vacuous` (violated — answered from the main run, not a variant: the violating trace passes through both actors' actions). Only four of the controls — `synchronised`, `sync-transport`, `patched`, `temporal-only` — are cfg variants of the model; `causal` and `non-vacuous` are answered from the main run. A variant that overrides a constant no transition reads is refused (`TLA-PHANTOM-CAUSALITY`); the local-actor variant must not violate the security predicate `SafeRemoteKex` |
| **G5** — independent blind impact/CWE verdict | a reviewer's reading of the model, appended by an actor other than the implementer, before (lower `seq`) a verdict that names the same model digest, is marked blind, has verdict `real`, and accepts the profile's CWE |
| **G6** — exact wording and limits | the newest statement record is exactly the profile's sentence and exactly the profile's set of six limits (nothing missing, nothing added, nothing repeated), and **every** statement record was appended by the manifest's owner — not by the implementer, not by the run |

Both independence checks — G5's reviewer and G6's owner — are checks on an identity as the
manifest records it, not on a string: spelling differences are set aside, the manifest's own
actor table says who a role key names, and the role word the implementer is recorded under
names the implementer. That is what it establishes, and the limit of it: both parties are
named, and the two names are not one name. It does not establish that two different names are
two different people: deixon reads what a manifest says, never who wrote it, so one person
recorded under a second label passes, and the check is as good as the manifest's honesty about
its own labels, and no better. A manifest that names no implementer is refused by both, never
passed.

## What happens below 6/6

Every admission is evaluated over all six gates and returns:

- `verdict`: `security` only at 6/6; otherwise `temporal-only`;
- the six gates with their reasons, and the ids of the ones that failed;
- `claim`: **`null`** unless 6/6 — no claim prints at all;
- a `statement` saying which gates failed: a temporal-only slice's temporal defect stands on
  its own evidence, and no CWE is attributed.

The `next_step` for a temporal-only admission says the same thing as a rule: report the
temporal defect, the confirmation id and the failing gates; do not name a CWE, a severity or
an exploit. So there is no partial category claim: five gates and a category is never printed.

## What a 6/6 admission yields: the claim is a pair

A 6/6 admission hands out one value, `ClaimWithLimits`: the sentence **and** the six limits
together. There is no way to hold the sentence alone and print it — `str()` renders the
sentence and every limit, and the tool's `claim` field renders the same pair. The sentence is
composed from the profile at admission time, never read from a record, so the wording cannot
drift from the profile's.

The exact sentence template, with the tree, its commit, the CWE chain and the fault site
filled in:

```text
On this pinned {tree} tree ({sha}), this temporal pipeline, extended with explicit remote-peer and readiness semantics, found a {cwe} key-exchange race to a null exchange ({resultant}), confirmed statically at {sink}.
```

(`{tree}` is the repository name, `{sha}` the 40-hex tree commit, `{cwe}` `CWE-362`,
`{resultant}` `CWE-476`, `{sink}` the `file:line` fault site.)

The six limits, verbatim from the profile — any public restatement must carry them beside the
sentence:

1. not a general CWE-362 detector: one tree, one slice, one property
2. not a claim either way about authentication bypass, or about exposure of a secret or key: the admission neither asserts nor excludes either, and no admission gate tests for them
3. not a verification of the SSH protocol's security; key-exchange scheduling is not cryptographic proof
4. no CVE identifier is claimed or checked either way: this pipeline links the defect to no CVE identifier and does not look one up, so it neither asserts nor denies that a CVE exists now or is issued later for the same defect
5. no severity or CVSS is implied, and no exploit was run
6. no coverage claim: the tree's other modules were not examined for this category

`str()` on the claim prints the sentence followed by `Not a general claim: ` and the six
limits joined by `; `.

## How the statement gets recorded

A slice's security evidence lives in one append-only manifest per slice,
`.deixon/security/<slice>.json` beside the spec it witnesses (state folders are described in
[what-deixon-stores.md](what-deixon-stores.md)). Records are appended with a strictly
increasing `seq`. The manifest carries the pins — `tree`, `fix`, `sink`, `actors`, `profile`,
`owner` — which only the owner may move; anyone may append evidence.

The statement is **hand-written by the manifest's owner**. No tool in deixon appends one:
`security.admission.run` appends evidence only — obligations, controls, the confirmation —
and G6's refusal for a missing statement says so rather than implying the run should have
written it. The reviewer's reading and verdict are hand-written records too, for the same
reason: nothing in deixon appends a reviewer's reading or verdict.

G6 checks the wording and the limits of the newest statement, and checks who appended it on
every statement record the manifest holds: the actor is resolved through the manifest's actor
table, and only the manifest's owner passes. A sentence the run appended in the owner's place
is refused — a sentence a run wrote to itself is not evidence that somebody else may make the
claim. So a slice whose facts, controls, confirmation and review are all green sits at 5/6
until its owner writes the statement, and G6 names the missing record.

## "no CVE identifier is claimed or checked either way"

This limit has one reading: the pipeline links the defect to no CVE identifier and does not look
one up. So it neither asserts nor denies that a CVE exists now or is issued later for the same
defect. It is not the statement "no CVE exists", and it is not a claim that a CVE exists.

## What the claim is not

The six limits are the shape of the evidence, not hedges added for caution. In plain words:
the claim is about one tree, one slice and one property — a general CWE-362 detector is not
what was tested; the admission neither asserts nor excludes authentication bypass or secret or
key exposure, and the gates test neither; key-exchange scheduling is not a verification of the SSH protocol's
security; no severity or CVSS is implied and no exploit was run; and the tree's other modules
were not examined for this category. A statement carrying the six limits plus a hedge of its
own is refused by G6, and so is one missing any of them.

## Where admission appears, and its evidence

On the Java path, `confirm_counterexample` adds an `admission` block beside the confirmation
when a security manifest names the spec's module: verdict, gates with reasons, passed count,
failed ids, the claim (sentence and limits) or `null`, the statement, the manifest path and
the next step. The admission is read before the confirmation is recorded, so a refused
admission leaves no confirmation behind; a manifest that cannot be read is refused, never
skipped.

The mechanism is tested in `tests/test_security_admission.py`, which is the public evidence
cited by the `C-SEC-1` row: the 6/6 fixture slice and the exact sentence with its six limits;
a control that stops distinguishing failing G4; the same manifest refused when the reviewer is
the implementer; no claim at all without the limits; the run writing no statement and the
slice staying at 5/6 until the owner's statement is there; a statement from another actor or
carrying an extra limit refused; a malformed owner refused at creation, validation and G6.

The gates are profile-shaped, not shipped as one CWE: the suite also constructs a **second**
profile — a peer token race (`CWE-367` → `CWE-908`), with its own actions, obligations,
controls, claim and limits — and proves `gates.admit` composes the verdict from the profile it
is handed rather than from `peer-kex-race`. It admits only at 6/6 with the second profile's own
sentence, and a reviewer who accepts the shipped `CWE-362` instead of `CWE-367` is refused on
G5 as `temporal-only`, which is the other-CWE negative admission the single-profile fixture
could not exercise. That second profile is a **test fixture, not a product profile**: 0.7.0
carries one profile, `peer-kex-race`, and the manifest contract admits exactly that name, so
registering another profile would change the public surface behind `C-SEC-1`; the fixture is
kept in the test and the manifest under it is written by hand for the same reason.
