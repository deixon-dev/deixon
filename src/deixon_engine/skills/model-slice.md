# Skill: modelling one slice across modules

A slice is a property under investigation (for example "no oversell") plus the modules
it involves. You write the abstraction; the tools generate the mechanical parts, check,
falsify and confirm. A MUST here is a must-do. (Nothing here runs the code: static only.)

## 0. Choose the slice from the proposals

- Unless the user named a property or an area, take slices from `propose_slices(root)` and
  record the choice with `choose_slices(root, chosen, skipped, own)`.
  - Your own reading may find a slice the proposals lack: an agent's own reading can find
    real bugs the proposer ranked low or missed. Add it under `own` as
    {description, functions, property, reason}. First prove the claim has two threads:
    trace each side's callers back to a thread or task start and name both threads with
    file:line — if every path runs on one thread, the race is not real, so do not file it as
    a race. Callbacks or tasks of one loop are different: their order can still be a bug on one
    thread, so model that as "A project event loop" or "One event loop" below says, never drop it
    for being on one loop. Quote both caller chains in the reason. It uses budget, so the scored-track proposals it
    displaces need reasons too: with N chosen scored-track proposals and M own slices, scored-track
    #1..#(N+M) must each be chosen or skipped with a reason (the refusal names the count).
  - The budget is the policy's `first_look.depth_slices` (default 3) and
    `first_look.checker_seconds` (default 600); `propose_slices` returns both.
  - Proposals linked by a shared function, writer or state item, by a join (one waits on the
    thread that runs the other), or by a direct call from one's function to the other's, may share
    one spec: pass them as `companions` (chains allowed).
    A companion group is ONE slot of the budget; `choose_slices` refuses a choice over budget unless
    you give `over_budget_reason`.
  - Every proposal ranked above your lowest choice MUST be chosen, or skipped with a reason — and so must every depth-eligible proposal below it (score at or above the threshold, or kin of one; the tool names them, and a screened-falsified verdict counts as skipped). For the eligible proposals below the screen that you did not examine, give one `below_screen_reason` instead of a skip each: each is recorded as an owed skip with that reason. It never covers a proposal inside the screen.
    The tool refuses an unexplained skip (**checked**: `choose_slices` refuses unscreened choices).
  - A docstring claim (`hints`, "a claim to test, not a fact") is never a reason to skip.
  - Neither is "ordering only" on a project-loop proposal, nor a sharing question that its
    `gates` field says covers only the thread signals: callbacks of one loop running in a bad
    order is a bug on one thread (see "A project event loop" below).
- The chosen slice's `.deixon/slices/<id>.yaml` is your brief: its properties, state,
  functions, writers and modules.
- **Writer coverage.** The spec MUST model every function listed under `writers` for the
  slice's state, not only the functions that triggered the signal (**checked**: a clean
  verdict with unmodelled writers is refused). A writer you leave out can
  break the property without the checker ever seeing it. Deliberately narrow
  specs stay legal: declare `\* narrow-scope: <why>` in the spec and the clean
  verdict carries its scope instead.
  - If you leave a writer out, say which one and why: for example, it runs only before the
    object is shared, or it is dead code. Its write is then an assumption of every verdict.
- `needs_composition: true` means the property spans bundles. Write each module's spec, then
  check the property in a composition spec over the published interfaces (section 3). When it
  is false, section 3's interface steps are not owed.
- `sharing_questions` are open until the person answers them. A verdict that rests on one says so.

## 1. Start from the skeleton

