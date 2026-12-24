# Skill: refining requirements with deixon

- **Use when:** prose requirements (or SDD/EGM/thread/Lean sources) need gap-checking and settling with the person.
- **Freedom:** high.
- **Load:** full read, every run.
- **Tools:** `ask_user`, `analyse_requirements`, `analyse_behaviour`, `pin_feature`, `check_pins`,
  `model_derived_tests`, `accept_scenarios`, `reader_brief`, `compare_readings`, `record_reading`,
  `run_fresh_readers`, `open_questions`, `nfr_questions`, `ask_deployment_question`,
  `design_slice_status`, `export_for_egm`, `read_egm_source`, `read_sdd_source`, `read_lean_source`, `check_grounding`,
  `refine_done`, `done_check`, `set_integration`, `tutorial_spec`, `check_report_draft`.
- **Checked by:** `refine_done`, `done_check`, the question-per-finding gates, `pin_feature`.

Goal: find the gaps and contradictions in prose requirements and settle them with the person.
Obligations use MUST, MUST NOT and never; each carries its check (**no check**: this line defines
the convention).

## Steps

0. **Slice into features (greenfield).** When the document describes a whole system rather than one feature,
   propose feature slices before step 1: one feature = one coherent behavior plus the data it owns; every
   functional requirement lands in exactly one slice; NFR requirements stay system-wide. Show the proposed cut —
   feature names with their requirement numbers and one line of rationale each — through `ask_user`, with the cut
   as the proposed answer, and record the approved cut as `## Feature <name>` headings in the document (**no check**:
   agent action). Verify the cut with `design_slice_status`: it reports unsliced requirements, thin slices, and
   per-slice @req coverage — re-check it as modeling proceeds, since a partial slice state blocks `refine_done`. Each
   feature then runs steps 1–8 on its own files (its slice plus the system-wide NFRs); composition across features
   comes after every feature is done. A functional requirement under no heading is a slicing gap: re-slice, never
   model it twice or drop it (**no check**: agent judgment).

