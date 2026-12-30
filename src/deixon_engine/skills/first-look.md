# Skill: deixon's first look at a codebase (code mode)

You run the first look; the deixon tools count, check and refuse. A MUST here is a
must-do. Where an obligation can be checked, a tool also refuses work that skips it: a rule
marked **checked** is one a tool refuses when it is skipped; one marked **no check**
is one nothing checks, so it is yours to get right.

## Order

The run's place in steps 0–4 is tracked: `first_look_status` shows reached and owed, and each
ordered tool names the following step in `next`.

0. **Static only.** deixon never runs the code to reach a verdict: no
   reproduction harnesses, no `reproduce_*` tools (they refuse every fresh
   invocation; only the recorded-call replay may run them), no executing the
   code by any other means. `model_derived_tests` runs the coding agent's own
   adapter as implementer guidance; its pass/fail results are not deixon
   verdicts. There is no evidence choice to make and no `choose_evidence_policy`
   to call; a policy file recording one is inert.
   - Call `confirm_counterexample` for every counterexample. Quote its verdict, its
     assumptions and open questions, and the words "branch conditions checked only in part".
     Cite each confirmation's id with its verdict so the draft check verifies it against
     the record.
     A `confirmed` result is "statically confirmed" evidence; a `refuted` one is
     ruled out by the code, with the reason given. A counterexample that is never
     confirmed stays model-level.
   - Every VARIABLE of every spec MUST be classified as exactly one of four kinds — Python
     state, external state, ghost or unclassifiable — as `model-slice.md` ("Classifying variables")
     says (**No check**: triage reports unclassified; confirmation refuses TODO-marked ones).
     Never mark real Python or external state as a ghost: it would escape the check. A
     confirmation over an unclassified variable stays `uncertain`.
   - Every finding states the evidence it reached: model-level or statically confirmed.
     Quote it with the finding.