- **A structural property of one class** (two maps that must agree, a parent relation that must stay a tree, a
  count that must equal a collection's size) is an Alloy model, not a TLA+ spec. Call
  `generate_alloy_skeleton(root, class_ref, pattern, write=True)` with one of the structural patterns
  (`relational-properties`, `hierarchy-containment`, `consistency-coherence`, `access-control`,
  `constraint-satisfaction`). A map comes as `Elem -> lone Elem`: name its key and value sigs, and make it
  `Elem -> set Elem` when its values are collections. Write each `Op_` predicate as the code does it, the assert
  and its claim, then `alloy_check(model, mode="code")`. A violation comes with its counterexample, one line
  per state; follow `alloy-authoring.md`. Confirm the counterexample with `confirm_alloy_instance` and file only
  a `confirmed` result as a structural defect. `review_diff` re-checks the model when the code changes.
- One spec per slice. Call `generate_skeleton(root, bundle, service, profile, slice=<slice id>, write=True)`
  for each chosen slice (`sl-...` or `own-...`): the slice's functions and writers become
  its candidate actions and its state items are declared. `functions` (dotted names,
  private ones included; a `#<line>` suffix is dropped) and `module` (the spec's name) do the
  same by hand. Without either the tool makes one skeleton for the whole bundle, a `FALSE`
  placeholder per exported operation: fit for a small module only. The header's last line counts
  them (`placeholders when last generated or merged: 4 of 5 actions are FALSE, ...`), and the result
  carries the same figure under `placeholders`; the line is as of the last generation or merge, and a
  check warns (`PLACEHOLDER-LINE-STALE`) when your edits have moved it.
- The file lands in the bundle's spec directory: `<module>.tla` in the `.deixon/`
  directory beside the bundle's first package (`code/pkg/.deixon/`, or
  `code/pkg/sub/.deixon/` for a bundle `pkg.sub+...`), never the repository root's.
  The result's `path` names it.
- The skeleton declares the slice's racing state only: the slice's state items, what one
  listed function writes and another reads or writes, and the locks the listed functions
  acquire (tagged with the lock attribute the code uses). What else they write is named in
  the header (`not declared: ...`, with its rank when it lost on relevance) and under
  `not_declared`; at most 8 variables are declared, closest to the slice's state first, and a count
  line (`not declared: N more racing item(s) ranked below the first 8`) names the tail. Add one as a
  VARIABLE when the property needs it.
- A private helper that only other listed functions call is inlined into their actions
  (`inlined helper:`), which cite it too; it also keeps a placeholder of its own marked
  `inlined into <Host>`, which you MAY delete. A helper passed by reference (a `Thread` target,
  a timer or `call_later` argument, a `partial`, a registered callback, or a closure passed so)
  runs later, on its own: it is never inlined, and the header says why (`not inlined: ...`).
- A lock taken through a `@contextmanager` helper counts as acquired by its caller:
  `with self.send_context():` holds `protocol_mutex` for the with-body when the helper holds it
  at every `yield`. A helper that yields without the lock on some path holds nothing.
- You MAY delete any generated element the property does not need: a variable, a constant,
  a placeholder action. A regeneration merged onto your spec (write=True) does not add back a
  variable or constant your spec does not declare, nor one whose `@code` target your own
  variable already models; it lists each under `skipped`. A deleted placeholder action does come
  back on such a merge, `FALSE` and `@not-checked` again: harmless once one action is yours, since it
  models nothing and changes no verdict; delete it again or leave it.
- A clean verdict on a skeleton in which no action is yours (every action still a `FALSE`
  placeholder or a generated transition, a split of one included) is refused with
  `PlaceholderRefused` by `module_check`, `review_diff`, interface rechecks, `verify_external_finding`
  and `verify_fix`; `tla_check` reports the count and refuses nothing. The refusal lifts on an action you
  write that `Next` takes, or on a generated transition retagged `@origin agent` once it models what the
  property needs; a definition `Next` never takes, or a prime inside a string, lifts nothing. The scope gate counts
  a slice writer as modelled only by a written action: its placeholder's `@code` models nothing.
- `Threads` is the number of concurrent callers (threads are `1..Threads`); replace it with
  your own definition (`Threads == {Loop, Caller}`) when threads have roles. `Instances` is
  the number of copies of the per-instance state; for a library where one shared object is
  the point, keep it 1 and keep the variables scalar.
- The skeleton EXTENDS Integers and FiniteSets; action names never take a standard
  module's operator name (`Append`, `Len`, `Head`, `Seq` get the suffix `Op`). Name your own
  actions the same way before you EXTEND Sequences or TLC.
- The skeleton's constants, variables, platform `INSTANCE` lines, state-machine value
  sets, guarded transitions and `@code` tags are mechanical. They are marked
  `@origin generated`, and regeneration rewrites them.
- You write `Init`, `TypeOK`, the action bodies the property needs, a guarded `Done`, and
  the property.
- **F4/F5 scaffold** (the person's answers to `temporal_questions`; none answered, none emitted):
  - an operation the person says must return (`progress:<op>` yes) is under weak fairness in
    `Fairness`, which `Spec` conjoins; its placeholder says so. Keep a conjunct only for a step the
    library's own threads, loop or timers take; delete it for a caller or a peer;
  - `Fairness`'s comments hold candidate properties naming the operation, commented out:
    `<Op>Returns` (`~>` Done), `<Op>NotStuck` (`<>[]`), and `<Op>InTime` (a tick bound, an INVARIANT)
    when the answer gave seconds. Uncomment one, write the `pc` values it names, and add it to the
    cfg as `PROPERTY`; then show it falsifiable (section 4): without the fairness it must fail;
  - a failure the person says the code must survive (`failure:<kind>` yes) is a `FALSE` placeholder
    (`WorkerCrash(w)`, `ConnDrop`, `PeerSilent`, `PeerRestart`, `Restart`, `HostilePeer`, `SigTerm`)
    with its effect and the tag to cite, counted in the header's placeholder line like any other. Write it into `Next` when the property is about surviving
    it; never put it under fairness; cite the code that observes it on a comment line of its own:
    `@code <module.Class.method>` for project code, and `@code <library.Class.method>` for a library call
    (`@code multiprocessing.Process.is_alive`). `@external` classifies a VARIABLE only: on an action the lint
    refuses it (`TAG-EXTERNAL-MISPLACED`), whatever the placeholder's template line says;
  - an answer of no means: no fairness for that operation, no such failure. Quote the answer's
    "answered by" label with every verdict that rests on it.
- Every element you write or change MUST be marked `\* @origin agent` (**checked**:
  regen refuses unmarked deltas against the last generated bytes). Unmarked elements
  are overwritten the next time the skeleton is regenerated, so the refusal names them:
  mark them, or waive that exact state with the person's yes (`override_regen`).
- Every VARIABLE MUST be classified, as section "Classifying variables" says (**checked**:
  confirmation refuses TODO-marked unclassified variables). The skeleton
  tags the ones it can and marks the rest `TODO(agent): classify`. Header lines
  `candidate variable: <name>, tagged ...` offer, without declaring, pre-tagged forms:
  `<attr>_iter` (an iteration over a declared attribute), `<attr>_tmp` (a `+=` of one) and
  `<class>_life` (a Thread, Timer, Process or Future a listed function builds). Declare one, with
  its tag, when the property needs it (section "Classifying variables", the tag forms).
- A regeneration that lists an element under `revisit` means the code under it changed.
  You MUST re-read that code and update the element before checking again (**checked**:
  `module_check` and `confirm_counterexample` refuse with pending revisits, or when the
  mapping's digests drift; a revisit clears when the element is really edited — or the
  code drifted back — and the spec regenerated).

## 2. Abstraction

- **Atomicity follows the code and the deployment, not convenience.** An operation that
  reads, then decides, then writes in separate statements is separate actions.
- In-process state and locks are functions of the instance (`Instances` comes from the
  profile). A thread on instance `i` takes only instance `i`'s lock.
- Use the platform modules the skeleton instantiated (`Db_ReadCommitted`, `Pod_CrashRestart`).
  - Call `DbRead` in the step that copies `db[k]`, and `DbWrite` in the step that writes.
  - Never re-describe the database inside the spec.
- Bounds are action guards plus a `TypeOK` declared as an `INVARIANT`. No `CONSTRAINT`.
  Raise every candidate `@bound` by one to see whether the verdict moves. `@bound` takes the
  constant's name (`\* @bound MaxMsgs`); a constant that only sets an initial value is a
  parameter, not a bound, and gets no `@bound`.
- **A constant for a deployment option** (`Lookahead` for `adj.channel_request_lookahead`): tag it with the
  option's setting (`\* @code waitress.adjustments.Adjustments.channel_request_lookahead`) or name the option in
  its comment. A cfg that sets it to a value the person's answer excludes (lookahead 1 where the answers file says
  default, 0) checks a deployment that does not exist: when a counterexample step reads that option in a guard,
  and the guard, in that step's state, excludes the step under the answered value, confirm refutes the step and
  cites the answer. It does so only when the spec takes the guard in one step and the code cannot switch threads
  inside it (CPython with the GIL). A spec that pauses inside the guard's expression (the flags read, then
  `len(self.requests)`) is a different interleaving, and the answer does not exclude it.
- **One thread per step.** Every action is one step of exactly one thread: it takes that
  thread as its argument (`Pub(t)`) and changes `pc[t]` and no other thread's `pc`. A loop
  iteration that returns to the same label still changes `pc[t]` (route it through a label
  such as `top`). `confirm_counterexample` refuses a step it cannot attribute to one thread.
- **A loop over a shared container is one step per iteration** when another thread can
  mutate the container in between: the GIL can switch at the loop's back-edge.

## 3. Modules and interfaces

- A module's spec models only the operations the slice touches. It stays partial, and
  says so in its header.
- Publish the module's interface with `publish_module_interface`.
  - Its variables MUST be variables of the module spec, because the refinement mapping
    is the identity (**checked**: publish refuses non-spec variables).
  - Tag its operations `@code` with the exported operations they model. Partial interfaces are
    allowed: missing tags are recorded on the interface, surfaced where it is used, and review
    flags unmodelled change — but tag everything the interface promises.
- Check `refinement_check` after every change to the module spec. A failing refinement
  is either a bug in the module or an interface that promised too much. Say which, and
  why.
- A client module MUST `INSTANCE` its neighbour's published interface and change the
  neighbour's state only through the interface's operators. `module_check` rejects a
  client that writes a neighbour's variable directly (**checked**: direct writes refused).
  - If the client needs an operation the interface lacks, extend the provider's spec,
    never the client.
- Call `bind_interface_client` once a client relies on an interface. That records the
  version it pins.
- With a registry configured, the pin lives in the registry and checks resolve the
  pinned version, not the latest: a verdict names it (`published
  (reg:interfaces/<bundle>@<version>)`). Publishing a new version leaves `LATEST`
  alone; `promote_interface` moves it after stale dependants re-check
  (`dependants`, `recheck_plan`; see `change-guard.md`). A client reads a new version
  only when it re-binds.
- A module the slice touches that has no interface: pass it in `touched`. The verdict
  then reports it as unconstrained.

## 4. Properties

