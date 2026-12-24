# Dilution F13–F19 batch prep (worker brief)

Prep branch only: this file never lands on `main`. Each fix is built on its
own branch (`work/dil-f13-<slug>` … `work/dil-f19-<slug>`) cut from
`origin/main` at build time, after the F6–F8 and F9–F11 batches have landed. A
fresh worker implements from this file alone; "design" below means the
dilution fix design's F13–F19 rows (`prep-dil-fixdesign.md` on
`work/dil-fixdesign-prep` @ `6c1554a`, lines 341–450), plus its §2
stickiness rows and §3 non-goals where they touch these fixes.

Scope source: the full-0.8.0 ruling (owner, 2026-12-23) puts every
identified gap in 0.8.0, "fixed + fixtured (both polarities) + reviewed +
landed", nothing deferred without a new ruling. This is the last batch:
F13, F14, F15, F16, F17a, F17b, F18, F19a, F19b.

Base verified at `origin/main 1139b29e5303a7c42d89611238f65b01d7dc2081`
(F7 is the tip; F2, F4, F12 and F7 are on `main`; F1, F5, F6, F8, F9, F10,
F11 are not). All `path:line` cites are at that base. They will drift: F6
(`refine/begin.py`, `entry.json`), F8 (`review/prose.py`, the approve gate),
F9 (`server.py` `gate_change`), F10 (`server.py` `begin_run`,
`refine/frozen.py`) and F11 (`survey/slices.py`, `server.py`
`propose_slices`) all touch files this batch touches, and F1 rewrites
`first-look.md` and `refine-requirements.md`. Re-check every line on your
branch; when a cite no longer matches, search for the quoted text.

Where the design's own cites drifted before this base, the corrected line is
given below with "(design: …)".

