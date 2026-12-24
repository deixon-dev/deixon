# PROVENANCE (preservation note — not part of the design)

Prep branch only: this file never lands on `main`, matching
`prep-dil-f6-f8.md` on `work/dil-f6-f8-prep`.

Preserved from the working copy at `/tmp/fleet-research-dilution-fixdesign.md`,
which was the only home of the master F1–F19 dilution-fix design every F-batch
implements from. Authored by the fix-design researcher, 2026-12-23; placed here
2026-12-24. Everything below the rule is the design, byte-identical.

Redaction 2026-12-24: line 17 absolute home path replaced with "the tool checkout" (home-path hygiene).

---
# Dilution fix designs + stickiness

Design researcher, read-only. I read both reflections in full
(`/tmp/fleet-research-dilution-a.md`, researcher A: V1–V14, P1–P8;
`/tmp/fleet-research-dilution-cl-r2.md`, researcher B rev 2) and verified
cites against the deixon tool repo at the tool checkout
(listing and reading only; nothing run). All `path:line` cites below are
relative to that root, with full `src/deixon_engine/...` paths (both
researchers cite engine paths short, e.g. `mcp/server.py`).

Two corrections to the inputs, found while grounding:

1. B §2.3 item 4 proposes "return a report skeleton from `review_diff`" —
   `report_template()` already exists (`src/deixon_engine/review/report.py:157-173`)
   but has zero callers (verified by search). The fix is wiring, not writing.
2. A-V5 says "no carry-over queue resurfaces owed skips" — module-level
   rotation exists (`next_sweep`, `src/deixon_engine/survey/report.py:790-808`;
   `next_sweep_modules` tool, `src/deixon_engine/mcp/server.py:5614`; and
   `beyond_budget` entries "owed to the next sweep",
   `src/deixon_engine/mcp/server.py:5604-5605`). The residual gap is
   proposal-level owed skips (`below_screen_reason` in `choices.jsonl`).

A third note: B's "93 no check markers" in `refine-requirements.md` are
*marked* obligations — the convention working — while the ratchet
(`tests/test_skill_lint.py:127-139`) counts only *unmarked* ones
(`refine-requirements.md` is already at `(0,0)`, same file `:118`). So the
ratchet does not measure the prose-only mass either researcher is worried
about. S1 below closes that.

## 0. Dedup map

| # | Issue | A | B | Fix |
|---|---|---|---|---|
| 1 | Skill prose load (833/515-line skills, 239 unmarked, thin `next`) | V1,V2,V14,P1 | V-A1,V-B1,V-C1,V-C2,V-A2 | F1 |
| 2 | E3 report submission unchecked | V2,P2 | V-A1 | F2 |
| 3 | Golden re-baselining friction-free; digest unconsumed; no `behind` horizon | V7,P4 | V-A3,V-A6,V-A7 | F3 |
| 4 | Fresh readers: unproven-fresh counts, opt-in | V9,P7 | V-B3 | F4 |
| 5 | Claim quality unchecked; per-session quality drift unmeasured | V8,P5 | V-B2,V-C4 | F5 |
| 6 | Skill staleness across upgrades (no sha on record) | V12 | V-X1 | F6 |
| 7 | Pin lag; out-of-clone re-checks untracked | V11,P8 | §5.4 | F7 |
| 8 | Report meaning unchecked (transcription, coverage map, draft gates) | V2,V3,V13 | V-B4 | F8 |
| 9 | Intent declaration before implementing unchecked | V2 | §5.2 | F9 |
| 10 | Answers freeze fails silently; `fresh` never re-records | V6,P3 | — | F10 |
| 11 | Append-only state grows; owed tail forgotten | V4,V5,P6 | (V-C5 folded) | F11 |
| 12 | Step 3b silent modelling choices | (G4: mechanism noted) | V-B1 | F12 |
| 13 | Requirement text edits unchecked | — | V-B6 | F13 |
| 14 | `run_state` too thin to resume from | — | V-X2 | F14 |
| 15 | Consent dilution (deferred/unsure residue) | V10,P8 | — | F15 |
| 16 | Subagent prompt content unchecked (rank-hiding) | (L5: mechanism noted) | V-C3 | F16 |
| 17 | Corrupt `active.json` skips silently; context facts go stale | — | §5.2 ×2 | F17 |
| 18 | No baseline-age line on reports | — | V-C6 | F18 |
| 19 | Bot-team decision provenance unmeasured; envelope re-sign unchecked | — | §5.3 | F19 |

