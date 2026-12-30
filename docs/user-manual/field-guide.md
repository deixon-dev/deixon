# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> Field guide: talking to deixon

*Level L1 · Audience: anyone mid-run · Time: 10 min · Prereqs: [getting-started.md](getting-started.md) · Next: [key-concepts.md](key-concepts.md)*

Concepts are in `key-concepts.md`; flows are in the run guides. This
is the conversational layer: what to type, how to read what comes
back, and how to recover when the run pushes back. Prompts below are
styled examples in the shape of real user prose, not transcripts.

## Prompt gallery: same requirement, three levels

Terse is fine. The tool drafts and confirms from wherever you start.

- *Naive.* "i need a job queue in java. workers pull jobs and run
  them. if a worker crashes the job should go back."
  Expect six-plus rounds: delivery guarantee, retries, ordering,
  scale, durability. Saying little costs rounds, not quality.
- *Intermediate.* "Job queue in Java 21, 10k jobs/day growing to 1M,
  5–20 worker pods, Redis available. Needs delayed jobs and a DLQ."
  Expect questions on what numbers leave open: at-least-once vs the
  exactly-once fallacy, visibility timeout, Redis persistence mode.
- *Advanced.* A crisp API sketch with named operations, states, and
  bounds. Expect the tool to number it and ask only its gaps — a
  crisp list is not re-elicited to mush.

Rule of thumb: state decisions you've made; admit what you haven't.
"I don't know, pick the standard choice" is a valid answer — the
assumption gets recorded, not buried.

### Code mode: five prompts that work

Same shape, from code instead of prose — mirroring E0/E2/E3 in
[use-cases.md](use-cases.md). Mid-run corrections are the
[recovery recipes](#recovery-recipes) below; phrasing a correction
there is a prompt too.

- *First look (E0).* "Take a first look at /path/to/code with deixon."
  Expect a census and ranked slices, not verdicts on everything.
- *Model a suspect function (E2).* "Model `send_with_response` — two
  concurrent senders, and check whether one sender can consume
  another's response." Name the function and the property you fear.
- *Review my diff (E3).* "Review this change against the golden
  copy." Expect BLOCKING / WARN / FYI tiers; silence means no
  temporal or structural change in modelled slices, not "safe".
- *Argue with a finding.* "I think this counterexample can't happen —
  `release` is only called by the owner. Why do you say otherwise?"
  Argue with the interleaving, not the verdict word.
- *Pin a golden.* "Pin the property that held after this fix as a
  golden." Pinning is your accept step; the agent proposes, you confirm.

### What not to ask

- Don't ask the agent to waive or skip a gate for you — waivers,
  drops, and golden accepts need your recorded yes, and an agent's
  say-so is refused by design.
- Don't ask it to confirm a bug is gone by running your code: it
  checks models statically and never executes to reach a verdict.
- Don't ask for whole-tree proof: checks are bounded, and a bounded
  hold is stated as one, never dressed as exhaustive.

## Reading reports

Every report line ends in an action. The common ones:

- `R7: no @req tag on a property shown able to fail` — the
  requirement is modeled nowhere that can fail. Action: point at
  the behavior that should carry it, or accept the agent's draft.
- `N question(s) still open` — answer them; nothing closes with
  open questions. Skipped questions are asked again, not dropped.
- `N scenario(s) not yet accepted` — read `scenarios.feature` and
  accept, or dispute a scenario's Then lines (disputes edit the
  model, not the text).
- `R3, R5: in no feature slice` — slicing started but didn't
  finish. Action: name the slice each belongs to; never model one
  requirement twice.
- `slice stats: thin (1 requirement(s))` — a note, not a refusal.
  Merge it or justify it in one line.
- `9 functional requirements in 1 slice(s): complexity warrants
  slicing` — approve a cut before modeling continues.
- Review `breaks: [NoDoubleHold]` — the change regressed a pinned
  property. Action: read the counterexample first, then decide
  whether the code or the property is wrong. Never "fix" the model
  to match buggy code.
- Review `restores: [NoOverLimit]` — the fix confirmed. Pin it as
  a golden if it isn't one.
- `fresh reading owed: ...` — fresh readers are on (your yes, or a document over 5 requirements you did
  not decline), you set a judge command or chose the API, and the current requirements document has not been
  read yet by deixon itself (an answer that edits it needs one more reading). Action: let the agent run
  `run_fresh_readers`; readings the agent hands over do not count.
