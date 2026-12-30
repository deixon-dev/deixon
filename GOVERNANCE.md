# GOVERNANCE

The rules this code is built to. Each states its obligation and, honestly, what enforces it today: **real** (a
check fails on a breach), **partial** (some breaches are caught; the line says which are not), or **none**. A rule
without a mechanism still binds; Rule 1 says why. Code comments cite these rules by number, so the numbering is
fixed; rules 7 and 8 are retired.

---

## Rule 1 — A MUST is a must-do, and it is also checked

A requirement stated in this file, an `AGENTS.md`, a `CLAUDE.md`, a skill or a prompt binds whoever reads it: a MUST
is a must-do, never a suggestion. A requirement worth stating is also encoded as code that fails — a test, an assertion, a tool
that refuses — because prose states the obligation but only code can detect a breach. An obligation that cannot be
mechanised still binds; it is stated as an obligation and labelled as having no check.

**Enforcement:** partial. The checkable obligations the skills state are refusals in the engine and the MCP
server, as subclasses of `errors.Refusal`. For example, `check_tla` and `check_alloy` refuse a spec any lint
rejects, and `report_finding` refuses a bug without a matching reproduction or confirmation record.
`tests/test_change_guard_skill.py` checks that a skill names only tools and parameters the server has.
`tests/test_rules.py::test_every_skill_must_is_paired_or_exempt` pairs each MUST in `src/deixon_engine/skills/`
with its enforcing refusal, an unpassable signature, or an explicit exemption with a reason, and fails on an
unmapped MUST, a missing marker, or a rotted pointer. MUSTs in this file, `AGENTS.md` and `CLAUDE.md` files and
prompts have no such pairing and bind as prose only.

## Rule 2 — Prove a gate fires before trusting it

Every check that refuses something has a negative test showing that it refuses a real violation and that the
refusal reaches the caller. A gate never seen refusing anything is assumed, not known. A refusal message states
what was refused and why, plus the recovering action (the tool or skill section) where one exists; that last half
is reviewed, not checked.

**Enforcement:** real. `tests/test_rules.py::test_every_refusal_has_a_negative_test` fails when a function that
raises a `Refusal` subclass is never called inside `pytest.raises`, and
`test_the_refusal_check_fires_on_an_untested_gate` shows the check fires. It proves a negative test exists, not
that the refusal reaches the MCP caller.

## Rule 3 — Every claim carries evidence you produced

Report what you measured, with the output, never what you expect. If you did not run it, say "untested". Verify a
subagent's or a tool's report against the artifact it claims to have produced before repeating it.

**Enforcement:** none for general claims. Verdicts the tools produce carry their evidence by construction (Rule 4).

## Rule 4 — Say how strong the verification was

Every verdict names its bounds, the deployment profile it used, and how each neighbour was represented
(published, assumed, unconstrained). "Holds" means within those, never unconditionally.

**Enforcement:** real for engine verdicts. `verdict.Verdict` cannot be built without its bounds, profile and
neighbour kinds (`tests/test_gates.py::test_verdict_cannot_be_built_without_its_qualifiers`).

## Rule 5 — Real checkers only; a missing backend is an error

Formal verdicts come from real TLC and Alloy runs with hard timeouts. Never mock, stub or estimate a verdict. If a
backend is unavailable the run is an error and produces no verdict.

**Enforcement:** real. Every solver run goes through `checker/process.run`, which runs TLC and Alloy with a
mandatory timeout (at most `MAX_TIMEOUT`, one hour) and returns the real exit code. A missing JDK, jar or `javac`, or
a TLC that cannot load, raises `BackendUnavailable`, never a verdict (`tests/test_gates.py`, the
`*_is_backend_unavailable` tests). Downloaded jars are checked against the hashes in
`src/deixon_engine/tools/jars.yaml`.

## Rule 6 — One source per fact

Requirement sentences live only in the requirements document, formulas only in specs, code only in code; specs
point at the others with `@req` and `@code` tags. Anywhere else that needs a value names where it lives instead
of copying it.

**Enforcement:** partial, inside specs. The `TAG-*` lints (`lints/tla.py`, `lints/alloy.py`) reject an unknown or
undeclared `@req`, an unknown `@code`, and a spec comment that copies a requirement's sentence
(`TAG-COPIED-SENTENCE`). Copies between documents, code comments and records are not checked.

## Rule 7 — (retired)

## Rule 8 — (retired)

## Rule 9 — Work in one checkout

Agents working on this repository work in one checkout and give subagents its absolute path, so two copies never
drift apart.

**Enforcement:** none.

## Rule 10 — Generated content goes to its one place

Tests go in `tests/` (named by component), fixtures in `tests/fixtures/`, kept developer scripts in `tools/dev/`
(taking arguments), checker output in temporary folders that `checker/process.run` contains. A path into a
session's scratch directory, a home directory or a private record is never committed.

**Enforcement:** partial. Checker temp output is contained by `checker/process.run`
(`tests/test_java_tmpdir.py`). A leak check on commits and in CI (`.github/workflows/ci.yml`) refuses machine paths and private email addresses. Placement itself is not checked.

## Rule 11 — Engine tools are served over MCP only

Every engine tool is invoked through the local MCP server (`python -m deixon_engine.mcp`) and nowhere else:
no shell CLI, no second client surface. A non-interactive caller (git hooks, CI) reaches tools through the
headless client (`mcp/headless.py`), which speaks the protocol to a spawned server. Three carve-outs are
permanent, each for a reason no protocol call can satisfy: driver key tooling (`driver/__main__.py`) stays
host-side because the private key never enters the workspace; the replay shims (`dxshim` for Python,
the Java replay harness) are imported in-process by harnesses because replay adopts live threads (deixon is
static-only: fresh replays are refused, so they run only when a recorded run is replayed);
hook entry points (`guard/hook.py`,
`workflow/hook.py`, `survey/gate.py`) stay executable because git invokes them, and each enters the engine
only through headless calls. Skills and the user manual never teach a removed CLI again.

**Enforcement:** real. `tests/test_mcp_only.py` fails CI on a shell entry point outside the allowlist
(`__main__` guard or argument parser in the shipped package) and on any removed-CLI mention in skills
or the user manual.
