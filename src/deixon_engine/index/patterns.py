"""Static bug-pattern detectors for Python: code shapes that, wherever they occur, threaten one of
the catalogue's properties. Each finding is a ``Pattern`` that names the function, the line, the
state item involved and the property threatened, with one plain sentence of evidence.

**Strictly static.** The code is read with ``ast`` and compiled (never run) by the concurrency
layer (``index/concurrency.py``), whose call resolution, classes of expressions and lock tracking
are reused here; nothing of the analysed code is imported or executed.

**Java.** The Java pattern track (``facts/java_patterns.py``) shares this module's ``Pattern`` type, the kinds
vocabulary (``KINDS`` plus ``JAVA_KINDS``) and every downstream consumer (``survey/slices.py`` ranking, the
catalogue, the MCP tools). Only the detectors differ, and deliberately: the lock-order-cycle rule below reports one
shortest cycle per strongly connected component (``_sccs`` + ``_a_cycle``), while Java enumerates simple cycles of
two to four locks per least lock, capped per start (``_cycles``). Unifying the two enumerations would change one
side's pattern-track output, so it is a behaviour change to measure first, not a refactor.

The rules, listed so a reader can check a finding by hand:

- **db-read-modify-write** (lost update; Django only). A model field read back into its own new value on
  an instance loaded from the database (``x.c = x.c - n`` then ``x.save()``, or ``….update(c=x.c + 1)``), in a
  function with no ``select_for_update`` and with no ``F()`` in the value: the ``db-rmw`` sites of
  ``index/django.py``. Two requests that load the row before either writes both write from the old value.
- **sql-shared-write** (lost update; raw SQL). A table column both read (``SELECT``) and written
  (``UPDATE``/``INSERT``/``DELETE``) through ``execute`` calls: the ``sql-read``/``sql-write`` sites of
  ``index/python.py``. One pattern per writer function, the rest as involved functions. Two
  workers that read the row before either writes both write from the old value (the database
  platform's lost update, ``Db_ReadCommitted``); like ``db-read-modify-write`` this fires on the
  shape, and screening disposes of single-threaded uses.
- **wait-without-predicate-loop** (eventual progress). ``c.wait(...)`` where ``c`` is a condition
  variable, known from its construction: a ``Condition(...)`` or ``condition_object()`` call, a
  project function that returns one, or a factory parameter whose call sites pass ``Condition`` /
  ``condition_object`` (``self._c = condition_factory()``). An ``Event``, a lock or anything not
  shown to be a condition is never a match. The wait matches when no ``while`` loop of the same
  function encloses it: a notify sent before the wait is lost (the waiter sleeps until a timeout or
  forever) and a spurious wakeup returns with the predicate false. ``wait_for`` never matches.
- **late-binding-closure-in-loop** (exactly-once). A ``lambda`` or nested ``def`` inside a
  ``for``/``while`` body whose body reads a name the loop binds (its target, or any name assigned in
  the loop body) that is not one of its own parameters (``lambda cb=cb: ...`` binds early), and that
  escapes the iteration: passed as an argument (except to a consumer that calls it at once:
  ``sorted``, ``map``, ``filter``, ``min``, ``max``, ``any``, ``all``, ``sum``, ``list`` ...),
  assigned to an attribute or item, put in a container literal that escapes, or yielded. A closure
  called directly, or returned (``return`` ends the loop, so the name is not rebound afterwards),
  does not match. ``functools.partial`` is not a closure.
- **create-without-cleanup** (orphaned reference). A call named ``create``, ``acquire``, ``open``,
  ``mkdir``, ``makedirs``, ``lock``, ``register``, ``start`` or ``put``, paired with a release named
  in ``PAIRS`` that is *visible*: in the same function or a method of the same class (or its
  project bases), on the same receiver text or the same result variable, or sharing an argument
  (a ``self`` attribute, a parameter or a string literal). Two exits are reported:
  (A) the acquisition sits in a ``try`` body followed by further calls (so it can succeed and a later
  call raise), and a handler of that ``try`` leaves the function or loop (``return``, ``continue``,
  ``break``, ``raise X``) or swallows the exception with no release later, without the release in
  the handler and with no ``finally`` (of that or an enclosing ``try``) holding it; a handler that
  only re-raises is not reported;
  (B) the release is in the same function after the acquisition, and a ``return`` / ``raise`` (or a
  ``continue`` / ``break`` of a loop holding both) lies between them with no release before it on
  its path, outside ``finally`` cover, not inside an ``if`` that tests the acquisition's result, and
  not in a handler of a ``try`` holding the acquisition (rule A's ground). A ``raise`` is cleaned up when
  an enclosing ``try`` whose body holds it has a handler that catches the raised class (by name, with the
  project and builtin bases it is known to have; a bare ``except``, ``BaseException`` or ``Exception``) and
  releases; a raise of a class no releasing handler catches stays a finding, and its evidence names what
  the handler does catch. A release that sits only in an exception handler runs only on a raise, so a
  ``return`` / ``continue`` / ``break`` before it (``return f`` before ``except: f.close()``) skips
  nothing. ``with`` items are never
  acquisitions; ``return create(...)`` hands the resource to the caller. **A release the scope performs is not a
  missing release**: an acquisition made *on the object a ``with`` statement made and bound*, when that object's
  own end frees it (``with DefaultSelector() as sel:`` ... ``sel.register(...)``: closing a selector drops every
  registration; or a project class whose ``__exit__``/``close`` calls the acquisition's own release on itself), is
  released by the scope on every exit path, the early ``return`` out of the body included, so it is not reported.
  A scope whose end frees something else is not that release -- ``with Session() as s: s.put(url)`` then
  ``s.delete(url)``: closing the session does not undo the PUT, so the skipped ``delete`` is still a finding (see
  ``_scope_frees``). Nor is a scope that frees on **one exit path only** -- a release inside an ``if`` in
  ``__exit__``, or after an early ``return``/``raise`` there, or in a loop whose body jumps past it with a
  ``break``/``continue`` written before it (a loop with no such jump does release on every path) -- or an
  acquisition made through a name the body
  has since **rebound to another object** (see ``_always_runs``, ``_scope_names``). The same fact in Go is a
  ``defer``red close, which runs at return
  (``facts/go_patterns.py``).
- **lock-order-cycle** (deadlock freedom). The lock-order graph has an edge A -> B when lock B is
  acquired while A is held: in one function (nested ``with``, linear ``acquire``), or through a call
  made while A is held to a function that, transitively through the call graph, acquires B. Locks
  are named as in the concurrency layer (``module.Class._lock``), so two instances of one class
  share a name and a self-edge is never reported. An acquisition that cannot block -- a try-lock,
  ``acquire(False)``, ``acquire(0)`` or ``acquire(blocking=False)`` (also ``if not l.acquire(False):
  return``) -- makes a *non-blocking* edge: a thread that fails to get the lock gives up rather than
  waits, so no deadlock can need that edge. Cycles are found on the blocking edges only, so a cycle
  that closes only through a try-lock is not reported. Each cycle of two or more locks is one finding.
- **callback-under-lock** (deadlock freedom). A call, made while a lock is held (locally, or on
  every path into the function: its entry lockset over every project call site, public functions
  and unreached functions entering with none), of a callable that came from outside: a parameter of
  the function (or of an enclosing one), an item of a *callable store*, or a callable store itself.
  A callable store is an attribute some function fills from one of its own parameters
  (``self._callbacks.append(callback)``, ``self._watchers[k] = func``, ``self._fn = fn``). A call the
  concurrency layer resolves to project code (every caller passes a project function, or the stored
  object is of a project class with ``__call__``) is not foreign code and does not match. Collecting
  the callables under the lock and calling them after the release does not match.
- **join-own-thread** (deadlock freedom). A *thread attribute* is an attribute assigned the object a
  thread start creates (``self._t = threading.Thread(target=self._run)``, as the concurrency layer
  records starts). Code *on* that thread is the call-graph closure of its target(s). A ``X.join()``
  call on a thread attribute matches when its function is reached from code on that thread: directly
  through the call graph, or through a *user callback* -- a call, somewhere in the thread's closure,
  of a callable from outside (as in callback-under-lock: a parameter, or a callable store) -- by way
  of a public function that reaches the join. The thread then joins itself (``RuntimeError: cannot join
  current thread``) or, caught, leaves the stop half done. The evidence gives the join site and the
  path. A callback-hypothesis finding carries a trigger verdict: when the callable comes from
  a store, the putter's registration sites are audited, and the evidence names the installed callback
  that reaches the join, or says the trigger is unconfirmed (none reaches it). Unconfirmed is a
  qualifier for the screen, never a burial: the audit under-counts. A join guarded by a same-thread
  test (``if current_thread() is not self._t:`` around it, or
  ``if current_thread() is self._t: return`` before it) is not that bug; instead, when the guarded
  region also does cleanup (stores to state items) that the same-thread path never does, it matches as
  a stop that a call from the thread itself leaves half done (the attribute stays set).
- **process-global-state** (mutual exclusion). A call that changes process-global interpreter state
  through a stdlib API that takes no lock, from the table ``GLOBAL_STATE``: the warnings filters
  (``warnings.catch_warnings()``, ``simplefilter``, ``filterwarnings``, ``resetwarnings``), the locale
  (``locale.setlocale``), the working directory (``os.chdir``), the environment (``os.environ[k] = v``,
  ``del os.environ[k]``, ``os.environ.update/pop/...``, ``os.putenv``, ``os.unsetenv``), the recursion
  limit (``sys.setrecursionlimit``), the trace and profile hooks of new threads (``threading.settrace``,
  ``threading.setprofile``; ``sys.settrace``/``sys.setprofile`` are per-thread and not listed) and the
  default socket timeout (``socket.setdefaulttimeout``). Names resolve through the imports, never by
  name alone. It matches when the function is reachable concurrently: from two or more execution
  contexts (contexts with the same entries under different models count once; an executor context with
  several or an unknown number of workers counts twice, since two of its tasks run at once), or from a public
  function of a class that shows thread-safety intent (``thread_safety_intent``). Process-global
  state is shared whether or not any object is: two threads each with its own object still share it.
  ``signal.signal`` matches only when a thread context (not the caller's, which may be the main thread)
  reaches it: off the main thread it raises ``ValueError``.
- **blocking-under-lock** (deadlock freedom). A call that may park the thread -- ``Queue.get`` (unless
  ``block=False`` or a timeout of 0), ``Event.wait``, ``Condition.wait`` on a condition other than the lock
  held (a ``Condition(lock)`` releases ``lock`` too), ``time.sleep`` (not ``sleep(0)``), ``select.select`` and
  a selector's or poller's ``select``/``poll``, as the concurrency layer records blocking calls; and
  ``os.read`` (unless the file mentions ``O_NONBLOCK``), a socket's ``recv``/``recv_into``/``recvfrom``/
  ``accept`` (unless the file makes a socket non-blocking), and a multiprocessing ``Connection``'s ``recv``/
  ``recv_bytes``/``poll`` (unless ``poll``'s timeout is omitted or 0: the default 0.0 returns at once) -- made
  while holding a lock L, in some context X
  (the locks held there: X's entry lockset of the function plus the locks held at the call), where L is also
  taken (a blocking acquisition, not a try-lock) by a function that a *different* context Y reaches, other
  than one on Y's own way to this call (the same code reached from two contexts is a sharing question). Y then
  waits for L for as long as the call blocks, and when Y is what would wake it (puts the item, sets the
  event) neither proceeds. Two callers (the caller context twice) do not count: whether two user threads
  share the object is a question, not a fact. Unlike callback-under-lock, the code called is known; what
  matters is that it parks.
- **stop-without-join** (mutual exclusion). A *stop* S signals threads -- it sets an Event (``.set()``) or
  stores a bool constant into an attribute that a thread's code reads, or calls ``.stop()`` on a thread
  object (an instance of a project ``threading.Thread`` subclass, or a thread attribute as in
  join-own-thread) -- and then, after the signal, *tears down* state that thread's code accesses: S itself
  (later lines, and functions it calls there, three calls deep), or a caller of S (two callers up) after the
  call of S. Tearing down is a store of ``None`` or an empty literal, ``del``, ``clear``/``pop``/``popitem``/
  ``remove``/``discard`` on the item, or ``close``/``shutdown``/``terminate`` called on it. A thread's code
  is the call-graph closure of its target (a thread attribute's) or of the ``run`` of a ``Thread`` subclass.
  It matches only when nothing on that path joins the signalled thread: no ``join`` of it (or of a receiver
  whose thread is unknown) in S or anything S calls, nor in the caller after the call of S; S is not itself on the thread; and some
  access of the item by the thread holds no lock that the teardown also holds. The thread can still be
  inside its use of the item when it is torn down. Reported at the teardown's function: S, or the caller.
- **sync-lock-across-await** (deadlock freedom). A *coroutine-like* function -- an ``async def`` (coroutine or
  async generator), an ``__await__`` generator, or a ``@types.coroutine`` generator -- holds a *thread* lock
  across one of its suspension points (``await``, ``async with``, ``async for``, ``yield``, ``yield from``). A
  thread lock is shown by its construction: ``threading``/``_thread``/``multiprocessing`` ``Lock``, ``RLock``,
  ``Condition``, ``Semaphore``, ``BoundedSemaphore`` or ``allocate_lock`` (a ``<...multiprocessing...>.Lock()``
  too), directly or returned by a project function (``create_handler_lock()``); an ``asyncio``/``trio``/
  ``anyio`` lock never matches, nor does a lock made in the function itself, nor one not shown to be a lock. A
  receiver the index cannot type is matched by attribute name only when exactly one project attribute has that
  name, and the evidence says so. *Held* means: inside a ``with`` on the lock; after a blocking ``acquire()``
  and before the next ``release()`` of it; or inside a ``with`` on a project ``@contextmanager`` that holds such
  a lock across its ``yield`` (two helpers deep). A lock released before the suspension, and a plain function or
  plain generator, do not match. While the coroutine is suspended its loop runs other tasks on the same OS
  thread; one that takes the lock blocks that thread, so the holder never resumes and the loop deadlocks. The
  pattern names the lock's other takers and the project functions awaited under it (``Pattern.functions``),
  which the proposer puts in the slice.
- **thread-local-across-await** (mutual exclusion). A coroutine-like function stores an attribute of a
  ``threading.local()`` object (``self._busy.flag = True``, ``setattr``, ``del``) before a suspension point
  and stores it again after it, or holds a ``with`` on a project ``@contextmanager`` that sets such an
  attribute before its ``yield`` and resets it after, across a suspension point. Every task of the loop shares
  the thread's local, so a task that runs meanwhile sees the flag set as its own (say, a "deadlock avoided" guard
  that drops the message). ``contextvars`` are per task and never match. ``Pattern.functions`` names the other
  functions that touch the thread-local or use that helper.
- **conditional-store-unconditional-read** (defined before use). An attribute stored in ``__init__`` only under a
  condition -- under an ``if``/``for``/``while``/``match``, in an ``except`` handler, or in a ``try``/``else`` --
  read by a bare ``self.attr`` load in another method of the class hierarchy. Both ``if`` branches storing the
  attribute counts as unconditional (the check climbs past that ``if``); so does a loop with an ``else`` that
  stores it, when every ``break`` of the loop follows a store of it in an enclosing block (the
  ``for driver in ...: ... store; break`` / ``else: store`` lookup); a store in a ``try`` body counts as
  unconditional. **A store anywhere in the type refutes it**: an unconditional store in another ``__init__`` of
  the hierarchy (a base class storing the default while the subclass overrides it under a condition), a class
  attribute of that name (``_re_format = None`` in the class body), and a sibling branch that calls a project
  method of the same object which stores it on every path through that method (``else: self.clear()``, where
  ``clear`` stores it; a helper that calls the storing method under an ``if`` settles nothing). A *conditional*
  store in a base ``__init__`` refutes nothing: both may skip. A ``None``-guard does not protect the read, because
  evaluating the guard is itself the crash;
  a read in a ``try`` body whose handlers catch ``AttributeError`` (or ``Exception``, or bare) is protected.
  Reads in the same ``__init__``, ``del``, and ``hasattr``-dominated reads are not matched.
- **restore-skipped-on-error** (orphaned reference). ``v = O.m(new)`` ... ``O.m(v)`` in one function: the saved
  name is not a parameter, the call does not read it, and a later call on the same receiver text and method name
  passes it back. The finding fires when a ``try`` between them has a handler that exits (``return``/``raise``/
  ``continue``/``break``, but not a bare re-raise alone) or swallows with no restore after the ``try`` and no
  ``finally`` restore, or when a ``return``/``raise`` -- or a loop exit of a loop holding both -- lies between the
  save and its first restore with no restore before it on its path and no covering handler. The exit rules mirror
  ``create-without-cleanup`` for the save/restore idiom; a ``try`` whose body holds no call cannot raise one.

- **terminate-under-guard** (deadlock freedom). A ``X.terminate()`` / ``X.kill()`` call (any receiver),
  or ``os.kill(...)``, lexically inside a ``with`` whose item calls a ``@contextmanager`` helper ``H`` (a guard
  whose locks may not resolve: ``channel.rlock`` of a parameter), while a thread or process entry's code also
  runs under ``H`` (the same helper, resolved, not by name). Terminating the worker while it may hold the guard
  strands whatever the guard protects (a killed process releases no lock). The same shape with a named lock held
  (``with self.lock:``) matches when the entry's code acquires that lock.
- **blocking-under-guard** (deadlock freedom). A call that may park its thread -- one the
  blocking-under-lock rule counts (``parking_calls``), a call that reaches one in another function, or an
  attribute call the analysis resolves to neither project code nor a known library (unknown code may park) --
  lexically inside a ``with`` whose item calls a ``@contextmanager`` helper ``H``, while a thread or process
  entry's code also runs under ``H`` (the same helper, resolved, not by name). The guard's locks do not resolve
  at the site, which is why blocking-under-lock and callback-under-lock miss the shape; the entry's wait on the
  same guard is the contention. A site on the entry's own path is its own party and does not count -- unless it
  is a parking call and several workers run the entry (a pooled process entry): one worker parks while another
  waits on the guard. If the call parks while the entry waits on the guard, neither proceeds.
- **discarded-task** (ordering). An expression statement whose value is a task start the concurrency layer
  records -- ``asyncio.create_task`` / ``asyncio.ensure_future`` resolved through the imports, or a ``.create_task``
  / ``.ensure_future`` attribute call that does not resolve to project code -- given a coroutine call, so the
  coroutine is created right there. The Task is dropped: nothing awaits it, cancels it or reads its exception, the
  event loop keeps only a weak reference to it (the asyncio documentation says to keep one), and its coroutine runs
  interleaved with whatever the creator does next, in no promised order (a cancel request sent by a
  dropped task can reach the server after the next command has started). A kept, stored, awaited, returned or chained
  (``.add_done_callback``) result does not match, nor does ``ensure_future`` of an existing future.
  ``Pattern.functions`` names the project coroutine the task runs.

**Hand-offs.** A function passed as an argument (``loop.add_callback(self._done)``,
``executor.submit(f)``) is not called there, so it does not run under the locks held at that site. The
lock closure of callback-under-lock carries no lock along such an edge: an edge the concurrency layer
marks as a hand-off, or a function reference passed to a project function that never calls one of its
own parameters directly (it stores or queues it). A receiver that calls its parameter at once
(``def run(self, func): return func()``) runs it under the caller's locks, so that edge carries them.

**Thread-safety intent** (``thread_safety_intent``) of a class (or, for module-level code, a module):
a member takes a lock; an attribute (or global) holds a lock or sync primitive (``Lock``, ``RLock``,
``Condition``, ``Semaphore``, ``Event``, ``Barrier``, a ``Queue``, ``threading.local``); a member starts an
execution context, or the class subclasses ``threading.Thread``; or a docstring of the class or a member
claims thread safety ("thread-safe", "from multiple threads") without negating it ("not thread-safe").
A claim counts because it is a claim to test. Intent is read over the class's project bases and
subclasses together.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

from .concurrency import Context, _Analysis, _Fn, _cm_kind, _last_name, _text, _Walk
from .python import INIT_PROVIDERS, CodeIndex

KINDS = ("wait-without-predicate-loop", "late-binding-closure-in-loop", "create-without-cleanup",
         "lock-order-cycle", "callback-under-lock", "join-own-thread", "process-global-state",
         "blocking-under-lock", "stop-without-join", "sync-lock-across-await", "thread-local-across-await",
         "conditional-store-unconditional-read", "restore-skipped-on-error", "terminate-under-guard",
         "blocking-under-guard", "discarded-task", "db-read-modify-write",
         "sql-shared-write", "reentrant-protocol-mutates-shared-resource")
PROPERTY = {
    "wait-without-predicate-loop": "eventual progress",
    "late-binding-closure-in-loop": "exactly-once",
    "create-without-cleanup": "orphaned reference",
    "lock-order-cycle": "deadlock freedom",
    "callback-under-lock": "deadlock freedom",
    "join-own-thread": "deadlock freedom",
    "process-global-state": "mutual exclusion",
    "blocking-under-lock": "deadlock freedom",
    "stop-without-join": "mutual exclusion",
    "sync-lock-across-await": "deadlock freedom",
    "thread-local-across-await": "mutual exclusion",
    "conditional-store-unconditional-read": "defined before use",
    "restore-skipped-on-error": "orphaned reference",
    "terminate-under-guard": "deadlock freedom",
    "blocking-under-guard": "deadlock freedom",
    "discarded-task": "ordering",
    "db-read-modify-write": "lost update",
    "sql-shared-write": "lost update",
    "reentrant-protocol-mutates-shared-resource": "exactly-once",
}
# process-global interpreter state changed through stdlib APIs that take no lock: resolved name -> what changes
GLOBAL_STATE = {
    "warnings.catch_warnings": "the process-wide warnings filters (catch_warnings saves them on entry and "
                               "restores its saved copy on exit)",
    "warnings.simplefilter": "the process-wide warnings filters",
    "warnings.filterwarnings": "the process-wide warnings filters",
    "warnings.resetwarnings": "the process-wide warnings filters",
    "locale.setlocale": "the process locale",
    "os.chdir": "the process working directory",
    "os.putenv": "the process environment",
    "os.unsetenv": "the process environment",
    "sys.setrecursionlimit": "the interpreter's recursion limit",
    "threading.settrace": "the trace hook of every thread started later",
    "threading.setprofile": "the profile hook of every thread started later",
    "threading.settrace_all_threads": "the trace hook of every thread",
    "threading.setprofile_all_threads": "the profile hook of every thread",
    "socket.setdefaulttimeout": "the default timeout of every new socket",
    "signal.signal": "the process's signal handlers",
}
_ENVIRON = "os.environ"
_ENVIRON_MUTATORS = {"update", "pop", "popitem", "clear", "setdefault"}
_NOT_CONCURRENT_KINDS = {"caller", "callback", "async-task", "greenlet"}   # may be the main thread
_SYNC_MAKERS = {"Lock", "RLock", "Condition", "Semaphore", "BoundedSemaphore", "Event", "Barrier", "Queue",
                "SimpleQueue", "LifoQueue", "PriorityQueue", "JoinableQueue", "allocate_lock", "local"}
THREAD_SAFE_CLAIM = re.compile(r"thread[- ]?safe(?:ty)?|threadsafe|(?:from|by|across|between) (?:any|multiple|"
                               r"several|many|other|different|concurrent) threads?", re.I)
_NEGATION = re.compile(r"\b(?:not|never|no|unsafe|isn't|aren't|non)\b|n't\b", re.I)
_SAME_THREAD = {"current_thread", "currentThread", "get_ident", "get_native_id"}
_EXITS = (ast.Return, ast.Raise, ast.Continue, ast.Break)
PAIRS = {
    "create": {"delete", "remove"},
    "acquire": {"release"},
    "open": {"close"},
    "mkdir": {"rmdir", "rmtree", "remove"},
    "makedirs": {"rmdir", "rmtree", "removedirs"},
    "lock": {"unlock", "release"},
    "register": {"unregister"},
    "start": {"stop", "cancel"},
    "put": {"delete", "remove"},
}
_CONDITION_MAKERS = {"Condition", "condition_object"}
_EAGER = {"sorted", "sort", "map", "filter", "min", "max", "any", "all", "sum", "list", "tuple", "set",
          "frozenset", "dict", "reduce", "groupby", "sub", "subn", "next", "enumerate", "zip"}
_STORE_ADDERS = {"append", "add", "insert", "appendleft", "setdefault"}
_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)
_PARKING = {"queue-get", "wait", "sleep", "select"}          # blocking-under-lock: concurrency-layer ops
_SOCKET_RECV = {"recv", "recv_into", "recvfrom", "recvfrom_into", "accept"}
_PIPE_OPS = {"recv", "recv_bytes", "poll"}          # parking_calls: multiprocessing Connection ops
_CLEARS = {"clear", "pop", "popitem", "remove", "discard"}    # stop-without-join: teardown of an item
# scope objects whose own end frees what was registered on them: a selector or poller drops every registration
# when it is closed (selectors.BaseSelector.close: "make sure that any underlying resource is freed"), so a
# registration on one is released by the `with` statement that made it, not by a later `unregister`.
_SCOPE_REGISTRY = {"selectors.DefaultSelector", "selectors.SelectSelector", "selectors.PollSelector",
                   "selectors.EpollSelector", "selectors.DevpollSelector", "selectors.KqueueSelector",
                   "select.epoll", "select.poll"}
_CLOSERS = {"close", "shutdown", "terminate"}
_LOOPS = (ast.For, ast.AsyncFor, ast.While)
# sync-lock-across-await / thread-local-across-await
_THREAD_LOCK_MAKERS = {"Lock", "RLock", "Condition", "Semaphore", "BoundedSemaphore", "allocate_lock"}
_THREAD_LIBS = {"threading", "_thread", "thread", "multiprocessing", "dummy_threading"}
_THREAD_LOCAL = {"threading.local", "_thread._local", "_threading_local.local"}
_COROUTINE_DECORATORS = {"coroutine"}
# discarded-task: the concurrency layer's task starts that hand back a Task (``async_``: ``asyncio.async`` after the
# Python 2 rewrite); gather and run_coroutine_threadsafe are starts too, but not this rule's
_TASK_STARTS = {"create_task", "ensure_future", "async_"}          # types.coroutine / asyncio.coroutine: a generator-based coroutine
# reentrant-protocol-mutates-shared-resource: protocol/lifecycle methods that, called again while an
# instance is active, reset shared state. A hit is a place to look, not a bug. Python's adapter names
# the four dunder iterator methods below; the reset/restart/reopen lifecycle names are the Java/Go/Node
# adapters' shape (facts/{java,go,node}_patterns.py), not Python's.
_REENTRANT_METHODS = {"__iter__", "__next__", "__aiter__", "__anext__"}
_REENTRANT_FLAGS = {"active", "running", "started", "open", "busy", "iterating", "live"}


@dataclass(frozen=True)
class Pattern:
    kind: str          # one of KINDS
    function: str      # qualified name, e.g. "pkg.handlers.utils.AsyncResult.wait"
    file: str          # repo-relative path
    line: int
    state: str         # the state item involved ("module.Class.attr"), or "" if none
    property: str      # the catalogue property it threatens
    evidence: str      # one plain sentence: what the code does and why it matches
    functions: tuple = ()   # other functions the finding involves (e.g. the lock's other takers), for the proposer
    locks: tuple = ()       # lock-order-cycle members carry the cycle (``pairs`` reads it); () otherwise
    pairs: tuple = ()       # ((A, B, rev_fn|None, rev_line|None), ...) per consecutive pair


def bug_patterns(index: CodeIndex, analysis: _Analysis | None = None) -> list[Pattern]:
    """Every bug pattern in the indexed code (see the module docstring for each rule). ``analysis`` is the
    whole-program analysis of ``index`` when the caller already built one with the default runtime."""
    d = _Detectors(analysis if analysis is not None else _Analysis(index))
    out = d.waits() + d.closures() + d.cleanup() + d.lock_cycles() + d.callbacks_under_lock() + d.own_joins() \
        + d.process_global() + d.blocking_under_lock() + d.stops_without_join() + d.sync_locks_across_await() \
        + d.thread_locals_across_await() + d.attr_inits() + d.save_restore() + d.terminates_under_guard() \
        + d.blocking_under_guard() + d.discarded_tasks() + d.reentrant_protocols() \
        + db_read_modify_writes(d.an.index) \
        + sql_shared_writes(d.an.index)
    return sorted(set(out), key=lambda p: (p.file, p.line, p.kind, p.function, p.state, p.evidence))


def db_read_modify_writes(index: CodeIndex) -> list[Pattern]:
    """Each ``db-rmw`` site (``index/django.py``) as a pattern. The row was loaded into ``x`` before the
    write, so between that read and the write another request can update the same row; under read committed (or
    any level below serializable without a row lock) one of the two updates is lost."""
    out = []
    for s in index.of("db-rmw"):
        var, how, wline = (s.note.split("|") + ["", "", ""])[:3]
        model, field = s.target.rsplit(".", 1)
        others = tuple(sorted({x.function for x in index.of("db-rmw") if x.target == s.target} - {s.function}))
        out.append(Pattern(
            "db-read-modify-write", s.function, s.file, s.line, s.target, "lost update",
            f"`{s.function.rsplit('.', 1)[-1]}` computes `{var}.{field}` from the value it read with the row "
            f"(`{model.rsplit('.', 1)[-1]}`, a database row) and writes it back with `{how}` at line {wline}, with no "
            f"`select_for_update` in the function and no `F()` expression: two requests that load the row before "
            f"either writes both write from the old value, and one update is lost (the database platform's "
            f"lost update, `Db_ReadCommitted`).", functions=others))
    return out


def sql_shared_writes(index: CodeIndex) -> list[Pattern]:
    """Each raw-SQL table column both read and written through ``execute`` calls. Unlike
    ``db-read-modify-write`` (one function, proven dataflow) this fires on sharing alone: the
    written value may or may not derive from the read, so the screen disposes. ``DELETE`` sites
    (table-wide) are not covered yet."""
    out = []
    readers: dict[str, set[str]] = {}
    for s in index.of("sql-read"):
        readers.setdefault(s.target, set()).add(s.function)
    for s in index.of("sql-write"):
        if s.target.endswith(".*"):
            continue
        if "f()" in (s.note or ""):
            continue          # atomic server-side update (Django F()): no read-modify-write hazard
        table = s.target.split(".", 1)[0]
        rds = sorted(readers.get(table, set()))
        if not rds:
            continue
        fn = s.function.rsplit(".", 1)[-1]
        who = ", ".join(sorted({w.rsplit(".", 1)[-1] for w in rds}))
        others = tuple(sorted((set(rds) | {x.function for x in index.of("sql-write")
                                           if x.target == s.target}) - {s.function}))
        out.append(Pattern(
            "sql-shared-write", s.function, s.file, s.line, s.target, "lost update",
            f"`{fn}` writes `{s.target}`, a column its table also reads with `SELECT` ({who}): if "
            f"the written value derives from a read, two workers that read the row before either "
            f"writes both write from the old value (the database platform's lost update, "
            f"`Db_ReadCommitted`).", functions=others))
    return out


# ----------------------------------------------------------------------------- helpers

_BUILTIN_EXC: dict[str, set[str]] = {}


def _builtin_exceptions() -> dict[str, set[str]]:
    """Builtin exception class name -> the names of it and its bases (``IOError`` -> OSError, Exception, ...),
    read from this interpreter's class tree (no import)."""
    if not _BUILTIN_EXC:
        stack = [BaseException]
        while stack:
            k = stack.pop()
            if k.__module__ == "builtins" and k.__name__ not in _BUILTIN_EXC:
                _BUILTIN_EXC[k.__name__] = {b.__name__ for b in k.__mro__ if b is not object}
            stack.extend(k.__subclasses__())
        for alias in ("IOError", "EnvironmentError"):
            _BUILTIN_EXC.setdefault(alias, _BUILTIN_EXC.get("OSError", {alias}) | {alias})
    return _BUILTIN_EXC

