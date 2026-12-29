# Skill: refining requirements with deixon

- **Use when:** prose requirements (or SDD/EGM/thread/Lean sources) need gap-checking and settling with the person.
- **Freedom:** high.
- **Load:** this router every run; one card per owed step.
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

- Step 0 (`refine-step-0`): slice a system document into features.
- Step 1 (`refine-step-1`): number the requirements.
- Step 1b (`refine-step-1b`): collect the spec-shaping assumptions.
- Step 2 (`refine-step-2`): model the requirements faithfully.
- Step 3 (`refine-step-3`): add "is this allowed" runs.
- Step 3b (`refine-step-3b`): ask about modelling choices.
- Step 4 (`refine-step-4`): run the analysis.
- Step 5 (`refine-step-5`): ask the person about each finding.
- Step 5b (`refine-step-5b`): confirm ambiguous answers.
- Step 6 (`refine-step-6`): edit the requirement, remodel, rerun.
- Step 6b (`refine-step-6b`): fresh readers, on past 5 requirements unless the person said no.
- Step 7 (`refine-step-7`): behaviour over time.
- Step 7b (`refine-step-7b`): outside inputs.
- Step 8 (`refine-step-8`): the done gate and scenario acceptance.
- Step 8b (`refine-step-8b`): export to EGM.
- Step 9 (`refine-step-9`): compose across features.
- Step 10 (`refine-step-10`): regression pins.
- Step 11 (`refine-step-11`): implement against the scenarios.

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
  action). List named goldens in the spec's cfg to count them re-checked (**no check**: agent action). If nothing is modelled yet,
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