Build conventions (same as the F1/F2/F4/F5/F12 batches): `python3 -m pytest`
(4 workers, `-n0` serial), with `PYTHONPATH=src`. Run the targeted suites
first and the full suite before review. Every new `Refusal` subclass raised
from a function ships its Rule 2 negative test: a test calling that function
inside `pytest.raises` (`tests/test_rules.py:78-82`). A skill-text change
updates the skill SHA pins (`tests/test_mcp_skills.py:130-143`,
`SKILL_PINS`) and must satisfy
`tests/test_rules.py::test_every_skill_must_is_paired_or_exempt`
(`MUST_PAIRINGS` at `tests/test_rules.py:167`; the unit count
`SKILL_MUST_UNIT_COUNT = 64` at `:311` moves when a MUST unit is added or
removed). A new done-gate reason producer is registered in the hatch audit
(`tests/test_done_gates_hatches.py:405-442`, `TABLE` and
`test_every_reason_producer_is_audited`). A new question kind is added to
`QUESTION_KINDS` and `ORIGINS` (`src/deixon_engine/refine/analysis.py:354-370`):
`ask_user` refuses any kind not in that tuple (`server.py:2963`). Commits
end with `Co-Authored-By: AI coding agent` and a `Claim/Evidence:` trailer
(per-fix recommendation below; the reviewer judges). No machine paths or
private addresses anywhere (leak check). New tests live in `tests/`, named
by component (Rule 10). Sibling exact-output tests will learn new reply
keys (F1's follow-up pattern): update them, don't narrow the suite.

Every "grounding finding" below is a place where the design, built as
written, would misbehave, or where the mechanism it cites is missing or
already present. Each carries a recommended resolution, which is for the
reviewer as designed here, not in the design.

## F13. Requirement-edit tracking

Scope (design F13): `requirements-seen.json` gains a per-sentence digest
beside the seen text. A digest change with no linked answered question is a
`requirement-edited` reason carrying the exact confirming `ask_user` call,
mirroring `requirement-removed`.

Files:
- `src/deixon_engine/refine/ledger.py`: module docstring `:1-17` (the
  sentence "Edits to a requirement's text are not checked" is `:15-16`, and
  F13 makes it false: rewrite it); `seen` `:50-61`; `question` `:64-72`;
  `removed` `:75-78`; `done_reasons` `:81-94`; `check` `:97-100`.
- Callers of `check`: `refine/done.py:19,40` (`tla_reasons`),
  `server.py:3774-3778` (`refine_done`), `server.py:5800-5804`
  (`done_check`), `workflow/resolution.py:64` (`workflow_done`). Caller of
  `seen` alone: `server.py:3345-3346` (`analyse_behaviour` with `root`).
- Question records: `refine/questions.py:101-114` (`Question` has
  `requirement_ids` and `answered_at`); `question_id` `:117-118` (fixed by
  kind and text).
- Kind registry: `refine/analysis.py:354-370`.
- Skill prose: `skills/refine-requirements.md:94-95` (step 5b, "**No
  check**: edits are agent actions"), `:98-99` (step 6, edit the
  requirement to match each answer; design cite correct), `:167-169` (the
  removal paragraph; add the edit sentence beside it).

Grounding finding 1 (the baseline never moves). `seen` records an id only
when the document's record lacks it (`ledger.py:54`); the stored sentence is
the first one ever seen and is never updated. A digest compared against that
record, as the design reads, has two failure modes. (a) After one linked
answer for R1, every later rewording of R1 is still "changed from first
seen", and the old answer clears it forever: one answer licenses unlimited
future edits. (b) If the build instead rewrites the stored sentence on each
clear, `removed` and `question` change too: the removal question quotes the
stored sentence, and its id is fixed by its text (`ledger.py:13`, `:69`),
so a removal the person already answered would re-open under a new id.
Recommended: change each record value from a string to
`{"sentence": <first seen, unchanged>, "digest": <current accepted digest>, "since": <time accepted>}`.
`removed`/`question` keep reading `sentence`. A digest that differs from
`digest` is an edit; it clears only on an answered question whose
`requirement_ids` contains the id and whose `answered_at` is later than
`since`; when it clears, the gate moves `digest` and `since` forward. Read
an old string value as `{"sentence": s, "digest": digest(s), "since": 0}`
so existing stores keep working without a migration step.

Grounding finding 2 (`analyse_behaviour` would launder edits).
`analyse_behaviour` calls `seen` directly (`server.py:3345-3346`) without
the reason check. If the digest update lives in `seen`, an agent that calls
`analyse_behaviour` after an edit re-baselines it and the next gate sees
nothing. Recommended: `seen` only adds new ids (as today) and never touches
`digest`; the digest moves only inside the gate path, and only through the
cleared-by-answer branch.

Grounding finding 3 (reason lands under the wrong key in `workflow_done`).
`workflow_done` reports the ledger's reasons under `removed`
(`workflow/resolution.py:64`, and the `"removed"` key of its result). An
edit reason there would be labelled as a removal. Recommended: keep the edit
check in `ledger.py` but return it from a second function
(`edited_reasons`), add it to `check`'s result for `tla_reasons`,
`refine_done` and `done_check`, and give `workflow_done` a separate
`edited` key. Register the producer in the hatch `TABLE`
(`tests/test_done_gates_hatches.py:413`, the `refine/ledger.py` row:
`appends: 2` today) and extend `test_every_reason_producer_is_audited`
(`:428-429`) to count it.

Digest: whitespace-collapsed sha256, as `content_sha`
(`workflow/active.py:58-63`) does for files, so a reflow is not an edit.

Question: kind `requirement-edited`, text quoting the old and new sentence
cut to fit the form (`question` `:64-72` shows the cut ladder), choices
e.g. `["Yes, use the new wording", "No, put the old wording back"]`. On No,
the reason holds and says to restore the old sentence (mirror `:91-93`).
Add the kind to `QUESTION_KINDS` and `ORIGINS` ("requirements ledger").

What counts as "linked": any answered question, of any kind, whose
`requirement_ids` names the id and whose `answered_at` is after `since`.
That fits step 6 (edits follow answers). It also means the removal
question for R1 answered "No, keep it" licenses the restore-with-edits the
removal reason asks for (`ledger.py:92-93`, "as it was or as they said"),
which is the intended flow.

Tests (extend `tests/test_refine_ledger.py`; its docstring list `:1-10`
grows an item):
1. Gate reads R1; R1's text is edited; no answer → `requirement-edited`
   reason with the exact call (Rule 2 analogue: a reason, not a raise).
2. Same, with an answered question naming R1 after the edit → clear.
3. An answer older than `since` → still held.
4. After a clear, a second edit → held again (finding 1a).
5. Whitespace-only reflow → clear.
6. `analyse_behaviour` with `root` after an edit, then a gate → still held
   (finding 2).
7. A removal question answered before the edit → its id unchanged after the
   edit clears (finding 1b).
8. Old string-valued store → read, no crash, no false reason.
9. Answer "No, put the old wording back" → held, reason says restore.

Risks / underspecified:
1. Blast radius: any existing test that runs a gate, edits a requirement and
   runs a gate again expecting `done` now gets a reason. Find them with
   `rg -l "refine_done|done_check|tla_reasons|workflow_done" tests` and fix
   the fixtures (answer first), not the gate.
2. Drafting before the first gate is free (no record yet). Say so in the
   skill line; it matches `ledger.py:15-16`'s "normal path".
3. Typo fixes become one question each. That is the design's cost; the
   reviewer may want a batch form (one question naming several ids). Not in
   the design: flag only.
4. Skill MUST pairing: step 5b/6 prose changes from "**no check**" to
   "**checked**" for the edit; pin update follows.

New refusals: none (a reason, not a raise). Rule 2 still binds if the
build adds a `LedgerRefused` for an unreadable store.

`Claim/Evidence:` C-MECH-3 (a done-gate that holds), unless the reviewer
rules otherwise.

## F14. Resume block

Scope (design F14): enrich the `begin_run` returning reply into a
where-you-are block: entry, stage plus next owed action, pending drift,
unread guard reports, pending handoffs.

Files:
- `begin_run` at `server.py:3215-3260`; the returning branch is
  `:3226-3230` (design cite correct). `freeze(root)` runs first (`:3225`).
- `run_state` at `refine/begin.py:103-119` (three values: questions asked,
  answered, answers file present). `read_entry` `:209-219`.
- Pending drift: `review/drift_queue.py:88` (`pending`).
- Guard reports: `report_dir` at `guard/hook.py:315-316`
  (`<git dir>/deixon-guard/`); `<sha12>.txt`, `<sha12>.queued.txt`,
  `latest.txt` (`hook.py:67-73`, `skills/change-guard.md:11,20`).
- F7 handoffs: landed at this base; `review/handoffs.py:160` (`pending`).
- Unreported reviews (the F2 stickiness row asks for this count here):
  `review/report.py` `unpassed`, used at `workflow/resolution.py:85-89`.

Grounding finding 1 (`read_entry` raises). `read_entry` refuses a
malformed `entry.json` with `StateTreeRefused` (`begin.py:211-218`); it
never returns None for a bad file. A resume block that calls it bare turns a
corrupt entry into a crashed `begin_run`. Recommended: catch the refusal and
show `entry: unreadable (<reason>)` in the block; never raise from the
returning branch.

Grounding finding 2 (the next owed action cannot come from `refine_done`).
The design takes "stage plus next owed action from `refine_done` /
`workflow_done` reasons". `refine_done` needs a module, cfg and
requirements path; `begin_run` has only `root`. No "stage" is recorded
anywhere: `entry.json` holds goal, entry, skill and time (`begin.py:201`).
`workflow_done` takes only `root`, but it raises `WorkflowRefused` in most
states (`resolution.py:70-95`). Recommended: (a) "stage" is the entry plus
whether a specs-R is active (`load_active`); (b) when a specs-R is active,
run the requirements gate on its recorded paths (`active.json` holds
`module`, `cfg`, `requirements`, `active.py:27-28`) via `tla_reasons`, and
show the first reason; (c) otherwise call `workflow_done` and show its
refusal text as the next action. Cap reasons shown at 3 plus a count.
Mind the cost: `tla_reasons` runs the analysis, which can take checker
time. If that is too slow for a returning reply, show only the cheap
counters (pending drift, unpassed reviews, handoffs, open questions) and
name the gate to call. The reviewer picks; the prep recommends the cheap
form, because `begin_run` should never spend checker time.

Grounding finding 3 (nothing marks a guard report read). No tool reads
guard reports: the agent opens `latest.txt` itself (`change-guard.md:11`).
So the design's "newer than a last-read marker" has no read event to set
the marker. Recommended: the marker is set by the resume block itself
(`guard-seen.json`, new `STATE_KINDS` row in `layout.py`, writer
`refine/begin.py`): a report is "unread" when its mtime is newer than the
last block that listed it. The block lists them once, then they are shown
as read. Pin that definition in the test and the skill line.

Root vs repository: `report_dir` takes a repository path and falls back to
`<root>/.git/deixon-guard` outside git (`hook.py:315-316`). Call it with
`root`, and treat a missing directory as "none".

Reply shape (recommended): `{"status": "returning", **state, "resume":
{"entry": ..., "specs_r_active": bool, "next": [...], "drift_pending": N,
"reviews_unreported": N, "handoffs_pending": N, "guard_unread": [sha12,
...]}, "hint": ...}`. Each list empty or 0 reads "none" in a `summary`
string, as the design's negative test asks.

Tests (new file, e.g. `tests/test_begin_resume.py`):
1. Fixture with one pending drift record and one unread guard report → the
   block lists both.
2. Clean state → `summary` reads "none".
3. A second `begin_run` → the same guard report is no longer unread.
4. Malformed `entry.json` → reply returns, block says unreadable.
5. An unpassed review → counted (F2 stickiness row).
6. A pending F7 handoff → counted.

Risks / underspecified:
1. Finding 2's reading: the largest judgment call.
2. `begin_run`'s returning reply keys grow; exact-output sibling tests
   update (`rg -n '"returning"' tests`).
3. F10 also edits `begin_run` (answers-file `why_not` on the same reply).
   Build F14 after F10 lands and keep both keys.
4. F6 adds `skill_sha_at_start` to `entry.json`; the block can show it,
   but must not depend on it (older records lack it).
5. Skill prose: `skills/start.md` (begin-run section) and
   `skills/first-look.md` describe what a returning run reads; one sentence
   each, pins follow.

New refusals: none.

`Claim/Evidence:` none (a report, not a gate), unless the reviewer rules
otherwise.

## F15. Assumption-debt surfacing

Scope (design F15): every final report appends an "assumption debt" list
(the unsure or deferred answers verdicts rest on) plus the one-command
refine loop; presence pinned by `check_report_draft`.

Files:
- `skills/refine-requirements.md:58` (deferred NFR dimension passes the
  done-gate; design cite correct).
- `skills/first-look.md:433-440` (the refine-after-blanket loop; design:
  `:434-440`).
- `refine/nfr.py`: `is_deferred` `:133-135`; `done_reasons` `:138-163`
  (skips deferred dimensions: it does not list them, so it is not the
  source of the debt list).
- Unsure answers: `deploy/model.py:291` (`DeploymentModel.unsure(dim)`);
  "(person unsure)" labels in `confirm.py:6637,6651,9621` and
  `survey/census.py:1211-1271`.
- Finding records carry `assumptions` and `depends_on` from the
  confirmation (`repro.py:2655-2657`).
- `review/prose.py:29-36` (`check_draft`; design cite correct); tool
  `check_report_draft` at `server.py:2529-2537`.

Grounding finding 1 (the caller chooses `must_contain`). `check_draft`
verifies only the phrases the caller passes (`prose.py:39-41`); `kind` is a
free string. An agent that leaves the debt list out of the draft also
leaves it out of `must_contain`, and the draft passes. The design's
negative test ("draft omitting the debt list while unsure-backed findings
exist → fails on `must_contain`") only holds if the test itself passes the
phrase, which proves nothing about the agent. Recommended: `check_draft`
derives the debt itself for report kinds `first-look`, `review` and
`refine` (list the kinds in one tuple in `prose.py`): it computes the debt
items from state (below) and adds a reason per item the draft does not
name, whatever `must_contain` holds. Caller-supplied `must_contain` stays
as is.

Grounding finding 2 (nothing consumes a draft pass). `prose.py:8-9`: "A
pass is recorded in `drafts.jsonl` (an audit trail: no blessing consumes it
yet)". An agent that never submits the draft skips F15 entirely. F8c (in
flight) adds `drafts_unsubmitted` to the E0 approve gate only. Recommended:
F15 reuses F8c's consumer and extends it to the first-look and E3 report
paths (`workflow_done`'s E3 branch, `resolution.py:91-94`), so a run with
debt items cannot finish without a passing draft that names them. If the
reviewer rules that out of F15's scope, the claim must say "checked when
submitted", not "every final report".

Grounding finding 3 (no single debt source). Deferred NFR dimensions live
in the deployment store; unsure answers live in the deployment model and
in finding records' `assumptions` strings. Recommended: one read-only
function `assumption_debt(root, service, profile) -> list[dict]` (new, in
`refine/nfr.py` or a new `review/debt.py`) returning `{subject, answer:
"deferred"|"unsure", reason, findings: [...]}`. Unsure-backed findings are
those whose `assumptions` contain "person unsure". Match by subject name,
not by phrase, so the draft may word it freely: the draft must name each
subject (dimension or question) once.

Refine loop: the per-question tools (`ask_deployment_question`,
`answer_question`) by name; the debt item carries the exact call, as
`requirement-removed` does.

Tests (new file, e.g. `tests/test_assumption_debt.py`):
1. One unsure-backed finding, draft omits it, `must_contain` empty →
   draft fails (finding 1).
2. Same draft naming the subject → passes.
3. A deferred NFR dimension → listed; once answered → gone.
4. No debt → the check adds nothing (control).
5. The consumer (finding 2): a run with debt and no passing draft → held.

Risks / underspecified:
1. Finding 2's scope: the largest judgment call; it couples F15 to F8c.
   Build F15 after F8 lands.
2. Matching a "named" subject in prose: recommend the subject's exact
   dimension or question id, plus the person-facing label; pin both.
3. F5 (claim floor, not yet on `main`) also edits `prose.py`. Rebase.
4. Skill prose: `first-look.md:433-440`, `refine-requirements.md:58` and
   the reporting sections need the debt-list sentence and "**checked**";
   MUST pairing and pins follow.

New refusals: none in `check_draft` (it returns reasons). If the consumer
in finding 2 raises (e.g. `WorkflowRefused` from the E3 branch), its Rule 2
test calls `workflow_done` inside `pytest.raises`.

`Claim/Evidence:` C-MECH-3 only if finding 2's consumer lands; otherwise
none. The reviewer judges.

## F16. Tool-built subagent briefs

Scope (design F16): a `slice_reader_brief` tool, modelled on `brief()`,
emits only whitelisted proposal fields; `choose_slices` refuses a screened
verdict with no brief id; the id binds the proposals and their content.

Files:
- Skill: `skills/first-look.md:254-256` ("On a full read" `:254`; give
  subagents `why`, state, functions, writers, contexts and the tree, and
  "Never give them its rank, score or signals", `:255-256`, design cite
  correct); the 10% second-read rule
  `:262-263`.
- `brief()` at `refine/readings.py:224-338` (design: `:205-319`); nonce and
  canary minted `:244-246`; brief lookup `_brief` `:341-352` (design:
  `:322-335`); module docstring `:25-28` (what the nonce and canary prove).
- `choose_slices` tool `server.py:4455-4480`; engine
  `survey/slices.py:3222`; screened-verdict parsing `:3329-3345`; the
  second-read refusal `:3393-3402` (`SECOND_READ_SHARE = 0.10`, `:2823`);
  the record's `code_hashes` `:3643-3644`; proposal `code_hash` field
  `:677`.
- `propose_slices` `server.py:4416` (the source of the proposal fields).

Grounding finding 1 (the content hash exists). Each proposal already
carries `code_hash`, and the choice record stores it per screened id
(`slices.py:3643-3644`). Recommended: the brief id binds the sorted
proposal ids plus their `code_hash` values; do not add a second hash.

Grounding finding 2 (what the check can prove). The agent still writes the
subagent's prompt and can paste rank into it, and it can copy the brief id
into a verdict without spawning anyone. `readings.py:338` already says
"Freshness is not checked; a leaked canary is." So F16 proves: every
screened verdict cites a brief the tool built, and that brief carried no
rank, score or signals. It does not prove the subagent saw only the brief.
Recommended: put a canary in the slice brief too (same `_CANARY_RULE`), and
have the verdict carry the reader's echoed canary field, refused when it
holds the run's canary (the existing forked-reader signal). State the
proven scope in the skill and the claim row; do not claim rank-hiding.

Grounding finding 3 (fixture blast radius). 139 `screened=` call sites in
13 test files pass verdicts without a brief id. Refusing every screened
verdict without one breaks all of them. The skill's subagent rule is
written for the full read ("On a full read", `first-look.md:254`).
Recommended: require the brief id on a full read (`screen_slices: all`)
only, and on the budgeted screen record it when present. Update the
full-read fixtures through one test helper that mints a brief. The reviewer
judges whether the budgeted screen also needs it; if yes, the helper covers
the other sites.

Grounding finding 4 (second reads). The 10% second read must come from a
different reader (`first-look.md:262-263`). Recommended: `second` carries
its own brief id, refused when equal to the first verdict's.

Brief record: append to `briefs.jsonl` (the existing state file of
`readings.py`, `_append` `:72`) with `kind: "slice"`, or a new
`slice-briefs.jsonl` row in `STATE_KINDS`. Recommend the existing file:
`_brief` already looks up by nonce and kind.

Whitelist: `why`, `state`, `functions`, `writers`, `contexts`, the tree
path, the proposal id. Pin it as a module constant and test that the brief
output's keys are a subset; a test adds `rank` to a proposal and checks the
brief drops it.

New refusal: `SliceChoiceRefused` already exists (`slices.py:3140-3182`
raise sites), so the no-brief-id and same-reader cases raise it from
`choose_slices`; Rule 2 is already bound to that function, but add a
`pytest.raises(SliceChoiceRefused)` test per new case. If the brief tool
gets its own refusal (unknown proposal id), name it `SliceBriefRefused` and
test `slice_reader_brief`'s engine function inside `pytest.raises`.

Tests (new file, e.g. `tests/test_slice_briefs.py`):
1. Full read, verdict with no brief id → refused.
2. Verdict citing a brief that does not cover that proposal → refused.
3. Proposal `code_hash` changed since the brief → refused.
4. Brief output keys ⊆ whitelist; `rank`, `score`, `signals` absent even
   when present on the proposal.
5. Second read with the first reader's brief id → refused.
6. Valid briefs → accepted (control).
7. Reader echoes the run's canary → refused.

Risks / underspecified:
1. Finding 3's scope (full read only, or both screens).
2. Batch size: "at most 20 proposals each" (`first-look.md:254`). Refuse a
   brief for more than 20.
3. F11b also edits `choose_slices`/`propose_slices`; rebase.
4. Skill MUST pairing: the "Never give them" sentence gains
   "**checked**: the brief carries none; verdicts cite it". Pins follow.

`Claim/Evidence:` C-MECH-3 (`choose_slices` refuses), with the scope of
finding 2 in the wording.

## F17a. Corrupt active marker visible

Scope (design F17a): keep the quiet skip on the hook path (exit 0), but
name a corrupt `active.json` in `workflow_done` and the F14 resume block,
through a corruption probe beside `load_active`.

Files: `workflow/active.py:37-46` (`load_active` returns None on unreadable
JSON and on a JSON object without `module`/`cfg`); `workflow_done` at
`workflow/resolution.py:58-95`; callers of `load_active`:
`workflow/hook.py:55` (the check-in hook), `workflow/binding.py:237`,
`elicitations.py:197`, `workflow/waivers.py:26,45`,
`workflow/archive.py:32`, `workflow/drift.py:399`, `workflow/carry.py:359`.

Grounding finding 1 (E3 passes silently today). In `workflow_done`, a None
from `load_active` with entry E3 returns `done: True` (`resolution.py:90-94`).
So an E3 run whose `active.json` is corrupt completes with no drift check
and no word, which is worse than the design's "skips quietly". On any other
entry the refusal says "no active specs-R: hand off (S2) before completing
(S4)" (`:95`), which sends the agent to re-run the hand-off instead of
repairing the marker. Recommended: `active_state(root) -> "absent" |
"active" | "corrupt"` in `active.py` (the file exists and `load_active` is
None → corrupt). `workflow_done` raises `WorkflowRefused` naming the file
and "repair or remove it" when corrupt, on every entry including E3. The
hook keeps calling `load_active` unchanged.

The design says "visible warning", not refusal. A warning on a done-gate
that otherwise returns `done: True` is the dilution this batch exists to
close; the prep recommends the refusal and flags it for the reviewer.

Tests (new file, e.g. `tests/test_active_marker.py`):
1. Corrupt `active.json` (bad JSON) → `workflow_done` refuses naming it
   (Rule 2: inside `pytest.raises(WorkflowRefused)`).
2. Valid JSON without `module` → same.
3. E3 entry plus corrupt marker → refused, not `done: True` (finding 1).
4. Hook run with a corrupt marker → exit 0, no output change.
5. Absent marker → today's behaviour unchanged (both entries).
6. F14 block names the corrupt marker.

Risks: other `load_active` callers (list above) keep the quiet None; say
so in the change. Skill: `skills/workflow.md` gains one line. No new
`Refusal` class.

`Claim/Evidence:` C-MECH-3, unless the reviewer keeps the warning form.

## F17b. Stale grounded context

Scope (design F17b): record a content hash of each `@grounded` target at
`check_grounding`; `refine_done` lists "stale context" when a hash moved.

Files:
- Skill: `skills/refine-requirements.md:206-208` ("stated by the person,
  not checked against the code"; design: `:209-211`), `:209-216`
  (grounding; design: `:212-214`, `:212-219`).
- `check_grounding` tool `server.py:3457-3477`; engine
  `workflow/grounding.py:152`; interface resolution `_interfaces` `:29-38`
  (`.deixon/interfaces/<bundle>/*.tla`); accepted goldens `_accepted`
  `:41`; prose targets `_prose_targets` `:51`.
- Registry-routed interfaces: `layout.py:250,272,359-391` (an interface
  may resolve into a configured registry, versioned by digest).
- `content_sha` `workflow/active.py:58-63`.

Grounding finding 1 (`check_grounding` records nothing). It writes only the
composed spec and cfg for the golden re-check (`_golden_auto`,
`grounding.py:93-129`, writes at `:116-117`). The record the
stale check reads does not exist yet. F17b therefore has two parts: (1)
`check_grounding` appends a record per target; (2) the done-gates read it.
New `STATE_KINDS` row (e.g. `grounded.json`, writer
`workflow/grounding.py`), modelled on the `requirements-seen.json` row
(`layout.py:98`).

Grounding finding 2 (what moves the hash). Targets are published interface
specs and accepted golden properties, not code. A code change that nobody
re-publishes leaves the interface file, and its hash, unchanged; the
reason fires when an interface is re-published or a golden re-approved. So
F17b catches "the contract you grounded on changed", not "the code
drifted". Recommended: hash the resolved interface `.tla` with
`content_sha`; for a golden, hash the accepted property record; for a
registry-routed interface, record the digest already in its version path
instead of re-hashing. State the scope in the skill line. Ungrounded
context sentences stay "assumed" (shown, not checked), as today.

Grounding finding 3 (gate parity). F4 pinned `tla_reasons` equal to
`refine_done` (`refine/done.py:6-7`). Add the stale-context reason to
`tla_reasons`, `refine_done` and `done_check` together, and register it in
the hatch `TABLE`.

Record key: the requirements document path (as the ledger keys,
`ledger.py:37-42`), plus the feature spec for spec-side markers, so
`refine_done(requirements=...)` can find it.

Tests (new file, e.g. `tests/test_grounding_stale.py`):
1. `check_grounding` then the interface file edited → `refine_done` lists
   stale context naming the target.
2. Unedited → no reason.
3. Whitespace-only reformat → no reason.
4. Re-run `check_grounding` after the edit → clear.
5. Parity: `tla_reasons` equals `refine_done` on the stale fixture.

Risks: `check_grounding` runs checks; a refusal mid-way must not write a
partial record (write once, at the end, only on success). Skill prose
`:206-216` changes; pins follow. No new `Refusal` class.

`Claim/Evidence:` C-MECH-3 (a done-gate reason).

## F18. Baseline-age line

Scope (design F18): the census writer records the head sha beside the
cache; `first_look_report` gains "census and slices as of <commit>, N
commits ago".

Files:
- `docs/user-manual/what-deixon-stores.md:22,56` (cache rebuildable;
  design cite correct).
- `first_look` at `survey/report.py:384-421` (census computed in the call);
  check cache `_load_cache`/`_save_cache` `:243-259`, `CACHE_VERSION = "1"`
  `:239`, file `first_look_checks.json`.
- Ancestry helper: `review/golden.py:133-157` (`ancestry(ref, root,
  head_sha)` returns `current`/`behind` with a count/`unrelated`/
  `unverified`); the `rev-list --count` line is `:156` (design cite
  correct).
- Chosen slices: `survey/slices.py` record `:3638-3650`
  (`.deixon/slices/<id>.yaml` per chosen slice).

Grounding finding 1 (the census has no age). `first_look` rebuilds the
census from the tree on every call (`report.py:403-421`); only
`shared-census.json` (`layout.py:97`) persists. A "census as of" line would
always read 0 commits. The check cache is keyed by spec and cfg content
(`report.py:40-44`), so a cached verdict is valid for its content at any
commit. What does age is the chosen slices: specs modelled from code at an
earlier run. Recommended: `choose_slices` records `head` (the `rev-parse
HEAD` sha, or null outside git) in its record; `first_look_report` gains
`baseline: {slices_as_of, state, commits_behind}` from `ancestry()`, and a
line "slices chosen at <sha12>, N commits ago" (or "on another lineage",
or "commit unknown"). Use `ancestry()`, not a second `rev-list` call.

Grounding finding 2 (dirty trees). `rev-parse HEAD` ignores uncommitted
changes. Recommend the line say "plus uncommitted changes" when `git status
--porcelain` is non-empty, or state that it counts commits only. Reviewer
picks.

Tests (new file, e.g. `tests/test_baseline_age.py`): a fixture repository
with slices chosen at commit 1 and 50 more commits → "50 commits ago"; at
head → "0 commits ago" (or "current"); outside git → "commit unknown"; a
record from before F18 (no `head`) → "commit unknown", no crash.

Risks: `first_look` result keys grow; exact-output tests update. If the
cache file gains a key, bump `CACHE_VERSION` only if the key changes cache
validity (it should not). Skill: `first-look.md` report order section names
the line; pins follow. No new `Refusal`.

`Claim/Evidence:` none (a report line).

## F19. Bot-team provenance and envelope round binding

Scope (design F19): (a) per-run decision counts by channel; (b) the
envelope payload gains a round, bound by the signature; consumers refuse an
envelope whose round is not newer than the last consumed round.

Files:
- `driver/envelope.py`: docstring `:1-22`; `canonical` `:42-43` (signs the
  whole payload; design `:42-44`); `validate_payload` `:77-120` (refuses
  unknown top-level sections, `:80-83`; `driver` must be an object with an
  `id`, `:84-86`); `load_envelope` `:124-146`; `envelope_info`
  `:149-171`; `driver_provenance` `:245-260`.
- `driver/backing.py`: `payload_digest` `:46`, `archive` `:55`,
  `archived_payload` `:69`, `audit` `:190`.
- `driver/decisions.py` (consumers; `require_golden_backed` is called at
  `server.py:2764-2767`).
- `_record_driver_free_answer` is defined at `server.py:1072-1081`; the
  design's `:3243` is its call site in `begin_run`.
- Channels on record: `QuestionLog.record_answer(via=...)`
  (`refine/questions.py:201-220`); values in use are `elicitation`,
  `driver-envelope`, `answers-file` (`server.py:1081,1295,3014,3278`),
  plus scenario acceptances (`server.py:3694-3723`), deployment answers
  (`server.py:1232,1278,4089,4107`) and golden decisions
  (`{"via": "driver"}`, `server.py:2445,2693`).
- `elicitations.py:47-50` is the `KINDS` tuple, not records (design cite
  drifted); the asked-records file is `asked.jsonl` (`elicitations.py:10,65`).
- `deploy/answers.py:256` (`_sha256` provenance; design cite correct);
  `refine/frozen.py:95-101` (`late`; design cite correct).

Grounding finding 1 (every re-read is a replay). The envelope is one
standing file, `driver.json`, and `load_envelope` is called from 11 places
(`rg -n "load_envelope\(" src`); one run reads the same envelope many
times. "Refuse an envelope whose round is not newer than the last consumed
round", built as written, refuses the second read of a legitimate round.
The design's negative test ("same round twice → `DriverRefused`") would
then pass for the wrong reason. Recommended: record consumed rounds as
`{round, digest}` in a new state file (`driver-rounds.jsonl`, `STATE_KINDS`
row, writer `driver/envelope.py`), and refuse: (i) a round lower than the
highest consumed; (ii) the same round with a different payload digest (two
signed payloads claiming one round). The same round with the same digest
is a re-read and passes. The negative tests become "older round →
refused" and "same round, different payload → refused", plus a control
"same envelope read twice → accepted".

Grounding finding 2 (where the round lives). `validate_payload` refuses
unknown top-level sections (`envelope.py:80-83`). Recommended:
`payload.driver.round` (an integer ≥ 1), which validation already allows;
validate it is an int when present. An envelope without a round: refuse
once any round has been consumed in this root (a bot cannot drop the round
to escape the check); accept when none has, so existing envelopes keep
working. Pin both.

Grounding finding 3 (what "for that question set" means). The design keys
the last round "for that question set"; nothing defines a set. Recommended:
key per root (one driver per root, `payload.driver.id` recorded with the
round, a different driver id refused while the first one's rounds stand).
Flag for the reviewer.

Grounding finding 4 (counts in `workflow_done` reach few runs).
`workflow_done` is the E2/E3 gate and raises in most states
(`resolution.py:70-95`); a bot-team E0 or E1 run never reaches it. Recommended:
one read-only function `decision_channels(root, since)` counting decisions
by `via` across the four stores above, with `since` the run start
(`entry.json` `at`, `begin.py:201`). Show it in `workflow_done`'s result,
in `envelope_info` (the framework loop reads it), and in the F14 block.

Where the round check runs: inside `load_envelope`, after signature
verification, so every consumer gets it; it raises `DriverRefused` (an
existing class). Recording a round consumed: on the first successful load
of a new round.

Tests (new file, e.g. `tests/test_envelope_rounds.py`):
1. Round 2 consumed, then a signed round-1 envelope → `DriverRefused`
   (Rule 2: `load_envelope` inside `pytest.raises`).
2. Round 2 consumed, then a different payload also signed round 2 →
   refused.
3. Same envelope loaded twice → accepted.
4. No round, none consumed → accepted; no round after round 1 consumed →
   refused.
5. Round as a string → refused by `validate_payload`.
6. Mixed-channel fixture (one elicitation answer, one envelope answer, one
   answers-file answer) → counts 1/1/1 by channel; answers before the run
   start → not counted.

Risks / underspecified:
1. Finding 1's definition: the largest judgment call.
2. `load_envelope` writing state: today it writes only under a pinned
   driver (`archive`, `envelope.py:144-146`). A write on the read path is a
   new behaviour; keep it append-only and outside review mode (`state_path`
   reads the base's file in a review, `envelope.py:47`): in a review,
   check rounds without recording.
3. The bot-team skill (`skills/bot-team.md`) tells the driver how to
   sign; it must now say "increase `driver.round` each round". Pin update.
4. Existing envelope tests sign payloads without a round; finding 2's
   "accept when none consumed" keeps them green. Do not add rounds to them.

New refusals: none new as classes (`DriverRefused` is reused); two new
raise sites in `load_envelope` (or a helper it calls), each with its Rule 2
test.

`Claim/Evidence:` C-MECH-3 for (b) (a refusal); none for (a). The
reviewer judges.

## Underspecified in the design (consolidated)

F13: the baseline the digest is compared against (prep: a stored accepted
digest that only an answered linked question moves, the first-seen
sentence kept for the removal question); that `analyse_behaviour` must not
move it; the `workflow_done` key for edit reasons. F14: what "stage" and
"next owed action" are when `begin_run` has no paths (prep: entry plus
specs-R state plus cheap counters, no checker time); what "read" means for
a guard report (prep: listed once in a block); `read_entry` raising. F15:
`must_contain` is caller-chosen (prep: `check_draft` derives the debt
items for report kinds); no consumer of a draft pass (prep: extend F8c's
consumer, or the claim narrows); one debt source. F16: what the check
proves (prep: tool-built brief cited, no rank in it; not rank-hiding);
full read only or both screens; second-read brief ids. F17a: warning or
refusal, and the silent E3 `done: True` today (prep: refusal). F17b:
`check_grounding` records nothing; a hash moves on re-publication, not on
code drift. F18: the census has no age; the slices do (prep: record `head`
in the choice record, use `ancestry()`); dirty trees. F19b: re-reads are
not replays (prep: refuse older round or same round with another digest);
where the round lives (`payload.driver.round`); what a "question set" is
(prep: per root and driver id). F19a: counts must reach runs that never
call `workflow_done`.

## Order and size

Build order: F17a, F13, F17b, F18, F16, F19, F14, F15.
- F17a first: smallest (one probe, one refusal, 6 tests), and F14 shows it.
- F13 and F17b both add done-gate reasons, both touch the hatch `TABLE`
  and the F4 parity pin: build serially on one worker.
- F18 and F16 both touch `survey/slices.py`'s choice record: serially, after
  F11b lands.
- F19 is self-contained in `driver/` plus one counting function.
- F14 last but one: it reads F17a, F19a and F7's outputs.
- F15 last: it depends on F8c's consumer and F5's `prose.py` edits.

Expected new test files: 8 (`test_begin_resume.py`,
`test_assumption_debt.py`, `test_slice_briefs.py`,
`test_active_marker.py`, `test_grounding_stale.py`,
`test_baseline_age.py`, `test_envelope_rounds.py`, plus F13's tests in the
existing `test_refine_ledger.py`). New `Refusal` classes: 0 required (F16
may add `SliceBriefRefused`); new raise sites with Rule 2 tests: F16 (3 in
`choose_slices`), F17a (1 in `workflow_done`), F19 (2 in `load_envelope`),
F15 (1 if the consumer raises). New state files: 4 (`guard-seen.json`,
`grounded.json`, `driver-rounds.jsonl`, and F13's changed
`requirements-seen.json` value shape). New question kind: 1
(`requirement-edited`). Skills touched: `refine-requirements`,
`first-look`, `start`, `workflow`, `bot-team` (SHA pins for each).