Non-goals (N1–N10) are in §3.

## 1. FIX DESIGNS

Agreed issues first (F1–F9), ordered by my judgment of severity ×
likelihood ÷ scope; then single-sourced (F10–F19). Every refusal ships
with its Rule 2 negative test (`GOVERNANCE.md:26-36`; mechanically
enforced by `tests/test_rules.py::test_every_refusal_has_a_negative_test`).

### Agreed

**F1. Skill diet + `next` coverage.** Sources: A-V1/V2/V14/P1,
B-V-A1/V-B1/V-C1/V-C2/V-A2 (§3.3.1, §4.3.1–2).
Problem: `model-slice` (833 lines) and `first-look` (515) exceed the
500-line ceiling (`docs/developer/skills-policy.md:27,45`); hundreds of
prose-only obligations; only 27/121 tools return `next`
(`tests/test_tool_next_count.py:65-74`).
Change, in `src/deixon_engine/skills/` + tools: (a) split `model-slice`
per language (B cites per-language sections at `:392,476,550,586,633`),
served on demand with the language picker reading the existing detection
(`docs/developer/engine-design.md:17-18`), and `propose_slices`
(`src/deixon_engine/mcp/server.py:4416`) / `skeleton` results carrying
`next: read_skill("model-slice-<lang>")`; (b) move `first-look` steps 0–4
to run state with `next` on the ordering tools plus a status tool;
(c) split `refine-requirements` into router + per-step cards (≤40 lines,
`docs/developer/skills-policy.md:35-36`) served via `next` from
`refine_done`/`open_questions`; (d) extend `next` past 27 tools, updating
the pinned sets (`tests/test_tool_next_count.py:47-72`) and the policy
sentence with them. Policy rollout items 5–6
(`docs/developer/skills-policy.md:56-60`); each move carries its bench
(`:59-60`, "must measure").
Negative test (no new `Refusal`; the budget test is the gate): a
per-run loaded-lines test that serves the skill set for a canned run
(e.g. one Node slice) and fails past budget, plus per-kind length tests
mirroring `test_refine_requirements_fits_the_judgement_length_bound`
(`tests/test_skill_lint.py:316-318`).

**F2. E3 report submission gate.** Sources: A-V2/P2, B-V-A1 (§2.3.1,
§2.3.4). Problem: `review-diff.md:43-48` — E2 completion refuses without
a `check_review_report` pass (via `unpassed`,
`src/deixon_engine/workflow/resolution.py:83-88`), but E3 submission is
agent discipline: nothing at E3 invokes the machinery.
Change: (a) wire the dead `report_template()`
(`src/deixon_engine/review/report.py:157-173`) into review results (the
`review()` in `review/diff.py`, per `review/report.py:184`; tools at
`src/deixon_engine/mcp/server.py:5649,5715`): each result gains
`report_template` plus `next` ("submit via `check_review_report`");
(b) extend the pass records (`review/report.py:241-248`) to hook reviews:
the hook's `<sha12>-review.json`
(`src/deixon_engine/guard/hook.py:1321`) reads `reported` once
`check_review_report` passes on it; (c) add a `workflow_done` E3 branch
(`src/deixon_engine/workflow/resolution.py:58-88`): when
`read_entry().entry == "E3"`
(`src/deixon_engine/refine/begin.py:209`) and no specs-R is active, refuse
while `unpassed(root)` is non-empty, else return done — so E3 ends at a
gate instead of in chat. Skill `review-diff.md` E3 path ends there.
Negative test: `record_review` without pass + E3 entry → `workflow_done`
raises `WorkflowRefused` naming the review id; hook JSON without pass
reads `unreported`.

