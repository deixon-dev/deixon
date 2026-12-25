# Skill: refine step 3b: modelling choices

- **Use when:** the model makes choices no requirement states
- **Freedom:** low.
- **Load:** on demand, when `refine_done` or `open_questions` names this card in `next`.
- **Tools:** `ask_user`.
- **Checked by:** none (a silent choice is invisible to the tools).

3b. **Ask about your own modelling choices.** Before running the analysis, list every choice
   your model makes that no requirement states: types and ranges, accepted inputs, nesting,
   bounds, readings taken (**no check**: agent judgment). You MUST ask the person about each one through `ask_user` (kind
   `allowed`) before you rely on it (**no check**: the tools cannot tell a choice from a
   requirement). The requirement is then edited to state the answer. A choice you make
   silently is a gap the analysis cannot see, because the model already settled it. This is
   the Alloy-side counterpart of `unstated-guard` (step 7).
