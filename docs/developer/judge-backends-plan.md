# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> Optional agentic judge: plan

Developer plan for making direct model access an **optional, user-chosen**
backend behind one judge interface. Default behaviour never changes: the
person's agent does the judgement through MCP, with no key and no new data
destination.

Status: stages 1–2 and the stage-4 envelope piece have landed (interface and backends —
hand-back, command, api via the LiteLLM `judge` extra; readers migrated; `choose_judge`,
`judge_setup`, `judge_status`; calibration gating, trust tiers, consensus; driver-envelope
judge answers with pinned backing). Calibration rows cover the readers judgments plus
exploratory screening refutations. Open: stage-3 moves (no candidate step beyond readers
answers through the judge yet) and headless change guard/sweeps, per the owner's
sequencing. §12 docs have landed except `change-guard.md` headless CI.

## 1. Background

When this plan was written, deixon never called a model itself. Every judgement step ran in the
person's agent, guided by the skills. There was one exception, and it is the
pattern this plan generalises: `run_fresh_readers`
(`src/deixon_engine/refine/readings.py`) ran the person's reader command
(`DEIXON_READER_COMMAND`, e.g. `claude -p`) itself, one run per reader, in an
empty folder with only the brief as the prompt. Readers have since migrated onto the
judge interface below; the status header tracks what landed.

That exception shows the shape that works here: the engine owns the brief and
the isolation, the person owns the credential (their CLI sign-in), and the
agent cannot change the setting because it lives in the server's environment.

## 2. What the sampling research changed

An earlier sketch put MCP sampling first: the server borrowing the client's
model, no second key or bill. Research killed that option
([client-support.md](../user-manual/client-support.md), surveyed November
2026):

- Sampling is **deprecated** in MCP 2026-07-28 (SEP-2577). New servers are
  told to call provider APIs directly.
- The clients most people use never implemented it: no Claude Code, no
  Claude Desktop, no Cursor, Cline, Windsurf, Zed, ChatGPT, or Codex CLI.
  Only VS Code (labelled deprecated), fast-agent, opencode, Goose, and
  oterm support it.

So there is no sampling backend in this plan. The backends are the ones that
work everywhere: hand back to the agent (default), a person-configured
command (exists), and a direct provider API with the person's own key (new).
Headless CI uses the command or API backend; questions for the person stay
open and are reported, never decided automatically.

## 3. Goal and non-goals

**Goal.** A person is asked once, on first run, whether they want deixon to
call a model directly for narrow judgement steps; if they say yes later (or
now), a guided setup gets them there; if they never do, everything works as
today.

**Non-goals.**

- No change to defaults: no key needed, no second data destination, no
  behaviour change for anyone who ignores the question.
- No model verdicts, ever. A judge output is a proposal: it can rank,
  screen, or ask, but never confirm, refute, or drop. Checkers and the
  person keep those (Rule 5).
- No open-ended work moves: exploring the repo, writing specs in a check
  loop, and deciding what to do next stay with the person's agent.
- No person decision moves: gates the person must answer stay on the
  elicitation / answers-file channel.
- No secrets in the repository or in run state (repo rule: secrets are
  never committed; the leak check cannot see keys, so the code must keep
  them out by construction — §7).

## 4. The judge interface (one interface, three backends)

Each judgement deixon needs becomes a judge call: a **fixed prompt version**,
a **JSON output schema**, and a **small bounded input** (one slice, one
finding, one question). Typical calls: "is this slice proposal plausible?",
"does this reading match the model?", "triage this marker".

```text
judge(call_id, prompt_version, schema, input, budget, temperature=None, seed=None) -> {
    output,                 # schema-validated JSON
    provenance: {backend, model, prompt_hash, input_hash, at},
}
```

Sampling controls ride on the call: set them to pin small models' exact formats (unset means
the provider default). The command backend cannot honor them. Both join replay identity and the record.
Sampling is per-call only (no policy defaults): variance is each caller's tactic — the probe pins
temperature 0, readers keep the default — not a project constraint.

Backends, tried in the person's configured order:

1. **api** — direct provider call with the person's key. For headless runs,
   cheap small models, and batch-friendly sweeps.
