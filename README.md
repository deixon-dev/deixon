# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> deixon

**Model what you have, or what you plan to build.**

*Lightweight neurosymbolic verification and regression guarding for coding agents.*

**deixon** (Ancient Greek **δεῖξον**, *"show!"*) turns your existing code — or the requirements for a new
system — into small formal models and checks them with real model checkers. The agent writes the code and the
models; the checkers judge them within stated bounds, and every counterexample is confirmed against the real
source before it is called a bug. deixon never runs your code to reach a verdict.

deixon has found two classes of failures in open-source Python and Java code ([claims](docs/claims.md)):

- **Temporal bugs:** race conditions, deadlocks, lost updates, ordering violations, and liveness failures.
- **Structural bugs:** missing guards, bad defaults, and unchecked cross-component assumptions.

deixon is an MCP server, installed as a Python wheel, that works through your coding agent. It practises
lightweight formal methods in a neurosymbolic loop: the agent and the engine propose the models, and real model
checkers judge them, within stated bounds: **TLC** (TLA+) for interleavings (concurrency, ordering, liveness) and
the **Alloy Analyzer** for structure (relations, data models, schema constraints). Every counterexample is checked step by step
against the real code's source before it is called a bug: deixon never runs your code to reach a verdict. The one
fresh-run exception is `model_derived_tests`: it runs code through an agent-written adapter, as guidance, not as a
verdict (SECURITY.md names the legacy path that can still run a recorded call).
Accepted properties can guard later changes against regressions (tested; no real-world use reported yet).

**Where deixon stands.** Pairing an agent with real checkers is not new: neighbours such as
LLM4TLA+/nl2spec, CoqPilot/AutoVerus/vericoding, Specula, Imandra and EGM already pair models or proofs
with code. Where deixon differs is the discipline around the loop: static confirmation of every counterexample
against the real source before it is called a bug, deterministic refusal gates (vacuity lints, the workflow
gates, the six-gate admission before any CWE category is named), and counts that carry their denominators —
with the supporting run records kept privately and each grade stated in the claim registry
([claims](docs/claims.md)).

## Two modes

- **From code**: point it at an existing Python or Java codebase. It has taken a first look, modeled the
  riskiest slices as small TLA+ and Alloy specs, checked them, and confirmed counterexamples against the real code
  before calling them bugs. Go and Node.js code is supported on thinner evidence: 5 pattern kinds and 1 worked
  example for Go, 4 pattern kinds and 1 for Node (Demonstrated, thin). Lean proposes from text reads, and confirms
  only from a facts file you export yourself (tested; no real-world use reported yet; 0 detector kinds — see
  `docs/user-manual/lean-audit.md`). It can also review diffs and guard
  changes against a golden store of accepted properties (tested; no real-world use reported yet). One review-root can also be read as an instruction–code blend — agent instructions and code in one tree (tested; no real-world use reported yet): both poles are refused, and no correspondence between an instruction and a code path is claimed or checked.
- **From requirements**: hand it a prose requirements document, or start from SDD specs, an EGM design doc, a
  review thread or a Lean package (tested; the readers are tested; no real-world use reported yet). It has refined prose into Alloy and TLA+ specs, found
  gaps and contradictions in worked examples ([claims and evidence](docs/claims.md)), and resolved them with you through questions only a person can answer. The questions reach past a bare contradiction: a rule whose
  trigger nothing else causes is put to you as a `gap`; a rule that can never apply is classified by the
  requirements it rests on, and reported as a contradiction when those are not the rule's own; a step an outside
  party only starts says so (`@actor`) and gets one confirmation, not an input question per step; and a document
  that names times gets one question about what measures them.

Three principles govern everything: real checkers judge (no mocked
verdicts); no claim survives without falsification; a model-level finding is
not a bug until it is confirmed against the real code, statically: deixon reads
your code and never runs it to reach a verdict.

Pick your track:

