# Skill: refine step 6b: fresh readers

- **Use when:** the person chose fresh readers
- **Freedom:** low.
- **Load:** on demand, when `refine_done` or `open_questions` names this card in `next`.
- **Tools:** `set_integration`, `run_fresh_readers`, `reader_brief`, `compare_readings`, `record_reading`, `ask_user`.
- **Checked by:** `refine_done` (current-document readings and a question per finding).

6b. **Fresh readers.** On past 5 requirements unless the person said no: record a no with `set_integration(name="fresh-readers",
   enabled=false)` (**no check**: agent action). Below that, ask once (`ask_user`, kind `custom`): "Have two fresh agents, who
   never saw our conversation, read the requirements? It costs agent time and finds wording that can be read two ways" — and record the answer the same way (**no check**: agent action). When on, the done-gates hold until the **current** document has been read (**checked**):
   - **Readers the engine runs.** When the person set a judge command (`DEIXON_JUDGE_COMMAND`, or `DEIXON_READER_COMMAND` for readers) or chose the API, call `run_fresh_readers` instead of the two steps below (**no check**: agent action). It runs every reader itself, and only its readings count (**checked**). Ask its findings as below (**no check**: agent action); report its `warnings` (stripped ids, dropped facts) in passing — they need no questions (**no check**: agent action).
     Without an engine-run backend the readings you hand over are advisory: done needs the person's per-round waiver — ask the `readers-unproven` reason's `ask_user` call unchanged (**checked**: the gate holds without a waiver; a new document version asks again).
   - **Two independent readings, judged by Alloy.** Call `reader_brief(kind="formalize")` twice and hand each `brief` to
     a NEW subagent (a fresh context, never a fork of this conversation), as its whole prompt (**no check**: agent action).
     Save each answer as its own `.als` file and pass both to `compare_readings` (**no check**: agent action). Each
     `reading-differs` finding is a place the text can be read two ways: ask it through `ask_user` (kind `reading-differs`),
     with the situation told as a short story, like any other finding (**checked**: the gate needs a question per finding).
   - **A restatement.** `reader_brief(kind="restate")` to one more NEW subagent; pass its JSON to `record_reading`
     (**no check**: agent action). Ask every item it marks unclear (kind `unclear`, **checked**). Compare each
     restatement with what the person agreed: a mismatch is an `unclear` question too (**no check**).
   - You MUST keep the `canary` from each brief to yourself: never put it in a subagent prompt
     (**no check**: no check can prove a context was fresh). A reading that copies it is refused as not fresh.
   - Readings are of the current document: an answer that edits it means one more round before done. Run
     them when the open questions are nearly settled, not after every answer (**no check**: agent judgment).
   - Report the origin: checker findings, fresh-reader findings judged by Alloy, and advisory reader notes are different
     evidence (`open_questions` labels each; shared requirements go to the person together, per its `ask_together` list) (**no check**: agent action).
