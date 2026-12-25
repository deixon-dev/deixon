# Skill: model-slice card: the Java memory model

- **Use when:** the run models Java threads.
- **Freedom:** low.
- **Load:** on demand, one card per run.
- **Tools:** `read_skill`, `confirm_counterexample`.
- **Checked by:** `confirm_counterexample` (the tag checks this card names).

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