**F3. Golden integrity (three sub-gates).** Sources: A-V7/P4,
B-V-A3/V-A6/V-A7 (§2.3.2–3).
F3a — approve-to-clear needs elicitation. `golden_approve`
(`src/deixon_engine/mcp/server.py:2741`) elicits only for drops
(`:2772-2804`). Change: compute the approve-diff (per-property verdicts
flipped versus the current store, in `guard/jit.py approve`, imported at
`:2760`); when the approve would clear a BLOCKING/WARN item, require the
person's elicited yes quoting each cleared claim, mirroring the drop
(`:2782-2804`) and moved-set (`:2816-2831`) patterns, recorded in
`<store>.history/` (`docs/user-manual/what-deixon-stores.md:65-66`). Turns
`change-guard.md:112-115` MUST NOT into a checked MUST.
Negative test: approve at a ref where a property newly fails versus the
store, with no elicitation record → refused; with recorded yes → writes.
F3b — `behind` horizon. `ancestry()`
(`src/deixon_engine/review/golden.py:134-157`) already computes the behind
count; the claim is granted at `:473-476` with no cut-off. Change: policy
keys `golden.max_behind_commits` / `golden.max_behind_days`
(`src/deixon_engine/survey/policy.py:118-121` key table; config table in
`docs/user-manual/what-deixon-stores.md:158-168`); past either, `claim`
is `"none"`, `can_refuse` false, note names the horizon.
Negative test: store 500 commits behind with horizon 100 → claim `"none"`.
F3c — consume the digest. `digest_of`
(`src/deixon_engine/review/golden.py:108-115`) is computed and never
consumed (`docs/developer/engine-design.md:274-275`). Change (review
scope): `record_review` (`src/deixon_engine/review/report.py:224`) stores
the golden digest beside the review id, and `check_review_report`'s
hermetic re-run (`:176-190`) refuses when the re-run's digest differs
("store swapped under the review"). Full `golden_run` digest recording is
a follow-up.
Negative test: record review, swap store bytes, re-run the check →
`ReviewRefused` naming the digest mismatch.

**F4. Fresh-reader quarantine.** Sources: A-V9/P7, B-V-B3 (§3.3.5).
Problem: without an engine-run backend, hand-carried readings count toward
the done-gate labelled "recorded, not proven fresh"
(`src/deixon_engine/skills/refine-requirements.md:104-109`;
`src/deixon_engine/refine/readings.py:614-616,722-727`); readers are
opt-in (`src/deixon_engine/refine/readings.py:30,84-86`).
Change: (a) extend `done_reasons`
(`src/deixon_engine/refine/readings.py:673-680`, body continues past what
I read — verify whether the `engine_run` filter the `:722-724` comment
claims is present; if it is, F4 is the no-backend half only): with no
engine-run backend, agent-supplied readings are advisory; done needs a
per-round person waiver via `ask_user`, recorded like any accept
(mirror the `requirement-removed` pattern,
`src/deixon_engine/refine/ledger.py:81-94`); (b) default fresh readers on
for documents over N requirements (the `set_integration` choice,
skill `:100-103`, read at `readings.py:84-86`); (c) the final report
states "fresh readers: off" when off, pinned by `check_report_draft`
`must_contain` (`src/deixon_engine/review/prose.py:29-36`).
Negative test: done-gate with only non-engine readings and no waiver →
`readers-unproven` reason present in `refine_done`.

**F5. Claim quality floor + quality trend.** Sources: A-V8/P5,
B-V-B2/V-C4 (§4.3.4). Problem: `require_claims`
(`src/deixon_engine/skeleton/tla.py:2569`, called at
`src/deixon_engine/mcp/server.py:4737-4738,5203-5204`) refuses missing
claims but nothing checks quality
(`src/deixon_engine/skills/model-slice.md:214-221`); per-session quality
drift is unmeasured (both researchers mark this a hypothesis).
Change: (a) CLAIM-VAGUE lint beside the `TAG-*` lints (e.g.
`src/deixon_engine/lints/tla.py:474` `TAG-COPIED-SENTENCE`, plus the
Alloy parallel): refuse boilerplate claims — no observable ("works
correctly"), pure formula restatement (token-overlap with the property
body past a threshold; the skill already forbids restatement in prose,
`model-slice.md:214-218`), under minimum length; (b) `golden_review`
sheet (`src/deixon_engine/mcp/server.py:2668`) pairs each claim adjacently
with its verdict/counterexample (the sheet already shows all three per
`change-guard.md:67-68` — pin the pairing in a test); (c) trend metric:
record per-spec computable indicators (claim length, restatement score,
unrefuted count, narrow-scope count) and show a per-session trend line in
`first_look_report` (`src/deixon_engine/survey/report.py:first_look` via
`src/deixon_engine/mcp/server.py:5599`) — this tests B's drift hypothesis.
Negative test: a property claiming "works correctly" is refused by
`module_check`; canned declining sessions render a declining line.

