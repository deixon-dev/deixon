# <img src="https://deixon-dev.github.io/deixon-blog/assets/favicon.svg" alt="deixon logo" width="28" height="28"> Where spec text comes from

Developer reference for who writes which part of a TLA+ or Alloy spec, and what keeps
each part honest. It says what is built, which rules the code enforces, and how much of it has met real code. The
worked example throughout is the seeded `tests/fixtures/shop` system
(its [README](../../tests/fixtures/shop/README.md) lists what is planted):
`InventoryService.reserve` reads the stock row and writes it back under an in-process
lock, which is safe with one copy and loses an update with two.

## Two layers, marked by origin

Every spec element carries `@origin generated` or `@origin agent` (an untagged
hand-written element counts as agent). The marks are what the rules below read.

- **Generated** elements come from the deterministic generators. Same code in, same text
  out (`tests/test_code_index_and_census.py`, `test_skeleton_is_byte_identical_across_runs_and_checkouts`).
- **Agent** elements are the abstraction: action bodies at the chosen atomicity, the
  property, and any state the generator could not classify.

## The generators

### TLA+ skeleton — `src/deixon_engine/skeleton/tla.py`

Reads the code index (Python, Java, Go, Node, Lean) and, when given, the confirmed deployment
model. For a slice (`generate(..., functions=[...], module=...)`) it writes constants,
variables with `@code` tags, platform `INSTANCE` lines, candidate `@bound` constants, and
one placeholder action per function. For the shop slice under the prod profile:

```tla
    \* @bound MaxReserve
    \* @code shop.inventory.service.MAX_RESERVE
    \* code value 10; the raised-bound probe checks 11
    MaxReserve,
...
    \* @code shop.inventory.service.InventoryService._lock
    \* per instance; lock acquired by InventoryService.reserve
    InventoryService_lock,
...
\* platform: Db_ReadCommitted (deployment prod: isolation read_committed)
Db == INSTANCE Db_ReadCommitted WITH Keys <- DbKeys, Vals <- DbVals, Txns <- 1..Threads, db <- Db_db, valid <- Db_valid, rowlock <- Db_rowlock
...
\* @not-checked not modelled yet: the body is a placeholder
Reserve(t) == FALSE
```

Under the `library` profile, which checks one copy of in-process state, the skeleton
declares no `Instances` constant; a profile that kills pods always declares it
(`tests/test_skeleton_instances_profile.py`).

`Init` and `Next` are `FALSE`, so a skeleton cannot reach a verdict until the agent
writes it (`test_skeleton_content_parses_and_cannot_reach_a_verdict`). The only action
bodies the generator writes in full are guarded status transitions
(`if x.status == "a": x.status = "b"`).

### Platform modules — `src/deixon_engine/platform/`

Hand-written, fixed TLA+ modules for the environment (`Db_ReadCommitted`,
`Db_Serializable`, `Queue_AtLeastOnce`, `Pod_CrashRestart`, ...), indexed in
`LIBRARY.json`. Each opens with a trust statement. The skeleton picks them from the
deployment model; `compose/interfaces.py` `apply_profile` binds a spec to a profile
(`Instances` from the copy count, the database module from the isolation level).
`test_read_committed_admits_a_lost_update_and_serializable_excludes_it` pins the
difference between the two database modules.

### Alloy data model — `src/deixon_engine/datamodel/`

`schema.py` reads `CREATE TABLE` statements from `.sql` files and from Python string
literals, Django ORM models, and SQLAlchemy declarative
models: fields become columns, `ForeignKey` becomes a reference.
Precedence is SQL > Django > SQLAlchemy. `model.py` turns tables into sigs, references into
`one` or `lone` fields, and
enforced constraints into facts citing `<file>#<table>.<constraint>`. Candidate asserts
come from the code index. Two of them, generated from `shop/db.py`:

```alloy
-- @origin generated  candidate: refunds.payment_id names payments by convention only (no REFERENCES), and shop.admin.tools.purge_payment deletes from payments
assert NoDanglingRefundsPaymentId { all x: Refunds | some x.payment_id }
```