1. **Number the requirements.** Rewrite the prose as one requirements document (**no check**: agent action), one
   requirement per line (`R1. …`). It is the only place requirement sentences live.
   **From EGM (upstream, only when the person chose it).** Call `read_egm_source`: number the sections it labels
   `what`; ask the person about each `unsure` heading; leave every `how` section in the EGM doc, never numbered and
   never copied (**no check**: sorting is agent judgment). Put `Source: EGM <file>` above the requirements (**no check**:
   agent action). The EGM doc stays EGM's: MUST NOT edit it (**no check**: agent action).
   **From SDD (upstream, only when the person chose it).** Call `read_sdd_source` for the kind present: number
   the truth files it returns except those marked `how`; never number proposals or constraints (**no check**: sorting is
   agent judgment). Keep the returned FR ids as given (duplicates arrive renumbered with the map in `renumbered`); point
   at proposals, never copy them (**no check**: agent action). Put `Source: SDD <dir/file>` above the requirements (**no check**:
   agent action). The SDD files stay theirs: MUST NOT edit them (**no check**: agent action).
   Route the returned signals instead of numbering them: ask each open question through `ask_user`, model each
   scenario as a `@req`-tagged action for scenario acceptance, and carry each `nfr` line into the NFR pass
   (**no check**: agent action).
   **From Lean (upstream, only when the person chose it).** Call `read_lean_source`: read grade and trust first, number the public theorem/lemma candidates it returns (never axioms or definitions), use context rows as vocabulary or `C` context, and put `Source: Lean <root>` above the requirements with a trailing `@lean <anchor>` on each numbered line (**no check**: agent judgment). Ask the person about any missing or ambiguous sentence (**no check**: agent judgment). The Lean files stay theirs: never edit them (**no check**: agent action).
   Ambiguities you notice while doing this become questions straight away.
   When the prose is thin — a line or two, no named operations or bounds — MUST NOT ask for more prose: draft
   candidate requirements yourself as guesses (the operations, the data, one bound, the lifecycle) and confirm them
   through `ask_user` in small batches (at most three questions per round), each showing the exact requirement text its
   answer would record (**no check**: drafting is agent judgment). A blank-page demand ("please describe the system in
   detail") is a failure of this step. Rich prose skips the drafting: number it, ask only its gaps (**no check**).
1b. **Collect the spec-shaping assumptions (greenfield NFR pass).** When the document describes a system to build,
   call `nfr_questions` (**no check**: agent action): it lists every owed assumption with what it shapes. For each owed
   dimension, work defaults-first: state your guess, its basis and impact, then ask through `ask_deployment_question` and
   record the answer (**no check**: agent judgment). Name the stack as R0 ("The system is built in Python/Java": the switch
   and memory-model rules follow it) (**no check**: agent action). Ask in user units but record only values that shape specs
   (**no check**: agent judgment); raw users, req/s, nines and milliseconds are never stored — record `step_bounds` in the
   parseable shape the question shows.
   A dimension the person will not settle is answered "deferred: <reason>": recorded and visible, and it passes the done-gate.
   An answer counts from the answers file only when it is the file the run began with (**checked**). Confirm the model when
   nothing is owed, then instantiate the `nfr:` patterns in the feature specs (**no check**: agent action); `step_bounds` the
   tools could not parse go back to the person.
2. **Model them faithfully** (skill: alloy-authoring). Every requirement MUST be carried
   by at least one tagged element (**checked**: `pin_feature` refuses an uncovered pair).
   Model what the text says, not a better version — if two requirements conflict, model
   both: the conflict is the finding (**no check**: fidelity is agent judgment).
3. **Add "is this allowed?" runs** for situations the requirements neither require nor
   forbid, each tagged `@question` and `@req` with the requirements it concerns (**no check**: agent judgment).
3b. **Ask about your own modelling choices.** Before running the analysis, list every choice
   your model makes that no requirement states: types and ranges, accepted inputs, nesting,
   bounds, readings taken (**no check**: agent judgment). You MUST ask the person about each one through `ask_user` (kind
   `allowed`) before you rely on it (**no check**: the tools cannot tell a choice from a
   requirement). The requirement is then edited to state the answer. A choice you make
   silently is a gap the analysis cannot see, because the model already settled it. This is
   the Alloy-side counterpart of `unstated-guard` (step 7).
4. **Run `analyse_requirements`.** It reports:
   - `contradiction` — no situation satisfies the requirements named;
   - `allowed` — a situation the requirements permit, with an example;
   - `never-applies` — a rule whose trigger cannot happen;
   - `gap` — a trigger nothing else causes: ask when it happens;
   - `consequence` — an expected implication missing from the requirements;
   - `uncovered` — a requirement nothing carries (your modelling gap: fix the model);
   - `vacuous` — a requirement that adds nothing as written;
   - `lint` — a modelling error (fix the model).
5. **Ask the person** (`ask_user`) about each contradiction, allowed situation,
   never-applies rule, unimplied consequence, vacuous requirement and gap — in the person's
   domain words, with the example situation, never in Alloy (**no check**: agent judgment).
   The person's answer arrives by elicitation; you MUST NOT answer for them (**checked**:
   `ask_user` takes no answer).
   - A `never-applies` finding on an **assert** means the assert passes only because its
     trigger cannot happen: it checks nothing. Ask what would make the trigger possible,
     or whether the requirement goes (**no check**: agent judgment).
5b. **An answer that does not pick exactly one reading.** Before editing anything, you MUST
   ask a confirming follow-up through `ask_user` that shows the exact edit you would make
   (**No check**: edits are agent actions; no pre-edit check).
   This covers `needs_follow_up` (**checked**) on a non-conforming answer to `choices`, and a
   free-text answer fitting more than one reading (**no check**: ask with `choices`).
   Apply the edit only once that follow-up is accepted (**no check**: agent action).
6. **Edit the requirement, never the spec**, to match each answer; then remodel and run
   the analysis again (**no check**: agent action).