- `readers-unproven: ...` — fresh readers are on but no judge command or API choice is set, so the readings
  the agent handed over are advisory. Action: answer the waiver question it gives — "Yes, accept them for
  this round" covers the round, "No, wait for engine-run readings" holds until deixon runs the readers itself.
  A new document version asks again.
- `fresh_readings: recorded, not proven fresh` — the readings came from agents the drafting
  agent started, so deixon cannot prove they never saw your conversation. `proven fresh:
  run by the engine` means deixon started them itself. To get the second, set
  `DEIXON_JUDGE_COMMAND` (`DEIXON_READER_COMMAND` still works for readers) or choose the
  API ([fresh readers guide](egm-and-fresh-readers.md)).
- `requirement-removed: R4 ...` — R4 was in the requirements when a check last read them,
  and it is gone now. Answer the question it gives: "Yes, remove it" lets it go; any other
  answer means the agent puts it back. A requirement never leaves without your yes.
- `NFR assumption owed: placement (answered from an answers file the run did not begin
  with ...)` — the answer came from an answers file written or changed after the run
  started, so it does not count. Answer the question directly, or keep your answers file
  unchanged during a run.
- `accepted_via_answers_file` in the done report — scenarios accepted through the answers
  file rather than a form. Check the list: each one should be a scenario you approved.
  `after_run_began: true` means the file changed during the run.
- `reading-differs not asked: R2 ...` / `unclear not asked: R2` — an engine-run fresh reader
  found a second way to read R2, and you have not been asked about it yet.
  Answer the question; your answer edits R2. Without a reader command these findings are advisory
  (see `readers-unproven` above). The idea of a fresh reader is borrowed
  from Google's [Elephant-Goldfish Model](https://github.com/google/elephant-goldfish-model).
- `gap: fact Trace, R4: nothing in the requirements says when a refund is requested` — a rule fires on a
  trigger, and nothing else in the requirements causes that trigger. Action: answer when it happens (the question's
  kind is `gap`), and the answer edits the requirements; if the trigger is owned by another requirement, the finding
  comes to you as a `contradiction` naming both ids instead.
- `never-applies: the rule's trigger (…) can never happen under the other requirements` — the rule checks nothing.
  Action: say what would make the trigger possible, or drop the rule. When the unsat core blames other requirements,
  you get the contradiction above rather than this line.