A status value written by the code but forbidden by a `CHECK` is reported without the
solver. `tests/test_data_model_and_sweep.py` covers the planted defects.

### Alloy class skeleton — `src/deixon_engine/skeleton/alloy.py`

Curated-only: a skeleton is derived only for a slice under one of the structural
patterns in `PATTERNS` (relational-properties, hierarchy-containment,
consistency-coherence, access-control, constraint-satisfaction). State fields come from
the class's constructor, typed fields, and attrs/dataclass annotations, and there is
one predicate stub per public method (`async def` included). Decidable bodies extract
mechanically (verified against the method, else a hand stub); the agent writes the
remaining operation semantics and the assert body. Field and operation names that are
not modellable Alloy identifiers are omitted with a note. Python extraction is native;
Java, Go, and JS/TS extract through pinned tree-sitter grammars
(`tree-sitter==0.26.1`, `tree-sitter-java==0.23.5`, `tree-sitter-go==0.25.0`,
`tree-sitter-javascript==0.25.0`, `tree-sitter-typescript==0.23.2`).
Lean has extractor structure rows for fields and operations, but no mechanical
body extraction yet.

### Interfaces and composition — `src/deixon_engine/compose/`

An interface is the module spec projected onto its exported operations, so the
refinement mapping is the identity. `publish_interface` refuses an interface over
variables the module spec does not declare. TLC checks refinement as a `PROPERTY`.
Clients `INSTANCE` the interface and may change a neighbour's variables only through its
operators (`lint_client_imports`). The shop's
[Inventory_Iface.tla](../../tests/fixtures/shop/.deixon/interfaces/shop.inventory/Inventory_Iface.tla)
is published as partial (reserve only), and
[Orders.tla](../../tests/fixtures/shop/shop/orders/.deixon/Orders.tla) uses it as
`Inv!IReserve`.

### Requirements mode — `src/deixon_engine/refine/`

No generator: the agent translates the numbered requirements document into Alloy and
TLA+, tagging elements `@req`. The engine checks what the agent wrote
(`analysis.py`, `behaviour.py`) and exports acceptance scenarios (`scenarios.py`). Fresh
readers (`readings.py`) are the one other source of spec text here: their Alloy facts
are compared with the agent's model by Alloy. See
[greenfield-run.md](../user-manual/greenfield-run.md) and
[egm-and-fresh-readers.md](../user-manual/egm-and-fresh-readers.md).

The deterministic parts grew in 0.6.0, and each replaces an agent judgement: a rule whose trigger cannot happen is
classified by the unsat core of the failed trigger before it is asked, and reported as a contradiction when the
core blames requirements other than the rule's own (`analysis.py`); a document whose sentences carry timing words
raises one clock question while no `@input` names a clock or timer (`refine/inputs.py`); and an `@actor` step is
read as an initiation claim, covered by one confirmation instead of an input question per step (`refine/inputs.py`,
with the tag lint in `lints/tla.py`). Non-type invariants are explored in one batched run (plus one re-run per
violation), and the guard questions run even when an interaction or deadlock was found first (`behaviour.py`).

## From skeleton to checkable spec

The fixture's [Inventory.tla](../../tests/fixtures/shop/shop/inventory/.deixon/Inventory.tla)
is hand-written as a stand-in for the agent's work. It splits `reserve` into `Read` and
`Write`, because the code issues two statements, and adds the catalogue property
`NoOversell == db["stock"] + sold = InitialStock`. TLC finds the property holding with one
copy and violated with two (`test_two_instance_bug_found_with_two_and_not_with_one`).
Falsification (`falsify.py`) then has to break each obligation with a mutant before it
counts. An obligation no mutant breaks is reported as unrefuted, not as holding.

## Specs in the workflow

