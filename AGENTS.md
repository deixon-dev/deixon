# deixon

One tool with two modes: **from requirements** (prose requirements → Alloy and TLA+ specs → gaps and
contradictions resolved with the user) and **from code** (existing code → Alloy and TLA+ specs → temporal and
structural bugs, and review of changes).

## Read at the start of every session

If `CLAUDE.local.md` exists beside this file, read it first and follow it: agents that do not load it by themselves
are bound by it too.

1. `GOVERNANCE.md` — the rules. Rule 1: a MUST is a must-do, and it is also checked.
2. `README.md` and `docs/developer/engine-design.md` — what the engine is and how it is built.
3. Multi-agent coordination: live state (roster, workstreams, handoffs) lives in the private
   records, never here — ask the owner where the coordination board is, join it, and check
   peers before touching shared files. NEVER commit coordination state here: no session names
   or ids, roster rows, handoffs, workstream notes, or paths into private records; this repo
   carries specs and code only.

## What this repository is

This is the **public product repository**: engine, MCP server, skills, shims, extractors, tests and user docs.

### What must never be committed here

This repository is public. Before committing, ask whether the content could be published as it stands.

1. **Material that is not this repository's to publish:** private notes and records, evaluation data, and code or
   text copied from other projects. A regression test uses a **small constructed fixture** (your own code, your own
   names) that reproduces the shape.
2. **Personal data:** home-directory or machine paths, private email addresses, names of people other than in
   licence and attribution notices. Use `/path/to/...`, `example.com` and `~/your-folder` in instructions.
3. **Secrets and keys:** tokens, private keys (including driver signing keys), credentials, `.env` files.

A leak check runs on every commit and in CI (`tools/dev/leak_check.py`, tested by `tests/test_leak_check.py`;
`.github/workflows/ci.yml`) and refuses machine paths and private email addresses. It cannot recognise most of the
above, so the rules bind as written (GOVERNANCE.md Rule 1). When in doubt, leave it out and ask.

Where an evals checkout stands beside this clone, the commit hook also runs the private deny-list scan, so a
commit that would pass here and refuse at push refuses at commit instead. That block is machine-local: a fresh
clone does not have it until the tracked copy (`tools/hooks/tool-pre-commit-private-scan.sh` in the evals
checkout) is appended to `.git/hooks/pre-commit` by hand.

## Compliance

Original work only, with sources cited in place; permissive-licence dependencies recorded in
`pyproject.toml`; bundled jars named with their third-party licences in `NOTICE`; external tools
fetched pinned and verified, never vendored; public wording factual and within `docs/claims.md`.
The checklist is `docs/developer/compliance-guardrails.md`; public-wording and packaging changes
run `tests/test_compliance_guardrails.py` alongside the tests it names there.

## Principles, in one breath

Mechanism where translation is deterministic, the user's agent where judgement is needed, and real checkers judge.
No claim survives without falsification. A model-level finding is not a bug until it is confirmed against the
real code, statically: deixon never runs the user's code to reach a verdict. Every fact has one home, joined by
`@req` and `@code` tags. Small module specs, composed through interfaces.

## Where things go

The engine is `src/deixon_engine/`, the MCP server is `python -m deixon_engine.mcp`, skills are in
`src/deixon_engine/skills/` (shipped in the wheel), the Python scheduler shim in `shims/python/`. Run the tests
with `python3 -m pytest` (Python 3.12+, Java 17+, `pytest-xdist`: the suite runs on 4 workers; `-n0` runs it serially). CI (`.github/workflows/ci.yml`) runs a fast tier on every push to main and
pull request, and the full suite plus the release gate weekly, on `v*` tags and by hand. `.mcp.json` registers the deixon server for sessions opened
in this repository; `docs/user-manual/getting-started.md` walks through a first run.

## Contributions

Pull requests from outside are not accepted yet (CONTRIBUTING.md). A commit an AI agent helped write ends with
`Co-Authored-By: AI coding agent`, whichever agent it was: it discloses the help without naming a vendor. Never leave it off and never name a specific agent or model.