**F6. Skill-sha resume staleness.** Sources: A-V12, B-V-X1 (§5.1.1).
Problem: `record_entry` stores goal/entry/skill/timestamp, no sha
(`src/deixon_engine/refine/begin.py:198-206`); the returning reply
(`src/deixon_engine/mcp/server.py:3226-3230`) names no sha, so a run
spanning an upgrade has nothing to compare against `skill_sha()`
(`src/deixon_engine/mcp/skills.py:70-73`).
Change: `record_entry` gains `skill_sha_at_start`; the returning reply
includes `skill_sha_at_start` + `skill_sha_now` with `next: re-read the
skill` when they differ.
Negative test: entry recorded under sha X, skill bytes changed (fixture),
`begin_run` returning → reply carries both shas plus the re-read `next`;
unchanged → no `next`.

**F7. Pin-lag escalation + handoff tracking.** Sources: A-V11/P8,
B-§5.4. Problem: pins never move on promotion
(`src/deixon_engine/skills/change-guard.md:181-182`); out-of-clone
re-checks are "handed to whoever has those modules" with no tracking
(`src/deixon_engine/skills/review-diff.md:81-84`, No check).
Change: (a) `review_diff`'s interfaces section gains a `stale_pins` WARN
when a client pins a superseded interface (promotion already knows the
dependants, `change-guard.md:173-178`); (b) each handed-off re-check is
recorded as an open item following the `drift_queue` bookkeeping pattern
(`src/deixon_engine/review/drift_queue.py:67-102` `record`/`pending`),
not the disposition store (dispositions are a person's rulings,
`src/deixon_engine/findings/store.py:340-351` — a handoff is bookkeeping,
`drift_queue.py:1-9`): new `slices/handoffs.jsonl`, resolved by a
re-check record, with `pending()` surfaced in the F14 resume block and
the review interfaces section.
Negative test: client pinning a superseded version → review carries the
WARN; handoff recorded without re-check → pending lists it; re-check
recorded → drops out.

**F8. Report-meaning hardening (three checkable slices).** Sources:
A-V2/V3/V13, B-V-B4 (§3.3.4). The general "verify report meaning" is N10;
these three slices have checkable breaches.
F8a — transcription binding. `accept_scenarios`' file path
(`src/deixon_engine/mcp/server.py:3671-3692+`) accepts transcribed
digests on agent discipline
(`src/deixon_engine/skills/refine-requirements.md:164-166`). Change:
transcribed entries in `answers.yaml` `scenarios.accepted` must carry the
person's quoted words (new field); `refine_done` lists the quotes
(extending `accepted_via_answers_file`, skill `:167-169`); a digest
without quoted words is a `transcription-unquoted` reason. (Envelope
acceptances, `src/deixon_engine/driver/envelope.py:8`, unchanged.)
Negative test: accepted digest without quoted words → reason present.
F8b — coverage-map integrity. "Include last, unedited"
(`src/deixon_engine/skills/first-look.md:432-433`) is unmarked prose.
Change: mark it MUST and add the check — the draft's trailing coverage
block must byte-match `coverage(root)` output
(`src/deixon_engine/mcp/server.py:4395`); mismatch → refused (a new
`check_draft` kind rule, `src/deixon_engine/review/prose.py:29-36`).
Negative test: draft with edited coverage numbers → refused; verbatim →
passes.
F8c — consume draft passes. `check_draft` records passes in
`drafts.jsonl`, "no blessing consumes it yet"
(`src/deixon_engine/review/prose.py:8-9`), so model-slice draft
submission stays agent discipline (A cites
`model-slice.md:326-330`; unverified here). Change: pass records gain
finding-id coverage from `quotes`, and the E0 approve gate
(`src/deixon_engine/skills/workflow.md:49-53`) refuses while
`drafts_unsubmitted` is non-empty.
Negative test: E0 approve with an unsubmitted draft → refused naming the
findings.

**F9. Intent declaration gate.** Sources: A-V2, B-§5.2. Problem:
declaring each intent item via `accept_intent_item` before implementing
is agent discipline
(`src/deixon_engine/skills/workflow.md:42-45`).
Change: `gate_change` (`src/deixon_engine/mcp/server.py:2322`) refuses
with `intent-unrefined` when the intent file's current bytes (the
`intent_path` it already takes) have no `refine_intent` run on record —
`refine_intent` classifies each statement
(`src/deixon_engine/skills/change-guard.md:119-131`) — keyed by content
hash (the `content_sha` pattern,
`src/deixon_engine/workflow/active.py:58-63`). An edit to the intent
re-opens the gate until re-refined.
Negative test: `gate_change` on intent bytes with no refine record →
refused; after `refine_intent`, proceeds; after a further edit, refused
again.

