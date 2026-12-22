# Skill: reviewing a change with deixon (code mode)

Run this before submitting a change, or when someone asks you to review a diff. A MUST
here is a must-do. The review tool refuses what it can check.

## Before you call the tool

1. Regenerate the skeleton of every module the diff touches
   (`generate_skeleton(..., write=True)`). Then refine **only** the agent elements whose
   `@code` symbols the diff touched, plus those `revisit` lists.
   - You MUST NOT touch any other element. `review_diff` refuses a head spec that
     re-targets an element's `@code` symbols or adds/removes one without touched code, and
     it refuses a hand-edited `@origin generated` element (**checked**). A body-only edit to
     an existing element with unchanged `@code` symbols is allowed as a spec-only change and
     classified by its base/head verdicts, so it is still not a free pass.
2. If the change alters what a module promises its clients, update and republish its
   interface (`publish_module_interface`). Never leave a module spec that no longer
   refines its interface unexplained.

## Call the tool

Use `review_diff(base_root, head_root, service, profile, store)`, or `review_commits(repo,
base_ref, head_ref, ..., store)` for git refs. Use the production-like profile unless the user
names another. `store` names the golden store to judge the change against (a file path); without
it the review reads the repository's registered pointer, `<pkg>/.deixon/golden.json`, and both tool
and skill say so in the result's `golden` block.

## Report, in this order

0. **The golden's judgement** (`golden`), before anything else. The review consulted the golden
   store and says what it claims, on which bytes, and which items refuse or warn. A refusal is the
   review's verdict and ends the report there, in the person's words: say what the approved claim
   was and what the change does to it, rather than calling the change itself clean. Each item names
   one sentence in the report's `golden` list, quoting the approved `claim` where it has one
   (**checked**: `check_review_report` refuses a missing item, an extra one, or a sentence that
   does not quote the claim). A `golden.claim` of "none" is reported as "no golden claim", not as a
   clean change: the block's note says why.
1. **Properties the change restores or breaks**, with each verdict's profile line, led by what each one
   means (`implications`). Each entry carries the property's `claim`, the `counterexample` from the side
   that fails (`head` for a break: what the change allows; `base` for a restore: what the change stops) as
   steps and a plain-words `scenario`, the `code` it runs through (`file:line`), and a `test_outline` in the
   project's language, marked NOT EXECUTED (or `test_outline_reason`).
   - For each entry you MUST write one sentence in the person's domain words: what a user of the system sees
     when the scenario happens, citing the scenario (`in_words_owed`). Quote the claim; never invent one.
     Then call `check_review_report` with the report (`entries`: one per broken or restored property, each
     with `spec`, `property`, `effect`, `sentence`, `scenario`; `clients`: one per out-of-clone client, each
     with `client`, `sentence`); fix what it lists and call again until it passes
     (**No check**: E3 submission is agent discipline; E2 completion refuses without a pass).
   - `claim_missing` means the spec's author wrote no claim above the property. Say so, and ask for one.
   - The counterexample is the model's. Before calling a break a bug, confirm it against the code
     (`confirm_counterexample` gives the verdict; `report_finding` refuses bug status without
     its id).
   - **Behaviour comparison** (`equivalence`, beside the properties above): for each paired
     **TLA+** spec whose base and head checks are both modelled (TLA+-only: the Alloy path via
     `_review_als` is not wired, so an Alloy-only pair gets no line), whether every head trace
     stays within the base trace set — reported within its cfg bounds as behaviour-preserving
     within bounds, never as unqualified equivalence, or as a diverging trace (**checked**: the review's `equivalence` lines carry their bounds). A confirmed
     divergence is a `breaks`-style `introduced` entry above and owes the same one sentence,
     quoting the subset claim (**checked**: `check_review_report` refuses an implications
     entry with no sentence). A `diverges-unconfirmed` or `omitted` result is named in the
     review's `equivalence` lines only — it never joins `implications`, so no report sentence
     is owed for it: say it was not confirmed against both versions' code (never call an
     unconfirmed divergence confirmed); for an omitted pair name why no comparison was made (no shared
     identity mapping, or a side that could not be checked) (**No check**: the wording is
     agent discipline; the gate checks only sentences for implications entries).
     Report the bounds with every line: the claim is only as strong as the cfg constants,
     the profile and the identity mapping it was checked under (**checked**: the review's
     equivalence line carries its bounds).
   - **Three-way review** (`review_diff` with a feature item and a `delta_spec`): the comparison is
     `head ⊆ base ∪ delta` — a head behaviour outside the base trace set is justified only when the
     delta requirement model allows it. A clean line reads "no unjustified new behaviour within bounds",
     and a head behaviour in `head \ (base ∪ delta)` is a `side-effect-candidate` with its statically
     confirmed trace, labelled `unrequested change` in the `provenance` block. A feature item whose delta
     is not supplied is omitted, not silently read as a plain `head ⊆ base`. The Alloy arm is TLA+-only
     here: an Alloy-only pair gets no three-way line.
