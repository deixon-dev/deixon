# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> Glossary

*Level L1 · Audience: anyone who hit an unfamiliar word · Time: 5 min · Prereqs: none · Next: [key-concepts.md](key-concepts.md) for the full version of each*

One-line definitions. Every term expands into [key-concepts.md](key-concepts.md).

- **Actor step** — a step an outside party only starts, tagged `@actor <who>`: it draws no input question, and one confirmation covers every actor step.
- **Alloy** — the structural checker: declares relations, asserts what must hold, answers with a breaking snapshot.
- **Answers file** — `.deixon/answers.yaml`: answers written ahead of a run, for clients that cannot show forms. It counts only when it is the file the run began with, frozen by `begin_run`; scenarios accepted through it are listed in the done report, and the first-look report lists every answer it gave. A `questions:` section answers `ask_user` prompts by id.
- **Assumed callee (`@assume`)** — a tag stating behaviour a spec action assumes of a named callee, anchored to the callee's source line. The lint refuses an anchor that does not resolve to exactly the named callee; a change review flags a touched assumed callee without refusing the review.
- **Apalache** — TLA+'s symbolic second backend (SMT-backed, needs z3): a bounded check used when TLC times out on annotated specs, or on data-heavy slices TLC cannot reach. Z3 is Apalache's solver, not a deixon checker.
- **Arithmetic retry** — a Java proposer pattern: retries or back-offs between components that can repeat forever; fix with capped back-off, jitter, and deterministic tie-breaking.
- **Bug** — a finding statically confirmed against the real code: each step of the counterexample checked against the source. deixon never runs your code to reach a verdict; the one fresh-run exception is `model_derived_tests`, which runs code through an agent-written adapter, as guidance (a legacy recorded-call replay can still re-run an old reproduction: see `SECURITY.md`). Nothing else earns the word.
- **Census** — the cheap whole-tree structural scan: what exists, what looks risky, what the clone lacks.
- **Change review** — base-vs-head verdict: what the change restores, breaks, drifts, or leaves unmodelled.
- **Code-tag gate** — checking refuses specs whose actions lack `@code` tags (terminally named ones excepted), so every checked step attributes to code.
- **Feature grounding** — a feature's `@grounded` targets resolve to published interface operations or accepted golden properties; the feature instances interfaces instead of copying them (`check_grounding`). Not intent grounding.
- **Control cfg** — a cfg marked `\* @control <reason>`, whose failure is expected. It explains a failure only beside a real check; a spec's only check marked as a control stays a finding.
- **Counterexample** — the exact trace or snapshot breaking a property. The deliverable of every violation.
- **Deployment model** — what the code runs as (threads, runtime, replicas, options). Every verdict names its conditions.
- **Drop log** — the golden store's `dropped` list: every guard property dropped, with who approved it. A property the person accepted is dropped only with their yes.
- **EGM (Elephant-Goldfish Model)** — Google's open-source design-review plugin ([repo](https://github.com/google/elephant-goldfish-model)): a long "Elephant" session drafts, fresh "Goldfish" agents review the document alone. deixon works with it upstream and downstream.
- **Evidence policy** — retired: deixon is static-only. It reads code and never runs it to reach a verdict, and a bug must be statically confirmed. A policy file recording another choice is ignored.
- **Equivalence (behaviour comparison)** — per paired spec, whether every head trace stays within the base trace set within stated bounds; reported as behaviour-preserving within bounds, never as unqualified equivalence. A divergence confirmed against both versions' code is reported as introduced; an unconfirmed one stays model-level.
- **Estimate** — a long call's opening time bid from tree size, with a refined ETA as stages complete.
- **E0 / E1 / E2 / E3** — the workflow's four entries: adoption on existing code, new system from prose, change with stated intent, check-in. Each runs stages S1–S5 in order toward a golden copy.
- **Falsifiable** — a requirement carried by a property shown able to fail. Unrefuted properties ship no findings.
- **First look** — the initial pass over a tree: census, coverage, ranked slice proposals, depth checks in budget.
- **Folded-in slice** — a chosen slice claimed covered by another slice's verdict (`folded_into`); the review falsifies the claim when it does not hold.
- **Fresh reader** — an agent that never saw the drafting conversation and reads only the requirements, after EGM's Goldfish. Opt-in; its formal readings are judged by Alloy.
- **Gap** — a rule whose trigger nothing else in the requirements causes; put to the person as a `gap` question, so the requirement says when it happens.
- **Golden** — a property the person accepted (through review or carry-over) and that is pinned in the golden store; not a property deixon verified on its own. A later change breaking it is a regression by definition.
- **Hand-back** — the judge backend that returns the brief to the person's agent, as today. The default; always available, no key needed.
- **Intent grounding** — matching each intent-record item to the change: affected slices, fired bundles, and per-item evidence (`gate_change`). An "accepted-ungrounded" item counts only with the person's recorded yes; a blocked item BLOCKs. Not feature grounding.
- **Intent item** — one claim in a change's intent record for the change gate (`gate_change`). "Accepted-ungrounded" counts only with the person's recorded yes, which `accept_intent_item` asks for.
- **Judge** — one narrow model judgement through a fixed prompt, schema, and bounded input, answered by the person's configured backend and recorded hash-keyed. A judge output is a proposal, never a verdict.
- **Judge backend** — one way a judge call gets answered: hand-back (the default), command, or API.
- **Mine history** — the fix-history miner (`mine_history` tool): co-occurrence, trigger-idiom candidates and calibration inputs from fix-like commits. Candidates only; a person reviews before anything is adopted.
- **Model-level finding** — a hypothesis: the checker broke something, not yet confirmed against the code.
- **Neurosymbolic method** — the verification method, not a name for the systems it is applied to: an agent proposes code and models, symbolic checkers judge them. The loop is shared with neighbours; what deixon adds is confirmation against the source, refusal gates, and graded evidence ([where deixon stands](key-concepts.md#where-deixon-stands)).
- **NFR (Non-Functional Requirement)** — system-wide constraints (scale, deployment, restart behavior). Never sliced.
- **Origin** — where an open question came from: a checker, a fresh reader judged by Alloy, a fresh reader's note, the requirements ledger (a requirement since removed), a drift check, or the agent.
- **Owed slice** — a module with risk and no real verdict yet. It stays owed until a check gives one: a violation, or a property shown able to fail.
- **Proven fresh** — a fresh reading deixon ran itself, in an empty folder with only the reader's instructions (set `DEIXON_JUDGE_COMMAND`). Readings the agent hands over are "recorded, not proven fresh".
- **Reader command** — the agent CLI deixon runs for fresh readers (`claude -p`, `codex exec`, `gemini -p`), set by the person in the server's environment so the agent cannot change it.
- **Reading differs** — a requirement two readings take differently: Alloy shows a situation one allows and the other forbids. Asked as a question.
- **Requirement removed** — a requirement a check has seen that is no longer in the document. Done waits until the person says "Yes, remove it", or it is put back.
- **Scan setting** — a first-look budget value in `policy.yaml`. One that reads less than the default counts only with the person's yes; otherwise the default is used and the report says so.
- **Scenario** — one behavior in plain given/when/then, generated from the checked model. The contract the person signs.
- **Slice** — the unit of modeling: one behavior, the state it owns, the property at risk.
- **Specs-R / specs-I** — the requirements' model (withheld from the coding agent) and the code-as-shipped model. Each `@req` property is carried from R to I, shown holding and falsifiable, before R is archived.
- **SQL shared write** — a Python proposer pattern: raw-SQL reads and writes sharing state across paths, losing updates; guard with one lock or make the update atomic.
- **Timed document** — requirements whose sentences name durations or timing words ("within 3 days", "promptly"): it raises one question about what measures those times, until a step tags a clock or timer input.
- **TLA+** — the behavioral checker: describes states and actions; TLC explores every reachable state at small scope.
- **tutorial_spec / walkthrough** — the agent-narrated tour of a spec run by `tutorial_spec`: why the slice was chosen, its goal and blocks, and how each variable/step maps to code; unresolved mappings are marked, never guessed.
- **Withdrawal proposed** — a bug the agent asked to withdraw that the person has not agreed to. It stays in the report, marked, until they say yes.
- **Witness** — a run showing the model can do something interesting. An unsatisfiable witness means a vacuous model.
