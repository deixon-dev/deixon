# Skill: refine step 0: slice into features

- **Use when:** the document describes a whole system rather than one feature
- **Freedom:** low.
- **Load:** on demand, when `refine_done` or `open_questions` names this card in `next`.
- **Tools:** `ask_user`, `design_slice_status`.
- **Checked by:** `refine_done` (a partial slice state blocks it).

0. **Slice into features (greenfield).** When the document describes a whole system rather than one feature,
   propose feature slices before step 1: one feature = one coherent behavior plus the data it owns; every
   functional requirement lands in exactly one slice; NFR requirements stay system-wide. Show the proposed cut —
   feature names with their requirement numbers and one line of rationale each — through `ask_user`, with the cut
   as the proposed answer, and record the approved cut as `## Feature <name>` headings in the document (**no check**:
   agent action). Verify the cut with `design_slice_status`: it reports unsliced requirements, thin slices, and
   per-slice @req coverage — re-check it as modeling proceeds, since a partial slice state blocks `refine_done`. Each
   feature then runs steps 1–8 on its own files (its slice plus the system-wide NFRs); composition across features
   comes after every feature is done. A functional requirement under no heading is a slicing gap: re-slice, never
   model it twice or drop it (**no check**: agent judgment).
