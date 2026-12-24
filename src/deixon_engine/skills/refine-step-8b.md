# Skill: refine step 8b: export to EGM

- **Use when:** the person chose EGM downstream and step 8 passed
- **Freedom:** low.
- **Load:** on demand, when `refine_done` or `open_questions` names this card in `next`.
- **Tools:** `export_for_egm`.
- **Checked by:** none (a downstream export).

8b. **To EGM (downstream, only when the person chose it).** After done, call `export_for_egm` with the
    requirements, the model and `scenarios.feature` (**no check**: agent action): it writes `deixon-constraints.md`
    into EGM's artifact directory, naming each requirement id, what carries it and its scenarios, without copying
    a sentence. Tell the person where it is (**no check**: agent action); `/egm-review` can read it beside a design —
    ask before linking it from their EGM design doc.