6b. **Fresh readers.** On past 5 requirements unless the person said no: record a no with `set_integration(name="fresh-readers",
   enabled=false)` (**no check**: agent action). Below that, ask once (`ask_user`, kind `custom`): "Have two fresh agents, who
   never saw our conversation, read the requirements? It costs agent time and finds wording that can be read two ways" — and record the answer the same way (**no check**: agent action). When on, the done-gates hold until the **current** document has been read (**checked**):
   - **Readers the engine runs.** When the person set a judge command (`DEIXON_JUDGE_COMMAND`, or `DEIXON_READER_COMMAND` for readers) or chose the API, call `run_fresh_readers` instead of the two steps below (**no check**: agent action). It runs every reader itself, and only its readings count (**checked**). Ask its findings as below (**no check**: agent action); report its `warnings` (stripped ids, dropped facts) in passing — they need no questions (**no check**: agent action).
     Without an engine-run backend the readings you hand over are advisory: done needs the person's per-round waiver — ask the `readers-unproven` reason's `ask_user` call unchanged (**checked**: the gate holds without a waiver; a new document version asks again).
   - **Two independent readings, judged by Alloy.** Call `reader_brief(kind="formalize")` twice and hand each `brief` to
     a NEW subagent (a fresh context, never a fork of this conversation), as its whole prompt (**no check**: agent action).
     Save each answer as its own `.als` file and pass both to `compare_readings` (**no check**: agent action). Each
     `reading-differs` finding is a place the text can be read two ways: ask it through `ask_user` (kind `reading-differs`),
     with the situation told as a short story, like any other finding (**checked**: the gate needs a question per finding).
   - **A restatement.** `reader_brief(kind="restate")` to one more NEW subagent; pass its JSON to `record_reading`
     (**no check**: agent action). Ask every item it marks unclear (kind `unclear`, **checked**). Compare each
     restatement with what the person agreed: a mismatch is an `unclear` question too (**no check**).
   - You MUST keep the `canary` from each brief to yourself: never put it in a subagent prompt
     (**no check**: no check can prove a context was fresh). A reading that copies it is refused as not fresh.
   - Readings are of the current document: an answer that edits it means one more round before done. Run
     them when the open questions are nearly settled, not after every answer (**no check**: agent judgment).
   - Report the origin: checker findings, fresh-reader findings judged by Alloy, and advisory reader notes are different
     evidence (`open_questions` labels each; shared requirements go to the person together, per its `ask_together` list) (**no check**: agent action).

7. **Behaviour (TLA+).** When the requirements describe steps over time, write the TLA+ spec too and run
   `analyse_behaviour` (**no check**: agent action). Ask the person (`ask_user`) about each finding (**no check**: agent
   action): `can-get-stuck`, `never-served`, `interaction`, `unstated-guard`, `gap`. An `unstated-guard`
   means your spec forbids a step that no requirement's property forbids. Steps are checked whether or not they
   carry `@req`, when they write what a tagged property reads, so removing a tag does not clear one (**checked**).
   An `unstated-guard` is usually a place where **you** settled something the requirements leave open, for example "may a
   manager reject their own expense?". You MUST put it to the person as "is this allowed?", with the steps shown (**No check**:
   which question to ask is agent judgment). You MUST NOT keep the guard, drop it, or reword a requirement to justify it on
   your own (**no check**: agent judgment). If the answer is "no", the requirement is edited to say so and a property is added
   that checks it (**no check**: agent action).
   **Outside inputs.** While you write the TLA+ spec, tag every step that depends on an outcome from outside the
   system (**no check**: agent judgment): `\* @input <name>: <what, in the person's words>` — a database, a service, a device,
   a person or system elsewhere, a lookup, or a payment. Never tag values the person enters once recorded,
   the system's own clock and counters, or state the system holds itself (**no check**: agent judgment). When
   in doubt, tag (**no check**: agent judgment): one question too many beats a missed one. One input that guards
   several steps carries the same name and words on each (**checked**: the lint).
   - Weigh every `@req` step of Next **on its own** (**no check**: agent judgment). Each one that uses nothing outside
     says why above its definition: `\* @local: <why this step needs nothing from outside>`, in the person's words, a
     different why for each step (**checked**: the lint refuses a copied why; `refine_done` refuses with `inputs-undeclared`,
     naming steps with none of `@input`, `@unknown`, `@local`). If you cannot say why a step needs nothing from outside, it
     probably does: tag it `@input` (**no check**: agent judgment).
   - Until the spec also tags an `@input` or says `\* @inputs none: <why>` on Next, `inputs-undeclared` holds
     as well (**checked**). Write "none" only when every step says `@local` (**no check**: agent action).
   - Either way, the person confirms your claim: `refine_done` gives an `inputs-confirm` reason with the exact
     `ask_user` call, quoting your "none" and its why, or the inputs you tagged. Ask it **unchanged** (**checked**:
     the answer is found by that text; any change to the claim asks again). If they name something outside, tag it,
     drop any "none", and ask what they say (**no check**: agent action).
   - Each `@local` why is put to the person verbatim, step by step ("Approve says it uses nothing outside: ...
     Right?"), and `refine_done` holds until every step is confirmed (**checked**: one `inputs-confirm` reason per
     `@local` step). A "No" means the step uses something outside: tag it `@input` instead (**no check**: agent action).
   - Call `analyse_behaviour` (pass `root`): it reports an `unknown-input` finding per input (**no check**: agent
     action). Ask it through `ask_user` with the kind, question, choices and requirement ids the finding gives,
     **unchanged** (**checked**: the answer is found by that exact text; a reworded question stays open).
   - For Stop, Wait or the person's own words, add a Next step tagged `@unknown <name>` (and `@req`) that models
     the input being unavailable as they answered (**no check**: agent action). It must fire (**checked**); its
     acceptance scenario shows the person what you modelled. For Go ahead, add none (**checked**).

