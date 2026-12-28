# Skill: model-slice card: Python asyncio tasks and project event loops

- **Use when:** the run models Python code with asyncio tasks or a loop the code runs itself.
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

## One event loop (asyncio tasks)

Coroutines that run as tasks of ONE asyncio event loop share its one OS thread: another task runs only
where the running one suspends, and a task that blocks in a synchronous call (a `threading.Lock`, `Event.wait`,
`Queue.get`, `time.sleep`) blocks every task on the loop. `confirm_counterexample` uses these rules only when
the spec says which threads are such tasks:

```
\* @loop L: Tasks
Tasks == {1, 2, 3}
```

- The tag is a comment line `\* @loop <name>: <thread ids>`. The ids may be literals (`1, 2`, `"a"`), `m..n`,
  a set, or the name of a definition or cfg constant that holds one. A definition over the cfg's constants
  is evaluated with their values: `Tasks == Closers \cup Readers`, `Tasks == 1..Threads`, nested definitions,
  `\cap`, `\`. What that cannot read (a set-builder, an operator call) is asked of TLC. Use one tag per loop.
- The tag is checked against the code, never taken on trust. Every step of a declared task must be one of these:
  - coroutine code: an `async def` or async generator, an `__await__` method, or a function only coroutine code
    calls;
  - synchronous code that the user's coroutines may call (a library's public function);
  - a done callback of an asyncio task or future (`task.add_done_callback(self._reset)`). The code must show that
    the receiver is asyncio's: a parameter annotated `asyncio.Task`/`asyncio.Future`, a local assigned from
    `create_task`/`ensure_future`/`create_future`, or a property annotated so. asyncio runs such a callback on the
    loop, so declare it in `@loop`. A `concurrent.futures` future's callback runs on the thread that completes it,
    so it is not accepted.

  A step that runs only on another OS thread (a `threading.Thread` target, an executor) gives `mismatch`, naming
  the step. A step in code no execution context reaches gives `uncertain`. So does a tag the tool cannot read;
  the reason names the expression it could not evaluate.
- An accepted tag is listed as an assumption: "threads 1, 2, 3 are assumed to run as tasks on one event loop
  (@loop L)". For a library, `depends_on` adds `library_usage`: whether applications make these calls from tasks
  of one loop. Quote both.
- Between declared tasks a pause needs a suspension point: `await`, `yield from`, `async with`, `async for`, or
  a yield of coroutine code. A delegation (`await f()`, `yield from f()`) suspends when `f` is coroutine code that
  may itself suspend (followed into `f`), or a standard-library asyncio coroutine (`asyncio.wait`, `sleep` ...);
  a delegation to code that never suspends is no suspension point; one whose callee cannot be resolved is
  unknown.
- An `@at` marks where a step starts, and its code runs to the thread's next `@at`. A suspension in the statement
  of the paused step's own `@at` line counts as the pause's switch point: the task is suspended mid-statement,
  before the rest of the step runs. So does one in the next step's own statement, after its first access. This
  holds only when nothing the task does on the far side of that suspension conflicts with the interrupting
  steps. You do not have to move an `@at` to the await inside a callee: `ret = yield from self._update(...)` is
  enough.
- Otherwise the decision is about the finding, not the trace, as for the GIL. A pause the counterexample needs
  where the task does not suspend is `refuted` only when two things hold:
  - the paused task's check-to-use span (its last read before the pause of what an interrupting step writes, to
    its next access of it) provably has no suspension, at instruction level;
  - TLC shows that the failure needs that pause.

  Anything else is `uncertain`, and the reason names the suspension point or what could not be resolved.
- A pause at a call boundary is never `refuted`. Between two calls of the code under test (`pause_reading()`, then
  `resume_reading()`) control is in the caller's code, which is not analysed and may await anything. So model the
  application as one task whose consecutive steps are separate calls; you do not need an extra task for the second
  call. The check treats a pause as at a boundary in three cases:
  - the step's code runs into another function, and the model does not show it is the same call. It is the same
    call only when the step's own `@at` line calls into that function (`await self._helper()`, then a step inside
    `_helper`), or when the task returns to a caller frame that its own earlier steps entered. A function the step's
    function merely can reach through some other call site is a separate call (for example, `connect()` can reach
    `_release_acquired()`, but the task's `release` was a call of its own);
  - the step's code runs back to an earlier (or the same) line of one function: a loop iteration or a second call;
  - the thread returns to its start label.

  The switch check is then `uncertain`, and its reason names the boundary. So is a check-to-use span that spans two
  calls. Only a window inside one call can be refuted.
- Deadlock: a task whose final label is at an `await` counts as parked only when another task of the loop is
  parked in a synchronous blocking call. The reason names that call. An awaited wait (`await ev.wait()`) blocks
  no thread. When no task blocks the loop's thread, a task parked at an await stays "no blocking call ...
  abstraction artefact".
- An attribute of a `threading.local()` (`self._flag.on = True`) is per OS thread. All tasks of one loop share it.
  Threads that are not declared tasks of one loop do not, and a write that another thread's step reads stays
  `uncertain`.
- In the kind check's whole calls, a task of one loop may be switched out at a label where its code may
  suspend, because a task's call spans its awaits. The kind reason lists those labels.
- A confirmed failure among the tasks of one loop has kind `ordering`, or `deterministic`. It is never a race, and
  there is no GIL question. It is `deterministic` when every order of whole calls fails, and also when a plain
  serial order of whole calls fails: only one task moves in the failing behaviour (one synchronous call that
  fails on its own), or the calls run one after another with no task inside a call while another moves, and
  every one is a call the application makes, not a callback the loop invokes (`f = ev.wait(); ev.clear();
  ev.set()`: one coroutine is enough). It stays `ordering` when the failure needs a task paused at an await
  inside its call, or a loop callback at a place in the order that the loop's events decide. The kind reason
  says which.
- The loop's own scheduling state (which task runs, whether a task is done) is not Python state of the code
  under test. Tag it `@ghost`: an unclassified variable keeps every confirmation `uncertain`.

### A project event loop (callbacks of a loop the code runs itself)

Some libraries run their own event loop instead of asyncio's: a library's own `Hub`, tornado's `IOLoop`. One thread runs
a `while` loop that calls the callables handed to it (`add_callback`, `add_reader`, `on_tick.add`) one at a
time, each to its end. The proposer finds such loops by structure and labels their proposals `one event loop:
project loop loop:<class> ...` (see `first-look.md`). To say that modelled threads are callbacks of such a loop,
name the loop by its class's dotted path:

```
\* @loop kombu.asynchronous.hub.Hub: Callbacks
Callbacks == {1, 2}
```

**These are real bugs, not a weaker kind of race.** Two callbacks of one loop never interleave inside each other,
but the loop decides their order, and other callbacks run between them. A timer callback can fire between two
callbacks of one connection; another connection's callback can run between a callback that checks state and the
callback that later relies on it; a close callback can run before a pending one that still uses the object. The
first callback's view is then stale: a lost update, a use after close, a check that no longer holds. All of this
happens on ONE thread, with no sharing question. "Ordering only" or "synchronous callbacks, no suspension" is
therefore never a reason to skip such a proposal: the order of whole callbacks is exactly what `@loop` models and
what confirm and replay check. The proposal says which callbacks touch the item and what could fail; model those.

A short example: a session's command callback reads `self.conn` and a later callback of the same session uses it,
while a timer callback of the same loop may close the session. Each process is one callback (one thread id per
callback), and the loop is named by the dotted class the proposal gives (`loop:<dotted class>` there). A sketch:

```
\* @loop pkg.ioloop.Loop: {Cmd, Use, Timer}
CONSTANTS Cmd, Use, Timer

