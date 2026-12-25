# Skill: the deixon workflow

Goal: one workflow for every change, entered at one of four entries and
leaving through a golden copy. The agent meets the person at their entry,
runs the entry's stages in order, and hands stage work to the stage skills
below. Specs stay behind the scenes throughout: the person reads English
scenarios and guardrails, with TLA+ and Alloy kept out of sight.

## Entries

| entry | when | context | ends at |
|---|---|---|---|
| E0 adoption | existing code, no requirements document, no golden copy | the code itself | the first golden copy, bootstrapped from code |
| E1 new system | empty folder | none | the first golden copy |
| E2 change with stated intent | a feature, a requirement change, a bug fix, an incident, a deployment change | the golden copy's published interfaces and properties | an updated golden copy |
| E3 check-in | a commit, a PR, a coding agent self-check, a refactor; intent may be empty | the golden copy | an updated golden copy |

`begin_run` offers the matching choice for the folder and returns the entry
with its skill, flow, and first step. Every run MUST go through `begin_run`
first (**checked**: stateful tools refuse where no run began; `note_stateless`
records a one-shot bypass, which can never complete).

## Stages by entry

| stage | E0 | E1 | E2 | E3 |
|---|---|---|---|---|
| S1 requirements and specs-R | recovered from code | yes | the delta, grounded | the delta if any; else skipped |
| S2 hand-off to a coding agent | skipped (code exists) | yes | yes | skipped (code exists) |
| S3 drift check | n/a | yes | yes | yes |
| S4 resolution loop | property confirmation | yes | yes | yes |
| S5 golden copy | create | create | update | update |

The stages run in S1–S5 order for the entry; a stage the table skips is
omitted, not stubbed. S5 MUST NOT be reported complete while `workflow_done`
lists blocking drifts (**checked**: `workflow_done`).

## Stage references

- S1: `refine-requirements`. Auxiliaries that exist only for checking MUST
  carry `@ghost` (**No check**: confirm refusals flag checking-only variables,
  but the marking itself is agent action).
- S1 at E2 with stated intent but no requirements document: you MUST declare
  each intent item through `accept_intent_item` before implementing
  (**No check**: declaring first is agent discipline; a standing BLOCK refuses
  completion only once `gate_change` has run).
- Before `gate_change` on an intent record, you MUST run `refine_intent` on
  it after its last wording edit (**checked**: `gate_change` refuses an
  intent `refine_intent` has not run on since its last wording edit).
- You MUST run `gate_change` on the change before completing an E2 flow
  (**checked**: completion refuses an E2 run with no gate verdict on record,
  unless the person waived the gate).
- S1 at E0: recover at the run root, then you MUST dispose every recovered
  stub through `accept_recovered` or `drop_recovered` before the first
  golden copy (**checked**: the E0 approve gate refuses with undisposed
  stubs, and refuses accepted stubs whose confirming spec:cfg pair is not
  approved).
- S3a–S3c: `first-look` for E0 triage and S3e unbound code; per-action binding
  and drift checks per the hand-off record.
- S3d and S5 translation: `model-slice`.
- E3 and S5 review: `review-diff` and `change-guard`.
- S4 questions use the S4 kinds only (`drift`, `not-implemented`,
  `unbound-behaviour`); other kinds belong to other stages. `ask_user`
  refuses a kind outside its known set (**checked**: kind validation);
  staying within the S4 three at S4 is yours to get right.

## Carry and gold

- Specs-I models the code as shipped, drift included. A carrier that copies
  specs-R shape instead of the code's shape should be rewritten: it holds
  without checking anything.
- The Alloy obligations need their own carry decision alongside the TLA+ one;
  TLA-only scope is recorded, not assumed.
- A property that holds but is unrefuted counts as not carried. A waiver
  needs the person's yes (**checked**: `waive_property` records elicitation
  only).
- `golden_approve` is refused while any `@req` property is missing (**checked**:
  the approve gate).
- Archive moves specs-R only after approval (**checked**: `archive_specs_r`
  consumes the approval record).

## Reports

Every progress report should be readable by someone new to formal specs:
behavior and scenarios, with spec file names appearing once, when first
written, as reviewable artifacts. The person approves English scenarios or
guardrails before anything is built or changed.