8. **Done** when `done_check` (Alloy) and `refine_done` (TLA+) both say so: no open question, no contradiction,
   every requirement carried by a property shown able to fail, and every scenario accepted by the person. Accept
   with `accept_scenarios`: by elicitation (which requires the accept record) when the client has the channel, else
   by transcribing the person's in-chat approvals as scenario digests into the answers file's `scenarios.accepted`
   and re-running the tool; the transcribing stays on you (**no check**: agent action). Never record an acceptance the
   person did not give (**no check**: agent action). `refine_done` lists answers-file acceptances under
   `accepted_via_answers_file`, flagging any from a file that changed after the run began: show that list to the person
   in your final report (**no check**).
   - When readers are off, the final report MUST say `fresh readers: off` in those words: pass it in `must_contain`
     (**no check**: `check_report_draft` verifies a submitted draft; the call is agent discipline).
   A requirement the gates have seen stays until the person agrees it goes: deleting it gives a `requirement-removed`
   reason with the exact `ask_user` call. Ask it **unchanged**; on any answer but "Yes, remove it", put the requirement
   back (**checked**).

8b. **To EGM (downstream, only when the person chose it).** After done, call `export_for_egm` with the
    requirements, the model and `scenarios.feature` (**no check**: agent action): it writes `deixon-constraints.md`
    into EGM's artifact directory, naming each requirement id, what carries it and its scenarios, without copying
    a sentence. Tell the person where it is (**no check**: agent action); `/egm-review` can read it beside a design —
    ask before linking it from their EGM design doc.

9. **Compose across features (greenfield).** After every feature passes step 8 on its own files: merge the edited
   per-feature requirements back under their `## Feature` headings — an id edited in two features, or one the composed doc
   never defined, refuses: re-slice, never model one requirement twice or invent ids (**no check**: agent action). Then author
   the merged Alloy model reusing the per-feature paragraphs, run `analyse_requirements` on the merged pair, and resolve
   cross-feature contradictions and interactions with the person like any other finding (**no check**: agent action). Requirements
   two feature models carry are the composition hotspots: confirm each shared one deliberately (**no check**: agent judgment).

10. **Regression (greenfield).** Pin each done feature (`pin_feature`); run `check_pins` before starting each new feature
    and after any composition edit (**no check**: agent action). A breakage names the offending feature: fix forward in the
    new work (**no check**: agent judgment). Re-pin only to bless intended new bytes, never to silence a breakage
    (**no check**: agent judgment).

