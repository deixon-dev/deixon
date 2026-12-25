# Skill: refine step 9: compose across features

- **Use when:** every feature passed step 8 on its own files
- **Freedom:** low.
- **Load:** on demand, when `refine_done` or `open_questions` names this card in `next`.
- **Tools:** `analyse_requirements`.
- **Checked by:** `analyse_requirements` (merged contradictions).

9. **Compose across features (greenfield).** After every feature passes step 8 on its own files: merge the edited
   per-feature requirements back under their `## Feature` headings — an id edited in two features, or one the composed doc
   never defined, refuses: re-slice, never model one requirement twice or invent ids (**no check**: agent action). Then author
   the merged Alloy model reusing the per-feature paragraphs, run `analyse_requirements` on the merged pair, and resolve
   cross-feature contradictions and interactions with the person like any other finding (**no check**: agent action). Requirements
   two feature models carry are the composition hotspots: confirm each shared one deliberately (**no check**: agent judgment).
