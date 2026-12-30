# Skill: model-slice card: the Go memory model

- **Use when:** the run models Go goroutines and channels.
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

## The Go memory model (goroutines and channels)

Go has no interpreter lock: any two statements of different goroutines may
interleave. `confirm_counterexample` records this as an assumption on every Go
confirmation, and the switch check always passes. What can refute a pause
instead is mutual exclusion or channel synchronisation:

- **Mutexes.** A `sync.Mutex`/`sync.RWMutex` Lock/Unlock pair is a span like a
  Java monitor; a `defer mu.Unlock()` runs to the function end (the extractor
  spans it so). A `TryLock` never counts as a deadlock park.
- **Atomics and `sync.Map`.** Single atomic ops are ordered and atomic; a
  read-then-write still loses updates. Mixed atomic/plain access to one
  address is still a race — model that.
- **Channels.** Model a channel as a buffer sequence plus a
  closed flag: `buf \in Seq(Value)`, `closed \in BOOLEAN`. A send appends
  when `Len(buf) < cap` (unbuffered: `cap` is zero, so a send is only enabled
  jointly with a receive — model the rendezvous as ONE action both parties
  take together, never two half-steps). A receive takes the head, or any
  value past `close` (model post-close receives as returning a fixed
  `Zero`). `close` sets the flag; a second `close` and a send-after-close
  are the `double-close` / `send-on-closed` patterns — assert their
  absence (`NoDoubleClose`, `NoSendOnClosed`) rather than assuming it. A
  `select` is nondeterministic choice over the currently enabled cases
  plus its `default`, if any; a `for ... range ch` loop is receives until
  `closed /\ buf = <<>>`.
- **WaitGroup/Once/Cond.** `Add(n)`/`Done`/`Wait` is a counter with a
  zero-gate; `Once.Do(f)` runs `f` at most once per `Once` (a reentrant
  `Do` from inside `f` deadlocks — the `once-reentrant` pattern).
  `Cond.Wait` must sit in a re-check loop like any condition wait.
- **Sharing.** As Java: caller-only pairs quote the sharing assumption.
- **Deadlock.** A goroutine counts as parked where it blocks: a mutex
  entry, a channel send/receive whose peer cannot come, a `Wait` whose
  counter cannot reach zero, or a project call reaching any of these.

Miniature (unbuffered ping-pong must not deadlock): the rendezvous is ONE
action both parties take together — never a send half-step plus a receive
half-step (that models a buffer of one, not a rendezvous):

```tla
VARIABLES pc, closed
Rendezvous(t1, t2) == /\ pc[t1] = "send" /\ pc[t2] = "recv" /\ ~closed
                      /\ pc' = [pc EXCEPT ![t1] = "sent", ![t2] = "done"]
```

Keep the sides separate only when the property is about one side's
progress (a send that must eventually have a peer), and say so.

