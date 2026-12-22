# Skills generation policy

What belongs in an agent skill, what belongs in code, and how the line is enforced. The
numbers below are fresh on this tree (`tools/dev/skill_lint.py`, run with `PYTHONPATH=src`:
without the engine importable its tool-name and finding-kind sets come back empty and it
miscounts refusals and prompts).

## The rule

Apply these questions to each sentence, in order:

- Q1: if a test could assert it, it is code (a tool or a result field).
- Q2: an obligation whose breach shows in a record is a refusal; the skill keeps one line naming it.
- Q3: narration of what a tool does goes in the docstring, refusal or `hint`, never in the skill.
- Q4: call order goes in `next` or the run state.
- Q5: per-input knowledge (a language, a diagnostic shape) is served by the tool that sees the input.
- Q6: only agent judgement and wording for the person stay prose, each obligation with a check marker.

A skill is a specification run by a learned, context-sensitive interpreter and code is an
implementation run by a fixed one, so prototype a behaviour as a skill and move each part into code
as the need for guarantees rises — Q1–Q6 are that move applied sentence by sentence, and
every such move must still measure.

## Today

The must-do counts are the lint's, not hand-kept here: run
`PYTHONPATH=src python3 tools/dev/skill_lint.py src/deixon_engine/skills`
and read its `counts:` line (without the engine importable its tool-name and
finding-kind sets come back empty and it miscounts — see the header note
above). The per-file ratchet that pins those counts lives in
`tests/test_skill_lint.py` (`RATCHET_BASELINE`); `model-slice` and
`first-look` remain the two past the 500-line ceiling — count them with
`wc -l`, do not copy a number from here. `workflow` (0 unmarked) is the model
to copy. Each diagnostic shape's remedy is its `hint` (one home, `confirm.py`)
and the skill keeps a pointer bullet; 27 of 121 tools return `next`, counted
by `tests/test_tool_next_count.py` off the registration table and the 9 response builders that carry
it.

## Kinds

Four: router, judgement, authoring reference (served on demand, split per language), and
operational card (40 lines or fewer, with the sequence moved into `next`). "Stage
orchestrator" is not a kind: it fails the rule.

Every skill carries a header with five fields: use-when, freedom, load, tools named,
checked by. Skills stay MCP-served with a sha256 (one home), with optional open-format
frontmatter.

## Standard

- Length bounds: 100 / 250 / 40 lines by kind, 500 hard.
- Normative words: MUST, MUST NOT, never only, each marked.
- Enforcement (all in CI): the lint is a ratchet (unmarked counts per file never grow —
  `tests/test_skill_lint.py`), a tool-name existence test (every cited tool call names a
  real tool), parse checks on fenced TLA+/Alloy examples, and the one-home overlap test
  (one home per diagnostic shape and its remedy, one for the static-only rule — same file).
- A judgement-skill change is benched before merge: self-generated skills scored below
  none in SkillsBench.

## Rollout

Pre-0.6.0: (1) this policy, the ratchet and the tests; (2) one-home dedupe;
(3) `refine-requirements` to the standard (done). After 0.6.0: (4) operational skills to `next`;
(5) `model-slice` split by language; (6) `first-look` to a run state with `next`;
(7) triage of the remaining unmarked obligations. Items 5 and 6 each carry a bench: no
study shows code-moved prose improves deixon's own outcomes, so those moves must measure.
