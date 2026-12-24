# Skill: refine step 1b: spec-shaping assumptions

- **Use when:** the document describes a system to build and its NFR assumptions are owed
- **Freedom:** low.
- **Load:** on demand, when `refine_done` or `open_questions` names this card in `next`.
- **Tools:** `nfr_questions`, `ask_deployment_question`.
- **Checked by:** `refine_done` (the NFR reasons).

1b. **Collect the spec-shaping assumptions (greenfield NFR pass).** When the document describes a system to build,
   call `nfr_questions` (**no check**: agent action): it lists every owed assumption with what it shapes. For each owed
   dimension, work defaults-first: state your guess, its basis and impact, then ask through `ask_deployment_question` and
   record the answer (**no check**: agent judgment). Name the stack as R0 ("The system is built in Python/Java": the switch
   and memory-model rules follow it) (**no check**: agent action). Ask in user units but record only values that shape specs
   (**no check**: agent judgment); raw users, req/s, nines and milliseconds are never stored — record `step_bounds` in the
   parseable shape the question shows.
   A dimension the person will not settle is answered "deferred: <reason>": recorded and visible, and it passes the done-gate.
   An answer counts from the answers file only when it is the file the run began with (**checked**). Confirm the model when
   nothing is owed, then instantiate the `nfr:` patterns in the feature specs (**no check**: agent action); `step_bounds` the
   tools could not parse go back to the person.
