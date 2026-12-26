# Skill: refine step 8: done

- **Use when:** the run claims refinement is done
- **Freedom:** low.
- **Load:** on demand, when `refine_done` or `open_questions` names this card in `next`.
- **Tools:** `done_check`, `refine_done`, `accept_scenarios`.
- **Checked by:** `done_check` and `refine_done`.

8. **Done** when `done_check` (Alloy) and `refine_done` (TLA+) both say so: no open question, no contradiction, every
   requirement carried by a property shown able to fail, and every scenario accepted by the person. Accept with
   `accept_scenarios`: by elicitation (needing the accept record) when the client has the channel, else by transcribing
   each in-chat approval into the answers file's `scenarios.accepted` as `{digest, quote}`, quoting the person, and
   re-running the tool. Transcribing stays on you; never record an acceptance the person did not give (**no check**:
   agent action). An unquoted digest accepts, but `transcription-unquoted` holds `refine_done` until its quote is filed
   and the tool re-run (**checked**). In your final report show the person `refine_done`'s `accepted_via_answers_file`:
   answers-file acceptances with quotes, flagging any whose file changed after the run began (**no check**).
   - When readers are off, the final report MUST say `fresh readers: off` in those words: pass it in `must_contain`
     (**no check**: `check_report_draft` verifies a submitted draft; the call is agent discipline).
   A requirement the gates have seen stays until the person agrees it goes: deleting it gives a `requirement-removed`
   reason with the exact `ask_user` call. Ask it **unchanged**; on any answer but "Yes, remove it", put the requirement
   back (**checked**).