1. **Deployment first.** Call `propose_deployment_model(root, service)`. It reads
   manifests and configuration per profile (prod, staging, dev) and stores each model
   UNCONFIRMED, with the questions nothing in the repository answers.
   - **Blanket-first.** Before asking per-question, offer one approval: call
     `preview_worst_case(root, service)`, show its grouped table in chat (every open question
     with its worst-case value, plus what has none), and call `assume_worst_case(root, service)`
     for one Yes/No approval. On accept, every covered question records worst-case (labelled
     unsure) and the models confirm; F1 options, targets and scope stay open and are asked
     normally. On decline (or a headless refusal), use the per-question flow below instead.
     Never blanket silently: no approval, no bulk record (**checked**: the bulk record needs
     the elicitation accept).
   - For every open question you MUST call `ask_deployment_question` (**No check**:
     unasked surfaces as unconfirmed; nothing fails). The tool asks the
     person by elicitation. You MUST NOT answer it yourself, and there is no parameter
     through which you could (**checked**: the tool takes no answer).
   - Then call `confirm_deployment_model` for each profile the user cares about. If the
     client cannot show elicitation prompts, the model stays unconfirmed. Say so in every
     report; do not work around it.
   - **No deployment files (a library, or an app deployed elsewhere).** The tool returns no
     profiles and a note saying what it searched. Ask its questions under profile `library`:
     which Python runs it, and which applications use it and how (threads, asyncio, one
     shared object or one per thread). Pass `profile="library"` to later tools; until the
     person answers, verdicts say the library model is unconfirmed. Say so.
     A Dockerfile, compose file or CI image in a library repository (a dev or test image)
     does not make it a service: when the repository reads as a library, the tool proposes
     no profile, asks the library questions, and lists that file as "noted, not deciding".
     Deployment files under `example(s)/`, `doc(s)/`, `demo(s)/`, `sample(s)/`, `benchmark(s)/`,
     `contrib/` or a test suite's directory belong to an example. They never decide a profile,
     and they are listed as "example deployment ..., not this project's".
   - **Both a server profile and a library option.** When the tool offers both (a command-line entry point
     reaches a server, but the package is also importable as a library), use the one matching the code you
     model: `profile="library"` for the framework's own code (it binds without a stored model, and verdicts
     say it is unconfirmed), the server profile only when you model the entry point's deployment. Say which
     you used, and that the other reading stays open until the person answers.
   - `service` is the name the project gives itself (its package or distribution name).
   - **If the person does not know (U0).** Every question with a single worst case offers it: deployment
     dimensions take `'worst case'` (the forms say so; confirmation accepts it), typed and sharing questions
     take `'unknown'` as a numbered choice. Either closes the question with the worst case assumed, labelled
     `assumed (person unsure)` in every verdict — never a firm positive. When you ask, say so in chat: "if
     unsure, pick 'unknown' (deployment: answer 'worst case') — the worst case is assumed and the question
     closes". `process_target` and `option` have no unknown (no single worst case; options take `'default'`).
     A `QL<n>` unknown counts as no (the lock excludes nothing, so the candidate is not ranked lower); every
     other unknown keeps the unanswered behavior while closing the question (an F2 unknown also settles the
     sharing questions it covers as assumed).
   - **First-look questions F1, F2, F4 and F5.** The result's `first_look_questions` holds four
     questions built from the code. Ask them through the tools; never answer them yourself.
     - **F1, the options checklist** (`option_checklist(root)`): the options that change behaviour
       in the code you will model, each with its code default, `file:line`, the branches or waits it
       guards, and `reach` (the race state under those branches). Ask "which of these do you set to
       non-default values?" with `answer_question(root, "option:<name>")`. Unanswered, model the code
       default; a finding that needs a non-default value gets its own cfg, labelled "needs X (off by
       default)". **An answered value drives the outputs**: a branch whose test reads the option and
       evaluates definitely under the value (`if X`, `if X > 0`, `if X is None`, `if mode == "redis"`,
       `X and other` when X is false; through stored attributes and chains like `self.adj.X`) is
       *inactive under the deployment*, and so is a private function, a thread target or an unexported
       class used only there. The facts list these regions (`concurrency_facts` → `deployment.inactive`,
       and `option_checklist` → `inactive`), `propose_slices` drops a race whose every conflicting pair
       needs such code and demotes one where some pairs do (both said in `notes`), the skeleton header
       has a `deployment answer:` line per listed function it touches, and `confirm_counterexample`
       refutes a counterexample with a step there (check `deployment`, citing the answer). A guard the
       engine cannot evaluate unambiguously (two definitions of the name with different defaults, an
       attribute also assigned elsewhere) is listed under `ambiguous` and acts on nothing; a step there
       is `uncertain` and depends on `option:<name>`. Quote the "answered by" label with each.
       **Unlisted options.** When the answers file says `options: {_unlisted: default}`, every option
       it does not list is *answered*: it is at its code default. Read and report such an option as
       "default (answered)" with its code default (`option_checklist` → `answered`, each marked
       `unlisted`, with `code_default`; `answer_question(root, "option:<name>")` answers `default`),
       never as "not stated". In a finding's deployment reach, an option the finding needs at a
       non-default value is then `no` (the person runs the default), not `not stated`. The engine acts
       on such an answer only for a real setting (a settings-class attribute, an environment variable,
       a command-line flag; never a keyword default the package's own callers pass, never an attribute
       the code writes at run time) whose one code default is unambiguous; a guard it cannot decide
       (a `return` predicate, or a test where another operand is run-time state: `len(q) > cfg.X`)
       is listed under `deployment.options_unlisted.undecided`, and a skeleton over that function gets
       a header line "reads X = default (<value>, answered ...): model it at that value". Model it so.
     - **F2, usage and lifecycle per public object** (`usage_questions(root)`): (a) is one `<object>`
       used from several threads, tasks of one event loop, both, or neither (`usage:<object>`); (b) is
       close/stop/shutdown/cancel called while it is in use, or by two callers (`lifecycle:<object>`).
       One answer settles every sharing question (`Q<n>`) of the classes that object reaches
       (`covers`); only the `residual` questions are still asked per class
       (`answer_sharing_question`). Unanswered or answered unknown, the worst case holds: yes to both, with
       derived sharing labelled unsure. "threads" is about
       the *user's* threads: a class is answered shared only when the object's public methods (not its
       constructor) reach its state on the caller's thread; a class the object reaches only through
       threads, tasks or loops the library starts itself, or only holds in an attribute, gets no derived
       answer (`usage_questions` lists it under `not_derived` with `threads: library` or `held`, and
       its question stays open). A lifecycle answer alone (`lifecycle:<object>: no`) reaches
       confirmations too. When the library starts a thread that runs one of the object's public
       methods as its loop (say `loop_start()` -> `_thread_main` -> `loop_forever()`),
       `usage_questions` also asks who runs that loop (`loop_thread:<object>`): `library_thread` (the
       facts as they are), `own_thread` (a thread of the person's own: the library's thread is replaced
       by `app-thread:<loop methods>`) or `caller_thread` (the caller runs it: the library's thread is
       removed). `usage: none` with no `loop` key reads as `caller_thread` unless `loop:<object>` is
       answered no. `deployment.loop_threads` says what was replaced or removed.
     - **Scope**: which modules or classes the deployment never uses (an unused broker, transport or
       pool kind). Ask it when the code holds alternatives (`answer_question(root,
       "scope:<dotted>")`: used / unused / unknown; unknown leaves the code in place, as used). Unused code
       leaves the sharing questions, F2, derived
       sharing and the proposals (`notes` and `sources.deployment` say what was dropped); a skeleton's
       listed function there gets a `deployment answer:` line, and a confirmation step there is refuted.
       The most specific entry wins (`unused: [pkg.brokers]`, `used: [pkg.brokers.redis]`). The answer
       also reaches code no entry names: a private base used only through subclasses that are all
       unused is ruled out, and with one subclass in use only the base methods it dispatches to stay;
       a private function only unused code calls is ruled out too (`deployment.scope.dead`). The census
       reads the same answers (`scope: deployment`, with what was left out under `deployment`).
     - **F4, progress and time limits** (`temporal_questions(root)`, `F4.operations`): the public
       operations that wait or end work (close, stop, join, result, get ..., or a `timeout` defaulting
       to None). Per operation ask "must it return once called (every job, waiter or request it serves
       eventually served): yes, yes within N seconds, no, or unknown?" with `answer_question(root,
       "progress:<op>")` (or `"F4:<op>"`). State the best guess (yes, for the library's own threads,
       loop and timers). Yes puts the operation's action under weak fairness in the skeleton
       (`Fairness`, conjoined to `Spec`) with a commented-out candidate property naming it
       (`<Op>Returns`, `<Op>NotStuck`; `<Op>InTime` with a bound in seconds); no means no fairness for it.
       An operation already answered (answers file or elicitation) carries `answered` (subject, answer,
       "answered by" label, source) and is not asked again; an answered operation F4 does not list is
       under `F4.answered_not_listed`. Do not re-ask either. An answer on `pkg.Base.m` also applies to
       every method that overrides or implements it (`_SpawnerBase.close_all` for an answer on
       `FTPServer.close_all`); the placeholder's F4 line names the answered method. An answer on a
       subclass `pkg.Sub.m` that `Sub` inherits applies to the base method a slice lists only when the
       slice is about `Sub` (it lists a `Sub` method or declares `Sub` state). An answer reaches only a
       slice that lists the operation or an override of it: a slice over its callees gets no F4 (write
       the fairness yourself and cite the answer, or generate a skeleton with `functions=` naming it).
       Unanswered or answered unknown, nothing is scaffolded: if you assume fairness, say "WF on
       library-owned actions (assumed)" with the verdict.
     - **F5, failure model** (`temporal_questions(root)`, `F5.failures`): which failures the code must
       survive: `worker_kill`, `conn_drop`, `partition` (a silent peer), `peer_restart`,
       `process_restart`, `hostile_peer` (yes/no) and `sigterm` (drain / kill / no). Each comes with a
       best guess from the code (`at`: the line that suggests it); ask with `answer_question(root,
       "failure:<kind>")` (or `"F5:<kind>"`). Each failure answered yes gets a placeholder action in
       the skeleton (`WorkerCrash(w)`, `ConnDrop`, `PeerSilent`, `PeerRestart`, `Restart`,
       `HostilePeer`, `SigTerm`), FALSE and not-checked like any placeholder. Answered unknown (or
       unanswered): no placeholder, and the question closes. A failure is never under
       fairness.
   - **Typed questions.** `answer_question(root, question_id)` asks every question that is not a
     plain yes/no about sharing, with its own schema: `QP<n>` (a process start's method: fork /
     spawn / forkserver; or an unresolved target: a dotted function), `QL<n>` (is the lock one object
     in both processes, held around both accesses: yes/no), `loop:<class>` (a project loop's
     callbacks and hand-offs only from its thread: yes/no; `answer_sharing_question` accepts it too),
     `option:<name>`, `usage:<object>`, `lifecycle:<object>`, `progress:<op>` (F4: yes / no and
     `within_s`), `failure:<kind>` (F5), `scope:<module or class>` (used / unused) and `loop_thread:<object>`
     (library_thread / own_thread / caller_thread). Answers are
     stored by subject, and
     the concurrency facts and confirmations read them: a start method sets that start's process
     context; a target makes the child context; a lock answer changes the candidate's rank and note;
     a loop answer is recorded on the loop.
   - `choose_evidence_policy` is retired (static-only: there is no evidence choice to
     make). Never call it; a policy file recording a choice is inert.
   - When `confirm_deployment_model` comes back `unconfirmed` with `corrections_applied` or
     `profile_correction`, the person corrected the model: confirm again, and use the corrected profile.
     A corrected dimension the engine had inferred (a server read as 1 process, 1 thread) is labelled
     "corrected by <who>" in the model and in every verdict's profile line, with the inferred value
     kept in its source; quote it. The answers file can correct an inferred dimension the same way;
     a person's elicited answer still wins over the file.
   - **The answers file's profile corrects a proposed one.** When the file's `deployment.profile`
     differs from the profile you pass (the engine proposed `server`, the file says `library`),
     `confirm_deployment_model` confirms the file's profile and returns `profile_correction` and a
     label ending "profile corrected by <client>, was <profile> (proposed)"; `propose_deployment_model`
     marks the proposed profile with `profile_correction`. Use the file's profile from then on. A
     person's elicited answer or confirmation of the proposed profile wins: no correction then.
   - **The runtime of a confirmation.** `confirm_counterexample` without `service`/`profile` uses the
     model the answers file's `deployment.profile` names (its stored model, or the one inferred for it
     with the file applied), else the only confirmed stored model; with several it uses none and says
     so. `runtime_judged` names the runtime(s) judged, the model, and why. Quote it with the verdict.
   - **The answers file.** Its schema, the rules for reading it and its freeze are under
     "Reference: answers written before the run" at the end.

2. **Census.** Call `census_report(root, service)`. Report the counts as **structural
   weaknesses, not bugs**: import cycles, state with several writers, retries without
   idempotency keys, check-then-act sites, in-process state, and deployment mismatches
   per profile.
   - An `open` mismatch depends on an unanswered question or an unsure answer. You MUST name that
     question or answer (**No check**: submit the draft to `check_report_draft`).
   - Numbers are local to this clone. You MUST quote the boundary line
     (`clone_boundary_report`) with them (**No check**: submit the draft to `check_report_draft`).
   - Quote the boundary's `python_target`. When it says plain `2.x`, every GIL and switch-point
     verdict is about CPython 3.12-3.14, which this code cannot run on: say so. `2.x and 3.x` is
     dual-target code: the verdicts hold for its Python 3 runs. Python 2 evidence in vendored code
     or scripts outside the package does not count, and the line names where it was excluded.
     Python 2 source files are parsed through a line-preserving rewrite, so their line numbers hold; a file
     that still does not parse is listed in the census and in the coverage map as "not indexed
     (unparsed)". Name every such file in the report: nothing in it was examined.
     The boundary also names runtime incompatibilities beyond syntax (a name removed from
     the standard library, such as `sys.setcheckinterval`, used eagerly: "cannot run on CPython ≥ 3.9")
     and an interpreter-version note: switch points that differ between versions (for example
     WeakSet iteration) are assumptions about the version you check on. Quote both.
3. **Depth, within the budget.** Call `propose_slices(root)`. It returns ranked slices, not
   modules. Each slice lists:
   - its properties, state, functions and every **writer** of that state;
   - its modules, and whether it needs a composition spec;
   - its GIL label, sharing questions and score;
   - the signals behind the score, each with its source.

   A slice that needs a composition spec is modelled through `model-slice.md`
   §§0–3: publish and bind the module interfaces, then check the composition.

   The census's module ranking is only a weak prior inside that score.
   - **Same-problem tuning memory.** Read `.deixon/sim-log.jsonl` before you
     choose or propose. It is the append-only record the engine writes from
     disposition rulings and golden intake; for the problem your proposal
     addresses, list the live entries as `same-problem tuning memory: <ids>`,
     or say `none` when there are none. The log is a record, not an approval.
     The list holds the 10 most recent entries; `, and N more` says how many
     it omits. Lines with `"kind": "compaction"` are digests, not entries.
   - **A full scan**: before one, whether the person or
     deixon started it, ask in chat (elicitation forms do not show in every client):
     - whether to read every proposal, or keep the screen at its depth;
     - the fraction of screen survivors to model (a fraction in (0, 1]; the release policy employs ten, fifteen, twenty or
       twenty-five percent);
     - a cap on that;
     - whether one modelled case goes to the most severe survivor whatever its rank (recommended:
       yes). Say what it is and what it costs, in these words or your own: one of the modelled
       survivors is the highest-severity one (worst plausible consequence first, weakest overall
       case first) instead of the next in rank order — the severe-but-unlikely case the ranking
       would otherwise skip. If its severity rating looks wrong on inspection, the run records
       why and carries on. It costs one of the ~10 modelled cases (about 10% of the modelling
       budget), either displacing a higher-ranked one or added as an extra.

     Show the counts `propose_slices` gives per track and what they cost: a verdict costs roughly 8,000–9,000 tokens,
     and about a quarter of the proposals survive. Store the answer with `set_scan_policy(root, screen_slices="all", depth_fraction=...,
     depth_max=..., reserved_severity_slot=...)`. It becomes the default, and nothing asks again: the commit guard,
     `review_diff` and the lazy check use it as stored. A setting that reads less than the default (a screen
     number other than 50, the screen off, fewer depth slices, a cap below three) counts only with the person's
     yes: `set_scan_policy` asks them for it, and until they agree the default is used and the report says so
     (**No check**: declining keeps the default; nothing fails). Never narrow the scan by editing `policy.yaml` yourself.

     On a full read:
     - Read every scored- and pattern-track proposal with fresh subagents, at most 20 proposals each. Give them the
       proposal's `why`, state, functions, writers and contexts, and the tree. Never give them its rank, score or
       signals.
     - Each verdict is `survivor` or `falsified` with the mechanism. A survivor carries `plausibility`,
       `consequence` and `exposure` (integers 1-3: plausibility 3 = possible as written, 2 = with
       uncommon legitimate use, 1 = only under unusual use; consequence 3 = crash/hang/corruption/leak,
       2 = wrong or stale value, 1 = cosmetic; exposure 3 = core or start-up path, 2 = common feature,
       1 = optional module or rare configuration).
     - The refusal names the 10% of falsified verdicts that a different subagent must read again. A second
       `survivor` keeps the proposal.
     - Choose by judgement order. Every survivor above your lowest choice in that order is chosen or skipped with a
       reason; one `below_budget_reason` covers the rest.
     - When the policy sets `reserved_severity_slot`, one slot is reserved for the most severe survivor
       (consequence desc, then product asc): it must be chosen, or `reserved_override_reason` says why its
       consequence rating is wrong. The refusal names the pick.
     - In the report, the coverage map says "all N read: F falsified, S survived, D modelled". List the survivors in
       judgement order, with the unmodelled ones as open, not clean.
   - Screen first, then model. The examination cliff is at 50, not 3: read the top
     `screen_slices` of each track (policy `first_look.screen_slices`, default 50, scaled: top 10%
     per track, floor 50; the result of `propose_slices` states it) and give each a cheap
     falsification verdict — `survivor` (a quick reading could not kill it) or `falsified`
     (one look rules it out: a claimed race with no second writer, a pattern whose shape the code
     does not show). Pass them as
     `choose_slices(..., screened=[{id, verdict, reason}])`: every verdict needs a reason, every
     proposal in the top of its track's screen needs a verdict, and depth choices MUST be screened
     survivors (**checked**: `choose_slices` refuses unscreened depth choices). A falsified verdict with a reason counts as skipped.
     Proposals may carry `settled`: an earlier screen falsified them. With
     `code_hash_matches: true` the code is unchanged since. Check that the recorded reason
     still holds, then give your own verdict; you may cite it, but the proposal still needs a
     verdict, and nothing about its rank or the bar changes. With `lapsed: true` the code
     changed since: read it as new. With `code_hash_matches: null` the record predates code
     hashes, so the code may have changed: read it as new. Never report a settled proposal as
     cleared without your own check. **No check.**
     Proposals may carry `markers` with `screen_assist` notes: check the note's claim
     against the code (callers, locks, threads) and falsify when it holds. The four
     families that cover three quarters of judged duds: setup-before-share (the only
     writers run at setup/build/start with no mid-life path — check every writer's
     callers, not just its name); use-confinement (builders, DTOs, CLIs, iterators,
     streams, per-attempt objects: falsify unless one instance is shared across
     threads); over-merged deadlock (10+ merged functions: falsify the deadlock
     claim unless you can cite the cycle as two edges with lines — but do NOT drop
     the slice on that alone, it may vehicle a race under a wrong frame: split and
     reframe instead); lifecycle-ordered (open-before-use-before-close, or everything
     on one dispatch thread). A stale-read-only or swallowed-shutdown-noise effect
     is not a bug; a race against the library's own threads (server, session,
     network) is legitimate even from one user call.
     Usage is worst-case by default: never falsify or skip a proposal for being
     library code, or for needing users to share one object — an unanswered
     sharing question is assumed yes and the finding is labelled conditional,
     not dropped. Falsify single-threaded only by construction with cited
     proof (the one dispatch thread and its dispatch site, loop confinement
     with no cross-task sharing of the state): "probably single-threaded"
     survives (**checked**: `choose_slices` refuses hedged falsifications).
     Proposals marked `floor` are the bottom history quartile: the screen MUST cover at least 5 of
     each track's floor-marked proposals (or all, when fewer), even below the screen (**checked**:
     `choose_slices` refuses below-floor screens). Absence of
     fix-history is a reason to look, never to skip. A screened survivor bypasses the score
     threshold: surviving falsification substitutes for score. A `folded_into` claim says another
     slice's verdict covers this one; the review falsifies fold-ins that do not hold.
   - A join finding with a `trigger unconfirmed` verdict needs a trigger audit at the screen: read
     every registration the evidence names (plus the shadow count's unresolvable sites) and check
     whether any installed callback reaches the join. Falsify it when none does — a callback the
     code does not install is a hypothesis, not a trigger ("present or future callback" never
     upgrades a finding to a bug). Never falsify on the verdict alone: the audit under-counts.
   - Choose within the budget (`policy.yaml`, `first_look.depth_slices`, default 3; the result
     of `propose_slices` states it) with
     `choose_slices(root, chosen, skipped, own)`. Slices from your own reading go under `own`. Every proposal ranked above your lowest choice MUST
     be chosen, or skipped with a reason — and so must every depth-eligible proposal below it (score at or above the threshold, or kin of one; the tool names them, and a screened-falsified verdict counts as skipped). For the eligible proposals below the screen that you did not examine, give one `below_screen_reason` instead of a skip each: each is recorded as an owed skip with that reason. It never covers a proposal inside the screen. The tool refuses otherwise, and the reasons are recorded
     in `choices.jsonl` (**checked**: `choose_slices` refuses unexplained skips). Owed skips resurface
     at the next run's start: `propose_slices` lists them under `owed_due`, oldest first, five per
     track, rotating across runs (the page turns once per earlier run that recorded a choice,
     however many choices that run recorded), and `next_sweep_modules` lists them beside its
     modules as `owed_proposals`.
   - A reason says why this slice is less worth the budget than the ones you took: "needs session
     expiry, which the stand-in ZooKeeper cannot model" or "same race as #2, already chosen". An
     unanswered sharing question is a valid reason ("a race only if one Channel is shared across
     threads; Q34 is open"); name the question. It is a reason only for the thread signals: a
     proposal that also has a one-loop project-loop signal lists, under each sharing question,
     what it `gates`, and the loop's ordering does not depend on it (see the project-loop item
     below).
   - Own slices count against the budget like proposals.
   - A docstring or comment is never a reason to skip. The proposal's `hints` are claims to test,
     not facts. A `stop()` documented to "empty all queues" is a property to check, not permission
     to drop work.
   - A "free-threaded only" slice is real only on free-threaded Python. You may skip it for that
     reason, and the report MUST say that you did (**No check**: submit the draft to `check_report_draft`).
   - If the result says "patterns unavailable" or "no history", quote that line. The ranking
     was made without that signal.
   - Proposals come in four tracks. The tracks are queues by evidence, not kinds of bug: a race
     can sit in any of them.
     - `scored_proposals`: ranked by score from the concurrency facts, cut at the limit.
     - `pattern_proposals`: a catalogue bug pattern matched, always returned whole.
     - `sequential_proposals`: one-thread setup-order bugs (Python), always returned whole.
     - `structural_proposals`: classes whose fields hold a structure (fields one method keeps
       together, a parent link, a documented invariant), always returned whole, scored
       `(E+B)*H*P*F` like the scored track (rule/partial/writer/caller evidence, same history
       factor, same weak prior, times the fence factor: fenced shapes score quarter) and ordered
       by score. Each is an Alloy
       model to write: its action names `generate_alloy_skeleton(root, class, pattern)`; then write
       the operations and the claim (the quoted invariant, when there is one) and run
       `alloy_check(model, mode="code")`. `structure.partial` names the methods that write only
       part of the fields: look there first.
     The bar applies within each track: taking the first pattern proposal needs no reasons for
     scored proposals. Sequential ids are chosen, skipped and screened in
     `choose_slices` like any other; record your verdicts on them there. They carry no score, so
     choosing one needs no below-threshold reason, but it takes a budget slot, and the proposals
     above it in its own track need a choice or a reason. Structural ids follow the same rules as
     scored ids with their own pools: depth budget `structural_depth_slices` (default 2), screen
     `structural_screen_slices` (default all, capped at 25), shared 1.5 threshold — a below-threshold
     structural choice needs `over_budget_reason`, and companion pairs may not span the structural
     track and a temporal one. Weigh patterns: a pattern is a specific shape, a scored candidate only a
     possibility.
   - `sync-lock-across-await` and `thread-local-across-await` are single-event-loop bugs: every
     task of a loop shares one OS thread, so a `threading` lock or `threading.local()` flag held
     across an `await`/`yield from` deadlocks the loop or is seen by every other task. Model the
     tasks as interleaving only at suspension points, with a task blocked on that lock blocking
     the whole loop; an `await` is not a thread wait, and such a deadlock needs no forcing.
   - Proposals linked by a shared function, writer or state item, a join, or a direct call from
     one's function to the other's, and modelled in
     one spec, are `companions` (`choose_slices(..., companions=[[a, b]])`; chains allowed): all are
     chosen, only the highest-ranked raises its track's bar, and the group uses ONE budget slot.
   - A signal labelled `needs sharing: <question>` is a race only if the person's answer is yes;
     the proposer has already weighted it down. A signal labelled `script thread` pairs package
     state with a thread started only in a script, benchmark or example outside the package, which
     builds its own objects; it is weighted down the same way. A signal labelled `needs sharing:
     an owner's object used outside it` pairs an object reached through its owner (each access's
     `owner`, e.g. `sync.connection.Connection.protocol`) with code using such an object directly;
     two owners that never hold one object (each builds its own) are not paired at all.
   - A proposal with `gil: n/a (one event loop)` has every access on one asyncio loop (the
     library's own tasks, loop callbacks, and the user's coroutines): the GIL does not apply, and
     its label says whether a suspension (`await`, `async for/with`, `yield`) lies between the
     check and the use. `one event loop: no window` means none does, so it is not a race on one
     loop; model it with `@loop` steps only if you see a suspension the analysis missed. In a
     library that also starts a few threads (executor helpers), synchronous public methods count
     as loop-side only on state no thread of the library reaches (the detail says "assumed called
     on the loop's thread"); if the user's code calls them from another thread, that assumption
     is wrong and the thread rules apply.
   - A proposal labelled `one event loop: project loop loop:<class> (...)` is about a loop the
     code runs itself (a library's own `Hub`, tornado's `IOLoop`): its callbacks run whole, one at a time,
     so the open question is the order of whole callbacks (`ordering`), and its readers count (a
     stale read is the bug). That order is a bug class of its own, on one thread: a timer callback
     firing between two callbacks of one connection, or another connection's callback running
     between a check and the callback that relies on it, leaves the first callback acting on stale
     state (a lost update, a use after close). The proposal's `why` names the callbacks, what could
     fail and the `@loop` tag. So "ordering only", "synchronous callbacks with no suspension" and
     the item's sharing question are NOT reasons to skip it; `choose_slices` says so in its
     `notes` when a skip gives one of them. Skip one only for a reason of its own (the same
     callbacks as a chosen slice, an ordering the code makes impossible, which you name). One labelled `project loop ... caller code vs a loop callback` pairs a
     callback with code that may run on another thread: the thread rules apply unless that caller
     runs on the loop. To model either, tag the threads `\* @loop <class>: <threads>` with the
     class's dotted path (`model-slice-python.md`, "A project event loop"); the confirmation then depends
     on the loop's question, "Are `<Loop>`'s callbacks and `<Loop>.<handoff>` called only from the
     loop's thread?", and a callback harness replays the callbacks in the trace's order. The tag
     names the dotted class the proposal gives, and lists one thread id per modelled callback:

         \* @loop pkg.ioloop.Loop: {Cmd, Timer, Use}

     Each callback is one whole action of the spec, so TLC tries every order the loop could run
     them in (`model-slice-python.md`, "A project event loop", has a worked sketch).
   - On a scored or pattern proposal, `readers` names the conflict's read side per state item
     (the loop proposals above carry their own pair readers): the spec reaches those functions too.
   - **How to read the ranking.** The order is diversified: a proposal whose state, code or
     class is already covered by proposals above it is discounted (`score` is after the discount;
     `score_raw` and `rank_raw` are before it), so the top spans several subsystems rather than one
     hotspot. Its `diversity` field says why it moved. A discounted proposal that shares code or
     state with one you chose can still be taken as that one's companion, in the same slot; spend
     the remaining slots on other subsystems unless you have a reason, and give it.
   - The ranking is a prior, not a verdict. State that the proposer's top slices were examined
     and which state with several writers in several contexts you read for yourself.

   - Quote the screen reminder (`propose_slices` notes: how many proposals of each
     track sit below the screen and were not examined) with the coverage map, with its
     three ways to reach further. A bug buried below the screen is not a clean bill.
   For each chosen slice, follow `model-slice.md`. `generate_skeleton(..., write=True)` writes
   `<module>.tla` into the `.deixon/` directory of the bundle's first package (for a package
   `pkg` under `code/`, `code/pkg/.deixon/`; for a bundle `pkg.sub+pkg.util`,
   `code/pkg/sub/.deixon/`), not the root's, and returns the absolute `path`.
   A slice stays under `depth.owed` until a check of its spec gives a real verdict: a violation, or a
   clean result with at least one property shown able to fail. A spec the lint refused, a timeout,
   or a clean check whose every property is "NOT shown able to fail" keeps it owed, with the reason
   (**No check**: owed is tracked status; nothing fails on it). Report an owed slice as not modelled yet, never as done.