- **First hour** — [Install](#install) → [First run](#first-run).
  Nothing assumed; you never read a formal spec.
- **Daily use** — [use-cases.md](https://github.com/deixon-dev/deixon/blob/main/docs/user-manual/use-cases.md) for the
  four entries, [field-guide.md](https://github.com/deixon-dev/deixon/blob/main/docs/user-manual/field-guide.md) for
  the conversation, [key-concepts.md](https://github.com/deixon-dev/deixon/blob/main/docs/user-manual/key-concepts.md)
  for the vocabulary.
- **Worked examples** — [the blog series](https://deixon-dev.github.io/deixon-blog/)
  for runs on real code with their evidence.
- **Tool development** — [engine-design.md](https://github.com/deixon-dev/deixon/blob/main/docs/developer/engine-design.md)
  for how the engine turns five languages into one facts contract;
  [spec-production.md](https://github.com/deixon-dev/deixon/blob/main/docs/developer/spec-production.md) for who writes
  which part of a spec and how far each path has met real code;
  [judge-backends-plan.md](https://github.com/deixon-dev/deixon/blob/main/docs/developer/judge-backends-plan.md) for the
  optional direct-model judge design; the [capability map](docs/developer/capability-map.yaml) joins its code,
  tests, docs and claims by reference only — it stores no wording, grades or counts of its own — and
  `tools/dev/change_impact.py` checks that its references resolve.

## Capabilities

| Area | What it does |
|---|---|
| First look | Cheap structural census, coverage map, and ranked slice proposals over a whole tree |
| Slice modeling | Mechanical TLA+/Alloy skeletons per slice, checked with TLC (Apalache on escalation for data-heavy slices) and the Alloy Analyzer |
| Bug confirmation | Counterexamples confirmed statically against the real code, step by step: whether the threads can run at once, the locks they hold, where a thread can be switched out, and the writes each step makes. Nothing is executed |
| Change review | Diff review against touched slices, interface-stability checks, lazy re-checks |
| Change guard | Golden store of accepted properties; advisory post-commit hook, and a review that refuses when an approved property newly confirms |
| Instruction–code blend | One review-root can be read as a blend of agent instructions (skills and tool declarations included) and code (tested; no real-world use reported yet): the instruction share of non-blank lines is measured, both poles are refused with a construct-scope note, and an obligation is reported only against one quoted instruction line and one located code path, with no correspondence between the two to check ([Blends](docs/user-manual/use-cases.md#blends-when-instructions-are-part-of-the-tree)) |
| Intent refinement | Before the gate, `refine_intent` can classify what a change's intent is missing — a `gap`, a `contradiction`, or a statement no checker can falsify (tested; no real-world use reported yet) — and each intent item then binds to a falsifiable property that `gate_change` judges per item |
| Branch, assumption and equivalence review | Selected branch conditions can be asked as Alloy run/check properties over the modelled guards only (tested; no real-world use reported yet), with abstentions listed and no whole-function cover claimed; an `@assume` tag states what a spec action assumes of a named callee, the lint refuses an anchor that does not resolve to exactly that callee, and a change review flags a touched assumed callee without refusing the review; a change review can also report whether every behaviour the head spec allows stays within the base spec's behaviours within stated bounds, a divergence confirmed against both versions' code reported as introduced (tested; no real-world use reported yet) |
| Requirements | Prose-to-spec refinement with user-resolved questions (contradictions, gaps, rules that never apply, timed documents, outside inputs), acceptance scenarios, model-derived tests; SDD, EGM, review-thread and Lean sources can be the requirements input (tested; no real-world use reported yet) |
| Fresh readers | Opt-in: agents that never saw the conversation read the requirements; Alloy shows where their readings and the drafting agent's differ. The idea is from Google's [Elephant-Goldfish Model](https://github.com/google/elephant-goldfish-model) |
| Judge backends | Narrow model calls answered by your agent CLI or a provider API with your key, recorded and replayable; hand-back to the agent needs neither |
| Bot teams | A driver bot's answers and decisions arrive in an ed25519-signed envelope the engine verifies. With the key pinned in the server's environment, a dev bot cannot get a decision counted that the driver did not sign; with the key in a workspace file, it is tamper-evidence only (limits in [bot-teams.md](docs/user-manual/bot-teams.md)) |
| Issue reporting | Redacted diagnostic bundles, verified repros, approval-gated filing with `gh` |
| Progress estimates | Long calls open with a time estimate from tree size, then stage updates with a refined ETA |
| Languages | Python (3.12+; 19 pattern kinds), Java (17+; 9), Go (5), Node.js (JS/TS; 4), and Lean (text reads and Lean packages as requirements input; confirms only from a person-exported facts file; 0 detector kinds), through one language-neutral facts contract |

The engine ships its MCP tools together with the agent skills that say how to use them (start, first look, slice
modeling, diff review, requirements refinement, Alloy authoring, change guard, issue reporting, bot teams, judge setup,
workflow, issue triage, verify-fix). The server serves the skills itself: in its instructions, as `skill://deixon/<name>` resources and
`skill-<name>` prompts, and through the `read_skill` tool.

## Works alongside

deixon has no dependencies on these tools. It detects each one, offers it once, and acts only on your answer:

- **[Elephant-Goldfish Model](https://github.com/google/elephant-goldfish-model) (EGM)**: Google's open-source
  plugin for designing and reviewing with agents, after Dave Rensin's essay
  [*Elephants, Goldfish and the New Golden Age of Software Engineering*](https://research.google/pubs/elephants-goldfish-and-the-new-golden-age-of-software-engineering/).
  Upstream, deixon can number requirements from an EGM design doc and leaves the design part in EGM. Downstream,
  it writes its checked constraints for EGM's reviewers. Guide: [egm-and-fresh-readers.md](https://github.com/deixon-dev/deixon/blob/main/docs/user-manual/egm-and-fresh-readers.md).
- **Spec Kit, Kiro and OpenSpec**: their markdown specs in the repository can be the requirements input
  (tested; no real-world use reported yet — no downstream efficacy is measured yet). Each format's files sort into
  what numbers and how does not (Spec Kit's `spec.md`, Kiro's `requirements.md`), its `[NEEDS CLARIFICATION]`
  markers, its Given/When/Then, EARS and `Scenario:` blocks and its `SC-###` lines are imported, duplicate FR ids
  are namespaced in read order with the map kept, and every file read is hash-recorded so `integration_status`
  reports drift.
- **Lean packages**: a Lean package can be the requirements input (tested; no real-world use reported yet). Public theorem/lemma declarations
  become anchored requirement candidates, definitions and module docs are context, and trust markers are surfaced;
  elaborated facts are read only from a person-exported file, and both done gates check the `@lean` anchors. Guide:
  [lean-audit.md](https://github.com/deixon-dev/deixon/blob/main/docs/user-manual/lean-audit.md).
- **[Petra](https://www.petracode.co.uk/)**: its solver tools, when your agent has them, as cross-checks.

## Requirements

- Python 3.12+
- Java 17+ (the checkers and the Java extractor run on the JVM)
- Maven, only to rebuild the Java extractor/replay shims from source
- Go 1.26+, only to rebuild the Go extractor from source (Node.js needs no
  toolchain: its extractor is in-process)
- An MCP-capable agent client (to drive the tools) or plain Python (for the
  scripts and tests). Any client with tools, prompts, and resources works;
  the mainstream clients documented as supporting all three, as surveyed
  November 2026, are listed in
  [client-support.md](https://github.com/deixon-dev/deixon/blob/main/docs/user-manual/client-support.md).
  Elicitation (form-style questions)
  is optional: where the client lacks it, questions fall back to the
  headless answers file. MCP sampling is explicitly *not* required: it is
  deprecated in the protocol (2026-07-28,
  [changelog](https://modelcontextprotocol.io/specification/2026-07-28/changelog)),
  and, as surveyed November 2026, unsupported by most clients.

TLC (`tla2tools.jar`), the Alloy Analyzer (`alloy.jar`), and Apalache
(`apalache.tgz`, needs z3) are not bundled: they download on first use
from pinned upstream releases, hash-verified, into `~/.cache/deixon`.

## Install

```bash
gh release download v0.7.0 -R deixon-dev/deixon -p "*.whl"
python3 -m venv .venv && source .venv/bin/activate
pip install ./deixon_engine-*-py3-none-any.whl
```

This installs the `deixon_engine` package and the `dxshim` scheduler shim, including the Alloy runner. The
release wheel is the published 0.7.0 artifact, built from the release's own commit with `SOURCE_DATE_EPOCH` fixed, so
a rebuild of that commit with the same toolchain — the pinned `build`, `setuptools` and `wheel` in
`.github/workflows/release-gate.yml`, and the same `SOURCE_DATE_EPOCH` — is the same file. With other versions of those three it may not be: a wheel
records its contents' timestamps and the packaging tool decides the rest, so a different toolchain is a different
file, and `RELEASE-OK.json` names the digest of the one this release carries. The release itself is never rebuilt: a retag carries the exact published bytes again. `pip install deixon-engine` works too, but installs whatever the Python package
index holds, which lags a fresh release (0.6.0 while 0.7.0 is the release). Clone
the repository too for the guides:

```bash
git clone https://github.com/deixon-dev/deixon.git
```

Start at [docs/user-manual/getting-started.md](https://github.com/deixon-dev/deixon/blob/main/docs/user-manual/getting-started.md): it wires the MCP server into
your agent and routes you to a greenfield build, a feature enhancement, or a bug fix. (Developing the engine
itself? `pip install -e .` from a checkout.)

## First run

1. Open your agent with the deixon server enabled. The server hands the agent its skills, so no folder needs
   to be made visible.
2. Ask for a first look at a codebase: *"Take a first look at /path/to/code with deixon."* The agent runs the
   census, proposes slices, and asks you the deployment questions only you can answer. Long
   calls open with a time estimate and keep updating it as stages complete.
3. Follow the findings. Each one names the functions, the property, and the failing interleaving as established
   against the code.

Guided paths:

- `docs/user-manual/use-cases.md` — what each workflow is for (start here)
- `docs/user-manual/field-guide.md` — what to type, how to read reports, how to recover when the run pushes back
- `docs/user-manual/key-concepts.md` — the vocabulary, with examples; `docs/user-manual/glossary.md` — one-line
  definitions
- `docs/user-manual/m2-end-to-end-run.md` — refine a requirements document start to finish (~30–60 min)
- `docs/user-manual/java-first-user-walkthrough.md` — seven first-user journeys on a Java project, every tool
  result reproducible via `tools/dev/walkthrough/tix.py`
- `docs/user-manual/change-at-a-distance-scenarios.md`, `java-external-state-failure-model-run.md` — deeper scenario and Java runs
- `docs/user-manual/node-first-slice-run.md` — one Node slice from proposal to TLC verdict on a message subscriber
- `docs/user-manual/lean-audit.md` — auditing Lean packages: trust inventory, extern seam, slices to TLC verdicts
- `docs/user-manual/bot-teams.md` — no person in the loop: a driver bot answers through a signed envelope
- `docs/user-manual/egm-and-fresh-readers.md` — fresh readers, and working with the Elephant-Goldfish Model
- `docs/user-manual/security-admission.md` — the six-gate admission before any CWE category is named: what each gate reads, and what a 6/6 claim prints with its six limits

## Tests

```bash
python3 -m pytest -q -p no:cacheprovider
```

The suite needs Python 3.12+ and Java 17+. The Java-replay tests (`tests/test_repro_java.py`) need an unsandboxed
runner (they spawn a JVM and attach via JDWP); where spawn or loopback IPC is blocked they skip with the reason.

## Project layout

- `src/deixon_engine/` — the engine (index, checkers, review, guard, requirements mode, MCP server)
- `src/deixon_engine/catalogue/` — the pattern catalogue (`meta_patterns.yaml`), the change-shape bundles
  (`bundles.yaml`) and their example specs, all shipped in the wheel as package data; a wheel that omits them
  cannot load bundles or mine history, so `tests/test_packaging.py` fails on any new data file that is not declared
- `src/deixon_engine/skills/` — the agent skill docs, shipped in the wheel; the supported path is through the server, since folder copies go stale and skip the sha256 check
- `shims/` — deterministic scheduler shims (Python, Java)
- `extractors/` — Java extractor (Maven project) and Go extractor (plain `go build`); the Node extractor is
  in-process (tree-sitter) and lives in `src/`
- `tests/` + `tests/fixtures/` — the suite
- `tools/` — the MCP launcher, the Java replay jar, and a few developer scripts
- `docs/user-manual/` — user guides; `docs/developer/` — engine design notes

`GOVERNANCE.md` holds the rules the code is built to (real checkers, falsification, confirmation before bug,
traceability, one home per fact).

## Status

Active research project. The Python path is the most exercised; Java support follows it from indexing
through confirmation. Go and Node.js follow with fewer detector kinds (5 and 4); Lean is read as text and graded
weak, so it proposes, and it confirms only from a person-exported facts file.

## Why "deixon"?

The Ancient Greek **δεῖξον** (*deîxon*, pronounced **DAYK-son**) is the imperative of *deíknȳmi* (δείκνυμι, "to show,
point out"): **"show!"**
It comes from the Proto-Indo-European root *deyḱ- ("to point out"), which also gave English *index*, *paradigm*
and *verdict*, and, through Sanskrit √diś, Hindi दिशा (*diśā*, "direction"). That is what the tool does: it points to
where your code or requirements go wrong, and shows you the run that breaks them.

## Contributing and security

Issues and discussions are welcome; pull requests are not accepted at this time. See
[CONTRIBUTING.md](https://github.com/deixon-dev/deixon/blob/main/CONTRIBUTING.md). Report security problems privately: [SECURITY.md](https://github.com/deixon-dev/deixon/blob/main/SECURITY.md).

## License

Apache License 2.0 — see [LICENSE](https://github.com/deixon-dev/deixon/blob/main/LICENSE) and [NOTICE](https://github.com/deixon-dev/deixon/blob/main/NOTICE); for third-party software and hosted use, see [third-party-and-hosted-use.md](docs/developer/third-party-and-hosted-use.md).
Copyright 2026 Ashit Patel. "deixon" is the project's name; see CONTRIBUTING.md for how forks may refer to it.