def _own(node):
    """Nodes of a function or statement list region, not inside nested functions, lambdas or classes."""
    stack = list(node) if isinstance(node, list) else list(ast.iter_child_nodes(node))
    while stack:
        n = stack.pop()
        yield n
        if not isinstance(n, _DEFS):
            stack.extend(ast.iter_child_nodes(n))


def _parents(root) -> dict[int, ast.AST]:
    """Parent of every node in ``root``'s own region (nested definitions included as leaves)."""
    par: dict[int, ast.AST] = {}
    stack = [root]
    while stack:
        n = stack.pop()
        for c in ast.iter_child_nodes(n):
            par[id(c)] = n
            if not isinstance(c, _DEFS):
                stack.append(c)
    return par


def _ancestors(n, par, stop):
    cur = par.get(id(n))
    while cur is not None and cur is not stop:
        yield cur
        cur = par.get(id(cur))


def _pos(n) -> tuple:
    return (n.lineno, n.col_offset)


def _end(n) -> tuple:
    return (n.end_lineno or n.lineno, n.end_col_offset or 0)


def _inside(n, outer) -> bool:
    return _pos(outer) <= _pos(n) and _end(n) <= _end(outer)


def _leaves_loop_around(jump, target, par, stop) -> bool:
    """``jump`` (a ``break``/``continue``) leaves a loop that also encloses ``target``: that turn leaves before the
    target runs. A jump whose innermost loop is a nested one ahead of the target leaves *that* loop only, and the
    turn carries on to the target, so it skips nothing and this is False."""
    loop = next((a for a in _ancestors(jump, par, stop) if isinstance(a, _LOOPS)), None)
    return loop is not None and any(a is loop for a in _ancestors(target, par, stop))


def _calls(region) -> list[ast.Call]:
    return [n for n in _own(region) if isinstance(n, ast.Call)]


def _always_exits(node) -> bool:
    """Every path through ``node`` leaves the function (``return``/``raise``): all branches of an ``if``/``try``
    exit. Conservative: false when unsure, so it can only stop a scan early, never claim a store runs."""
    if isinstance(node, (ast.Return, ast.Raise)):
        return True
    if isinstance(node, ast.If):
        return bool(node.orelse) and _block_exits(node.body) and _block_exits(node.orelse)
    if isinstance(node, ast.Try):
        if _block_exits(node.finalbody):
            return True
        handlers_exit = (not node.handlers) or all(_block_exits(h.body) for h in node.handlers)
        if _block_exits(node.body):
            return handlers_exit
        return bool(node.orelse) and _block_exits(node.orelse) and handlers_exit
    return False


def _block_exits(stmts) -> bool:
    return any(_always_exits(s) for s in stmts)


def _before(node, stop, fn, par) -> list:
    """The statements inside ``stop`` that can run before ``node``: those ahead of it in each statement list on
    its path, and, for a loop that encloses it, the whole of that loop's body -- an earlier turn round the loop
    ran the ones written after it. In source order, which is the order a statement list runs in."""
    out, cur = [], node
    for a in list(_ancestors(node, par, stop)) + [stop]:
        for field in ("body", "orelse", "finalbody", "handlers"):
            block = getattr(a, field, None)
            if isinstance(block, list) and cur in block:
                i = block.index(cur)
                out += block[:i]
                if isinstance(a, _LOOPS) and field == "body":
                    out += block[i:]                   # the next turn round the loop
        cur = a
    out.sort(key=_pos)
    return out


def _target_names(t) -> list[str]:
    """The names a store target binds: a plain name, both sides of a tuple/list unpack, a starred rest. An
    attribute or subscript target binds no local name."""
    if isinstance(t, ast.Name):
        return [t.id]
    if isinstance(t, ast.Starred):
        return _target_names(t.value)
    if isinstance(t, (ast.Tuple, ast.List)):
        return [n for e in t.elts for n in _target_names(e)]
    return []


def _bindings(s) -> list[tuple]:
    """``(name, value node or None)`` for each name statement ``s`` binds, in its own region (a nested ``def``'s
    local names are not this function's). ``None`` is a store whose value is not one expression: an augmented
    assignment, a loop or ``with`` target, an ``except ... as`` name, a delete."""
    out: list[tuple] = []
    for n in _own([s]):
        if isinstance(n, ast.Assign):
            out += [(x, n.value) for t in n.targets for x in _target_names(t)]
        elif isinstance(n, ast.AnnAssign):
            if n.value is not None:
                out += [(x, n.value) for x in _target_names(n.target)]
        elif isinstance(n, ast.NamedExpr):
            out += [(x, n.value) for x in _target_names(n.target)]
        elif isinstance(n, ast.AugAssign):
            out += [(x, None) for x in _target_names(n.target)]
        elif isinstance(n, ast.Delete):
            out += [(x, None) for t in n.targets for x in _target_names(t)]
        elif isinstance(n, (ast.For, ast.AsyncFor)):
            out += [(x, None) for x in _target_names(n.target)]
        elif isinstance(n, (ast.With, ast.AsyncWith)):
            out += [(x, None) for i in n.items if i.optional_vars is not None
                    for x in _target_names(i.optional_vars)]
        elif isinstance(n, ast.ExceptHandler) and n.name:
            out.append((n.name, None))
    return out


