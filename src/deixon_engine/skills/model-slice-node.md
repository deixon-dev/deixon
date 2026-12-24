# Skill: model-slice card: the Node.js memory model

- **Use when:** the run models the Node.js event loop, workers or shared memory.
- **Freedom:** low.
- **Load:** on demand, one card per run.
- **Tools:** `read_skill`, `confirm_counterexample`.
- **Checked by:** `confirm_counterexample` (the tag checks this card names).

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