- `unknown-input` with "what measures these times, and who must meet them?" — the document names times ("within 3
  days", "promptly") and no step tags a clock or timer. Action: answer who measures them and who must meet them; if
  it names a clock or timer, tag that input, and its unavailability becomes its own question. Answering clears this
  one; a bare `within` ("within the building") never raises it.
- `inputs-confirm` with "An outside party starts these steps: … Right?" — steps tagged `@actor`. Action: confirm, or
  say the system starts some and the agent tags those steps `@input`. One answer covers every actor step.
- An open question's `origin` — `checker`, `fresh reader, judged by Alloy`,
  `fresh reader (advisory)`, `requirements ledger` (a requirement removed since the last read), `drift check (S3)`,
  or `agent`. `ask_together` lists requirements that
  several open questions share: expect them in one round.
- `owed: ...` — proposals below the screen line, named debt to the
  next sweep. Debt is fine; unnamed debt is a gap.
- First look, `depth.owed`: `a spec exists, but no check of it gave a real verdict ...` — the
  module has a spec, but its checks were refused, timed out, or proved nothing (every property
  "NOT shown able to fail"). It is still not modelled. Action: have the agent fix the spec; a
  slice clears only with a violation or a property shown able to fail.
- `answers_file: read: false, why_not: ...` and `answers file not read: ...` in the open approvals
  — the answers file was not the one the run began with, so none of it was used. The `recover:`
  beside each names the fix: usually `begin_run` with `fresh=true`, which asks you to re-freeze
  the file as it is now, naming its sha256 (your yes replaces the record with exactly those bytes;
  anything else keeps it, and a no names the way out: restore the frozen bytes or remove the file). A headless run
  cannot ask, so freeze your file before the run (call `begin_run` first),
  or answer the questions directly. When it was read, `answers_file.answers` lists every answer it
  gave: check each is yours.
- A bug marked `withdrawal_proposed` — the agent asked to withdraw it, and you have not agreed. It
  stays a bug until you say yes to `withdraw_finding`'s question. `withdrawn_findings` lists every
  bug or finding taken out, with the reason and who withdrew it.
- `model-level finding: marked as a control (...), but no real check sits beside it` — the agent
  marked the only check of a spec as an expected failure. It stays a finding. Action: ask why the
  failure is expected; a real control sits beside a real check.
- `scan setting first_look.X = V is not in force ...` — a narrower scan was set without your yes,
  so the default is used. Action: answer `set_scan_policy`'s question if you want the narrower scan.
- `DROPPED Spec.tla:Spec.cfg ... it no longer guards` in the guard's output or `golden_review` —
  a property you accepted was dropped, with your approval. `golden_approve` asks before any drop.
- The change gate's `item 'I1': accepted-ungrounded by 'agent' with no record of the person's yes` —
  an intent item was marked accepted, but not by you. Action: answer `accept_intent_item`'s
  question, or ground the item in a property.

## When you want to see a spec

You never need to open a TLA+ or Alloy file: ask your agent, in chat,
*"Walk me through this spec"* (or name the slice). It runs
`tutorial_spec`, an agent-mediated walkthrough it narrates for you:
why this slice was chosen (its rank and reason), the goal (the
properties checked, in their claim words), a tour of the blocks, and
how each variable and step maps to code. Ask for `side_by_side`
(true) and it adds paired spec/code excerpts, step by step.
A mapping it cannot resolve is marked as unresolved — never guessed:
ask what would resolve it instead of accepting a plausible link.

## Long waits

Long calls open with a time estimate from the size of your tree, then
stage updates with a refined ETA as work completes — as agent-client
notifications, and as `{"progress": ...}` lines on stderr in a terminal.
Percent is plan progress (stages done over stages planned); the ETA
carries the news when the run is slower or faster than predicted, so a
pushed-out ETA means "still working", not "stuck". Piped output stays a
single JSON document: set `DX_PROGRESS=1` to force the lines on when
stderr is redirected, `DX_PROGRESS=0` to silence them. When the call lands, its
result carries a `cost` block — wall time, judge tokens, peak memory and served
context ([what each number means](costs-and-limits.md)).

## Recovery recipes

- *Contradiction flagged* ("never lose a job" vs "drop when full").
  Pick the survivor and record why; contradictions are never
  silently modeled. The surviving text cites the decision.
- *Mind change mid-run* (FIFO → priority). Say so plainly; the
  agent re-cuts affected slices and re-checks. Old verdicts stay
  frozen — the change is a new record, not an edit.
- *Shortcuts for a PoC* ("single Redis, no TLS, fake the clock").
  Granted explicitly, fenced in an assumption ledger, tied to the
  spec — and marked for revisit before prod. Assumptions never
  leak silently into requirements.
- *Drift found after unsupervised work* ("charged twice since the
  last PR"). Give symptoms, not diagnoses; the from-code door
  names the introducing diff and the violated property. Fix behind
  the goldens, and the review should show restores, not breaks.
- *A recommendation you disagree with.* Recommendations are not
  rails: pick another choice (or none) and say why in a note. The
  pool run's any-thread release overrode the recommended
  acquiring-thread-only — the spec followed the user, correctly.
- *"None of the above" / "I need to discuss.* Picking it pauses
  the form for discussion; nothing is recorded until you confirm
  understanding. Use it whenever the choices feel wrong — that
  feeling is usually right.

## Judge backends: setup and spend

Narrow judgement calls (fresh readers today, more later) are answered by your configured backends, in
order: a provider API with your key, your agent CLI, or hand-back to the agent (the default, needing
nothing). Ask for the current state any time — the agent reports the order, what is configured, and spend
so far against the per-call token cap.

- *Use your agent CLI.* Set `DEIXON_JUDGE_COMMAND` in the server's settings (`claude -p`, `codex exec`,
  `gemini -p`): each call runs in an empty folder on your existing subscription. (`DEIXON_READER_COMMAND`
  still works for readers.)
- *Use a provider API.* Say yes when asked (or ask to set it up later): the agent walks through creating
  a key, saving it alone in a file named by `DEIXON_JUDGE_KEY`, installing the `judge` extra with the
  server's Python, and verifying with one tiny probe call. Your code goes to that vendor, billed per token
  to your account; each call refuses before spending past its cap.
- *Stay on hand-back.* Say no (or nothing): the agent answers every brief as today. The choice is recorded
  once and never re-asked; change it any time by asking.
- *A `probe_failed` or `need_key` answer.* Read the reason: a bad key, an unknown model, no quota, or a
  missing file. Fix the named cause; never retry blindly.
- *Re-run fresh.* Set `DEIXON_JUDGE_FRESH=1` to answer from live backends instead of replaying
  recorded calls. The fresh answers are recorded as usual, so the audit trail stays exact.
- *Restatement consensus.* Restatements run up to three times until two agree on the flags (prose may
  differ). A three-way split refuses with each run's flags — clarify the requirements and re-run.

## Compact laptops: one fresh session per slice

On a laptop with sixteen to thirty-two gigabytes of memory, open a fresh agent session (or sub-turn) per slice, and carry over only
the slice brief plus recorded verdicts and answers — not the whole conversation. Long sessions
accumulate cross-slice context rot: stale assumptions from slice A leak into slice B, the growing
history crowds a compact model's window, and a long-lived agent plus the JVM checkers compete for
the same RAM. A fresh session per slice keeps each slice judged on its own facts, the same way
engine-run fresh readers each see only their brief.

- *Finish a slice, then reset.* Record verdicts, accepted scenarios, and open answers first; then
  start the next slice in a new session with the brief as its whole prompt.
- *Hand over records, not chat.* Verdicts, goldens, and your recorded yeses travel; speculation
  and superseded drafts do not.
- *A re-cut is a reset too.* A mid-run mind change that re-cuts slices is a fresh-session moment
  (see the [recovery recipes](#recovery-recipes)).

## The calibration boundary: what small models may judge

Narrow judgement calls through the provider API are gated by a shipped calibration table
(`src/deixon_engine/judge/calibrated.json`): a tabled judgement answers only on a calibrated
model, a refuted model is refused with no override, and an unlisted model answers only with your
explicit `allow_uncalibrated` opt-in (or on a `verified`-tier judgement whose outputs a machine
re-judges), flagged and confirmed by consensus. The current boundary: 7–8B local models
(`llama3.1:8b`, `phi3.5`, `qwen2.5-coder:7b`) are recorded refuted on the narrow judgements —
formalize rows refused at validation or type-check, screening rows with no selectivity — and the
only calibrated entry is a 70B cloud model on restatements. Treat a compact local model as an
unproven judge: fine for drafting under the checkers, not for calibrated verdicts.

On a laptop with sixteen gigabytes of memory, pair the compact model with one of these instead of asking it to judge alone:

- *Hybrid judge backends.* Keep the local CLI for drafting (`command`, or plain hand-back) and put
  a calibrated provider model on the `api` backend for the judgements that need it — the `judge:`
  section tries your `backends` order in turn, set once through the judge setup as your recorded
  choice.
- *External unload hooks.* A client-side wrapper outside the engine unloads the local model
  (`keep_alive: 0`) before JVM-backed tool calls and reloads after, so the model and the checkers
  never fight for RAM. The engine never manages your model; the hook lives in your client setup.
  Warning: on a shared Ollama daemon the unload evicts the model for every other user of that
  daemon too — point deixon runs at a dedicated `OLLAMA_HOST` if anything else shares the box.

## Neighboring tools: what deixon won't do

deixon checks models of code without running it to reach a verdict. Two families of
questions belong elsewhere, on purpose:

- *Runtime and post-run questions* go to tools that watch executions,
  by policy — this tool stays static. Consistency of a running system:
  Jepsen to drive it under faults, Elle or Porcupine/Knossos to judge
  the recorded history against the claimed isolation or
  linearizability. Races and memory errors in a test run: ThreadSanitizer,
  Helgrind, the sanitizers, Miri. Fault tolerance and capacity numbers:
  chaos tools and load tests — evidence, not verdicts.
- *Static questions outside its two checkers* go to the tool that owns
  the dimension. Security properties of an auth or key-exchange protocol
  (secrecy, authentication — not races): Tamarin. Authorization policy
  correctness: Cedar's symbolic verifier. Rust code: Kani for bounded
  checks, Verus for proofs.

The seam rule: deixon answers from the code as written; anything
needing a run, a policy language, or a protocol logic goes to the tool
above, and findings from either side travel as ordinary bug reports.