class _Detectors:
    def __init__(self, an: _Analysis):
        self.an, self.e = an, an.e
        self.ctxs = an.contexts()                  # also records the project spawners closure() needs
        self.fns = sorted(self.e.fns.values(), key=lambda f: f.q)
        self._attr_values: dict[str, list] | None = None
        self._stores: dict[str, str] | None = None
        self._putters: dict[str, list[tuple[str, str, int]]] | None = None
        self._trigger_reach: dict[str, tuple] | None = None

    # -- shared -----------------------------------------------------------------------------
    def name(self, fn: _Fn) -> str:
        return fn.base

    def pat(self, kind, fn, line, state, evidence) -> Pattern:
        return Pattern(kind, self.name(fn), fn.f.rel, line, state, PROPERTY[kind], evidence)

    def attr_values(self) -> dict[str, list]:
        """state key ``module.Class.attr`` -> [(assigned value, function or None)]."""
        if self._attr_values is None:
            out: dict[str, list] = {}
            for fn in self.fns:
                for target, value, _ in fn.attr_assigns:
                    if value is None:
                        continue
                    for k in self.e.state_keys(target, fn)[0]:
                        out.setdefault(k, []).append((value, fn))
            for c in self.e.classes.values():
                for name, value, _ in c.class_values:
                    if value is not None:
                        for o in self.e.owners(c.q, name):
                            out.setdefault(f"{o}.{name}", []).append((value, None))
            self._attr_values = out
        return self._attr_values

    def values_of(self, e, fn) -> list:
        """The expressions assigned to a name or attribute (flow-insensitive)."""
        if isinstance(e, ast.Name):
            b = self.e.binder(fn, e.id)
            if b is not None:
                return [(v, b) for v in b.assigns.get(e.id, ())]
            r = self.e.ref(e.id, fn)
            if r and r[0] == "global":
                mod, _, name = r[1].rpartition(".")
                rel = self.e.dotted_rel.get(mod)
                return [(v, None) for v in self.e.files[rel].module_assigns.get(name, ()) if v is not None] \
                    if rel else []
            return []
        if isinstance(e, ast.Attribute):
            keys, _ = self.e.state_keys(e, fn)
            return [x for k in keys for x in self.attr_values().get(k, ())]
        return []

    def call_args(self, g: str, param: str) -> list:
        """(argument expression, calling function) for each resolved project call of ``g`` that passes
        ``param``."""
        gf = self.e.fns[g]
        out = []
        for fn in self.fns:
            for c in fn.call_nodes:
                res = self.e.resolve_call(c, fn)
                if g not in res.targets:
                    continue
                params = list(gf.positional)
                if res.bound and gf.kind in ("method", "property", "setter", "classmethod") and params:
                    params = params[1:]
                for k in c.keywords:
                    if k.arg == param:
                        out.append((k.value, fn))
                if param in params:
                    i = params.index(param)
                    if i < len(c.args) and not any(isinstance(a, ast.Starred) for a in c.args[:i + 1]):
                        out.append((c.args[i], fn))
        return out

    # -- 1. wait without a predicate loop -------------------------------------------------------
    def condition(self, e, fn, depth=0) -> str:
        """How ``e`` is known to be a condition variable, or "" when it is not shown to be one."""
        if depth > 4 or e is None:
            return ""
        if "ext:Condition" in self.e.types(e, fn):
            return "it is constructed as a Condition"
        for v, vfn in self.values_of(e, fn):
            how = self.condition_value(v, vfn, depth + 1)
            if how:
                return how
        return ""

    def condition_value(self, v, fn, depth) -> str:
        if depth > 4:
            return ""
        if isinstance(v, ast.Call):
            last = _last_name(v.func)
            if last in _CONDITION_MAKERS:
                return f"it is made by {_text(v)}"
            # a factory parameter: what the callers pass
            if isinstance(v.func, ast.Name) and fn is not None:
                b = self.e.binder(fn, v.func.id)
                if b is not None and v.func.id in b.params:
                    for a, afn in self.call_args(b.q, v.func.id):
                        if _last_name(a) in _CONDITION_MAKERS and not isinstance(a, ast.Call):
                            return (f"it is made by the factory parameter {v.func.id}, to which "
                                    f"{afn.base} passes {_text(a)}")
                        how = self.condition_value(a, afn, depth + 1) if isinstance(a, ast.Lambda) else ""
                        if how:
                            return how
            for t in self.e.resolve_call(v, fn).targets:
                for r in self.e.fns[t].returns:
                    how = self.condition_value(r, self.e.fns[t], depth + 1)
                    if how:
                        return how
            return ""
        if isinstance(v, ast.Lambda):
            return self.condition_value(v.body, fn, depth + 1)
        if isinstance(v, (ast.Name, ast.Attribute)):
            return self.condition(v, fn, depth + 1)
        return ""

    def waits(self) -> list[Pattern]:
        out = []
        for fn in self.fns:
            par = _parents(fn.node)
            for c in _calls(fn.node):
                if not (isinstance(c.func, ast.Attribute) and c.func.attr == "wait"):
                    continue
                if any(isinstance(a, ast.While) for a in _ancestors(c, par, fn.node)):
                    continue
                how = self.condition(c.func.value, fn)
                if not how:
                    continue
                keys, _ = self.e.state_keys(c.func.value, fn)
                out.append(self.pat(
                    "wait-without-predicate-loop", fn, c.lineno, keys[0] if keys else "",
                    f"`{_text(c)}` waits on a condition variable ({how}) with no `while` loop re-checking a "
                    f"predicate around it, so a notify sent before the wait is lost and the waiter sleeps "
                    f"until its timeout (or forever), and a spurious wakeup returns with nothing changed."))
        return out

    # -- 2. late-binding closure in a loop ------------------------------------------------------
    def closures(self) -> list[Pattern]:
        out = []
        for fn in self.fns:
            par = _parents(fn.node)
            for d in _own(fn.node):
                if not isinstance(d, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                loops = [a for a in _ancestors(d, par, fn.node) if isinstance(a, _LOOPS)
                         and any(_inside(d, s) for s in a.body)]
                free = self.free_names(d)
                hit = next(((lp, sorted(free & self.loop_names(lp))) for lp in loops
                            if free & self.loop_names(lp)), None)
                if hit is None:
                    continue
                loop, captured = hit
                how = self.escapes_def(d, loop, par)
                if not how:
                    continue
                what = "a lambda" if isinstance(d, ast.Lambda) else f"the nested function {d.name}"
                is_for = isinstance(loop, (ast.For, ast.AsyncFor))
                head = f"for {_text(loop.target)} in {_text(loop.iter)}" if is_for else f"while {_text(loop.test)}"
                keys = self.e.state_keys(loop.iter, fn)[0] if is_for else []
                names = ", ".join(f"`{x}`" for x in captured)
                out.append(self.pat(
                    "late-binding-closure-in-loop", fn, d.lineno, keys[0] if keys else "",
                    f"{what} at line {d.lineno} inside the `{head}` loop reads {names}, which the loop "
                    f"rebinds, and {how}; it runs after the loop has moved on and sees the last value, so one "
                    f"item is handled several times and the others never."))
        return out

    @staticmethod
    def loop_names(loop) -> set[str]:
        out = set()
        if isinstance(loop, (ast.For, ast.AsyncFor)):
            out |= {n.id for n in ast.walk(loop.target) if isinstance(n, ast.Name)}
        for n in _own(loop.body):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                out.add(n.id)
        return out

    @staticmethod
    def free_names(d) -> set[str]:
        a = d.args
        params = {x.arg for x in a.posonlyargs + a.args + a.kwonlyargs}
        params |= {x.arg for x in (a.vararg, a.kwarg) if x is not None}
        body = [d.body] if isinstance(d, ast.Lambda) else d.body
        loads, stores = set(), set()
        for stmt in body:
            for n in ast.walk(stmt):
                if isinstance(n, ast.Name):
                    (loads if isinstance(n.ctx, ast.Load) else stores).add(n.id)
                elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                    ia = n.args
                    stores |= {x.arg for x in ia.posonlyargs + ia.args + ia.kwonlyargs}
        return loads - params - stores

    def escapes_def(self, d, loop, par) -> str:
        if isinstance(d, ast.Lambda):
            return self.escapes(d, par)
        for n in _own(loop.body):
            if isinstance(n, ast.Name) and n.id == d.name and isinstance(n.ctx, ast.Load):
                how = self.escapes(n, par)
                if how:
                    return how
        return ""

    def escapes(self, n, par) -> str:
        """How the value of expression ``n`` leaves the loop iteration, or ""."""
        p = par.get(id(n))
        if isinstance(p, ast.keyword):
            p = par.get(id(p))
        if isinstance(p, ast.Call):
            if p.func is n:
                return ""                           # called at once
            callee = _last_name(p.func)
            if callee in _EAGER:
                return ""
            return f"is passed to `{_text(p.func)}(...)`"
        if isinstance(p, (ast.Assign, ast.AnnAssign)) and p.value is n:
            targets = p.targets if isinstance(p, ast.Assign) else [p.target]
            for t in targets:
                if isinstance(t, (ast.Attribute, ast.Subscript)):
                    return f"is stored in `{_text(t)}`"
            return ""
        if isinstance(p, (ast.List, ast.Tuple, ast.Set, ast.Dict)):
            how = self.escapes(p, par)
            return f"{how} (inside a container)" if how else ""
        if isinstance(p, (ast.Yield, ast.YieldFrom)):
            return "is yielded"
        return ""

    # -- 3. create without cleanup --------------------------------------------------------------
    def subject(self, c: ast.Call, fn: _Fn, par) -> dict:
        recv = _text(c.func.value) if isinstance(c.func, ast.Attribute) else ""
        p = par.get(id(c))
        target = ""
        if isinstance(p, ast.Assign) and p.value is c and len(p.targets) == 1 \
                and isinstance(p.targets[0], (ast.Name, ast.Attribute)):
            target = _text(p.targets[0])
        return {"recv": recv, "target": target, "args": self.arg_refs(c, fn)}

    def arg_refs(self, c: ast.Call, fn: _Fn) -> set[str]:
        out = set()
        for a in list(c.args) + [k.value for k in c.keywords]:
            for n in ast.walk(a):
                if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == fn.self_name:
                    out.add("self." + n.attr)
                elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in fn.params \
                        and n.id != fn.self_name:
                    out.add(n.id)
        for a in list(c.args) + [k.value for k in c.keywords]:
            if isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value:
                out.add(repr(a.value))           # a whole literal argument, never a format template
        return out

    def releases(self, acq: ast.Call, subj: dict, region_fn: _Fn, rfn: _Fn) -> list[ast.Call]:
        """Calls in ``rfn`` that release what ``acq`` (in ``region_fn``) acquired."""
        names = PAIRS[_last_name(acq.func)]
        out = []
        same_fn = rfn is region_fn
        for r in _calls(rfn.node):
            if not isinstance(r.func, ast.Attribute) or r.func.attr not in names:
                if not (isinstance(r.func, ast.Name) and r.func.id in names and subj["args"]):
                    continue
            recv = _text(r.func.value) if isinstance(r.func, ast.Attribute) else ""
            refs = self.arg_refs(r, rfn)
            # parameters and locals only mean the same thing inside the same function
            if not same_fn:
                refs = {x for x in refs if x.startswith("self.") or x.startswith("'") or x.startswith('"')}
                mine = {x for x in subj["args"] if x.startswith("self.") or x.startswith("'") or x.startswith('"')}
            else:
                mine = subj["args"]
            if subj["target"] and recv == subj["target"] and (same_fn or subj["target"].startswith("self.")):
                out.append(r)
            elif subj["recv"] and recv == subj["recv"] and (not mine or not refs or (mine & refs)):
                out.append(r)
            elif mine & refs:
                out.append(r)
        return out

    def class_methods(self, fn: _Fn) -> list[_Fn]:
        owner = self.e._method_owner(fn)
        if owner is None or owner.cls is None:
            return []
        out = []
        for c in self.e.mro(owner.cls):
            for q in self.e.classes[c].methods.values():
                if q in self.e.fns:
                    out.append(self.e.fns[q])
            for q in self.e.classes[c].setters.values():
                if q in self.e.fns:
                    out.append(self.e.fns[q])
        return out

    def cleanup(self) -> list[Pattern]:
        out = []
        for fn in self.fns:
            par = _parents(fn.node)
            withs = [i.context_expr for n in _own(fn.node) if isinstance(n, (ast.With, ast.AsyncWith))
                     for i in n.items]
            for acq in _calls(fn.node):
                name = _last_name(acq.func)
                if name not in PAIRS or not isinstance(acq.func, (ast.Attribute, ast.Name)):
                    continue
                if any(_inside(acq, w) for w in withs) or isinstance(par.get(id(acq)), ast.Return):
                    continue
                if self.scope_managed(acq, fn, par):
                    continue
                subj = self.subject(acq, fn, par)
                if not (subj["recv"] or subj["target"] or subj["args"]):
                    continue
                local = [r for r in self.releases(acq, subj, fn, fn) if r is not acq]
                elsewhere = []
                for m in self.class_methods(fn):
                    if m is not fn:
                        elsewhere += [(m, r) for r in self.releases(acq, subj, fn, m)]
                if not local and not elsewhere:
                    continue
                state = self.subject_state(acq, fn, subj)
                pair = (f"the paired `{_text(local[0].func)}` at line {local[0].lineno}" if local else
                        f"the paired `{_text(elsewhere[0][1].func)}` in {elsewhere[0][0].base} "
                        f"(line {elsewhere[0][1].lineno})")
                out += self.handler_exits(fn, acq, subj, local, par, pair, state)
                if local:
                    out += self.early_exits(fn, acq, subj, local, par, pair, state)
        return out

    def scope_managed(self, acq: ast.Call, fn: _Fn, par) -> bool:
        """The acquisition is made on an object a ``with`` statement made and owns **and that object's own end
        releases it**, so the scope releases it on every exit path: ``with DefaultSelector() as sel:`` then
        ``sel.register(...)`` -- closing a selector unregisters every file object, so the early ``return`` out of
        the body leaks nothing and the pairing ``sel.unregister`` is the fd-change path, not the cleanup. A
        scope-managed release is a release, and a deferred close is a close at return.

        The object must free what is registered on it when it ends (``_scope_frees``): a selector or poller, or a
        project class whose ``__exit__``/``close`` calls the acquisition's own release on itself **on every path
        through it**. A scope that frees on one exit path only -- a release under an ``if`` in ``__exit__``, or
        after an early ``return``/``raise`` there -- is not that release: the path it walks past leaves the
        acquisition behind, so the skipped release in the body is still reported. A scope that merely ends
        something else -- ``with requests.Session() as s: s.put(url) ... s.delete(url)``, where closing the
        session does not undo the PUT -- is not that release either, and the early exit is still reported.
        Only an item whose context expression *constructs* the object counts (``with make() as x``, never
        ``with x:``): the ``with`` then owns the lifetime of the thing the acquisition was made on.

        The receiver is read as a **binding**, not as text: the name the ``with`` bound denotes its object until
        something stores something else in it (``sel = other`` inside the body), and a name assigned from it
        denotes the same object (``sc = sel``). Rebinding the name first makes the acquisition one the scope does
        not own -- reported -- and an alias of the bound name is still the scope's object -- not reported
        (``_scope_names``)."""
        recv = _text(acq.func.value) if isinstance(acq.func, ast.Attribute) else ""
        if not recv:
            return False
        for a in _ancestors(acq, par, fn.node):
            if not isinstance(a, (ast.With, ast.AsyncWith)) or not any(_inside(acq, s) for s in a.body):
                continue
            for item in a.items:
                if isinstance(item.context_expr, ast.Call) and item.optional_vars is not None \
                        and recv in self._scope_names(item, a, acq, fn, par) \
                        and self._scope_frees(_last_name(acq.func), item.context_expr, fn):
                    return True
        return False

    def _scope_names(self, item, w: ast.With, acq: ast.Call, fn: _Fn, par) -> set[str]:
        """The names that denote the object ``item``'s ``with`` made, at the point of ``acq``: the name the
        ``with`` bound, plus any name assigned from one of them since, less any name assigned anything else.
        The stores are read in the order they run -- the statements ahead of ``acq`` on its path, and the whole
        body of a loop enclosing it, whose later statements run before the next turn round the loop reaches it."""
        target = item.optional_vars
        if not isinstance(target, ast.Name):
            return {_text(target)} if target is not None else set()
        names = {target.id}
        for s in _before(acq, w, fn, par):
            for name, value in _bindings(s):
                if isinstance(value, ast.Name) and value.id in names:
                    names.add(name)
                else:
                    names.discard(name)
        return names

    def _scope_frees(self, name: str, call: ast.Call, fn: _Fn) -> bool:
        """The object the scope made frees the acquisition when the scope ends: a stdlib selector or poller, whose
        ``close()`` drops every registration (``selectors.BaseSelector.close``: "close the selector ... make sure
        that any underlying resource is freed"), or a project class whose ``__exit__`` -- the one method a ``with``
        runs -- reaches the acquisition's own release (``PAIRS[name]``) on itself, directly or through a method of
        itself. A ``close`` the ``__exit__`` never calls, and a release only in ``__del__``, do not count: the
        ``with`` runs neither."""
        names = PAIRS[name]
        if self.e.ext_name(call.func, fn) in _SCOPE_REGISTRY:
            return True
        for t in sorted(self.e.types(call, fn)):
            if t not in self.e.classes:
                continue
            q = self.e.lookup(t, "__exit__")
            g = self.e.fns.get(q) if q else None
            if g is not None and self._release_on_self(g, names, frozenset({g.q})):
                return True
        return False

    def _release_on_self(self, g: _Fn, names: set, seen: frozenset) -> bool:
        """``g`` calls one of ``names`` on itself **on every path through it**, or calls a method of itself that
        does (one hop per class, the set of callees followed bounding the recursion). A call the body can walk
        past -- inside an ``if`` whose other branch does not make it, in a ``try``/``else`` or a handler -- is not
        a release ``g`` performs: a scope that frees on one exit path only is a partially-releasing scope, and is
        not a release-by-scope (``_always_runs``). A release inside a loop counts when nothing in the loop's body
        ahead of it can jump past it: ``for fd in tags: unregister(fd)`` frees whatever there is whenever the loop
        runs at all. A ``break``/``continue`` written before the release in that body is that jump, and the turn
        that takes it frees nothing, so a release loop with such a jump in it is a partially-releasing scope too."""
        return self._release_in(g.node, g, _parents(g.node), names, seen)

    def _release_in(self, stmts, g: _Fn, par, names: set, seen: frozenset, ignore=None) -> bool:
        """Some call in a statement list of ``g`` is one of ``names`` on ``g``'s own self -- directly, or through a
        method of self that reaches one -- and every path through ``g`` makes it. ``ignore`` is the ``if`` that
        asked about this list as its other branch: it is no obstacle to a call in it, and asking again would make
        a release in both branches a question each branch asks of the other, forever."""
        return any(self._releases_here(c, g, names, seen)
                   and self._always_runs(c, g, par,
                                         lambda a, sib: self._release_in(sib, g, par, names, seen, a),
                                         ignore)
                   for c in _calls(stmts))

    def _releases_here(self, c: ast.Call, g: _Fn, names: set, seen: frozenset) -> bool:
        """``c`` is a call on ``g``'s own self of one of ``names``, or of a method of self that reaches one."""
        if not isinstance(c.func, ast.Attribute):
            return False
        recv = c.func.value
        if not (isinstance(recv, ast.Name) and recv.id == g.self_name):
            return False
        if c.func.attr in names:
            return True
        for t in self.e.resolve_call(c, g).targets:
            h = self.e.fns.get(t)
            if h is None or h.self_name is None or h.q in seen:
                continue
            if self._release_on_self(h, names, seen | {h.q}):
                return True
        return False

    @staticmethod
    def _always_runs(node, fn: _Fn, par, sibling_does=None, ignore=None) -> bool:
        """``node`` is reached on every path through ``fn``: not inside a branch, handler or ``try``/``else`` that
        can walk past it, and with no ``return`` or ``raise`` ahead of it in a statement list on its path.
        ``sibling_does(if node, its other branch)`` says that other branch does the same thing, in which case the
        ``if`` skips nothing; ``ignore`` is an enclosing node that was already answered and is not asked again. A
        loop enclosing it is not a skip: whatever the loop releases, it releases whenever the loop runs at all,
        and the path that runs it zero times releases nothing there -- but a ``break``/``continue`` ahead of it in
        that loop's body leaves the turn it is on before the release (``loop_jumps``)."""
        for a in _ancestors(node, par, fn.node):
            if isinstance(a, (ast.For, ast.AsyncFor, ast.While)) or a is ignore:
                continue
            if isinstance(a, ast.If):
                sib = a.orelse if any(_inside(node, s) for s in a.body) else a.body
                if sibling_does is None or not sibling_does(a, sib):
                    return False
                continue
            if isinstance(a, ast.Try):
                if any(_inside(node, s) for s in a.orelse):
                    return False                       # a try/else: a success-path-only call
                continue                               # the try body and the finally both run
            if isinstance(a, (ast.ExceptHandler, ast.Match, ast.match_case)):
                return False
        return not _Detectors._exit_before(node, fn, par, loop_jumps=True)

    def subject_state(self, acq, fn, subj) -> str:
        for a in list(acq.args) + [k.value for k in acq.keywords]:
            for n in ast.walk(a):
                if isinstance(n, ast.Attribute):
                    keys, _ = self.e.state_keys(n, fn)
                    if keys:
                        return keys[0]
        if isinstance(acq.func, ast.Attribute):
            keys, _ = self.e.state_keys(acq.func.value, fn)
            if keys:
                return keys[0]
        return ""

    def covered_by_finally(self, n, fn, acq, subj, par) -> bool:
        for a in _ancestors(n, par, fn.node):
            if isinstance(a, ast.Try) and a.finalbody and not any(_inside(n, s) for s in a.finalbody):
                fin = [c for c in _calls(a.finalbody) if c in self.releases(acq, subj, fn, fn)]
                if fin:
                    return True
        return False

    def handler_exits(self, fn, acq, subj, local, par, pair, state) -> list[Pattern]:
        out = []
        rel_ids = {id(r) for r in local}
        for t in (a for a in _ancestors(acq, par, fn.node) if isinstance(a, ast.Try)):
            if not any(_inside(acq, s) for s in t.body):
                continue                             # the acquisition is in a handler/else/finally of t
            later = [c for c in _calls(t.body) if _pos(c) > _end(acq) and id(c) not in rel_ids]
            if not later:
                continue                             # only the acquisition can raise: nothing was acquired
            if any(id(c) in rel_ids for c in _calls(t.finalbody)) or self.covered_by_finally(t, fn, acq, subj, par):
                continue
            for h in t.handlers:
                if any(id(c) in rel_ids for c in _calls(h.body)):
                    continue
                if len(h.body) == 1 and isinstance(h.body[0], ast.Raise) and h.body[0].exc is None:
                    continue                         # re-raise only: the exception is the caller's
                exits = [n for n in _own(h.body) if isinstance(n, (ast.Return, ast.Continue, ast.Break, ast.Raise))]
                if exits:
                    ex = min(exits, key=_pos)
                    how = {ast.Return: "returns", ast.Continue: "continues the loop", ast.Break: "breaks the loop",
                           ast.Raise: "raises"}[type(ex)]
                    line = ex.lineno
                else:
                    if any(_pos(r) > _end(t) for r in local):
                        continue                     # swallowed, but the release still runs later
                    how, line = "swallows the exception and carries on", h.lineno
                caught = _text(h.type) if h.type is not None else "everything"
                out.append(self.pat(
                    "create-without-cleanup", fn, line, state,
                    f"`{_text(acq)}` at line {acq.lineno} acquires a resource inside a `try` whose later calls "
                    f"can raise, and the handler for {caught} at line {h.lineno} {how} without {pair}, so the "
                    f"resource stays behind when a later step fails."))
        return out

    def early_exits(self, fn, acq, subj, local, par, pair, state) -> list[Pattern]:
        out = []
        rel_ids = {id(r) for r in local}
        last_release = max(_pos(r) for r in local)
        # a release in an exception handler runs only when something raised: a return, continue or break
        # before it does not skip it (``return f`` before ``except: f.close()`` hands the resource on)
        normal = [_pos(r) for r in local if not any(isinstance(a, ast.ExceptHandler)
                                                     for a in _ancestors(r, par, fn.node))]
        last_normal = max(normal) if normal else None
        tries = [a for a in _ancestors(acq, par, fn.node) if isinstance(a, ast.Try)
                 and any(_inside(acq, s) for s in a.body)]
        p = par.get(id(acq))
        result = p.targets[0].id if isinstance(p, ast.Assign) and isinstance(p.targets[0], ast.Name) else None
        for ex in _own(fn.node):
            if not isinstance(ex, (ast.Return, ast.Raise, ast.Continue, ast.Break)):
                continue
            if not (_pos(ex) > _end(acq) and _pos(ex) < last_release):
                continue
            if not isinstance(ex, ast.Raise) and (last_normal is None or _pos(ex) >= last_normal):
                continue
            anc = list(_ancestors(ex, par, fn.node))
            if any(isinstance(a, ast.ExceptHandler) and any(a in t.handlers for t in tries) for a in anc):
                continue                             # rule A's ground
            if isinstance(ex, ast.Raise) and ex.exc is None:
                continue
            if isinstance(ex, (ast.Continue, ast.Break)):
                loop = next((a for a in anc if isinstance(a, _LOOPS)), None)
                if loop is None or not _inside(acq, loop) or not all(_inside(r, loop) for r in local):
                    continue
            tested = [a for a in anc if isinstance(a, (ast.If, ast.While)) and (
                _inside(acq, a.test) or (result and any(isinstance(n, ast.Name) and n.id == result
                                                        for n in ast.walk(a.test))))]
            if tested:
                continue
            if self.covered_by_finally(ex, fn, acq, subj, par):
                continue
            if self.released_before(ex, acq, rel_ids, par, fn):
                continue
            missed = ""
            if isinstance(ex, ast.Raise):
                covered, missed = self.handler_cover(ex, fn, rel_ids, par)
                if covered:
                    continue                         # a handler covering the raise catches it and releases
            word = {ast.Return: "return", ast.Raise: "raise", ast.Continue: "continue", ast.Break: "break"}[type(ex)]
            out.append(self.pat(
                "create-without-cleanup", fn, ex.lineno, state,
                f"`{_text(acq)}` at line {acq.lineno} acquires a resource that this function releases later "
                f"({pair}), but the `{word}` at line {ex.lineno} leaves before that release, so on "
                f"this path the resource is never released." + missed))
        return out

    # exceptions a handler naming ``Exception`` does not catch
    _NOT_EXCEPTION = {"BaseException", "SystemExit", "KeyboardInterrupt", "GeneratorExit"}

    def raised_names(self, ex: ast.Raise, fn: _Fn) -> tuple[str, set[str]] | None:
        """(the raised class's name, the names of it and every base class it is known to have), or None when
        the raised value's class cannot be read (``raise exc``)."""
        e = ex.exc.func if isinstance(ex.exc, ast.Call) else ex.exc
        if not isinstance(e, (ast.Name, ast.Attribute)):
            return None
        try:
            r = self.e.expr_ref(e, fn)
        except Exception:  # noqa: BLE001 - an expression the resolver does not handle
            r = None
        last = _last_name(e)
        if r is None and isinstance(e, ast.Name) and self.e.binder(fn, e.id) is not None:
            return None                              # a local value: its class is not known
        names = {last}

        def builtin_mro(name: str) -> set[str]:
            short = name.rsplit(".", 1)[-1]
            return _builtin_exceptions().get(short, {short})
        if r is not None and r[0] == "class":
            for c in self.e.mro(r[1]):
                names.add(c.rsplit(".", 1)[-1])
                for b in self.e.classes[c].ext_bases:
                    names |= builtin_mro(b)
        elif r is not None and r[0] in ("builtin", "ext"):
            names |= builtin_mro(r[1])
        else:
            names |= builtin_mro(last)
        return last, names

    @staticmethod
    def caught_names(h: ast.ExceptHandler) -> set[str] | None:
        """The class names a handler catches (last name of each), or None for a bare ``except:``."""
        if h.type is None:
            return None
        elts = h.type.elts if isinstance(h.type, ast.Tuple) else [h.type]
        names = {_last_name(x) for x in elts}
        return names | {"OSError" for n in names if n in ("IOError", "EnvironmentError")}   # aliases of OSError

    def handler_cover(self, ex: ast.Raise, fn: _Fn, rel_ids: set[int], par) -> tuple[bool, str]:
        """Is the raise ``ex`` caught, inside this function, by a handler that releases the resource? The
        enclosing ``try`` statements whose body holds the raise are searched inside out, and each one's handlers
        in order, as Python does: the first handler that catches the raised class ends the search (covered if it
        releases). A releasing handler that does not catch it is named in the second value, for the evidence:
        only the exception types it does not catch escape without the release."""
        raised = self.raised_names(ex, fn)
        missed: list[str] = []
        for t in (a for a in _ancestors(ex, par, fn.node) if isinstance(a, ast.Try)):
            if not any(_inside(ex, s) for s in t.body):
                continue                             # the raise is in a handler, else or finally of t
            for h in t.handlers:
                caught = self.caught_names(h)
                if caught is None or "BaseException" in caught:
                    hit = True
                elif raised is None:
                    hit = False
                else:
                    hit = bool(caught & raised[1]) or ("Exception" in caught and not raised[1] & self._NOT_EXCEPTION)
                releases = any(id(c) in rel_ids for c in _calls(h.body))
                if hit:
                    return releases, ""
                if releases:
                    missed.append(f"the handler at line {h.lineno} releases it, but catches only "
                                  f"{', '.join(f'`{c}`' for c in sorted(caught or ()))}")
        if not missed:
            return False, ""
        what = f"`{raised[0]}`" if raised else "the raised value (whose class is not known statically)"
        return False, (f" A `try` covers the raise: {'; '.join(missed)}; {what} is not among them, so it "
                       f"escapes without the release.")

    def released_before(self, ex, acq, rel_ids, par, fn) -> bool:
        """A release precedes ``ex`` (after the acquisition) in one of the statement lists on its path."""
        node = ex
        for a in list(_ancestors(ex, par, fn.node)) + [fn.node]:
            for field in ("body", "orelse", "finalbody"):
                block = getattr(a, field, None)
                if isinstance(block, list) and node in block:
                    for s in block[:block.index(node)]:
                        if any(id(c) in rel_ids and _pos(c) > _end(acq) for c in _calls([s])):
                            return True
            node = a
        return False

    # -- missing-check shapes: conditional __init__ stores, save/restore without cleanup --
    def attr_inits(self) -> list[Pattern]:
        """An attribute stored in ``__init__`` only under a condition, read bare in another method."""
        out: list[Pattern] = []
        for fn in self.fns:
            if fn.kind != "method" or fn.node.name != "__init__" or fn.self_name is None:
                continue
            owner = self.e._method_owner(fn)
            if owner is None or owner.cls is None:
                continue
            par = _parents(fn.node)
            for attr, nodes in self._self_stores(fn).items():
                if not all(self._conditional_store(n, attr, fn, par) for n in nodes):
                    continue                           # some store always runs
                if self._stored_elsewhere_in_type(owner.cls, attr, fn):
                    continue                           # the type stores it on a path that always runs
                lines = ", ".join(str(n.lineno) for n in sorted(nodes, key=_pos))
                out += self.attr_readers(fn, attr, lines)
        return out

    @staticmethod
    def _self_stores(fn: _Fn) -> dict[str, list]:
        """The names ``fn`` stores on its own ``self``, with the target node of every such store."""
        out: dict[str, list] = {}
        for target, _value, _ann in fn.attr_assigns:
            if (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
                    and target.value.id == fn.self_name):
                out.setdefault(target.attr, []).append(target)
        return out

    def _stored_elsewhere_in_type(self, cls: str, attr: str, init: _Fn) -> bool:
        """The type defines ``attr`` on a path that always runs, so a read of it cannot raise
        ``AttributeError``: a class attribute with a value (``_re_format = None`` in the class body, found on the
        instance whenever the instance dict has none -- a bare annotation defines nothing and does not count) or
        an unconditional store in another ``__init__`` **that building this type runs** (a base class that stores
        the default and a subclass that overrides it under a condition). One such store refutes the finding; a
        *conditional* store in another ``__init__`` does not, because both may skip.

        An ``__init__`` the constructed path does not run refutes nothing (``_init_chain``): a subclass that
        defines its own ``__init__`` and never calls ``super().__init__()`` skips the base's store entirely, and
        one that calls it only on a branch runs it on that branch -- either way the attribute is left unset on
        the instances the reader is called on, which is the finding, not a refutation."""
        if cls not in self.e.classes:
            return False
        for c in self.e.mro(cls):
            k = self.e.classes[c]
            if any(name == attr and value is not None for name, value, _ann in k.class_values):
                return True
        for g in self._init_chain(cls):
            if g is init or g.self_name is None:
                continue
            gpar = _parents(g.node)
            nodes = self._self_stores(g).get(attr, [])
            if nodes and not all(self._conditional_store(n, attr, g, gpar) for n in nodes):
                return True
        return False

    def _init_chain(self, cls: str) -> list[_Fn]:
        """The ``__init__`` methods an instance of ``cls`` runs, in the order they run: the first one in the MRO,
        then each base ``__init__`` that one calls through ``super().__init__(...)`` (or ``Base.__init__(self,
        ...)``) **on every path through it**. A ``super().__init__()`` under an ``if`` is a base that runs on one
        path only, so the store after it is no guarantee for the others, and the chain stops there
        (``_prefix_calls``). A conditional that cannot leave early does not hide a ``super().__init__()`` after
        it: its own calls are not collected, but the straight-line statements after it still run."""
        out: list[_Fn] = []
        for c in self.e.mro(cls):
            q = self.e.classes[c].methods.get("__init__")
            g = self.e.fns.get(q) if q else None
            if g is not None and g.self_name is not None:
                out.append(g)
                break
        while out:
            nxt = self._super_init(out[-1])
            if nxt is None or nxt.q in {g.q for g in out}:
                break
            out.append(nxt)
        return out

    def _super_init(self, g: _Fn) -> _Fn | None:
        """The ``__init__`` that ``g`` calls in its straight-line prefix -- ``super().__init__(...)`` or
        ``Base.__init__(self, ...)`` -- which is the next turn of the chain."""
        for c in self._prefix_calls(g.node.body, construct=True):
            if not (isinstance(c.func, ast.Attribute) and c.func.attr == "__init__"):
                continue
            for t in self.e.resolve_call(c, g).targets:
                h = self.e.fns.get(t)
                if h is not None and h.node.name == "__init__" and h.self_name is not None:
                    return h
        return None

    def _conditional_store(self, target, attr: str, fn: _Fn, par, seen: frozenset = frozenset()) -> bool:
        """The store runs only on some paths: under an ``if``/``for``/``while``/``match``, in an ``except``
        handler or a ``try``/``else`` -- unless both ``if`` branches store the attribute, in which case the
        check climbs past that ``if``. A store in a ``try`` body counts as unconditional. ``seen`` is carried
        through ``_branch_stores`` to bound the mutual recursion there."""
        for a in _ancestors(target, par, fn.node):
            if isinstance(a, _LOOPS) and self._loop_settles(a, attr, fn, par):
                continue                               # every exit of the loop stores (for/while...else)
            if isinstance(a, (ast.For, ast.AsyncFor, ast.While, ast.Match, ast.ExceptHandler)):
                return True
            if isinstance(a, ast.Try):
                if any(_inside(target, s) for s in a.orelse):
                    return True                        # a try/else: a success-path-only store
                continue
            if isinstance(a, ast.If):
                sib = a.orelse if any(_inside(target, s) for s in a.body) else a.body
                if not self._branch_stores(sib, fn, attr, seen):
                    return True
        return self._exit_before(target, fn, par)

    @staticmethod
    def _exit_before(target, fn: _Fn, par, loop_jumps: bool = False) -> bool:
        """A ``return`` earlier in a statement list on the path to the store, or a ``raise`` when the object still
        exists afterwards: the store does not run on every path, so it settles nothing (``if mode == "fast":
        return`` and then the store leaves the attribute unset on the fast path).

        A ``raise`` in ``__init__`` is not that: the constructor fails and no instance reaches the caller, so a
        read of the attribute cannot happen on the raising path -- a validation ``raise`` followed by the store
        leaves the attribute set on every object that exists. Two shapes that the object does escape are not
        told apart: a ``raise`` caught inside the same ``__init__``, and an explicit ``__init__`` call on a live
        object. Both leave the store missed, and the read raising.

        ``loop_jumps`` also counts a ``break``/``continue`` ahead of the target: inside a loop that is the turn
        leaving before the target runs (``for fd in tags:`` / ``if exc[0] is not None: continue`` /
        ``unregister(fd)``), so a release loop that can jump past its release does not release on every path. A
        ``continue``/``break`` cannot be written outside a loop, so the reading is the same wherever it is asked.
        It counts only when the loop it leaves is one that also encloses the target: a jump that leaves a nested
        inner loop ahead of the target never reaches past the target, which the enclosing turn still runs
        (``for fd in tags:`` / ``for step in steps: continue`` / ``unregister(fd)`` releases every turn)."""
        exits = (ast.Return,) if fn.node.name == "__init__" else (ast.Return, ast.Raise)
        if loop_jumps:
            exits += (ast.Continue, ast.Break)
        node = target
        for a in list(_ancestors(target, par, fn.node)) + [fn.node]:
            for field in ("body", "orelse", "finalbody", "handlers"):
                block = getattr(a, field, None)
                if isinstance(block, list) and node in block:
                    for s in block[:block.index(node)]:
                        for n in _own([s]):
                            if isinstance(n, exits) and (not isinstance(n, (ast.Continue, ast.Break))
                                                         or _leaves_loop_around(n, target, par, fn.node)):
                                return True
            node = a
        return False

    def _branch_stores(self, stmts, fn: _Fn, attr: str, seen: frozenset = frozenset()) -> bool:
        """The branch stores ``self.<attr>``, directly or through a call it makes: a store is a store wherever
        it is written. ``else: self.clear()`` stores the attribute when ``clear`` does, and the sibling branch
        that calls it leaves the attribute set, so the conditional store in the other branch does not make the
        read a crash."""
        if any(self._stores_attr_node(n, fn.self_name, attr) for s in stmts for n in ast.walk(s)):
            return True
        return any(self._helper_stores(c, fn, attr, seen) for c in self._prefix_calls(stmts))

    def _helper_stores(self, c: ast.Call, fn: _Fn, attr: str, seen: frozenset = frozenset()) -> bool:
        """A call to project code that stores ``self.<attr>`` unconditionally, two calls deep (a helper that
        calls the helper that stores). Only a call on the same object counts (``self.clear()``,
        ``super().clear()``): a method that stores its *own* ``self.<attr>`` says nothing about this one
        (``else: peer.reset()``). ``seen`` bounds the mutual recursion -- ``_helper_stores`` ->
        ``_conditional_store`` -> ``_branch_stores`` -> ``_helper_stores`` -- so a method that calls itself in
        a branch cannot run it forever."""
        if not (isinstance(c.func, ast.Attribute) and (
                (isinstance(c.func.value, ast.Name) and c.func.value.id == fn.self_name)
                or (isinstance(c.func.value, ast.Call) and _last_name(c.func.value.func) == "super"))):
            return False
        for t in self.e.resolve_call(c, fn).targets:
            g = self.e.fns.get(t)
            if g is None or g.self_name is None or g.q in seen:
                continue
            deeper = seen | {g.q}
            gpar = _parents(g.node)
            nodes = self._self_stores(g).get(attr, [])
            if nodes and not all(self._conditional_store(n, attr, g, gpar, deeper) for n in nodes):
                return True
            if any(self._helper_stores(x, g, attr, deeper) for x in self._prefix_calls(g.node.body)):
                return True
        return False

    @staticmethod
    def _prefix_calls(stmts, construct: bool = False) -> list[ast.Call]:
        """Calls in the straight-line prefix of ``stmts``: the statements that run on every path reaching the
        end of the list, up to an exit (``return``/``raise``) or a branch that can leave early. A branch whose
        bodies contain no exit does not hide the straight-line calls after it (``if guard: ...`` before
        ``super().__init__()``), but its own calls are not collected because they may not run. ``construct`` is
        for an ``__init__`` chain: a ``raise`` on one path leaves no instance to read the attribute, so only a
        ``return`` (which leaves a live instance) or a branch that always exits stops the scan."""
        out = []
        for s in stmts:
            if isinstance(s, (ast.Return, ast.Raise)):
                break
            if isinstance(s, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.Match)):
                if _Detectors._prefix_barrier(s, construct):
                    break
                continue
            out += _calls([s])
        return out

    @staticmethod
    def _prefix_barrier(s, construct: bool) -> bool:
        """``s`` can leave the function before the statements after it: it contains a ``return`` (a live
        instance for ``__init__``), or a ``raise`` when ``construct`` is False (a helper may not finish its
        store), or it exits on every path so nothing after it is reachable."""
        exits = ast.Return if construct else (ast.Return, ast.Raise)
        return any(isinstance(n, exits) for n in _own([s])) or _always_exits(s)

    @staticmethod
    def _stores_attr_node(n, self_name: str, attr: str) -> bool:
        """``n`` is an ``Attribute`` node that stores ``self.<attr>``. One home for "this is a store of it":
        a branch, a loop's ``else`` and a statement's targets all ask the same question of a node."""
        return (isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == self_name
                and n.attr == attr and isinstance(n.ctx, ast.Store))

    @staticmethod
    def _stores_attr(s, self_name: str, attr: str) -> bool:
        """``s`` is an assignment statement whose targets include ``self.<attr>``."""
        if isinstance(s, ast.Assign):
            targets = s.targets
        elif isinstance(s, (ast.AnnAssign, ast.AugAssign)):
            targets = [s.target]
        else:
            return False
        return any(_Detectors._stores_attr_node(n, self_name, attr) for t in targets for n in ast.walk(t))

    def _loop_settles(self, loop, attr: str, fn: _Fn, par) -> bool:
        """A loop with an ``else`` that stores ``self.<attr>``, every ``break`` of which follows a store of it
        in a block enclosing the ``break`` within the loop. The loop then leaves the attribute set on every exit
        (returns and raises are not considered, as elsewhere in this pattern)."""
        if not loop.orelse or not any(self._stores_attr_node(n, fn.self_name, attr)
                                      for s in loop.orelse for n in ast.walk(s)):
            return False
        breaks, todo = [], list(loop.body)
        while todo:                                    # the loop's own breaks: nested loop bodies and defs skipped
            n = todo.pop()
            if isinstance(n, ast.Break):
                breaks.append(n)
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                continue
            elif isinstance(n, _LOOPS):
                todo.extend(n.orelse)                  # a nested loop's else-break leaves the outer loop
            else:
                todo.extend(ast.iter_child_nodes(n))
        for b in breaks:
            node, covered = b, False
            for a in list(_ancestors(b, par, fn.node)):
                for field in ("body", "orelse", "finalbody", "handlers"):
                    block = getattr(a, field, None)
                    if isinstance(block, list) and node in block and any(
                            self._stores_attr(s, fn.self_name, attr) for s in block[:block.index(node)]):
                        covered = True
                if covered or a is loop:
                    break
                node = a
            if not covered:
                return False
        return True

    def attr_readers(self, init: _Fn, attr: str, lines: str) -> list[Pattern]:
        """One finding per hierarchy method that reads the conditionally-stored attribute bare."""
        out: list[Pattern] = []
        for m in self.class_methods(init):
            if m is init or m.self_name is None:
                continue
            mpar = _parents(m.node)
            for n in ast.walk(m.node):
                if not (isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
                        and n.value.id == m.self_name and n.attr == attr
                        and isinstance(n.ctx, ast.Load)):
                    continue
                if self._protected_read(n, m, mpar):
                    continue
                keys, _why = self.e.state_keys(n, m)
                out.append(self.pat(
                    "conditional-store-unconditional-read", m, n.lineno, keys[0] if keys else "",
                    f"`self.{attr}` is stored in `__init__` only under a condition (line {lines}), but "
                    f"`{m.base}` reads it at line {n.lineno} with no guard, so the read raises "
                    f"`AttributeError` when the condition never held."))
                break                                  # one finding per reading method
        return out

    def _protected_read(self, n, m: _Fn, mpar) -> bool:
        """The read sits in a ``try`` body whose handlers catch it: ``AttributeError``, ``Exception`` or bare.
        (A read inside the handler itself is not protected: a handler does not catch its own body's errors.)"""
        for a in _ancestors(n, mpar, m.node):
            if isinstance(a, ast.Try) and any(_inside(n, s) for s in a.body):
                for h in a.handlers:
                    caught = self.caught_names(h)
                    if caught is None or bool(caught & {"BaseException", "Exception", "AttributeError"}):
                        return True
        return False

    def save_restore(self) -> list[Pattern]:
        """A ``v = O.m(new)`` ... ``O.m(v)`` save whose restore an error path skips."""
        out: list[Pattern] = []
        for fn in self.fns:
            par = _parents(fn.node)
            for save, v, restores in self.save_restore_pairs(fn):
                state = self.subject_state(save, fn, None)
                first = min(restores, key=_pos)
                pair = f"the restoring `{_text(first.func)}` at line {first.lineno}"
                out += self.restore_handler_exits(fn, save, restores, par, pair, state)
                out += self.restore_early_exits(fn, save, v, restores, par, pair, state)
        return out

    def save_restore_pairs(self, fn: _Fn) -> list[tuple]:
        """(save call, saved name, restore calls) for each ``v = O.m(new)`` ... ``O.m(v)`` idiom: the
        saved name is not a parameter, the save does not read it, and a later call on the same receiver
        and method passes it back."""
        par = _parents(fn.node)
        calls = _calls(fn.node)
        out: list[tuple] = []
        for save in calls:
            if not isinstance(save.func, ast.Attribute):
                continue
            p = par.get(id(save))
            if not (isinstance(p, ast.Assign) and p.value is save and len(p.targets) == 1
                    and isinstance(p.targets[0], ast.Name)):
                continue
            v = p.targets[0].id
            if v in fn.params:
                continue                               # a pass-through, not a save
            if any(isinstance(a, ast.Name) and a.id == v
                   for x in list(save.args) + [k.value for k in save.keywords] for a in ast.walk(x)):
                continue                               # the call reads v: not a save of a new value
            recv, meth = _text(save.func.value), save.func.attr
            restores = [c for c in calls if c is not save and _pos(c) > _end(save)
                        and isinstance(c.func, ast.Attribute) and c.func.attr == meth
                        and _text(c.func.value) == recv
                        and any(isinstance(a, ast.Name) and a.id == v
                                for x in list(c.args) + [k.value for k in c.keywords]
                                for a in ast.walk(x))]
            if restores:
                out.append((save, v, restores))
        return out

    def restore_handler_exits(self, fn, save, restores, par, pair, state) -> list[Pattern]:
        """Handlers between the save and its restore that exit or swallow without restoring."""
        out: list[Pattern] = []
        rel_ids = {id(r) for r in restores}
        for t in (a for a in _own(fn.node) if isinstance(a, ast.Try)):
            save_before = _pos(t) > _end(save)
            save_in_body = any(_inside(save, s) for s in t.body)
            if not (save_before or save_in_body):
                continue
            if save_in_body:
                if not [c for c in _calls(t.body) if _pos(c) > _end(save) and id(c) not in rel_ids]:
                    continue                           # nothing after the save can raise
            elif not _calls(t.body):
                continue                               # nothing in the try can raise
            if any(id(c) in rel_ids for c in _calls(t.finalbody)):
                continue                               # a finally restores: every path is covered
            for h in t.handlers:
                if any(id(c) in rel_ids for c in _calls(h.body)):
                    continue                           # this handler restores
                if len(h.body) == 1 and isinstance(h.body[0], ast.Raise) and h.body[0].exc is None:
                    continue                           # re-raise only: the exception is the caller's
                exits = [n for n in _own(h.body)
                         if isinstance(n, (ast.Return, ast.Continue, ast.Break, ast.Raise))]
                if exits:
                    ex = min(exits, key=_pos)
                    how = {ast.Return: "returns", ast.Continue: "continues the loop",
                           ast.Break: "breaks the loop", ast.Raise: "raises"}[type(ex)]
                    line = ex.lineno
                else:
                    if any(_pos(r) > _end(t) for r in restores):
                        continue                     # swallowed, but the restore still runs later
                    how, line = "swallows the exception and carries on", h.lineno
                caught = _text(h.type) if h.type is not None else "everything"
                out.append(self.pat(
                    "restore-skipped-on-error", fn, line, state,
                    f"`{_text(save)}` at line {save.lineno} saves state that {pair}, but the handler for "
                    f"{caught} at line {h.lineno} {how} without restoring, so on this path the saved "
                    f"state is never put back."))
        return out

    def restore_early_exits(self, fn, save, v, restores, par, pair, state) -> list[Pattern]:
        """A ``return``/``raise`` -- or a loop exit of a loop holding both -- between the save and its
        first restore, with no restore before it on its path and no covering handler."""
        out: list[Pattern] = []
        rel_ids = {id(r) for r in restores}
        first = min(_pos(r) for r in restores)
        for ex in (s for s in _own(fn.node)
                   if isinstance(s, (ast.Return, ast.Raise, ast.Continue, ast.Break))):
            if not (_end(save) < _pos(ex) < first):
                continue
            if isinstance(ex, ast.Raise) and ex.exc is None:
                continue
            if isinstance(ex, (ast.Continue, ast.Break)):
                loops = [a for a in _ancestors(ex, par, fn.node) if isinstance(a, _LOOPS)]
                if not (loops and _inside(save, loops[0])
                        and any(_inside(r, loops[0]) for r in restores)):
                    continue                           # the loop does not hold save and restore
            anc = list(_ancestors(ex, par, fn.node))
            if any(isinstance(a, ast.ExceptHandler) for a in anc):
                continue                               # handler exits are the handler analysis's
            if [a for a in anc if isinstance(a, (ast.If, ast.While)) and
                    any(isinstance(n, ast.Name) and n.id == v for n in ast.walk(a.test))]:
                continue                               # an exit on a save-dependent condition
            if self.released_before(ex, save, rel_ids, par, fn):
                continue
            missed = ""
            if isinstance(ex, ast.Raise):
                covered, missed = self.handler_cover(ex, fn, rel_ids, par)
                if covered:
                    continue
            word = {ast.Return: "return", ast.Raise: "raise", ast.Continue: "continue",
                    ast.Break: "break"}[type(ex)]
            out.append(self.pat(
                "restore-skipped-on-error", fn, ex.lineno, state,
                f"`{_text(save)}` at line {save.lineno} saves state that {pair}, but the `{word}` at line "
                f"{ex.lineno} leaves before that restore, so on this path the saved state is never put "
                f"back." + missed))
        return out

    # -- 4. lock-order cycle --------------------------------------------------------------------
    def acquisitions(self, fn: _Fn) -> list[tuple]:
        """(lock, line, locks held, non-blocking) for each lock this function acquires itself, with the
        same lock semantics as the concurrency layer's walk."""
        w = _Walk(self.e, fn)
        out: list[tuple] = []

        def body(stmts, held):
            cur = set(held)
            for s in stmts:
                if isinstance(s, ast.Expr):
                    lc = w._lock_call(s.value)
                    if lc:
                        if lc[0] == "acquire":
                            tried = _non_blocking(s.value, lc)
                            out.extend((x, s.lineno, frozenset(cur), tried) for x in lc[1])
                            cur |= set(lc[1])
                        else:
                            cur -= set(lc[1])
                        continue
                if isinstance(s, ast.If):
                    lc = w._lock_call(s.test)
                    if lc and lc[0] == "acquire":
                        tried = _non_blocking(s.test, lc)
                        out.extend((x, s.lineno, frozenset(cur), tried) for x in lc[1])
                        body(s.body, cur | set(lc[1]))
                        body(s.orelse, cur)
                        continue
                    neg = s.test.operand if isinstance(s.test, ast.UnaryOp) and isinstance(s.test.op, ast.Not) \
                        else None
                    lc = w._lock_call(neg) if neg is not None else None
                    if lc and lc[0] == "acquire":     # if not l.acquire(False): return -- held after the if
                        out.extend((x, s.lineno, frozenset(cur), _non_blocking(neg, lc)) for x in lc[1])
                        body(s.body, cur)
                        body(s.orelse, cur | set(lc[1]))
                        if s.body and isinstance(s.body[-1], _EXITS):
                            cur |= set(lc[1])
                        continue
                released = w._released_inside(s) & cur
                stmt(s, frozenset(cur))
                cur -= released

        def stmt(s, held):
            if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                return
            if isinstance(s, (ast.With, ast.AsyncWith)):
                inner = set(held)
                for it in s.items:
                    ids = self.e.lock_ids(it.context_expr, fn)
                    out.extend((x, s.lineno, frozenset(inner), False) for x in ids)
                    inner |= set(ids)
                body(s.body, inner)
                return
            for f in ("body", "orelse", "finalbody"):
                block = getattr(s, f, None)
                if isinstance(block, list) and block and isinstance(block[0], ast.stmt):
                    body(block, held)
            for h in getattr(s, "handlers", []) or []:
                body(h.body, held)
            for case in getattr(s, "cases", []) or []:
                body(case.body, held)

        body(fn.node.body, frozenset())
        return out

    def lock_cycles(self) -> list[Pattern]:
        e = self.e
        # the concurrency layer's acquisitions (with its try-lock marks) when it provides them; else this walk
        engine = getattr(self.an, "acquisitions", None)
        local = {fn.q: ([tuple(x) for x in engine(fn.q)] if engine is not None else self.acquisitions(fn))
                 for fn in self.fns}
        # transitive acquisitions: lock -> (function, line) where it is taken
        # (function, line, non-blocking) where it is taken; a blocking witness is preferred
        acq: dict[str, dict[str, tuple]] = {q: {} for q in local}
        for q, xs in local.items():
            for lock, line, _, tried in xs:
                if lock not in acq[q] or (acq[q][lock][2] and not tried):
                    acq[q][lock] = (q, line, tried)
        changed = True
        while changed:
            changed = False
            for fn in self.fns:
                for targets, line, held, status, text, span in fn.calls:
                    if status.startswith(("arg:", "drain:")):     # a loop draining stored callables: not a lock path
                        continue
                    for g in targets:
                        for lock, wit in acq.get(g, {}).items():
                            old = acq[fn.q].get(lock)
                            if old is None or (old[2] and not wit[2]):
                                acq[fn.q][lock] = wit
                                changed = True
        edges: dict[tuple, tuple] = {}             # (A, B) -> (function, line, how, non-blocking)

        def edge(key, val):
            if key not in edges or (edges[key][3] and not val[3]):
                edges[key] = val
        for fn in self.fns:
            for lock, line, held, tried in local[fn.q]:
                for a in sorted(held):
                    if a != lock:
                        edge((a, lock), (fn, line, f"{fn.base} takes {lock} at line {line} while holding {a}",
                                         tried))
            for targets, line, held, status, text, span in fn.calls:
                if not held or status.startswith(("arg:", "drain:")):
                    continue
                for g in targets:
                    for lock, (wq, wl, tried) in sorted(acq.get(g, {}).items()):
                        for a in sorted(held):
                            if a != lock:
                                edge((a, lock), (fn, line, (
                                    f"{fn.base} calls {text} at line {line} while holding {a}, and that call "
                                    f"takes {lock} ({e.fns[wq].base}, line {wl})"), tried))
        graph: dict[str, set[str]] = {}
        for (a, b), val in edges.items():
            if val[3]:
                continue                             # a try-lock edge cannot block: no deadlock needs it
            graph.setdefault(a, set()).add(b)
            graph.setdefault(b, set())
        out = []
        for comp in _sccs(graph):
            if len(comp) < 2:
                continue
            cycle = _a_cycle(graph, comp)
            steps = [edges[(cycle[i], cycle[(i + 1) % len(cycle)])] for i in range(len(cycle))]
            fn, line, _, _ = steps[0]
            out.append(self.pat(
                "lock-order-cycle", fn, line, cycle[0],
                f"The locks {' -> '.join(cycle + [cycle[0]])} are taken in a cycle: "
                + "; ".join(s[2] for s in steps)
                + "; two threads following different edges can each hold one lock and wait for the other."))
        return out

    # -- 5. callback under a lock ---------------------------------------------------------------
    def store_putters(self) -> dict[str, list[tuple[str, str, int]]]:
        """Callable stores: state key -> [(putter function, stored parameter, line)] over every put."""
        if self._putters is None:
            out: dict[str, list[tuple[str, str, int]]] = {}

            def param(v, fn):
                return isinstance(v, ast.Name) and v.id in fn.params and v.id not in (fn.self_name, "cls")

            def base_attr(x):
                while isinstance(x, (ast.Subscript, ast.Call)):
                    x = x.value if isinstance(x, ast.Subscript) else (
                        x.func.value if isinstance(x.func, ast.Attribute) else None)
                return x if isinstance(x, ast.Attribute) else None

            for fn in self.fns:
                for n in _own(fn.node):
                    hits = []
                    if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) \
                            and n.func.attr in _STORE_ADDERS:
                        for a in n.args:
                            if param(a, fn):
                                hits.append((a.id, base_attr(n.func.value)))
                    elif isinstance(n, ast.Assign) and param(n.value, fn):
                        for t in n.targets:
                            hits.append((n.value.id, t if isinstance(t, ast.Attribute) else base_attr(t)
                                         if isinstance(t, ast.Subscript) else None))
                    for pname, h in hits:
                        if h is None:
                            continue
                        for k in self.e.state_keys(h, fn)[0]:
                            out.setdefault(k, []).append((fn.q, pname, n.lineno))
            self._putters = out
        return self._putters

    def stores(self) -> dict[str, str]:
        """Callable stores: state key -> where a parameter is put into it."""
        if self._stores is None:
            self._stores = {k: (f"{self.e.fns[q].base} puts a caller's argument into it at line {ln}")
                            for k, ((q, _p, ln), *_rest) in self.store_putters().items()}
        return self._stores

    def from_store(self, e, fn, depth=0) -> str:
        """The callable store an expression's value comes from, or ""."""
        if depth > 3 or e is None:
            return ""
        if isinstance(e, ast.Attribute):
            return next((k for k in self.e.state_keys(e, fn)[0] if k in self.stores()), "")
        if isinstance(e, ast.Subscript):
            return self.from_store(e.value, fn, depth + 1)
        if isinstance(e, ast.Call):
            if isinstance(e.func, ast.Attribute) and e.func.attr in ("values", "items", "copy", "get", "pop"):
                return self.from_store(e.func.value, fn, depth + 1)
            for a in e.args:
                k = self.from_store(a, fn, depth + 1)
                if k:
                    return k
            return ""
        if isinstance(e, ast.Name):
            b = self.e.binder(fn, e.id)
            if b is None:
                return ""
            for v in b.assigns.get(e.id, ()):
                k = self.from_store(v, b, depth + 1)
                if k:
                    return k
            for n in _own(b.node):
                if isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)) and any(
                        isinstance(x, ast.Name) and x.id == e.id for x in ast.walk(n.target)):
                    k = self.from_store(n.iter, b, depth + 1)
                    if k:
                        return k
        return ""

    def user_callable(self, f, fn) -> tuple[str, str]:
        """(description, state) when the called expression ``f`` is a callable from outside."""
        if isinstance(f, ast.Name):
            b = self.e.binder(fn, f.id)
            if b is None:
                return "", ""
            if f.id in b.params and f.id not in (b.self_name, "cls"):
                return f"the parameter `{f.id}` of {b.base}", ""
            k = self.from_store(f, fn)
            if k:
                return f"taken from {k}, which holds callables from callers ({self.stores()[k]})", k
            return "", ""
        if isinstance(f, ast.Attribute):
            k = next((k for k in self.e.state_keys(f, fn)[0] if k in self.stores()), "")
        elif isinstance(f, ast.Subscript):
            k = self.from_store(f.value, fn)
        else:
            k = ""
        if k:
            return f"`{_text(f)}`, a callable from callers ({self.stores()[k]})", k
        return "", ""

    def callbacks_under_lock(self) -> list[Pattern]:
        called = {g for fn in self.fns for c in fn.calls for g in c[0]}
        roots = {fn.q for fn in self.fns if self.an._public(fn) or fn.q not in called}
        roots |= {q for c in self.ctxs for q in c.entries}
        entry = self.lock_entry(roots)
        out = []
        for fn in self.fns:
            held_at = {span: held for _, _, held, _, _, span in fn.calls if span is not None}
            for c in _calls(fn.node):
                span = (c.lineno, c.col_offset, c.end_lineno, c.end_col_offset)
                held = set(entry.get(fn.q, frozenset())) | set(held_at.get(span, frozenset()))
                if not held:
                    continue
                desc, state = self.user_callable(c.func, fn)
                if not desc:
                    continue
                res = self.e.resolve_call(c, fn)
                if res.status == "proj" and res.targets:
                    continue                         # the analysis knows the callee: project code, not foreign
                locks = ", ".join(sorted(held))
                out.append(self.pat(
                    "callback-under-lock", fn, c.lineno, state or sorted(held)[0],
                    f"`{_text(c)}` calls {desc} while holding {locks}; code from outside the library runs "
                    f"under the library's lock, and if it calls back in or waits for another thread that needs "
                    f"the lock, both stop."))
        return out

    def handoff(self, status) -> bool:
        """A call-graph edge along which the callee does not run under the caller's locks (module docstring,
        "Hand-offs"): an edge marked as a hand-off, or a function reference passed to project receivers none
        of which calls one of its own parameters directly."""
        s = str(status)
        if s.startswith(("handoff", "hand-off", "hand_off")):
            return True
        if not s.startswith("arg:"):
            return False
        return not any(self.calls_a_param(r) for r in s[4:].split(",") if r)

    def calls_a_param(self, q: str) -> bool:
        fn = self.e.fns.get(q)
        if fn is None:
            return False
        params = set(fn.params) - {fn.self_name, "cls"}
        return any(isinstance(c.func, ast.Name) and c.func.id in params for c in _calls(fn.node))

    def lock_entry(self, roots) -> dict[str, frozenset]:
        """Locks always held on entry to each function reachable from ``roots`` (the intersection over the
        call sites reached); a hand-off edge carries none, and a root holds none."""
        e = self.e
        entry: dict[str, frozenset] = {q: frozenset() for q in roots if q in e.fns}
        work = list(entry)
        while work:
            q = work.pop()
            base = entry[q]
            for targets, line, held, status, text, _ in e.fns[q].calls:
                carried = frozenset() if self.handoff(status) else base | held
                for g in targets:
                    if g not in e.fns or g in roots:
                        continue
                    old = entry.get(g)
                    nl = carried if old is None else (old & carried)
                    if nl != old:
                        entry[g] = nl
                        work.append(g)
        return entry

    # -- 6. join own thread ---------------------------------------------------------------------
    def thread_attrs(self) -> dict[str, dict]:
        """Thread attributes: state key -> {"targets": set of entry functions, "where": start site}."""
        starts: dict[int, tuple] = {}
        for fn in self.fns:
            for kind, model, targets, c, via, note in fn.starts:
                if kind == "thread":
                    starts[id(c)] = (fn, targets)
        out: dict[str, dict] = {}
        for key, vals in self.attr_values().items():
            for v, vfn in vals:
                if not isinstance(v, ast.Call) or vfn is None:
                    continue
                entries: set[str] = set()
                hit = starts.get(id(v))
                if hit is not None:
                    sfn, targets = hit
                    entries = {q for t in targets for q in self.e.func_refs(t, sfn)}
                else:                                # an instance of a project subclass of threading.Thread
                    for t in self.e.types(v, vfn):
                        if t in self.e.classes and any("threading.Thread" in self.e.classes[c].ext_bases
                                                       for c in self.e.mro(t)):
                            run = self.e.lookup(t, "run")
                            if run:
                                entries.add(run)
                if entries:
                    d = out.setdefault(key, {"targets": set(), "where": f"{vfn.f.rel}:{v.lineno}"})
                    d["targets"] |= entries
        return out

    def thread_keys(self, e, fn, attrs) -> list[str]:
        """The thread attributes an expression's value is (``self._t``, or a local assigned from it)."""
        if isinstance(e, ast.Attribute):
            return [k for k in self.e.state_keys(e, fn)[0] if k in attrs]
        if isinstance(e, ast.Name):
            out = []
            for v, vfn in self.values_of(e, fn):
                if isinstance(v, ast.Attribute):
                    out += [k for k in self.e.state_keys(v, vfn or fn)[0] if k in attrs]
            return sorted(set(out))
        return []

    def same_thread_test(self, test, fn, attrs) -> str:
        """"same" when ``test`` is true on the thread itself, "other" when true on any other thread."""
        if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
            return {"same": "other", "other": "same"}.get(self.same_thread_test(test.operand, fn, attrs), "")
        if not (isinstance(test, ast.Compare) and len(test.ops) == 1):
            return ""

        def current(x):
            if isinstance(x, ast.Attribute) and x.attr in ("ident", "native_id"):
                x = x.value
            return isinstance(x, ast.Call) and _last_name(x.func) in _SAME_THREAD

        def thread(x):
            if isinstance(x, ast.Attribute) and x.attr in ("ident", "native_id"):
                x = x.value
            return bool(self.thread_keys(x, fn, attrs))
        left, right, op = test.left, test.comparators[0], test.ops[0]
        if not ((current(left) and thread(right)) or (current(right) and thread(left))):
            return ""
        return "same" if isinstance(op, (ast.Is, ast.Eq)) else "other" if isinstance(op, (ast.IsNot, ast.NotEq)) \
            else ""

    def stored_state(self, stmts, fn) -> list[str]:
        out = set()
        for n in _own(stmts):
            targets = n.targets if isinstance(n, (ast.Assign, ast.Delete)) else \
                [n.target] if isinstance(n, (ast.AugAssign, ast.AnnAssign)) else []
            for t in targets:
                for x in (t.elts if isinstance(t, (ast.Tuple, ast.List)) else [t]):
                    if isinstance(x, ast.Attribute):
                        out |= set(self.e.state_keys(x, fn)[0])
        return sorted(out)

    def guards(self, fn, attrs) -> list[tuple]:
        """(if-node, region run only off the thread, statements run on the thread instead)."""
        out = []
        blocks = [fn.node.body] + [getattr(n, f) for n in _own(fn.node) for f in ("body", "orelse", "finalbody")
                                   if isinstance(getattr(n, f, None), list) and getattr(n, f)
                                   and isinstance(getattr(n, f)[0], ast.stmt)]
        blocks += [h.body for n in _own(fn.node) for h in getattr(n, "handlers", []) or []]
        for block in blocks:
            for i, s in enumerate(block):
                if not isinstance(s, ast.If):
                    continue
                pol = self.same_thread_test(s.test, fn, attrs)
                if pol == "other":
                    out.append((s, s.body, s.orelse))
                elif pol == "same" and s.body and isinstance(s.body[-1], _EXITS):
                    out.append((s, s.orelse + block[i + 1:], s.body))   # early exit on the thread itself
                elif pol == "same":
                    out.append((s, s.orelse, s.body))
        return out

    def join_trigger(self, store: str, joiner: str):
        """The trigger verdict for a callback-hypothesis join: None when the registry is unknown (a
        bare parameter, not a callable store); else (callback, path) when an installed callback reaches the
        joiner, or (None, sites, unresolvable, shadow, putters) when none does. Only resolved putter calls
        are audited; name-matching calls on unresolvable receivers are counted as shadow for the screen's
        audit. Unconfirmed is a qualifier, never a burial: the analysis under-counts (shadow sites,
        third-party code), so the screen audits it."""
        if not store:
            return None
        putters = self.store_putters().get(store, [])
        if not putters:
            return None
        installed: set[str] = set()
        sites = unres = shadow = 0
        for pq, param, _ln in dict.fromkeys(putters):
            pfn = self.e.fns.get(pq)
            if pfn is None:
                continue
            short = pq.rsplit(".", 1)[-1]
            positional = [p for p in pfn.positional if p != pfn.self_name]
            idx = positional.index(param) if param in positional else None
            for fn in self.fns:
                for c in _calls(fn.node):
                    if _last_name(c.func) != short:
                        continue
                    res = self.e.resolve_call(c, fn)
                    if res.targets and pq not in res.targets:
                        continue                       # a same-named method of another class
                    if pq not in res.targets:
                        shadow += 1                    # unresolvable receiver: not audited
                        continue
                    arg = None
                    if idx is not None and idx < len(c.args):
                        arg = c.args[idx]
                    else:
                        for k in c.keywords:
                            if k.arg == param:
                                arg = k.value
                                break
                    sites += 1
                    qs = [q for q in (self.e.func_refs(arg, fn) if arg is not None else [])
                          if q in self.e.fns]
                    if qs:
                        installed |= set(qs)
                    else:
                        unres += 1                     # no followable callback at this site
        for cbq in sorted(installed):
            entry, parent = self._trigger_closure(cbq)
            if joiner in entry:
                return cbq, " -> ".join(_Analysis.path(parent, joiner))
        names = sorted({self.e.fns[p].base for p, _, _ in putters if p in self.e.fns})
        return None, sites, unres, shadow, names

    def _trigger_closure(self, cbq: str):
        """The call-graph closure of an installed callback (cached per detector run)."""
        if self._trigger_reach is None:
            self._trigger_reach = {}
        if cbq not in self._trigger_reach:
            entry, parent = self.an.closure(Context(f"patterns:trigger:{cbq}", "caller", "threads", [cbq], []))
            self._trigger_reach[cbq] = (entry, parent)
        return self._trigger_reach[cbq]

    def own_joins(self) -> list[Pattern]:
        attrs = self.thread_attrs()
        if not attrs:
            return []
        out: list[Pattern] = []
        public = sorted(fn.q for fn in self.fns if self.an._public(fn))
        centry, cparent = self.an.closure(Context("patterns:callers", "caller", "threads", public, []))
        on_thread: dict[str, tuple] = {}
        for key, d in sorted(attrs.items()):
            entry, parent = self.an.closure(Context(f"patterns:thread:{key}", "thread", "threads",
                                                    sorted(d["targets"]), []))
            cb = None                                 # the first call of foreign code on the thread
            for q in sorted(entry, key=lambda q: (len(_Analysis.path(parent, q)), q)):
                fn = self.e.fns[q]
                for c in sorted(_calls(fn.node), key=_pos):
                    desc, store = self.user_callable(c.func, fn)
                    if not desc:
                        continue
                    res = self.e.resolve_call(c, fn)
                    if res.targets and res.status == "proj":
                        continue                     # project code, not a user callback
                    cb = (q, c, desc, store)
                    break
                if cb:
                    break
            on_thread[key] = (entry, parent, cb)
        for fn in self.fns:
            guarded = self.guards(fn, attrs)
            for s, region, other in guarded:
                skipped = sorted(set(self.stored_state(region, fn)) - set(self.stored_state(other, fn)))
                if not skipped:
                    continue
                keys = sorted({k for n in ast.walk(s.test) if isinstance(n, (ast.Attribute, ast.Name))
                               for k in self.thread_keys(n, fn, attrs)})
                names = ", ".join(f"`{k.rsplit('.', 1)[-1]}`" for k in skipped)
                out.append(self.pat(
                    "join-own-thread", fn, s.lineno, keys[0] if keys else skipped[0],
                    f"`{_text(s.test)}` at line {s.lineno} runs the cleanup that stores {names} only when the "
                    f"caller is not the thread in {', '.join(keys)}; a call from that thread itself (a callback "
                    f"running on it) skips the cleanup, so the stop is left half done and {names} "
                    f"{'keeps its' if len(skipped) == 1 else 'keep their'} old value{'s' if len(skipped) > 1 else ''}."))
            for c in _calls(fn.node):
                if not (isinstance(c.func, ast.Attribute) and c.func.attr == "join"):
                    continue
                keys = self.thread_keys(c.func.value, fn, attrs)
                if not keys or any(any(_inside(c, x) for x in region) for _, region, _ in guarded):
                    continue                          # guarded by a same-thread test
                for key in keys:
                    entry, parent, cb = on_thread[key]
                    if fn.q in entry:
                        path = " -> ".join(_Analysis.path(parent, fn.q))
                        how = f"code on that thread reaches it: {path}"
                    elif cb is not None and fn.q in centry:
                        q, call, desc, store = cb
                        tpath = " -> ".join(_Analysis.path(parent, q))
                        upath = " -> ".join(_Analysis.path(cparent, fn.q))
                        foreign = (f"code on that thread calls foreign code ({tpath}: `{_text(call)}` at line "
                                   f"{call.lineno} calls {desc})")
                        trig = self.join_trigger(store, fn.q)
                        if trig is None:
                            how = f"{foreign}, and a callback there can call {upath}"
                        elif trig[0] is not None:
                            how = f"{foreign}, and the installed callback `{trig[0]}` reaches it: {trig[1]}"
                        else:
                            _cb, sites, unres, shadow, putters = trig
                            if sites == 0 and shadow == 0:
                                audit = f"no registrations via {', '.join(putters)} found in the code"
                            else:
                                bits = []
                                if sites:
                                    bits.append(f"{sites} registration{'s' if sites != 1 else ''} audited")
                                if unres:
                                    bits.append(f"{unres} with unresolvable callbacks")
                                if shadow:
                                    bits.append(f"{shadow} further possible registration"
                                                f"{'s' if shadow != 1 else ''} on unresolvable receivers")
                                audit = f"via {', '.join(putters)}: {', '.join(bits)}"
                            how = (f"{foreign}, but no installed callback reaches it (trigger unconfirmed: "
                                   f"{audit}); a callback the code does not install could still call {upath}")
                    else:
                        continue
                    out.append(self.pat(
                        "join-own-thread", fn, c.lineno, key,
                        f"`{_text(c)}` at line {c.lineno} joins the thread started at {attrs[key]['where']} "
                        f"(target {', '.join(sorted(attrs[key]['targets']))}), and {how}; on that thread the "
                        f"join raises RuntimeError (a thread cannot join itself) and the stop is left half done."))
                    break
        return out

    # -- 7. process-global state -----------------------------------------------------------------
    def reach(self) -> dict[str, tuple]:
        """Per context id: (context, entry locksets, parents) of its call-graph closure."""
        if not hasattr(self, "_reach"):
            self._reach = {}
            for c in self.ctxs:
                entry, parent = self.an.closure(c)
                self._reach[c.id] = (c, entry, parent)
        return self._reach

    def global_sites(self, fn: _Fn) -> list[tuple]:
        """(line, call text, resolved API, what it changes) for each process-global change in ``fn``."""
        out = []
        for n in _own(fn.node):
            if isinstance(n, ast.Call):
                en = self.e.ext_name(n.func, fn)
                if en in GLOBAL_STATE:
                    out.append((n.lineno, _text(n), en, GLOBAL_STATE[en]))
                elif isinstance(n.func, ast.Attribute) and n.func.attr in _ENVIRON_MUTATORS \
                        and self.e.ext_name(n.func.value, fn) == _ENVIRON:
                    out.append((n.lineno, _text(n), f"{_ENVIRON}.{n.func.attr}", "the process environment"))
            elif isinstance(n, (ast.Assign, ast.AugAssign, ast.Delete)):
                targets = n.targets if isinstance(n, (ast.Assign, ast.Delete)) else [n.target]
                for t in targets:
                    if isinstance(t, ast.Subscript) and self.e.ext_name(t.value, fn) == _ENVIRON:
                        how = "del" if isinstance(n, ast.Delete) else "store"
                        out.append((n.lineno, _text(t), f"{_ENVIRON}[...] {how}", "the process environment"))
        return sorted(out)

    def process_global(self) -> list[Pattern]:
        sites = {fn.q: self.global_sites(fn) for fn in self.fns}
        sites = {q: v for q, v in sites.items() if v}
        if not sites:
            return []
        reach = self.reach()
        intent = thread_safety_intent(self.an)
        public_intent = sorted(fn.q for fn in self.fns if self.an._public(fn) and fn.cls
                               and intent_of(self.e, fn.cls, intent))
        ientry, iparent = self.an.closure(Context("patterns:intent", "caller", "threads", public_intent, []))
        out = []
        for q, found in sorted(sites.items()):
            fn = self.e.fns[q]
            ctxs = [(c, parent) for c, entry, parent in reach.values() if q in entry]
            distinct: dict[tuple, tuple] = {}
            for c, parent in ctxs:
                distinct.setdefault(tuple(sorted(c.entries)), (c, parent))
            # a pool with several (or an unknown number of) workers runs two of its tasks at once: it counts twice
            weight = sum(2 if getattr(c, "handoff", "") == "pool" and getattr(c, "workers", 1) != 1 else 1
                         for c, _ in distinct.values())
            for line, text, api, what in found:
                if api == "signal.signal":
                    off = [(c, p) for c, p in ctxs if c.kind not in _NOT_CONCURRENT_KINDS]
                    if not off:
                        continue
                    c, parent = off[0]
                    out.append(self.pat(
                        "process-global-state", fn, line, "",
                        f"`{text}` at line {line} installs a signal handler, and the {c.kind} context {c.id} reaches "
                        f"it ({' -> '.join(_Analysis.path(parent, q))}); off the main thread signal.signal raises "
                        f"ValueError, so the handler is never installed there."))
                    continue
                if weight >= 2:
                    picked = sorted(distinct.values(), key=lambda x: x[0].id)[:3]
                    why = "it is reached from " + "; and from ".join(
                        f"{c.id} ({' -> '.join(_Analysis.path(p, q))})" for c, p in picked) + \
                        (" (an executor whose workers can run two of its tasks at once)" if len(distinct) == 1 else "") + \
                        (f" (and {len(distinct) - 3} more contexts)" if len(distinct) > 3 else "")
                elif q in ientry:
                    path = _Analysis.path(iparent, q)
                    head = self.e.fns[path[0].rsplit(":", 1)[0]] if ":" in path[0] else fn
                    cls = head.cls or fn.cls
                    why = (f"it is reached from {' -> '.join(path)}, a public function of {cls}, which shows "
                           f"thread-safety intent ({intent_of(self.e, cls, intent)}), so several user threads may "
                           f"call it")
                else:
                    continue
                out.append(self.pat(
                    "process-global-state", fn, line, "",
                    f"`{text}` at line {line} changes {what}, which every thread of the process shares and which "
                    f"the stdlib does not lock; {why}. Two threads can interleave there even with separate "
                    f"objects: one thread's change is seen, or undone, by the other."))
        return out

    # -- 8. blocking under a lock ---------------------------------------------------------------
    def lock_contexts(self) -> dict[str, dict[str, list]]:
        """lock -> {context id: [(function, line, path)]}: where each context takes the lock with a blocking
        acquisition somewhere in its closure."""
        out: dict[str, dict[str, list]] = {}
        for cid, (c, entry, parent) in sorted(self.reach().items()):
            for q in sorted(entry):
                for lock, line, _, tried in self.e.fns[q].acquires:
                    if not tried:
                        out.setdefault(lock, {}).setdefault(cid, []).append((q, line, _Analysis.path(parent, q)))
        return out

    def calls_reach(self, q: str) -> set[str]:
        """Functions ``q`` reaches through call edges (hand-offs excluded), ``q`` included."""
        cache = self.__dict__.setdefault("_calls_reach", {})
        if q not in cache:
            seen, work = {q}, [q]
            while work:
                for targets, _, _, status, _, _ in self.e.fns[work.pop()].calls:
                    if str(status).startswith(("arg:", "drain:")) or self.handoff(status):
                        continue
                    for t in targets:
                        if t in self.e.fns and t not in seen:
                            seen.add(t)
                            work.append(t)
            cache[q] = seen
        return cache[q]

    def parking_calls(self, fn: _Fn) -> list[tuple]:
        """(line, call text, what it parks on, locks it releases while parked, held at the call) for each call
        in ``fn`` that may park its thread (module docstring, blocking-under-lock)."""
        out = []
        nodes = {(c.lineno, _text(c.func)): c for c in fn.call_nodes}
        for b in fn.blocking:
            if b["op"] not in _PARKING or b.get("on") == "?":
                continue
            c = nodes.get((b["line"], b["call"]))
            if c is not None and self.zero_wait(c, b["op"]):
                continue
            released: set[str] = set()
            if b["op"] == "wait" and b.get("on") == "Condition" and b.get("_recv") is not None:
                released = set(self.e.lock_ids(b["_recv"], fn)) | self.condition_lock(b["_recv"], fn)
            what = {"queue-get": "a queue", "wait": f"an {b['on']}" if b.get("on") == "Event" else f"a {b['on']}",
                    "sleep": "a timer", "select": "file descriptors"}[b["op"]]
            out.append((b["line"], b["call"], what, released, frozenset(b["locks"])))
        text = fn.f.source
        held_at = {span: held for _, _, held, _, _, span in fn.calls if span is not None}
        for c in _calls(fn.node):
            span = (c.lineno, c.col_offset, c.end_lineno, c.end_col_offset)
            en = self.e.ext_name(c.func, fn)
            if en == "os.read" and "NONBLOCK" not in text.upper():
                out.append((c.lineno, _text(c.func), "a file descriptor (os.read)", set(),
                            frozenset(held_at.get(span, frozenset()))))
            elif isinstance(c.func, ast.Attribute) and c.func.attr in _SOCKET_RECV \
                    and "socket" in _Walk(self.e, fn)._ext_classes(c.func.value) \
                    and not re.search(r"setblocking\(\s*(False|0)\s*\)|settimeout\(\s*0(\.0)?\s*\)", text):
                out.append((c.lineno, _text(c.func), "a socket", set(), frozenset(held_at.get(span, frozenset()))))
            elif isinstance(c.func, ast.Attribute) and c.func.attr in _PIPE_OPS \
                    and "Connection" in _Walk(self.e, fn)._ext_classes(c.func.value) \
                    and not self._poll_no_wait(c):
                what = "a pipe" if c.func.attr != "poll" else "a pipe (poll)"
                out.append((c.lineno, _text(c.func), what, set(), frozenset(held_at.get(span, frozenset()))))
        return sorted(out, key=lambda x: (x[0], x[1]))

    @staticmethod
    def _poll_no_wait(c: ast.Call) -> bool:
        """``conn.poll()`` / ``conn.poll(0)`` never parks: ``Connection.poll`` defaults to 0.0 (immediate), so an
        omitted or zero timeout returns at once (``multiprocessing/connection.py``). Anything else --
        a positive or unknown timeout -- may wait."""
        if not (isinstance(c.func, ast.Attribute) and c.func.attr == "poll"):
            return False
        if not c.args and all(k.arg != "timeout" for k in c.keywords):
            return True
        v = c.args[0] if c.args else next((k.value for k in c.keywords if k.arg == "timeout"), None)
        return isinstance(v, ast.Constant) and not isinstance(v.value, bool) and v.value == 0

    @staticmethod
    def zero_wait(c: ast.Call, op: str) -> bool:
        """``q.get(timeout=0)``, ``q.get(True, 0)``, ``time.sleep(0)``: the call does not park."""
        def zero(v):
            return isinstance(v, ast.Constant) and not isinstance(v.value, bool) and v.value == 0
        kw = {k.arg: k.value for k in c.keywords}
        if op == "queue-get":
            return zero(kw.get("timeout")) or (len(c.args) > 1 and zero(c.args[1]))
        if op == "sleep":
            return bool(c.args) and zero(c.args[0])
        return False

    def condition_lock(self, recv, fn) -> set[str]:
        """The lock a ``Condition(lock)`` was built over (its ``wait`` releases that lock too)."""
        out = set()
        for v, vfn in self.values_of(recv, fn):
            if isinstance(v, ast.Call) and _last_name(v.func) == "Condition" and v.args:
                out |= set(self.e.lock_ids(v.args[0], vfn or fn))
        return out

    def blocking_under_lock(self) -> list[Pattern]:
        takers = self.lock_contexts()
        reach = self.reach()
        out = []
        for fn in self.fns:
            calls = self.parking_calls(fn)
            if not calls:
                continue
            for line, text, what, released, local in calls:
                hit = None
                for cid, (c, entry, parent) in sorted(reach.items()):
                    if fn.q not in entry:
                        continue
                    held = (set(entry[fn.q]) | set(local)) - released
                    for lock in sorted(held):
                        # another context takes the lock elsewhere: not on its own way to this very call (the
                        # same code reached from two contexts), which is a question of sharing, not a wait
                        others = {o: [t for t in v if fn.q not in self.calls_reach(t[0])]
                                  for o, v in takers.get(lock, {}).items() if o != cid}
                        others = {o: v for o, v in others.items() if v}
                        if others:
                            o = sorted(others)[0]
                            hit = (cid, parent, lock, o, others[o][0], lock in local)
                            break
                    if hit:
                        break
                if hit is None:
                    continue
                cid, parent, lock, other, (tq, tline, tpath), here = hit
                how = (f"taken at line {self.lock_line(fn, lock, line)}" if here else
                       f"held on entry in {cid} ({' -> '.join(_Analysis.path(parent, fn.q))})")
                out.append(self.pat(
                    "blocking-under-lock", fn, line, lock,
                    f"`{text}` at line {line} parks on {what} while holding {lock} ({how}); {lock} is also taken by "
                    f"{self.e.fns[tq].base} at line {tline}, which {other} reaches ({' -> '.join(tpath)}), so that "
                    f"context waits for the lock as long as this call blocks, and if it is the one that would wake "
                    f"the call, neither proceeds."))
        return out

    def lock_line(self, fn: _Fn, lock: str, before: int) -> int:
        lines = [ln for lk, ln, _, _ in fn.acquires if lk == lock and ln <= before]
        return max(lines) if lines else before

    def guard_withs(self) -> dict[str, list]:
        """function -> [(``@contextmanager`` helper, first body line, last line)] for each ``with`` / ``async
        with`` whose item calls a project helper the guard rules resolve (module docstring,
        terminate-under-guard)."""
        cache = self.__dict__.setdefault("_guard_withs", None)
        if cache is not None:
            return cache
        out: dict[str, list] = {}
        for fn in self.fns:
            for n in ast.walk(fn.node):
                if not isinstance(n, (ast.With, ast.AsyncWith)):
                    continue
                for item in n.items:
                    v = item.context_expr
                    if not isinstance(v, ast.Call):
                        continue
                    for t in self.e.resolve_call(v, fn).targets:
                        if t in self.e.fns and _cm_kind(self.e.fns[t]):
                            out.setdefault(fn.q, []).append((t, n.body[0].lineno, n.end_lineno or n.lineno))
        self.__dict__["_guard_withs"] = out
        return out

    def guard_entries(self) -> tuple[dict, dict, dict, set]:
        """Thread/process entries (contexts, decorator starts, and the World's process starts) and what guard each
        reaches: (entries, entry -> {guard helper: [(function, line)]}, entry -> {named lock: [(function, line)]},
        process entries some start runs several of). Shared by the under-guard detectors. The World's starts
        cover process launches no decorator marks (a ``launch_process`` spawner forwarding to
        ``mp_context.Process``): without them the process half only sees decorator starts."""
        entries: dict[str, str] = {}
        pcs = getattr(self.an, "_process_sharing", {}).get("contexts", []) or []
        for c in list(self.ctxs) + list(pcs):
            if c.kind in ("thread", "process"):
                for q in c.entries:
                    entries.setdefault(q, c.kind)
        for g in getattr(self.an, "_deco_called", ()):
            for r in (getattr(self.an, "deco", {}) or {}).get(g, ()):
                if r.get("kind") in ("thread", "process"):
                    entries.setdefault(g, r["kind"])
        w = getattr(self.an, "_process_sharing_world", None)
        pooled: set[str] = set()
        if w is not None and getattr(w, "starts", None):
            from .process_sharing import process_start_entries
            starts, pooled = process_start_entries(self.e, w)
            for q in starts:
                entries.setdefault(q, "process")
        guards = self.guard_withs()
        entry_guards: dict[str, dict] = {}
        entry_locks: dict[str, dict] = {}
        for q in entries:
            for g in self.calls_reach(q):
                for h, first, _ in guards.get(g, ()):
                    entry_guards.setdefault(q, {}).setdefault(h, []).append((g, first))
                for lk, ln, _, _ in self.e.fns[g].acquires:
                    if not lk.startswith("?"):
                        entry_locks.setdefault(q, {}).setdefault(lk, []).append((g, ln))
        return entries, entry_guards, entry_locks, pooled

    def terminates_under_guard(self) -> list[Pattern]:
        entries, entry_guards, entry_locks, _pooled = self.guard_entries()
        if not entries:
            return []
        guards = self.guard_withs()
        term_sites: dict[str, list] = {}
        for fn in self.fns:
            for c in fn.call_nodes:
                if isinstance(c.func, ast.Attribute) and c.func.attr in ("terminate", "kill"):
                    term_sites.setdefault(fn.q, []).append((c.lineno, f"`{_text(c.func)}()`"))
                elif isinstance(c.func, ast.Name) and self.e.resolve_call(c, fn).status == "ext" \
                        and self.e.ext_name(c.func, fn) == "os.kill":
                    term_sites.setdefault(fn.q, []).append((c.lineno, "`os.kill()`"))
        out = []
        for fn in self.fns:
            for c in fn.call_nodes:
                if isinstance(c.func, ast.Attribute) and c.func.attr in ("terminate", "kill"):
                    what = f"`{_text(c.func)}()`"
                    via = None
                elif isinstance(c.func, ast.Name) and self.e.resolve_call(c, fn).status == "ext" \
                        and self.e.ext_name(c.func, fn) == "os.kill":
                    what = "`os.kill()`"
                    via = None
                else:
                    # a call that reaches a terminate elsewhere (``stop_worker(w)`` -> ``w.terminate()``)
                    via = None
                    for t in self.e.resolve_call(c, fn).targets:
                        if t not in self.e.fns:
                            continue
                        for g in sorted(self.calls_reach(t)):
                            if g != fn.q and g in term_sites:
                                via = (t, g, term_sites[g][0])
                                break
                        if via is not None:
                            break
                    if via is None:
                        continue
                    what = f"`{_text(c.func)}()` (which terminates in `{self.e.fns[via[1]].base}` line {via[2][0]})"
                for h, first, last in guards.get(fn.q, ()):
                    if first <= c.lineno <= last:
                        for q in sorted(entry_guards):
                            if h in entry_guards[q] and fn.q not in self.calls_reach(q):
                                g, ln = entry_guards[q][h][0]
                                out.append(self.pat(
                                    "terminate-under-guard", fn, c.lineno, "",
                                    f"{what} at line {c.lineno} runs under `{self.e.fns[h].base}(...)`, a "
                                    f"@contextmanager guard; `{self.e.fns[q].base}` (a {entries[q]} entry) also "
                                    f"runs under it (`{self.e.fns[g].base}` line {ln}): terminating the worker "
                                    f"while it may hold the guard strands whatever the guard protects."))
                                break
                        break
                else:
                    held = {lk for _, line, h, _, _, _ in fn.calls if line == c.lineno for lk in h
                            if not lk.startswith("?")}
                    for lk in sorted(held):
                        for q in sorted(entry_locks):
                            if lk in entry_locks[q] and fn.q not in self.calls_reach(q):
                                g, ln = entry_locks[q][lk][0]
                                out.append(self.pat(
                                    "terminate-under-guard", fn, c.lineno, lk,
                                    f"{what} at line {c.lineno} runs holding {lk}; "
                                    f"`{self.e.fns[q].base}` (a {entries[q]} entry) acquires it "
                                    f"(`{self.e.fns[g].base}` line {ln}): terminating the worker while it may "
                                    f"hold it strands whatever it protects."))
                                break
                        else:
                            continue
                        break
        return out

    def park_sites(self) -> dict[str, tuple]:
        """function -> (line, call text, what it parks on) of its first parking call, for functions with one
        (module docstring, blocking-under-guard ``via``)."""
        cache = self.__dict__.setdefault("_park_sites", None)
        if cache is not None:
            return cache
        out: dict[str, tuple] = {}
        for fn in self.fns:
            calls = self.parking_calls(fn)
            if calls:
                line, text, what, _, _ = calls[0]
                out[fn.q] = (line, text, what)
        self.__dict__["_park_sites"] = out
        return out

    def blocking_under_guard(self) -> list[Pattern]:
        entries, entry_guards, _, pooled = self.guard_entries()
        if not entries:
            return []
        guards = self.guard_withs()
        park = self.park_sites()
        out = []
        for fn in self.fns:
            sites: dict[tuple, tuple] = {}
            for line, text, what, _, _ in self.parking_calls(fn):
                sites[(line, text)] = (f"`{text}` parks on {what}", True)
            for c in fn.call_nodes:
                res = self.e.resolve_call(c, fn)
                if res.targets and res.status == "proj":
                    for t in sorted(res.targets):
                        if t not in self.e.fns:
                            continue
                        for g in sorted(self.calls_reach(t)):
                            if g != fn.q and g in park:
                                ln, _, wh = park[g]
                                sites.setdefault(
                                    (c.lineno, _text(c.func)),
                                    (f"`{_text(c.func)}()` (which parks in `{self.e.fns[g].base}` line {ln} "
                                     f"on {wh})", True))
                                break
                        else:
                            continue
                        break
                    continue
                if not isinstance(c.func, ast.Attribute):
                    continue
                if res.status in ("proj", "ext") or res.targets:
                    continue
                sites.setdefault((c.lineno, _text(c.func)),
                                 (f"`{_text(c.func)}()` calls code the analysis cannot resolve, which may "
                                  f"park its thread", False))
            here = guards.get(fn.q, [])
            for (line, _), (what, parks) in sorted(sites.items()):
                for h, first, last in here:
                    if first <= line <= last:
                        for q in sorted(entry_guards):
                            if h not in entry_guards[q]:
                                continue
                            selfpath = fn.q in self.calls_reach(q)
                            if selfpath and not (parks and q in pooled):
                                continue
                            g, ln = entry_guards[q][h][0]
                            if selfpath:
                                tail = (f"`{self.e.fns[q].base}` (a {entries[q]} entry several workers run) "
                                        f"also runs under it (`{self.e.fns[g].base}` line {ln}): one worker "
                                        f"parks while another waits on the guard, and neither proceeds.")
                            else:
                                tail = (f"`{self.e.fns[q].base}` (a {entries[q]} entry) also runs under it "
                                        f"(`{self.e.fns[g].base}` line {ln}): if the call parks while the "
                                        f"entry waits on the guard, neither proceeds.")
                            out.append(self.pat(
                                "blocking-under-guard", fn, line, "",
                                f"{what} at line {line} runs under `{self.e.fns[h].base}(...)`, a "
                                f"@contextmanager guard; {tail}"))
                            break
                        break
        return out

    # -- 16. a task started and dropped ---------------------------------------------------
    def discarded_tasks(self) -> list[Pattern]:
        out = []
        own_names = {f.q.rsplit(".", 1)[-1] for f in self.fns}
        for fn in self.fns:
            starts = [c for kind, _, _, c, _, _ in fn.starts
                      if kind == "async-task" and _last_name(c.func) in _TASK_STARTS]
            if not starts:
                continue
            par = _parents(fn.node)
            groups = {i.optional_vars.id for n in _own(fn.node) if isinstance(n, ast.AsyncWith)
                      for i in n.items if isinstance(i.optional_vars, ast.Name)}
            for c in starts:
                arg = c.args[0] if c.args else None
                if not isinstance(par.get(id(c)), ast.Expr) or not isinstance(arg, ast.Call):
                    continue
                if isinstance(c.func, ast.Attribute):
                    if isinstance(c.func.value, ast.Name) and c.func.value.id in groups:
                        continue              # a task group (``async with TaskGroup() as tg``) keeps and awaits it
                    if c.func.attr in own_names and self.e.resolve_call(c, fn).status == "unresolved":
                        continue              # an untyped receiver may be the project's own create_task
                res = self.e.resolve_call(arg, fn) if isinstance(arg, ast.Call) else None
                runs = [self.e.fns[q].base for q in sorted(res.targets) if q in self.e.fns] \
                    if res is not None and res.status == "proj" else []
                what = f"`{runs[0]}`" if runs else "the coroutine"
                out.append(Pattern(
                    "discarded-task", self.name(fn), fn.f.rel, c.lineno, "", PROPERTY["discarded-task"],
                    f"`{_text(c)}` at line {c.lineno} starts a task and drops it: nothing keeps the Task, so nothing "
                    f"awaits it, cancels it or reads its exception, the event loop holds it only weakly (it can be "
                    f"collected before it finishes), and {what} runs interleaved with whatever {fn.base} and its "
                    f"callers do next, in no promised order.",
                    tuple(r for r in runs if r != fn.base)))
        return out

    # -- reentrant protocol mutates shared resource ----------------------------------------------
    def reentrant_protocols(self) -> list[Pattern]:
        """A protocol/lifecycle method (``__iter__``/``__next__``/``__aiter__``/``__anext__``) that stores a
        shared ``self`` attribute with no re-entry guard: a second call while an instance is active re-enters and
        resets or duplicates the shared resource (the PyTorch DataLoader ``iter(loader)``-twice shape). A bare
        iterator that stores nothing, and a method that reads an active flag
        (``if self._active: raise``/``return``) before its stores, do not match. A hit is a place to look, not a
        bug."""
        out = []
        for fn in self.fns:
            if fn.kind != "method" or fn.node.name not in _REENTRANT_METHODS or fn.self_name is None:
                continue
            stores = [t for t, _v, _a in fn.attr_assigns
                      if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name)
                      and t.value.id == fn.self_name]
            if not stores:
                continue                                   # a bare iterator/lifecycle method: not this family
            state = ""
            keys, _ = self.e.state_keys(stores[0], fn)
            if keys:
                state = keys[0]
            if self._reentrant_guard(fn):
                continue                                   # guarded: refuses or returns while active
            t = stores[0]
            out.append(self.pat(
                "reentrant-protocol-mutates-shared-resource", fn, t.lineno, state,
                f"`{fn.base}` is a reentrant protocol method that resets shared state "
                f"(`{_text(t)}` at line {t.lineno}) with no re-entry guard: a second call while an "
                f"instance is active re-enters and resets or duplicates the resource."))
        return out

    def _reentrant_guard(self, fn: _Fn) -> bool:
        """An ``if`` in the method whose test reads a ``self`` active flag (``_active``/``_running``/...) and
        whose body exits (``raise``/``return``): the refuse half of the reentrant contract."""
        for n in _own(fn.node):
            if not isinstance(n, ast.If):
                continue
            if not any(isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name)
                       and x.value.id == fn.self_name and x.attr.lstrip("_") in _REENTRANT_FLAGS
                       for x in ast.walk(n.test)):
                continue
            if any(isinstance(s, (ast.Raise, ast.Return)) for s in n.body):
                return True
        return False

    # -- 9. stop without join -------------------------------------------------------------------
    def thread_entries(self) -> dict[str, str]:
        """Thread entry function -> where the thread comes from: a thread attribute's target, or the ``run`` of
        a project subclass of ``threading.Thread``."""
        out: dict[str, str] = {}
        for key, d in sorted(self.thread_attrs().items()):
            for q in sorted(d["targets"]):
                out.setdefault(q, f"the thread in {key} (started at {d['where']})")
        for c in sorted(self.e.classes):
            if self.thread_class(c):
                run = self.e.lookup(c, "run")
                if run and run in self.e.fns:
                    out.setdefault(run, f"the {c} thread")
        return out

    def thread_class(self, c: str) -> bool:
        return c in self.e.classes and any("threading.Thread" in self.e.classes[x].ext_bases for x in self.e.mro(c))

    def thread_code(self, q: str) -> tuple:
        """(entry lockset per function, parents, state -> [(function, line, locks held)]) of a thread entry."""
        cache = self.__dict__.setdefault("_thread_code", {})
        if q not in cache:
            entry, parent = self.an.closure(Context(f"patterns:stop:{q}", "thread", "threads", [q], []))
            uses: dict[str, list] = {}
            for g in entry:
                for a in self.e.fns[g].accs:
                    if not a.construction:
                        uses.setdefault(a.state, []).append((g, a.line, frozenset(entry[g] | a.held)))
            cache[q] = (entry, parent, uses)
        return cache[q]

    def signals(self, fn: _Fn, entries: dict[str, str]) -> list[tuple]:
        """(line, text, thread entries signalled) for each signal in ``fn`` (module docstring, stop-without-join)."""
        out = []
        for a in fn.accs:
            if a.rw != "write" or a.construction:
                continue
            if a.via == "set" or (a.via == "attribute" and self.bool_store(fn, a.line, a.state)):
                hit = sorted(q for q in entries if a.state in self.thread_code(q)[2]
                             and any(g != fn.q for g, _, _ in self.thread_code(q)[2][a.state]))
                if hit:
                    out.append((a.line, f"{a.state.rsplit('.', 1)[-1]} {'set' if a.via == 'set' else 'stored'}", hit))
        for c in _calls(fn.node):
            if not (isinstance(c.func, ast.Attribute) and c.func.attr == "stop"):
                continue
            hit = set()
            for t in self.e.types(c.func.value, fn):
                if self.thread_class(t):
                    for d in [t] + sorted(self.e.subclasses(t)):
                        run = self.e.lookup(d, "run")
                        if run in entries:
                            hit.add(run)
            for k in self.thread_keys(c.func.value, fn, self.thread_attrs()):
                hit |= set(self.thread_attrs()[k]["targets"]) & set(entries)
            if hit:
                out.append((c.lineno, f"`{_text(c)}`", sorted(hit)))
        return sorted(out)

    def bool_store(self, fn: _Fn, line: int, state: str) -> bool:
        for n in _own(fn.node):
            if isinstance(n, ast.Assign) and n.lineno == line and isinstance(n.value, ast.Constant) \
                    and isinstance(n.value.value, bool):
                if any(state in self.e.state_keys(t, fn)[0] for t in n.targets if isinstance(t, ast.Attribute)):
                    return True
        return False

    def emptied(self, fn: _Fn, line: int, state: str) -> str:
        """How a plain store or ``del`` at ``line`` of ``state`` tears it down, or ""."""
        for n in _own(fn.node):
            if getattr(n, "lineno", None) != line:
                continue
            if isinstance(n, ast.Delete) and any(state in self.e.state_keys(t, fn)[0]
                                                 for t in n.targets if isinstance(t, ast.Attribute)):
                return "deletes `{x}`"
            if isinstance(n, ast.Assign) and any(state in self.e.state_keys(t, fn)[0]
                                                 for t in n.targets if isinstance(t, ast.Attribute)):
                v = n.value
                if isinstance(v, ast.Constant) and v.value is None:
                    return "sets `{x}` to None"
                if isinstance(v, (ast.List, ast.Dict, ast.Set, ast.Tuple)) and not getattr(v, "elts", None) \
                        and not getattr(v, "keys", None):
                    return "empties `{x}`"
        return ""

    def teardowns(self, q: str, after: int, held: frozenset, depth: int = 0, seen=None) -> list[tuple]:
        """(function, line, state, how, locks held) for each teardown in ``q`` after line ``after`` (all of it
        for -1), and in the functions it calls there, ``depth`` calls deep at most 3."""
        seen = set() if seen is None else seen
        if q in seen or q not in self.e.fns or depth > 3:
            return []
        seen.add(q)
        fn = self.e.fns[q]
        out = []
        for a in fn.accs:
            if a.line <= after or a.rw != "write" or a.construction:
                continue
            how = "clears `{x}`" if a.via in _CLEARS else self.emptied(fn, a.line, a.state) \
                if a.via in ("attribute", "global") else ""
            if how:
                out.append((fn, a.line, a.state, how, frozenset(held | a.held)))
        for c in _calls(fn.node):
            if c.lineno > after and isinstance(c.func, ast.Attribute) and c.func.attr in _CLOSERS \
                    and isinstance(c.func.value, ast.Attribute):
                for k in self.e.state_keys(c.func.value, fn)[0]:
                    out.append((fn, c.lineno, k, f"calls `{{x}}.{c.func.attr}()`", frozenset(held | fn.line_locks.get(c.lineno, frozenset()))))
        for targets, line, h, status, text, _ in fn.calls:
            if line <= after or str(status).startswith(("arg:", "drain:")) or self.handoff(status):
                continue
            for t in targets:
                out += self.teardowns(t, -1, frozenset(held | h), depth + 1, seen)
        return out

    def joins_in(self, q: str, threads, after: int = -1) -> bool:
        """``q`` (after line ``after``), or a function it calls there, joins one of ``threads`` (entries), or a
        thread it cannot name (an unknown receiver): a join of some other thread does not count."""
        seen, work = {q}, [(q, after)]
        while work:
            g, lim = work.pop()
            fn = self.e.fns[g]
            for b in fn.blocking:
                if b["op"] != "join" or b["line"] <= lim or b.get("on") not in ("Thread", "?"):
                    continue
                joined = self.joined(b.get("_recv"), fn)
                if joined is None or joined & set(threads):
                    return True
            for targets, line, _, status, _, _ in fn.calls:
                if line <= lim or str(status).startswith(("arg:", "drain:")) or self.handoff(status):
                    continue
                for t in targets:
                    if t in self.e.fns and t not in seen:
                        seen.add(t)
                        work.append((t, -1))
        return False

    def joined(self, recv, fn: _Fn) -> set[str] | None:
        """The thread entries a joined receiver runs, or None when the receiver is not known."""
        if recv is None:
            return None
        out = set()
        for t in self.e.types(recv, fn):
            if self.thread_class(t):
                for d in [t] + sorted(self.e.subclasses(t)):
                    run = self.e.lookup(d, "run")
                    if run in self.e.fns:
                        out.add(run)
        for k in self.thread_keys(recv, fn, self.thread_attrs()):
            out |= set(self.thread_attrs()[k]["targets"])
        return out or None

    def callers(self, q: str) -> list[tuple]:
        out = []
        for fn in self.fns:
            for targets, line, held, status, text, _ in fn.calls:
                if q in targets and not str(status).startswith(("arg:", "drain:")) and not self.handoff(status):
                    out.append((fn, line))
        return out

    def stops_without_join(self) -> list[Pattern]:
        entries = self.thread_entries()
        if not entries:
            return []
        out, done = [], set()
        for fn in self.fns:
            sigs = self.signals(fn, entries)
            if not sigs:
                continue
            line, how, threads = sigs[0]
            if any(fn.q in self.thread_code(t)[0] for t in threads):
                continue                              # the stop runs on the thread itself
            if self.joins_in(fn.q, threads):
                continue
            # the stop itself after the signal, then its callers (two up) after the call of the stop
            regions = [(fn, line, [])]
            for p, pline in self.callers(fn.q):
                regions.append((p, pline, [f"{p.base} calls {fn.base} at line {pline}"]))
                for pp, ppline in self.callers(p.q):
                    regions.append((pp, ppline, [f"{pp.base} calls {p.base} at line {ppline}",
                                                 f"{p.base} calls {fn.base} at line {pline}"]))
            for where, after, chain in regions:
                if (where.q, after) in done or (where is not fn and self.joins_in(where.q, threads, after)):
                    continue
                if where is not fn and any(where.q in self.thread_code(t)[0] for t in threads):
                    continue
                hit = self.torn_use(where, after, threads, entries)
                if hit is None:
                    continue
                done.add((where.q, after))
                tfn, tline, state, thow, t, (g, gline, _) = hit
                site = f"{tfn.base} at line {tline}" if tfn is not where else f"line {tline}"
                lead = (f"{fn.base} signals {entries[t]} ({how} at line {line})" if where is fn else
                        f"{fn.base} signals {entries[t]} ({how} at line {line}), and {'; '.join(chain)}")
                out.append(self.pat(
                    "stop-without-join", where, after if where is not fn else line, state,
                    f"{lead}, but nothing joins that thread; after the signal {where.base} "
                    f"{thow.format(x=state.rsplit('.', 1)[-1])} ({site}), which the thread still uses ({self.e.fns[g].base} at "
                    f"line {gline}), so the thread can be inside that use when the state is torn down."))
        return out

    def torn_use(self, where: _Fn, after: int, threads: list[str], entries: dict) -> tuple | None:
        for tfn, tline, state, thow, held in self.teardowns(where.q, after, frozenset()):
            for t in threads:
                uses = self.thread_code(t)[2].get(state, [])
                unguarded = [u for u in uses if not (u[2] & held)]
                if unguarded:
                    return tfn, tline, state, thow, t, unguarded[0]
        return None

    # -- 10. a thread lock held across a suspension point -------------------------------------------
    def coroutine_like(self, fn: _Fn) -> str:
        """What ``fn`` is when it runs on an event loop and gives the loop away at its suspension points (a
        coroutine, an async generator, an ``__await__`` method, a ``@types.coroutine`` generator); "" for a
        plain function or a plain generator."""
        if fn.is_async:
            return "an async generator" if fn.is_gen else "a coroutine"
        if fn.is_gen and fn.node.name == "__await__":
            return "an __await__ method"
        if fn.is_gen and any(_last_name(x.func if isinstance(x, ast.Call) else x) in _COROUTINE_DECORATORS
                             for x in fn.node.decorator_list):
            return "a generator-based coroutine"
        return ""

    def suspensions(self, fn: _Fn) -> list[tuple]:
        """(position, line, what) for each point where a coroutine-like ``fn`` lets other tasks of its loop run:
        ``await``, ``async with``, ``async for``, ``yield``, ``yield from``."""
        if not self.coroutine_like(fn):
            return []
        out = []
        for n in _own(fn.node):
            what = ("await" if isinstance(n, ast.Await) else "async with" if isinstance(n, ast.AsyncWith) else
                    "async for" if isinstance(n, ast.AsyncFor) else "yield from" if isinstance(n, ast.YieldFrom)
                    else "yield" if isinstance(n, ast.Yield) else "")
            if what:
                out.append((_pos(n), n.lineno, what, n))
        return sorted(out, key=lambda x: x[:3])

    def awaited(self, n, fn: _Fn) -> list[str]:
        """The project functions a suspension point waits on: ``await f()``, ``yield from f().__await__()``."""
        v = getattr(n, "value", None)
        if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) and v.func.attr == "__await__":
            v = v.func.value
        if not isinstance(v, ast.Call):
            return []
        return sorted(t for t in self.e.resolve_call(v, fn).targets if t in self.e.fns)

    def thread_lock_value(self, v, fn, depth: int = 0) -> str:
        """How the value ``v`` is shown to be a *thread* lock (made by ``threading`` / ``_thread`` /
        ``multiprocessing``, directly or by a project function that returns one), or "": an asyncio (trio,
        anyio) lock -- the right primitive on a loop -- is made by none of those, and an unresolved value is not
        shown to be a lock."""
        if depth > 5 or v is None or fn is None:
            return ""
        if isinstance(v, ast.Call):
            en = self.e.ext_name(v.func, fn)
            root, last = en.split(".")[0], _last_name(v.func)
            if en and root in _THREAD_LIBS and en.rsplit(".", 1)[-1] in _THREAD_LOCK_MAKERS:
                return f"it is made by {_text(v)}"
            if not en and last in _THREAD_LOCK_MAKERS and isinstance(v.func, ast.Attribute) \
                    and "multiprocessing" in _text(v.func.value).lower():
                return f"it is made by {_text(v)}, a multiprocessing lock"
            for t in self.e.resolve_call(v, fn).targets:
                g = self.e.fns.get(t)
                for r in (g.returns if g is not None else ()):
                    how = self.thread_lock_value(r, g, depth + 1)
                    if how:
                        return f"it is made by {_text(v)}, which returns a lock that {how.removeprefix('it ')}"
            return ""
        if isinstance(v, (ast.Name, ast.Attribute)):
            for w, wfn in self.values_of(v, fn):
                how = self.thread_lock_value(w, wfn or fn, depth + 1)
                if how:
                    return how
        return ""

    def thread_lock(self, e, fn: _Fn) -> tuple | None:
        """(lock, how) when ``e`` names a shared thread lock (``thread_lock_value``); None otherwise. A local
        name stands for the attribute or global it is bound to (``lock = self._lock``); a lock made in the
        function protects nothing shared. An attribute whose receiver the index cannot type is matched by its
        name only when exactly one project attribute has that name (``logger._core.lock`` -> ``Core.lock``),
        and the evidence says so."""
        ids = self.e.lock_ids(e, fn)
        if not ids:
            return None
        if isinstance(e, ast.Name):
            b = self.e.binder(fn, e.id)
            if b is not None:
                for v in b.assigns.get(e.id, ()):
                    if isinstance(v, (ast.Name, ast.Attribute)):
                        hit = self.thread_lock(v, b)
                        if hit:
                            return hit
                return None
        how = self.thread_lock_value(e, fn)
        if how:
            return ids[0], how
        if ids[0].startswith("?") and isinstance(e, ast.Attribute) \
                and not (self.e.types(e.value, fn) & set(self.e.classes)):
            keys = sorted(k for k in self.attr_values() if k.rsplit(".", 1)[-1] == e.attr)
            if len(keys) == 1:
                for v, vfn in self.attr_values()[keys[0]]:
                    how = self.thread_lock_value(v, vfn, 1)
                    if how:
                        return keys[0], (f"{how}; `{_text(e)}` is matched by its name, {keys[0]} being the only "
                                         f"project attribute named {e.attr}")
        return None

    @staticmethod
    def is_contextmanager(g: _Fn) -> bool:
        return g.is_gen and not g.is_async and any(
            _last_name(x.func if isinstance(x, ast.Call) else x) == "contextmanager" for x in g.node.decorator_list)

    def with_helpers(self, w: ast.With, fn: _Fn) -> list[tuple]:
        """(item expression, project ``@contextmanager`` function) for each item of ``w`` that calls one."""
        out = []
        for it in w.items:
            if isinstance(it.context_expr, ast.Call):
                for t in self.e.resolve_call(it.context_expr, fn).targets:
                    g = self.e.fns.get(t)
                    if g is not None and self.is_contextmanager(g):
                        out.append((it.context_expr, g))
        return out

    def lock_spans(self, fn: _Fn, depth: int = 0) -> list[tuple]:
        """(lock, how, site line, site text, start, end) for each region of ``fn``'s own body where it holds a
        thread lock: the body of a ``with`` on the lock; from a blocking ``acquire()`` to the next ``release()``
        of the lock after it (or the end of the function); and the body of a ``with`` on a project
        ``@contextmanager`` that holds a thread lock across its ``yield`` (two helpers deep)."""
        cache = self.__dict__.setdefault("_lock_spans", {})
        if fn.q in cache:
            return cache[fn.q]
        cache[fn.q] = []                              # a helper that uses itself reads nothing
        releases: dict[str, list] = {}
        for n in _own(fn.node):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) \
                    and n.func.attr in ("release", "release_lock"):
                hit = self.thread_lock(n.func.value, fn)
                if hit:
                    releases.setdefault(hit[0], []).append(_pos(n))
        out = []
        for n in _own(fn.node):
            if isinstance(n, ast.With) and n.body:
                start, end = _pos(n.body[0]), _end(n.body[-1])
                for it in n.items:
                    hit = self.thread_lock(it.context_expr, fn)
                    if hit:
                        out.append((hit[0], hit[1], n.lineno, f"with {_text(it.context_expr)}", start, end))
                if depth < 2:
                    for x, g in self.with_helpers(n, fn):
                        for key, how, gline, gtext in self.yield_locks(g, depth + 1):
                            out.append((key, how, n.lineno, f"with {_text(x)}, and {g.base} holds {key} across its "
                                                            f"yield ({gtext} at line {gline})", start, end))
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) \
                    and n.func.attr in ("acquire", "acquire_lock") and not _Walk._is_try(n):
                hit = self.thread_lock(n.func.value, fn)
                if hit:
                    after = [p for p in releases.get(hit[0], []) if p > _end(n)]
                    out.append((hit[0], hit[1], n.lineno, _text(n), _end(n), min(after) if after else _end(fn.node)))
        cache[fn.q] = out
        return out

    def yield_locks(self, g: _Fn, depth: int) -> list[tuple]:
        """(lock, how, site line, site text) for each thread lock a ``@contextmanager`` holds at a ``yield``."""
        ys = [_pos(n) for n in _own(g.node) if isinstance(n, (ast.Yield, ast.YieldFrom))]
        out, seen = [], set()
        for key, how, line, text, start, end in self.lock_spans(g, depth):
            if key not in seen and any(start <= y <= end for y in ys):
                seen.add(key)
                out.append((key, how, line, text))
        return out

    def lock_takers(self) -> dict[str, list[str]]:
        """thread lock -> the functions that hold it somewhere (``lock_spans``)."""
        if "_lock_takers" not in self.__dict__:
            out: dict[str, list[str]] = {}
            for fn in self.fns:
                for key in sorted({s[0] for s in self.lock_spans(fn)}):
                    out.setdefault(key, []).append(fn.q)
            self.__dict__["_lock_takers"] = out
        return self.__dict__["_lock_takers"]

    def sync_locks_across_await(self) -> list[Pattern]:
        out = []
        for fn in self.fns:
            sus = self.suspensions(fn)
            if not sus:
                continue
            done = set()
            for key, how, line, text, start, end in self.lock_spans(fn):
                inside = [s for s in sus if start <= s[0] <= end]
                if key in done or not inside:
                    continue
                done.add(key)
                _, sline, what, _ = inside[0]
                others = [self.e.fns[q].base for q in self.lock_takers().get(key, []) if q != fn.q]
                waited = [self.e.fns[q].base for q in sorted({t for s in inside for t in self.awaited(s[3], fn)})
                          if q != fn.q]
                tail = (f"; {key} is also taken by {', '.join(others[:8])}{', ...' if len(others) > 8 else ''}"
                        if others else "")
                if waited:
                    tail += (f"; while holding it, it waits on {', '.join(waited[:8])}"
                             f"{', ...' if len(waited) > 8 else ''}")
                out.append(Pattern(
                    "sync-lock-across-await", self.name(fn), fn.f.rel, line, key, PROPERTY["sync-lock-across-await"],
                    f"{fn.base} is {self.coroutine_like(fn)} and holds the thread lock {key} ({text} at line {line}; "
                    f"{how}) across `{what}` at line {sline}: while it is suspended the event loop runs other tasks on "
                    f"the same OS thread, and one that then takes {key} blocks that thread, so the holder never "
                    f"resumes to release it and the loop deadlocks{tail}.",
                    tuple(others + [w for w in waited if w not in others])))
        return out

    # -- 11. a thread-local flag held across a suspension point ---------------------------------------
    def thread_local(self, e, fn: _Fn) -> str:
        """The state item (``module.Class.attr`` or a module global) of a ``threading.local()`` object that
        ``e`` names, or ""."""
        if not isinstance(e, (ast.Name, ast.Attribute)) or fn is None:
            return ""
        for v, vfn in self.values_of(e, fn):
            if isinstance(v, ast.Call) and self.e.ext_name(v.func, vfn or fn) in _THREAD_LOCAL:
                keys = self.e.state_keys(e, fn)[0]
                if not keys and isinstance(e, ast.Name):
                    r = self.e.ref(e.id, fn)
                    keys = [r[1]] if r and r[0] == "global" else []
                return keys[0] if keys else ""
        return ""

    def local_stores(self, fn: _Fn) -> list[tuple]:
        """(position, line, thread-local item, attribute) for each store into (or ``del`` of) an attribute of a
        thread-local object in ``fn``'s own body (``self._local.busy = True``, ``setattr(_tls, "busy", 1)``)."""
        out = []
        for n in _own(fn.node):
            targets = []
            if isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
                targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            elif isinstance(n, ast.Delete):
                targets = n.targets
            for t in targets:
                if isinstance(t, ast.Attribute):
                    k = self.thread_local(t.value, fn)
                    if k:
                        out.append((_pos(n), n.lineno, k, t.attr))
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("setattr", "delattr") \
                    and len(n.args) >= 2 and isinstance(n.args[1], ast.Constant):
                k = self.thread_local(n.args[0], fn)
                if k:
                    out.append((_pos(n), n.lineno, k, str(n.args[1].value)))
        return sorted(out)

    @staticmethod
    def straddles(stores: list[tuple], pos) -> list[tuple]:
        """(item, attribute, set line, reset line) for each thread-local attribute stored before ``pos`` and
        stored again after it."""
        out = []
        for _, sl, k, a in [s for s in stores if s[0] < pos]:
            after = [s for s in stores if s[0] > pos and (s[2], s[3]) == (k, a)]
            if after and not any(o[:2] == (k, a) for o in out):
                out.append((k, a, sl, after[0][1]))
        return out

    def local_helpers(self, g: _Fn) -> list[tuple]:
        """(item, attribute, set line, reset line) for each thread-local attribute a ``@contextmanager`` sets
        before its ``yield`` and resets after it."""
        stores = self.local_stores(g)
        out = []
        for n in _own(g.node):
            if isinstance(n, (ast.Yield, ast.YieldFrom)):
                out += [x for x in self.straddles(stores, _pos(n)) if x not in out]
        return out

    def local_users(self, key: str) -> list[str]:
        """Functions that touch the thread-local item ``key``, or use a ``@contextmanager`` that does."""
        cache = self.__dict__.setdefault("_local_users", {})
        if key not in cache:
            last = key.rsplit(".", 1)[-1]
            direct = set()
            for fn in self.fns:
                for n in _own(fn.node):
                    if isinstance(n, (ast.Name, ast.Attribute)) and _last_name(n) == last \
                            and self.thread_local(n, fn) == key:
                        direct.add(fn.q)
                        break
            via = set()
            for fn in self.fns:
                for n in _own(fn.node):
                    if isinstance(n, ast.With) and any(g.q in direct for _, g in self.with_helpers(n, fn)):
                        via.add(fn.q)
                        break
            cache[key] = sorted(direct | via)
        return cache[key]

    def thread_locals_across_await(self) -> list[Pattern]:
        out = []
        for fn in self.fns:
            sus = self.suspensions(fn)
            if not sus:
                continue
            hits = []                                    # (line, item, attribute, how, suspension line, what)
            stores = self.local_stores(fn)
            for pos, sline, what, _ in sus:
                for k, a, setl, resetl in self.straddles(stores, pos):
                    hits.append((setl, k, a, f"sets it at line {setl} and resets it at line {resetl}", sline, what))
            for n in _own(fn.node):
                if not isinstance(n, ast.With) or not n.body:
                    continue
                inside = [s for s in sus if _pos(n.body[0]) <= s[0] <= _end(n.body[-1])]
                if not inside:
                    continue
                for x, g in self.with_helpers(n, fn):
                    for k, a, setl, resetl in self.local_helpers(g):
                        hits.append((n.lineno, k, a, f"enters `with {_text(x)}` at line {n.lineno}, and {g.base} sets "
                                                     f"it at line {setl} before its yield and resets it at line "
                                                     f"{resetl} after", inside[0][1], inside[0][2]))
            done = set()
            for line, k, a, how, sline, what in sorted(hits, key=lambda h: (h[4], h[0], h[1], h[2])):
                if (k, a) in done:
                    continue
                done.add((k, a))
                others = [self.e.fns[q].base for q in self.local_users(k) if q != fn.q]
                tail = (f"; {k} is also used by {', '.join(others[:8])}{', ...' if len(others) > 8 else ''}"
                        if others else "")
                out.append(Pattern(
                    "thread-local-across-await", self.name(fn), fn.f.rel, line, k,
                    PROPERTY["thread-local-across-await"],
                    f"{fn.base} is {self.coroutine_like(fn)} and holds the thread-local flag {k}.{a} set across "
                    f"`{what}` at line {sline} (it {how}): every task of the event loop runs on the same OS thread "
                    f"and so shares that thread's local, and a task that runs while this one is suspended sees "
                    f"the flag set as if it were its own{tail}.", tuple(others)))
        return out