2. **command** — the person's agent CLI, run in an empty folder with the brief
   as the last argument, `DEVNULL` stdin, and a mandatory timeout. The shared
   runner serves readers and judge steps alike (readers migrated onto the
   interface; see the status header).
3. **hand-back** — today's behaviour: return the brief and let the person's
   agent answer. Always available, so nothing breaks. This is the default
   backend, and the only one configured out of the box.

**Calibration gating (landed).** The engine ships a table
(`judge/calibrated.json`) keyed by prompt version: which api models
demonstrated a judgment's bar, and which were refuted. When api would
answer a tabled version on an unlisted model, it skips with a reason naming
the model and version (a refuted model names its result) and the call falls
through to the next backend; routing only ever narrows, never widens. A
version the table never heard of answers but flags the record's provenance
(`uncalibrated-judgment`), so novelty stays auditable without breaking new
callers. The table holds only behavioral bars and results — no benchmark
packets, labels, or scores (§11).

The person may explicitly allow untested models anyway (`allow_uncalibrated`, off by default, in
`judge_setup` or per call): a tabled version then answers on an unlisted model with the
`uncalibrated-model` flag and its permission source (`allow_source`: policy or call) in
provenance. Refuted models stay hard-skipped with or without the override: re-enabling one takes
a new measurement, not a flag.

A backend that fails (provider error, unusable output after retries, over budget, over the byte
cap) no longer aborts the call: its failure joins `skipped` with its reason and the call continues
on the next backend, spend carried and consensus restarted per backend. If none answers, the
first error surfaces with the full trail and the spend so far.

**Trust tiers (landed).** Each table entry may declare `tier: "verified"`, meaning a machine
re-judges every output of that judgment and refuses loudly on failure (a real checker, or
validating assembly plus a checker). Any other value — including absent — reads unverified. An
unlisted model on a verified tier answers flagged, without needing the override: the backstop is
the protection. Tiers are engine-authored pipeline facts in the shipped table, not user
preferences. Formalize is verified; restatements stay unverified (their backstop is a person
reading prose).

**Consensus for unproven models (landed).** When api answers a tabled version with an unlisted
model — via tier or override — and the call asks for a single run, the engine upgrades to agree 2
of up to 3 and records it (`consensus-upgraded`, effective values in `consensus`, real spend in
usage). Unknown versions stay flag-only: no novelty tax. `uncalibrated_requires_consensus`
(default true) opts out. The upgrade raises the worst-case budget bar, so small budgets refuse
upgraded calls upfront, naming the upgrade as the cause.

The routing matrix, whole:

| version | model | api answers? | the record says |
|---|---|---|---|
| unknown | any | yes | `uncalibrated-judgment` |
| tabled | calibrated | yes | (clean) |
| tabled, verified | unlisted | yes | `uncalibrated-model` + `tier` |
| tabled, unverified | unlisted | only with the override | `uncalibrated-model` + `allow_source` |
| tabled | refuted | never | skip names model, version, result |

`allow`/`deny` govern tabled space only: an unknown version answers with the judgment flag whether
the override is allowed or denied; an explicit per-call deny blocks tier and override answers alike.

**Versioning the validation (rule).** The brief text, JSON shape, and assembly validation version
as one contract (e.g. `readings-formalize-v3`, stamped on assembled briefs). A change that could
flip a verdict MUST bump the contract: old briefs then refuse loudly (re-brief), old table rows
stand harmlessly, and the new contract starts uncalibrated. Message-only changes need no bump.

**v4: redaction by default, repair, strip-and-warn (landed).** Engine-run formalize readers see
only carried requirements' text (`carried-only` is the default brief; `full` stays available):
measured to eliminate systematic extra ids with bodies intact. Each assembled file is Alloy
type-checked before comparison, with up to two repair re-asks carrying Alloy's error (recorded
`{contract}-repair` calls, unknown to the table); exhaustion refuses naming the last error.
Assembly strips unlisted-but-documented ids with a recorded warning (facts left empty are dropped
and named); ids in no document still refuse. Both v4 contracts ship tiered with empty rows, so
unlisted models answer corroborated from day one; all v3 rows stand as measured.

Whichever backend answers, the engine owns the same things: the prompt
version, the schema, validation with retry on unparseable output, a
recorded hash-keyed response, and the provenance label. The interface is
specified and tested before any backend but hand-back exists (stage 1),
so behaviour stays identical while every judgement gains a trace.