### Single-sourced, by judgment

**F10. Loud answers freeze.** Source: A-V6/P3. Problem: a present but
non-counting file is silently ignored — `load_answers_file` returns None
(`src/deixon_engine/deploy/answers.py:250-254`;
`src/deixon_engine/skills/first-look.md:464-469`) — and `fresh` never
re-records (`src/deixon_engine/refine/frozen.py:11-13`).
Change: (a) `begin_run` replies and the `first_look_report`
`answers_file` block surface `why_not`
(`src/deixon_engine/refine/frozen.py:79-92`) with the recovery action
whenever a present file does not count; (b) verdict profile lines carry
`freeze_changed: true` when `late()`
(`src/deixon_engine/refine/frozen.py:95-101`); (c) `fresh=true` re-freezes,
but only with the person's elicited confirmation (drop pattern,
`src/deixon_engine/mcp/server.py:2782-2804`). Full refusal on the
interactive path; the loud flag (not a refusal) on the headless path, so
CI with no recovery channel is not bricked.
Negative test: changed-after-freeze file → `begin_run` names `why_not`
plus recovery; profile line carries `freeze_changed: true`; `fresh`
without elicitation record → freeze unchanged.

**F11. State compaction + owed-skip feed.** Sources: A-V4/V5/P6;
B-V-C5 folded in. Problem: `sim-log.jsonl` is append-only with no
pruning (`docs/user-manual/what-deixon-stores.md:43-52`); proposal-level
owed skips (`below_screen_reason` → `choices.jsonl`,
`src/deixon_engine/skills/first-look.md:321-323`) never resurface —
unlike module-level rotation, which exists (see correction 2 above).
Change: (a) `sim_compact` tool: folds superseded sim-log lines (the log
already supersedes by new line, `what-deixon-stores.md:48`), keeping the
live set plus a digest; surfaced `same-problem tuning memory`
(`src/deixon_engine/skills/change-guard.md:47-49`) capped to top-k by
recency with a spillover count; (b) owed-skip feed: `choices.jsonl` owed
skips plus lapsed settlements
(`src/deixon_engine/skills/review-diff.md:118-120`) feed `next_sweep`
(`src/deixon_engine/survey/report.py:790-808`) as proposal-level due
items with rotating floor coverage (floor precedent,
`first-look.md:308-310`); `propose_slices` surfaces due owed ids at the
next run's start.
Negative test: sim-log with superseded lines → compact keeps live +
digest and shrinks bytes; owed skip recorded run N → due at run N+1.

**F12. Step 3b `@choice` gate.** Sources: B-V-B1 (§3.3.2); A-G4 notes the
mechanism. Problem: "the tools cannot tell a choice from a requirement"
(`src/deixon_engine/skills/refine-requirements.md:68-74`) — B's sharpest
single item.
Change: `@choice` tags like `@input`: lint shape
(`@choice <name>: <words>`) modelled on `lint_input_tags`
(`src/deixon_engine/lints/tla.py:1011-1018`) with an Alloy parallel in
`lints/alloy.py`; `refine_done`/`done_check` gain a `choices-unconfirmed`
reason carrying the exact `ask_user` call (mirror `inputs-confirm`,
skill `:148-150`), wired through `tla_reasons`
(`src/deixon_engine/refine/done.py:15-33`) and the `done_check` tool
(`src/deixon_engine/mcp/server.py:5787`). (The TLA-side counterpart,
`unstated-guard`, already exists, skill `:125-134`; `@choice` covers the
Alloy side plus explicit declarations.)
Negative test: `@choice` element without an answered person confirmation
→ `choices-unconfirmed` reason; malformed `@choice` → lint finding.

**F13. Requirement-edit tracking.** Source: B-V-B6 (§3.3.3). Problem:
"Edits to a requirement's text are not checked"
(`src/deixon_engine/refine/ledger.py:15-16`) — gradual rewording has no
gate, while deletion does (`:75-94`).
Change: `requirements-seen.json` gains a per-sentence digest beside the
seen text (extend `seen()`, `ledger.py:50-61`); a digest change without a
linked answered question (step 6 says edits follow answers,
skill `:98-99`; answers read from the question log, cf.
`src/deixon_engine/workflow/resolution.py:107-110`) is a
`requirement-edited` reason with the exact confirming `ask_user` call,
mirroring `requirement-removed` (`ledger.py:81-94`).
Negative test: edited sentence with no linked answer → reason present;
with linked answer → clear.

