# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> Getting started with deixon

*Level L1 · Audience: first-time users · Time: 15 min · Prereqs: none · Next: [use-cases.md](use-cases.md)*

**deixon is a lightweight neurosymbolic verification and regression-guarding layer for coding agents.**

Delivered as an MCP server, it works at three moments — **shift-left** before code ships (requirements refined into TLA+ and Alloy
specs, with gaps and contradictions resolved with you), as a **baseline audit** of existing code (whole-tree risk
triage, then checked slices), and as a **change review / regression guard** as changes land (accepted properties
pinned as goldens and re-checked). It looks for **temporal defects** (data races, lost updates, deadlocks, ordering
violations, liveness failures) and **structural defects** (missing guards, bad defaults, unchecked cross-component
assumptions); everything it reports is confirmed against the real source before it is called a bug. There is no merge gate:
nothing blocks a push or a landing. Pairing an agent with real checkers is not new — what deixon adds is the
discipline around the loop ([where deixon stands](key-concepts.md#where-deixon-stands)).

Install the engine, wire it into your agent, and pick one of three first tasks.
You never read TLA+ or Alloy: your agent drives the tools and brings you questions
only a person can answer.

## Install

Requirements: Python 3.12+ and Java 17+ (the checkers run on the JVM).

Supported platforms are macOS and Linux. On Windows, run inside WSL (native
Windows is unsupported: the launcher, packet runners and parts of the engine
assume a POSIX shell).

```bash
mkdir my-project && cd my-project
python3 -m venv .venv && source .venv/bin/activate
gh release download v0.8.0 -R deixon-dev/deixon -p "*.whl"
pip install ./deixon_engine-*-py3-none-any.whl
```

That is the 0.8.0 release wheel, built and published once (with the same toolchain
and `SOURCE_DATE_EPOCH` a rebuild of that commit is the same file, but the release
is never rebuilt — it is retagged with the exact published bytes). `pip install deixon-engine` also works, but it installs whatever the Python package
index holds, and the index lags a fresh release: it carries 0.7.0 while 0.8.0 is the release. Either way you can
install from a checkout with `pip install /path/to/deixon`.

(The thirty-five agent skills ship inside the package, under
`deixon_engine/skills/`, and the server hands them to your agent itself —
nothing to copy or configure. The user guides stay in the repo; clone it
too if you want them locally.)

Any MCP client with tools, prompts, and resources works; form-style questions
need elicitation, and MCP sampling is never needed
([which clients work](client-support.md)). Wire the MCP server into your
agent client (no `PYTHONPATH` needed when installed):

```json
{
  "mcpServers": {
    "deixon": {
      "command": "/path/to/.venv/bin/python",
      "args": ["-m", "deixon_engine.mcp"]
    }
  }
}
```

Check it works:

```bash
.venv/bin/python -c "
from deixon_engine.prereqs import check_prerequisites
from deixon_engine.mcp.server import build_server
print('prereq problems:', check_prerequisites())
print('tools:', len(build_server(prerequisite_problems=[])._tool_manager._tools))"
```

Expect `prereq problems: []` and 123 tools. (The first checker run downloads
~25MB of solver jars from pinned upstream releases into
`~/.cache/deixon` — hash-verified; for offline machines, pre-place the
jars and set `DX_TOOLS_DIR`. The TLC mirror is a release asset on this
repository, which is public, so the download needs no token.)

Then open your agent with the server enabled. It fetches the skills it
needs from the server on its own; only point it at the skills folder
yourself if your client hides resources and prompts (find it with
`.venv/bin/python -c "import deixon_engine, os; print(os.path.join(os.path.dirname(deixon_engine.__file__), 'skills'))"`).

Long runs keep you posted: tools that take a while first print an estimate from
the size of your tree, then periodic updates with a refined time-to-finish — as
MCP progress notifications in agent clients, and as `{"progress": ...}` lines on
stderr in a terminal (`DX_PROGRESS=1` forces them on when stderr is redirected;
piped output stays a single JSON document).

## Pick your first task

Open your agent in the project folder. It asks one question first — *what are we
doing?* — and routes from your answer, so you never need to pick a skill or a doc
yourself. Behind the scenes it checks formal models against your requirements
(Alloy for structure, TLA+ for behavior — in the worked examples in
[claims](../claims.md), gaps and contradictions were found and resolved with you)
and the code it writes is checked against them; the specs live
in `.deixon/` if you ever want to look, and the acceptance scenarios in plain
English are the contract you actually read.

The three goals it offers:

**A new system from scratch (greenfield).** Offered only when the folder holds no code.
You describe the system in prose; the agent settles the gaps through approval rounds,
refines each feature into a checked spec, and then implements against the accepted
scenarios. Flow: [greenfield-run.md](greenfield-run.md). Skill: `refine-requirements`.

**A new capability.** You have working concurrent code and something to add. Declare the
intent, receive the change's guardrails, implement, and check them (a BLOCK verdict
stands until a later PASS over the same diff or your explicit override, and
completion refuses while one stands). This path checks the code, not the
feature's requirements prose. Flow:
[use-cases.md](use-cases.md), Use-case 3. Skills: `review-diff`, `change-guard`.

**A bug fix.** You have a bug report — a deadlock trace, a flaky failure, a wrong
result under concurrency. Model the suspect code (deixon reads it, never runs it to reach a verdict), verify candidate fixes
before implementing, and keep the spec as the regression artifact. Flow:
[use-cases.md](use-cases.md), Use-case 2. Skill: `model-slice`.

## What to expect

- The agent asks you questions through forms (one question, short details, offered
  answers). Proposed answers are guesses awaiting your approval, never silent defaults.
- Confused by a form? Reply with your question instead of an answer: nothing is recorded, the agent
  explains in chat, and then asks you again.
- The agent asks once whether deixon may call a model directly for small judgement steps
  (screening, triage, fresh readers); answering no — the default — changes nothing, and
  you can turn it on later.
- Every finding names your functions and the interleaving or configuration that breaks.
- Long results carry a `cost` block saying what the run spent — time, judge tokens,
  memory and served context ([costs and limits](costs-and-limits.md)).
- A first greenfield run takes about 30–60 minutes; a first-look bug hunt, less.
  Code-mode timing depends on size and language: a scoped module root (under ~400 source files) takes seconds to
  ~2 minutes for the first look, a mid-size tree minutes; trees over ~2,000 source files are refused at the default
  four-gigabyte ceiling with scoping guidance. Python is the slowest path, Go and Java the fastest.
- On a first run the agent may offer tools it finds alongside: Spec Kit, Kiro or OpenSpec specs,
  [Petra](https://www.petracode.co.uk/)'s solvers, or
  Google's [Elephant-Goldfish Model](https://github.com/google/elephant-goldfish-model) (EGM). In requirements work it
  also offers fresh readers, an idea borrowed from EGM: asked once on small documents, on by default past 5
  requirements unless you say no. Each of the others is asked once, and nothing happens without your yes. See
  [egm-and-fresh-readers.md](egm-and-fresh-readers.md).