2. **The spec diff in plain words**, exactly as returned.
   - Renamed specs pair across sides before the diff: TLA by the cfg's declared properties,
     Alloy by the module line. Unique matches only — zero or several candidates pair nothing.
3. **Interfaces.** Say whether the review stopped at an unchanged, still-refined
   interface. If it did not, list every client re-check and its outcome.
   - Every client listed under `out_of_clone_clients` MUST be named, with the version it
     pins (**No check**: submit the report to `check_review_report`; E3 submission is agent
     discipline). Those re-checks are handed to whoever has those modules. The version-less
     unknown flag (`<bundle>: base pin registry unavailable; out-of-clone clients unknown`)
     names no client: report it as its whole sentence instead.
4. **Deployment changes**: what changed per profile and what re-checks found.
   - The new deployment model is UNCONFIRMED until a person confirms it through
     `confirm_deployment_model`. Say so.
5. **Drift, unmodelled change and stale models.** Drift means code changed under a spec element that
   did not: re-read that code. Unmodelled change means code no spec covers. Neither is
   evidence of correctness.
   - `stale_models` names each model the change leaves incomplete: a touched function the
     model does not cite writes the state its cited functions write, or calls a writer of it.
     Its re-check staying clean says nothing about that path. Add the function to the model
     as an operation (cite it with `@code`) and check it again; then the re-check can break.
6. **Touched proposals** (`touched_proposals`): the slice proposals, in every track, whose
   functions or writers the change touched, unscreened first.
   - Each carries `origin`: `introduced` (new with this change), `touched` (the change
     edits its code) or `pre-existing` (there before, code unchanged). Re-checked specs carry
     `origins` per module: `introduced`, `resolved`, `pre-existing` or `no-base`. Lead with
     introduced, then touched; never call a pre-existing one the change's bug. `origins.summary`
     is the one-line count.
   - Submit the touched list with the report (`touched`: one id per introduced or touched
     proposal, introduced first; unknown-origin ids too, anywhere; pre-existing stay in the
     summary). The check verifies the set and the order (**checked**: `check_review_report`
     refuses a missing, extra, pre-existing, or misordered id).
   - **Read `decision_changes` to the person first**. The review used the base's answers,
     policy, screen records, scenarios, questions, deployment answers and driver files. Each
     change the head makes to them is listed there and applies only once the person accepts
     it. Never treat a head-side answer as given, and never report the review as if it had
     used one.
   - Name each with its track, rank, `how` ("writes its state" or "in its functions") and
     `status`.
   - An unscreened proposal the change writes into is the cheapest slice to examine now: it
     gets a lazy check by default (below).
   - A flag is not a finding. Never report a touched proposal as a bug (unconfirmed
     findings cannot take bug status at filing).
   - A touched proposal with `settled` was falsified by an earlier screen. A change that
     touches it lapses the settlement (`lapsed: true`), so read it as new: the change is the
     reason the earlier verdict may no longer hold.
   - A `structural` proposal flagged "in its functions" through `container_callers` means the
     change adds or changes a caller of a method that writes that structure. The lazy check
     takes it as an Alloy model (below).
   - A `drift-queued` status means a headless run flagged skeleton drift and queued the slice
     for graduation. Drain the queue with `drift_queue(root)` and graduate each pending slice
     (`model-slice.md`, "Completing a drifted slice"); a slice with a screening record drops
     out of the queue on its own.
7. **Assumed callees touched** (`assumed_callee_touched`): a change touched a callee an `@assume` tag anchors to, named with the spec and action and its assumed interface.
   - Read it as a cue to re-check that assumption against the changed callee. A flag is not a finding and does not refuse the review: the edit may be behaviour-preserving.
