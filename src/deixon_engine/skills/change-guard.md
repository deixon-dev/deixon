# Skill: guarding a change with the golden store

Use this when a repository keeps a golden store (a JSON file the person names, often
`golden.json`) and someone asks you to guard, gate or check a change against it, or to
add or retire a guarding property. A MUST here is a must-do. Where a rule can be checked,
the tools refuse a breach; the rules marked **no check** bind you all the same
(GOVERNANCE.md Rule 1).

There is no hosted CI and no merge gate. A repository may run the guard advisory-only after
each commit, through the local post-commit hook (`python3 -m deixon_engine.guard.hook`).
It writes its reports to `.git/deixon-guard/latest.txt` and never blocks. A default
install also reviews the commit in the same report, advisory and time-boxed;
`--no-review` opts out, `DEIXON_REVIEW=0` skips once. One run carries a wall-clock budget
(`--budget`, 1800 s by default) that covers the wait behind another run's lock as well, and its
report says which phase a stopped run was cut in and what had finished. The queue is inside the
budget because time queued is time spent, and that has a price: a cold run of a large repository is
about 1140 s, so at the shipped 1800 s the third of three queued cold runs waits behind about 2280 s
of the two ahead and is stopped still waiting, with no verdict, where before it got a late one; the
second gets about 660 s of work and is cut short too. A queue-stopped run writes
`<sha12>.queued.txt`, not the commit's `<sha12>.txt`, and leaves `latest.txt` where it was: a report
that read nothing of the commit stays out of the commit's own report. Otherwise nothing runs the guard
unless you or the person run it, so say which applies when you report.

## The tools

- `golden_review(repo, pkg, store, properties, alloy_properties, decision)` shows candidate
  properties. TLA ones are `"Spec.tla:Spec.cfg"` and Alloy ones `"Model.als:Check"`, both in
  `<pkg>/.deixon/`. Without `decision` it only presents; `accept` records a baseline.
- `golden_approve(repo, pkg, store, ref, ...)` snapshots the approved revision: every
  modelled slice, and every accepted property re-checked at `ref`.
- `golden_run(repo, pkg, store, base, head, gate)` guards `base..head` and returns the
  ranked `report`, `stats` and `exit`.
- `propose_contracts(repo, pkg, proposals)` lists the stated contract claims readable at
  `<repo>/<pkg>` and checks each authored candidate property against the checker. It is the
  proposal step only: it writes nothing.

Feature pins (`pin_feature`) are the other guard system, not golden
properties: per-feature Alloy regression checks that re-run the feature's
done-gate. A pin guards its feature's model against later edits; the golden
store guards curated properties across the system.

## Proposing a contract property from a stated claim

When a contract claim in the code -- a thread-safety docstring claim, a stated precondition, or
a stated contract such as `@GuardedBy` -- should guard the change:

- Read `.deixon/sim-log.jsonl` first and surface the live `golden intake`
  entries as `same-problem tuning memory: <ids>`, or say `none`. The log is a
  record, not an approval. The surfaced list holds the 10 most recent entries;
  `, and N more` says how many it omits. Lines with `"kind": "compaction"` are
  digests, not entries: skip them. When superseded lines pile up,
  `sim_compact` folds them into `sim-log.archive.jsonl` and leaves a digest,
  and the archive keeps every folded line. It holds the lock every SIM-log
  writer holds, so an append made meanwhile lands after it and nothing is lost.
  The archive travels with the log: commit both, or the read points refuse.

1. Author the candidate property in `<pkg>/.deixon/` with its claim in plain English in a comment
   directly above the definition, and name it in the cfg.
2. The candidate goes to `propose_contracts` (`spec`, `cfg`, `name`, its claim, and the quoted
   contract it came from). A candidate is **offerable** only when it held in a bounded checker
   run and a mutant showed it can fail. A falsified candidate is dropped: it is a finding about
   the proposal, not a bug, and you MUST NOT file it (**checked**: `propose_contracts` drops a
   falsified candidate from `offerable`). An unrefuted or claim-less candidate is not offered.