**Step routing** (the boundary the design principle gains):

| Kind of step | Goes to | Why |
|---|---|---|
| Deterministic translation (extraction, skeletons, tags, lints) | Engine code | As today |
| Verdicts | Real checkers only | Rule 5; never a model |
| Narrow, schema-bound, repeatable judgement | Judge | Fixed prompt, small context, cacheable |
| Open-ended work | Person's agent | It holds the repo context |
| Person decisions | Elicitation / answers file | Person-decides gates stay intact |

Candidate narrow steps, each measured before it moves (§10): slice
screening, marker triage, fresh readings, reading comparison, finding
triage, second-read sampling checks.

**Consensus (landed for restatements).** A call may ask for agreement (`agree` matching
answers within `max_runs` runs): runs go serially with early stop (no threads, deterministic tests;
parallelize later if latency demands), the budget covers the worst case upfront, and the first output
with enough matches wins. With no agreement the call returns `split` with every output, recorded. What
matches is the caller's comparator (restatements compare nonce, canary, and per-item flags; prose and
order may differ) or plain equality by default. Restatements agree 2-of-3; a split there refuses with
each run's flags. Formalize stays single (Alloy arbitrates across readers); hand-back refuses consensus
(identical answers make it meaningless).

## 5. Asked initially: the first-run question

The person hears one question, once, on first run — following the
offer-once-record-never-re-offer pattern `start.md` already uses for
integrations (`integration_status` / `set_integration`):

> Let deixon call a model directly for small judgement steps (screening,
> triage, fresh readers)? Default no: your agent does them as today. You
> can turn this on later at any time.

Mechanics, each reusing an existing mechanism:

- **New tool `choose_judge`**, modelled on `choose_evidence_policy`
  (`mcp/server.py`, since retired — the elicitation-only pattern stands):
  asks by elicitation only, so the answer is the
  person's, never the agent's. Where elicitation is impossible the tool
  refuses, records the question as open (new `elicitations.py` kind
  `judge-mode`, so `open_questions` lists it until answered), and the
  headless answers file can answer it instead (`judge:` section in
  `.deixon/answers.yaml`, read by `headless_answer` like the other kinds).
- **Recorded in `.deixon/policy.yaml`** as a `judge:` section with a
  `decided_by` record, exactly like the `evidence:` section
  (`survey/policy.py`): a section without `decided_by` (written by an
  agent, say) is ignored and the backend stays hand-back. Unknown keys and
  wrong types are refused, so a misspelt choice is not silently ignored.
- **Default is hand-back.** Declining, cancelling, or never answering all
  mean the same: today's behaviour, and the question is not asked again
  (the record decides, as with integrations). The person can still enable
  the API later through `judge_setup` (§6).
- **Skill wiring:** `start.md` step 0 gains the question on first load (no
  run state yet), asked after routing so it never blocks the entry
  question; the framing stays goal-first, never checker-first.