def claims_thread_safety(text: str) -> str:
    """The first sentence of ``text`` that claims thread safety without negating it, or ""."""
    for sent in re.split(r"(?<=[.!?])\s+|\n\s*\n", text or ""):
        m = THREAD_SAFE_CLAIM.search(sent)
        if m and not _NEGATION.search(sent[:m.start()]):
            return " ".join(sent.split())[:160]
    return ""


def _owner(e, fn: _Fn) -> str:
    while fn.outer is not None and fn.outer in e.fns:
        fn = e.fns[fn.outer]
    return fn.cls or fn.f.dotted


def thread_safety_intent(an) -> dict[str, str]:
    """Owner (class, or module for module-level code) -> the first reason it shows thread-safety intent
    (module docstring, "Thread-safety intent"). ``an`` is the concurrency layer's ``_Analysis``."""
    cached = getattr(an, "_thread_safety_intent", None)
    if cached is not None:
        return cached
    e = an.e
    out: dict[str, str] = {}

    def add(owner, why):
        out.setdefault(owner, why)

    def sync_value(v, fn, f) -> str:
        """The stdlib lock or sync primitive ``v`` constructs (resolved through the imports), or ""."""
        if isinstance(v, ast.Call) and _last_name(v.func) in _SYNC_MAKERS:
            r = e.expr_ref(v.func, fn, f)
            if r and r[0] in ("ext", "builtin"):
                return r[1]
        return ""
    for fn in sorted(e.fns.values(), key=lambda f: f.q):
        owner = _owner(e, fn)
        for lock, line, *_ in fn.acquires:
            add(owner, f"{fn.base} takes {lock} at line {line}")
            break
        for _, value, _ in fn.attr_assigns:
            made = sync_value(value, fn, fn.f)
            if made:
                add(owner, f"{fn.base} stores a {made}() in an attribute")
        for kind, model, targets, c, via, note in fn.starts:
            add(owner, f"{fn.base} starts a {kind} context ({via}) at line {c.lineno}")
    for c in an.contexts() if not getattr(an, "_ctxs", None) else an._ctxs:
        if c.kind == "caller":
            continue
        for ev in c.evidence:
            m = re.search(r" in ([^\s()]+)\)$", ev)
            if m and m.group(1) in e.fns:
                add(_owner(e, e.fns[m.group(1)]), f"{m.group(1)} starts the {c.kind} context {c.id}")
    for cls in sorted(e.classes.values(), key=lambda c: c.q):
        if "threading.Thread" in cls.ext_bases:
            add(cls.q, "it subclasses threading.Thread")
        for name, value, _ in cls.class_values:
            made = sync_value(value, None, cls.f)
            if made:
                add(cls.q, f"its class attribute {name} is a {made}()")
        claim = claims_thread_safety(ast.get_docstring(cls.node) or "")
        if claim:
            add(cls.q, f"its docstring claims: \"{claim}\" (a claim to test)")
    for f in e.files.values():
        for name, values in f.module_assigns.items():
            for v in values:
                made = sync_value(v, None, f) if v is not None else ""
                if made:
                    add(f.dotted, f"the module global {name} is a {made}()")
    for fn in sorted(e.fns.values(), key=lambda f: f.q):
        claim = claims_thread_safety(ast.get_docstring(fn.node) or "") if not isinstance(fn.node, ast.Lambda) else ""
        if claim:
            add(_owner(e, fn), f"the docstring of {fn.base} claims: \"{claim}\" (a claim to test)")
    try:
        an._thread_safety_intent = out
    except AttributeError:
        pass
    return out


