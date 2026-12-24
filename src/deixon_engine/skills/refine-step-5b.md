# Skill: refine step 5b: ambiguous answers

- **Use when:** an answer fits more than one reading
- **Freedom:** low.
- **Load:** on demand, when `refine_done` or `open_questions` names this card in `next`.
- **Tools:** `ask_user`.
- **Checked by:** `ask_user` (`needs_follow_up` on a non-conforming answer).

5b. **An answer that does not pick exactly one reading.** Before editing anything, you MUST
   ask a confirming follow-up through `ask_user` that shows the exact edit you would make
   (**No check**: edits are agent actions; no pre-edit check).
   This covers `needs_follow_up` (**checked**) on a non-conforming answer to `choices`, and a
   free-text answer fitting more than one reading (**no check**: ask with `choices`).
   Apply the edit only once that follow-up is accepted (**no check**: agent action).