- Properties come from the property catalogue
  (`src/deixon_engine/catalogue/meta_patterns.yaml`), from the docs, tests and issues,
  and from the user. A slice proposal lists the catalogue's `meta_patterns` that its
  signals point to. For each one, start from its `template`, and honour its `assumptions`:
  for example, a liveness property needs fairness, or the check proves nothing (the skeleton's
  `Fairness` and candidate properties come from the person's F4 answers, section 1). A
  meta-pattern's `questions` are what to ask the person when the code cannot settle a
  property.
- Each property you report MUST have been shown falsifiable: `module_check` falsifies
  it, and an unrefuted property is listed as such (**No check**: unrefuted is labeled,
  not refused). A violated property is falsifiable by its
  violation; show also that it holds once the defect is removed (a control spec).
- If TLC times out on a data-heavy slice, Apalache can take over: annotate the spec
  with Snowcat `@type` comments (inside the declaration blocks — above the keyword is
  silently ignored) and re-run. Escalation is automatic on annotated specs; or pass
  `backend="apalache"` to `module_check` directly with `apalache_length`/`apalache_timeout`
  budgets. Only violations are adopted, so a bounded hold never passes as exhaustive.
  Apalache needs z3. A clean Apalache verdict is graded: `inductive` when its inductive
  check passes (Init, then one Next step from the invariants' conjunction), else `bounded
  hold` to the stated length -- quote the grade, never stronger.
- Every property definition MUST carry an English claim in the `\*` comment block
  directly above it (**checked**: `module_check` and `confirm_counterexample` refuse a
  cfg whose properties lack one, as `jit review` refuses the accept): one plain sentence
  stating what must hold, in the reader's terms ("No lost update: when both threads finish,
  every increment is counted"), not a restatement of the formula. The claim is what a human
  reviews and approves in the `jit review` step; an accept decision is refused for any
  property whose claim is missing, so a property without one can never become a blocking
  baseline.
- A control or isolation config that switches actions off on purpose carries
  `\* @control <reason>` in the .cfg; the dead-action lint then warns instead of refusing, and
  `first_look_report` lists its violations as expected, but only beside a real check: a cfg that
  is not a control, on the same spec or on the spec it is the control of. A control on a spec's
  only check is not an expected failure: its violation stays a model-level finding, labelled
  "marked as a control" (**checked**). Never mark the check that found a violation as a control. A control spec (a copy with the defect
  removed) lives beside the spec as `<Spec>Control.tla` with its own cfgs, or in `work/`, and is
  named in the report as a control. Under a control cfg (and for a spec whose cfgs are all
  control cfgs), TLA-ORPHAN accepts a property that any cfg beside the spec declares.
- A cfg belongs to the spec whose name it carries exactly: `<Spec>.cfg` or `<Spec>_<suffix>.cfg`
  (`TsCloseControl.cfg` is `TsCloseControl.tla`'s, never `TsClose.tla`'s). Name any other cfg's
  spec with `\* @spec <Spec>` in the cfg, or the first-look report lists it as unpaired and
  runs nothing.
- `\* @not-checked <reason>` on a property is the explicit opt-out: a property no cfg declares
  (one the falsifier cannot break, say) is otherwise refused by TLA-ORPHAN.
- Never report a property as holding if it is listed under "NOT shown able to fail".

## 5. Counterexamples and static confirmation

Static only, as `first-look.md` step 0 says: every counterexample below is settled from
the code alone.

- Confirm every counterexample statically: call `confirm_counterexample(root, bundle, module, cfg, service, profile)`
  (`confirm_composition_counterexample` for a composition spec). It runs nothing: it checks
  each preemption of the counterexample against the code (execution contexts, locks held,
  a thread switch point under the person's Python runtime) and each step's writes.
  - It needs each step's location: an `@at <file>: <fragment> [within <Class.method>] [occurrence N]`
    tag on the action, or `<Spec>.points.json` beside the spec. `within` takes `Class.method` or the
    full dotted name; `occurrence N` picks the n-th matching line (1-based) inside it. The lint
    refuses an `@at` that does not name exactly one line. `@overload` stubs do not count:
    `within Assembler.get` names the implementation. When a class defines a method twice (a
    debug variant under an `if`), `within Resource.acquire` picks the definition that contains
    the fragment; if both or neither do, name one by its place in the file:
    `within Resource.acquire.2` (the error lists the choices with their lines). A module prefix
    is accepted and dropped (`paramiko.transport.Transport.run`); quote the fragment (`"..."`)
    to keep leading spaces; `within` and `occurrence` may come in either order. On Go code
    use plain fragments: `within` needs a Python parse and refuses on Go files.
  - A **confirmed** result also carries `minimal_bounds` beside the trace: the smallest numeric cfg
    bounds at which the same violation still reproduces (lowered one step at a time, the checker re-run
    at each step), or the original bounds with a note saying the search stopped, when it did. Quote the
    smaller configuration when you retell the finding; never call a budget-stopped search minimal, and
    never let it change the verdict: it reports a shorter configuration, nothing else (**checked**: the
    tests name the field `minimal_bounds`).
  - A thread's final `pc` label, when it names an action, ends that thread's last step's region at
    that action's `@at` line: name it after the lower-case action, in any spec, not only deadlocks.
    A `pc` over `1..N` prints as a tuple and is read as one.
  - It needs every VARIABLE classified ("Classifying variables" below). It checks a step's
    write of Python state against the code's writes of it, and a step's write of external
    state against the client calls the step's code makes. It never compares a ghost, and
    lists every ghost as an assumption. An unclassified variable leaves the verdict
    uncertain. Its `variables` section says what was checked for each variable.
- **A security slice.** When `<root>/.deixon/security/<slice>.json` names this spec (`security/manifest.py`
  states the contract), the confirmation's reply also carries `admission`: the six gates, each one's verdict,
  and — only at 6/6 — the one sentence a security category may be stated in, with every limit beside it in the
  same field. Anything less comes back `temporal-only` and names no CWE. Never write a CWE, a severity or an
  exploit into a finding because the race looks hostile: the gates decide the category, and G5 needs a reviewer
  who did not implement the change.
  - G5's record has no writer in the product: no tool appends a reviewer's reading or verdict, so the manifest's
    review is written by hand, and G5's refusal says so. Never present that record as a tool's output.
  - G6's statement is the same kind of record: the manifest's owner appends the sentence by hand, and G6 refuses
    a statement appended by anybody else — on every statement record the manifest holds, not only the newest, so
    appending a run's sentence and then the owner's does not launder it. The limits are exactly the profile's six:
    nothing missing, and no hedge of your own added. The run writes evidence, never the sentence, so a slice whose
    evidence is complete still comes back 5/6 until the owner has appended it.
  - G4 refuses a control whose variant overrides a constant no transition reads (`TLA-PHANTOM-CAUSALITY`: the
    proof would be vacuous). Guard the action the control moves — e.g. the peer action reads the actor constant —
    so the override selects a behaviour rather than renaming a value nothing executes.
  - Its verdict is one of `confirmed`, `refuted`, `mismatch` (a step's writes or location do not
    match the code: fix the spec's tags or abstraction, or say why not) or `uncertain`. It does
    not check `Init`: an initial state the counterexample rests on is a premise you check by
    reading, and you MUST say that you did (**No check**: submit the draft to `check_report_draft`).
  - If every uncertain reason is an untyped-call flag (a receiver whose class the static facts
    do not know) or an unresolved-callee flag, re-check your `@at` anchors before assuming the
    flag is noise: confirm the tagged state's actual write lines fall inside the anchored
    regions (watch for writes in `__exit__`, in a different function than the anchor, or
    before the anchor line). The flag can mask a misanchored region — the confirmation will
    not convert until the region covers a real write. A `diagnostics` entry, when present,
    names where the tagged state IS written: start there.
  - A `diagnostics` entry with `"shape": "effect-timing"` carries the remedy in its `hint`: follow it.
  - A `diagnostics` entry with `"shape": "unlocated-step"` carries the fix in its `hint`: follow it.
    Treat repeated entries as a checklist: specs written without the location pass cannot be
    compensated downstream — locate every step before judging.
  - A `diagnostics` entry with `"shape": "derived-state"` carries the remedy in its `hint`: follow it.
  - A step whose blocking happens in code the caller supplies (a callback such as
    `get_time`, a user-held lock, test-harness code) is an *environment step*: it has no
    project location of its own, and locating it in the harness leaves the confirmation
    `uncertain` ("not inside a project function"). Model the environment's state as
    `@ghost` (the user's lock holder, the callback's effect), and anchor the modelled
    blocking step at the project call site of the callback — the line that calls it
    (`task.start_time = self.get_time()`), inside the project function that runs it.
    The ghost is then a listed assumption, as other ghosts are, and the window checks
    judge the project lines around the call. Only if the blocking has no project call
    site at all (pure harness interleaving with no callback into project code) is the
    spec stuck: say so, naming the environment step, and leave the verdict `uncertain`.
  - Every thread's final `pc` label MUST be a terminal label (`done`, `finished`, `fin`, `end`, `exit`,
    `exited`, `returned`, `stopped`, `completed`, `terminated`; a thread that ends by an exception uses
    one of these too, with a ghost recording the exception if the property needs it) or name an
    action (its lower-case name): a label that names neither leaves the thread's last region
    unknown, and the confirmation says so and stays `uncertain` (it names the action the label
    enables when there is one) (**No check**: unknown regions yield uncertain verdicts, not refusals).
  - For a deadlock, every blocked thread's final `pc` label MUST name the action whose `@at` is
    the blocking line (lower-case action name); a park inside a library call that blocks
    (`join`, `Executor.shutdown(wait=True)`, `Queue.get`) counts (**No check**: unknown regions
    yield uncertain verdicts, not refusals).
  - You MUST quote its verdict (`confirmed`, `refuted`, `mismatch` or `uncertain`) with every reason,
    every assumption and every open question it lists (`depends_on`), and you MUST say
    "branch conditions checked only in part" with it. Cite each confirmation's id with its verdict
    so the draft check verifies it against the record (**No check**: submitting the draft is
    agent discipline). A runtime or sharing question it lists goes to
    the person through `ask_deployment_question` (`python_runtime`) or
    `answer_sharing_question`; never answer it yourself.
  - Only a `confirmed` result reaches "statically confirmed": cite its id as
    `report_finding(..., confirmation_id=...)`. A `refuted` result is a model-level finding
    the code rules out, and you MUST give its reason (**No check**: submit the draft to `check_report_draft`); `uncertain` stays model-level.
- Never write a harness and never call `reproduce_counterexample` (or its composition
  twin): both are retired with running code. If a counterexample cannot be confirmed
  statically, it stays a model-level finding: say so in those words.
- `report_finding` records the evidence each finding reached, and refuses a bug whose
  evidence is below what the policy requires.
- Only a confirmation that confirmed may back `report_finding(status="bug")`. The tool
  refuses anything else.
- A counterexample with a single thread whose confirmation is `confirmed` is a
  deterministic defect at "statically confirmed":
  `report_finding(status="deterministic defect", confirmation_id=...)`.
- A confirmed static confirmation also has a `kind`, decided in the model: TLC re-checks the spec
  with each thread running whole calls, and then with one thread alone (`kind_reason` says what it
  found). Reached single-threaded makes it `deterministic` (report it as a deterministic defect);
  reached with whole calls but not alone makes it `race` (two threads in this schedule,
  `kind_order`); no failure with whole calls makes it `race` too (a switch inside a call is
  needed); and a re-check that cannot decide gives `undetermined` with the reason, never a default
  race. The kind is only as good as the model: state the spec leaves out (a dict swap that makes
  the serial orders safe) can make a switch-needing race read as a scheduling one.
- If you dispute a GIL verdict (`gil_reachable`), give the bytecode reason in the finding and
  in the report; the verdict stays the tool's until the person decides. A per-runtime `refuted`
  comes only from a window with no call at all (a C call switches when it returns, a Python call
  at its entry), no loop back-edge, no `with` and no attribute access that could run Python code;
  any other "no switch point found" is `uncertain`, with the reason. A GIL verdict is about the finding, not
  the one trace TLC printed: when the trace pauses at a line boundary the GIL cannot switch at, but the
  thread's check and use of the item have a switch point between them (a C call returning inside a line),
  the finding is `uncertain (GIL)` and the reason names that switch point; quote it, and never call the
  bug "free-threaded only" from such a trace. `gil_reachable: false` / "free-threaded only" now means no
  switch point exists anywhere between the check and the use. A worker context counts as one thread only
  when it is provably started once (one start site, not in a loop, in code that runs once). A refutation
  stands only when the failure needs the refuted pause: the tool re-checks the spec with that pause ruled
  out, and if TLC still finds the violation the check is `uncertain` ("does not need this pause"). A lock
  counts as held through a pause only if it is held on every path; a lock some branch releases gives
  `uncertain`, naming the release. Each runtime's reasons are in the record's `by_runtime_reasons`. Code that `async def` defines
  is judged by thread rules when an interrupting step runs on another OS thread (a coroutine
  scheduler driven on its own thread), and by asyncio rules only when everything runs on one loop. To say that
  modelled threads are tasks of one loop, use `\* @loop` (see "One event loop" below).
- `report_finding`'s `catalogue` is a meta-pattern id or alias from the property catalogue
  (`deadlock`, `data-consistency`, `interleaving`, ...); other text is refused with the list.
- A deadlock's model needs a completion step for the control: tag it `\* @saturation` directly
  above the definition, or name it `Done` guarded on every thread being finished (inferred, and
  the result says so). A single-thread self-deadlock needs no control: its serial run is the
  failing run.
- A finding that no longer stands (the spec was corrected, or reading refuted the claim) is withdrawn
  with `withdraw_finding(root, finding, reason)`; a corrected finding replaces the old one with
  `report_finding(..., supersedes=<index or title>)`. The log keeps both; the report lists the
  findings in force, and the withdrawn ones under `withdrawn_findings` with their reasons. A bug, a
  deterministic defect or a statically confirmed finding is withdrawn only with the person's yes:
  `withdraw_finding` asks them, quoting your reason, and until they agree the finding stays in force,
  marked `withdrawal_proposed`. Superseding one with weaker evidence or a lower status is refused
  (**checked**). Tell the person why you think it no longer stands; never re-report it weaker to
  get round the question. A reproduction first recorded as an ordering check and later shown to be
  a race keeps its one id: re-record under the same id and let the newer record carry the
  stronger claim (the supersede pattern with one id); withdrawals still name findings by index.
- Everything else is a model-level finding, possibly an abstraction artefact, and you
  MUST say so in those words (**No check**: submit the draft to `check_report_draft`).

## One event loop (asyncio tasks)

Coroutines that run as tasks of ONE asyncio event loop share its one OS thread: another task runs only
where the running one suspends, and a task that blocks in a synchronous call (a `threading.Lock`, `Event.wait`,
`Queue.get`, `time.sleep`) blocks every task on the loop. `confirm_counterexample` uses these rules only when
the spec says which threads are such tasks:

```
\* @loop L: Tasks
Tasks == {1, 2, 3}
```

- The tag is a comment line `\* @loop <name>: <thread ids>`. The ids may be literals (`1, 2`, `"a"`), `m..n`,
  a set, or the name of a definition or cfg constant that holds one. A definition over the cfg's constants
  is evaluated with their values: `Tasks == Closers \cup Readers`, `Tasks == 1..Threads`, nested definitions,
  `\cap`, `\`. What that cannot read (a set-builder, an operator call) is asked of TLC. Use one tag per loop.
- The tag is checked against the code, never taken on trust. Every step of a declared task must be one of these:
  - coroutine code: an `async def` or async generator, an `__await__` method, or a function only coroutine code
    calls;
  - synchronous code that the user's coroutines may call (a library's public function);
  - a done callback of an asyncio task or future (`task.add_done_callback(self._reset)`). The code must show that
    the receiver is asyncio's: a parameter annotated `asyncio.Task`/`asyncio.Future`, a local assigned from
    `create_task`/`ensure_future`/`create_future`, or a property annotated so. asyncio runs such a callback on the
    loop, so declare it in `@loop`. A `concurrent.futures` future's callback runs on the thread that completes it,
    so it is not accepted.

  A step that runs only on another OS thread (a `threading.Thread` target, an executor) gives `mismatch`, naming
  the step. A step in code no execution context reaches gives `uncertain`. So does a tag the tool cannot read;
  the reason names the expression it could not evaluate.
- An accepted tag is listed as an assumption: "threads 1, 2, 3 are assumed to run as tasks on one event loop
  (@loop L)". For a library, `depends_on` adds `library_usage`: whether applications make these calls from tasks
  of one loop. Quote both.
- Between declared tasks a pause needs a suspension point: `await`, `yield from`, `async with`, `async for`, or
  a yield of coroutine code. A delegation (`await f()`, `yield from f()`) suspends when `f` is coroutine code that
  may itself suspend (followed into `f`), or a standard-library asyncio coroutine (`asyncio.wait`, `sleep` ...);
  a delegation to code that never suspends is no suspension point; one whose callee cannot be resolved is
  unknown.
- An `@at` marks where a step starts, and its code runs to the thread's next `@at`. A suspension in the statement
  of the paused step's own `@at` line counts as the pause's switch point: the task is suspended mid-statement,
  before the rest of the step runs. So does one in the next step's own statement, after its first access. This
  holds only when nothing the task does on the far side of that suspension conflicts with the interrupting
  steps. You do not have to move an `@at` to the await inside a callee: `ret = yield from self._update(...)` is
  enough.
- Otherwise the decision is about the finding, not the trace, as for the GIL. A pause the counterexample needs
  where the task does not suspend is `refuted` only when two things hold:
  - the paused task's check-to-use span (its last read before the pause of what an interrupting step writes, to
    its next access of it) provably has no suspension, at instruction level;
  - TLC shows that the failure needs that pause.

  Anything else is `uncertain`, and the reason names the suspension point or what could not be resolved.
- A pause at a call boundary is never `refuted`. Between two calls of the code under test (`pause_reading()`, then
  `resume_reading()`) control is in the caller's code, which is not analysed and may await anything. So model the
  application as one task whose consecutive steps are separate calls; you do not need an extra task for the second
  call. The check treats a pause as at a boundary in three cases:
  - the step's code runs into another function, and the model does not show it is the same call. It is the same
    call only when the step's own `@at` line calls into that function (`await self._helper()`, then a step inside
    `_helper`), or when the task returns to a caller frame that its own earlier steps entered. A function the step's
    function merely can reach through some other call site is a separate call (for example, `connect()` can reach
    `_release_acquired()`, but the task's `release` was a call of its own);
  - the step's code runs back to an earlier (or the same) line of one function: a loop iteration or a second call;
  - the thread returns to its start label.

  The switch check is then `uncertain`, and its reason names the boundary. So is a check-to-use span that spans two
  calls. Only a window inside one call can be refuted.
- Deadlock: a task whose final label is at an `await` counts as parked only when another task of the loop is
  parked in a synchronous blocking call. The reason names that call. An awaited wait (`await ev.wait()`) blocks
  no thread. When no task blocks the loop's thread, a task parked at an await stays "no blocking call ...
  abstraction artefact".
- An attribute of a `threading.local()` (`self._flag.on = True`) is per OS thread. All tasks of one loop share it.
  Threads that are not declared tasks of one loop do not, and a write that another thread's step reads stays
  `uncertain`.
- In the kind check's whole calls, a task of one loop may be switched out at a label where its code may
  suspend, because a task's call spans its awaits. The kind reason lists those labels.
- A confirmed failure among the tasks of one loop has kind `ordering`, or `deterministic`. It is never a race, and
  there is no GIL question. It is `deterministic` when every order of whole calls fails, and also when a plain
  serial order of whole calls fails: only one task moves in the failing behaviour (one synchronous call that
  fails on its own), or the calls run one after another with no task inside a call while another moves, and
  every one is a call the application makes, not a callback the loop invokes (`f = ev.wait(); ev.clear();
  ev.set()`: one coroutine is enough). It stays `ordering` when the failure needs a task paused at an await
  inside its call, or a loop callback at a place in the order that the loop's events decide. The kind reason
  says which.
- The loop's own scheduling state (which task runs, whether a task is done) is not Python state of the code
  under test. Tag it `@ghost`: an unclassified variable keeps every confirmation `uncertain`.

### A project event loop (callbacks of a loop the code runs itself)

Some libraries run their own event loop instead of asyncio's: a library's own `Hub`, tornado's `IOLoop`. One thread runs
a `while` loop that calls the callables handed to it (`add_callback`, `add_reader`, `on_tick.add`) one at a
time, each to its end. The proposer finds such loops by structure and labels their proposals `one event loop:
project loop loop:<class> ...` (see `first-look.md`). To say that modelled threads are callbacks of such a loop,
name the loop by its class's dotted path:

```
\* @loop kombu.asynchronous.hub.Hub: Callbacks
Callbacks == {1, 2}
```

**These are real bugs, not a weaker kind of race.** Two callbacks of one loop never interleave inside each other,
but the loop decides their order, and other callbacks run between them. A timer callback can fire between two
callbacks of one connection; another connection's callback can run between a callback that checks state and the
callback that later relies on it; a close callback can run before a pending one that still uses the object. The
first callback's view is then stale: a lost update, a use after close, a check that no longer holds. All of this
happens on ONE thread, with no sharing question. "Ordering only" or "synchronous callbacks, no suspension" is
therefore never a reason to skip such a proposal: the order of whole callbacks is exactly what `@loop` models and
what confirm and replay check. The proposal says which callbacks touch the item and what could fail; model those.

A short example: a session's command callback reads `self.conn` and a later callback of the same session uses it,
while a timer callback of the same loop may close the session. Each process is one callback (one thread id per
callback), and the loop is named by the dotted class the proposal gives (`loop:<dotted class>` there). A sketch:

```
\* @loop pkg.ioloop.Loop: {Cmd, Use, Timer}
CONSTANTS Cmd, Use, Timer

Read(t)  == pc[t] = "start" /\ t = Cmd /\ seen' = conn /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED conn
Close(t) == pc[t] = "start" /\ t = Timer /\ conn' = NULL /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED seen
UseIt(t) == pc[t] = "start" /\ t = Use /\ pc[Cmd] = "done" /\ used' = seen /\ pc' = [pc EXCEPT ![t] = "done"]
\* the property: a callback never uses a connection that was closed after it was read
```

Each action is a whole callback (one step from its start label to `done`), so TLC explores every order of whole
callbacks the loop could pick, and no order splits a callback. A failing order (`Cmd`, `Timer`, `Use`) is an
`ordering` bug when confirm accepts the tag.

- The name is the class's dotted path, as the proposal's `loop:<class>` gives it (`loop:<class>` itself is
  accepted too). A base class names its one detected subclass: `tornado.ioloop.IOLoop` for
  `tornado.ioloop.PollIOLoop`, and the assumption says so. A bare name (`L`) is always an asyncio loop.
- A class that the facts do not detect as a project loop, or a name that is no class of the code, gives
  `uncertain`, and the reason lists the loops that were detected. Model with thread rules then, or say why the
  loop was missed.
- Each declared step must be one of these: a callable handed to that loop (the proposal's callbacks), code only
  such callables call, code the loop's own thread runs, or synchronous code the application's callbacks may call
  (a library's public function; `depends_on` then adds `library_usage`). A step that runs only on another OS
  thread (a `threading.Thread` target, an executor) gives `mismatch`, naming the step.
- An accepted tag is an assumption ("threads 1, 2 are assumed to run as callbacks of one project event loop
  (@loop ...)"), and `depends_on` adds the loop's own question, which the proposal also records: "Are `<Loop>`'s
  callbacks and `<Loop>.<handoff methods>` called only from the loop's thread?" Quote both. Nothing in the code
  proves that only the loop's thread calls them, so the answer is the person's.
- **Between whole callbacks** the loop runs other callbacks. A pause there is possible: its switch check passes
  (model `project-loop`). A pause is between whole callbacks when the thread is back at a label a thread starts
  at, when its step and its next step are separate calls (two callbacks; for calls that are not callables handed
  to the loop, the assumption says they are made from separate callbacks), when the thread does not run again,
  or at a `yield` of a generator callback that the loop resumes.
- **Inside one synchronous callback** no other callback of the loop can run. But this rests on the open question
  above, so it never refutes: the switch check is `uncertain`, its reason names the question, and it adds what the
  thread rules would say if some caller runs on another thread. It is never `refuted` and never "unreachable".
  Two calls that one synchronous function makes one after the other (`SSLIOStream.connect` calls
  `IOStream.connect`, then `wait_for_handshake`) may be inside one callback, so a pause between them is
  `uncertain` too. Refuting such a pause on an answer of "yes" is not implemented: the question has no answer
  store yet.
- **Cross-thread entries keep the thread rules.** A hand-off method that a thread context reaches, or a public one
  that takes a lock (say a `Hub.call_soon` under `_ready_lock`; the proposal lists them in `cross_thread`), runs
  on its caller's thread. So does a callback that a `threading.Thread` also runs. A pause that involves one is
  judged by the thread rules, and the reason says so; its kind is the whole-call re-check's, not relabelled.
- The kind of a confirmed failure among callbacks of one loop follows the asyncio rules above: `ordering`, or
  `deterministic` when one caller making the calls in order is enough. Callbacks the loop invokes are not such
  calls: their order is the loop's. It is never `race`, and there is no GIL question.

## The Java memory model (Java threads)

Java has no interpreter lock: any two statements of different threads may interleave.
`confirm_counterexample` records this as an assumption on every Java confirmation, and the
switch check always passes — a pause is never refuted for lack of a switch point. There are
no GIL windows and no suspension analysis to do on Java. What can refute a pause instead is
mutual exclusion:

- **Locks.** A lock held on entry to both steps' functions, from every context reaching
  them, refutes (lock identity by name: "a lock is one object across the threads, as the
  model's shared state implies"). A lock taken inside a step's region, and held or taken by
  the other step, is uncertain: a whole-function region cannot say where the pause is. So
  locate your steps: a located step (`@at`) is read between its location and the next, an
  unlocated one over its whole functions. An unlocated step whose function takes a lock
  anywhere turns every pause through it uncertain.
- **Monitors.** A `synchronized` method or block is a lock acquisition with a span: model
  the taking and the release as steps of their own. Tag who holds a monitor with
  `@code monitor:...` (the table under "Classifying variables" below): place the taking
  step's `@at` on the method's signature line or the block's line, and the releasing step's
  at the method's last statement. A `lock()` the extractor paired with its `unlock()` is a
  span the same way. A `tryLock` makes no lock-order edge (a thread that fails gives up
  rather than waits) and never counts as a deadlock park.
- **Volatile.** Two single `volatile` reads/writes of a field are ordered and atomic: not a
  race, so do not model one. A read-then-write in one function (`count++`, a check-then-set)
  still loses updates — model that. `volatile` does not protect a collection's contents:
  item and iteration accesses race as usual.
- **Construction and `final`.** Construction accesses and `final` fields are never live: do
  not model races on state published by a constructor or held in a `final` field.
- **Sharing.** Both steps only from the caller context depends on two user threads (or
  processes) acting on one object: quote the sharing assumption, since the facts pair
  contexts by class, not by instance.
- **Deadlock.** A thread counts as parked at its final label only on a line where it
  blocks: a lock entry (never a `tryLock`) whose lock another parked thread holds there, a
  blocking call with no timeout, or a project call reaching either. Anything else is
  uncertain.

## The Go memory model (goroutines and channels)

Go has no interpreter lock: any two statements of different goroutines may
interleave. `confirm_counterexample` records this as an assumption on every Go
confirmation, and the switch check always passes. What can refute a pause
instead is mutual exclusion or channel synchronisation:

- **Mutexes.** A `sync.Mutex`/`sync.RWMutex` Lock/Unlock pair is a span like a
  Java monitor; a `defer mu.Unlock()` runs to the function end (the extractor
  spans it so). A `TryLock` never counts as a deadlock park.
- **Atomics and `sync.Map`.** Single atomic ops are ordered and atomic; a
  read-then-write still loses updates. Mixed atomic/plain access to one
  address is still a race — model that.
- **Channels.** Model a channel as a buffer sequence plus a
  closed flag: `buf \in Seq(Value)`, `closed \in BOOLEAN`. A send appends
  when `Len(buf) < cap` (unbuffered: `cap = 0`, so a send is only enabled
  jointly with a receive — model the rendezvous as ONE action both parties
  take together, never two half-steps). A receive takes the head, or any
  value past `close` (model post-close receives as returning a fixed
  `Zero`). `close` sets the flag; a second `close` and a send-after-close
  are the `double-close` / `send-on-closed` patterns — assert their
  absence (`NoDoubleClose`, `NoSendOnClosed`) rather than assuming it. A
  `select` is nondeterministic choice over the currently enabled cases
  plus its `default`, if any; a `for ... range ch` loop is receives until
  `closed /\ buf = <<>>`.
- **WaitGroup/Once/Cond.** `Add(n)`/`Done`/`Wait` is a counter with a
  zero-gate; `Once.Do(f)` runs `f` at most once per `Once` (a reentrant
  `Do` from inside `f` deadlocks — the `once-reentrant` pattern).
  `Cond.Wait` must sit in a re-check loop like any condition wait.
- **Sharing.** As Java: caller-only pairs quote the sharing assumption.
- **Deadlock.** A goroutine counts as parked where it blocks: a mutex
  entry, a channel send/receive whose peer cannot come, a `Wait` whose
  counter cannot reach zero, or a project call reaching any of these.

Miniature (unbuffered ping-pong must not deadlock): the rendezvous is ONE
action both parties take together — never a send half-step plus a receive
half-step (that models a buffer of one, not a rendezvous):

```tla
VARIABLES pc, closed
Rendezvous(t1, t2) == /\ pc[t1] = "send" /\ pc[t2] = "recv" /\ ~closed
                      /\ pc' = [pc EXCEPT ![t1] = "sent", ![t2] = "done"]
```

Keep the sides separate only when the property is about one side's
progress (a send that must eventually have a peer), and say so.

## The Node.js memory model (event loop, workers, shared memory)

One main thread runs an event loop: synchronous code runs to completion, and
two loop callbacks interleave ONLY at an `await` (or an explicit yield). The
engine pairs loop accesses only across await boundaries, and
`confirm_counterexample` refutes a pause that no await separates. Worker
threads are true parallelism with NO shared heap except what is explicitly
shared:

- **Event loop.** Model each callback as atomic between its awaits: statements
  with no await between them never interleave — do not model a race there. An
  `await` is the loop's only switch point; two accesses race only if an await
  (or a worker step) separates them.
- **Workers and `SharedArrayBuffer`.** Plain variables, objects and closures
  are per-thread: never shared, never raced. Only bytes in a shared
  `SharedArrayBuffer` are cross-thread state. Single `Atomics` ops (`load`,
  `store`, `add`, `exchange`, `compareExchange`) are ordered and atomic; a
  read-then-write still loses updates, and mixed `Atomics`/plain access to
  one address is still a race — model that.
- **Message passing.** `postMessage` structured-clones its payload: the
  receiver gets a COPY, so model no sharing through plain messages. Only a
  transferred `SharedArrayBuffer` (or a listed `transfer` object) is shared
  after the send.
- **Deferral.** `setTimeout`/`setInterval` callbacks and `.then`
  continuations run LATER, after the current synchronous run and any awaits
  before them: a condition checked (or assumed) at scheduling time may be
  stale when they run. Model stale-precondition shapes as check-then-act with
  the check's age made explicit; never let a deferred callback run inside the
  scheduling step.
- **Child processes and cluster.** `child_process` and `cluster` workers are
  separate processes with separate heaps: no shared memory at all, only
  `.send` messaging (also cloned). A "race" across processes is
  message-ordering nondeterminism, not shared-state interleaving — model the
  mailbox, not the heap.
- **Sharing.** As Java: caller-only pairs quote the sharing assumption.
- **Deadlock.** A worker counts as parked where it blocks: an `Atomics.wait`
  with no matching `notify`, an await whose promise nothing resolves, or a
  project call reaching either. The main thread has no join: it parks only in
  `Atomics.wait` (which stalls the whole loop — model the loop as stalled
  while it parks).

Miniature (a wait/notify handshake must complete): the waiter's wait and the
notifier's notify are separate steps joined only by the flag — never one
joint action (that would model a rendezvous, not shared memory):

```tla
VARIABLES pc, flag
Notify == /\ pc[Notifier] = "notify"
          /\ flag' = TRUE /\ pc' = [pc EXCEPT ![Notifier] = "done"]
Wait == /\ pc[Waiter] = "wait" /\ flag
        /\ pc' = [pc EXCEPT ![Waiter] = "done"]
```

## Classifying variables

Every variable in a TLA+ spec's `VARIABLES` block MUST be classified as exactly one of four
kinds (**checked**: confirmation refuses TODO-marked unclassified variables). You classify a variable with one tag in a comment line directly above its name in the
`VARIABLES` block. The tag tells the checker what in the real program the variable stands for.
A variable with no kind is "unclassified". A variable that is genuinely unclassifiable
(a value no tag form reaches) carries `@unclassifiable: <why>` instead, with a real reason:
confirmation accepts it, and the verdict then reads `uncertain` — on the Python, Java and Go
paths alike, including when no step writes the variable at all.

```
VARIABLES
    \* @code kazoo.recipe.lock.Lock.is_acquired
    acquired,
    \* @external kazoo.client.KazooClient.create kazoo.client.KazooClient.delete
    nodes,
    \* @ghost
    attempts,
    pc
```

Decide each variable with these questions, in this order. Take the first answer that is yes.

1. **Does the variable model a value the Python program holds in memory?** Then it is
   **Python state**: `@code <name>`, where the name is the fully qualified Python name of
   where the value is kept:
   - an attribute of an object: `module.Class.attr` (`self.is_acquired` in class `Lock` of
     module `kazoo.recipe.lock` is `@code kazoo.recipe.lock.Lock.is_acquired`);
   - a module-level variable: `module.name`;
   - a local variable of a function: `module.Class.method.name` (or `module.function.name`). In Java,
     `package.Class.method.name`; a local assigned inside a lambda is the lambda's
     (`package.Class.method$lambda@<line>:<column>.name`, its name in `concurrency_facts`).

   Look for the assignment in the code (`self.x = ...`, `x = ...`) before you choose.
2. **Does the variable model a value that lives in another system, outside the Python
   process?** Examples are a ZooKeeper node, a database row, a file, a message on a queue or
   a key in a cache. Then it is **external state**: `@external <call> [<call> ...]`. List the client calls that **change**
   that state, each as a dotted, qualified method name:
   - a call into this project's own code by its full name: `kazoo.client.KazooClient.create`;
   - a call into a library as `package.Class.method`: `redis.Redis.set`,
     `psycopg.Cursor.execute`.

   List every call that changes it (create and delete, set and delete, insert and update).
   Leave out calls that only read it. Name the calls, never the state itself: no node path,
   table name or file name.
3. **Does the variable exist only so the spec can state or check a property?** Examples are a
   count of how many times something happened, a history or log of past steps, a flag
   recording that a step ran, or a helper that plays the part of a program counter. Neither the
   program nor any other system stores it. Then it is a **ghost**: `@ghost`. A ghost is never
   compared to the code.

Rules:

- A variable has exactly one kind. Two tags of different kinds on one variable (`@code` with
  `@ghost`, for example) are refused by the lint.
- **Never mark real state `@ghost`.** That includes Python state and external state, even
  when you cannot find its attribute or its client call. A ghost escapes the comparison with
  the code, so the check would pass without checking anything. If you cannot find where the
  state is kept or which call changes it, mark the variable `@unclassifiable: <why>` instead:
  an `uncertain` result is then the honest one. A variable the code does not write is that,
  and never a ghost, which is bookkeeping the spec itself keeps. A ghost whose name the code
  keeps an item under is named in the confirmation as an assumption, because a ghost is
  dropped from every step's `changed`/`mentions` and would otherwise pass unchecked.
- When the program keeps the same fact both in memory and in another system, ask which
  copy the spec's steps change. If they follow the in-memory field, the variable is Python
  state; if they follow the remote copy, it is external state.
- Put only names after a tag. Any explanation goes on a separate comment line, because every
  word after `@code` or `@external` on its line is read as a name.
- The per-thread program counter `pc` needs no tag.
- **A variable for who holds a lock** is Python state on the lock's attribute
  (`@code mod.Class._lock`). It is matched by the code's `acquire`/`release` calls or `with`
  blocks on that attribute, not by attribute writes.
- **State inside a container element** (`m.state` for `m` in `self._msgs.values()`) is Python
  state on the element's class (`@code mod.Message.state`).
- **State with no plain Python name** has a tag form (one token after `@code`, no spaces). Each is
  checked against the code like any `@code`: a step that writes the variable must make the write
  in its code region, or the confirmation is a `mismatch`.

  | the variable models | tag | a step writes it when its code ... |
  |---|---|---|
  | an iteration's snapshot or position (a dict's size check, `list(self.x)`) | `@code mod.Class.attr:iter` | runs a `for`, comprehension or `list`/`tuple`/`sorted`/... over it (also through a local bound once to `list(self.x)`) |
  | the value `x += n` (or `x = f(x)`) loaded before its store | `@code mod.Class.attr:tmp` | runs that statement, or its next step is anchored at it (the load half) |
  | an attribute of a parameter or local (`q._put` patched in `prepare(q)`), or of a module the code patches (`threading.get_ident`) | `@code mod.function.q._put` (the function, then the expression as written there) | stores, deletes (`del`, `delattr`), `setattr`s, mutates, or enters `with` on it |
  | who holds a lock or Condition kept in a local or parameter | `@code mod.function.lock` | enters or leaves `with` on it, or calls `acquire`/`release`/`wait`/`notify` on it |
  | who holds a Java monitor | `@code monitor:pkg.Class` (`synchronized` instance methods, `synchronized (this)`), `@code monitor:pkg.Class.class` (static ones), `@code monitor:pkg.Class.lockField` (`synchronized (lockField)`) | enters or leaves the `synchronized` method or block: place the taking step's `@at` on the method's signature line or the block's line, and the releasing step's at the method's last statement |
  | who holds a Go mutex kept in a struct field or a package variable | `@code mutex:Struct.field` (`Ledger.guard`), `@code mutex:pkg.Var` (`store.gate`) | calls `Lock` or `Unlock` on it (`defer mu.Unlock()` included), or runs the `select` arm that does: a lock is named by its holder, never by an attribute write |
  | state inside a library object: a Thread/Timer/Process/Future's life, a `queue.Queue`'s items | `@code threading.Timer.start threading.Timer.cancel` (the library methods that change it) | calls one of them (matched as `@external` calls are) |
  | a thread or process ending with no call: its target returns or raises, the process is killed | `@code multiprocessing.Process:ended` (also `threading.Thread:ended`, `threading.Timer:ended`, or a project subclass of one), beside the lifecycle methods: `@code multiprocessing.Process.start multiprocessing.Process:ended` | runs such an object's target (a `target=` the static facts resolve, or a `Thread` subclass's `run`) to its end, or reads `is_alive()` (and, for a process, `exitcode`) on one: where the code observes the end |
  | a length snapshot, and what a `range` over it has left (`n = len(self.x)`, `for _ in range(len(self.x), n)`) | `@code mod.Class.x:len` | calls `len()` on it, or runs the `for` header of such a range, or leaves its body through the loop's end (the next iteration, or the loop ending) |

  `:iter` and `:tmp` take any `@code` reference: an attribute, a module global, a local
  (`mod.Class.method.keys:iter`) or an attribute path. Tag every name the state goes by (each function that
  patches `q._put`). An iteration variable, a `:tmp` and a `:len` are per thread: index them by thread. A worker's
  end that no call makes is `:ended`: anchor the step that writes it where the target's code runs to its end (its
  `return`, or the line the thread leaves its loop from), not inside the loop. `:iter` is not a length snapshot:
  `range(len(self._processes), n)` iterates a range, not `_processes`, so tag what it has left `:len`.
  A holder variable for a Go mutex cites the mutex, not the field guarded by it: tag the state that says who
  holds it `@code mutex:Ledger.guard`, and the field the critical section writes (`Ledger.total`) as the
  Python state it is.
- **A value derived from state is not code state**: a variable tagged to a form the code never
  runs over that state (`:iter`, `:tmp`, `:len`) is bookkeeping, classified `@ghost` — its writes
  cannot be matched.
- **A file on disk** is external state changed through the builtin `open()`: tag it
  `@external builtins.open` (also `shutil.move`, `os.remove`, ... as the steps use them). A
  bare `open` is refused: a builtin is named by its module. `io.open` is the same call. A
  write through the file object `open()` returned (`f.write(...)`) counts as a change to that
  file. An `open()` whose mode only reads (`open(p)`, `open(p, 'rb')`) changes nothing, so it
  never stands for a step's write.
- **Sends through a project wrapper**: tag the library call (`@external socket.socket.send`).
- **Assumes a callee's behaviour** (the step calls a callee whose contract the spec relies on, but the callee itself is not this slice): tag the action with `@assume <callee>: <interface module> @ <file>: <fragment> [within <Class.method>]`, anchored like `@at` to the callee's own line. The `<interface module>` is a TLA+ module beside this spec in `Init /\ [][Next]_v` form stating the assumed behaviour. An anchor that does not resolve to exactly the named callee is refused by the lint. An in-tree callee is checked against its modelled behaviour within stated bounds; a callee not in the tree stays person-declared and is reported unchecked, never as checked. A change review flags a touched assumed callee; it does not refuse the review for it.
  The confirmation matches it through wrappers and untyped receivers by method name, and lists
  that as an assumption.
- **ctypes foreign functions** (a module global bound to `libc.name` or a `CFUNCTYPE` prototype):
  `@external <module>.<global>` (or `<module>.<lib>.<name>` when called as `lib.name(...)`). Such a
  call releases the GIL.
- **A Condition, Event or Semaphore's state** (its waiters, its flag) is Python state on the
  attribute holding it (`@code mod.Class._cond`); it is matched by `wait`/`notify`/`set`/`clear`/
  `acquire`/`release` and `with` on that attribute, so a lost wake-up can be confirmed.
- **One object under two names** (a queue created in one class and passed to another): tag either
  name; the facts map aliases to one canonical state item.

## Completing a drifted slice (both sides)

A review flags a skeleton-only slice as drifted when its shape changed (the tripwire's
`skeleton` entry, with the diff). To graduate it into a blocking baseline:

1. Complete the head spec for head code, sections 1–5 as usual.
2. Author the same slice for base code: copy the head spec and adapt the drifted parts
   (the skeleton diff says what moved). Each side's cfg sits next to its spec, same stem.
   A base verdict is meaningless unless its spec models base code: never transplant head
   property text onto a regenerated base skeleton and call that a base check.
3. Compare with `diff_check_slice(repo, base_ref, spec, base_spec, service, profile)`:
   each side is checked against its own tree (`breaks`/`restores`/`same`/`pre-existing`,
   or `unknown` when a side cannot be checked).
4. Confirm the failing side's counterexample (`confirm_counterexample`: head on `breaks`,
   base on `restores`) before reporting; only a `confirmed` result is a defect or a fix.
   Then graduate the head spec with `golden_review` and `golden_approve`, following
   `change-guard.md`.

## Reporting

Report outcomes, not artifacts (`start.md` step 3): the finding in the person's words —
which behavior breaks, under what interleaving or input — with the file:line evidence
behind it. A model-level result stays model-level in the report until it is statically confirmed or reproduces;
never lead with the spec, the state count, or the verdict word. Offer a guided
walkthrough (`tutorial_spec`) whenever a spec is first presented; walk the why, the
goal, and the code map in words, and offer the side-by-side excerpts before showing
any.