The recorded choice is per project (it lives in that tree's `.deixon/`),
while credentials are per person (server environment, §7): a stolen or
shared checkout carries no key.

## 6. Guided later: setup, status, and spend

`judge_setup` is a guided, re-runnable flow (tool plus skill text) that
meets the person where they are. It never writes a secret anywhere; it
tells the person what to put in the server's environment and verifies it.

1. **Detect.** Report what is already usable: reader/command CLIs found on
   `PATH` (`claude`, `codex`, `gemini`, with `--version` probes and the
   exact non-interactive flags each needs); whether a judge key is already
   set in the server environment (name only — never echo it).
2. **Explain the trade.** Before any key is created, say in plain words:
   which vendor's API the code will go to, that it is billed to the
   person's account on top of their agent subscription, roughly what a
   run costs at the default budget, and that air-gapped users should
   stay on hand-back. Nothing proceeds without a yes.
3. **Walk through key creation.** Per-provider steps (Anthropic, OpenAI,
   Google): where to create the key, which permissions it needs (completions
   only), and the exact server-config snippet that sets it — following the
   `DEIXON_DRIVER_KEY` convention the key names a file, so the secret
   never sits in a config file or shell history. Verify with one tiny
   call (a fixed "reply `{}`" probe, not project code) and report the
   model ID the provider answered with.
4. **Set the budget.** Write the `judge:` budget into `policy.yaml`
   (tokens or money per run, default small) with `decided_by` from this
   elicitation. Past the budget the judge refuses and the run continues
   on hand-back, saying so.
5. **Try out the model (landed).** `judge_setup(action="tryout")` runs two
   tiny constructed checks (exact JSON format, trivial reasoning) through the
   recorded api model and reports pass or fail with advice. A failed tryout
   advises only — the choice stands. A pass is a smoke test, not a quality
   grade; measured judgments still need their calibration.
6. **Prove it.** Run one real narrow step both ways on the person's tree
   (judge call plus the agent's own answer) and show the agreement and
   the token counts side by side, before anything depends on the judge.

`judge_status` (any time, no elicitation) reports the backend order, which
credentials are present (names only), spend so far against the budget, and
how to change each. The first-look report carries judge usage the way it
carries checker time.

## 7. Configuration and secrets

| Setting | Where | Who writes it |
|---|---|---|
| Backend order, provider, model ID, budget | `judge:` in `.deixon/policy.yaml`, counts only with `decided_by` | Person, via `choose_judge` / `judge_setup` |
| API key | File named by `DEIXON_JUDGE_KEY` in the server's environment | Person, outside deixon |
| Command backend | `DEIXON_JUDGE_COMMAND`; `DEIXON_READER_COMMAND` kept as the readers' alias | Person, in the server config |

Rules the code enforces: the key is read from the file at call time and
never logged, never recorded, never echoed back through any tool (a test
asserts judge records contain no key material — §11); the agent cannot set
or change any of it, because secrets live in the server's environment and
the policy section needs the person's `decided_by`; with no key and no
command, the API and command backends are skipped silently and hand-back
answers, so a half-configured setup degrades instead of failing.

New dependency: LiteLLM, as an optional extra, so the default install stays as it is.
(The `urllib` sketch first proposed here was superseded before landing; §13 Q1 records
the vendor-neutral decision.)

## 8. Recording, replay, and budgets

Every judge call is recorded, hash-keyed, and replayable — the audit trail
hand-back answers lack today:

- **Record:** append-only JSON lines in `.deixon/judge.jsonl` (registered
  in `layout.py`'s state-file table beside `asked.jsonl`): call ID,
  prompt version and hash, input hash, schema version, backend, model ID,
  output, token counts, cost, and duration. Never the key, never the full
  prompt secrets (there are none — prompts are fixed strings in the
  engine, versioned with the code).
- **Replay:** a run replays from the record when prompt version, input
  hash, backend, and model all match; anything else re-calls. Replay
  follows the existing replay pattern (`survey/policy.py`, `REPLAY_ENVS`).
  A retired model degrades to "recorded, not replayable", said aloud.
- **Budget:** per-run token/money cap from the `judge:` policy section.
  The judge refuses past it (a `Refusal` with a Rule 2 negative test)
  and the run continues on hand-back, reporting the switch. Usage lands
  in the first-look report.

## 9. Safety rails, against this project's rules

- **Rule 1 (MUSTs are checked).** Every MUST the judge skills state is a
  refusal in code: schema-invalid output after retries refuses; over
  budget refuses; a judge verdict smuggled toward confirm/refute/drop
  refuses — the gates accept only checker verdicts and person decisions,
  and judge provenance never satisfies them.
- **Rule 2 (prove the gate fires).** Each new refusal gets its negative
  test before it is trusted; `test_every_refusal_has_a_negative_test`
  covers the new gates automatically.
- **Rule 5 (real checkers only).** Restated for judges: no judge output is
  a verdict, and no test double for a judge step may stand in for a
  checker run. Recorded judge responses are fixtures for judge-step
  tests only.
- **Judges are pure functions.** No tools, no file access, no actions:
  injected text in analysed code can at worst produce a wrong proposal,
  never an action. The command backend keeps `run_reader`'s isolation
  (empty folder, `DEVNULL` stdin, mandatory timeout); the API backend
  gets the same mandatory timeout, since a hanging provider must not
  hang a run.
- **Prompt injection gate.** Judge outputs go through the existing
  "not a bug until confirmed against real code" gate unchanged.

## 10. Rollout stages

1. **Interface only, no behaviour change.** Add the judge interface with
   the hand-back backend alone, plus recording and provenance. Behaviour
   stays identical; every judgement now has a trace. Ship `choose_judge`
   (asked once, default hand-back) and `judge_status` here so the
   question and the plumbing land before any model is ever called.
2. **Move fresh readers onto it.** They already use a command; migrate
   `run_fresh_readers` to judge calls with the command backend, keeping
   `DEIXON_READER_COMMAND` as an alias. Add the API backend behind
   `judge_setup`. No other step moves yet.
3. **Measure each candidate step before moving it.** Slice screening
   first, then the rest of §4's list, one at a time. Each moves only if
   the judge wins on the measures in §11. Optional consensus (§4) lands
   here if the measurement justifies its cost.
4. **Headless CI mode** for the change guard and sweeps on the command or
   API backend, with person questions reported open, never auto-decided.
   Bot-team judge choice via the driver envelope has landed (envelope `judge:`
   answers, pinned backing, audit); headless change guard and sweeps still wait
   on stage-3 measurement.

## 11. Measurement and tests

**Measurement data stays out of this repository** (it never holds
benchmark packets, labels, or scores). The method, for
the record: for each candidate step, judge versus today's agent on run-
to-run agreement, recall and precision, and tokens and cost per finding;
include a seeded case the judge path should get wrong
(calibrate-before-trusting); move the step only if the judge wins. The
method stops here — data, packets, and verdicts live there.

**Tests in this repo:**

- Recorded judge responses as fixtures for judge-step tests only; no live
  set rides CI (an early sketch proposed a budgeted weekly set; §13 Q2
  decided against it).
- Negative tests for every new refusal: over budget, unreadable key
  file, provider error, schema-invalid after retries, `decided_by`-less
  `judge:` section ignored, agent-written choice ignored.
- A test asserting no judge record, log line, or tool result contains
  key material (fixed canary key through the whole path).
- Parity tests where a step moves: judge-answered versus hand-back on
  the same inputs, recorded fixtures on both sides.

## 12. Docs to update when it lands

- `README.md` capabilities row and this plan's link (the client-support link
  has already landed); `getting-started.md`
  first-run question; `field-guide.md` judge setup and spend;
  `glossary.md` judge terms; `egm-and-fresh-readers.md` readers-on-judge.
- Skills: `start.md` (the initial question), `refine-requirements.md`
  (readers via judge), `change-guard.md` (headless CI).
- `client-support.md` stays as is: no sampling, before or after.

## 13. Open questions for the owner

1. Provider set for stage 2: superseded — the owner asked for a vendor-neutral
   framework instead. Landed: LiteLLM as an optional `judge` extra (one
   `completion()` call, `provider/model` names, key passed explicitly from the
   `DEIXON_JUDGE_KEY` file, mandatory time limit, version gate `>= 1.111`;
   client-side, direct to the vendor, telemetry off). The api backend is built
   on it, with cassette-recorded tests.
2. Decided 2026-11-25: no live weekly CI set at this juncture (single-person
   open-source effort; drift detection stays with hand runs and user reports).
3. Decided 2026-11-25: agree-2-of-3 on restatements only (single-shot advisory output with
   no checker downstream; formalize keeps Alloy arbitration).
4. Decided 2026-11-25: new `DEIXON_JUDGE_COMMAND` as the general setting,
   `DEIXON_READER_COMMAND` kept as the readers' alias.
5. Decided 2026-11-25: token budgets only (no money budgets, no price tables);
   per-call caps stand, no run identity.

## 14. Screening contracts (landed code-side, uncalled)

Three narrow judgments the first-look flow needs, each as a fixed prompt version, a JSON output
schema, and validation versioned as one (`survey/judge_contracts.py`): screening one proposal
(`screening-v1`), second-reading a falsified verdict (`screening-second-read-v2`), and triaging one
dud-marker (`screening-marker-triage-v1`). A change that could flip a verdict bumps the contract;
new contracts start unknown to the calibration table and answer flagged until measurement rows land.
No caller is migrated — the agent still screens, re-reads and triages through the skills. Moving a
step onto the judge needs the stage-3 measurement first. Reading comparison and finding triage are
deliberately not contracts: comparison already runs in the engine through Alloy, and finding triage
has no pinned input/output yet.