Read(t)  == pc[t] = "start" /\ t = Cmd /\ seen' = conn /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED conn
Close(t) == pc[t] = "start" /\ t = Timer /\ conn' = NULL /\ pc' = [pc EXCEPT ![t] = "done"] /\ UNCHANGED seen
UseIt(t) == pc[t] = "start" /\ t = Use /\ pc[Cmd] = "done" /\ used' = seen /\ pc' = [pc EXCEPT ![t] = "done"]
\* the property: a callback never uses a connection that was closed after it was read
```

Each action is a whole callback (one step from its start label to `done`), so TLC explores every order of whole
callbacks the loop could pick, and no order splits a callback. A failing order (`Cmd`, `Timer`, `Use`) is an
`ordering` bug when confirm accepts the tag.

- The name is the class's dotted path, as the proposal's `loop:<class>` gives it (`loop:<class>` itself is
  accepted too). A base class names its one detected subclass: `tornado.ioloop.IOLoop` for
  `tornado.ioloop.PollIOLoop`, and the assumption says so. A bare name (`L`) is always an asyncio loop.
- A class that the facts do not detect as a project loop, or a name that is no class of the code, gives
  `uncertain`, and the reason lists the loops that were detected. Model with thread rules then, or say why the
  loop was missed.
- Each declared step must be one of these: a callable handed to that loop (the proposal's callbacks), code only
  such callables call, code the loop's own thread runs, or synchronous code the application's callbacks may call
  (a library's public function; `depends_on` then adds `library_usage`). A step that runs only on another OS
  thread (a `threading.Thread` target, an executor) gives `mismatch`, naming the step.
- An accepted tag is an assumption ("threads 1, 2 are assumed to run as callbacks of one project event loop
  (@loop ...)"), and `depends_on` adds the loop's own question, which the proposal also records: "Are `<Loop>`'s
  callbacks and `<Loop>.<handoff methods>` called only from the loop's thread?" Quote both. Nothing in the code
  proves that only the loop's thread calls them, so the answer is the person's.
- **Between whole callbacks** the loop runs other callbacks. A pause there is possible: its switch check passes
  (model `project-loop`). A pause is between whole callbacks when the thread is back at a label a thread starts
  at, when its step and its next step are separate calls (two callbacks; for calls that are not callables handed
  to the loop, the assumption says they are made from separate callbacks), when the thread does not run again,
  or at a `yield` of a generator callback that the loop resumes.
- **Inside one synchronous callback** no other callback of the loop can run. But this rests on the open question
  above, so it never refutes: the switch check is `uncertain`, its reason names the question, and it adds what the
  thread rules would say if some caller runs on another thread. It is never `refuted` and never "unreachable".
  Two calls that one synchronous function makes one after the other (`SSLIOStream.connect` calls
  `IOStream.connect`, then `wait_for_handshake`) may be inside one callback, so a pause between them is
  `uncertain` too. Refuting such a pause on an answer of "yes" is not implemented: the question has no answer
  store yet.
- **Cross-thread entries keep the thread rules.** A hand-off method that a thread context reaches, or a public one
  that takes a lock (say a `Hub.call_soon` under `_ready_lock`; the proposal lists them in `cross_thread`), runs
  on its caller's thread. So does a callback that a `threading.Thread` also runs. A pause that involves one is
  judged by the thread rules, and the reason says so; its kind is the whole-call re-check's, not relabelled.
- The kind of a confirmed failure among callbacks of one loop follows the asyncio rules above: `ordering`, or
  `deterministic` when one caller making the calls in order is enough. Callbacks the loop invokes are not such
  calls: their order is the loop's. It is never `race`, and there is no GIL question.