4. **Coverage map.** Call `coverage` (no `service`) and paste its `report_block` **last** in the
   report, unedited: the report MUST carry the coverage block last, byte for byte (**checked**: submit
   the draft to `check_report_draft` with kind `first-look`, which refuses a missing or edited block).
   It is what keeps "no findings" from reading as "clean".
   - **Refine (after a blanket).** A blanket trades precision for speed: close the loop on what
     matters. For each finding whose confirmation `depends_on`/`assumptions` names an unsure answer,
     ask the person that question for real (the per-question tools), re-run the affected
     confirmations, and repeat until no finding rests on an unsure answer the person can settle —
     or the person says stop. After refinement regenerates specs, re-approve goldens: golden verdicts
     ignore live answers by construction (exports carry no state), so they move only through tracked
     spec files, whose diff is the visible cause.

## The report, in this order

1. **Bugs**: only findings `report_finding` accepted, each with its confirmation id,
   verdict, assumptions and "branch conditions checked only in part". A `deterministic defect`
   is listed here too, labelled as one: its confirmed counterexample has a single
   thread. A bug real only on free-threaded Python is labelled so.
2. **Model-level findings**: counterexamples never confirmed, each saying it may
   be an abstraction artefact.
3. **Structural weaknesses**: census and data-model results.
4. **Coverage map.**