**F14. Resume block.** Sources: B-V-X2 (§5.1.2), B-§2.3.5. Problem:
`run_state` is three counters
(`src/deixon_engine/refine/begin.py:103-119`); entry and stage are not
carried though `read_entry` exists (`:209`); unread guard reports and
pending drift need recall.
Change: enrich the `begin_run` returning reply
(`src/deixon_engine/mcp/server.py:3226-3230`) into a where-you-are block:
entry (`read_entry`), stage plus next owed action from
`refine_done`/`workflow_done` reasons
(`src/deixon_engine/refine/done.py:15`,
`src/deixon_engine/workflow/resolution.py:58`), `drift_queue.pending`
(`src/deixon_engine/review/drift_queue.py:88`), unread guard reports
(`report_dir`, `src/deixon_engine/guard/hook.py:315-316`: `<sha12>.txt`
newer than a last-read marker, plus `latest.txt` state), and F7 handoff
pending.
Negative test: golden reply test — fixture state with pending drift plus
an unread guard report → the block lists both; clean state → "none".

**F15. Assumption-debt surfacing.** Source: A-V10/P8. Problem: deferred
NFR dimensions pass the done-gate
(`src/deixon_engine/skills/refine-requirements.md:58`); unsure-backed
findings refine "until the person says stop"
(`src/deixon_engine/skills/first-look.md:434-440`); the residue is
labellable but skippable.
Change: every final report appends an "assumption debt" list — the
unsure/deferred answers verdicts rest on (`depends_on`/`assumptions`,
`first-look.md:434-436`; NFR deferred records via
`refine/nfr.py:done_reasons`, called at
`src/deixon_engine/refine/done.py:20,32`) — plus the one-command refine
loop (the per-question tools); presence pinned by `check_report_draft`
`must_contain` (`src/deixon_engine/review/prose.py:29-36`).
Negative test: draft omitting the debt list while unsure-backed findings
exist → draft check fails on `must_contain`.

**F16. Tool-built subagent briefs.** Source: B-V-C3 (§4.3.3); A-L5 notes
the mechanism. Problem: "never give them rank, score or signals"
(`src/deixon_engine/skills/first-look.md:255-256`) is unchecked, though
the 10% re-read is a refusal (`:263`).
Change: `slice_reader_brief` tool modelled on `brief()`
(`src/deixon_engine/refine/readings.py:205-319`, nonce+canary at
`:194-198,225`): emits only whitelisted fields
(`why`/state/functions/writers/contexts/tree); verdict recording
(`choose_slices` screened verdicts,
`src/deixon_engine/mcp/server.py:4455`) refuses a verdict with no brief
id; the id binds proposal + content hash (nonce pattern,
`readings.py:322-335`).
Negative test: screened verdict without brief id → refused; brief output
containing rank/score keys → schema test fails.

**F17. E2 drift-guard visibility (two sub-gates).** Source: B-§5.2.
F17a — corrupt marker. `load_active` returns None on corruption
(`src/deixon_engine/workflow/active.py:37-46`, "skipping drift quietly
beats refusing a push"). Change: keep the quiet skip on the hook path
(advisory, still exit 0), but report a corrupt marker as a visible
warning in `workflow_done`
(`src/deixon_engine/workflow/resolution.py:58+`) and the F14 resume
block, via a corruption probe beside `load_active`.
Negative test: corrupt `active.json` → `workflow_done` names it; hook run
still exits 0.
F17b — stale context. Context facts are "stated by the person, not
checked against the code"
(`src/deixon_engine/skills/refine-requirements.md:209-211`); grounding
covers only published interfaces/goldens (`:212-214`). Change: record a
content hash (`content_sha`,
`src/deixon_engine/workflow/active.py:58-63`) of each `@grounded` target
at `check_grounding` (skill `:212-219`); `refine_done` lists "stale
context" when a hash moved.
Negative test: grounded target edited → `refine_done` stale-context
reason.

**F18. Baseline-age line.** Source: B-V-C6 (§4.3.5). Problem: caches are
rebuildable (`docs/user-manual/what-deixon-stores.md:22,56`) with no
age warning on reports.
Change: the census writer records the head sha beside the cache;
`first_look_report` gains "census and slices as of \<commit\>, N commits
ago" (count via the `rev-list --count` pattern,
`src/deixon_engine/review/golden.py:156`).
Negative test: fixture census 50 commits back → line reads accordingly.

