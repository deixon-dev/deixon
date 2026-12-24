# Skill: refine step 1: number the requirements

- **Use when:** prose requirements need numbering, from the document or an upstream source
- **Freedom:** low.
- **Load:** on demand, when `refine_done` or `open_questions` names this card in `next`.
- **Tools:** `read_egm_source`, `read_sdd_source`, `read_lean_source`, `ask_user`.
- **Checked by:** none beyond the steps that follow.

1. **Number the requirements.** Rewrite the prose as one requirements document (**no check**: agent action), one
   requirement per line (`R1. …`). It is the only place requirement sentences live.
   **From EGM (upstream, only when the person chose it).** Call `read_egm_source`: number the sections it labels
   `what`; ask the person about each `unsure` heading; leave every `how` section in the EGM doc, never numbered and
   never copied (**no check**: sorting is agent judgment). Put `Source: EGM <file>` above the requirements (**no check**:
   agent action). The EGM doc stays EGM's: MUST NOT edit it (**no check**: agent action).
   **From SDD (upstream, only when the person chose it).** Call `read_sdd_source` for the kind present: number
   the truth files it returns except those marked `how`; never number proposals or constraints (**no check**: sorting is
   agent judgment). Keep the returned FR ids as given (duplicates arrive renumbered with the map in `renumbered`); point
   at proposals, never copy them (**no check**: agent action). Put `Source: SDD <dir/file>` above the requirements (**no check**:
   agent action). The SDD files stay theirs: MUST NOT edit them (**no check**: agent action).
   Route the returned signals instead of numbering them: ask each open question through `ask_user`, model each
   scenario as a `@req`-tagged action for scenario acceptance, and carry each `nfr` line into the NFR pass
   (**no check**: agent action).
   **From Lean (upstream, only when the person chose it).** Call `read_lean_source`: read grade and trust first, number the public theorem/lemma candidates it returns (never axioms or definitions), use context rows as vocabulary or `C` context, and put `Source: Lean <root>` above the requirements with a trailing `@lean <anchor>` on each numbered line (**no check**: agent judgment). Ask the person about any missing or ambiguous sentence (**no check**: agent judgment). The Lean files stay theirs: never edit them (**no check**: agent action).
   Ambiguities you notice while doing this become questions straight away.
   When the prose is thin — a line or two, no named operations or bounds — MUST NOT ask for more prose: draft
   candidate requirements yourself as guesses (the operations, the data, one bound, the lifecycle) and confirm them
   through `ask_user` in small batches (at most three questions per round), each showing the exact requirement text its
   answer would record (**no check**: drafting is agent judgment). A blank-page demand ("please describe the system in
   detail") is a failure of this step. Rich prose skips the drafting: number it, ask only its gaps (**no check**).
