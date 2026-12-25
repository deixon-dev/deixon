# Skill: refine step 7b: outside inputs

- **Use when:** spec steps depend on outcomes from outside the system
- **Freedom:** low.
- **Load:** on demand, when `refine_done` or `open_questions` names this card in `next`.
- **Tools:** `analyse_behaviour`, `ask_user`, `refine_done`.
- **Checked by:** `refine_done` (the `inputs` reasons).

   **Outside inputs.** While you write the TLA+ spec, tag every step that depends on an outcome from outside the
   system (**no check**: agent judgment): `\* @input <name>: <what, in the person's words>` — a database, a service, a device,
   a person or system elsewhere, a lookup, or a payment. Never tag values the person enters once recorded,
   the system's own clock and counters, or state the system holds itself (**no check**: agent judgment). When
   in doubt, tag (**no check**: agent judgment): one question too many beats a missed one. One input that guards
   several steps carries the same name and words on each (**checked**: the lint).
   - Weigh every `@req` step of Next **on its own** (**no check**: agent judgment). Each one that uses nothing outside
     says why above its definition: `\* @local: <why this step needs nothing from outside>`, in the person's words, a
     different why for each step (**checked**: the lint refuses a copied why; `refine_done` refuses with `inputs-undeclared`,
     naming steps with none of `@input`, `@unknown`, `@local`). If you cannot say why a step needs nothing from outside, it
     probably does: tag it `@input` (**no check**: agent judgment).
   - Until the spec also tags an `@input` or says `\* @inputs none: <why>` on Next, `inputs-undeclared` holds
     as well (**checked**). Write "none" only when every step says `@local` (**no check**: agent action).
   - Either way, the person confirms your claim: `refine_done` gives an `inputs-confirm` reason with the exact
     `ask_user` call, quoting your "none" and its why, or the inputs you tagged. Ask it **unchanged** (**checked**:
     the answer is found by that text; any change to the claim asks again). If they name something outside, tag it,
     drop any "none", and ask what they say (**no check**: agent action).
   - Each `@local` why is put to the person verbatim, step by step ("Approve says it uses nothing outside: ...
     Right?"), and `refine_done` holds until every step is confirmed (**checked**: one `inputs-confirm` reason per
     `@local` step). A "No" means the step uses something outside: tag it `@input` instead (**no check**: agent action).
   - Call `analyse_behaviour` (pass `root`): it reports an `unknown-input` finding per input (**no check**: agent
     action). Ask it through `ask_user` with the kind, question, choices and requirement ids the finding gives,
     **unchanged** (**checked**: the answer is found by that exact text; a reworded question stays open).
   - For Stop, Wait or the person's own words, add a Next step tagged `@unknown <name>` (and `@req`) that models
     the input being unavailable as they answered (**no check**: agent action). It must fire (**checked**); its
     acceptance scenario shows the person what you modelled. For Go ahead, add none (**checked**).
