# Skill: refine step 4: run the analysis

- **Use when:** the model is ready for analysis
- **Freedom:** low.
- **Load:** on demand, when `refine_done` or `open_questions` names this card in `next`.
- **Tools:** `analyse_requirements`.
- **Checked by:** `analyse_requirements` (the findings it reports).

4. **Run `analyse_requirements`.** It reports:
   - `contradiction` — no situation satisfies the requirements named;
   - `allowed` — a situation the requirements permit, with an example;
   - `never-applies` — a rule whose trigger cannot happen;
   - `gap` — a trigger nothing else causes: ask when it happens;
   - `consequence` — an expected implication missing from the requirements;
   - `uncovered` — a requirement nothing carries (your modelling gap: fix the model);
   - `vacuous` — a requirement that adds nothing as written;
   - `lint` — a modelling error (fix the model).
