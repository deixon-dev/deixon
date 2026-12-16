# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> Claim registry

Every public claim deixon makes about what it can do, with the evidence grade behind it.
Wording anywhere else (README, user manual, blog, release notes) must stay within the
grade its row allows. Grades are certified by the project's independent evaluator (a standing role, not a session); supporting run records are kept privately. This file records the wording.

## The grade ladder

| Grade | Evidence required | Allowed public wording |
|---|---|---|
| Planned | none | "planned", "in progress" |
| Experimental | shipped and tested; no real-input evidence, or only self-authored truth | "experimental", "can", "accepts", "is designed to"; never "finds", "catches", "detects" |
| Demonstrated | at least one end-to-end run on real, non-self-authored input with an outcome checked against external truth, published as a worked example | "has found … in [named example]", "works on [named input]" |
| Measured | recall and precision with intervals on a sealed held-out set with external truth, per stated scope, dated, on a release candidate; void runs counted as misses | "finds X% (95% CI a–b) of [defect kind] on [benchmark], [date], [languages]" |
| Mechanism-tested (mechanism claims only) | a named test that fails if the mechanism is removed | present tense ("verifies", "refuses") |

A sentence covering several scope cells reports the lowest grade, or splits. A grade goes
stale when the engine changes in its area (the `area` column); stale rows are re-certified
or downgraded before the next release announces them.

Two compound labels appear below. **Demonstrated (thin)** is Demonstrated on limited
evidence: same allowed wording, with the thinness noted. A **split grade** (e.g.
Experimental / Mechanism-tested) marks a claim with a mechanism half and an efficacy half;
each half's wording follows its own grade.

## Registry

Blog links below go to the [series](https://deixon-dev.github.io/deixon-blog/) (`B` = base URL
`https://deixon-dev.github.io/deixon-blog`). Test files live in this repository.