**F19. Bot-team provenance + envelope round binding.** Source: B-§5.3.
Problem: the signed envelope
(`src/deixon_engine/driver/envelope.py:1-22`) is tamper-evidence only
with a workspace key, and re-signing each round is unchecked; no per-run
accounting of which channel decisions came through.
Change: (a) `workflow_done` lists per-run decision counts by channel —
envelope (payload sections, `envelope.py:5-12`) vs elicitation (records,
`src/deixon_engine/elicitations.py:47-50`) vs answers file (provenance
sha, `src/deixon_engine/deploy/answers.py:256`, freshness via `late()`,
`src/deixon_engine/refine/frozen.py:95-101`); (b) round binding: the
payload gains a round/nonce, signature-bound by construction
(`canonical()` signs the whole payload, `envelope.py:42-44`); consumers
(`require_golden_backed` via `src/deixon_engine/mcp/server.py:2764-2768`,
`_record_driver_free_answer` at `:3243`) refuse an envelope whose round
is not newer than the last consumed round for that question set.
Negative test: replayed envelope (same round twice) → `DriverRefused`;
mixed-channel run → counts listed per channel.

## 2. STICKINESS DESIGNS

One row per fix: the mechanism that fails loudly on regression, its
enforcement point, and its test. All CI tests run under the repo's own
`python3 -m pytest -q` gate.

| Fix | Stickiness mechanism | Enforcement point | Test |
|---|---|---|---|
| F1 | (a) marked-`no check` ratchet per file, never grows — forces conversion to checked, which the unmarked ratchet cannot see; (b) per-run loaded-lines budget; (c) `next`-count floor (≥27) | CI (`tests/test_skill_lint.py` beside `:127-139`; budget test; `tests/test_tool_next_count.py:230-234`) | Ratchet + a `MUTATIONS`-style row proving it bites (`:344-397` pattern); over-budget fixture fails; tool dropping `next` fails |
| F2 | E3-branch regression test on a review-without-pass fixture; `unpassed` count also surfaced in the F14 resume block so a removed branch still shows | CI + `begin_run` returning | `WorkflowRefused`-on-E3 test; mutation row removing the branch fails |
| F3a | Approve-diff recorded in `<store>.history/`; history entry must count flipped verdicts | CI | Approve fixture with a flip and no elicitation → refused; history-entry shape test |
| F3b | Horizon fixture: behind-store past the policy keys | CI | Claim-`"none"` test at horizon+1 |
| F3c | Digest-mismatch fixture through the hermetic re-run | CI | Swap-bytes-then-recheck test |
| F4 | Gate-parity pin: `tla_reasons` equals the `refine_done` tool output on the same inputs (the equality `refine/done.py:6-7` already claims), extended to `readers-unproven`; "fresh readers: off" line test | CI | Parity test; report-line test |
| F5 | Boilerplate-claim lint corpus; trend-line golden on canned sessions | CI (lint + report) | "works correctly"/restatement/empty fixtures refused; declining-indicator sessions render declining line |
| F6 | `entry.json` schema test (must carry `skill_sha_at_start`); pre-schema records trigger one re-read `next` | CI + returning reply | Sha-mismatch fixture test |
| F7 | Stale-pin review fixture; handoff record/pending/dropout round-trip | CI | WARN-present test; pending/dropout test |
| F8a | `transcription-unquoted` reason fixture | CI | Digest-without-quote test |
| F8b | Coverage byte-match fixture (edited vs verbatim) | CI (`check_draft`) | Edited-numbers refused test |
| F8c | `drafts_unsubmitted` E0-approve fixture | CI (approve gate) | Unsubmitted-draft refused test |
| F9 | Intent-bytes fixture: no record → refused; post-edit hash → refused again | CI (`gate_change`) | Three-state test above |
| F10 | Freeze fixtures: changed file → `why_not` + flag; `fresh` without elicitation → unchanged | CI + profile-line golden | Surface/flag/refreeze tests |
| F11 | Compaction round-trip (live+digest kept, bytes shrink); owed-skip resurface (run N → due run N+1); live-set size cap test | CI | Round-trip, resurface, and cap tests |
| F12 | `@choice` lint corpus; `choices-unconfirmed` parity with `inputs-confirm` | CI (lint + done-gate) | Malformed-tag and unconfirmed-reason tests |
| F13 | Ledger digest fixture: edit ± linked answer | CI | Reason-present/absent pair |
| F14 | Returning-block golden test on fixture state | CI | Block-shape test incl. "none" case |
| F15 | `must_contain` debt-list fixture | CI (`check_draft`) | Omission fails test |
| F16 | Brief-output schema whitelist test; verdict-without-brief refusal test | CI (tool + schema) | Rank-key-present fails; no-brief-id refused |
| F17a | Corrupt-marker warning test + hook-still-advisory (exit 0) test | CI | Both directions tested |
| F17b | Grounded-target hash fixture | CI (`refine_done`) | Moved-hash reason test |
| F18 | Baseline-age golden line test | CI (report) | 50-commits-back fixture test |
| F19 | Envelope replay fixture; provenance-counts fixture | CI | Same-round-twice refused; counts-listed test |