3. Offer an offerable survivor through `golden_review` exactly as in Adding a property below.
   Nothing joins the golden store at the proposal step: `propose_contracts` writes no store and
   no state record, and the person's accept in `golden_review` is still the only intake.

## Adding a property

1. Write the property spec or model in `<pkg>/.deixon/`, with its claim in plain
   English in a comment directly above the definition (`\*` in TLA+, `--` in Alloy).
   `golden_review` refuses to accept a property without one.
2. Call `golden_review` **without** `decision` and show the person the sheet, unedited:
   the claim, the verdict on the current code, and any counterexample.
3. The person decides: accept, revise or reject. Golden accepts MUST come from the person's
   own yes: pass `decision="accept"` and the tool asks them, quoting each claim (**checked**:
   an accept without their elicitation record is refused). You MUST NOT decide for them
   (**No check:** the tool cannot tell who chose outside its own elicitation). A verdict of
   `confirmed` at review means the property already fails on this code; say so before they decide.
4. After an accept, call `golden_approve` at the reviewed revision. It refuses any
   property you pass that was not accepted through `golden_review`, and writes nothing.

## Guarding a change

A review refuses on its own. `review_diff`, `review_commits` and `check_review_report` consult the
repository's registered golden store — `<pkg>/.deixon/golden.json`, the file
`guard.hook install --store S --pkg P` writes — and every review result carries a `golden` block
saying what the approval claims about this change, on exactly which store bytes, and the items that
warn. A curated property that held at approval and now confirms a defect refuses the review, quoting
the claim and the counterexample; so does one whose file is gone with no logged drop. Both of those
assert that this change did it, so a store whose approval cannot be placed in the change — no git
history, or a ref that is not a sha — reports them FYI and withholds its claim instead. A store
approved for another package is the refusal ancestry cannot explain away: it refuses either way. That
refusal is the review's verdict, not a filed finding, and not a merge gate. `store=` is for a store
the person names other than the registered one.

`golden_run` is the guard's own run beside the review, and it is no longer how a person learns of a
break in a change they are reviewing: the review says so first, in the same report, so read its
`golden` block before the guard's `report` and report the two together.

1. Call `golden_run` with `base` set to the change's merge base and `head` to its tip.
   Use `gate: true` only when the person asks for the gate.
2. Report the `report` text exactly as returned, in its order:
   - **BLOCKING:** a curated property that held at approval now fails, and its
     counterexample was confirmed statically against the head code. Nothing ran the code;
     a BLOCKING item is a finding to reproduce, not yet a proven bug.
   - **WARN:** a new slice, or a new writer of existing state. Ask the person whether the
     change is intended.
   - **FYI:** drift or a vanished slice. Record it; no action.
   - The line "no temporal or structural change in modelled slices" is a result. Report
     it as one, with what `stats` says was skipped:
     - `rederived` false means nothing under the package changed, so no slice was
       re-derived;
     - `properties_reused` counts properties whose inputs were unchanged since approval,
       so their approval verdict stands;
     - `properties_cached` counts verdicts an earlier run already checked on the same
       inputs, engine code and Python version.
3. You MUST NOT re-approve to clear a BLOCKING or WARN item yourself. When the person
   says a WARN's change is intended, call `golden_approve` at `head` to make the
   after-state the new golden (**checked**: an approval over a property that newly fails
   versus the store is refused until the person answers its question quoting each cleared
   claim).

## Refining the change's intent first

Before the gate or review, classify what the change's intent (the bug report or feature request) is
missing; otherwise the guardrails miss the change. `refine_intent` reads the intent record and, with a
delta requirements model and document, reports each statement under one of the change-intent categories:
`gap` (a symptom with no invariant, or a feature with no bound), `contradiction`, `already-true` (the base
already satisfies it), `vacuous` (the base guardrails cannot be violated), and `unformalizable` (the person
stated something no checker can falsify). Each finding goes to the person through `ask_user` in their words;
their answers land in `questions.jsonl`.

