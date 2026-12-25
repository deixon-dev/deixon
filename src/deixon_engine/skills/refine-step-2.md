# Skill: refine step 2: model them faithfully

- **Use when:** numbered requirements need carrying by model elements
- **Freedom:** low.
- **Load:** on demand, when `refine_done` or `open_questions` names this card in `next`.
- **Tools:** `pin_feature`.
- **Checked by:** `pin_feature` (it refuses an uncovered pair).

2. **Model them faithfully** (skill: alloy-authoring). Every requirement MUST be carried
   by at least one tagged element (**checked**: `pin_feature` refuses an uncovered pair).
   Model what the text says, not a better version — if two requirements conflict, model
   both: the conflict is the finding (**no check**: fidelity is agent judgment).
