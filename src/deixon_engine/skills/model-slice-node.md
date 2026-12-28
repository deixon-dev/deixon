# Skill: model-slice card: the Node.js memory model

- **Use when:** the run models the Node.js event loop, workers or shared memory.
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

## The Node.js memory model (event loop, workers, shared memory)

One main thread runs an event loop: synchronous code runs to completion, and
two loop callbacks interleave ONLY at an `await` (or an explicit yield). The
engine pairs loop accesses only across await boundaries, and
`confirm_counterexample` refutes a pause that no await separates. Worker
threads are true parallelism with NO shared heap except what is explicitly
shared:

- **Event loop.** Model each callback as atomic between its awaits: statements
  with no await between them never interleave — do not model a race there. An
  `await` is the loop's only switch point; two accesses race only if an await
  (or a worker step) separates them.
- **Workers and `SharedArrayBuffer`.** Plain variables, objects and closures
  are per-thread: never shared, never raced. Only bytes in a shared
  `SharedArrayBuffer` are cross-thread state. Single `Atomics` ops (`load`,
  `store`, `add`, `exchange`, `compareExchange`) are ordered and atomic; a
  read-then-write still loses updates, and mixed `Atomics`/plain access to
  one address is still a race — model that.
- **Message passing.** `postMessage` structured-clones its payload: the
  receiver gets a COPY, so model no sharing through plain messages. Only a
  transferred `SharedArrayBuffer` (or a listed `transfer` object) is shared
  after the send.
- **Deferral.** `setTimeout`/`setInterval` callbacks and `.then`
  continuations run LATER, after the current synchronous run and any awaits
  before them: a condition checked (or assumed) at scheduling time may be
  stale when they run. Model stale-precondition shapes as check-then-act with
  the check's age made explicit; never let a deferred callback run inside the
  scheduling step.
- **Child processes and cluster.** `child_process` and `cluster` workers are
  separate processes with separate heaps: no shared memory at all, only
  `.send` messaging (also cloned). A "race" across processes is
  message-ordering nondeterminism, not shared-state interleaving — model the
  mailbox, not the heap.
- **Sharing.** As Java: caller-only pairs quote the sharing assumption.
- **Deadlock.** A worker counts as parked where it blocks: an `Atomics.wait`
  with no matching `notify`, an await whose promise nothing resolves, or a
  project call reaching either. The main thread has no join: it parks only in
  `Atomics.wait` (which stalls the whole loop — model the loop as stalled
  while it parks).

Miniature (a wait/notify handshake must complete): the waiter's wait and the
notifier's notify are separate steps joined only by the flag — never one
joint action (that would model a rendezvous, not shared memory):

```tla
VARIABLES pc, flag
Notify == /\ pc[Notifier] = "notify"
          /\ flag' = TRUE /\ pc' = [pc EXCEPT ![Notifier] = "done"]
Wait == /\ pc[Waiter] = "wait" /\ flag
        /\ pc' = [pc EXCEPT ![Waiter] = "done"]
```

