# Skill: starting a deixon run

Goal: learn what the person is doing here with one question, then disappear behind the
work. The person picks a goal — a new system, a new capability, a bug fix, or a first
use on existing code — and from then on they think about that goal, not about specs.
A MUST here is a must-do.

## Steps

0. **Route, don't interrogate.** If the person's opening message already names the goal
   unambiguously (a system to build, something to add, a failure to fix), route directly
   to its skill and relay the framing line once. Otherwise call `begin_run` first, before
   any other tool; and call it first in every case when `.deixon/answers.yaml` (or
   `.deixon/answers.yaml`) is present, since the file counts only when `begin_run` froze it
   before any other read (**checked**): it asks once per project (a folder with code is never offered a new
   system) and returns the skill, the flow, and the first step. With `fresh=true` it
   starts over when the person says "new goal". On a first load (no run state yet),
   also call `integration_status` once, passing your visible MCP tool and skill names: offer
   each integration it lists (SDD specs as the requirements source,
   [Petra](https://www.petracode.co.uk/)'s solvers as cross-checks, the Elephant-Goldfish Model's design docs,
   a Lean package as a requirements source),
   record answers with
   `set_integration`, and never re-offer — the record decides, and a later manual install
   lights up next time.
   - **EGM (Elephant-Goldfish Model, Google's open-source design-review plugin).** Ask its two
     questions separately, through `ask_user` (kind `custom`), before reading or writing any EGM
     file: "Start the requirements from your EGM design docs?" (upstream) and "Write deixon's
     checked constraints where EGM's reviewers can read them?" (downstream). Record both answers in
     one `set_integration(name="egm", enabled=..., options={"upstream": ..., "downstream": ...})`.
     `read_egm_source` and `export_for_egm` refuse until the person said yes (**checked**).
     When `integration_status` reports `egm_drift`, tell the person which EGM doc changed since
     the requirements were numbered from it, and ask whether to re-read it.
   On a first load (no run state yet), after routing, call `choose_judge(root)` once (**checked**:
   a recorded choice is returned, never asked again): it asks the person whether deixon may call a
   model directly for small judgement steps, default no (their agent does them as today). Never re-ask
   in later turns; `judge_status(root)` reports the choice and spend any time. On a yes, offer setup at
   once (`read_skill("judge-setup")`).
1. **Relay the framing once.** The person hears, in your words: their code must pass
   machine-checked guardrails, built from their answers as you go; the specs live in
   `.deixon/` for review; the acceptance scenarios in plain English are the contract
   they actually read. Never open with checker names, state counts, or file paths.
2. **Follow the routed entry.** Every goal routes into the `workflow` skill at its
   entry: new system at E1, capability, feature and bug fix at E2, first use on
   existing code at E0, reviewing a change at E3. Meet the person where they are
   in every flow:
   a one-line goal is a fine start, and the workflow drafts and confirms
   from there — never demand expertise up front.
3. **Report outcomes, not artifacts.** Every progress report MUST be readable by someone
   who never heard of formal specs: what behavior is verified, what scenarios pass, what
   you need from them (**no check**: submit the draft to `check_report_draft`). Spec file names appear
   once, when first written, as reviewable artifacts — never as the substance of the report.
4. **Present the English contract for approval.** Before anything is built or changed, the
   person approves `scenarios.feature` (or the change's guardrails): given/when/then
   lines they can read. TLA+ and Alloy are the machine-checked shadow of that contract,
   and you say so when asked — never unprompted, never with syntax.

## Rules

- Never ask the person to read TLA+ or Alloy. Never paste spec syntax into a question,
  a report, or chat. The tools refuse it in forms; you refuse it everywhere else.
- Never re-ask the entry question in a project with run state. `begin_run` reports
  returning state; carry on from it.
- When a tool returns `paused_for_discussion`, explain the question and its options in chat, answer the
  question quoted in `their_question`, then call the tool again. Never answer for the person (**no check**:
  a conversation cannot be mechanised).
- Every claim about the design MUST still trace to a checked spec behind the scenes.
  Invisible is not optional: a property you report as verified MUST have passed its
  checker, and you MUST be able to name the spec and the verdict when asked (**no check**:
  no tool compares report prose to specs).
