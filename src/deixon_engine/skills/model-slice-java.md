# Skill: model-slice card: the Java memory model

- **Use when:** the run models Java threads.
- **Freedom:** low.
- **Load:** on demand, one card per run.
- **Tools:** `read_skill`, `confirm_counterexample`.
- **Checked by:** `confirm_counterexample` (the tag checks this card names).

### The cfg and the first check (forms)

Write the cfg and the first `tla_check` from these forms only; every `<…>` placeholder is your own text, never a value to copy (**checked**: `read_cfg` and TLC refuse a non-directive token or a literal placeholder).

- `SPECIFICATION <spec-definition-name>`: the value is the name of the `Spec` definition in the module, not the module's file name.
- Every `INVARIANT <name>` / `PROPERTY <name>` entry is the bare definition name — never `== …`, never a parenthesised formula (**checked**: `read_cfg` and TLC refuse a non-bare entry). A state predicate (no primes, no temporal operators) is listed `INVARIANT`; a temporal claim is listed `PROPERTY`.
- When a definition is reported orphaned, "declare it" means declare it in the cfg under its kind, or use it — never copy `== …` bodies into the cfg: (**checked**: TLA-ORPHAN refuses a definition neither declared nor used)
  - a property obligation → `INVARIANT <name>` or `PROPERTY <name>` (the choice rule above);
  - `Spec` → the `SPECIFICATION` line above;
  - `Done` names the terminal state; it is declared by being used (in `Next` or `Fairness`), not by listing it as an `INVARIANT`.
  - genuinely unchecked → tag `@not-checked <reason>`, or delete it.
- `Spec` is never listed as an `INVARIANT` (it is not a state predicate) (**checked**: TLC refuses a temporal formula as INVARIANT).
- Write `Init` as one conjunct per `VARIABLE`, joined by `/\`; a per-thread variable is assigned the whole function at once: `<var> = [t \in <Threads> |-> <value>]`.(**checked**: TLC refuses an Init that does not assign each variable)
- Never write the per-thread conjunct as a bare `\A t \in <Threads> : <var>[t] = <value>` line inside `Init`.(**checked**: TLC refuses the bare per-thread form as an unassigned variable)
- Value any declared constant the cfg must set: `Threads == <Threads-set>` in the module, or `CONSTANT Threads = <Threads-set>` in the cfg-facing form.(**checked**: TLC refuses an unvalued CONSTANT)
- `tla_check(module=<path>, cfg=<path>)`: each is the file path the skeleton's result named; a bare module name is not a path, and cfg content is not a cfg path.
- Actions carry their location as `@at <file>: <fragment> [within <Class.method>] [occurrence N]`, exactly one line per action — the full form is §5 of the model-slice skill.

## The Java memory model (Java threads)

Java has no interpreter lock: any two statements of different threads may interleave.
`confirm_counterexample` records this as an assumption on every Java confirmation, and the
switch check always passes — a pause is never refuted for lack of a switch point. There are
no GIL windows and no suspension analysis to do on Java. What can refute a pause instead is
mutual exclusion:

- **Locks.** A lock held on entry to both steps' functions, from every context reaching
  them, refutes (lock identity by name: "a lock is one object across the threads, as the
  model's shared state implies"). A lock taken inside a step's region, and held or taken by
  the other step, is uncertain: a whole-function region cannot say where the pause is. So
  locate your steps: a located step (`@at`) is read between its location and the next, an
  unlocated one over its whole functions. An unlocated step whose function takes a lock
  anywhere turns every pause through it uncertain.
- **Monitors.** A `synchronized` method or block is a lock acquisition with a span: model
  the taking and the release as steps of their own. Tag who holds a monitor with
  `@code monitor:...` (the table under "Classifying variables" below): place the taking
  step's `@at` on the method's signature line or the block's line, and the releasing step's
  at the method's last statement. A `lock()` the extractor paired with its `unlock()` is a
  span the same way. A `tryLock` makes no lock-order edge (a thread that fails gives up
  rather than waits) and never counts as a deadlock park.
- **Volatile.** Two single `volatile` reads/writes of a field are ordered and atomic: not a
  race, so do not model one. A read-then-write in one function (`count++`, a check-then-set)
  still loses updates — model that. `volatile` does not protect a collection's contents:
  item and iteration accesses race as usual.
- **Construction and `final`.** Construction accesses and `final` fields are never live: do
  not model races on state published by a constructor or held in a `final` field.
- **Sharing.** Both steps only from the caller context depends on two user threads (or
  processes) acting on one object: quote the sharing assumption, since the facts pair
  contexts by class, not by instance.
- **Deadlock.** A thread counts as parked at its final label only on a line where it
  blocks: a lock entry (never a `tryLock`) whose lock another parked thread holds there, a
  blocking call with no timeout, or a project call reaching either. Anything else is
  uncertain.