def intent_of(e, owner: str, intent: dict[str, str]) -> str:
    """The reason ``owner`` (a class, with its project bases and subclasses, or a module) shows thread-safety
    intent, or ""."""
    if owner in intent:
        return intent[owner]
    if owner in e.classes:
        for c in list(e.mro(owner)) + sorted(e.subclasses(owner)):
            if c in intent:
                return f"{c}: {intent[c]}"
    return ""


def _non_blocking(call, lc=None) -> bool:
    """The acquisition cannot block: ``acquire(False)``, ``acquire(0)``, ``acquire(blocking=False)``. A mark
    from the concurrency layer (a third element of its lock call: a bool, or a dict/str naming a try-lock)
    wins when present."""
    if lc is not None and len(lc) > 2:
        mark = lc[2]
        if isinstance(mark, bool):
            return mark
        if isinstance(mark, dict):
            return bool(mark.get("try") or mark.get("try_lock") or mark.get("non_blocking"))
        if isinstance(mark, str):
            return mark in ("try", "try-lock", "trylock", "non-blocking")
    if isinstance(call, ast.Await):
        call = call.value
    if not isinstance(call, ast.Call):
        return False
    for k in call.keywords:
        if k.arg == "blocking":
            return isinstance(k.value, ast.Constant) and k.value.value in (False, 0)
    return bool(call.args) and isinstance(call.args[0], ast.Constant) and call.args[0].value in (False, 0) \
        and call.args[0].value is not None