| id | wording | kind | grade | scope | area | public evidence | certified |
|---|---|---|---|---|---|---|---|
| C-CODE-1 | From code, deixon has taken a first look, modeled the riskiest slices, and ranked them on real codebases | efficacy | Demonstrated | from-code × Python, Java, Go, Node | first-look, slice-ranking, proposers | [part 21](https://deixon-dev.github.io/deixon-blog/evidence-overview/) + drawers [22](https://deixon-dev.github.io/deixon-blog/sshd-deep-dive/), [23](https://deixon-dev.github.io/deixon-blog/celery-deep-dive/), [24](https://deixon-dev.github.io/deixon-blog/reactor-deep-dive/), [25](https://deixon-dev.github.io/deixon-blog/go-deep-dive/), [26](https://deixon-dev.github.io/deixon-blog/node-deep-dive/) | 2026-12-16 |
| C-CODE-2 | deixon has confirmed counterexamples against real code before calling them bugs | efficacy | Demonstrated | from-code × Python, Java | confirm-counterexample, static-confirmation | [part 10](https://deixon-dev.github.io/deixon-blog/temporal-stomp/), [22](https://deixon-dev.github.io/deixon-blog/sshd-deep-dive/), [23](https://deixon-dev.github.io/deixon-blog/celery-deep-dive/) | 2026-12-16 |
| C-CODE-3 | deixon can review diffs and guard changes against a golden store of accepted properties (experimental); it refuses a review when an approved property newly confirms a defect | efficacy + mechanism | Experimental / Mechanism-tested | from-code × all languages | change-guard, diff-review | efficacy: none yet; review mechanism: `tests/test_review_golden.py::test_newly_confirming_property_refuses_the_review` | 2026-12-05 |
| C-REQ-1 | From requirements, deixon has refined prose into specs and found gaps and contradictions in worked examples | efficacy | Demonstrated | from-requirements × prose | greenfield, paired-prose, binding | [part 3](https://deixon-dev.github.io/deixon-blog/greenfield-pool/) | 2026-12-05 |
| C-REQ-2 | Fresh readers that never saw the conversation can read the requirements while Alloy shows where readings differ (experimental) | efficacy | Experimental | from-requirements × prose | fresh-readers, readings | none yet (mechanism described in [part 5](https://deixon-dev.github.io/deixon-blog/landscape/), [part 14](https://deixon-dev.github.io/deixon-blog/gate-audit/)) | 2026-12-05 |
| C-SDD-1 | Spec Kit, Kiro and OpenSpec markdown specs can be the requirements input (experimental); the readers are tested | efficacy + mechanism | Experimental / Mechanism-tested | from-requirements × SDD | integrations-sdd | efficacy: none yet; reader mechanism: `tests/test_integrations.py` | 2026-12-05 |
| C-EGM-1 | EGM interop numbers requirements from an EGM design doc and writes checked constraints for EGM reviewers | mechanism | Mechanism-tested | from-requirements × EGM | integrations-egm | `tests/test_integrations.py` | 2026-12-05 |
| C-LEAN-REQ-1 | Lean packages can be the requirements input (experimental): theorems and their doc comments become anchored requirements, definitions are context, and trust markers are surfaced; elaborated facts are read only from a person-exported file; the reader and anchor gate are tested | efficacy + mechanism | Experimental / Mechanism-tested | from-requirements × Lean | integrations-lean | `tests/test_lean_requirements.py`, `tests/test_lean_requirements_mcp.py` | 2026-12-16 |
| C-MECH-1 | A driver bot's answers arrive in an ed25519-signed envelope the engine verifies | mechanism | Mechanism-tested | bot-teams | driver, envelope | `tests/test_driver.py`, `tests/test_driver_pinned.py` | 2026-12-05 |
| C-MECH-2 | Narrow model calls are answered by agent CLI or provider API, recorded and replayable | mechanism | Mechanism-tested | judge | judge | `tests/test_judge_cassette.py`, `tests/test_judge_policy.py`, `tests/test_judge_setup.py` | 2026-12-05 |
| C-MECH-3 | Claim, session, done, and review gates refuse to proceed on failure | mechanism | Mechanism-tested | gates | gates | `tests/test_gates.py`, `tests/test_claim_gate.py`, `tests/test_session_gate.py` | 2026-12-05 |
| C-LANG-PY | deixon has found temporal and structural defects in Python code | efficacy | Demonstrated | from-code × Python | python-facts, proposers, confirm | [part 10](https://deixon-dev.github.io/deixon-blog/temporal-stomp/), [part 23](https://deixon-dev.github.io/deixon-blog/celery-deep-dive/) | 2026-12-16 |
| C-LANG-JAVA | deixon has found temporal and structural defects in Java code | efficacy | Demonstrated | from-code × Java | java-facts, proposers, confirm | [part 9](https://deixon-dev.github.io/deixon-blog/feature-log4j/), [part 22](https://deixon-dev.github.io/deixon-blog/sshd-deep-dive/), [part 24](https://deixon-dev.github.io/deixon-blog/reactor-deep-dive/) | 2026-12-16 |
| C-LANG-GO | deixon has found defects in Go code (thin evidence) | efficacy | Demonstrated (thin) | from-code × Go | go-facts, proposers | [part 25](https://deixon-dev.github.io/deixon-blog/go-deep-dive/) | 2026-12-16 |
| C-LANG-NODE | deixon has found defects in Node.js code (thin evidence) | efficacy | Demonstrated (thin) | from-code × Node | node-facts, proposers | [part 26](https://deixon-dev.github.io/deixon-blog/node-deep-dive/) | 2026-12-16 |
| C-LANG-LEAN | deixon can propose findings in Lean code, and can confirm from a facts file the person exports (experimental) | efficacy | Experimental | from-code × Lean | lean-facts | none yet | 2026-12-05 |
| C-SEC-1 | On this pinned apache/mina-sshd tree (4f92e0d3bcba1614b227cf93bed3178213641b56), this temporal pipeline, extended with explicit remote-peer and readiness semantics, found a CWE-362 key-exchange race to a null exchange (CWE-476), confirmed statically at sshd-core/src/main/java/org/apache/sshd/common/session/helpers/AbstractSession.java:771. Not a general claim: not a general CWE-362 detector: one tree, one slice, one property; not a claim, in either direction, about authentication bypass or exposure of a secret or key, and no admission gate tests for either; not a verification of the SSH protocol's security; key-exchange scheduling is not cryptographic proof; CVE not attributed: this pipeline links the defect to no CVE identifier and does not look one up, so this says nothing about whether a CVE exists now or is issued later for the same defect; no severity or CVSS is implied, and no exploit was run; no coverage claim: the tree's other modules were not examined for this category. | efficacy | Demonstrated (thin) | apache/mina-sshd @ 4f92e0d3bcba1614b227cf93bed3178213641b56 × one slice (peer-kex-race) × one property (SafeRemoteKex); six limits as stated in the wording (one tree/slice/property, no bypass or secret/key claim, no protocol verification or cryptographic proof, CVE not attributed, no severity/CVSS or exploit, no coverage) | security-admission, security-profile | `tests/test_security_admission.py` | 2026-12-16 |
| C-BLEND-1 | One review-root can be read as a blend of agent instructions (including skills and tool declarations) and code (experimental): the instruction share of non-blank lines is measured, both poles are refused with a construct-scope note, and an obligation is reported only against one quoted instruction line and one located code path, with no correspondence between the two to check; the boundary, anchor, join, census and composition mechanisms are tested | efficacy + mechanism | Experimental / Mechanism-tested | one review-root × Node, Python (constructed fixtures) | blend, instruction-slices, composition | efficacy: none yet (no real-input evidence in the public tree); mechanism: `tests/test_blend_slices.py`, `tests/test_mcp_tool_contract.py`, `tests/test_tool_refusal_boundary.py` | 2026-12-16 |