The stop rule has the same shape as the greenfield done-gate: an unanswered `gap` or `contradiction` blocks
completion and is not turned into an assumed spec; an `unformalizable` item stays labelled, contributes no
checkable property, and counts only with the person's recorded yes (`accept_intent_item`). A vague answer
("it should just work") is recorded but is not falsifiable: the item becomes `unformalizable` rather than an
assumed property. Only refined intent reaches the gate: `gate_change` refuses an intent with no `refine_intent`
run on record for its current content, so refine first and re-refine after any wording edit.

Each intent item then binds to at least one falsifiable property before the gate: the record's item carries a
`requirements` link (the refined delta document) and a `property` binding. A bug-fix item's property is violated
at base and clean at head (`property_fails_on_golden` fails-before/holds-after); a feature item's property is
clean at head **with a witness** (a run/falsifiable assert or a trace exercising the new step), and a hold with
no witness is not a witness. `gate_change` reports PASS/BLOCK **per item** from those verdicts, not from the
item's own `status`: a binding with no verdict reads BLOCK `unverified`, an item with no binding reads BLOCK
`unrefined`, and an `unformalizable` item is shown not-checked. An item whose property was not verified is not
PASS.

The review and the gate carry a `provenance` block (slice d) when the change's intent record is given. It holds
the requirement <-> property map — each intent item to its property binding and verdict, or labelled
`unformalizable` with the person's recorded yes — and each finding (a touched or affected slice, a broken or
restored property) mapped to the intent item that requests it, or labelled `unrequested change`. The recorded
gaps/questions/answers from the refinement loop ride along with their origins. A finding with no requesting item
is one to show the person, not to re-file under an item that did not request it.

The review's three-way line (slice c) is the side-effect check beside that map: with a feature item and a
`delta_spec` given to `review_diff`, the behaviour comparison is `head ⊆ base ∪ delta`, a clean line reads
"no unjustified new behaviour within bounds", and a head behaviour in `head \ (base ∪ delta)` is a
`side-effect-candidate` labelled `unrequested change`. The delta requirement model comes from the refined intent
alone, not reverse-engineered from the head code.

## Reporting

Report outcomes, not artifacts (`start.md` step 3): BLOCKING/WARN/FYI in the person's
words — what breaks, what needs their judgement, what is only noted. Verdicts and file
names appear as the evidence behind the outcome, never as the substance of the report.

## Retiring a property

`golden_approve` keeps every accepted property until it is dropped by name with
`drop_properties` or `drop_alloy_properties`. You MUST drop a property only when the
person names it. `golden_approve` asks them by elicitation, quoting the property's claim, and
drops nothing until they say yes; every drop is logged in the store, and `golden_review` and
the guard run list them (**checked**: the drop needs an elicitation accept record). A dropped property comes back only through a new
`golden_review` accept. If a property's spec or model file is gone at `ref`,
`golden_approve` refuses until it is dropped: tell the person, and do not drop it unasked.

## Promoting an interface version (registry trees only)

When the tree configures a registry, publishing an interface version does not move
`LATEST`: promotion does, after the dependants re-check. `dependants` lists who pins
the provider and what they pin; `recheck_plan` lists the checks to run in a client
tree against the candidate; `promote_interface` runs them for the trees it is given
and refuses while any fails or is unknown unwaived (**checked**: `PromotionBlocked`).
Dependants with no tree given are reported unverified, never silently passed. A waiver
covers one provider version in one tree and needs the person's yes: pass client root
ids in `waive` and the tool asks them by elicitation. You MUST NOT waive for them
(**checked**: the waiver needs an elicitation accept record, like a drop). Pins never move
on promotion: each client re-binds when it is ready.