def _sccs(graph: dict[str, set[str]]) -> list[list[str]]:
    index, low, on, stack, out, n = {}, {}, set(), [], [], [0]

    def strong(v):
        index[v] = low[v] = n[0]
        n[0] += 1
        stack.append(v)
        on.add(v)
        for w in sorted(graph[v]):
            if w not in index:
                strong(w)
                low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp = []
            while True:
                w = stack.pop()
                on.discard(w)
                comp.append(w)
                if w == v:
                    break
            out.append(sorted(comp))

    for v in sorted(graph):
        if v not in index:
            strong(v)
    return sorted(out)


def _a_cycle(graph: dict[str, set[str]], comp: list[str]) -> list[str]:
    """A shortest cycle through the first lock of a strongly connected component."""
    start, members = comp[0], set(comp)
    prev = {start: None}
    frontier = [start]
    while frontier:
        nxt = []
        for v in frontier:
            for w in sorted(graph[v] & members):
                if w == start:
                    path = [v]
                    while prev[path[-1]] is not None:
                        path.append(prev[path[-1]])
                    return list(reversed(path))
                if w not in prev:
                    prev[w] = v
                    nxt.append(w)
        frontier = nxt
    return comp


# ----------------------------------------------------------------------------- the init track
# Three lifecycle-initialisation shapes, Python only, each a location and
# a property for the ``init`` track of ``propose_slices``, never a verdict. Per class, from its AST: ``writes(m)``
# (``self.f =``, ``+=``, subscript stores, and through ``self.g()`` calls within the class, transitively) and
# ``reads(m)`` (``self.f`` loads).
#   R1 variant-entry gap: two entries (methods other than __init__ writing at least two of __init__'s fields), one
#      named as the other plus ``_suffix``; the fields one and __init__ set, the other does not, and a third method reads.
#   R2 zero default used as a divisor: __init__ sets ``f = 0``, another method divides by ``self.f``, and a method other
#      than __init__ assigns it. A division does not count when it is guarded (inside an if/while/conditional
#      whose test reads ``self.f``, on its true side, or a later operand of an ``and`` an earlier one of which reads
#      it), when it is a ``%`` on a string (formatting), or when an earlier top-level statement of the function
#      assigns ``self.f``.
#   R3 change-suppressing cache: a method compares ``self.f`` with == or != (directly, or through a ``for`` target whose
#      iterable reads only ``self.f``, or the matching position of a ``zip``) and assigns it; __init__ sets it.