Every verdict you quote MUST carry its bounds, profile line and neighbours as the tool
returned them (**No check**: submit the draft to `check_report_draft`). Do not shorten "prod (UNCONFIRMED)" to "prod".

## Reference: answers written before the run (`.deixon/answers.yaml`)

A client that cannot elicit (a headless run) cannot reach the person. The person
(or a script acting for them) may then write their answers before the run in
`<root>/.deixon/answers.yaml`. The engine reads it as the person's answers: every elicitation
tool returns the file's answer, records it where answers live, and labels it "answered by
<client>"; the profile line of every verdict says "answered by <client>". You MUST NOT write or
edit this file: it is the person's, like their answers by elicitation. Quote the "answered by"
label with every verdict that uses it. The file counts only when the run began with it: frozen by
`begin_run` (call it before any other tool when the file is present). A file written or changed
after that, or read
before any freeze, is not read at all (**No check**: the freeze lets the write stand instead of
refusing it, and says why — every `begin_run` reply and `first_look_report` carry `why_not` with
the recovery action — and answers recorded from bytes that have since changed carry
`freeze_changed: true`); `first_look_report` says why under
`answers_file` and in `approvals_open`, and its questions stay open. Only the person can bless
other bytes: `begin_run` with `fresh=true` asks them to re-freeze the file as it is now, naming its
sha256; their yes counts only for those bytes (a file rewritten while they are asked is refused,
and asked about again), and without their yes the file still does not count. After a no, the
reply names the way out: restore the frozen bytes, or remove the file. When it is read, show the
person `answers_file.answers`: every answer they gave through the file, none asked in this run. Schema (every section optional except `decided_by`):

