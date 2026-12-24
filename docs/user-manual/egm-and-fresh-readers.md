# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> Using deixon with the Elephant-Goldfish Model, and fresh readers

The Elephant-Goldfish Model (EGM) is Google's open-source plugin for designing and reviewing software with agents
(https://github.com/google/elephant-goldfish-model, after Dave Rensin's essay "Elephants, Goldfish and the New Golden
Age of Software Engineering"). A long "Elephant" conversation drafts a design; fresh "Goldfish" agents, which never saw
that conversation, review the document alone. deixon borrows that idea and works alongside EGM. It does not need
EGM, and it never installs or calls it.

deixon asks first and records your answer: its tools refuse to read or write EGM files until you have said
yes, and fresh readers run only with your yes — or, on documents over 5 requirements, until you say no.

## Fresh readers (with or without EGM)

Documents over 5 requirements get fresh readers by default; say no and the no is recorded, nothing runs.
On a smaller document, deixon asks once while your requirements are being refined:

> Have two fresh agents, who never saw our conversation, read the requirements?

If readers are on:

1. **Two independent readings.** Two new agents each turn your requirements into a formal model from the text alone.
   A model checker (Alloy), not an agent, compares their readings with the one built from our conversation. Where the
   wording can be read two ways, you get a question with a short example. For example: "Dana owns the expense and is
   one of three approvers. Is that allowed?"
2. **A restatement.** One more fresh agent restates each requirement in its own words and flags any it cannot read one
   way. Each flag becomes a question for you.
3. **Story checks (optional).** Before a batch of questions or the scenario approval, a fresh agent checks that each
   question says what it means.

The work is not reported done until the current version of your requirements is covered. With a reader command
that means these readings ran and every point they raised has been put to you; without one, the hand-carried
readings are advisory and each round needs your waiver ("Accept them for this round?"). Questions show where they
came from: a checker, a fresh reader judged by the checker, or a fresh reader's note.

What it costs: three extra agent readings per final round, and one more round if an answer changes the wording.

**Readers deixon runs itself (optional).** You can name a judge command when you start the deixon server.
deixon then runs every reader itself — a command in an empty folder with nothing in front of it but the reader's
instructions, or a provider-API call — and it counts only those readings. The command is the non-interactive mode
of an agent CLI you have installed and signed in to, set in the server's environment:

```json
{"mcpServers": {"deixon": {"command": "tools/deixon-mcp.sh",
  "env": {"DEIXON_JUDGE_COMMAND": "claude -p"}}}}
```

`DEIXON_READER_COMMAND` still works as the readers' alias; `codex exec` or `gemini -p` work the same way. Each
reading is one run of that CLI, billed to your account. A round is two formalize runs plus up to three
restatements (which agree 2-of-3, stopping early): three to five runs. Or choose the provider API instead
([setup](field-guide.md#judge-backends-setup-and-spend)): same shape, billed per token. The agent cannot
change the command, because it lives in the server's settings, not in a file the agent writes.

What it cannot promise without a reader command: deixon cannot prove that a reader the agent started was really
fresh. It refuses the common slip, a reader that inherited our conversation, by a hidden marker. The final report
then says the readings were "recorded, not proven fresh" — and when readers are off it says "fresh readers: off"
instead, so the report always states what the readings were worth.

## Starting from an EGM design (upstream)

If your repository has EGM design docs (`concepts_brief.md`, `design_draft.md`, or docs in EGM's artifact directory),
or your agent has EGM's skills, deixon asks:

> Start the requirements from your EGM design docs?

If you say yes, it reads them and sorts each section:
- **What the system must do** (goals, user journeys, requirements, success criteria) becomes numbered requirements.
- **How it will be built** (file plans, signatures, alternatives) stays in the EGM doc.
- **Unsure** headings are put to you.

The EGM doc is never edited. If it changes later, deixon tells you which doc changed since the requirements were
taken from it.

## Feeding EGM's reviewers (downstream)

It also asks:

> Write deixon's checked constraints where EGM's reviewers can read them?

If you say yes, once the requirements are settled it writes `deixon-constraints.md` into EGM's artifact directory
(`docs/designs/` unless your instructions file names another). The file lists each requirement by number, what
checks it and which accepted scenarios show it, plus any open questions and the bounds of the checks. It links to
your requirements document and scenarios rather than copying them, so there is still only one copy of each
requirement. `/egm-review` can then check a design against it. deixon asks before linking it from your design doc.