INIT_SIGNALS = {"R1": "init:variant-entry-gap", "R2": "init:zero-default-divisor",
                "R3": "init:change-suppressing-cache"}
INIT_PROPERTY = {"R1": "sequential invariant", "R2": "sequential invariant", "R3": "cache coherence"}
INIT_ORDER = ("R2", "R3", "R1")


def _self_field(n) -> str | None:
    if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "self":
        return n.attr
    return None


def _stored_fields(t) -> set[str]:
    while isinstance(t, ast.Subscript):
        t = t.value
    if isinstance(t, (ast.Tuple, ast.List)):
        return set().union(*(_stored_fields(e) for e in t.elts)) if t.elts else set()
    f = _self_field(t)
    return {f} if f else set()


def _reads_field(node, f: str) -> bool:
    return any(_self_field(x) == f for x in ast.walk(node))


def _open_division(fn, n: ast.BinOp, f: str) -> bool:
    """Whether the division ``n`` by ``self.f`` in ``fn`` can divide by the default: not a ``%`` on a string,
    not under a test of ``self.f`` (its true side), and not after a top-level statement of ``fn`` assigning it."""
    if isinstance(n.op, ast.Mod) and isinstance(n.left, (ast.Constant, ast.JoinedStr)) \
            and isinstance(getattr(n.left, "value", ""), str):
        return False
    par = {c: p for p in ast.walk(fn) for c in ast.iter_child_nodes(p)}
    child, k = n, par.get(n)
    while k is not None:
        if isinstance(k, (ast.If, ast.While, ast.IfExp)) and _reads_field(k.test, f) \
                and child in (k.body if isinstance(k.body, list) else [k.body]):
            return False
        if isinstance(k, ast.BoolOp) and isinstance(k.op, ast.And) and child in k.values \
                and any(_reads_field(v, f) for v in k.values[:k.values.index(child)]):
            return False
        child, k = k, par.get(k)
    top = next((st for st in fn.body if any(x is n for x in ast.walk(st))), None)
    before = fn.body[:fn.body.index(top)] if top is not None else []
    return not any(isinstance(st, ast.Assign) and any(_self_field(t) == f for t in st.targets) for st in before)


