# Skill: refine step 10: regression pins

- **Use when:** a feature is done and later work builds on it
- **Freedom:** low.
- **Load:** on demand, when `refine_done` or `open_questions` names this card in `next`.
- **Tools:** `pin_feature`, `check_pins`.
- **Checked by:** `check_pins` (it names the offending feature).

10. **Regression (greenfield).** Pin each done feature (`pin_feature`); run `check_pins` before starting each new feature
    and after any composition edit (**no check**: agent action). A breakage names the offending feature: fix forward in the
    new work (**no check**: agent judgment). Re-pin only to bless intended new bytes, never to silence a breakage
    (**no check**: agent judgment).
