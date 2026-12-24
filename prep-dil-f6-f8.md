# Dilution F6–F8 batch prep (worker brief)

Prep branch only: this file never lands on `main`. Each fix is built on its
own branch (`work/dil-f6-<slug>`, `work/dil-f7-<slug>`, `work/dil-f8-<slug>`)
cut from `origin/main` at build time. A fresh worker implements from this
file alone; "design" below means the dilution fix design's F6/F7/F8 rows
(F1–F5/F12 already built from the same rows).

Base verified at `origin/main 793c07023055216e7be55f08fefa063d1582af44`.
All `path:line` cites are at that base; re-check the line on your branch.

Build conventions (same as the F1/F2/F4/F5/F12 batches): `python3 -m pytest`
(4 workers, `-n0` serial) — targeted suites first, full suite before review.
Every new `Refusal` ships its Rule 2 negative test. A skill-text change
updates the skill SHA pins (F4's pattern) and must satisfy the MUST-pairing
test (`tests/test_rules.py::test_every_skill_must_is_paired_or_exempt`).
Commits end with `Co-Authored-By: AI coding agent` and a `Claim/Evidence:`
trailer (per-fix recommendation below; the reviewer judges). No machine
paths or private addresses anywhere (leak check). New tests live in
`tests/`, named by component (Rule 10). Expect sibling exact-output tests
to learn new reply keys (F1's follow-up pattern) — update them, don't
narrow the suite.

## F6. Skill-sha resume staleness

Scope (design + S6): `record_entry` gains `skill_sha_at_start`; the
`begin_run` returning reply includes `skill_sha_at_start` + `skill_sha_now`
with `next: re-read the skill` when they differ. Pre-schema `entry.json`
records (no sha field) trigger one re-read `next`. No new refusal.

Files: `src/deixon_engine/refine/begin.py:198-206` (`record_entry`; callers
at `src/deixon_engine/mcp/server.py:3255` and `:3287` pass
`route["skill"]`); returning reply at `server.py:3226-3230` (spreads
`**run_state`, `begin.py:103-119`); `skill_sha()` at
`src/deixon_engine/mcp/skills.py:70-73`. `skill_names()` (`skills.py:51-52`)
is every `*.md` under the skills dir, so F1's cards are covered. New test
file, e.g. `tests/test_skill_resume_sha.py`.

Tests: entry recorded under sha X, skill bytes changed (fixture),
`begin_run` returning → reply carries both shas plus the re-read `next`;
unchanged → no `next`. `entry.json` schema test (must carry
`skill_sha_at_start`); pre-schema record → one re-read `next`.

Risks / underspecified:
1. Recorded skill renamed or removed across the upgrade: `skill_text`
   raises `UnknownSkill` (`skills.py:55-59`). The design is silent.
   Recommended: treat as stale (emit the re-read `next`), never raise on
   the returning path — a resume hint must not brick a run. Reviewer
   confirms.
2. `begin_run` is not in the `next`-pinned set
   (`tests/test_tool_next_count.py`): check how the pin test counts and
   update the pinned set if the conditional `next` moves the count (F1
   moved 27 → 36 the same way).
3. Entry skill only: `record_entry`'s `skill` arg is the one sha tracked;
   cards a run serves later are out of scope.

`Claim/Evidence:` none — no refusal, mechanism-tested like F1 — unless
the reviewer rules otherwise.

## F7. Pin-lag escalation + handoff tracking

Scope (design + S7): (a) `review()`'s result gains a `stale_pins` WARN when
a client pins a superseded interface. (b) Each handed-off re-check is
recorded as an open item following the `drift_queue` bookkeeping pattern
(new `slices/handoffs.jsonl`, resolved by a re-check record), with
`pending()` surfaced in the review interfaces section now and kept
importable for the F14 resume block (F14 is not built yet; do not build
it). WARN + bookkeeping only — no new refusal.

Files: `review()` at `src/deixon_engine/review/diff.py:591`; the
out-of-clone computation at `:888-919` (client→pin from
`tree_read_record(...).clients`); result assembly at `:1020`.
`InterfaceRecord` / `tree_read_record` at
`src/deixon_engine/compose/interfaces.py:164-183`; registry LATEST
pointers at `src/deixon_engine/registry/folder.py`. Pattern template:
`src/deixon_engine/review/drift_queue.py` (`FILE`, `record`, `pending`,
`_resolved_ids`); new module e.g. `src/deixon_engine/review/handoffs.py`
— note `security/facts.py` already uses "handoffs" for an unrelated
concurrency concept, so keep the new module's name and docstring
unambiguous. New state file needs a `STATE_KINDS` row in
`src/deixon_engine/layout.py` (template: the `drift.jsonl` row at `:85`).
Check `src/deixon_engine/review/report.py:85` (client naming in
`check_review_report`) for whether the report side needs the pairing.
Skill prose at `src/deixon_engine/skills/review-diff.md:81-84` ("handed
to whoever has those modules") needs updating to the tracked handoff, and
`src/deixon_engine/skills/change-guard.md:173-182` (dependants, promotion,
"pins never move") is the dependants source. New tests, e.g.
`tests/test_review_handoffs.py`.

Tests: client pinning a superseded version → review carries the WARN;
handoff recorded without re-check → `pending()` lists it; re-check
recorded → drops out. Stale-pin fixture + handoff record/pending/dropout
round-trip.

Risks / underspecified:
1. "Superseded" mechanics are undefined: pin vs registry LATEST by version
   ordering or digest compare? Read `compose/interfaces.py` plus
   `registry/folder.py` and define; pin the definition in the WARN test.
2. Resolution routing is the open design question: re-checks happen in
   OTHER clones, but the handoff lives in THIS tree's `handoffs.jsonl` —
   which record type, filed where, resolves it? Recommended: handoff id
   keys provider + client + pin + new-interface digest, resolved by a
   `client_rechecks` outcome carried back into this tree. The worker
   defines the record shape; flag it for the reviewer as designed here,
   not in the design.
3. F14 surfacing is deferred: keep `pending()`'s return shape stable and
   documented for the F14 worker.
4. Skill SHA pins update if either skill changes.

`Claim/Evidence:` none — WARN and bookkeeping refuse nothing — unless the
reviewer rules otherwise.

## F8. Report-meaning hardening (three slices)

### F8a. Transcription binding

Scope (design + S8a): transcribed entries in answers-file
`scenarios.accepted` must carry the person's quoted words (new field);
`refine_done` lists the quotes (extending `accepted_via_answers_file`); a
digest without quoted words is a `transcription-unquoted` done reason.
Envelope acceptances unchanged.

Files: `accept_scenarios` at `src/deixon_engine/mcp/server.py:3671-3700`
(answers-file digests read at `:3690`; envelope path at `:3687-3689` stays
as is); `ScenarioLog.accept` at
`src/deixon_engine/refine/scenarios.py:175` — note the existing `shown`
param as the candidate carrier for the quote; `accepted_via_answers_file`
built at `server.py:3791`; skill prose at
`src/deixon_engine/skills/refine-requirements.md:160-164`.

Tests: accepted digest without quoted words → reason present; with quote
→ accepted and the quote listed.

Risks / underspecified:
1. Field shape and migration: `accepted` is today a list of digest
   strings. The worker defines the new shape (e.g. `{digest, quote}`
   entries) — and old string entries need no grandfathering: the
   `transcription-unquoted` reason IS the migration path (done holds until
   quoted). State that in the change, since the design doesn't.
2. Quote storage: answers file, `ScenarioLog` record, or both — worker
   decides; keep the `shown` candidate in view.
3. Marker updates in the skill need MUST pairing or exemption.

### F8b. Coverage-map integrity

Scope (design + S8b): mark "include it last, unedited" MUST
(`first-look.md:431-433`) and add the check — the draft's trailing
coverage block must byte-match `coverage(root)` output
(`src/deixon_engine/mcp/server.py:4395`, a sync `def`); mismatch → refused
(a new `check_draft` kind rule, `src/deixon_engine/review/prose.py:29-36`).

Tests: draft with edited coverage numbers → refused; verbatim → passes.

Risks / underspecified:
1. Canonical rendering is the biggest judgment call in F8b: `coverage()`
   returns a dict, the draft embeds text. The worker defines the canonical
   text rendering plus the trailing-block extraction rule (marker lines?)
   — the design names neither. Pin both in tests.
2. `check_draft` kind wiring: new kind name vs always-on for the
   first-look kind — worker defines.
3. The new MUST pairs with the new refusal in the pairing test.

### F8c. Consume draft passes

Scope (design + S8c): `check_draft` pass records gain finding-id coverage
from `quotes` ("no blessing consumes it yet",
`src/deixon_engine/review/prose.py:8-9`; writer at `:77`); the E0 approve
gate refuses while `drafts_unsubmitted` is non-empty. The design's
unverified cite is now verified: `model-slice.md:326-330` does say
submitting the draft is agent discipline.

Files: `src/deixon_engine/review/prose.py` (pass-record shape;
`drafts.jsonl` already declared in `layout.py:82`, so likely no new state
row — verify); E0 gate at `src/deixon_engine/workflow/carry.py:315-330`
(mirror the existing `ValueError("golden_approve refused: ...")` shape —
the gate raises `ValueError`, not a `Refusal` subclass, and the new
refusal follows file convention; reviewer judges under Rule 2);
`src/deixon_engine/workflow/recover.py:8` documents the gate.

Tests: E0 approve with an unsubmitted draft → refused naming the findings.

Risks / underspecified:
1. The `drafts_unsubmitted` universe is THE key judgment call: which
   drafts count (findings in force without a covering pass?). Define from
   `FindingLog` + pass records; flag the definition for the reviewer as
   designed here.
2. Pass-record shape change: keep old `drafts.jsonl` lines readable (audit
   trail) — additive fields only.

`Claim/Evidence:` C-MECH-3 (done and review gates refuse — F8b/F8c refuse
and F8a's done reason matches F12's `choices-unconfirmed`, which carried
C-MECH-3). Reviewer judges.

## Underspecified in the design (consolidated)

F6: stale-vs-raise on renamed skills (prep recommends stale). F7:
superseded comparison mechanics; resolution-record routing across clones
(prep recommends the shape, reviewer judges); F14 half deferred by design.
F8a: quote field shape and storage (prep recommends the reason as the
migration path). F8b: canonical coverage rendering + block extraction
(largest judgment call). F8c: `drafts_unsubmitted` universe (largest
judgment call). Claim trailers for all three (prep recommends).