8. **Precondition calls** (`precondition_calls`): every call the change adds from a function
   it touched to a method whose doc states a precondition, with the sentence and its kind
   (`argument` or `lifecycle`).
   - Read the caller: does it ensure the condition before the call? Quote the sentence.
   - A flag is not a finding. When the condition is about the structure the callee writes,
     the structural proposal for its class (if one is flagged) is how to check it.

## An instruction–code blend read

When the person asks for one, or the tree's behaviour comes as much from its instructions as from its code: call `instruction_slices(root)`. It reads one review-root as a blend of agent instructions (skills and tool declarations included) and code, measures the instruction share of non-blank lines, and refuses both poles (code-only and instruction-only) with a construct-scope note (**checked**: the pole refusal carries the measured composition). Report an obligation only against one quoted instruction line and one located code path, and never report a correspondence between the two as checked (**No check**: the join is checked by the tool; the sentence is agent discipline). The mechanism and its limits are stated once, in the user manual's Blends section; read them there rather than restating them here.

## The lazy check (a touched slice, examined during the change)

By default, whenever the change touches a proposal, unless the person says not to:

1. Call `lazy_check(base_root, head_root, budget)`. The budget is 3 unless the person says
   otherwise. It returns, per slice, a skeleton written under `.deixon/lazy/<id>/` and the
   property templates and questions of its meta-patterns.
2. Refine each skeleton into the slice's property, as `model-slice.md` (beside this file) says: the same
   rules, `@at` lines included.
   - A skeleton you cannot turn into a falsifiable property is skipped. Say why.
3. `tla_check` it (lazy skeletons are bare specs with no bundle; a spec that
   lives in a bundle with a deployment profile is checked with `module_check`
   instead). If TLC finds a counterexample, call `confirm_on_both(base_root, head_root,
   bundle, spec, cfg, proposal)`. It is recorded in `.deixon/slices/lazy.jsonl`, so the
   next review shows the slice as `lazy-checked`.
   - When the change edits the modelled function itself, one spec cannot model both
     trees faithfully: write one spec per side (`model-slice.md`, "Completing a drifted
     slice") and compare with `diff_check_slice(repo, base_ref, spec, base_spec,
     service, profile)` instead of `confirm_on_both`. The pair is model-level until
     confirmed: on `breaks`, confirm the head counterexample with `confirm_counterexample`
     before reporting; on `restores`, confirm the base one. Then report `breaks` as
     introduced, `restores` as fixed, `pre-existing` as existing, `same` as neither,
     and `unknown` as open (say which side could not be checked and why).
   - **A structural slice** (`kind: "alloy"`) comes as an Alloy skeleton of its class on both
     trees (`base_path`, `head_path`). Write each tree's model: the operations its code has
     (the head model adds the touched callers' paths, cited with `@code`) and the claim (the
     proposal's quoted invariant, or the stated precondition the new caller must keep). Then
     `alloy_on_both(base_root, head_root, base_model, head_model, proposal)`. It runs
     `alloy_check(mode="code")` on each and classes the pair; `alloy_check` refuses an assert
     that cannot fail, which is the Alloy side's control. The result is model-level: say so.
4. **The control, before any class is reported.** A confirmation needs one:
   - **When a later fix of this slice exists** (a history replay), run `confirm_on_both` again
     with the fix as head. It must class the pair **fixed**. If it is still confirmed, the
     property is not the bug's: drop it.
   - **Otherwise**, check the spec again with the race removed (each thread's steps run
     atomically, or one thread only). TLC must find no violation. A violation there means the
     property fails in a sequential order, not by interleaving: drop it.
   - Say which control ran and what it gave.
5. Report the class:
   - **introduced** (confirmed at head only): a statically confirmed defect this change
     brings in. Report it with `report_finding` (the head confirmation's id).
   - **fixed**: the change removes a statically confirmed defect. Say so; it is evidence for
     the change.
   - **existing**: a statically confirmed defect the change works near but did not cause.
     Report it as existing.
   - **neither**, or **open**: say what each side gave. Never turn an open class into a
     finding (bug status needs a confirmation; open stays reportable as model-level).

A counterexample in a review is a model-level finding until `confirm_counterexample`
confirms it statically.

If the repository keeps a golden store, also guard the change with `golden_run`, following
`change-guard.md`, beside this file.