## 3. NON-GOALS

**N1. Alloy equivalence lines (B V-A5).** A missing capability, not
dilution: an Alloy-only pair gets *no* line
(`src/deixon_engine/skills/review-diff.md:53-57,73-75`), which fails
silent-safe. Wiring the Alloy arm is roadmap work with no dilution
mechanism attached.

**N2. No-elicitation fallback prevalence (B V-B5).** B withdrew the
"common case" claim; the repo does not settle prevalence. The fallback is
by design (`src/deixon_engine/mcp/server.py:3261-3264`) and audited
(`docs/user-manual/client-support.md:13-18`). Nothing checkable to fix.

**N3. Agent-written scenarios (B V-B7).** B marks this an inference, and
the person's approval
(`src/deixon_engine/skills/refine-requirements.md:225-227`) is the
control. Unlike transcription (F8a), there is no checkable breach — the
agent writing the draft it submits for approval is the workflow, not a
hole.

**N4. Thin-evidence languages (B V-C7).** Labelled thin in the repo
(`README.md:36-42,89`) by design. Detector coverage is roadmap, not
dilution resistance.

**N5. Tool-surface / docstring budget (B V-X3).** B withdrew the "very
long" claim after measuring one 13-line docstring
(`src/deixon_engine/mcp/server.py:3195-3207`). No evidence of harm; a
measure-first probe is the owner's call, not a dilution fix.

**N6. Slicing-gap fix action (B V-B8).** Fail-closed already: partial
slice state blocks `refine_done`
(`src/deixon_engine/skills/refine-requirements.md:24-25`); only the fix
action is agent judgment. Dilution can stall here, never pass.

**N7. `@ghost` marking (A-V2).** Fail-closed already: confirm refusals
flag checking-only variables
(`src/deixon_engine/skills/workflow.md:39-41`); the marking being
agent action cannot smuggle an unmarked variable past the refusal.

**N8. S4-kind scoping (A-V2).** Kind validation is checked
(`src/deixon_engine/skills/workflow.md:60`); only staying within the S4
three is discipline. A
wrong-kind question is still asked and answered — low harm, no gate
bypass, not worth a stage-scoping mechanism.

**N9. Engine-maintenance meta (B §5.5: Rule 9 check, `server.py` split,
GOVERNANCE MUST pairing, task-to-file map).** Engineering hygiene with no
identified dilution mechanism. The reading load on engine sessions is
real but low-leverage next to F1; the task map is cheap but out of scope.

**N10. General report-meaning verification (A-V3 in full).** "No tool
compares report prose to specs" has no checkable form — full
faithfulness-checking is unbounded. F8 takes the three checkable slices
(transcription binding, coverage byte-match, draft-gate consumption);
the rest stays agent judgment by necessity, labelled as such per Rule 1
(`GOVERNANCE.md:12-15`).

Verdict: both researchers agree deixon dilutes exactly where prose asks instead of code refusing, and 19 scoped fixes close every checkable gap they found.
Highest-leverage fix: F2, the E3 report gate — the artifact the person actually reads can no longer skip its only structural check, using machinery that already exists.
Highest-leverage stickiness: S1, the marked-no-check conversion ratchet plus per-run loaded-lines budget — it forces all future prose into code and measures the diet.

