# Skills generation policy

What belongs in an agent skill, what belongs in code, and how the line is enforced.
Source: the skills-generation research answer (board, 2026-12-03); numbers below are
fresh on this tree (`tools/dev/skill_lint.py`).

## The rule

Apply these questions to each sentence, in order:

- Q1: if a test could assert it, it is code (a tool or a result field).
- Q2: an obligation whose breach shows in a record is a refusal; the skill keeps one line naming it.
- Q3: narration of what a tool does goes in the docstring, refusal or `hint`, never in the skill.
- Q4: call order goes in `next` or the run state.
- Q5: per-input knowledge (a language, a diagnostic shape) is served by the tool that sees the input.
- Q6: only agent judgement and wording for the person stay prose, each obligation with a check marker.

## Today

279 unmarked-unprompted + 9 unmarked-prompted must-do sentences across 11 skills (353 total).
`model-slice` (833 lines) and `first-look` (507) are the two past the 500-line ceiling.
`workflow` (0 unmarked) is the model to copy. Three diagnostic shapes live in `model-slice`
while their `hint`s exist in `confirm.py`; 6 of 113 tools return `next`.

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
  real tool), and parse checks on fenced TLA+/Alloy examples; the one-home overlap test
  lands with the dedupe (item 2).
- A judgement-skill change is benched before merge: self-generated skills scored below
  none in SkillsBench.

## Rollout

Pre-0.6.0: (1) this policy, the ratchet and the tests; (2) one-home dedupe;
(3) `refine-requirements` to the standard. After 0.6.0: (4) operational skills to `next`;
(5) `model-slice` split by language; (6) `first-look` to a run state with `next`;
(7) triage of the remaining unmarked obligations. Items 5 and 6 each carry a bench: no
study shows code-moved prose improves deixon's own outcomes, so those moves must measure.
