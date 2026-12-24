# Skill: refine step 7: behaviour (TLA+)

- **Use when:** the requirements describe steps over time
- **Freedom:** low.
- **Load:** on demand, when `refine_done` or `open_questions` names this card in `next`.
- **Tools:** `analyse_behaviour`, `ask_user`.
- **Checked by:** `analyse_behaviour` (the findings it reports).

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