11. **Implement against the scenarios (greenfield).** After step 8's scenario acceptance, write the code and the adapter,
    and pass `model_derived_tests` (positive, negative, scenarios) (**no check**: agent action). Fix the code first (**no check**:
    agent action); a scenario changes only with the person, by editing the requirement it carries. Concurrent code also owes
    confirmed slices of its shared-state interactions.

## A feature in an existing system

When the run's goal is a new feature (the folder holds code), the flow above runs per-feature with these changes:

- **Name the feature first** and put its files under `.deixon/features/<name>/` (requirements document, Alloy model,
  TLA+ spec), never beside code mode's slice specs (**checked**: `pin_feature` refuses files outside the feature's folder
  on a feature run).
- **Write the context.** Under `## Context` in the feature's document, number the existing behaviour the feature relies
  on as `C1`, `C2`, … sentences. Put each to the person like any requirement ("is this how the system behaves today?")
  (**no check**: agent action).
- **Carry context as facts.** The models state each context sentence as a fact, so a new rule contradicting stated
  behaviour fails exactly as a greenfield contradiction does.
- **Show what is assumed.** Context requirements are listed as assumed by `refine_done` and `done_check` — stated by the
  person, not checked against the code. Show that list in the step-8 report; it is never a reason to block, and never hidden
  (**no check**: agent action).
- **Ground what the code models (FX-b).** Where a published module interface (or an accepted golden property) covers relied-on
  behaviour, mark it: `@grounded <interface>:<operation>` or `@grounded golden:<property>` on the context sentence. Then run
  `check_grounding` on the feature spec: it refuses unknown interfaces, operations and goldens, refuses a spec that re-states an
  interface instead of instancing it, runs the composed check, and discloses partial coverage per target (**no check**: agent
  action). It records each target's content; when a grounded interface is re-published or a golden re-approved
  since, `refine_done` and `done_check` list `stale-context` until `check_grounding` runs again (**checked**:
  `refine_done`). That catches a changed contract, not drifted code: a code change nobody re-publishes moves nothing.
  List named goldens in the spec's cfg to count them re-checked (**no check**: agent action). If nothing is modelled yet,
  model the touched modules in
  code mode first (`model-slice`, then publish): until then the feature check is limited to stated context — say so (**no check**:
  agent action).
- **Pin at the end**, as in step 10 (**no check**: agent action).

## Reporting

Report outcomes, not artifacts (`start.md` step 3): what behavior is verified, what scenarios pass, what you need
from them (**no check**: agent action). Before anything is built, the person approves `scenarios.feature` — the
given/when/then contract in their words — never the TLA+ or Alloy behind it (**no check**: agent judgment). Offer a
guided walkthrough (`tutorial_spec`) whenever a spec is first presented (**no check**: agent action): walk the why, the
goal, and the code map in words.

## Phrasing

- **The question comes first, alone.** The `question` is the one thing you are asking, in one sentence; the form
  shows it at the top.
- **Then the details:** why you are asking, and what the requirements say now, in `details`.
- **Then the possible answers.** When the question has a small set of sensible answers, pass them as `choices`
  (**no check**: agent action). Write each choice as the decision it would record, never as "option A" (**no check**:
  agent judgment).
- One question per finding; name the requirements by number and quote nothing longer than needed (**no check**).
- **Offer the way out.** The form has no "explain this" button, so you MUST build one in: make the last choice
  "None — I need to discuss" whenever the options are subtle enough to confuse, and treat its selection as a discussion
  opener, never a decision (**no check**: form design guidance). When the 280 characters have room, add one sentence to
  `details`: "Unsure? Back out and ask me first — nothing is recorded yet." (**No check**: form design guidance).
- Show the example as a short story, not as atoms (**no check**: agent judgment).
- You MUST translate a finding's situation into one or two plain sentences with names, or leave the example out
  (**No check**: submit the draft to `check_report_draft`).
- You MUST keep the whole form within 280 characters (**checked**: over-long forms refused). Shorten the details
  first, then the example (**no check**: agent action).
- Never paste the trace or instance the tools return (**no check**: agent judgment).
- Spec syntax in the form is refused (`QuestionRefused`), and so is a form over 280 characters (**checked**).
  Whether your sentences tell the situation faithfully is yours to get right (**no check**).
