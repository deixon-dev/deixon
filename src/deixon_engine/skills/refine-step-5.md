# Skill: refine step 5: ask the person

- **Use when:** the analysis reported findings for the person
- **Freedom:** low.
- **Load:** on demand, when `refine_done` or `open_questions` names this card in `next`.
- **Tools:** `ask_user`.
- **Checked by:** `ask_user` (it takes no answer).

5. **Ask the person** (`ask_user`) about each contradiction, allowed situation,
   never-applies rule, unimplied consequence, vacuous requirement and gap — in the person's
   domain words, with the example situation, never in Alloy (**no check**: agent judgment).
   The person's answer arrives by elicitation; you MUST NOT answer for them (**checked**:
   `ask_user` takes no answer).
   - A `never-applies` finding on an **assert** means the assert passes only because its
     trigger cannot happen: it checks nothing. Ask what would make the trigger possible,
     or whether the requirement goes (**no check**: agent judgment).