Specs-R (requirements' model) and specs-I (code-as-shipped model) are
different artifacts with a checked handoff between them
(`src/deixon_engine/workflow/`, `tests/test_workflow_*.py`):

- S1 writes specs-R (agent-authored from prose at E1/E2; the E0 entry
  has none). S2 hands the coding agent requirements, scenarios, and a
  prompt — the specs stay behind. The hand-off refuses unsettled
  requirements (`tla_reasons` must be empty) and records the active
  triple for the drift check.
- S3 checks the implementation against specs-R per action: binding
  (`@code`/`@at` resolve), guards at the effect point, writes,
  atomicity via split models, and unbound code. Alloy paragraphs
  resolve `@code` and surface unbound elements; structural
  satisfaction is not checked.
- S4 resolves each drift candidate with the person (fix the code, or
  change the requirement through its own acceptance). Answers never
  dispose: only a fix (the re-run), a holds split, or a requirement removal the person approves
  clears a candidate.
- S5 translates each `@req` property into specs-I (`@carried-from`),
  shows it holding and falsifiable there (unrefuted counts as not
  carried), then archives specs-R. Waivers need the person's yes.
  E0 instead recovers requirement stubs from confirmed findings; each
  stub is accepted or dropped before the first golden copy, and each
  accepted stub must be guarded by its confirming spec.

## Rules the code enforces between the layers

1. **Regeneration keeps agent work.** `skeleton/tla.py` `merge` never overwrites an
   `@origin agent` element. Once the agent owns any element, a generated variable or
   constant the spec does not declare is not added back, and a generated placeholder for
   a function an agent element already models is left out. Each skip is listed.
2. **Review gates spec edits by the code diff.** `review/diff.py` `gate_spec_edits`
   refuses a review in which:
   - a changed generated element differs from what the generator produces from the head
     code ("mark it @origin agent if it was refined");
   - an existing element re-targets its `@code` symbols, or a generated element is claimed
     as `@origin agent`, without any of those symbols touched by the diff;
   - an added or removed element's `@code` symbols are not touched by the diff;
   - a changed action cites no `@code` symbol.

   A body-only edit to an existing hand-written element whose `@code` references are
   unchanged is allowed as a spec-only edit and classified by the review (both sides are
   checked, and the spec diff/origins report what moved); see
   [review-spec-only-edits.md](review-spec-only-edits.md).

   The gate reads **definitions only**. `VARIABLES` and `CONSTANTS` declarations, and
   their `@code` tags, are neither diffed nor gated, so a review lets a variable's `@code`
   target move to another field with nothing in the code diff to justify it.

   A per-slice skeleton records its arguments in a `regenerate with: functions=… state=…`
   header line, and the gate regenerates that slice under the review's deployment model.
   A per-slice spec written before the line existed is not compared.
3. **The interface is the stop rule.** If every changed module still refines an
   unchanged interface, its clients are not re-checked. Refinement is checked under the
   profile: in `tests/test_change_review.py`, the same harmless edit stops the review under `dev`
   and re-checks the `Orders` client under `prod`, because two copies no longer refine
   `IReserve`.

## How far each path has met real code

| path | on real code |
|---|---|
| TLA+ skeleton | yes, in all five languages |
| Alloy class skeleton | yes, rarely |
| requirements-mode specs | yes; agent-written by design |
| Alloy data model | yes, including candidate asserts with violated verdicts |
| platform modules | yes for database isolation, queues, replicas and pod crash-restart (skeletons INSTANCE `Db_*`, `Queue_*`, `Db_*Replica*`, `Pod_CrashRestart`; Cache/Session/Deploy still comments) |
| interfaces and composition | review mechanics covered by committed fixture tests (`tests/test_change_review.py`: publish/bind/stop-rule, interface-only changes surface); real-code confirmation so far a manual exercise with no committed rerun; client rechecks still need real client specs |

**How agents use the skeleton in practice.** Agents often read the skeleton and then write the module afresh, with
every element `@origin agent`: many generated declarations reach the written module with name and tags intact, and
some are dropped. Where a bug is missed, its state is usually in no skeleton at all, so the skeleton's coverage of
state matters more than how much of it survives the rewrite.