class _InitClass:
    def __init__(self, node: ast.ClassDef):
        self.methods = {n.name: n for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        self.dw, self.reads, self.calls, self.zero, self.divs, self.cmp = {}, {}, {}, set(), {}, {}
        for m, fn in self.methods.items():
            w, r, c, alias = set(), set(), set(), {}
            for n in ast.walk(fn):
                if isinstance(n, ast.For) and isinstance(n.iter, ast.Call) and isinstance(n.iter.func, ast.Name) \
                        and n.iter.func.id == "zip" and isinstance(n.target, ast.Tuple):
                    for x, arg in zip(n.target.elts, n.iter.args):
                        if isinstance(x, ast.Name) and (f := _self_field(arg)):
                            alias[x.id] = f
                elif isinstance(n, ast.For):
                    fs = {f for x in ast.walk(n.iter) if (f := _self_field(x))}
                    if len(fs) == 1:
                        for x in ast.walk(n.target):
                            if isinstance(x, ast.Name):
                                alias[x.id] = next(iter(fs))
            for n in ast.walk(fn):
                if isinstance(n, ast.Assign):
                    for t in n.targets:
                        w |= _stored_fields(t)
                    if m == "__init__" and isinstance(n.value, ast.Constant) and n.value.value == 0 \
                            and not isinstance(n.value.value, bool):
                        self.zero |= {f for t in n.targets if (f := _self_field(t))}
                elif isinstance(n, (ast.AugAssign, ast.AnnAssign)) and n.target is not None:
                    w |= _stored_fields(n.target)
                elif isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load) and (f := _self_field(n)):
                    r.add(f)
                if isinstance(n, ast.Call) and (g := _self_field(n.func)) and g in self.methods:
                    c.add(g)
                if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.Div, ast.FloorDiv, ast.Mod)) \
                        and (f := _self_field(n.right)) and _open_division(fn, n, f):
                    self.divs.setdefault(f, set()).add(m)
                if isinstance(n, ast.Compare) and any(isinstance(o, (ast.Eq, ast.NotEq)) for o in n.ops):
                    for e in [n.left, *n.comparators]:
                        if (f := _self_field(e)) or (isinstance(e, ast.Name) and (f := alias.get(e.id))):
                            self.cmp.setdefault(m, set()).add(f)
            self.dw[m], self.reads[m], self.calls[m] = w, r - c, c

    def writes(self, m: str, seen: set | None = None) -> set[str]:
        seen = set() if seen is None else seen
        if m in seen or m not in self.methods:
            return set()
        seen.add(m)
        out = set(self.dw[m])
        for g in self.calls[m]:
            out |= self.writes(g, seen)
        return out

    def readers(self, f: str, besides=()) -> list[str]:
        return sorted(m for m in self.methods if f in self.reads[m] and m not in besides)


class _PythonInitFacts:
    """The Python fact provider: the init-track rules read ONLY this surface, never AST.

    The provider contract the Java, Node and Go providers implement over their own parses:
    ``methods`` (name -> def line), ``initializer`` (the initializer's method name), ``writes(m)``
    (fields set by m, transitively through intra-class calls), ``direct_writes(m)`` (fields m itself
    sets), ``readers(f, besides)`` (methods reading f), ``zero`` (fields the initializer defaults
    to 0), ``divs`` (field -> dividing methods), ``cmp`` (method -> compared fields). ``_InitClass``
    keeps its AST surface for its kept-script reader (``tools/dev/i3b/selector_count.py``)."""

    initializer = "__init__"

    def __init__(self, c: _InitClass):
        self.methods = {m: n.lineno for m, n in c.methods.items()}
        self._c = c

    def writes(self, m: str) -> set[str]:
        return self._c.writes(m)

    def direct_writes(self, m: str) -> set[str]:
        return set(self._c.dw.get(m, ()))

    def readers(self, f: str, besides=()) -> list[str]:
        return self._c.readers(f, besides)

    @property
    def zero(self) -> set[str]:
        return self._c.zero

    @property
    def divs(self) -> dict[str, set[str]]:
        return self._c.divs

    @property
    def cmp(self) -> dict[str, set[str]]:
        return self._c.cmp


def _init_provider(index: CodeIndex, sym):
    """One class's init facts, or None (provider selection by index language)."""
    lang = getattr(index, "language", "python")
    if lang == "python":
        try:
            tree = index.source_ast(sym.file)
        except SyntaxError:
            return None
        node = next((n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.lineno == sym.start), None)
        return _PythonInitFacts(_InitClass(node)) if node is not None else None
    provider = INIT_PROVIDERS.get(lang)
    if provider is None:
        return None
    return provider(index.source_text(sym.file), sym.start, sym.name.rsplit(".", 1)[-1],
                      sym.file)


def _init_rule_candidates(c, cls: str, file: str) -> list[dict]:
    """R1/R2/R3 over a fact provider: no AST here (``test_v2_init_seam.py`` proves it with a
    synthetic provider). ``cls`` is the dotted class name, ``file`` its rel path."""
    out = []
    init_name = c.initializer
    q = lambda m: f"{cls}.{m}"                                  # noqa: E731
    init = c.writes(init_name)
    W = {m: c.writes(m) for m in c.methods}
    entries = [m for m in c.methods if m != init_name and len(W[m] & init) >= 2]
    for a in entries:
        for b in entries:
            if a == b or not (W[a] & W[b]) or not (a.startswith(b + "_") or b.startswith(a + "_")):
                continue
            fields = sorted(f for f in (W[a] - W[b]) & init if c.readers(f, (a, b, init_name)))
            if fields:
                rd = sorted({r for f in fields for r in c.readers(f, (a, b, init_name))})
                out.append({"rule": "R1", "class": cls, "fields": fields,
                            "state": [f"{cls}.{f}" for f in fields], "functions": [q(a), q(b)],
                            "readers": [q(r) for r in rd], "file": file, "line": c.methods[b],
                            "evidence": f"{b} re-establishes {cls.rsplit('.', 1)[-1]} as its variant {a} "
                                        f"does, but does not set {', '.join(fields)}, which {a} and {init_name} set "
                                        f"and {', '.join(rd[:3])} read"})
    for f in sorted(c.zero):
        setters = sorted(m for m in c.methods if m != init_name and f in c.direct_writes(m))
        dividers = sorted(m for m in c.divs.get(f, ()) if m != init_name)
        if setters and dividers:
            out.append({"rule": "R2", "class": cls, "fields": [f], "state": [f"{cls}.{f}"],
                        "functions": sorted(q(m) for m in set(dividers) | set(setters)),
                        "readers": [q(r) for r in c.readers(f, (init_name,))], "file": file,
                        "line": c.methods[dividers[0]],
                        "evidence": f"{init_name} sets {f} to 0 and {', '.join(dividers)} divides by it; until "
                                    f"{' or '.join(setters)} runs, that division is by zero"})
    for m in sorted(c.cmp):
        for f in sorted(c.cmp[m] & c.direct_writes(m) & init):
            if m != init_name:
                out.append({"rule": "R3", "class": cls, "fields": [f], "state": [f"{cls}.{f}"],
                            "functions": [q(m)], "readers": [q(r) for r in c.readers(f, (init_name,))],
                            "file": file, "line": c.methods[m],
                            "evidence": f"{m} compares {f} with a new value and stores it, so the value "
                                        f"{init_name} gives {f} can suppress the first real update (after a "
                                        f"restart, the device may not hold it)"})
    return out


def init_candidates(index: CodeIndex) -> list[dict]:
    """The init track's candidates (the rules above): ``{rule, signal, property, class, state, fields, functions,
    readers, file, line, evidence}``, in the track's fixed order (R2, R3, R1; then more readers first; then name).
    Python, Java, Node and Go: an index of another language gives none (no Lean provider yet)."""
    out = []
    for sym in sorted((s for s in index.symbols.values() if s.kind == "class"), key=lambda s: s.name):
        c = _init_provider(index, sym)
        if c is None or c.initializer not in c.methods:
            continue
        out.extend(_init_rule_candidates(c, sym.name, sym.file))
    for x in out:
        x["signal"], x["property"] = INIT_SIGNALS[x["rule"]], INIT_PROPERTY[x["rule"]]
    return sorted(out, key=lambda x: (INIT_ORDER.index(x["rule"]), -len(x["readers"]), x["state"][0]))
