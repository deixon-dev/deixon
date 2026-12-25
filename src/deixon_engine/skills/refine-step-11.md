# Skill: refine step 11: implement against the scenarios

- **Use when:** step 8 accepted the scenarios and code is owed
- **Freedom:** low.
- **Load:** on demand, when `refine_done` or `open_questions` names this card in `next`.
- **Tools:** `model_derived_tests`.
- **Checked by:** `model_derived_tests` (positive, negative, scenarios).

11. **Implement against the scenarios (greenfield).** After step 8's scenario acceptance, write the code and the adapter,
    and pass `model_derived_tests` (positive, negative, scenarios) (**no check**: agent action). Fix the code first (**no check**:
    agent action); a scenario changes only with the person, by editing the requirement it carries. Concurrent code also owes
    confirmed slices of its shared-state interactions.