```yaml
decided_by: {client: ci, by: A. Person, at: "2026-10-10"}   # required; client names who answered
deployment:
  profile: library                  # the profile these answers are for (library, server, prod, ...)
  service: ferry                    # optional: only this service
  dimensions: {python_runtime: cpython-gil, threads: "8"}   # fills unknown dimensions, and corrects
                                    # inferred ones ("corrected by <client>"); elicited answers win
  confirm: true                     # the model is confirmed once no dimension is unknown
evidence: {modes: [static], bug_requires: statically confirmed}   # retired (static-only): read, never acted on
judge: {enabled: yes, provider: anthropic, model: claude-x, budget_tokens: 50000}
                                    # backends default to all three when absent
sharing: {pkg.mod.Class: yes}       # per-class sharing answers (yes / no / unknown)
usage:                              # F2, per public object (unknown: worst case assumed, question closed)
  pkg.Pool: {use: threads, close_concurrent: yes}   # use: none | loop | threads | both | unknown
  pkg.Client: loop                  # close_concurrent: yes | no | unknown
  pkg.mqtt.Client: {use: threads, loop: own_thread}   # who runs its loop: library_thread | own_thread |
                                    # caller_thread | unknown
start_method: {pkg.mod.start_workers: spawn}        # QP, by the function holding the start (or unknown)
process_target: {pkg.mod.launch: pkg.mod.worker}    # QP target, by the starting function (no unknown)
process_lock: {pkg.mod.counter: no}                 # QL, by the candidate's state item (or unknown: as no)
loop: {pkg.ioloop.IOLoop: yes}                      # by the loop's class (yes / no / unknown)
options: {NS_AUTOCLEAN: "5.0", enable_cleanup_closed: "True"}   # F1: values set by the person
                                    # _unlisted: default  -> every option not listed is at its code
                                    # default ("default (answered)", not "not stated")
                                    # ("default": the code default); they make excluded branches inactive
scope:                              # which modules or classes the deployment uses (dotted names)
  unused: [pkg.brokers.rabbitmq]    # never imported, constructed or started
  used: [pkg.brokers.redis]         # the most specific entry wins
progress:                           # F4, per operation: a dotted name, or its tail (Pool.close)
  pkg.Pool.close: {expects_return: yes, within_s: 30}   # within_s optional: > 0, only with yes
  pkg.Pool.submit: no                                   # shorthand: yes | no | unknown (no bound with unknown)
failure: {worker_kill: yes, conn_drop: yes, partition: yes, peer_restart: no,   # F5: yes | no | unknown
          process_restart: no, hostile_peer: no, sigterm: drain}            # sigterm: drain | kill | no | unknown
questions: {Q-1a2b3c4d: "the pool is shared"}   # requirements questions, by the id open_questions shows
```

An answer given by elicitation wins over the file's. A file without `decided_by.client`, or with an
unknown section or a malformed value, is refused and nothing in it counts.

Authoring the file: the person answers once, interactively in chat, or by writing the file
by hand from the schema below — and the answers live in the stores from then on; the autonomous
run consumes them without asking. Closing the loop after a headless run: read `open_questions`, put every open
question to the person, re-run the confirmations that depended on them, and repeat until the list is
empty. Never answer from the file's shape or your own judgment; unanswered stays assumed and recorded.
