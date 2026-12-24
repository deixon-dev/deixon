# Dilution F9–F11 batch prep (worker brief)

Prep branch only: this file never lands on `main`. Each fix is built on its
own branch (`work/dil-f9-<slug>`, `work/dil-f10-<slug>`, `work/dil-f11-<slug>`)
cut from `origin/main` at build time, after the F6–F8 batch has landed. A
fresh worker implements from this file alone; "design" below means the
dilution fix design's F9/F10/F11 rows (`prep-dil-fixdesign.md` on
`work/dil-fixdesign-prep` @ `6c1554a`, lines 267–322).

Scope source: the full-0.8.0 ruling (owner, 2026-12-23) puts every
identified gap in 0.8.0, "fixed + fixtured (both polarities) + reviewed +
landed", nothing deferred without a new ruling. F12 is already built, so
this batch is F9, F10, F11; F13 onward is the next batch.

Base verified at `origin/main 793c07023055216e7be55f08fefa063d1582af44`.
All `path:line` cites are at that base; re-check the line on your branch
(F6–F8 touch `server.py` and `begin.py`, so lines will move).

Build conventions (same as the F1/F2/F4/F5/F12 batches): `python3 -m pytest`
(4 workers, `-n0` serial), with `PYTHONPATH=src`. Run the targeted suites
first and the full suite before review. Every new `Refusal` subclass raised
from a function ships its Rule 2 negative test: a test calling that function
inside `pytest.raises` (`tests/test_rules.py:78-82`). A skill-text change
updates the skill SHA pins (F4's pattern) and must satisfy
`tests/test_rules.py::test_every_skill_must_is_paired_or_exempt`. Commits end
with `Co-Authored-By: AI coding agent` and a `Claim/Evidence:` trailer
(per-fix recommendation below; the reviewer judges). No machine paths or
private addresses anywhere (leak check). New tests live in `tests/`, named
by component (Rule 10). Sibling exact-output tests will learn new reply
keys (F1's follow-up pattern): update them, don't narrow the suite.

## F9. Intent declaration gate

Scope (design F9): `gate_change` refuses `intent-unrefined` when the intent
file it is given has no `refine_intent` run on record for its current
content. An edit to the intent re-opens the gate until it is re-refined.

Grounding finding: `refine_intent` today records nothing. It classifies
and returns `{findings, done, reasons}` (`src/deixon_engine/mcp/server.py:5819-5842`),
so the record the gate reads does not exist yet. F9 therefore has two
parts: (1) `refine_intent` appends a run record; (2) `gate_change` reads it.

Files:
- `refine_intent` at `server.py:5819`; classification in
  `src/deixon_engine/refine/intent.py` (`load_intent` `:51`,
  `classify_intent` `:130`, `completion_reasons` `:157`).
- `gate_change` at `server.py:2322-2346`. It already takes `intent_path`
  and returns `{"refused": ..., "reason": ...}` dicts for path errors, and
  calls `survey.gate.gate()` (`server.py:153` import).
- Content key pattern: `content_sha` at
  `src/deixon_engine/workflow/active.py:58-63` (whitespace-collapsed sha256).
- New state file: add a `STATE_KINDS` row in `src/deixon_engine/layout.py`.
  Template: the `blocks.jsonl` row (`layout.py:80`, writer
  `workflow/blocks.py`). Suggested name `intent-refined.jsonl`, writer
  `refine/intent.py`.
- Skill prose: `src/deixon_engine/skills/workflow.md:42-45` carries
  "**No check**: declaring first is agent discipline". F9 turns that into
  `**checked**` and names the gate. `skills/change-guard.md:117-131` describes
  `refine_intent` and may need one sentence on the gate.

The biggest judgment call: what the key hashes. `accept_intent_item`
(`server.py:2260-2318`) REWRITES the intent file: it sets `status` and
`acceptance` on the item and writes the whole record back (`:2310`,
`:2317`). A key over the file's full bytes, as the design's `content_sha`
wording reads, would re-open the gate after every recorded acceptance of
the person's. That would refuse exactly the flow the skill prescribes
(refine, then accept the unformalizable items, then gate).
Recommended: key on a canonical projection of the intent: the prose plus
each item's `id` and `text`, sorted by `id`, JSON-dumped with
`sort_keys=True`, then sha256. Exclude `status`, `acceptance`, `reason` and
`properties`. A wording edit then re-opens the gate; an acceptance does not.
Pin both polarities in tests. Flag it for the reviewer as designed here,
not in the design. If the intent schema (`validate_intent`, `intent.py`)
names other person-authored fields, include them and say which.

Refusal shape: `gate_change` returns dict refusals, not raised ones, so add
an `IntentUnrefined(Refusal)` (beside `IntentRefineRefused`, `intent.py:47`).
Raise it from a small checker function (e.g. `refine.intent.require_refined(root, intent_path)`),
and convert it with `_refusal(exc)` in `gate_change`. Rule 2 then binds the
checker function. Only with `intent_path` given: `gate_change` without an
intent is unchanged.

Tests (new file, e.g. `tests/test_intent_gate.py`):
1. `gate_change` with intent bytes and no refine record → refused
   `intent-unrefined`.
2. After `refine_intent` on the same intent → proceeds.
3. After an edit to an item's `text` → refused again.
4. After `accept_intent_item` writes an acceptance (simulate by writing
   `status`/`acceptance` into the file) → still proceeds (the projection
   key holds).
5. Whitespace-only reformat → proceeds (the `content_sha` property).
6. The checker raises inside `pytest.raises(IntentUnrefined)` (Rule 2).

Risks / underspecified:
1. What a refine "run on record" means when `refine_intent` reports
   `done: false` (open gaps). The design says "has no `refine_intent` run on
   record", not "a done run". Recommended: any recorded run counts for F9.
   Completion-blocking gaps are already `completion_reasons`' job, and
   requiring `done` here would double-gate. Record `done` in the run record
   so a later fix can tighten it. Reviewer confirms.
2. The pre-push hook (`gate_hook`, `server.py:2363`; `survey/gate.py:hook_text`)
   runs the gate headless in warn mode. Decide whether the hook path sees
   the new refusal. Recommended: the hook reports it as a warning line, never
   a hard stop (same headless reasoning as F10). If the hook calls
   `survey.gate.gate()` directly rather than `gate_change`, F9 does not reach
   it at all. State which in the change.
3. Existing `gate_change` tests that pass an `intent_path` with no refine
   run will now refuse. Update their fixtures to refine first; do not weaken
   the gate.
4. Skill MUST pairing: the `workflow.md` MUST becomes `**checked**`, and its
   pairing must name the refusal.

`Claim/Evidence:` C-MECH-3 (a done/review gate that refuses), unless the
reviewer rules otherwise.

## F10. Loud answers freeze

Scope (design F10): (a) `begin_run` replies and the `first_look_report`
`answers_file` block surface `why_not` with the recovery action whenever a
present file does not count; (b) verdict profile lines carry
`freeze_changed: true` when `late()`; (c) `fresh=true` re-freezes, but only
with the person's elicited confirmation. Full refusal on the interactive
path; a loud flag, not a refusal, on the headless path.

Grounding finding: half of (a) already exists. `first_look_report` already
returns `answers_file: {present, read: False, why_not}`
(`src/deixon_engine/survey/report.py:628` assembly, `:685-696`
`answers_file_summary`), and `approvals_open` uses `why_not`
(`report.py:667-668`). What is missing is `begin_run` and the recovery
action wording.

Files:
- `begin_run` at `server.py:3215-3260`. It calls `freeze(root)` first
  (`:3223`), and the returning branch returns `{"status": "returning",
  **state, "hint": ...}` (`:3226-3230`). Started and open replies follow.
- `src/deixon_engine/refine/frozen.py`: `freeze` `:51-62` (records once;
  "an existing record is kept, never replaced"), `first_read` `:65-68`,
  `why_not` `:79-92`, `late` `:95-101`. The module docstring (`:11-13`)
  states that `fresh` never re-records. F10(c) changes that contract, so
  update the docstring.
- `load_answers_file` at `src/deixon_engine/deploy/answers.py:250-254`
  (returns None when frozen and not counting).
- `late()` callers: `server.py:3782` (`after_run_began`, the
  `refine_done` acceptance list) and `refine/nfr.py:160`.
- Elicitation pattern for (c): `golden_approve`'s drop path at
  `server.py:2782-2804` (`_elicitation_ready`, `_ask_record`,
  `elicit_text(ctx, question, YesNoAnswer)`, the `discuss` / decline / no
  branches, `_evidence(ctx, "accept")`). `accept_intent_item`
  (`server.py:2260-2318`) is a second template.
- Skill prose: `skills/first-look.md:460-470` ("**No check**: the freeze
  ignores a late file instead of refusing the write").

The biggest judgment call: where "verdict profile lines" are. The design
does not name a function, and there is no single profile-line builder at
this base. The "answered by" note is assembled in `_headless_policy`
(`server.py:1119-1130`, and the judge twin near `:1147`). Recommended:
put `freeze_changed: true` on every reply that already carries answers-file
provenance (`via == "answers-file"`) when `late(root, provenance)` is True.
Find them with `rg '"answers-file"' src/deixon_engine`. List the sites in
the change, and pin one site per tool kind in tests. Flag the site list for
the reviewer.

(c) mechanics: on `begin_run(fresh=true)` with a recorded freeze whose sha
differs from the file now, ask the person "Re-freeze the answers file as
it is now?" through elicitation. On yes, replace the record with source
`person` and the elicitation evidence. On no, decline or no client, keep
the record unchanged, and the reply says why and that the file still does
not count. Never re-freeze without the elicitation record. That is the
point: an agent that wrote the file cannot bless it.

Headless vs interactive: "full refusal on the interactive path" needs a
definition. Recommended: interactive = `_elicitation_ready(ctx)` returns
no reason. Then `begin_run` with a present non-counting file and no
`fresh` returns its normal reply plus `answers_file: {why_not, recover}`
as a WARN. It does not refuse the run start: a refusal at `begin_run`
would brick every run with a stray file. Reserve the refusal for (c): a
`fresh=true` re-freeze attempt without the person's yes is refused (dict
`{"refused": "RefreezeNeedsThePerson", ...}`, mirroring
`DropNeedsThePerson`). The reviewer judges whether that matches the
design's "full refusal".

Recovery action text (one home, used by both `begin_run` and
`answers_file_summary`): per `why_not` case, e.g. "changed since the run
began" → "ask the person to confirm the file as it is now: begin_run
fresh=true asks them to re-freeze". Put the mapping beside `why_not` in
`frozen.py` (e.g. `recovery(root)`), not in two places.

Tests (new file, e.g. `tests/test_answers_freeze_loud.py`):
1. File changed after freeze → `begin_run` reply names `why_not` plus the
   recovery action.
2. File counting → no `why_not` key.
3. An answer recorded from the file, then the file edited → the profile
   site carries `freeze_changed: true`; unedited → absent or false.
4. `fresh=true` with no elicitation (no ctx) → record unchanged, reply
   refused/declined with reason.
5. `fresh=true` with a yes (fake elicitation, as the `golden_approve` tests
   do) → record replaced, source `person`, the file now counts.
6. `fresh=true` with a no → record unchanged.

Risks / underspecified:
1. The profile-line site list (above). Largest judgment call.
2. The "records once" contract is load-bearing for the anti-agent design
   (`frozen.py:1-20`). F10(c) is the only path that replaces a record, and
   only with elicitation evidence. Pin that no other caller can replace it
   (a test calling `freeze` twice still keeps the first).
3. A pinned driver (`answers_file_summary` returns "pinned driver mode",
   `report.py:696`): leave driver mode untouched; say so.
4. `begin_run`'s reply keys grow, so exact-output sibling tests update.
5. Skill prose `first-look.md:466-467` "**No check**" changes; MUST pairing
   follows.

`Claim/Evidence:` none for (a)/(b) (WARN and flags refuse nothing).
C-MECH-3 for (c)'s refusal if the reviewer counts it as a gate; the
reviewer judges.

## F11. State compaction + owed-skip feed

Scope (design F11): (a) a `sim_compact` tool folds superseded sim-log
lines, keeping the live set plus a digest; the surfaced
`same-problem tuning memory` is capped to top-k by recency with a
spillover count. (b) Owed-skip feed: owed skips in `choices.jsonl` plus
lapsed settlements feed `next_sweep` as proposal-level due items with
rotating floor coverage; `propose_slices` surfaces due owed ids at the
next run's start.

This is the largest fix in the batch: two independent halves. Build them
as two commits (or two branches `work/dil-f11a-sim-compact`,
`work/dil-f11b-owed-feed`) so each is reviewable alone.

### F11a. SIM-log compaction

Files: `src/deixon_engine/guard/jit.py:1668-1880`. Path `sim_path` `:1689`,
read `_sim_lines` `:1761` (refuses a non-JSON line, `:1773`), live set
`_sim_live` `:1778` ("the entries no later entry supersedes"), append
`append_sim_entry` `:1811`, `sync_sim` `:1845`, `sim_entries` `:1862`,
`sim_surface` `:1868-1873`, `sim_selector_lines` `:1876`. State row
`layout.py:117`. User doc `docs/user-manual/what-deixon-stores.md:43-52`
("append-only ... Changing your mind is a new line that supersedes the old
one, not an edit"). Skill read point `skills/change-guard.md:47-49`.

Mechanics (recommended): `sim_compact(root)` writes, atomically (temp file
plus rename), the live lines in their original order plus one digest line
`{"kind": "compaction", "folded": N, "folded_sha256": <sha256 of the folded
lines' bytes in order>, "at": ...}`. The digest lets an audit prove what
was folded without keeping it. `_sim_lines`/`_sim_live` must skip the
digest line. The tool returns `{before_bytes, after_bytes, folded, live}`.

The biggest judgment call: compaction rewrites an "append-only" file the
user manual promises is never edited. Two options: (i) rewrite in place
and change the manual to say compaction is the one rewrite, person-run;
(ii) move folded lines to `sim-log.archive.jsonl` (a new `STATE_KINDS`
row) so nothing is lost. Recommended: (ii). It keeps the "never edited,
only superseded" audit property, and the live file still shrinks.
Flag it for the reviewer; the design says "keeping the live set plus a
digest", which fits either.

Cap: `sim_surface` lists every live id today (`:1873`). Add `k` (default
from policy if a knob exists, else a module constant, e.g. 10): the most
recent k by entry date, plus "and N more" when it spills. Keep the literal
`none` contract when empty (the change-guard skill quotes it). Recency
needs a date field: check `_sim_validate` (`:1784`) for the entry's date
key and use it; ties are broken by line order.

Tests: sim-log with superseded lines → compact keeps the live set plus the
digest, and the bytes shrink; live set before == after (ids equal); the
digest's folded count and sha256 match; compact is idempotent (a second run
folds 0); surface with more than k entries → k ids plus the spillover
count; `none` still printed when empty.

### F11b. Owed-skip feed

Grounding: owed skips are recorded by `choose_slices`
(`src/deixon_engine/survey/slices.py:3222`; `below_screen_reason` handling
`:3384-3440`; each owed proposal written as `skipped` with
`below_screen: true`, `:3632`; and a blanket record
`record["below_screen"] = {"reason", "count"}`, `:3671`). Settlements and
their lapse are a read-only view over `choices.jsonl`
(`src/deixon_engine/survey/refutations.py:1-45`; "one home per fact").
The lapse rule is in skill prose `skills/review-diff.md:118-120`.
`next_sweep` is module-level only (`src/deixon_engine/survey/report.py:790-808`,
ranking × `every_days` × `modules_per_sweep`). `propose_slices` is at
`server.py:4416`; `next_sweep_modules` at `server.py:5614`. The report's
existing `depth.owed` (`report.py:641`) is a different count (depth owed
in this run). Do not overload it.

Mechanics (recommended): a new read-only view `owed_due(root, run)` in
`survey/refutations.py` or a sibling module (one home: it reads
`choices.jsonl`, writes nothing). It returns proposal ids recorded as
owed (`below_screen: true`) in an earlier run and not chosen or screened
since, plus proposals whose settlement has lapsed. Rotating floor
coverage: of the due set, the oldest-owed first, at most the floor (5 per
track, `first-look.md:308-310`) per run, so the debt rotates instead of
the same 5 surfacing forever. `propose_slices` adds `owed_due: [...]` to
its reply. `next_sweep` (module-level) is left unchanged, and
`next_sweep_modules` gains an `owed_proposals` list beside its modules.
This is the design's "feed `next_sweep`" read as feeding the sweep's
output, not its module ranking. Flag that reading for the reviewer.

"Run N → due at run N+1": define the run boundary. Recommended: the
`begin_run` entry record (`refine/begin.py`, `entry.json`, F6 adds
`skill_sha_at_start` there), or each `choose_slices` record's position in
`choices.jsonl`. Pick the one that exists at build time, say which, and
pin it in the test.

Tests (new file, e.g. `tests/test_owed_feed.py`): an owed skip recorded
in run N → `propose_slices` in run N+1 lists it in `owed_due`; chosen in
run N+1 → gone at N+2; more than the floor owed → at most the floor per
run, and the next run gets the next oldest (rotation); a lapsed
settlement → due; a still-settled one → not due.

Risks / underspecified (F11):
1. F11a's append-only promise (above): the largest judgment call.
2. F11b's "feed `next_sweep`" reading (sweep output, not module ranking).
3. The run-boundary definition for "N+1".
4. `refutations.py` says "Nothing is written by this module": keep the
   owed view read-only, or put it in a new module.
5. User manual (`what-deixon-stores.md`) and skill prose
   (`first-look.md:318-323`, `review-diff.md:118-120`,
   `change-guard.md:47-49`) need updates; skill SHA pins follow.

`Claim/Evidence:` none (no refusal: compaction and a due-list refuse
nothing), unless the reviewer rules otherwise.

## Underspecified in the design (consolidated)

F9: what the content key hashes (prep recommends a projection excluding
`status`/`acceptance`, because `accept_intent_item` rewrites the file);
whether a `done: false` refine run counts (prep recommends yes); whether
the pre-push hook sees it (prep recommends a warn line only). F10: the
verdict-profile-line site list (largest judgment call); the meaning of
"full refusal on the interactive path" (prep recommends WARN at
`begin_run`, refusal only for an unconfirmed re-freeze); the recovery-text
home. F11a: rewrite vs archive (prep recommends archive); the recency key
for the top-k cap. F11b: feed the sweep's output, not its ranking; the
run boundary for N+1. Claim trailers for all three as recommended above.

## Order and size

Build order: F9, F10, F11a, F11b. F9 and F10 both touch `server.py`
(different functions) and the skill files. Build them serially on one
worker, or rebase the second on the first after it lands. F11a and F11b
are independent of each other and of F9/F10 except `server.py` registration
lines for the new `sim_compact` tool and the `propose_slices` reply.
Expected new test files: 4 (`test_intent_gate.py`,
`test_answers_freeze_loud.py`, a sim-compact test, `test_owed_feed.py`).
New refusals: 1 raised class (`IntentUnrefined`) plus 1 dict refusal
(`RefreezeNeedsThePerson`).
