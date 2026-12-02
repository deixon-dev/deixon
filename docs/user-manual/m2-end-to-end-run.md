# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> Guide: refining a requirements document, start to finish

*Level L2 · Audience: users refining a requirements document · Time: 30–60 min · Prereqs: [greenfield-run.md](greenfield-run.md) · Next: [java-first-user-walkthrough.md](java-first-user-walkthrough.md)*

**Goal:** refine one real requirements document with deixon, from prose to checked specs, with every question
answered by you. Along the way you confirm that your agent client can carry deixon's questions to you.

It takes about 30–60 minutes, depending on how many questions the document raises.

## 1. Choose a document

Use a real one: 5–15 requirements for a feature you know, in plain prose or already numbered. Save it in a folder
of its own, for example `my-requirements/requirements.md`, and keep a copy as `requirements.original.md` beside it:
the agent edits the first in place, so you can compare the two afterwards. If it is not numbered yet, the agent
numbers it (R1, R2, …) in step 4.

## 2. Open a session with the deixon server

Open your agent with the deixon MCP server enabled (see [getting-started.md](getting-started.md)). In Claude
Code, a session opened at the root of a deixon checkout picks up the repository's `.mcp.json`; approve
`deixon` the first time, and `/mcp` lists it once connected.

**Client support matters.** deixon asks you questions through **MCP elicitation**: a form the client shows you
directly, so the agent cannot answer for you. Not every client shows elicitation forms, and support has changed
between versions of the same client. Step 3 checks yours before you spend time on the real run. deixon's server
loads the engine once, at start, so start a new session after upgrading the engine.

## 3. Test that elicitation reaches you (2 minutes)

Paste this to the agent:

> Call the deixon tool `ask_user` with root `scratch-elicitation/`, kind `custom`, question "Elicitation test:
> type OK", and requirement_ids `[]`. Report the result.

(Use a separate root, not your document's folder: a test question left open in the document's question log would
block `done_check` until it is answered.)

**What you should see:** a small form appears in the client, outside the chat, with a text field for your
answer. Type `OK` and submit. The tool returns `"status": "answered"`.

**If no form appears** and the tool returns `does not support MCP elicitation`, this client cannot carry
deixon's questions to you. Switch to a client (or client version) that supports elicitation, or answer through the headless
answers file (`.deixon/answers.yaml`, described in [bot-teams.md](bot-teams.md)).

## 4. Run the refinement

Paste this to the agent:

> Refine `my-requirements/requirements.md` with deixon. Read the `refine-requirements` and `alloy-authoring`
> skills first. Number the requirements if they are not numbered, write the Alloy model in `my-requirements/`, run
> `analyse_requirements`, and ask me every question through `ask_user`, never in chat. When I answer, edit the
> requirements, never the model alone, and re-run. Stop when `done_check` says done, or when I say stop.

**What happens:**
- **Questions arrive as forms**: contradictions, "is this allowed?" situations with an example, rules that can
  never apply, requirements that add nothing.
- **Answer in your own words.** The agent may not answer for you, and the server refuses an answer that did not
  come from the form.
- **The agent edits the requirements** to match each answer, then the checks run again.

## 4b. Optional: behaviour questions on the example

To see behavioural (TLA+) questions as well, try the shipped example. Paste:

> Run `analyse_behaviour` on `examples/pool/Pool.tla` (cfg beside it, requirements
> `examples/pool/requirements.md`). Ask me each `unstated-guard` finding through `ask_user` with root
> `examples/pool`, showing the steps. Then edit the requirements to match my answers, and add a property for each
> rule I confirm.

## 5. Afterwards

`my-requirements/` now holds the refined requirements, the specs tagged with the requirements they carry, and the
question log with every question, your answer and the client that delivered it. Compare `requirements.md` with
`requirements.original.md` to see what the run changed, and export the acceptance scenarios
(`export_acceptance_scenarios`) to hand to a coding agent: see [use-cases.md](use-cases.md).

Questions that felt wrong or useless are worth reporting as issues; they matter as much as the ones that found
something.
