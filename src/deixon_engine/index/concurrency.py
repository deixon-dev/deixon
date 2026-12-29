"""Static concurrency facts for Python: where concurrent execution starts, what each start can
reach, which shared state it touches under which locks, where CPython with the GIL can switch
threads, and the race candidates and sharing questions that follow.

**Strictly static.** The user's code is read with ``ast`` and compiled with ``compile(source,
filename, "exec")`` so ``dis`` can read each function's bytecode; compiling does not run the
code. Nothing is imported or executed. This layer sits beside the code index
(``index/python.py``) and takes a ``CodeIndex`` for the file list and module names.

The rules, listed so a reader can check a fact by hand:

- **Execution contexts.** ``threading.Thread(target=f)``, ``threading.Timer(t, f)``,
  ``_thread.start_new_thread(f, …)``, ``x.submit(f)``, ``x.map(f, …)`` (only when ``f`` is a
  project function), ``loop.run_in_executor(e, f)``, ``asyncio.to_thread(f)``, a subclass of
  ``threading.Thread`` (its ``run``), and such a subclass's ``threading.Thread.__init__(self, target=f)`` /
  ``super().__init__(target=f)`` are *thread* contexts, and so is a call of a local name bound to
  ``threading.Thread`` / ``threading.Timer`` (directly, through another local, or on one branch of an ``if``
  expression or an ``or``: ``Task = Process if process else Thread``). A project function that passes its own
  parameter to one of those (``def spawn(self, func): Thread(target=func)``) is a *spawner*; a call
  of it is a context of the same kind, resolved through the receiver's inferred class, or, when
  that is unknown, by method name if every project method of that name is a spawner (said so in
  the context's note). *A stored factory* (``self.create_thread_fc(self.__receiver_loop)``): a call of a callable stored on an object (no project callee) whose every candidate -- the
  values stored into that attribute anywhere, followed through ``a or b`` / ``a if c else b`` and through a parameter
  stored there to what resolved project call sites pass (a parameter's default where a site omits it), a name a
  project star import binds included -- is a spawner of one kind, model and pool, starting one argument, is a start
  of that kind (``evidence`` "<attribute> -> <spawner>() in <function>"; the note lists the candidates and the
  parameters no project site passes, assumed to do the same). A lambda, a ``partial``, a call's result or a library
  callable stored there, or a candidate that is no spawner, gives no context. *Class-bound factories*
  (``self._start_task(target=self._loop, args=(handler,))``): a ``threading.Thread(*args,
  **kwargs)`` given the function's own ``*args`` / ``**kwargs`` makes the function a spawner of its callers'
  ``target=`` (``fwd_starts``); and a call ``x.attr(...)`` with no project callee, ``x`` typed as a project class, no
  code storing ``attr`` on an instance, is a start for each class of ``x``'s family (bases and subclasses) whose body
  binds ``attr`` (also inside a class-body ``if`` / ``try``; ``staticmethod(...)`` unwrapped) to ``threading.Thread``
  or to a project spawner (a bare function's target position moved by the ``self`` an instance call passes): each
  binding is its own subclass's (``evidence`` "<attribute> -> <class>.<attribute>() in <function>"), and a binding to
  anything else adds nothing for that class. The process bindings of such calls (``multiprocessing.Process(*args,
  **kwargs)``, ``_start_task = multiprocessing.Process``, ``self._mp_context.Process``) are process contexts
  (``process_sharing.py``, "Class-bound factories"). *Decorator starts* (``@thread.spawn(daemon=True,
  name='task_scheduler') def task_scheduler_loop(context)``): a decorated function whose decorator returns a wrapper
  that, called, starts a thread running it (``_deco_starts``; the decorator expression is applied to the function
  and the wrapper it returns is run with unknown arguments by a small evaluator over function objects -- closures,
  parameters, ``*args`` tuples, locals, ``a or b``, up to eight project calls deep; nothing is run): a
  ``threading.Thread(target=...)`` or another thread start the walk records, or a project spawner, whose target
  is the function (a closure variable bound to it, a ``partial`` of it, or a lambda or nested function calling
  it), also inside a project function the wrapper calls with it (``launcher(function, ...)`` where ``launcher``
  was bound to ``launch_thread`` by ``function_handler(launch_thread, decorate, ...)``). Every call of the
  decorated name is then a start of that kind (``evidence`` "<file:line> (@<decorator> -> <start> in <caller>)"),
  never a call edge (``closure`` skips it), and the function is no caller entry. A ``Process(target=...)`` found
  the same way is a process context (``process_sharing.py``, "Decorator starts"); its function is no caller entry either. A decorator whose
  wrapper calls the function itself, or starts something else, adds nothing. For decorator names only, ``from pkg
  import spawn`` where ``pkg/spawn.py`` exists and ``pkg/__init__.py`` binds ``spawn`` names that binding
  (Python's rule; the code index reads the submodule). Functions passed to ``rawlink``, ``add_done_callback``, ``add_listener``,
  ``atexit.register``, ``signal.signal`` or a ``watch=`` / ``callback=`` keyword are *callback*
  contexts. ``create_task`` / ``ensure_future`` / ``gather`` / ``run_coroutine_threadsafe`` /
  ``asyncio.run`` start *async-task* contexts (model ``asyncio``); ``gevent.spawn*``,
  ``eventlet.spawn*`` and ``Greenlet(f)`` start *greenlet* contexts (model ``gevent`` /
  ``eventlet``). Every public function and method (its name and its class's name not starting
  with ``_``; dunders count) is an entry of the one *caller* context: the user's threads may call
  it, unless it is the entry of a thread, greenlet or async task (that body runs on its own context). Contexts with the same kind, model and entries are one context with several evidence sites.
  ``multiprocessing.Process`` is not a context: a process shares no Python objects (it is a *process*
  context of its own, kept apart; see "Processes" below).
  *A thread running one asyncio loop* (e.g. a server's control socket served on its own thread): a thread
  context follows the coroutine its code hands to ``asyncio.run`` (``run_args``) and the callbacks a server on that
  loop dispatches (``asyncio.start_server(cb)`` / ``start_unix_server(cb)``, ``loop_cbs``), so they run on the thread.
  The async-task context ``asyncio.run`` started is dropped when only thread contexts reach the functions that start
  it (the thread's note says so); a library loop context ``loop:<key>`` whose every store binds ``asyncio.
  get_running_loop()`` / ``get_event_loop()`` in code only such threads reach is that thread's loop (its callbacks
  join the thread's entries, its hand-offs name the thread); a task started (``create_task`` ...) only in code that
  one such thread alone reaches runs on its loop (see "One event loop"). ``asyncio.run`` from code the caller context
  reaches keeps its async-task context, as before. *At-fork callbacks*: ``os.register_at_fork(before=,
  after_in_parent=, after_in_child=)`` callbacks (also registered in module-level code) run inside ``os.fork()``: every
  fork call site in the project is a call edge to each of them (no fork site: unreached, as before).
  *A thread running a library loop* (e.g. an ``EventLoopThread`` class): code only
  thread contexts reach that calls ``X.run_forever()`` / ``X.run_until_complete(...)`` on a library loop ``X`` (loop key
  ``K``, the receiver's state key) runs that loop on those threads. The library loop context ``loop:K``
  (``call_soon_threadsafe`` ...) joins them, and so does an async-task context every start of which is
  ``asyncio.run_coroutine_threadsafe(coro, X)`` with ``X`` of key ``K`` (directly or through a spawner that forwards
  its parameter): the coroutines run on the loop's thread (its entries; the thread's note says so). The submitting call
  stays in its own context (a cross-thread entry: the thread rules judge it), and a task started only on that loop is
  that thread's like one ``asyncio.run`` starts.
- **Hand-offs.** Passing a callable to an API that runs it elsewhere is a *hand-off*, never a call edge
  (``handoffs`` per function: targets, contexts, the locks held where it was handed off). Executors:
  every function ``submit``/``map``-ed to one executor (an attribute, global or local) runs in one context
  ``pool:<key>`` (kind thread, ``handoff`` "pool", ``workers`` = a literal ``max_workers``); with
  ``workers`` != 1 two of its tasks may overlap, so its own accesses are also paired with each other.
  ``loop.run_in_executor(e, f)`` is the pool of ``e``. Library event loops: ``call_soon``,
  ``call_soon_threadsafe``, ``call_later``, ``call_at`` on a library receiver run ``f`` in ``loop:<key>``
  (kind callback, model asyncio). Project event loops, by structure only: a *slot* is an attribute or
  container holding callables that some function calls (``self.cb()``, ``cb = self.q.popleft(); cb()``,
  ``heapq.heappop(self.h).callback()``, ``for cb in self.cbs: cb()``); its callables are the project
  functions stored into it, directly or through parameters forwarded by any chain of calls and
  constructors (also ``**d`` of a local dict literal). A slot call is a *dispatch* edge to them. A *handler
  table* is a slot built from dict literals of functions (``_t = {k: Class.method, k2: func}`` in a class body,
  also ``_t.update({...})``, ``_t[k] = f`` and ``_t = Base._t.copy()``; the same on a module global; ``self._t =
  {...}`` in a method): ``self._t[k](self, m)`` is a ``dispatch:<table>`` edge to every function in it, never a
  drain, unless callables are also stored into it at run time. A *drain*
  is a slot call of a popped value, or one inside a loop in a function that runs under a ``while`` loop
  (the call is in one, or some function calls it, transitively, from one); such a slot is a *hand-off*
  slot unless the draining function stores callables into it itself (an observer's ``notify`` is not under
  a while loop, so its listeners stay dispatch calls). A callable stored into a hand-off slot runs in the
  context that runs the drain: every non-caller context that reaches it follows ``drain:`` edges; the
  caller context does not. Drains no such context reaches form ``loop:<class>`` (kind caller, marked
  ``loop_thread``: one thread, distinct from the other callers). Names (``add_callback``, ``call_later``,
  ``set_writer`` ...) only raise a hand-off's ``confidence`` to "structure+name". A virtual call whose
  implementations disagree (one hands to an executor or a library loop, another not) starts no context.
  *Across the package* (``project_loops``, ``loop_candidates``; ranking only): the slot and
  drain rules are run again over the whole package with three more slot shapes (``for cb in copy(self.s)``; a loop
  variable over a container a project function returns, ``todo = self._pop_ready()``; a callable unpacked from an
  element, ``cb, args = readers[fd]``, also through ``a, b = self.x, self.y`` and ``x if c else y`` locals). A class
  owning a drained slot that some function fills (a callable, or its own parameter forwarded) is a *loop class*. An
  untyped parameter (no annotation, no class from any call site) resolves to one when the members used on it (in its
  function and those nested in it) all belong to that loop class and to no other, and one of them hands off (a method
  that stores its parameter into a drained slot, or the slot itself): ``register_with_event_loop(self, connection,
  loop)`` -> ``kombu.asynchronous.hub.Hub``, confidence "structure+interface". Names never decide; two fitting loop
  classes, or none, resolve nothing (``ambiguous_receivers``). Callables passed through such receivers (also a
  bound-method alias ``add = loop.add_reader``) or stored into the slots, from any bundle, are the loop's callbacks.
  This reads the finished facts and writes only those two fields, so contexts, candidates, questions and the
  per-function detail (what confirm, repro and the census read) are what the rules above give.
  *Detection (overlay only, by structure).* Coverage: a slot value passed to a function that calls its
  parameter is drained there (``self._run_callback(self._callbacks.popleft())``); a stored value is unwrapped through
  ``functools.partial(f, ...)`` and project *wrappers* (every ``return`` gives the parameter, ``partial`` of it, or a
  lambda or nested function that calls it: ``stack_context.wrap(fn)``), so ``partial(wrap(callback), *a)`` stores
  ``callback``; an *object registry* is a loop: objects store themselves (``map[fd] = self``) and a function takes them
  back out (``obj = map.get(fd)``, ``for fd, obj in map.items()``) and calls their methods, itself or through a helper,
  under a while loop of its own code, the two containers having a common origin (the attribute or global they are or
  are assigned from) and every member used being the registering class's: the methods called (as each subclass
  inherits them) are its callbacks, ``loop:<registering class>``. The overlay's call edges add a call of a local bound
  only to functions (``poll_fun = poll``), ``self.m()`` dispatched to what each subclass inherits (a mixin's method),
  and a call of a stored callable (also one passed through ``**dict(...)``). Precision: a drain counts only inside a
  while loop that keeps taking work, of the slot's OWN code (a method of its class hierarchy, or of an object its
  ``__init__`` builds and holds), or reached from one, or from a registry loop's callbacks on that hierarchy: a
  future's done-callbacks run once by ``set_result``, reached only from other classes' loops, are no loop. Not a work
  loop: a *backlog* loop whose test reads a container its body pops (``while self._pending: ...pop``), and, for a
  call, a while loop its block leaves right after it (a retry loop: ``...; break``). A call in an ``except`` handler is
  no drain; a slot only constructors fill (``self._on_body = on_body`` in ``__init__``) is configuration, not a
  hand-off; a drain reached from a ``threading.Thread`` subclass's ``run`` is that thread's (the thread rules).
  *Wrappers, element slots and runs (overlay only, by structure).* Coverage: a *wrapper* may also return a
  ``functools.partial`` subclass's constructor (``_StackContextWrapper(fn)``: a partial of ``fn``), or a partial of a
  function defined inside it that calls the argument bound at the parameter's position, by name (``def
  wrapped(callback, contexts, *args)``) or as an element of its ``*args`` (``callback, contexts, args = args[0],
  args[1], args[2:]``); a local re-bound to ``None`` (``callbacks = callback = None``) still names its container; an
  *element slot* is a callable attribute of objects taken out of a loop's container (``timeout =
  heapq.heappop(self._timeouts)``, or a local list filled only with such pops, then ``self._run_callback(
  timeout.callback)``): its class is the element class, its loop the container's class, and its constructor stores
  are hand-offs, not configuration; an untyped ``self`` attribute (``self.io_loop = io_loop or IOLoop.current()``)
  resolves by interface like an untyped parameter (``receivers`` entry with ``attribute``). Runs (not detection) also
  follow a call of a parameter, the function's own or an enclosing one's (a closure variable: an accept handler
  calling ``add_accept_handler``'s ``callback``), to the callables resolved call sites pass for it (directly, through
  wrappers, forwarded parameters, or a slot holding stored callables), never a drained slot's. *Caller steps*:
  a public function outside the loop's family (its hierarchy, less bases other classes also derive from) that
  calls one of its methods, not a hand-off method (that only queues work), not a constructor, not itself a run or
  drain, and whose loop calls never reach the drain (that runs the loop); its loop calls' accesses (not through a
  constructor) pair with the runs'. *Done-callback threads*: ``f.add_done_callback(cb)`` runs ``cb`` on the
  thread that completes ``f``; when ``f`` comes from an executor (``x.submit(...)``) or user code passes it in (a
  public function's parameter) in a package that hands work to an executor (``.submit()`` / ``.map()`` /
  ``.run_in_executor()`` outside scripts), and is no asyncio future, ``cb``'s run is a thread for the overlay
  (``done_callback_threads``).
  *Registries (overlay only, by structure).* *Registration through a parameter*: a function that stores its
  own parameter into a container (``register(self, fd, instance, events)``: ``self.socket_map[fd] = instance``;
  ``heapq.heappush(self._tasks, what)``), directly or through callers forwarding their own parameter, registers the
  object a method passes there as ``self`` (``self.ioloop.register(self._fileno, self, events)``): a registry entry
  of the calling method's class, linked to drains as above. Such calls on an *untyped* receiver (a parameter, or a
  ``self`` attribute with no class, also one taken out of a container: ``self._sched = kwargs.pop(...)``) resolve
  by interface: every member used on the receiver, in every function, and every call made on it (a method of that
  name that accepts the call's arguments), must fit the classes of exactly one hierarchy; the targets are the method
  as those classes define or inherit it ("structure+interface"). The drain may take the objects out through a bound
  ``get`` (``smap_get = self.socket_map.get``), ``pop``/``popleft``/``heappop``, or a local list filled only with such
  elements (``calls.append(call)``; ``for call in calls``); a registering class with a library base may have its
  called methods defined by its subclasses only (``readable`` on the handlers); and the while loop may be one of an
  object that builds and holds the registry's class (``self.sched = _Scheduler()`` in the poller's ``__init__``).
  *Element-method drains*: a method the drain calls on each registered object that calls a callable the object
  stores (``call.call()``: ``self._target(*self._args)``) makes the callables stored there (forwarded by type or by
  interface: ``ioloop.call_later(5, self.handle_timeout)``) the loop's callbacks, each a run of its own, never part
  of that method's run; the objects are queued into the loop's container, so their constructor's stores are
  hand-offs (``registry.stored_callables``).
  *Library dispatch (asyncore / asynchat semantics; ``_LIB_OBJ_CALLS``, ``_LIB_SELF_CALLS``)*: a drain handing a
  registered object to a modelled library function (``asyncore.read(obj)``, also through a module global bound once to
  it: ``_read = asyncore.read``; ``write``, ``_exception``, ``readwrite``) calls the methods the library calls on it
  (``handle_read_event`` ...); each name is looked up on the registered class and each subclass: a project definition
  is the callback, and a name inherited from a modelled library class runs that class's method, which calls the names
  the table lists on ``self`` (``dispatcher.handle_read_event`` -> ``handle_accept`` / ``handle_connect_event`` /
  ``handle_read``; ``async_chat.handle_read`` -> ``collect_incoming_data`` / ``found_terminator``), looked up the same
  way. The project methods found are the loop's callbacks (``registry.library_dispatch``), not element methods. A
  run also follows a modelled library method run on ``self`` (``asynchat.async_chat.handle_read(self)``,
  ``super().m()`` resolving to no project method, ``self.m()`` with ``m`` inherited from the library only) to the
  methods it calls. A library function outside the table hands nothing.
  *Loops one driver drains* (``_pl_merge_units``; e.g. an ``_IOLoop.loop`` running ``poll(timeout)`` and
  ``sched_poll()`` in one while loop): a *driver* of a loop is a function whose calls inside a
  while loop that keeps taking work reach one of the loop's drains; an *outer* driver is one no other driver's while
  loop reaches. Loops with the same non-empty set of outer drivers, all methods of one project class, are one loop
  (``loop:<that class>``; ``aliases``: the member loops' ids, ``members``: their drains and registries, ``merged``:
  the drivers): a callback of one and a callback of another are two runs of it, so their pairs are one-loop ordering
  candidates. Loops driven apart (each by a while loop of its own, e.g. on two threads) are never merged, and a name
  that is another loop's is not taken. Confirm accepts the merged id, an alias, or a subclass of the driver's class
  in ``@loop``.
  *The textbook reactor* (overlay only, by structure; names never decide): a ``Reactor`` with a ``selectors``
  selector, a ``heapq`` timer list and a ready deque or list. Four more container shapes are followed. (1) *Heap
  tuples*: a callable unpacked from ``heapq.heappop(h)`` (``_, _, cb, args = heapq.heappop(self._timers)``), and an
  element stored as a local bound only to tuples (``handle = (tm, next(self._tie), cb)``; ``heappush(self._alarms,
  handle)``). (2) *Selector data*, with the standard library's semantics (``_SELECTOR_TYPES``: a value every type of
  which is a ``selectors`` class): ``S.register(f, ev, data)`` / ``S.modify(...)`` (also ``data=``) store ``data``
  into ``S``, and ``key.data`` of a key bound only from ``S.select()`` (``for key, mask in ...``, also through a
  local), ``S.get_key(f)`` or ``S.get_map().values()`` is taken from it (``cb, args = key.data``; ``callback =
  key.data``; ``key.data(mask)``). (3) *Tuple loop targets*: ``for cb, args in ready`` over a container (a
  swapped-out list: ``ready, self._ready = self._ready, []``). (4) *Handle objects*: a method called on an object
  taken out of a container (a pop, an item, one element of such a tuple unpacked, or a local list filled only with
  them: ``_, _, timer = heapq.heappop(...)``; ``handle = self._ready.popleft()``; ``handle._run()``) that calls a
  callable the object stores (``self._callback(*self._args)``) makes that attribute an element slot of the
  container's loop (as the element slots above: its constructor's stores are hand-offs, ``Handle(cb, args)`` in
  ``call_soon``); the method is found by the call graph, or, for an element of no inferred class, on the classes of
  the values stored into the container (``_pl_elem_classes``, also through a value taken out of another one); that
  call is each stored callable's own run, never part of the drain's. And a popped callable called once per pass
  outside a ``for``/``while`` body (``tm, _, cb = heapq.heappop(self._alarms); cb()`` in ``_loop``) is a site, as
  the main rule's popped drain; all of these drain only under the while-loop precision above (a while loop of the
  loop's own code that keeps taking work), and the drain precision and the "adds and labels only" rule (One event
  loop, below) hold unchanged.
  *Three more reactor shapes* (overlay only, by structure): (1) selector data that maps events to handles or
  callables: a dict display, or a local bound only to dict displays and copies (``dict(key.data)``,
  ``key.data.copy()``) and filled with ``data[ev] = h``, stores its values (``_pl_sel_dict_values``), which
  ``key.data[ev]`` / ``key.data.get(ev)`` take out (``_pl_sel_item``); a ``select()`` result bound on one path and
  ``[]`` on another is still the selector's. (2) A handle that keeps its callable through a tuple assignment
  (``self._cb, self._args = cb, args``: ``_pl_attr_pairs``) or calls it through a local bound only to that attribute
  (``fn = self._cb; fn(*args)``). (3) A local that takes a handle from several containers in one pass (``t =
  key.data`` from the selector, ``heapq.heappop`` from the heap, ``popleft`` from the ready deque): ``key.data``
  itself counts as taken from the selector, so the ready deque's ``for _ in range(len(...))`` drain in ``step()``,
  whose while loop is in ``forever()``, runs the handles of all three. The while-loop precision, the drain precision
  and the "adds and labels only" rule hold.
  *Direct stored-callable calls* (overlay only, by structure): a call of an attribute on a container element
  (``t.callback(eventtime)``, ``hdl.read_callback(eventtime)``) in a loop is a drain when the local holds an element
  of containers of one project class (taken out, iterated directly, ``for k, v in d.items()``, or bound from ``x.get(
  k[, default])``: ``_pl_containers_of``). The attribute is an element slot of the container's loop; the call
  contributes no closure edge, so the stored callables are runs of their own with no cut to make. Element classes
  also come from copy-append-rebind stores (``ts = list(self._t); ts.append(v); self._t = ts``:
  ``_pl_rebind_locals``). What the slot holds is the fill rules' decision, as for the textbook reactor's drains (a
  method-named attribute never fills: no container key). The while-loop precision, the fill rules, the drain precision
  and the "adds and labels only" rule hold.
  *Queue drains* (a server's task queue; main facts): a local bound only to elements popped from a
  container inside a ``while`` loop (``task = self.queue.popleft()``; ``pop``/``get``/``get_nowait``, ``heapq.heappop``)
  whose method is called where the type rules resolve no callee (``task.service()``) is a call edge to that method of
  the classes of the objects put into the container (any element store), followed back through *forwarders* (a
  function storing its own parameter there, or passing it to a forwarder) to the sites passing a project object
  (``self.server.add_task(self)``); a site whose receiver has no class reaches a forwarder by method name only when
  every project method of that name forwards (the spawner rule's fallback, confidence "structure+name"). The handed
  methods run in the contexts that run the drain (``handoffs`` of the site, kind "queue"), and, when a thread context
  reaches the drain and the caller context does not, they are a thread's work like a thread's body: no caller entries.
  *Collection dispatch* (listeners kept in a container; ``_collection_dispatch``): a method called on a
  local bound only by ``for`` loops over a container attribute or global (``.values()``, ``.items()`` for a pair
  target, through ``sorted``/``list``/``tuple``/``reversed``/``.copy()`` and a local bound to such a copy, or the
  container itself when every element store into it is a sequence store; never a mapping's keys) where the type
  rules resolve no callee is a call edge to that method of the classes put into the container (the queue drains'
  forwarders, by type only: a site reached through their by-name fallback gives no classes here);
  a computed name on such a local is the computed-name dispatch (below) with those classes as the receiver's. That
  dispatch also spells
  ``"on_%s" % x`` (``%s`` only) and narrows a site's argument by a guard around the call (``if x in ("a", "b")`` /
  ``if x == "a"``). Public listener methods stay caller entries (the queue drains' no-caller-entry rule is not
  extended to them: it would hide real caller-side races), so they are reached by the dispatching thread and the caller.
- **More call edges.** *Imports*: Python 2's implicit relative import (``from
  threading import Thread`` in ``pkg/x.py`` naming a sibling ``pkg/threading.py``) is the reading only when it works:
  the sibling binds the imported name (or has that submodule), or, for ``import threading``, every attribute the file
  uses on it; otherwise it is the absolute module (a package's own ``threading.py`` that binds no ``Thread`` leaves
  its ``Thread`` subclasses threads). A star import in the sibling keeps the implicit reading. *The iterator protocol*: ``for x in
  E`` (and a comprehension) is a call edge to the virtual ``__iter__`` of E's project classes and to the ``__next__`` of
  what it returns (``return self``: E's classes; a generator ``__iter__``: its own body only); ``next(E)`` to
  ``__next__``, ``iter(E)`` to ``__iter__``; ``async for`` to ``__aiter__`` / ``__anext__`` (``iter_edges``).
  *Computed-name dispatch*: ``getattr(obj, NAME)(...)`` (also through a local bound only to it), NAME of string
  literals and the function's parameters (``"before_" + signal``, an f-string), the parameters given literals at the
  resolved call sites (a default where omitted; forwarded parameters take every literal above). A literal NAME is an
  edge at the call; a NAME that uses parameters is spelled per call site and the edge is the site's (so a site reaches
  only the hooks it names, under the locks at the site and the dispatch line). Targets: from the topmost class in each
  of obj's classes' MRO defining the name, every override below it (a protocol: the container may hold any subclass
  the user registers); obj of no project class: by name only when every project method of that name lies under one
  root ("structure+name") (``name_dispatch``). ``itertools.chain(a, b, ...)`` yields the union of its arguments'
  elements when every argument's are known.
- **Objects shared with a started thread** (``index/start_sharing.py``, which states the rules):
  the objects reachable from a thread or pool start's arguments (elements of argument literals, starred unpacks,
  closure cells, ``partial`` and lambda captures), each by its allocation site (``<starter>.<local>@<line>``), followed
  through ``connection.wait``/``select``/selectors/``queue.get``; an I/O access table (``close`` writes, ``poll``/
  ``recv``/``send``/``fileno`` read); the starter's uses only between the start and the matching join. Their accesses
  (``_Fn.start_shared_accs``, ``functions[...]["start_shared"]``) are kept apart from ``accesses``; candidates on them pair
  under the thread rules (windows, across calls too), and an I/O object's window verdict is never "unreachable" (n/a:
  the GIL does not protect a file descriptor).
- **Processes** (``index/process_sharing.py``, which states the rules): a ``multiprocessing.Process``
  start with a project target (also ``get_context(...).Process``) and an ``os.fork()`` child (the ``pid == 0`` branch
  and its continuation) are *process* contexts, listed in ``process_contexts``, never in ``contexts`` or ``closures``.
  What a child shares depends on the start method, read from ``set_start_method`` / ``get_context`` (unknown: a
  question): shared-memory objects (``Value``/``Array``/``Raw*``, ``shared_memory``, manager proxies, ``multiprocessing``
  queues, pipes and locks) passed to it, or under fork inherited through a global or closure cell; plain objects
  never. Lifecycle facts: a child's exit is a write by the child; ``exitcode`` / ``is_alive()`` / ``os.waitpid`` read
  and write; ``join(timeout)`` reads; ``join()`` orders. Pairs (``ProcessCandidate``) have ``gil`` "n/a (separate
  processes)"; a lock in common never drops one (``lock_question``: lower rank and a question); nothing refutes.
  ``Process.start()`` that may fork is a fork site (at-fork callbacks), and an ``after_in_child`` callback runs in the child (an entry
  of its process context), not on the forking thread. Their accesses are ``_Fn.process_shared_accs``
  (``functions[...]["process_shared"]``), apart from ``accesses``.
  Confirm sees them through ``contexts_reaching`` for a function no other context reaches (a worker
  target such as a ``_process_worker``, started through a context object's ``Process(...)`` whose start method
  is unanswered), and ``switch_window`` never answers "no switch point" in such a function: another process is not
  ordered by its GIL. Neither changes ``contexts``, ``candidates`` or ``questions``.
- **Callables handed to a thread in its arguments**: a ``threading.Thread`` / ``Timer`` /
  ``start_new_thread`` start whose literal ``args`` / ``kwargs`` give the target a project callable (a bound method,
  such as ``self._on_queue_feeder_error``), where the target calls that parameter (``onerror(e, obj)``): in the
  thread's context the call is an edge to the callable (``_calls_of``, status "threadarg:<parameter>"); elsewhere,
  and in ``functions[...]["calls"]``, it stays unresolved.
- **The application's loop thread** (``deploy/answers.py`` "Loop threads"): the answer
  ``loop_thread:<object>`` (or ``usage: none``) replaces the library's loop thread of the object with
  ``app-thread:<loop methods>`` or removes it before anything is computed from the contexts
  (``_apply_loop_threads``); recorded in ``deployment["loop_threads"]``.
- **Signal masks** (``index/signal_masks.py``, which states the rules): the mask in effect at each
  thread, library-thread, ``Process.start()`` and ``os.fork()`` site, along the starting function's paths
  (``pthread_sigmask`` block / unblock / setmask), inherited through calls and thread starts; and one gated fact, an
  unbounded wait (``os.waitpid(pid, 0)``, ``join()`` with no timeout ...) on the main thread while a handler is
  installed and a thread that may receive a handled signal is live. ``signal_facts`` only: a rank signal for the
  slice proposer, never a candidate, question, verdict or refutation.
- **Classes of expressions** (flow-insensitive, never by name similarity): ``self`` is the
  method's class; so is ``cls`` in a ``@classmethod`` (and in ``__new__``) for attribute access and calls
  (``cls._lock`` is ``mod.C._lock``, as ``self._lock`` is; subclasses accepted through the same attribute
  owners and virtual dispatch), while calling it (``cls()``) constructs the class or a subclass, and
  ``object.__new__(cls)`` is an instance of them; ``C(...)`` is ``C``; a
  parameter has its annotation's classes (and their project subclasses) plus the classes of the arguments passed at resolved call sites
  (also in module-level code: ``logger = Logger(core=Core())``); a constructor (``__init__``) parameter loses its
  project classes when some resolved site passes a value of no known class, or a library value beside them
  (``self._core = core`` then types ``self._core.lock`` only when every site agrees); a local
  has the classes of every value assigned to it; ``self.x`` has the classes of every value
  assigned to ``x`` on that class; ``C.x``, ``type(obj).x`` and ``obj.__class__.x`` name the class attribute ``x``
  of ``C``, the same state item as ``self.x``, for reads, writes, item and slice stores, mutating calls and
  ``with C._lock``; a class-body name bound to a class (``Channel = Channel``) makes ``self.Channel`` /
  ``cls.Channel`` a class object: for the receiver's class and each subclass, the class the first class in its MRO
  binds, so ``self.Channel(conn)`` constructs each; ``cast(T, e)`` is ``e`` (else ``T``); a call has its callee's
  return annotation or returned values. A container attribute or global has *element* classes when
  every value stored into it (``d[k] = v``, ``append``/``appendleft``/``add``/``put``/``insert``/
  ``setdefault``, a literal assigned to it) has classes and they are one hierarchy (or one external
  type); any store of unknown or different class leaves them unknown. ``d[k]``, ``d.get``/``pop``/
  ``popleft``, ``for v in d.values()``, ``for k, v in d.items()``, ``enumerate`` and iterating a list,
  deque or set (never a mapping: that yields keys), also through ``list()``/``sorted()``/``.copy()``,
  have the element classes. Iterated to a fixed point (at most 8 rounds). A *class object* (a class name passed
  as an argument, a parameter annotated ``type[C]``: C and its subclasses, a local or attribute bound to one) is
  kept apart from instances; calling it (``self._emitter_class(...)``) is a constructor call of each class it may be.
- **Call graph.** ``self.m()`` resolves through the class's project bases (in order) and adds the
  overrides of every project subclass (dynamic dispatch); ``super().m()`` skips the class;
  ``f()`` resolves through nested definitions, the module and its imports; ``obj.m()`` through
  ``obj``'s inferred classes; ``C()`` is a call of ``C.__init__``; reading a ``@property`` is a
  call of its getter; a **stored callable shadowing a method** (``cycle._on_connection_disconnect = _on_disconnect``
  over ``MultiChannelPoller._on_connection_disconnect``) is a
  second target: when a resolved callable (a project function, a nested def, a bound method; never a lambda) is
  assigned to attribute ``m`` of an object whose inferred class, or a superclass or subclass of it, defines method
  ``m`` (not a property), a call ``x.m(...)`` (or a callback ``x.m``) on an object of a class in that hierarchy
  reaches the method *and* the stored callable, never only the stored one. Stores into attributes that are not
  methods, of values that are not resolved callables, or through receivers of no inferred class add nothing;
  ``with x:`` on a project class calls its ``__enter__``/``__exit__``. A call is
  *external* when its target is a builtin, an import from outside the project, or a method on a
  value of only external classes or of a name no project class defines; otherwise, unresolved, it
  is *unresolved* and counted, never guessed. Lambda and nested-function bodies belong to their
  own function, not to the enclosing one. A **ctypes foreign function** (``CodeIndex.ctypes_targets``: a module
  global bound, also inside a module-level ``if``/``try``, to ``lib.name``, ``lib["name"]``, ``getattr(lib,
  "name")`` or ``prototype(("name", lib), ...)``, with ``lib`` a ``ctypes.CDLL/PyDLL/WinDLL/OleDLL`` or
  ``ctypes.cdll.LoadLibrary`` global) is an external call target of kind ``ctypes`` named ``<module>.<global>``;
  ``lib.name(...)`` called directly is ``<module>.<lib>.<name>``. Calls of one are external with that name as
  text (``ctypes_targets`` lists them).
- **Accesses.** ``self.a`` (and ``obj.a`` with inferred classes) is state ``module.Class.a``,
  keyed by the most basic project class in the MRO that assigns ``a``. Module globals are state
  when bound at module level to a mutable container or declared ``global`` and assigned in a
  function. A load is a read; an assignment, ``del`` or augmented assignment is a write (the
  augmented one also a read); ``x.a[k] = v`` and a mutating call (``append``, ``popleft``,
  ``clear``, ``put`` …) are writes of ``a``, and so is a module function that mutates its first argument
  (``heapq.heappush/heappop/heapify/heapreplace/heappushpop``, ``bisect.insort*``, ``random.shuffle``);
  ``heapq.heappop(self.h)`` has the element classes of ``self.h``. On a ``threading.Event`` held in an
  attribute, global or local (state ``function.local``), ``set``/``clear`` write it and ``wait``/``is_set``
  read it (``notify*`` / ``wait*`` on a Condition, ``wait`` on a Barrier likewise); these accesses and the
  load of the object they are called on are internally locked (never paired with each other). On a
  ``queue.Queue`` kind (``SimpleQueue``, ``LifoQueue``, ``PriorityQueue``, a project subclass of one) ``put*``,
  ``get*`` and ``task_done`` write it and ``qsize``/``empty``/``full`` read it, internally locked likewise; on a
  ``deque``, ``append*``/``pop*``/``extend*``/``clear``/``remove``/``rotate`` write it, unlocked. Writes to
  ``self`` attributes inside ``__init__`` are *construction* (the object is not shared yet) and never form a
  candidate. A class-level alias ``add_callback = add_callback_threadsafe`` is the aliased method.
- **One object under two names** (``state_aliases``, ``aliases``, ``canonical``). A parameter is a *must-alias* of
  item ``A.x`` when every resolved project call site passes the object of ``A.x`` (``f(self.x)``, ``B(q=self.x)``,
  also through a property getter returning it, a forwarded parameter or ``super().__init__(q)``) and the function
  never rebinds it; an attribute ``B.y`` is one when every store into it stores that object (``self.y = q``;
  ``None`` stores aside). The object of ``A.x`` must be created once: every store of ``A.x`` is in ``__init__`` on
  ``self`` (a module global: bound once at module level). Immutable values (int, str, float, tuple ...) are never
  aliases. Mutations, queue and sync operations, item stores and loads through an alias, and locks named through
  one, are attributed to the canonical item, the creator's attribute (``Access.name`` keeps the alias used);
  rebinding the alias name itself (``self.y = None``) stays a write of ``B.y``. A name passed different objects at
  different sites, or the object of an item re-bound after construction, is a *may-alias* (``may_aliases``),
  never merged.
- **Which object: owner paths** (a library may build one ``Protocol`` per ``Connection`` in each of its sync, asyncio
  and trio packages). A state item ``C.a`` names the attribute of every
  ``C`` object; an access also says which objects it may touch, by the *owner* attributes that hold them
  (``Access.owner``). ``X.p.a`` (also ``X.p.a[k] = v``, ``X.p.a.append(v)``, a local bound only to attributes) is
  owned by the keys of ``X.p`` (``mod.Conn.p``); ``self.a`` by whatever owns the method's receiver. Per context the
  reached functions are split into nodes (function, owner): an entry's receiver is "?" (unknown); ``self.m()``,
  ``super().m()`` and a property of ``self`` keep the caller's owner; ``X.p.m()`` gives each key of ``X.p``; any
  other edge gives "?". Each node has its own entry lockset (the intersection over the call sites reaching it),
  so a lock the owner takes around the call holds inside (``Connection.send_context`` holding ``protocol_mutex``
  around ``self.protocol.send_text``), though the same method is also a caller entry with none. Not for an
  alias's access (``name`` set), an attribute some class body binds to a non-literal (one object every instance
  shares: always "?"), or ``cls``/class-object receivers.
- **Which object: allocation sites** (``_Engine.compute_obj_sources``). For every attribute key, global and
  parameter: the project construction sites (``C(...)``, also through a class object) whose objects may flow in,
  through assignments, call and constructor arguments at resolved sites (``super().__init__`` and module-level
  code too), returns and property getters (least fixpoint); flagged "?" when some flow is untraceable (a library
  call's result, ``self``, an unpacking or ``+=``, ``*args``, a function also used as a value: a thread target, a
  callback, ``partial(f)``; a private function or an attribute no project code calls or stores), and "user" for a
  parameter of a public function no project code calls (it holds what user code passes). Two owners *may share*
  an object when they are one key, their sites meet, either is "?", or both are "user". Two accesses pair only
  when some owner of one may share with some owner of the other, or one is "?" (*hard*). A pair whose only link
  is a "?" access in the caller context (an object's public method called directly) against an owner holding
  only project-built objects, or a "user" owner against such an owner, is *escaped*: a race only if code takes
  an object out of its owner. Escaped pairs never make a candidate a fact: with no hard pair the candidate is
  ``owner_only`` (``depends_on_sharing``, sharing question "... belongs to <owner> ...", ``owners``), otherwise
  they are counted in a note. A read-then-write is one run of a function: one node.
- **Locks.** ``with e:`` / ``async with e:`` where ``e``'s classes include a lock constructor
  (``Lock``, ``RLock``, ``Condition``, ``Semaphore``, ``BoundedSemaphore``) or its name contains
  ``lock``, ``mutex``, ``cond`` or ``semaphore``; and explicit ``e.acquire()`` … ``e.release()``,
  tracked along the control flow as a must-hold set: where paths meet (after ``if``, ``try``, a loop)
  the locks held are the intersection over the paths that fall through, and a path that leaves
  (``return``, ``raise``, ``break``, ``continue``) does not end the lock for the rest (a release before an
  early return); a ``finally`` runs with the intersection of its normal and exception entries; a loop
  head holds what is held on entry and at the end of every iteration. ``acquire(False)``,
  ``acquire(blocking=False)`` or one with a timeout is a *try-lock*: it holds the lock only on the
  branch where it succeeded (``if e.acquire(False):`` body, or after ``if not e.acquire(False): return``),
  never when its result is dropped, and is marked ``try`` in ``acquires`` (it cannot wait, so it closes
  no lock-order cycle). A lock is named like state (``module.Class._lock``). Interprocedurally, per
  context, a function's *entry* lockset is the intersection over the call sites reached in that context
  of (caller's entry lockset | locks held at the site); an entry function's is empty. Context-free,
  ``entry_locks`` intersects over every resolved project call site (fixpoint); a public function, a
  context entry, a function passed as an argument or one with no project caller holds none.
  A ``with h(...):`` (``async with`` for ``@asynccontextmanager``) whose ``h`` is a project generator decorated
  ``@contextmanager`` holds, for its body, every lock ``h`` holds at EVERY one of its own yields (``with L:``
  around the yield, or ``L.acquire()`` before it): recorded as an acquisition at the ``with`` line, ``via`` the
  helper, so the locksets, ``held_on_paths`` and the skeleton see it (``Connection.send_context`` holding
  ``protocol_mutex``). A helper that yields without the lock on some path
  gives the caller nothing. A lock the helper takes through a parameter is the caller's argument; a helper
  using another such helper is followed (two levels).
- **Switch points (static GIL model, CPython 3.12-3.14, rules from ``dxshim.gil``),** read from the
  bytecode of the interpreter running the analysis, so a verdict is for that version (``version_note``, ending
  ``switch_analysis``): another version can compile the same line differently — unless
  the runtime is Python 2 (``runtime``: the census's ``python_target`` decides, explicit overrides), in
  which case every instruction boundary under threads is a switch point and the 3.12-3.14 analysis does not
  apply. Threads:
  ``RESUME`` with ``arg & 3 < 2`` (entry; after ``yield``), ``JUMP_BACKWARD``, and every
  ``CALL``-family instruction (a C callee switches after it returns, after its effect; a Python
  callee switches at its own ``RESUME``, inside the call, before its effect — so a call whose
  effect is the write switches *before* it only when the callee is Python or blocking
  (``gil.BLOCKING_METHODS``)); ``with`` entry, ``import``, ``yield``, and a ``@property`` read or
  write. Calls that only create a generator or coroutine (a project ``def`` with ``yield``, or
  ``async def``) do not run their body and are not switch points. Asyncio: only ``await``,
  ``async for``/``async with`` and ``yield`` (``YIELD_VALUE``). Gevent/eventlet: only calls that may
  block (a blocking name, or a project callee that transitively makes one); an unresolved call is
  unknown. Windows are judged on the function's control-flow graph without back edges (same
  iteration of any loop), with exception edges included.
- **Blocking calls** (``blocking_calls``): ``Event``/``Condition``/``Barrier`` ``wait``, a blocking
  ``acquire`` (also ``with lock:``), ``Thread.join``, ``Queue.get``/``put`` unless ``block=False``,
  ``Executor.shutdown`` unless ``wait=False``, ``Future.result``, ``time.sleep``, ``select.select`` and a
  selector's or poller's ``select``/``poll``/``control``, by the receiver's library class (``confidence``
  "type"), or ``wait``/``join`` on a receiver of unknown class ("name"); any call through a cffi handle
  (an ``ffi``-flavoured component in the receiver chain: ``self.ffi_lib.f``), since cffi releases the GIL
  around every C call. Each says whether it has a timeout
  and what it ``waits_on``: the thread a ``join`` or a future comes from (the loop's context when that
  thread runs the loop), the pool a ``shutdown`` joins, the contexts that ``set``/``notify`` the object a
  ``wait`` waits on. Through callees (every call edge) they are ``blocks_via``. A blocking call releases the
  GIL, so a call into a function that blocks is a switch point after the callee's effects too, not only at
  the callee's ``RESUME``.
- **Assumptions of a "no switch point" verdict** (said in every such verdict): operators,
  comparisons, truth tests and attribute loads between the two accesses run C code (no Python
  ``__eq__``/``__bool__``/``__getattr__`` on the operands, unless an operand's inferred class is a
  project class defining one, which makes the verdict unknown); no garbage-collector finaliser
  runs in between; the code runs on the interpreter that compiled it here (see ``interpreter``).
- **Race candidates.** A state item with a pair of accesses from two different contexts, at least
  one a write, whose locksets do not intersect, and not both calls of an internally locked queue
  method (``put``/``get_nowait`` …). Or, when no such pair exists, a function reached from the
  caller context that reads the item and later writes it with no lock in common: a race only if
  one object is used by several user threads, so it carries a *sharing question*. *Caller-vs-caller*:
  the caller context stands for every user thread, so two accesses both in it also conflict (two
  writes, or the read of a read-then-write with a write), with no lock in common. Only for an item
  with a read-then-write in caller context or more than one caller writer function, and dropped when
  every window of those functions is GIL-unreachable. They are sampled in ``caller_pairs`` with
  ``caller_caller`` set, beside the other pairs; an item with no other candidate becomes a
  ``caller-caller`` candidate (contexts ``["caller", "caller"]``, with a sharing question).
  ``write_lockset`` is the locks held at every write (``common_lockset`` covers reads too).
  *Script threads*: a context whose every start site is in a file outside the package
  (``script_files``: a lone file, not in a package directory, that no module imports, in a directory
  where no module is imported; ``example.py``, ``benchmarks/x.py``) has ``origin == "script"``. It is not
  the second context of an item that a pair of non-script contexts already conflicts on (listed in
  ``script_contexts``); when every pair has a script thread on one side the candidate is ``script_only``
  and carries a sharing question. *The project's own threads* (objects a pool hands to the threads it starts): a
  candidate that would carry a sharing question, whose every touching context other
  than the caller is a thread context the project starts in the package and hands the object to (the object's class,
  or the class of each owner attribute an access reaches it through, is reachable from a start's arguments, the
  elements of an ``args=`` / ``kwargs=`` literal, a bound target's receiver or a ``Thread`` subclass's own
  object, through attribute classes), and whose every caller-context access lies in a function those threads run, is
  answered by the code when those threads run several times (two contexts, several start sites, a start in a loop, an
  executor with several workers): the object is shared by construction, so no question is raised
  (``depends_on_sharing`` and ``owner_only`` False, the owner note replaced by one saying so; pairs and verdicts
  unchanged). With one run the question stays and its text says what the code shows. Nothing is refuted: answering
  only removes a dependency, never says "not shared".
- **Weak references**. ``weakref.proxy(x)`` has x's type; ``weakref.ref(x)`` has the type
  ``ref:<x's class>``, and calling such a value with no argument gives x's class (a call that runs no
  project code). Through constructor arguments and attribute stores these reach the attribute that holds
  them, like any other value. A thread start's ``args`` entry ``weakref.ref(x)`` types the
  target's parameter the same way, for a target in the start's own module (``_bind_thread_weakrefs``).
- **Windows.** In each accessing function, for each access of a candidate item followed (on some
  path) by a write of a candidate item: is there a switch point in between? If none, that
  interleaving is unreachable under the GIL in that function. *Across calls* (thread rules only): in
  every function the candidate's contexts run, a read of the item -- its own, or inside a callee that reads it itself
  and never writes it (a call, a property read: a check a call returns) -- followed by a write of it -- its own, or inside a callee one or
  two calls deep (a call, a property write) -- with at least one side inside a callee, is a window too (``Window.first``
  / ``second`` say "(inside <callee>)", ``reason`` starts "across calls"). A write inside a Python callee follows the
  callee's RESUME, a switch point before the write; after a read inside a callee, a switch point left in it, or in the
  caller up to the write, opens the window. Two plain attribute operations with no call between them keep their
  verdict (``self.nr += 1``). The caller-vs-caller verdict counts such a window when it spans into a pair's function.
  A class-body ``x = property(fget, fset)`` of the class's own methods is a property like the decorator forms.
- **One event loop**. A candidate is ``one_loop`` when every access of the
  item in its contexts (and in its caller pairs) runs on an asyncio event loop: in an async-task context or a
  library loop's callback (model ``asyncio``); in a callback context of an *asyncio-only* package (``asyncio_only``:
  it starts an asyncio task or loop callback outside script files and no thread, pool, greenlet or project-loop
  thread), except one registered with ``atexit`` or ``signal.signal``; or in the caller context when the accessing
  function is not *thread-callable* (the closure of the synchronous public entries over call edges that do not
  enter coroutine code -- an ``async def``, ``__await__`` or a ``@coroutine`` generator: such code is reached only
  through coroutines, so the user's code awaits it on the loop)
  or the package is asyncio-only (its synchronous public methods are assumed called on the loop's thread, as asyncio
  objects require; ``loop_note`` says which). Its windows are judged by the asyncio rules in every function
  (a synchronous function never suspends), and a window's use may also be a later *read* of the same item (the item
  replaced by another task while this one was suspended; ``Window.second`` then starts "read"; kept only when a
  suspension may lie between the two reads). ``gil`` is that
  verdict ("unreachable": no suspension between the check and the use, so not a race on one loop) and ``gil_note``
  says the GIL does not apply. A candidate with any access
  in a thread, pool, greenlet or project-loop context, or in thread-callable caller code of a package that also
  starts threads, keeps the thread rules -- except, per object (a few executor helpers would otherwise turn the
  package gate above off for all its caller code), an access that is *loop-side*
  (``_loop_side``): thread-callable caller code, a callback context, or a project loop's draining thread, on an item
  that (a) loop code also uses (an access in an async task, a loop callback, or caller code reached only through
  coroutines) and (b) no thread, pool or greenlet context of the package reaches, in a function no such context runs
  (for a callback, registered by a function none runs). It is assumed to run on the loop's thread, as asyncio objects
  require; the package's threads touch other state. ``loop_note`` says so. An item a thread context reaches keeps the
  thread rules on every access, paired with the thread or not. A start through a project helper that passes its parameter to
  ``ensure_future``/``create_task`` (``start(self._routine(x))``) is an async-task context of the coroutine
  function called in the argument. A coroutine call handed to a task start (directly or through such a helper) only
  creates the coroutine: it is not a call edge of the starting function, so the caller context of a public
  ``__init__`` that starts ``self._routine()`` does not reach the routine's body (it runs only in its task); ``asyncio.async`` in old code (``async_`` after the Python 2 rewrite) starts one
  like ``ensure_future``. Accesses only in a thread that runs an asyncio loop (``asyncio.run``) and
  in the tasks started on that loop alone (``_task_thread``) take turns on that one thread: one loop, judged by the
  asyncio rules; a pair with any other context keeps the thread rules. In the main facts too, a
  done-callback context registered on a future an executor thread may complete (``_done_thread_sites``, the rule of
  the overlay's ``done_callback_threads``) is a thread here: not on the loop, its items keep the thread rules, and the
  package is not asyncio-only.
  A *project* loop found across the package ("Across the package" above) gives ``LoopCandidate``s
  in ``loop_candidates``, never in ``candidates``: each callback, and the loop's draining code, is one *run* the loop
  runs whole on its thread (its calls followed, also a call of a local bound to a typed receiver's method), and two
  accesses of one item in two runs, at least one a write, are a one-loop *ordering* candidate (``gil`` "no-window",
  ``readers`` and ``writers`` listed: the bug may be a stale read). The thread rules stand, and no such candidate is
  made, for an item a thread, pool or greenlet context reaches, an item a function such a context runs accesses, and
  an item a *cross-thread entry* accesses: a hand-off method a thread context reaches, or a public one that takes a
  lock (``Hub.call_soon`` under ``_ready_lock``). No window is judged and nothing is "unreachable": until the code
  proves loop-only, project-loop reasoning only adds and labels candidates, and ``loop_question``
  records the question that would prove it ("Are `<Loop>`'s callbacks and `<Loop>.<handoff>` called only from the
  loop's thread?"). A done-callback thread is a thread context here too. A candidate also lists its
  *caller steps* (``caller_steps``, ``step_pairs``: caller access first, ``Access.context`` "caller"); an item
  whose only pairs are a caller step against a run is a ``caller_only`` candidate (``contexts`` [loop, "caller"],
  ``one_loop`` False: on the loop's thread an ordering, from another thread the thread rules).
"""

from __future__ import annotations

import ast
import builtins
import copy
import dis
import itertools
import json
import re
import sys
import time
import types
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path

from .. import memguard
from ..errors import Refusal
from .python import CodeIndex, _is_container, overload_stubs
from .rawcache import heavy

SHIMS = Path(__file__).resolve().parents[3] / "shims" / "python"


def _gil():
    """The empirically checked GIL rules (``shims/python/dxshim/gil.py``); importing it runs only
    the shim's own definitions, never the user's code."""
    if str(SHIMS) not in sys.path:
        sys.path.insert(0, str(SHIMS))
    from dxshim import gil
    return gil


EMPTY: frozenset = frozenset()
NA_PROCESS_GIL = "n/a (separate processes)"     # the GIL verdict of every pair with a process context
START_SHARING = True        # ``index/start_sharing.py``; False only to measure the analysis without it
PROCESS_SHARING = True      # ``index/process_sharing.py``; False only to measure the analysis without it
SIGNAL_MASKS = True         # ``index/signal_masks.py``; False only to measure the analysis without it
_OUNK = (frozenset(), frozenset(["?"]))      # an untraceable value: it may be any object (allocation sites)
_LOCK_TYPES = {"ext:Lock", "ext:RLock", "ext:Condition", "ext:Semaphore", "ext:BoundedSemaphore", "ext:allocate_lock"}
_LOCK_CTOR_NAMES = {"Lock", "RLock", "Condition", "Semaphore", "BoundedSemaphore", "allocate_lock"}
_LOCK_NAME = re.compile(r"lock|mutex|cond|semaphore", re.I)
_MUTATORS = {"append", "extend", "insert", "add", "update", "setdefault", "pop", "popitem", "remove", "discard",
             "clear", "put", "put_nowait", "appendleft", "popleft", "extendleft", "rotate", "sort", "reverse",
             "get_nowait", "difference_update", "intersection_update", "symmetric_difference_update"}
# a call that reads a container's contents. ``values``/``items``/``keys`` views iterate it
# (mutating during the iteration raises); ``get`` reads one item, like a subscript load; ``pop``
# and ``popitem`` remove and return one (read as well as written: they are in _MUTATORS too)
_ITER_READERS = {"values", "items", "keys"}
_ITEM_READERS = {"get"}
_POP_READERS = {"pop", "popitem"}
_SYNC = {"put", "put_nowait", "get_nowait"}          # queue.Queue methods: internally locked


def _quiet(a, b) -> bool:
    """Two accesses that never conflict: both internally locked queue accesses, or one of them and a plain
    load of the attribute holding the queue. The load reads the binding, the queue call its insides; a rebind (a
    non-sync write) and an item or iteration read still conflict."""
    if a.sync and b.sync:
        return True
    return (a.sync and not b.sync and b.rw == "read" and b.via == "attribute") or \
        (b.sync and not a.sync and a.rw == "read" and a.via == "attribute")
# happens-before at ``Thread.start`` and at ``join``. A statement path is the list of
# (block, index) pairs from a function's body down to the statement holding a node; ``header`` says the node is in a
# compound statement's own header (an ``if`` test, a ``with`` item), not in one of its blocks.
_LOOPS = (ast.For, ast.AsyncFor, ast.While)


def _child_blocks(s) -> list:
    out = [(k, getattr(s, k)) for k in ("body", "orelse", "finalbody") if isinstance(getattr(s, k, None), list)]
    out += [("handler", h.body) for h in getattr(s, "handlers", None) or []]
    out += [("case", c.body) for c in getattr(s, "cases", None) or []]
    return [(k, b) for k, b in out if b]


def _within(s, span) -> bool:
    return (s.lineno, s.col_offset) <= span[:2] and span[2:] <= (s.end_lineno, s.end_col_offset)


def _stmt_path(body: list, span: tuple) -> tuple[list, bool] | None:
    """([(block, index, tag)], header) down to the innermost statement holding ``span``; tag is the name of the
    block the path entered (``body``, ``orelse``, ``handler`` ...), "" at the function's own body."""
    path, block, tag = [], body, ""
    while True:
        i = next((i for i, s in enumerate(block) if _within(s, span)), None)
        if i is None:
            return None
        s = block[i]
        path.append((block, i, tag))
        if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return None                           # a nested definition's body runs elsewhere
        inner = next(((k, b) for k, b in _child_blocks(s) if any(_within(x, span) for x in b)), None)
        if inner is None:
            return path, bool(_child_blocks(s))
        tag, block = inner


def _precedes(pa, pc) -> tuple[bool, list]:
    """Does the statement at path ``pa`` come before the one at ``pc`` in program order, and which
    loops enclose both (each as its level in ``pc``)? ``pa`` / ``pc`` are ``_stmt_path`` results."""
    (a, a_head), (c, _) = pa, pc
    d = 0
    while d < len(a) and d < len(c) and a[d][0] is c[d][0] and a[d][1] == c[d][1] and (d == 0 or a[d][2] == c[d][2]):
        d += 1
    common = [k for k in range(d) if isinstance(c[k][0][c[k][1]], _LOOPS) and k + 1 < len(c) and c[k + 1][2] == "body"]
    if d == len(a):                               # ``a`` is in the header of a statement that encloses the start
        s = a[-1][0][a[-1][1]]
        return a_head and d < len(c) and not isinstance(s, _LOOPS), common
    if d == len(c) or a[d][0] is not c[d][0] or (d and a[d][2] != c[d][2]):
        return False, common
    return a[d][1] < c[d][1], common


def _join_call(n, key) -> bool:
    """``X.join()`` with no timeout, for the receiver ``key`` (``("attr", name)`` on ``self``, or ``("name", id)``)."""
    if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "join"):
        return False
    if n.args or any(k.arg == "timeout" and not (isinstance(k.value, ast.Constant) and k.value.value is None)
                     for k in n.keywords):
        return False
    return _recv_is(n.func.value, key)


def _recv_is(v, key) -> bool:
    kind, name, self_name = key
    if kind == "name":
        return isinstance(v, ast.Name) and v.id == name
    return isinstance(v, ast.Attribute) and v.attr == name and isinstance(v.value, ast.Name) and v.value.id == self_name


def _strict_join(s, key) -> bool:
    """A strict join: ``X.join()`` as a statement, or ``if X is not None:`` / ``if X:`` with one as a direct statement."""
    if isinstance(s, ast.Expr) and _join_call(s.value, key):
        return True
    if isinstance(s, ast.If) and not s.orelse:
        test = s.test
        guard = _recv_is(test, key) or (isinstance(test, ast.Compare) and len(test.ops) == 1
                                        and isinstance(test.ops[0], ast.IsNot) and _recv_is(test.left, key)
                                        and isinstance(test.comparators[0], ast.Constant)
                                        and test.comparators[0].value is None)
        return guard and any(isinstance(x, ast.Expr) and _join_call(x.value, key) for x in s.body)
    return False


# an object confined to one thread. Its iterator is held in a private attribute that is only tested or
# advanced, so the object never reaches code other than the thread that built it.
_PRIVATE_OWNERS = ("conf:", "fresh:")          # confined to one thread; filled, not yet published


def _parents(tree) -> dict:
    return {id(k): n for n in ast.walk(tree) for k in ast.iter_child_nodes(n)}


def _tested(n, parent: dict) -> bool:
    """``n``'s value is only used as a truth (an ``if``/``while``/conditional test, under ``not`` or a boolean
    operator there, or ``n is None`` / ``n is not None``)."""
    p = parent.get(id(n))
    if isinstance(p, ast.Compare) and p.left is n and len(p.ops) == 1 and isinstance(p.ops[0], (ast.Is, ast.IsNot)) \
            and isinstance(p.comparators[0], ast.Constant) and p.comparators[0].value is None:
        return True
    if isinstance(p, ast.UnaryOp) and isinstance(p.op, ast.Not):
        return True
    if isinstance(p, ast.BoolOp):
        return _tested(p, parent)
    return isinstance(p, (ast.If, ast.While, ast.IfExp)) and p.test is n


def _advancer_def(d) -> bool:
    """``def f(p): return p.next()`` (or ``p.__next__()``, ``next(p)``): a function that only advances its one
    argument."""
    a = d.args
    if isinstance(d, ast.AsyncFunctionDef) or len(a.posonlyargs + a.args) != 1 or a.vararg or a.kwarg \
            or a.kwonlyargs or d.decorator_list or len(d.body) != 1 or not isinstance(d.body[0], ast.Return):
        return False
    p, v = (a.posonlyargs + a.args)[0].arg, d.body[0].value
    if not (isinstance(v, ast.Call) and not v.keywords):
        return False
    if isinstance(v.func, ast.Attribute) and v.func.attr in ("next", "__next__") and not v.args:
        return isinstance(v.func.value, ast.Name) and v.func.value.id == p
    return isinstance(v.func, ast.Name) and v.func.id == "next" and len(v.args) == 1 \
        and isinstance(v.args[0], ast.Name) and v.args[0].id == p


# a call that stores an element into a container: method -> (argument index, how it is stored)
_ELEM_ADDERS = {"append": (0, "seq"), "appendleft": (0, "seq"), "add": (0, "seq"), "put": (0, "seq"),
                "put_nowait": (0, "seq"), "insert": (1, "seq"), "setdefault": (1, "item")}
_ELEM_GETTERS = {"pop", "popleft", "get", "get_nowait", "setdefault"}    # return an element
_ITER_WRAPPERS = {"list", "sorted", "tuple", "reversed", "iter", "set", "frozenset"}
_MAPPINGS = {"ext:dict", "ext:OrderedDict", "ext:defaultdict", "ext:Counter", "ext:WeakValueDictionary",
             "ext:WeakKeyDictionary", "ext:ChainMap", "ext:Dict", "ext:Mapping", "ext:MutableMapping"}
_CALLBACK_METHODS = {"rawlink": 0, "add_done_callback": 0, "add_listener": 0}
_CALLBACK_KEYWORDS = {"watch", "callback"}
# registration APIs whose callbacks may run twice at once (one per event: a done-callback
# per future, a listener per notification). atexit/signal handlers and asyncio loop callbacks are
# one-shot or sequential: same-context conflicts in them are not paired
_REENTRANT_CALLBACKS = {".rawlink()", ".add_done_callback()", ".add_listener()", "callback=", "watch="}
# ``async_``: ``asyncio.async(...)`` in old code, renamed by the Python 2 rewrite (index/py2.py: async -> async_)
_ASYNC_STARTS = {"create_task": "all0", "ensure_future": "all0", "gather": "all", "run_coroutine_threadsafe": "all0",
                 "async_": "all0"}
_GREEN = {"spawn": 0, "spawn_n": 0, "spawn_raw": 0, "spawn_later": 1, "spawn_after": 1, "Greenlet": 0,
          "greenlet": 0, "GreenThread": 0}
# module functions that mutate their first argument: module -> {function: index of the argument stored into
# it as an element, or None}
_ARG0_MUTATORS = {"heapq": {"heappush": 1, "heappop": None, "heapify": None, "heapreplace": 1, "heappushpop": 1},
                  "bisect": {"insort": 1, "insort_left": 1, "insort_right": 1},
                  "random": {"shuffle": None}}
_ARG0_MUTATOR_NAMES = {n for v in _ARG0_MUTATORS.values() for n in v}
_ARG0_GETTERS = {"heapq.heappop", "heapq.heapreplace", "heapq.heappushpop"}    # return an element of argument 0
# weak references: ``weakref.proxy(x)`` is typed as x's class (attribute access and calls go to x); a value of
# ``weakref.ref(x)`` is typed "ref:<x's class>", and calling it with no argument gives x's class
_WEAK_PROXY = {"weakref.proxy", "weakref.ProxyType", "_weakref.proxy"}
_WEAK_REF = {"weakref.ref", "weakref.ReferenceType", "_weakref.ref"}
_WEAK_NAMES = {n.rsplit(".", 1)[1] for n in _WEAK_PROXY | _WEAK_REF}
_REF = "ref:"
# synchronisation objects whose state (a flag, a counter) a method reads or writes: class -> {method: rw}
_SYNC_OBJECTS = {
    "Event": {"set": "write", "clear": "write", "wait": "read", "is_set": "read", "isSet": "read"},
    "Condition": {"notify": "write", "notify_all": "write", "notifyAll": "write", "wait": "read", "wait_for": "read"},
    "Barrier": {"wait": "write", "reset": "write", "abort": "write"},
}
# asyncio event-loop hand-offs on a library loop: method -> index of the callable
_LOOP_HANDOFFS = {"call_soon": 0, "call_soon_threadsafe": 0, "call_later": 1, "call_at": 1}
# the standard library's ``selectors`` classes (a value's ext type): ``register`` / ``modify`` store their
# ``data`` argument, and ``select()`` / ``get_key()`` / ``get_map()`` give keys whose ``.data`` is it
_SELECTOR_TYPES = {"ext:DefaultSelector", "ext:SelectSelector", "ext:PollSelector", "ext:EpollSelector",
                   "ext:DevpollSelector", "ext:KqueueSelector"}
# a library dispatch model (asyncore / asynchat semantics, CPython 3.11's ``asyncore.py`` / ``asynchat.py``).
# A module function that calls methods of its argument: function -> (argument index, the methods it calls on it)
_LIB_OBJ_CALLS = {
    "asyncore.read": (0, ("handle_read_event", "handle_error")),
    "asyncore.write": (0, ("handle_write_event", "handle_error")),
    "asyncore._exception": (0, ("handle_expt_event", "handle_error")),
    "asyncore.readwrite": (0, ("handle_read_event", "handle_write_event", "handle_expt_event", "handle_close",
                               "handle_error")),
}
# a library class's methods that call methods of ``self`` (the library's own code): class -> {method: names}, and
# the library base each class extends (a method it does not list is its base's)
_LIB_SELF_CALLS = {
    "asyncore.dispatcher": {
        "handle_read_event": ("handle_accept", "handle_connect_event", "handle_read"),
        "handle_write_event": ("handle_connect_event", "handle_write"),
        "handle_expt_event": ("handle_close", "handle_expt"),
        "handle_connect_event": ("handle_connect",),
        "handle_accept": ("accept", "handle_accepted"),
        "handle_error": ("handle_close",),
        "handle_close": ("close",),
        "recv": ("handle_close",),
        "send": ("handle_close",),
        "close": ("del_channel",),
    },
    "asyncore.dispatcher_with_send": {"handle_write": ("initiate_send",), "initiate_send": ("handle_close",),
                                      "send": ("initiate_send",)},
    "asyncore.file_dispatcher": {},
    "asynchat.async_chat": {
        "handle_read": ("recv", "handle_error", "collect_incoming_data", "found_terminator"),
        "handle_write": ("initiate_send",),
        "handle_close": ("close",),
        "push": ("initiate_send",),
        "push_with_producer": ("initiate_send",),
        "initiate_send": ("handle_close", "send", "handle_error"),
    },
}
_LIB_BASE = {"asyncore.dispatcher_with_send": "asyncore.dispatcher", "asyncore.file_dispatcher": "asyncore.dispatcher",
             "asynchat.async_chat": "asyncore.dispatcher"}
# names that add confidence to a structurally detected project loop hand-off (never decide it alone)
_HANDOFF_NAMES = {"add_callback", "add_callback_threadsafe", "call_later", "call_soon", "call_soon_threadsafe",
                  "call_at", "add_timeout", "add_handler", "set_reader", "set_writer", "add_reader", "add_writer",
                  "schedule", "post", "enqueue", "defer"}
# receivers of blocking calls, by class name (an ``ext:`` type's last part)
_B_EVENT = {"Event"}
_B_COND = {"Condition"}
_B_BARRIER = {"Barrier"}
_B_THREAD = {"Thread", "Timer"}
_B_QUEUE = {"Queue", "SimpleQueue", "LifoQueue", "PriorityQueue", "JoinableQueue"}
# queue.Queue kinds: method -> rw on the queue object (internally locked, like a threading.Event)
_QUEUE_OPS = {"put": "write", "put_nowait": "write", "get": "write", "get_nowait": "write", "task_done": "write",
              "qsize": "read", "empty": "read", "full": "read"}
# collections.deque: method -> rw on the deque object (not internally locked: a plain write)
_DEQUE_OPS = {"append": "write", "appendleft": "write", "extend": "write", "extendleft": "write", "pop": "write",
              "popleft": "write", "clear": "write", "remove": "write", "rotate": "write", "insert": "write"}
_B_EXECUTOR = {"ThreadPoolExecutor", "ProcessPoolExecutor", "Executor"}
_B_FUTURE = {"Future", "submit", "run_coroutine_threadsafe"}
_B_POLLER = {"poll", "epoll", "kqueue", "devpoll", "DefaultSelector", "SelectSelector", "PollSelector",
             "EpollSelector", "KqueueSelector", "DevpollSelector", "BaseSelector"}
_UNCOND = {"JUMP_FORWARD", "JUMP_BACKWARD", "JUMP_BACKWARD_NO_INTERRUPT", "JUMP", "JUMP_NO_INTERRUPT"}
_TERMINAL = {"RETURN_VALUE", "RETURN_CONST", "RAISE_VARARGS", "RERAISE"}
_OP_DUNDERS = {
    "COMPARE_OP": {"__eq__", "__ne__", "__lt__", "__le__", "__gt__", "__ge__"},
    "CONTAINS_OP": {"__contains__", "__eq__", "__iter__"},
    "BINARY_SUBSCR": {"__getitem__", "__hash__", "__eq__"},
    "STORE_SUBSCR": {"__setitem__", "__hash__", "__eq__"},
    "DELETE_SUBSCR": {"__delitem__", "__hash__", "__eq__"},
    "TO_BOOL": {"__bool__", "__len__"},
    "BINARY_OP": {"__add__", "__sub__", "__mul__", "__truediv__", "__floordiv__", "__mod__", "__or__", "__and__",
                  "__xor__", "__lshift__", "__rshift__", "__iadd__", "__isub__", "__ior__", "__iand__", "__getitem__"},
}
# values whose identity carries no shared state: never merged as aliases
_IMMUTABLE = {"ext:int", "ext:float", "ext:str", "ext:bool", "ext:bytes", "ext:tuple", "ext:frozenset",
              "ext:complex", "ext:NoneType", "ext:Path", "ext:PurePath", "ext:Decimal", "ext:Fraction"}
ASSUMPTION = ("assumes the operators, comparisons, truth tests and attribute loads in between run C code and no "
              "garbage-collector finaliser runs there")


# ----------------------------------------------------------------------------- public data

@dataclass
class Context:
    id: str
    kind: str                     # thread | callback | async-task | greenlet | caller
    model: str                    # threads | asyncio | gevent | eventlet
    entries: list[str]
    evidence: list[str]           # file:line (call text) of each start
    note: str = ""
    reach: int = 0                # functions reachable from the entries
    # how the context's work is handed to it: "pool" (an executor: id ``pool:<executor attribute>``), "loop" (an
    # event loop: id ``loop:<key>``), or "" (a thread, task or callback started directly)
    handoff: str = ""
    workers: int | None = None    # pool only: max_workers when it is a literal; None = unknown, maybe several
    # a project event loop whose draining method no thread start reaches: a caller thread, but one thread, the
    # loop's (kind "caller", id ``loop:<class>``), distinct from the other callers
    loop_thread: bool = False
    # "script": every start site of the context is in a file outside the package (``script_files``: a lone
    # script, benchmark or example that no module imports); "" otherwise
    origin: str = ""


@dataclass
class Access:
    state: str
    rw: str                       # read | write
    function: str
    file: str
    line: int
    locks: list[str]              # held at the access, in this context (entry lockset | local)
    via: str                      # attribute | global | item | iter | append | ... | construction
                                  # ("item": a subscript store or load; "iter": a for/comprehension
                                  # iterable or a values()/items()/keys() view: read by iterating)
    context: str = ""
    path: list[str] = field(default_factory=list)    # entry -> ... -> function, each "function:line"
    # the name the code uses when it is an alias of ``state`` (``mod.B.y`` or a parameter ``mod.f.q`` that holds
    # the object created in ``state``); "" when the code names ``state`` itself
    name: str = ""
    # owner path: the attributes whose object this access reaches (``mod.Conn.protocol`` for
    # ``self.protocol.x`` or code inside a method called through it); empty when unknown (any object)
    owner: list[str] = field(default_factory=list)


@dataclass
class Window:
    function: str
    file: str
    first: str                    # "read Class.a at line 12"
    second: str                   # "write Class.b at line 15"
    model: str
    switch: bool | None           # a switch point exists between them (None: unknown)
    reason: str


@dataclass
class Candidate:
    state: str
    kind: str                     # cross-context | caller-read-then-write | caller-caller
    contexts: list[str]
    pairs: list[list[Access]]     # conflicting access pairs (a sample, distinct functions first)
    accesses: list[Access]        # accesses of the item in the involved contexts (first 20; paths on pairs only)
    common_lockset: list[str]     # held at every one of those accesses
    windows: list[Window]         # first 12: functions in the pairs first, no-switch windows first
    gil: str                      # reachable | unreachable | unknown | no-window
    gil_note: str
    depends_on_sharing: bool
    # silence counters (0.8.0 D2): the pre-cap distinct counts beside the capped ``pairs``,
    # ``caller_pairs`` and ``accesses``. A binding cap also appends a "shown ... unlisted" note; a
    # non-binding path sets each total to the length kept, so total == kept means nothing was dropped.
    # Scope is the Python engine: extractor-built records (``facts/raw.py``'s parallel sampler) keep the
    # unwired 0, so a total below the length kept means unwired there, never undisclosed.
    pairs_total: int = 0
    caller_pairs_total: int = 0
    accesses_total: int = 0
    # the pre-cap distinct read-side function total of ``accesses``, for the why-text "N of M linked
    # readers shown" (slices.py ``_why_top``): counted in ``_candidate`` from the uncapped ``accs`` with
    # the same filters ``_reader_union`` applies (rw == "read", ``.$init`` dropped, ``dead_reason``).
    # 0 on paths that build the candidate another way (loop candidates and extractor-built records).
    readers_total: int = 0
    question: str = ""
    score: int = 0
    notes: list[str] = field(default_factory=list)
    # locks held at every write of the item among ``accesses`` (``common_lockset`` also covers reads, so an
    # unlocked read empties it even when every write is guarded)
    write_lockset: list[str] = field(default_factory=list)
    # caller-vs-caller: two of the user's threads both in the caller context. A sample of conflicting pairs
    # (both sides context "caller", no lock in common), kept only when the item has a read-then-write in
    # caller context or more than one caller writer function, and the windows of those functions are not
    # all GIL-unreachable. They depend on one object being shared by several user threads.
    caller_caller: bool = False
    caller_pairs: list[list[Access]] = field(default_factory=list)
    caller_gil: str = ""                           # the GIL verdict over the caller pairs' functions' windows
    # kept pairing samples (0.8.0 W2-04): the escaped pairs dropped from the mixed branch and the
    # script-side pairs dropped by ``pkg or pairs``, each a ``_sample`` head of 6 with its own D2 total
    # (total == kept means nothing was dropped). Empty on the escaped-only/script-only branches (nothing
    # dropped there) and on every other path; the pairs readers consume them as sharing-gated rank
    # signals, never as hard pairs.
    escaped_pairs: list[list[Access]] = field(default_factory=list)
    escaped_pairs_total: int = 0
    script_pairs: list[list[Access]] = field(default_factory=list)
    script_pairs_total: int = 0
    # other names of this one object (must-aliases: attributes and parameters that always hold it; see
    # ``ConcurrencyFacts.aliases``), and names that may hold it on some paths (never merged)
    aliases: list[str] = field(default_factory=list)
    may_aliases: list[str] = field(default_factory=list)
    # script threads (``Context.origin == "script"``): a thread started outside the package does not count as
    # the second context when a pair of package contexts conflicts on the item; those it would have added are
    # listed here. ``script_only``: every conflicting pair has a script thread on one side
    script_contexts: list[str] = field(default_factory=list)
    script_only: bool = False
    # owner paths: ``owners``, the owner attributes of the pairs' owned sides when some pair has the caller
    # using the object directly (outside its owner); ``owner_only``: every pair is such a pair (a sharing question)
    owners: list[str] = field(default_factory=list)
    owner_only: bool = False
    # one event loop: every access of the item runs on one asyncio event loop -- in async tasks,
    # loop callbacks, or caller code reached only through coroutines (or any caller code in an asyncio-only
    # library, or loop-side synchronous code on an item no thread context reaches) -- so no OS
    # thread is involved. The windows are then judged by the asyncio rules (a suspension:
    # await, async for/with, yield), ``gil`` is that verdict ("unreachable": no suspension between check and use,
    # so not a race on one loop), and the GIL itself does not apply. ``loop_note`` says why it is one loop
    one_loop: bool = False
    loop_note: str = ""


@dataclass
class LoopCandidate(Candidate):
    """A one-loop ORDERING candidate of a project event loop (module docstring, "Project
    event loops"): accesses of one item in two runs of one loop (two of its callbacks, or a callback and the loop's
    own draining code). Ranking only: ``ConcurrencyFacts.loop_candidates``, never ``candidates``, so no verdict, no
    sharing question and no census count reads it; ``gil`` is never "unreachable"."""
    project_loop: str = ""                         # ``loop:<class>``
    confidence: str = ""                           # structure | structure+name | structure+interface
    callbacks: list[str] = field(default_factory=list)   # the runs whose accesses pair ("<drain>": the loop's own)
    readers: list[str] = field(default_factory=list)     # functions whose read of the item is in a pair
    writers: list[str] = field(default_factory=list)     # functions whose write of the item is in a pair
    # the person-facing question, recorded open: until it is answered the thread rules stand
    loop_question: str = ""
    # caller code vs the loop's callbacks: the public functions (caller context) whose calls reach an
    # access of the item that pairs with one in a run of the loop (``TCPServer.stop`` removing a handler the loop
    # dispatches), and a sample of those pairs (caller side first; its ``Access.context`` is "caller"). The thread
    # rules stand for them: on the loop's thread the pair is an ordering, on another thread a race
    caller_steps: list[str] = field(default_factory=list)
    step_pairs: list = field(default_factory=list)
    # silence counter (0.8.0 D2, C-A2): ``step_pairs`` keeps the first 6 of the caller-step pairs on
    # every path, so it owes its own pre-cut count beside ``pairs_total`` (which covers the kept sample)
    step_pairs_total: int = 0
    # every pair is a caller step vs a run (no two runs conflict): ``one_loop`` is then False, and ``pairs`` holds
    # ``step_pairs``
    caller_only: bool = False


@dataclass
class ProcessCandidate(Candidate):
    """A cross-process candidate (``index/process_sharing.py``): a shared-memory object, a manager
    proxy or a child's lifecycle, accessed by a parent and a child process (or two children), a write on one side.
    ``gil`` is always "n/a (separate processes)"; nothing about it is ever "unreachable" or refuted. ``lock_question``:
    every conflicting pair holds a lock in common, which across processes may be no exclusion at all (a
    ``threading.Lock`` is a copy in the child; a module-global ``multiprocessing.Lock`` is a new object under spawn;
    a name-matched lock may be any object); it lowers the rank and asks, never drops the candidate (an asymmetric
    rule: a lock lowers the rank, never refutes). ``start_method``: the start methods the children may run under, as read; ``inherited``: the item reaches
    a child only through fork inheritance (a module global or closure cell)."""
    item_kind: str = ""                            # shm | proxy | lifecycle
    process_contexts: list[str] = field(default_factory=list)
    start_method: list[str] = field(default_factory=list)
    inherited: bool = False
    lock_question: str = ""
    locked_pairs: int = 0
    fork_threads: list[str] = field(default_factory=list)   # fork while other threads may be live: evidence


@dataclass
class Question:
    id: str
    question: str
    about: str
    states: list[str]
    evidence: list[str]


@dataclass
class ConcurrencyFacts:
    root: str
    bundle: str | None
    interpreter: str
    switch_analysis: str
    contexts: list[Context]
    candidates: list[Candidate]
    questions: list[Question]
    calls: dict                   # resolved / external / unresolved counts, and the top unresolved callees
    unresolved_accesses: int
    seconds: float
    limits: list[str]
    runtime: str = "cpython-gil"      # the switch rules the windows were judged by (detected or explicit)
    assumption: str = ASSUMPTION                    # what every "no switch point" verdict assumes
    functions: dict = field(default_factory=dict)   # detail: per function calls, accesses, switch points
    # one object under several names: canonical state -> {"aliases": [attributes and parameters that always hold
    # the object created in the canonical attribute], "evidence": [...]}; see ``aliases`` / ``canonical``
    state_aliases: dict = field(default_factory=dict)
    # name -> the state items it may hold (some call site or store passes another value): never merged
    may_aliases: dict = field(default_factory=dict)
    # ctypes foreign functions, external call targets of kind "ctypes": name (``<module>.<global>``, or
    # ``<module>.<lib>.<name>`` for a direct use) -> {"kind", "module", "global", "foreign", "lib", "line", "how",
    # "releases_gil"}; a call of one resolves to it (status external, text = the name)
    ctypes_targets: dict = field(default_factory=dict)
    # files outside the package (``script_files``): contexts started only there are script threads
    script_files: list = field(default_factory=list)
    # asyncio-only: the package starts asyncio tasks or loop callbacks and no OS thread (no thread,
    # pool, greenlet or project-loop thread context outside script files)
    asyncio_only: bool = False
    # project event loops seen across the whole package, ranking only: ``loop:<class>`` ->
    # {"class", "drains", "handoff_methods", "callbacks", "handoffs", "receivers", "cross_thread",
    # "thread_states", "done_callback_threads"}; ``ambiguous_receivers``: untyped receivers whose interface fits several loops (unresolved).
    # ``loop_candidates``: one-loop ordering candidates (``LoopCandidate``). Neither feeds ``contexts``,
    # ``candidates``, ``questions`` or ``functions``, which confirm, repro and the census read
    project_loops: dict = field(default_factory=dict)
    loop_candidates: list = field(default_factory=list)
    # process facts (``index/process_sharing.py``): the process contexts (``multiprocessing.Process`` targets and
    # ``os.fork()`` children; never in ``contexts``, which confirm, repro and the census read) and the process facts:
    # ``starts`` (each start, its start methods and how they were read), ``items`` (objects shared with a child and
    # lifecycles), ``not_shared`` (objects a child gets a copy of, and why), ``fork_while_threads``,
    # ``unresolved`` (starts whose target or receiver the engine could not follow; also in ``not_shared``),
    # ``at_fork_child`` (after_in_child callbacks, entries of the fork children). Beside them sit the named-drop
    # lists (0.8.0 W2-03/W2-05/W2-08): ``parent_parent_dropped``, ``private_owner_dropped``,
    # ``caller_caller_dropped`` and ``start_shared_dropped``, each absent when empty. Absent from JSON when empty
    process_contexts: list = field(default_factory=list)
    process_facts: dict = field(default_factory=dict)
    # signal-delivery facts (``index/signal_masks.py``), ranking only: ``handlers`` (``signal.signal``
    # installs), ``starts`` (the mask in effect at each thread, library thread, process and fork start, inherited
    # along calls and thread starts), ``waits`` (an unbounded wait on the main thread while a handler is installed and a
    # thread that may receive a handled signal is live: the gated rank signal, "not confirmable, platform-dependent").
    # Absent from JSON when empty; nothing here is a candidate, question, verdict or refutation
    signal_facts: dict = field(default_factory=dict)
    # the person's option and scope answers (``deploy/effects.py``): code regions inactive under answered option
    # values, unused modules and classes, the sharing questions they removed, and the candidates whose conflicting
    # pairs need such code. Absent from JSON when empty (no option or scope answer)
    deployment: dict = field(default_factory=dict)
    # context id -> the processes it may run in ("main", a ``subprocess:`` context's id, or "*" for any),
    # set only when a ``python -c`` child entry exists. Absent from JSON when empty
    processes: dict = field(default_factory=dict)

    def same_process(self, a: str, b: str) -> bool:
        """Whether contexts ``a`` and ``b`` may run in one process: False only when both are placed and
        their processes are disjoint, as a ``python -c`` child's contexts and the parent's are."""
        pa, pb = set(self.processes.get(a, ["*"])), set(self.processes.get(b, ["*"]))
        return not pa or not pb or "*" in pa or "*" in pb or bool(pa & pb)

    def counts(self) -> dict:
        kinds: dict[str, int] = {}
        for c in self.contexts:
            kinds[c.kind] = kinds.get(c.kind, 0) + 1
        return {
            "contexts": len(self.contexts),
            "contexts_by_kind": dict(sorted(kinds.items())),
            "candidates": len(self.candidates),
            "candidates_cross_context": sum(1 for c in self.candidates if c.kind == "cross-context"),
            "candidates_caller_caller": sum(1 for c in self.candidates if c.caller_caller),
            "candidates_gil_unreachable": sum(1 for c in self.candidates if c.gil == "unreachable"),
            "questions": len(self.questions),
            "unresolved_calls": self.calls.get("unresolved", 0),
        }

    def to_json(self, detail: bool = False) -> str:
        d = {k: v for k, v in asdict(self).items() if detail or k != "functions"}
        # project loops, process and signal facts: absent when empty, so other outputs keep their bytes
        for k in ("project_loops", "loop_candidates", "process_contexts", "process_facts", "signal_facts",
                  "deployment", "processes"):
            if not d.get(k):
                d.pop(k, None)
        d["counts"] = self.counts()
        return json.dumps(d, indent=1, sort_keys=True, default=list)

    def accesses(self, state: str) -> list[Access]:
        """Every access of one state item, per context and owner node (``Access.owner``, the attributes whose
        object it reaches, "?" unknown), with the lockset held there in that node (entry lockset | local) and the
        call path from the context's entry. An alias names its canonical item."""
        eng = getattr(self, "_engine", None)
        if eng is None:
            return []
        xs = eng.raw.get(self.canonical(state)) or getattr(eng, "raw_start_shared", {}).get(state, []) or \
            getattr(eng, "raw_process_shared", {}).get(state, [])                                         # shared-with-a-start and process items
        return [eng._access(x) for x in xs]

    def canonical(self, state: str) -> str:
        """The state item a name is attributed to: the creator's attribute when ``state`` is a must-alias
        (an attribute or parameter that always holds the object created there), else ``state`` itself."""
        eng = getattr(self, "_engine", None)
        if eng is None:                           # facts loaded from the dxfacts contract: the transcribed must-alias map
            return (getattr(self, "_derived", None) or {}).get("canon", {}).get(state, state)
        return eng.e.canon.get(state, state)

    def aliases(self, state: str) -> list[str]:
        """The other names of the one object ``state`` names (must-aliases, with the canonical item when
        ``state`` is an alias): attributes ``mod.B.y`` and parameters ``mod.B.f.q``. Empty when none."""
        c = self.canonical(state)
        names = [c] + list(self.state_aliases.get(c, {}).get("aliases", []))
        return [n for n in names if n != state] if len(names) > 1 else []

    def may_alias(self, state: str) -> list[str]:
        """The state items ``state`` may hold on some paths (not merged: a may-alias, not a must-alias)."""
        return list(self.may_aliases.get(state, []))

    def can_switch_between(self, func: str, line_a: int, line_b: int, model: str | None = None) -> bool | None:
        """Can CPython switch threads between line ``line_a`` and line ``line_b`` of ``func`` (same
        iteration of any loop)? The window starts at the last access-like instruction of ``line_a``
        and ends at the last write-like instruction of ``line_b``. None when unknown (no bytecode,
        no path, or an unknown callee or dunder in between)."""
        eng = getattr(self, "_engine", None)
        return None if eng is None else eng.can_switch_between(func, line_a, line_b, model)[0]

    # -- queries for a static confirmation of a counterexample (confirm.py) -----------------------
    def function_at(self, file: str, line: int) -> str | None:
        """The innermost project function whose definition spans ``file``:``line``."""
        eng = getattr(self, "_engine", None)
        return None if eng is None else eng.function_at(file, line)

    def contexts_reaching(self, func: str) -> dict[str, frozenset]:
        """Every context that reaches ``func``, with the locks always held on entry to it there."""
        eng = getattr(self, "_engine", None)
        return {} if eng is None else eng.contexts_reaching(func)

    def context(self, ctx_id: str) -> Context | None:
        """A context by id; a process context (``contexts_reaching`` names one only where no thread, task,
        callback or caller context reaches the function) too."""
        eng = getattr(self, "_engine", None)
        if eng is None:                           # facts loaded from the dxfacts contract
            d = getattr(self, "_derived", None) or {}
            return next((c for c in d.get("contexts", []) if c.id == ctx_id), None)
        return eng.ctx_by_id.get(ctx_id) or eng._pctx_by_id().get(ctx_id)

    def locks_at(self, func: str, line: int) -> frozenset:
        """Locks the function itself holds at ``line`` (``with`` blocks, linear acquire/release)."""
        eng = getattr(self, "_engine", None)
        return frozenset() if eng is None else eng.held_lines(func).get(line, frozenset())

    def entry_locks(self, func: str) -> frozenset:
        """Locks held on entry to ``func`` at every resolved project call site of it, context-free (a
        public function, a context entry or a function with no project caller: none)."""
        eng = getattr(self, "_engine", None)
        return frozenset() if eng is None else eng.entry_locks(func)

    def acquisitions(self, func: str) -> list[tuple]:
        """(lock, line, locks held before, try-lock?) for each lock ``func`` takes itself; a try-lock
        (``acquire(False)``, ``blocking=False``, a timeout) cannot wait, so it closes no lock-order cycle."""
        eng = getattr(self, "_engine", None)
        return [] if eng is None else eng.acquisitions(func)

    def handoffs(self, func: str) -> list[dict]:
        """The callables ``func`` hands to another context (a thread, an executor, an event loop): each
        ``{"line", "targets", "api", "kind", "contexts", "locks", "confidence"}``. A hand-off is not a call: the
        targets run later in ``contexts``, never under ``locks`` (the locks held where they were handed off)."""
        eng = getattr(self, "_engine", None)
        if eng is None:                           # facts loaded from the dxfacts contract
            return list((getattr(self, "_derived", None) or {}).get("handoffs", {}).get(func, []))
        return eng.handoffs_of(func)

    def blocking_calls(self, func: str, transitive: bool = True) -> list[dict]:
        """The blocking calls ``func`` makes (it releases the GIL there and may park): each ``{"line", "call",
        "op", "on", "timeout", "waits_on", "locks", "confidence", "via"}``; ``via`` is "" for a call in ``func``
        itself, else the project callee (called at ``line``) inside which the call is made."""
        eng = getattr(self, "_engine", None)
        if eng is None:                           # facts loaded from the dxfacts contract
            d = (getattr(self, "_derived", None) or {}).get("blocking_transitive" if transitive else "blocking", {})
            return list(d.get(func, []))
        return eng.blocking_of(func, transitive)

    def switch_window(self, func: str, line_a: int | None, line_b: int | None,
                      model: str | None = None) -> tuple[bool | None, str]:
        """``can_switch_between`` with its reason; ``line_a`` None = from the function's entry, ``line_b``
        None = to the function's exit."""
        eng = getattr(self, "_engine", None)
        if eng is None:
            return None, "no analysis"
        return eng.switch_window(func, line_a, line_b, model)


LIMITS = [
    "state kept outside Python objects (a database, ZooKeeper nodes, files) is invisible: only attributes and "
    "module globals are accesses",
    "closure variables (nonlocal) and objects reached through unknown receivers are not state items (except "
    "the closure cells, locals and parameters a function hands to a thread or pool task it starts; "
    "index/start_sharing.py); an "
    "element of a container has a class only when every store into it agrees; attribute accesses on "
    "receivers of unknown class are counted as unresolved_accesses",
    "an object built in a function and written there before it is published (e.g. stored into a shared "
    "container) is treated as shared: only writes to self inside __init__ are construction",
    "the classes of an expression come from assignments, annotations and resolved call sites; an object built "
    "by a factory the analysis cannot resolve has no class, and its calls are unresolved",
    "one context per start site group; two threads running the same entry are not paired with each other, and "
    "contexts with the same entries under different models (a handler that may be threading or gevent) are "
    "alternatives, never paired",
    "the caller context assumes any public function may run on any user thread; whether an object is shared "
    "between them is a question, not a fact",
    "windows are within one loop iteration; a window across calls runs from a read in the function or in "
    "a callee that reads the item itself to a write in the function or one or two calls deep, under the thread rules "
    "only; a read deeper in a callee is not a check of that function",
    "switch points are for the interpreter that compiled the code here; operators are assumed to run C code",
    "aliases are found only through call sites the facts resolve: a function also called from code outside the "
    "project (a public constructor a user calls with another queue) is still a must-alias when every project call "
    "site agrees",
    "owner paths know which object an access touches only by the attribute it is reached through (one key "
    "for every object of the owner class, whichever subclass or construction site built the owner); allocation "
    "sites come from resolved project call sites (as must-aliases do), so an object user code takes out of an "
    "owner, to call it directly or pass it to a public constructor, is a sharing question, not a fact",
    "a callable is followed into an event loop only through attributes and containers the analysis can name; "
    "a queue reached through an unknown receiver, a tuple element or a library loop's internals is not "
    "followed, and a virtual hand-off reaches every implementation's loop",
]


# ----------------------------------------------------------------------------- the model

class _File:
    def __init__(self, rel: str, dotted: str, source: str, tree: ast.Module, is_pkg: bool):
        self.rel, self.dotted, self.source, self.tree, self.is_pkg = rel, dotted, source, tree, is_pkg
        self.names: dict[str, tuple] = {}
        self.module_assigns: dict[str, list] = {}
        self.state: set[str] = set()              # module-level names that are shared state
        self.calls: list[ast.Call] = []           # calls in module-level code (``logger = Logger(core=Core())``)


class _Cls:
    def __init__(self, q: str, f: _File, node: ast.ClassDef):
        self.q, self.f, self.node = q, f, node
        self.bases: list[str] = []
        self.ext_bases: list[str] = []
        self.methods: dict[str, str] = {}
        self.props: dict[str, str] = {}
        self.setters: dict[str, str] = {}
        self.attrs: set[str] = set()
        self.class_values: list[tuple] = []       # (name, value, annotation)
        self.dunders: set[str] = set()


class _Fn:
    def __init__(self, q: str, base: str, f: _File, node, cls: str | None, outer: str | None, kind: str):
        self.q, self.base, self.f, self.node, self.cls, self.outer, self.kind = q, base, f, node, cls, outer, kind
        a = node.args
        self.positional = [x.arg for x in a.posonlyargs + a.args]
        self.params = self.positional + [x.arg for x in a.kwonlyargs] + \
            ([a.vararg.arg] if a.vararg else []) + ([a.kwarg.arg] if a.kwarg else [])
        self.param_ann = {x.arg: x.annotation for x in a.posonlyargs + a.args + a.kwonlyargs if x.annotation}
        # the receiver: ``self`` of a method, and ``cls`` of a classmethod, typed as the
        # enclosing class; attribute keys and calls through it accept subclasses as ``self.x`` does (``owners``,
        # ``virtual``). ``cls_receiver`` tells the two apart where calling the receiver itself matters: ``cls()``
        # constructs, ``self()`` calls ``__call__``
        self.self_name = self.positional[0] if cls and kind in ("method", "property", "setter", "classmethod") \
            and self.positional else None
        self.cls_receiver = (kind == "classmethod" or node.name == "__new__") and self.self_name is not None
        self.is_async = isinstance(node, ast.AsyncFunctionDef)
        self.is_gen = any(isinstance(n, (ast.Yield, ast.YieldFrom)) for n in _own_nodes(node))
        self.first_line = min([d.lineno for d in node.decorator_list] + [node.lineno])
        self.imports: dict[str, tuple] = {}
        self.assigns: dict[str, list] = {}
        self.for_iters: dict[str, list] = {}       # loop variable -> the iterables it is bound from
        self.for_pairs: dict[str, list] = {}       # `for k, v in d.items()`: v -> [(iterable, 1)]
        self.unpacks: dict[str, list] = {}         # `a, b = f()`: b -> [(value, 1)] (types only)
        self.elem_stores: list[tuple] = []         # (container expr, value expr, "item" | "seq") stores
        self.other_binds: set[str] = set()         # names bound some other way (unpacking, with, except, +=)
        self.anns: dict[str, list] = {}
        self.locals: set[str] = set(self.params)
        self.globals: set[str] = set()
        self.attr_assigns: list[tuple] = []       # (Attribute target, value, annotation)
        self.attr_unpacks: list[tuple] = []       # `self.a, b = f()`: (target, value, 0), like unpacks
        self.call_nodes: list[ast.Call] = []
        self.returns: list = []
        self.nested: set[str] = set()
        # filled by the walk
        self.calls: list[tuple] = []              # (targets, line, held, status, text, span)
        self.accs: list[_Acc] = []
        self.starts: list[tuple] = []             # (kind, model, target exprs, call, via, note)
        # a thread constructor given this function's own ``*args`` / ``**kwargs``, the target among them:
        # (kind, model, call, via, the target's position at a call site of this function, or None)
        self.fwd_starts: list[tuple] = []
        self.spans: dict[tuple, list] = {}        # AST span -> nodes (for instruction matching)
        self.acquires: list[tuple] = []           # (lock, line, locks held before, try-lock?) taken here
        self.acquire_via: dict[tuple, str] = {}   # (lock, line) -> the @contextmanager helper that takes it
        self.line_locks: dict[int, frozenset] = {}   # per line of the own body, the locks held there
        self.fstores: list[ast.Call] = []         # calls of module functions that may store into argument 0
        self.loop_calls: set[int] = set()         # ids of call nodes inside a loop (for/while/comprehension)
        self.while_spans: set[tuple] = set()      # spans of call nodes inside a while loop
        self.arg_edges: list[tuple] = []          # ("arg:" call entry, call node, argument node)
        self.blocking: list[dict] = []            # blocking calls made here (raw; see _Walk._blocking)
        self.start_groups: dict[int, tuple] = {}  # id(start call) -> ("pool" | "loop", key): one context per key
        # spans of the coroutine calls handed to a task start (``ensure_future(self._routine())``, also through a
        # project helper): the call only creates the coroutine; its body runs in the task's context, not here
        self.task_args: set[tuple] = set()
        # spans of the coroutine calls handed to ``asyncio.run`` (a subset of ``task_args``): the
        # coroutine runs to completion on the calling thread's new event loop, so a thread context follows them
        self.run_args: set[tuple] = set()
        # callables handed to a server the running asyncio loop dispatches
        # (``asyncio.start_server(cb)``, ``start_unix_server(cb)``): (targets, line, held, api)
        self.loop_cbs: list[tuple] = []
        # ``os.fork()`` call sites (line, locks held) and ``os.register_at_fork`` callbacks registered here
        self.fork_sites: list[tuple] = []
        self.at_fork: list[str] = []
        self.at_fork_roles: dict[str, set] = {}   # callback -> the keywords it was registered under
        # ``X.run_forever()`` / ``X.run_until_complete(...)`` on a library loop: (loop key, line, api);
        # and ``asyncio.run_coroutine_threadsafe(coro, X)`` start sites: id(call) -> X's loop key
        self.loop_runs: list[tuple] = []
        self.tsafe: dict[int, str | None] = {}
        # span of a resolved project call (or property access) -> the callee's receiver (owner paths, ``owner_desc``):
        # "self" (the same object as this method's receiver), frozenset of owner attribute keys, or None
        self.call_recv: dict[tuple, object] = {}
        # accesses of objects shared with a thread or pool task this function starts or runs
        # (``index/start_sharing.py``); kept apart from ``accs``, which confirm, repro and the census read
        self.start_shared_accs: list = []
        # accesses of shared-memory objects and process lifecycles (``index/process_sharing.py``);
        # kept apart from ``accs`` like ``start_shared_accs``
        self.process_shared_accs: list = []


class _Acc:
    __slots__ = ("state", "rw", "line", "span", "ops", "held", "via", "sync", "construction", "idx", "name", "recv",
                 "sharing")

    def __init__(self, state, rw, line, span, ops, held, via, sync=False, construction=False, name="", recv=None):
        self.state, self.rw, self.line, self.span, self.ops = state, rw, line, span, ops
        self.held, self.via, self.sync, self.construction, self.idx = held, via, sync, construction, None
        self.name = name                          # the alias the code used, when it is not ``state``
        # the receiver whose object holds the state (owner paths, ``_Engine.owner_desc``): "self" (the
        # method's own receiver: its owner is the one the call path gives), the owner attribute keys
        # (``self.protocol.a`` -> frozenset({``mod.Conn.protocol``})), or None (unknown: any object)
        self.recv = recv
        # (``index/start_sharing.py``): ("starter" | "callee", context ids) for an access of an object shared with
        # a started thread; None for every other access
        self.sharing = None


class _Res:
    __slots__ = ("targets", "status", "text", "ctor", "bound", "ctors")

    def __init__(self, targets, status, text, ctor=None, bound=True, ctors=()):
        self.targets, self.status, self.text, self.ctor, self.bound = targets, status, text, ctor, bound
        self.ctors = ctors                        # classes a call of a class object constructs


def _own_nodes(fn):
    """The nodes of a function's own body: not those of nested functions, classes or lambdas."""
    stack = list(fn.body) if hasattr(fn, "body") and isinstance(fn.body, list) else [fn.body]
    while stack:
        n = stack.pop()
        yield n
        for c in ast.iter_child_nodes(n):
            if not isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                stack.append(c)


def _cm_kind(fn) -> str | None:
    """"sync" for a generator decorated ``@contextmanager`` (``contextlib.contextmanager``), "async" for
    ``@asynccontextmanager``; else None."""
    if not fn.is_gen:
        return None
    for d in fn.node.decorator_list:
        n = _last_name(d) if not isinstance(d, ast.Call) else ""
        if n == "contextmanager":
            return "sync"
        if n == "asynccontextmanager":
            return "async"
    return None


# "file:line (call text in <registering function>)": the function that registered a callback context
_REGISTERED_IN = re.compile(r" in ([\w.]+)\)\s*$")


def _os_callback(ctx) -> bool:
    """A callback registered with ``atexit`` or ``signal.signal``: outside the loop, or between any two bytecodes
    of the main thread."""
    return any("atexit.register" in ev or "signal.signal" in ev for ev in ctx.evidence)


def _coroutine_def(fn) -> bool:
    """Is ``fn`` coroutine code, whose own await/yield suspends the task that runs it: an ``async def`` (an async
    generator too), an ``__await__`` method, or a generator decorated ``@types.coroutine`` / ``@asyncio.coroutine``."""
    if fn.is_async or fn.node.name == "__await__":
        return True
    return fn.is_gen and any(_last_name(d) == "coroutine" for d in fn.node.decorator_list)


def _class_body_values(node: ast.ClassDef) -> list[tuple]:
    """(name, value) of every ``name = value`` in a class body, also inside ``if`` / ``try`` blocks of the body
    (``if multiprocessing.get_start_method() == "forkserver": _mp_context = ...``), which ``_Cls.class_values``
    (the body's top level) leaves out. Read only by the class-bound factory rule and the process-pool context flow."""
    out: list[tuple] = []

    def walk(stmts):
        for s in stmts:
            if isinstance(s, ast.Assign):
                out.extend((t.id, s.value) for t in s.targets if isinstance(t, ast.Name))
            elif isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name) and s.value is not None:
                out.append((s.target.id, s.value))
            elif isinstance(s, ast.If):
                walk(s.body)
                walk(s.orelse)
            elif isinstance(s, ast.Try):
                walk(s.body)
                for h in s.handlers:
                    walk(h.body)
                walk(s.orelse)
                walk(s.finalbody)
    walk(node.body)
    return out


def _span(n) -> tuple:
    return (n.lineno, n.col_offset, n.end_lineno, n.end_col_offset)


_INLINE_C_BUILTINS = {"len": 1, "isinstance": 2, "type": 1}


def _inline_c_builtin(e, fn, node) -> str | None:
    """The name of a C builtin call CPython 3.13+ may specialise inline, with no eval-breaker
    check after it once specialised (len/isinstance/type with their exact arity, no keywords);
    None otherwise. Mirrors confirm.py's ``_inline_c_call`` builtin branch."""
    if not isinstance(node, ast.Call) or node.keywords:
        return None
    try:
        ref = e.expr_ref(node.func, fn)
    except Exception:  # noqa: BLE001 - an analysis error is not knowledge
        return None
    if ref is not None and ref[0] == "builtin" and _INLINE_C_BUILTINS.get(ref[1]) == len(node.args):
        return ref[1]
    return None


def _last_name(e) -> str:
    if isinstance(e, ast.Attribute):
        return e.attr
    if isinstance(e, ast.Name):
        return e.id
    if isinstance(e, ast.Call):
        return _last_name(e.func)
    return ""


def _loop_receiver(e) -> bool:
    """A receiver whose attribute chain names a loop: ``self.hub.loop``,
    ``self.loop``, ``hub.loop`` (the gevent Loop hand-off shape)."""
    names = set()
    while isinstance(e, ast.Attribute):
        names.add(e.attr)
        e = e.value
    if isinstance(e, ast.Name):
        names.add(e.id)
    return "loop" in names


_CFFI_COMPONENTS = frozenset({"ffi", "cffi", "ffilib"})


def _cffi_receiver(func) -> bool:
    """A call through a cffi handle: an ``ffi``-flavoured component (``ffi``, ``cffi``, ``ffilib``)
    in the receiver chain (``self.ffi_lib.queue_send``) or the receiver name (``ffi.dlopen``). cffi
    releases the GIL around every C call, so any call through it may park before its effect. Conventional:
    a handle named anything else (``self.lib``) is missed, and stays uncertain as before."""
    x = func.value if isinstance(func, ast.Attribute) else None
    while isinstance(x, ast.Attribute):
        if any(part in _CFFI_COMPONENTS for part in x.attr.lower().split("_")):
            return True
        x = x.value
    return isinstance(x, ast.Name) and x.id.lower() in _CFFI_COMPONENTS


def _text(e) -> str:
    try:
        return ast.unparse(e)[:80]
    except Exception:  # noqa: BLE001
        return "?"


class _Engine:
    def __init__(self, index: CodeIndex):
        self.index = index
        self.root = Path(index.root)
        self.files: dict[str, _File] = {}
        self.dotted_rel: dict[str, str] = {}
        self.fns: dict[str, _Fn] = {}
        self.classes: dict[str, _Cls] = {}
        self.children: dict[str, set[str]] = {}
        self.method_names: set[str] = set()
        self.attr_names: set[str] = set()
        self.prop_names: set[str] = set()
        self.attr_types: dict[tuple, set] = {}
        self.shadow_stores: dict[tuple, set] = {}     # (class, method) -> callables stored over it
        self.param_types: dict[tuple, set] = {}
        self.ret_types: dict[str, set] = {}
        self.global_types: dict[str, set] = {}
        self.elem_types: dict[str, frozenset] = {}    # container state key -> classes of its elements
        self.elem_how: dict[str, set] = {}            # container state key -> {"item", "seq"} store kinds
        self.state_globals: set[str] = set()
        self._cache: dict = {}
        self._mro: dict[str, list[str]] = {}
        self.codes: dict[str, object] = {}
        self.unresolved_accesses = 0
        # lock keys ``function:local`` of locks a function builds afresh on each call (``fresh_lock``):
        # keyed, so tags and acquisitions still name them, but never counted as held between threads
        self.fresh_locks: set[str] = set()
        self._fresh_cache: dict[tuple, bool] = {}
        # class objects held in parameters and attributes (``emitter_class`` -> the classes it may be)
        self.cls_param: dict[tuple, set] = {}
        self.cls_attr: dict[tuple, set] = {}
        self.cls_body: dict[tuple, set] = {}      # (class, name) bound to a class object in a class body
        self._fstored: set[str] = set()
        self.disputed: set[tuple] = set()            # (__init__, param): construction sites disagree
        self.cm_locks: dict[str, frozenset] = {}     # @contextmanager helper -> locks held at every yield
        self._param_src: dict[tuple, tuple] = {}
        # one object under two names: raw name (state key, or ``function.param``) -> canonical state key
        self.canon: dict[str, str] = {}
        # ``function.param`` -> container state, when every call site passes an element of it
        self.elem_binds: dict[str, str] = {}
        self.alias_names: dict[str, list] = {}       # canonical -> its other names
        self.alias_evidence: dict[str, list] = {}    # canonical -> "name <- source (where)" lines
        self.may_alias: dict[str, list] = {}         # name -> state items it may hold (not merged)
        ct = getattr(index, "ctypes_targets", None)
        self.ctypes = ct() if callable(ct) else {"libs": {}, "targets": {}}
        self._implicit_binds: list[tuple] = []        # (file, table, name, binding, absolute module)
        self._load()

    # -- loading ----------------------------------------------------------------------------
    def _load(self) -> None:
        mods = {s.file: s.name for s in self.index.symbols.values() if s.kind == "module"}
        for rel, dotted in sorted(mods.items()):
            # the text the index parsed: a Python 2 file's line-preserving rewrite (``CodeIndex.source_text``)
            st = getattr(self.index, "source_text", None)
            source = st(rel) if callable(st) else (self.root / rel).read_text(errors="replace")
            try:
                tree = ast.parse(source, filename=rel)
            except (SyntaxError, ValueError):
                continue
            self.files[rel] = _File(rel, dotted, source, tree, rel.endswith("__init__.py"))
            self.dotted_rel[dotted] = rel
        for f in self.files.values():
            self._collect(f)
        for fn in self.fns.values():
            for n in _own_nodes(fn.node):
                if isinstance(n, (ast.Import, ast.ImportFrom)):
                    self._imports(fn.f, n, fn.imports)
        self._check_implicit()
        for c in self.classes.values():
            for b in c.node.bases:
                r = self.expr_ref(b, None, f=c.f)
                if r and r[0] == "class" and r[1] != c.q:
                    c.bases.append(r[1])
                    self.children.setdefault(r[1], set()).add(c.q)
                else:
                    chased = self._dynamic_bases(r, 0, set()) if r else []
                    if chased:
                        for q in chased:
                            if q != c.q and q not in c.bases:
                                c.bases.append(q)
                                self.children.setdefault(q, set()).add(c.q)
                    else:
                        c.ext_bases.append(r[1] if r and r[0] in ("ext", "builtin") else _text(b))
            if any(_last_name(d) == "dataclass" for d in c.node.decorator_list):
                c.dunders |= {"__eq__"}
        for fn in self.fns.values():
            self._scan_function(fn)
        for f in self.files.values():
            for name, values in f.module_assigns.items():
                if any(_is_container(v) for v in values if v is not None):
                    f.state.add(name)
        for f in self.files.values():
            for name in f.state:
                self.state_globals.add(f"{f.dotted}.{name}")

    def _implicit(self, f: _File, name: str) -> str:
        """Python 2's implicit relative import (``CodeIndex.import_target``): ``import x`` inside a package names
        the sibling module when no top-level ``x`` exists."""
        it = getattr(self.index, "import_target", None)
        return it(name, f.rel) if callable(it) else name

    def _imports(self, f: _File, n, table) -> None:
        if isinstance(n, ast.Import):
            for a in n.names:
                full = self._implicit(f, a.name)
                if a.asname:
                    table[a.asname] = ("import", full)
                else:
                    table[a.name.split(".")[0]] = ("import", full[:len(full) - len(a.name)] + a.name.split(".")[0])
                if full != a.name:                # an implicit relative import: checked once every file is read
                    key = a.asname or a.name.split(".")[0]
                    self._implicit_binds.append((f, table, key, table[key], (a.asname and a.name) or key))
        elif isinstance(n, ast.ImportFrom):
            base = self._implicit(f, n.module or "") if not n.level else (n.module or "")
            if n.level:
                parts = f.dotted.split(".") if f.is_pkg else f.dotted.split(".")[:-1]
                up = parts[:len(parts) - (n.level - 1)] if n.level > 1 else parts
                base = ".".join(up + ([base] if base else []))
            for a in n.names:
                if a.name != "*":
                    table[a.asname or a.name] = ("from", (base, a.name))
                    if not n.level and base != (n.module or ""):
                        self._implicit_binds.append((f, table, a.asname or a.name, table[a.asname or a.name],
                                                     n.module))

    def _module_binds(self, dotted: str, name: str) -> bool | None:
        """Does project module ``dotted`` bind ``name`` at module level (a def, class, import or assignment), or
        have a submodule of that name? None when a star import makes it unknowable."""
        if f"{dotted}.{name}" in self.dotted_rel:
            return True
        rel = self.dotted_rel.get(dotted)
        if rel not in self.files:
            return None
        f = self.files[rel]
        if name in f.names:
            return True
        if any(isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names) for n in ast.walk(f.tree)):
            return None
        if any(isinstance(n, ast.Global) and name in n.names for n in ast.walk(f.tree)):
            return True                           # bound by a function's ``global`` assignment
        return False

    def _check_implicit(self) -> None:
        """Python 2's implicit relative import is the reading only when it
        works. ``from threading import Thread`` in ``pkg/worker.py`` names ``pkg.threading`` under Python 2
        only if that module binds ``Thread`` (else the import fails); when the sibling ``threading.py`` does not, the
        file is Python 3 code and the import is the standard library's: its ``Thread`` subclasses are threads. Same
        for ``import threading``: when the file uses ``threading.<name>`` for a name the sibling module does not bind,
        it is the absolute module. A star import in the sibling leaves the implicit reading (unknowable)."""
        for f, table, key, val, absolute in self._implicit_binds:
            if table.get(key) != val:
                continue
            if val[0] == "from":
                sib, attr = val[1]
                if self._module_binds(sib, attr) is False:
                    table[key] = ("from", (absolute, attr))
            else:
                sib = val[1]
                used = {n.attr for n in ast.walk(f.tree) if isinstance(n, ast.Attribute)
                        and isinstance(n.value, ast.Name) and n.value.id == key}
                if any(self._module_binds(sib, u) is False for u in used):
                    table[key] = ("import", absolute)

    def _collect(self, f: _File) -> None:
        def walk(nodes, prefix, cls, outer, module_level):
            stubs = overload_stubs(nodes)          # @overload stubs: the implementation is the function
            for n in nodes:
                if id(n) in stubs:
                    continue
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    base = f"{prefix}.{n.name}"
                    decs = [_text(d) for d in n.decorator_list]
                    kind = "function"
                    if cls:
                        kind = "method"
                        if any(d in ("staticmethod",) for d in decs):
                            kind = "staticmethod"
                        elif any(d == "classmethod" for d in decs):
                            kind = "classmethod"
                        elif any(d.split(".")[-1] in ("property", "cached_property") for d in decs):
                            kind = "property"
                        elif any(d.endswith(".setter") or d.endswith(".deleter") for d in decs):
                            kind = "setter"
                    q = base if base not in self.fns and kind != "setter" else f"{base}#{n.lineno}"
                    fn = _Fn(q, base, f, n, cls, outer, kind)
                    self.fns[q] = fn
                    if outer and not cls:
                        self.fns[outer].nested.add(n.name)
                    if cls:
                        c = self.classes[cls]
                        if kind == "setter":
                            c.setters[n.name] = q
                        else:
                            c.methods.setdefault(n.name, q)
                            self.method_names.add(n.name)
                            if kind == "property":
                                c.props[n.name] = q
                                self.prop_names.add(n.name)
                            if n.name.startswith("__") and n.name.endswith("__"):
                                c.dunders.add(n.name)
                    elif module_level:
                        f.names.setdefault(n.name, ("func", q))
                    walk(n.body, base, None, q, False)
                elif isinstance(n, ast.ClassDef):
                    q = f"{prefix}.{n.name}"
                    if q not in self.classes:
                        self.classes[q] = _Cls(q, f, n)
                    if module_level:
                        f.names.setdefault(n.name, ("class", q))
                    elif outer:
                        self.fns[outer].nested.add(n.name)
                    walk(n.body, q, q, outer, False)
                    for s in n.body:
                        if isinstance(s, ast.Assign):
                            for t in s.targets:
                                if isinstance(t, ast.Name):
                                    cq = self.classes[q]
                                    if self._property_call(cq, t.id, s.value):
                                        continue          # ``x = property(_get_x, _set_x)``
                                    if isinstance(s.value, ast.Name) and s.value.id in cq.methods \
                                            and t.id not in cq.methods and s.value.id not in cq.props:
                                        cq.methods[t.id] = cq.methods[s.value.id]     # add_callback = add_cb_ts
                                        self.method_names.add(t.id)
                                        continue
                                    cq.class_values.append((t.id, s.value, None))
                                    cq.attrs.add(t.id)
                        elif isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name):
                            self.classes[q].class_values.append((s.target.id, s.value, s.annotation))
                            self.classes[q].attrs.add(s.target.id)
                elif module_level and isinstance(n, (ast.Import, ast.ImportFrom)):
                    self._imports(f, n, f.names)
                elif module_level and isinstance(n, (ast.Assign, ast.AnnAssign)):
                    targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                    for t in targets:
                        for e in (t.elts if isinstance(t, ast.Tuple) else [t]):
                            if isinstance(e, ast.Name):
                                f.names.setdefault(e.id, ("global", f"{f.dotted}.{e.id}"))
                                f.module_assigns.setdefault(e.id, []).append(n.value if not isinstance(t, ast.Tuple)
                                                                             else None)
                elif isinstance(n, (ast.If, ast.Try, ast.With)) or (hasattr(ast, "TryStar") and isinstance(n, ast.TryStar)):
                    for block in ("body", "orelse", "finalbody"):
                        walk(getattr(n, block, []) or [], prefix, cls, outer, module_level)
                    for h in getattr(n, "handlers", []) or []:
                        walk(h.body, prefix, cls, outer, module_level)

        walk(f.tree.body, f.dotted, None, None, True)
        stack = list(f.tree.body)                 # module-level code: construction sites bind parameters too
        while stack:
            n = stack.pop()
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                continue
            if isinstance(n, ast.Call):
                f.calls.append(n)
            stack.extend(ast.iter_child_nodes(n))

    def _scan_function(self, fn: _Fn) -> None:
        for n in _own_nodes(fn.node):
            if isinstance(n, (ast.Import, ast.ImportFrom)):
                for k in list(fn.imports):        # bound in ``_load`` (checked with every file read)
                    fn.locals.add(k)
            elif isinstance(n, ast.Global):
                fn.globals |= set(n.names)
            elif isinstance(n, ast.Call):
                fn.call_nodes.append(n)
                f = n.func
                if isinstance(f, ast.Attribute) and f.attr in _ELEM_ADDERS and not n.keywords:
                    i, how = _ELEM_ADDERS[f.attr]
                    if len(n.args) == i + 1 and not any(isinstance(a, ast.Starred) for a in n.args):
                        fn.elem_stores.append((f.value, n.args[i], how))
                if _last_name(f) in _ARG0_MUTATOR_NAMES and len(n.args) >= 2:
                    fn.fstores.append(n)                  # heapq.heappush(self.h, x): resolved in infer()
            elif isinstance(n, ast.Return) and n.value is not None:
                fn.returns.append(n.value)
            elif isinstance(n, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                ann = n.annotation if isinstance(n, ast.AnnAssign) else None
                for t in targets:
                    if not isinstance(n, ast.AugAssign) and n.value is not None:
                        if isinstance(t, ast.Subscript) and not isinstance(t.slice, ast.Slice):
                            fn.elem_stores.append((t.value, n.value, "item"))     # d[k] = v
                        elif isinstance(t, ast.Attribute) and isinstance(n.value, (ast.List, ast.Tuple, ast.Set)):
                            fn.elem_stores += [(t, v, "seq") for v in n.value.elts
                                               if not isinstance(v, ast.Starred)]
                        elif isinstance(t, ast.Attribute) and isinstance(n.value, ast.Dict):
                            fn.elem_stores += [(t, v, "item") for k, v in zip(n.value.keys, n.value.values)
                                               if k is not None]
                    single = not isinstance(t, (ast.Tuple, ast.List))
                    for e in (t.elts if not single else [t]):
                        if isinstance(e, ast.Starred):
                            e = e.value
                        if isinstance(e, ast.Name):
                            fn.locals.add(e.id)
                            if single and not isinstance(n, ast.AugAssign) and n.value is not None:
                                fn.assigns.setdefault(e.id, []).append(n.value)
                            else:
                                fn.other_binds.add(e.id)
                                if not single and n.value is not None and not any(
                                        isinstance(x, ast.Starred) for x in t.elts):
                                    fn.unpacks.setdefault(e.id, []).append((n.value, t.elts.index(e)))
                            if ann is not None:
                                fn.anns.setdefault(e.id, []).append(ann)
                        elif isinstance(e, ast.Attribute):
                            fn.attr_assigns.append((e, n.value if single and not isinstance(n, ast.AugAssign)
                                                    else None, ann))
                            if not single and n.value is not None and not any(
                                    isinstance(x, ast.Starred) for x in t.elts):
                                fn.attr_unpacks.append((e, n.value, t.elts.index(e)))   # mirror unpacks
                            if isinstance(e.value, ast.Name) and e.value.id == fn.self_name:
                                self.classes[fn.cls].attrs.add(e.attr)
                            self.attr_names.add(e.attr)
            elif isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)):
                t = n.target
                if isinstance(n, (ast.For, ast.AsyncFor)) and isinstance(t, ast.Tuple) and len(t.elts) == 2 \
                        and isinstance(t.elts[1], ast.Name):
                    fn.for_pairs.setdefault(t.elts[1].id, []).append(n.iter)    # for k, v in d.items()
                for e in ast.walk(n.target):
                    if isinstance(e, ast.Name):
                        fn.locals.add(e.id)
                        if isinstance(n, (ast.For, ast.AsyncFor)) and n.target is e:
                            fn.for_iters.setdefault(e.id, []).append(n.iter)
                        else:
                            fn.other_binds.add(e.id)
            elif isinstance(n, (ast.With, ast.AsyncWith)):
                for it in n.items:
                    if it.optional_vars is not None:
                        for e in ast.walk(it.optional_vars):
                            if isinstance(e, ast.Name):
                                fn.locals.add(e.id)
                                fn.other_binds.add(e.id)
            elif isinstance(n, ast.ExceptHandler) and n.name:
                fn.locals.add(n.name)
                fn.other_binds.add(n.name)
            elif isinstance(n, ast.NamedExpr):
                fn.locals.add(n.target.id)
                fn.assigns.setdefault(n.target.id, []).append(n.value)
        # self attributes assigned in nested functions of a method count for the class
        if fn.cls is None and fn.outer:
            owner = self._method_owner(fn)
            if owner is not None:
                for e, _, _ in fn.attr_assigns:
                    if isinstance(e.value, ast.Name) and e.value.id == owner.self_name:
                        self.classes[owner.cls].attrs.add(e.attr)
        fn.locals -= fn.globals
        self._mark_loops(fn)

    @staticmethod
    def _mark_loops(fn: _Fn) -> None:
        """The call nodes of ``fn``'s own body that run inside a loop (a for/while body or test, a
        comprehension's element), and the spans of those inside a while loop."""
        comps = (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)
        stack = [(fn.node, False, False)]
        while stack:
            n, loop, wh = stack.pop()
            for ch in ast.iter_child_nodes(n):
                if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                    continue
                l2, w2 = loop, wh
                if isinstance(n, ast.While) and (ch is n.test or any(ch is s for s in n.body)):
                    l2, w2 = True, True
                elif isinstance(n, (ast.For, ast.AsyncFor)) and any(ch is s for s in n.body):
                    l2 = True
                elif isinstance(n, comps) and not (n.generators and ch is n.generators[0]):
                    l2 = True
                elif isinstance(n, ast.comprehension) and ch is not n.iter:
                    l2 = True
                if isinstance(ch, ast.Call) and l2:
                    fn.loop_calls.add(id(ch))
                    if w2:
                        fn.while_spans.add(_span(ch))
                stack.append((ch, l2, w2))

    def _method_owner(self, fn: _Fn) -> _Fn | None:
        g = fn
        while g is not None and g.cls is None:
            g = self.fns.get(g.outer) if g.outer else None
        return g

    # -- names ------------------------------------------------------------------------------
    def _follow(self, t, seen=None):
        kind, val = t
        if kind == "import":
            if val in self.dotted_rel or any(d.startswith(val + ".") for d in self.dotted_rel):
                return ("module", val)
            return ("ext", val)
        if kind == "from":
            base, attr = val
            sub = f"{base}.{attr}" if base else attr
            if sub in self.dotted_rel:
                return ("module", sub)
            if base in self.dotted_rel:
                seen = seen or set()
                if (base, attr) in seen:
                    return None
                seen.add((base, attr))
                inner = self.files[self.dotted_rel[base]].names.get(attr)
                return self._follow(inner, seen) if inner else None
            if base.split(".")[0] in {d.split(".")[0] for d in self.dotted_rel}:
                return None                       # a project module absent from this clone
            return ("ext", sub)
        return t

    def binder(self, fn: _Fn | None, name: str) -> _Fn | None:
        g = fn
        while g is not None:
            if name in g.locals and name not in g.imports:
                return g
            g = self.fns.get(g.outer) if g.outer else None
        return None

    def nested_def(self, fn: _Fn | None, name: str) -> tuple | None:
        g = fn
        while g is not None:
            if name in g.nested:
                q = f"{g.base}.{name}"
                if q in self.fns:
                    return ("func", q)
                if q in self.classes:
                    return ("class", q)
            g = self.fns.get(g.outer) if g.outer else None
        return None

    def ref(self, name: str, fn: _Fn | None, f: _File | None = None):
        nd = self.nested_def(fn, name)
        if nd:
            return nd
        g = fn
        while g is not None:
            if name in g.imports:
                return self._follow(g.imports[name])
            g = self.fns.get(g.outer) if g.outer else None
        f = f or (fn.f if fn else None)
        t = f.names.get(name) if f else None
        if t is None:
            return ("builtin", name) if hasattr(builtins, name) else None
        return self._follow(t)

    def expr_ref(self, e, fn: _Fn | None, f: _File | None = None):
        """What a Name/Attribute chain names at module level: a module, class, function, global or an
        external name; None for a local value or anything else."""
        if isinstance(e, ast.Name):
            if self.binder(fn, e.id) is not None:
                return None
            return self.ref(e.id, fn, f)
        if isinstance(e, ast.Attribute):
            r = self.expr_ref(e.value, fn, f)
            if r is None:
                return None
            if r[0] == "module":
                sub = f"{r[1]}.{e.attr}"
                if sub in self.dotted_rel:
                    return ("module", sub)
                rel = self.dotted_rel.get(r[1])
                t = self.files[rel].names.get(e.attr) if rel in self.files else None
                return self._follow(t) if t else None
            if r[0] in ("ext", "builtin"):
                return ("ext", f"{r[1]}.{e.attr}")
            if r[0] == "class":
                m = self.lookup(r[1], e.attr)
                return ("func", m) if m else None
        return None

    def ext_name(self, e, fn) -> str:
        r = self.expr_ref(e, fn)
        return r[1] if r and r[0] in ("ext", "builtin") else ""

    def module_values(self, e, fn: _Fn | None) -> set[str]:
        """The project modules an expression may hold: a loop variable bound only from list/tuple
        literals whose every element names one (``for m in [pins, mcu]``). Anything else
        (another binding, a non-literal iterable, a non-module element) gives nothing."""
        if not isinstance(e, ast.Name) or fn is None:
            return set()
        b = self.binder(fn, e.id)
        if b is None or e.id not in b.for_iters or e.id in b.params \
                or e.id in b.assigns or e.id in b.other_binds:
            return set()
        out = set()
        for it in b.for_iters[e.id]:
            if not isinstance(it, (ast.List, ast.Tuple)) or not it.elts:
                return set()
            mods = set()
            for x in it.elts:
                r = None if isinstance(x, ast.Starred) else self.expr_ref(x, b)
                if r is None or r[0] != "module" or r[1] not in self.dotted_rel:
                    return set()
                mods.add(r[1])
            out |= mods
        return out

    def _alias_classes(self, f: _File, name: str) -> set[str]:
        """The project classes a module attribute is assigned only (``Reactor = PollReactor``):
        every value a class name or class attribute, else nothing."""
        vals = [v for v in f.module_assigns.get(name, []) if v is not None]
        if not vals:
            return set()
        out = set()
        for v in vals:
            if isinstance(v, ast.Name):
                t = f.names.get(v.id)
                t = self._follow(t) if t else None
            elif isinstance(v, ast.Attribute):
                t = self.expr_ref(v, None, f)
            else:
                return set()
            if t is None or t[0] != "class":
                return set()
            out.add(t[1])
        return out

    def _dynamic_bases(self, r: tuple | None, depth: int, seen: set[str]) -> list[str]:
        """Bases of a metaclass-created class (``Component = HandlerMetaClass("Component",
        (BaseComponent,), {})``): a base resolving to such an assignment
        splices the call's inner bases in. The shape is the ``type(name, bases, dict)``
        protocol exactly (the assigned name matches the created one, the second argument is
        the bases tuple), and the callee resolves to ``type`` or a class whose direct bases
        include ``type``; anything else contributes nothing. Inner bases resolving to further
        dynamic classes recurse (depth 4)."""
        if r is None or depth > 4 or r[0] not in ("global", "local") or "." not in r[1]:
            return []
        mod, _, name = r[1].rpartition(".")
        rel = self.dotted_rel.get(mod)
        if rel is None or rel not in self.files or r[1] in seen:
            return []
        f = self.files[rel]
        out: list[str] = []
        for v in f.module_assigns.get(name, []) or []:
            if not isinstance(v, ast.Call) or len(v.args) < 2:
                continue
            if not (isinstance(v.args[0], ast.Constant) and v.args[0].value == name):
                continue
            if not isinstance(v.args[1], (ast.Tuple, ast.List)):
                continue
            t = self.expr_ref(v.func, None, f)
            if t is not None and t[0] == "builtin" and t[1] == "type":
                meta_ok = True
            elif t is not None and t[0] == "class" and t[1] in self.classes:
                meta_ok = any(self.expr_ref(b, None, self.classes[t[1]].f) == ("builtin", "type")
                              for b in self.classes[t[1]].node.bases)
            else:
                meta_ok = False
            if not meta_ok:
                continue
            for e in v.args[1].elts:
                br = self.expr_ref(e, None, f)
                if br is not None and br[0] == "class":
                    if br[1] not in out:
                        out.append(br[1])
                elif br is not None:
                    for q in self._dynamic_bases(br, depth + 1, seen | {r[1]}):
                        if q not in out:
                            out.append(q)
        return out

    def _global_alias_classes(self, dotted: str) -> set[str]:
        """The project classes a module global aliases (``IOLoop = Epoll`` under ``if``):
        the alias classes of the file that owns the ``module.Name`` dotted global."""
        mod, _, name = dotted.rpartition(".")
        rel = self.dotted_rel.get(mod)
        if not name or rel not in self.files:
            return set()
        return self._alias_classes(self.files[rel], name)

    # -- classes ----------------------------------------------------------------------------
    def mro(self, c: str) -> list[str]:
        if c not in self._mro:
            out: list[str] = []

            def visit(x):
                if x in out or x not in self.classes:
                    return
                out.append(x)
                for b in self.classes[x].bases:
                    visit(b)
            visit(c)
            self._mro[c] = out
        return self._mro[c]

    def subclasses(self, c: str) -> set[str]:
        out, stack = set(), [c]
        while stack:
            for s in self.children.get(stack.pop(), ()):
                if s not in out:
                    out.add(s)
                    stack.append(s)
        return out

    def lookup(self, c: str, m: str, skip_self: bool = False) -> str | None:
        for x in self.mro(c)[1 if skip_self else 0:]:
            if m in self.classes[x].methods:
                return self.classes[x].methods[m]
        return None

    def virtual(self, c: str, m: str) -> set[str]:
        out = set()
        t = self.lookup(c, m)
        if t:
            out.add(t)
        for s in self.subclasses(c):
            if m in self.classes[s].methods:
                out.add(self.classes[s].methods[m])
        return out

    def shadowed(self, c: str, m: str) -> set[str]:
        """Callables stored over method ``m`` on objects of ``c``'s hierarchy (header, "Call graph")."""
        if not self.shadow_stores:
            return set()
        out: set[str] = set()
        for x in set(self.mro(c)) | self.subclasses(c):
            out |= self.shadow_stores.get((x, m), set())
        return out

    def _shadow_store(self, target, value, fn) -> bool:
        """Record ``obj.m = f`` where ``obj``'s class hierarchy defines method ``m`` and ``f`` is a resolved callable."""
        if value is None or isinstance(value, ast.Lambda):
            return False
        m = target.attr
        if m not in self.method_names:
            return False
        owners = [t for t in self.types(target.value, fn) if t in self.classes]
        owners = [t for t in owners if any(m in self.classes[x].methods and m not in self.classes[x].props
                                           for x in set(self.mro(t)) | self.subclasses(t))]
        if not owners:
            return False
        fs = {g for g in self.func_refs(value, fn) if g in self.fns}
        if not fs:
            return False
        changed = False
        for t in owners:
            changed |= self._add(self.shadow_stores, (t, m), fs)
        return changed

    def _property_call(self, cq: _Cls, name: str, v) -> bool:
        """A class-body ``name = property(fget, fset, ...)`` whose getter (and setter, if any) are
        methods of the class is a property, as the decorator forms are: reading ``obj.name`` calls the getter and
        assigning it calls the setter (call edges and switch points), so ``name`` is no state item. A getter that is
        not such a method (a lambda) leaves it as before."""
        if not (isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id == "property"):
            return False
        args = {k.arg: k.value for k in v.keywords if k.arg}
        get = v.args[0] if v.args else args.get("fget")
        put = v.args[1] if len(v.args) > 1 else args.get("fset")
        if not (isinstance(get, ast.Name) and get.id in cq.methods):
            return False
        if put is not None and not (isinstance(put, ast.Name) and put.id in cq.methods):
            return False
        cq.props[name] = cq.methods[get.id]
        self.prop_names.add(name)
        if put is not None:
            cq.setters[name] = cq.methods[put.id]
        return True

    def prop(self, c: str, a: str) -> str | None:
        for x in self.mro(c):
            if a in self.classes[x].props:
                return self.classes[x].props[a]
            if a in self.classes[x].methods:
                return None
        return None

    def prop_backing(self, c: str, a: str) -> str | None:
        """The attribute a property aliases: a property with no setter whose body is exactly
        ``return self._x`` (a docstring allowed) reads and subscripts ``self._x``, so ``self.tasks``
        is state ``C._tasks`` (``tasks`` a property for ``_tasks``). Anything else
        (a setter, a computed body) stays skipped: the access reads the property, not an attribute."""
        q = self.prop(c, a)
        if q is None or any(a in self.classes[x].setters for x in self.mro(c)):
            return None
        gf = self.fns.get(q)
        if gf is None or gf.self_name is None:
            return None
        body = [n for n in gf.node.body if not (isinstance(n, ast.Expr)
                                                and isinstance(n.value, ast.Constant))]
        if len(body) != 1 or not isinstance(body[0], ast.Return) or body[0].value is None:
            return None
        v = body[0].value
        if isinstance(v, ast.Attribute) and isinstance(v.value, ast.Name) and v.value.id == gf.self_name:
            return v.attr
        return None

    def is_method(self, c: str, a: str) -> bool:
        return any(a in self.classes[x].methods and a not in self.classes[x].props for x in self.mro(c))

    def _stored_attr(self, c: str, a: str) -> bool:
        """Is ``a`` stored on ``self`` in a method of ``c`` or its bases? Then
        ``self.a`` may be the shadowing instance attribute, not the same-named method
        (``Application.response`` is both: the method handles the event, ``__call__`` unpacks the
        attribute over it), so the access is recorded. A method never so stored keeps the old rule:
        reading it reads the method."""
        return any(a in self.classes[x].attrs for x in self.mro(c))

    def has_ext_base(self, c: str) -> bool:
        return any(self.classes[x].ext_bases and self.classes[x].ext_bases != ["object"] for x in self.mro(c))

    def owners(self, c: str, a: str) -> list[str]:
        found = [x for x in self.mro(c) if a in self.classes[x].attrs]
        if found:
            return [found[-1]]
        subs = sorted({self.owners(s, a)[0] for s in self.subclasses(c) if a in self.classes[s].attrs})
        return subs or [c]

    def defines_attr(self, c: str, a: str) -> bool:
        """Does ``c`` (itself or a base) declare attribute ``a``?"""
        return c in self.classes and any(a in self.classes[x].attrs for x in self.mro(c))

    # -- types ------------------------------------------------------------------------------
    def ann(self, a, fn: _Fn | None, f: _File | None = None) -> set:
        if a is None:
            return set()
        if isinstance(a, ast.Constant) and isinstance(a.value, str):
            try:
                a = ast.parse(a.value, mode="eval").body
            except SyntaxError:
                return set()
        if isinstance(a, ast.BinOp) and isinstance(a.op, ast.BitOr):
            return self.ann(a.left, fn, f) | self.ann(a.right, fn, f)
        if isinstance(a, ast.Subscript) and _last_name(a.value) in ("Optional", "Union"):
            elts = a.slice.elts if isinstance(a.slice, ast.Tuple) else [a.slice]
            return set().union(*(self.ann(e, fn, f) for e in elts))
        if isinstance(a, (ast.Name, ast.Attribute)):
            r = self.expr_ref(a, fn, f)
            if r and r[0] == "class":
                return {r[1]} | self.subclasses(r[1])
            if r and r[0] in ("ext", "builtin") and r[1] not in ("Any", "typing.Any", "object"):
                return {"ext:" + r[1].split(".")[-1]}
        return set()

    def types(self, e, fn: _Fn | None, d: int = 0) -> frozenset:
        if e is None or d > 10:
            return EMPTY
        key = (id(e), fn.q if fn else None)
        hit = self._cache.get(key)
        if hit is not None:
            return hit
        self._cache[key] = EMPTY                 # a cycle reads nothing
        out = frozenset(self._types(e, fn, d))
        self._cache[key] = out
        return out

    def _types(self, e, fn, d) -> set:
        if isinstance(e, ast.Constant):
            return {"ext:" + type(e.value).__name__}
        for t, name in ((ast.Dict, "dict"), (ast.DictComp, "dict"), (ast.List, "list"), (ast.ListComp, "list"),
                        (ast.Set, "set"), (ast.SetComp, "set"), (ast.Tuple, "tuple"), (ast.JoinedStr, "str")):
            if isinstance(e, t):
                return {"ext:" + name}
        if isinstance(e, ast.Name):
            b = self.binder(fn, e.id)
            if b is not None:
                if e.id == b.self_name and b.cls:
                    return {b.cls}
                out = set()
                if e.id in b.params:
                    out |= self.param_types.get((b.q, e.id), set()) | self.ann(b.param_ann.get(e.id), b)
                for v in b.assigns.get(e.id, ()):
                    out |= self.types(v, b, d + 1)
                for a in b.anns.get(e.id, ()):
                    out |= self.ann(a, b)
                for it in b.for_iters.get(e.id, ()):
                    out |= self.iter_elems(it, b, d + 1)       # for m in self.d.values()
                for it in b.for_pairs.get(e.id, ()):
                    out |= self.pair_elems(it, b, d + 1)       # for k, m in self.d.items()
                for v, i in b.unpacks.get(e.id, ()):
                    out |= self.unpack_types(v, i, b, d + 1)   # ev, err = self._register_waiter()
                return out
            r = self.ref(e.id, fn)
            if r and r[0] == "global":
                return set(self.global_types.get(r[1], ()))
            return set()
        if isinstance(e, ast.Attribute):
            out = set()
            for t in self.types(e.value, fn, d + 1):
                if t in self.classes:
                    g = self.prop(t, e.attr)
                    if g:
                        out |= self.ret_types.get(g, set())
                        continue
                    for o in self.owners(t, e.attr):
                        out |= self.attr_types.get((o, e.attr), set())
            for t in self.class_object(e.value, fn, d):           # Logger._lock: a class attribute
                for o in self.class_attr_owners(t, e.attr):
                    out |= self.attr_types.get((o, e.attr), set())
            if not out:
                r = self.expr_ref(e, fn)
                if r and r[0] == "global":
                    out |= self.global_types.get(r[1], set())
            return out
        if isinstance(e, ast.Subscript) and isinstance(e.ctx, ast.Load) and not isinstance(e.slice, ast.Slice):
            return set(self.elems(e.value, fn, d + 1)[0])     # self.d[k]: an element
        if isinstance(e, ast.Call):
            if _last_name(e.func) == "cast" and len(e.args) == 2:
                t = self.types(e.args[1], fn, d + 1)
                return set(t) if t else self.ann(e.args[0], fn)
            f = e.func
            if e.args and not isinstance(e.args[0], ast.Starred) and _last_name(f) in _WEAK_NAMES:
                xn = self.ext_name(f, fn)
                if xn in _WEAK_PROXY:                 # weakref.proxy(x): every use acts on x
                    return set(self.types(e.args[0], fn, d + 1))
                if xn in _WEAK_REF:                   # weakref.ref(x): calling it gives x (or None)
                    return {"ext:ref"} | {_REF + t for t in self.types(e.args[0], fn, d + 1) if t in self.classes}
            if e.args and _last_name(f) == "__new__" and not isinstance(e.args[0], ast.Starred):
                cs = self.class_values(e.args[0], fn, d + 1)  # object.__new__(cls): an instance of cls
                if cs:
                    return cs
            if not e.args and not e.keywords:         # r() where r holds weakref.ref(x): x
                refs = {t[len(_REF):] for t in self.types(f, fn, d + 1) if t.startswith(_REF)}
                if refs:
                    return refs
            if e.args and _last_name(f) in ("heappop", "heapreplace", "heappushpop") \
                    and self.ext_name(f, fn) in _ARG0_GETTERS:
                el, _ = self.elems(e.args[0], fn, d + 1)      # heapq.heappop(self.h): an element of self.h
                if el:
                    return set(el)
            if isinstance(f, ast.Attribute) and f.attr in _ELEM_GETTERS:
                el, _ = self.elems(f.value, fn, d + 1)        # self.q.popleft(), self.d.pop(k), self.d.get(k)
                if el and not (self.types(f.value, fn, d + 1) & set(self.classes)):
                    return set(el)
            res = self.resolve_call(e, fn)
            if res.ctor:
                return {res.ctor}
            if res.ctors:
                return set(res.ctors)
            if res.status == "ext":
                return {"ext:" + res.text.split(".")[-1]}
            out = set()
            for t in res.targets:
                out |= self.ret_types.get(t, set())
            return out
        if isinstance(e, ast.IfExp):
            return set(self.types(e.body, fn, d + 1) | self.types(e.orelse, fn, d + 1))
        if isinstance(e, ast.BoolOp):
            return set().union(*(self.types(v, fn, d + 1) for v in e.values))
        if isinstance(e, ast.NamedExpr):
            return set(self.types(e.value, fn, d + 1))
        return set()

    def unpack_types(self, v, i: int, fn: _Fn | None, d: int = 0) -> set:
        """The classes of element ``i`` of a tuple value: a tuple literal, or a call of project functions
        that return tuple literals."""
        if d > 10:
            return set()
        if isinstance(v, (ast.Tuple, ast.List)):
            return set(self.types(v.elts[i], fn, d + 1)) if i < len(v.elts) else set()
        out = set()
        if isinstance(v, ast.Call):
            for t in self.resolve_call(v, fn).targets:
                g = self.fns.get(t)
                for r in (g.returns if g else ()):
                    if isinstance(r, ast.Tuple) and i < len(r.elts) and not isinstance(r.elts[i], ast.Starred):
                        out |= self.types(r.elts[i], g, d + 1)
        return out

    # -- container elements ---------------------------------------------------------------------
    def container_keys(self, e, fn: _Fn | None, d: int = 0) -> list[str]:
        """The state keys a container expression names (``self.d`` -> ``mod.C.d``, a module global, or
        a local bound only to such attributes), without counting anything as unresolved."""
        if fn is None or d > 10:
            return []
        cn = self.canon
        if isinstance(e, ast.Attribute):
            r = self.expr_ref(e, fn)
            if r is not None:
                return [cn.get(r[1], r[1])] if r[0] == "global" else []
            keys = set()
            for t in self.types(e.value, fn, d + 1):
                if t in self.classes and not self.prop(t, e.attr) and not self.is_method(t, e.attr):
                    keys |= {cn.get(k, k) for o in self.owners(t, e.attr) for k in [f"{o}.{e.attr}"]}
            return sorted(keys)
        if isinstance(e, ast.Name):
            if e.id in fn.globals:
                k = f"{fn.f.dotted}.{e.id}"
                return [cn.get(k, k)]
            b = self.binder(fn, e.id)
            if b is None:
                r = self.ref(e.id, fn)
                return [cn.get(r[1], r[1])] if r and r[0] == "global" else []
            if e.id in b.params and f"{b.q}.{e.id}" in cn:
                return [cn[f"{b.q}.{e.id}"]]       # a parameter that always holds one item's object
            if e.id in b.params or e.id in b.other_binds or e.id in b.for_iters or e.id == b.self_name:
                return []
            srcs = b.assigns.get(e.id, [])
            if not srcs or not all(isinstance(s, ast.Attribute) for s in srcs):
                return []
            keys = set()
            for s in srcs:
                ks = self.container_keys(s, b, d + 1)
                if not ks:
                    return []
                keys |= set(ks)
            return sorted(keys)
        return []

    def elems(self, e, fn: _Fn | None, d: int = 0) -> tuple[frozenset, set]:
        """The classes of the elements of a container expression and how they were stored ("item":
        ``d[k] = v``; "seq": ``append`` and the like). Empty when any container it names has none."""
        keys = self.container_keys(e, fn, d)
        if not keys:
            return EMPTY, set()
        out, hows = set(), set()
        for k in keys:
            t = self.elem_types.get(k)
            if not t:
                return EMPTY, set()
            out |= t
            hows |= self.elem_how.get(k, set())
        return frozenset(out), hows

    def iter_elems(self, it, fn: _Fn | None, d: int = 0) -> set:
        """The classes of what iterating ``it`` yields: ``d.values()``, a list, deque or set (not a
        mapping, whose iteration yields keys), through ``list()`` / ``sorted()`` / ``.copy()``."""
        if d > 10:
            return set()
        if isinstance(it, ast.Call):
            f = it.func
            if isinstance(f, ast.Name) and f.id in _ITER_WRAPPERS and len(it.args) == 1 \
                    and self.ref(f.id, fn) == ("builtin", f.id) and self.binder(fn, f.id) is None:
                return self.iter_elems(it.args[0], fn, d + 1)
            if isinstance(f, ast.Attribute) and not it.args and not it.keywords:
                if f.attr == "values":
                    return set(self.elems(f.value, fn, d + 1)[0])
                if f.attr == "copy":
                    return self.iter_elems(f.value, fn, d + 1)
            if self.ext_name(f, fn) == "itertools.chain" and it.args and not it.keywords \
                    and not any(isinstance(x, ast.Starred) for x in it.args):
                # ``for child in chain(self.consumers.values(), self.workers)``
                # yields each argument's elements; known only when every argument's are (as a literal's)
                sets = [self.iter_elems(x, fn, d + 1) for x in it.args]
                return set().union(*sets) if all(sets) else set()
            return set()
        if isinstance(it, (ast.Tuple, ast.List)):
            sets = [self.types(x, fn, d + 1) for x in it.elts if not isinstance(x, ast.Starred)]
            return set().union(*sets) if sets and all(sets) and len(sets) == len(it.elts) else set()
        el, hows = self.elems(it, fn, d + 1)
        if not el or hows != {"seq"} or self.types(it, fn, d + 1) & _MAPPINGS:
            return set()                           # a mapping (or maybe one) yields its keys
        return set(el)

    def pair_elems(self, it, fn: _Fn | None, d: int = 0) -> set:
        """The classes of the second name in ``for k, v in d.items()`` / ``enumerate(xs)``."""
        if d > 10 or not isinstance(it, ast.Call):
            return set()
        f = it.func
        if isinstance(f, ast.Attribute) and f.attr == "items" and not it.args and not it.keywords:
            return set(self.elems(f.value, fn, d + 1)[0])
        if isinstance(f, ast.Name) and self.binder(fn, f.id) is None and len(it.args) == 1:
            if f.id == "enumerate" and self.ref(f.id, fn) == ("builtin", f.id):
                return self.iter_elems(it.args[0], fn, d + 1)
            if f.id in _ITER_WRAPPERS and self.ref(f.id, fn) == ("builtin", f.id):
                return self.pair_elems(it.args[0], fn, d + 1)
        return set()

    def _agree(self, sets: list) -> frozenset:
        """The element classes of a container from the classes of every value stored into it: known
        only when every store has a class and all of them are one hierarchy (or one external type)."""
        if not sets or not all(sets):
            return EMPTY
        u = set().union(*sets)
        proj = {t for t in u if t in self.classes}
        if proj and proj != u:
            return EMPTY
        if not proj:
            return frozenset(u) if len(u) == 1 else EMPTY
        if not any(all(r in self.mro(t) for t in proj) for r in proj):
            return EMPTY
        return frozenset(u)

    def _infer_elems(self) -> bool:
        stores: dict[str, list] = {}
        hows: dict[str, set] = {}
        for fn in self.fns.values():
            for cont, val, how in fn.elem_stores:
                keys = self.container_keys(cont, fn)
                if not keys:
                    continue
                vals = set(self.types(val, fn))
                for k in keys:
                    stores.setdefault(k, []).append(vals)
                    hows.setdefault(k, set()).add(how)
        new = {k: self._agree(v) for k, v in stores.items()}
        new = {k: v for k, v in new.items() if v}
        changed = new != self.elem_types or hows != self.elem_how
        self.elem_types, self.elem_how = new, hows
        return changed

    def _add(self, table, key, values) -> bool:
        cur = table.setdefault(key, set())
        before = len(cur)
        cur |= {v for v in values}
        return len(cur) != before

    def infer(self) -> None:
        for _ in range(4):
            self._infer()
            new = self._ctor_disputes() - self.disputed
            if not new:
                break
            self.disputed |= new                   # a disputed parameter loses its classes: start over
            self.attr_types, self.param_types, self.ret_types, self.global_types = {}, {}, {}, {}
            self.shadow_stores = {}
            self.cls_param, self.cls_attr, self.elem_types, self.elem_how = {}, {}, {}, {}
            self.cls_body = {}
        self._cache = {}

    def _infer(self) -> None:
        for fn in self.fns.values():
            r = self.ann(fn.node.returns, fn)
            if r:
                self.ret_types.setdefault(fn.q, set()).update(r)
            for c in fn.fstores if fn.q not in self._fstored else ():   # heapq.heappush(self.h, x) / insort
                mod, _, name = self.ext_name(c.func, fn).rpartition(".")
                i = _ARG0_MUTATORS.get(mod, {}).get(name)
                if i is not None and len(c.args) > i and not any(isinstance(a, ast.Starred) for a in c.args):
                    fn.elem_stores.append((c.args[0], c.args[i], "seq"))
            self._fstored.add(fn.q)                # once: infer() runs more than once
        for _ in range(8):
            self._cache = {}
            changed = False
            for f in self.files.values():
                for name, values in f.module_assigns.items():
                    for v in values:
                        if v is not None:
                            changed |= self._add(self.global_types, f"{f.dotted}.{name}", self._module_types(v, f))
            for c in self.classes.values():
                for name, value, ann in c.class_values:
                    vals = set(self.ann(ann, None, c.f))
                    if value is not None and not isinstance(value, (ast.Lambda,)):
                        vals |= self._module_types(value, c.f)
                    changed |= self._add(self.attr_types, (c.q, name), vals)
                    # a class-body name bound to a class (``Channel = Channel``): resolved in the class's module
                    # Deliberately held off: without ``f=c.f`` a class-body
                    # name never resolves, so ``cls_body`` stays empty and this rule adds nothing
                    cv = self.class_values(value, None) if isinstance(value, (ast.Name, ast.Attribute)) else set()
                    cv |= self.type_ann(ann, None, c.f)
                    if cv:
                        changed |= self._add(self.cls_body, (c.q, name), cv)
            for fn in self.fns.values():
                for target, value, ann in fn.attr_assigns:
                    changed |= self._shadow_store(target, value, fn)
                    vals = set(self.types(value, fn)) | self.ann(ann, fn)
                    cv = self.class_values(value, fn) | self.type_ann(ann, fn)
                    if not vals and not cv:
                        continue
                    for t in self.types(target.value, fn) | self.class_object(target.value, fn):
                        if t in self.classes:
                            for o in self.owners(t, target.attr):
                                if vals:
                                    changed |= self._add(self.attr_types, (o, target.attr), vals)
                                if cv:
                                    changed |= self._add(self.cls_attr, (o, target.attr), cv)
                for target, value, i in fn.attr_unpacks:   # `self.a, b = f()` types like locals
                    vals = self.unpack_types(value, i, fn)
                    if not vals:
                        continue
                    for t in self.types(target.value, fn) | self.class_object(target.value, fn):
                        if t in self.classes:
                            for o in self.owners(t, target.attr):
                                changed |= self._add(self.attr_types, (o, target.attr), vals)
                for c in fn.call_nodes:
                    res = self.resolve_call(c, fn)
                    for g in res.targets:
                        changed |= self._bind(g, c, fn, res.bound)
                    if res.status == "ext":
                        changed |= self._bind_thread_weakrefs(c, fn)
                for r in fn.returns:
                    vals = {t for t in self.types(r, fn) if t in self.classes}
                    if vals:
                        changed |= self._add(self.ret_types, fn.q, vals)
            for f in self.files.values():          # module-level construction sites
                for c in f.calls:
                    res = self._res_ref(self.expr_ref(c.func, None, f), _text(c.func), bound=False)
                    for g in res.targets:
                        changed |= self._bind(g, c, None, res.bound, f)
            changed |= self._infer_elems()
            if not changed:
                break
        self._cache = {}

    def _module_types(self, v, f: _File) -> set:
        if isinstance(v, ast.Call):
            r = self.expr_ref(v.func, None, f)
            if r and r[0] == "class":
                return {r[1]}
            if r and r[0] in ("ext", "builtin"):
                return {"ext:" + r[1].split(".")[-1]}
        if isinstance(v, (ast.Dict, ast.List, ast.Set, ast.Constant)):
            return set(self._types(v, None, 0))
        return set()

    def _mod_value_types(self, v, f: _File) -> set:
        """The classes of an expression in module-level code: a constructor call or literal
        (``_module_types``), a module global, or a call of a project function (its return classes)."""
        out = self._module_types(v, f)
        if isinstance(v, (ast.Name, ast.Attribute)):
            r = self.expr_ref(v, None, f)
            if r and r[0] == "global":
                out |= self.global_types.get(r[1], set())
        elif isinstance(v, ast.Call):
            r = self.expr_ref(v.func, None, f)
            if r and r[0] == "func":
                out |= self.ret_types.get(r[1], set())
        return out

    def _arg_types(self, a, fn: _Fn | None, f: _File | None) -> tuple[set, set]:
        """(instance classes, class-object classes) of an argument, in a function or in module-level code."""
        if fn is None:
            r = self.expr_ref(a, None, f) if isinstance(a, (ast.Name, ast.Attribute)) else None
            return self._mod_value_types(a, f), ({r[1]} if r and r[0] == "class" else set())
        cv = self.class_values(a, fn) if isinstance(a, (ast.Name, ast.Attribute)) else set()
        return set(self.types(a, fn)), cv

    def _bind(self, g: str, c: ast.Call, fn: _Fn | None, bound: bool, f: _File | None = None) -> bool:
        gf = self.fns.get(g)
        if gf is None:
            return False
        params = list(gf.positional)
        if bound and gf.kind in ("method", "property", "setter", "classmethod") and params:
            params = params[1:]
        changed = False

        def put(p, a):
            vals, cv = self._arg_types(a, fn, f)
            if (g, p) in self.disputed:            # construction sites disagree: no project class
                vals = {t for t in vals if t not in self.classes}
            out = False
            if vals:
                out |= self._add(self.param_types, (g, p), vals)
            if cv:
                out |= self._add(self.cls_param, (g, p), cv)
            return out
        for i, a in enumerate(c.args):
            if isinstance(a, ast.Starred) or i >= len(params):
                break
            changed |= put(params[i], a)
        for k in c.keywords:
            if k.arg and k.arg in gf.params:
                changed |= put(k.arg, k.value)
        return changed

    def _bind_thread_weakrefs(self, c: ast.Call, fn: _Fn) -> bool:
        """(As in ``concurrent.futures``' ``threading.Thread(target=_queue_management_worker,
        args=(weakref.ref(self, weakref_cb), ...))``, whose target calls ``executor = executor_reference()`` and then
        ``executor._adjust_process_count()``): a thread start's literal ``args`` / ``kwargs`` entry that is
        ``weakref.ref(x)`` of a typed object types the target's parameter as that weak reference, so calling it gives
        x's class (``_types``). Only weak references, only a target in the start's own module (the reference is made
        from a typed object beside the thread it is handed to); every other argument stays untyped as before."""
        if self.ext_name(c.func, fn) not in ("threading.Thread", "threading.Timer"):
            return False
        timer = self.ext_name(c.func, fn) == "threading.Timer"
        tgt = next((k.value for k in c.keywords if k.arg == ("function" if timer else "target")),
                   c.args[1] if len(c.args) > 1 and not isinstance(c.args[1], ast.Starred) else None)
        args_e = next((k.value for k in c.keywords if k.arg == "args"),
                      c.args[2 if timer else 3] if len(c.args) > (2 if timer else 3) else None)
        kw_e = next((k.value for k in c.keywords if k.arg == "kwargs"), None)
        if tgt is None or not isinstance(args_e, (ast.Tuple, ast.List, type(None))):
            return False
        pos = list(args_e.elts) if args_e is not None else []
        kws = {k.value: v for k, v in zip(kw_e.keys, kw_e.values) if isinstance(k, ast.Constant)} \
            if isinstance(kw_e, ast.Dict) else {}
        changed = False
        for g in self.func_refs(tgt, fn):
            gf = self.fns.get(g)
            if gf is None or gf.f is not fn.f or gf.kind not in ("function", "staticmethod"):
                continue
            params = list(gf.positional)
            slots = [(params[i], a) for i, a in enumerate(pos[:len(params)])
                     if not any(isinstance(x, ast.Starred) for x in pos[:i + 1])]
            slots += [(k, v) for k, v in kws.items() if k in gf.params]
            for p, a in slots:
                if not (isinstance(a, ast.Call) and a.args and _last_name(a.func) in _WEAK_NAMES
                        and self.ext_name(a.func, fn) in _WEAK_REF):
                    continue
                refs = {t for t in self.types(a, fn) if t.startswith(_REF)}
                if refs and (g, p) not in self.disputed:
                    changed |= self._add(self.param_types, (g, p), refs | {"ext:ref"})
        return changed

    def _ctor_disputes(self) -> set:
        """Constructor parameters some construction site leaves in doubt. A parameter
        of an ``__init__`` typed with a project class at some resolved call site (in a function or in
        module-level code) is disputed when another site passes a value of no known class (or one hidden behind
        ``*args``/``**kw``), or one of library types only (``Mock()``, a ``dict``). A site whose own value may be
        a project class or a library value (``sock = Wrapper(sock)``, flow-insensitively) does not dispute, nor
        do several project classes: the parameter may be each (``Handler(sink=FileSink(..))`` and
        ``Handler(sink=StreamSink(..))``), as a local assigned in two branches may, and calls and accesses
        through it go to each. ``None`` (passed, or a default) never disputes: nothing is read through it. A
        disputed parameter keeps its library types but loses its project classes, so ``self._core = core``
        leaves ``self._core.x`` unresolved rather than guessed."""
        sites: dict[tuple, list] = {}

        def visit(c, res, fn, f):
            for g in res.targets:
                gf = self.fns.get(g)
                if gf is None or gf.node.name != "__init__" or not gf.cls:
                    continue
                a = gf.node.args
                pos = a.posonlyargs + a.args
                defaults = dict(zip([x.arg for x in pos[len(pos) - len(a.defaults):]], a.defaults))
                defaults.update({x.arg: d for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None})
                hidden = any(isinstance(x, ast.Starred) for x in c.args) or any(k.arg is None for k in c.keywords)
                for p in gf.positional[1:] + [x.arg for x in a.kwonlyargs]:
                    if not any(t in self.classes for t in self.param_types.get((g, p), ())):
                        continue
                    arg, afn, af = _param_arg(self, c, g, p, res.bound, fn), fn, f
                    if arg is None and p in defaults and not hidden:
                        arg, afn, af = defaults[p], None, gf.f      # the default, typed at module level
                    if arg is None:
                        sites.setdefault((g, p), []).append(set())
                        continue
                    if isinstance(arg, ast.Constant) and arg.value is None:
                        continue
                    vals = self._arg_types(arg, afn, af)[0]
                    sites.setdefault((g, p), []).append({t for t in vals if t != "ext:NoneType"})
        for fn in self.fns.values():
            for c in fn.call_nodes:
                visit(c, self.resolve_call(c, fn), fn, fn.f)
        for f in self.files.values():
            for c in f.calls:
                visit(c, self._res_ref(self.expr_ref(c.func, None, f), _text(c.func), bound=False), None, f)
        # a site of no known class, or of library types only (``{}``, ``Mock()``), beside another's project class
        return {k for k, v in sites.items() if any(not (s & set(self.classes)) for s in v)}

    # -- calls ------------------------------------------------------------------------------
    def _res_ref(self, r, text: str, bound: bool = True) -> _Res:
        if r is None:
            return _Res([], "unresolved", text)
        kind, val = r
        if kind == "func":
            return _Res([val], "proj", text, bound=bound and self.fns[val].kind != "function")
        if kind == "class":
            init = self.lookup(val, "__init__")
            return _Res([init] if init else [], "proj", text, ctor=val)
        if kind in ("ext", "builtin"):
            return _Res([], "ext", val)
        if kind == "module":
            return _Res([], "unresolved", text)
        if kind == "global":
            if val in self.ctypes["targets"]:
                return _Res([], "ext", val)        # a ctypes foreign function: an external call target
            ts = self.global_types.get(val, set())
            return _Res([], "ext" if ts and not (ts & set(self.classes)) else "unresolved", text)
        return _Res([], "unresolved", text)

    def resolve_call(self, c: ast.Call, fn: _Fn | None) -> _Res:
        f = c.func
        if isinstance(f, ast.Name):
            nd = self.nested_def(fn, f.id)
            if nd:
                return self._res_ref(nd, f.id, bound=False)
            if self.binder(fn, f.id) is not None:
                return self._instance_call(f, fn, f.id) or _Res([], "unresolved", f.id)
            t = self.ref(f.id, fn)
            if t is not None and t[0] == "global":
                cs = self._global_alias_classes(t[1])     # ``IOLoop()`` where IOLoop aliases classes
                if cs:
                    inits = sorted({i for c in cs for i in [self.lookup(c, "__init__")] if i})
                    return _Res(inits, "proj", f.id, ctors=tuple(sorted(cs)))
            return self._res_ref(t, f.id, bound=False)
        if isinstance(f, ast.Attribute):
            m, recv = f.attr, f.value
            text = _text(f)
            if isinstance(recv, ast.Call) and isinstance(recv.func, ast.Name) and recv.func.id == "super":
                owner = self._method_owner(fn) if fn else None
                if owner is not None:
                    t = self.lookup(owner.cls, m, skip_self=True)
                    if t:
                        return _Res([t], "proj", text)
                    return _Res([], "ext" if self.has_ext_base(owner.cls) else "unresolved", text)
                return _Res([], "unresolved", text)
            r = self.expr_ref(recv, fn)
            if r is not None:
                if r[0] == "module":
                    rel = self.dotted_rel.get(r[1])
                    t = self.files[rel].names.get(m) if rel in self.files else None
                    if t is None and f"{r[1]}.{m}" in self.dotted_rel:
                        return _Res([], "unresolved", text)
                    if t is not None and t[0] == "global" and rel in self.files:
                        cs = self._alias_classes(self.files[rel], m)
                        if cs:
                            inits = sorted({i for c in cs for i in [self.lookup(c, "__init__")] if i})
                            return _Res(inits, "proj", text, ctors=tuple(sorted(cs)))
                    return self._res_ref(self._follow(t) if t else None, text, bound=False)
                if r[0] == "class":
                    t = self.lookup(r[1], m)
                    if t:
                        return _Res([t], "proj", text, bound=self.fns[t].kind in ("classmethod",))
                    return _Res([], "ext" if self.has_ext_base(r[1]) else "unresolved", text)
                if r[0] in ("ext", "builtin"):
                    return _Res([], "ext", f"{r[1]}.{m}")
                if r[0] == "global" and r[1] in self.ctypes["libs"]:
                    return _Res([], "ext", f"{r[1]}.{m}")     # libc.inotify_init(): a ctypes foreign function
                if r[0] == "global":
                    # ``IOLoop.instance()`` where IOLoop aliases classes: the method on each. Bound
                    # only when every target is a classmethod: an instance method reached through a class
                    # object takes its instance explicitly.
                    cs = self._global_alias_classes(r[1])
                    targets = sorted({x for c in cs for x in [self.lookup(c, m)] if x})
                    if targets:
                        return _Res(targets, "proj", text,
                                    bound=all(self.fns[x].kind == "classmethod" for x in targets))
            ts = self.types(recv, fn)
            proj = [t for t in ts if t in self.classes]
            targets = sorted({x for t in proj for x in self.virtual(t, m)})
            if targets and not self._cls_receiver(recv, fn):
                targets = sorted(set(targets) | {x for t in proj for x in self.shadowed(t, m)})   # stored callables
            if targets:
                if self._cls_receiver(recv, fn):
                    # through ``cls`` a classmethod is bound, an instance method takes its instance explicitly
                    return _Res(targets, "proj", text, bound=any(self.fns[x].kind != "method" for x in targets))
                return _Res(targets, "proj", text)
            if ts and not proj:
                return _Res([], "ext", text)
            if proj and all(self.has_ext_base(t) for t in proj) and not any(m in self.classes[x].attrs
                                                                          for t in proj for x in self.mro(t)):
                return _Res([], "ext", text)
            mods = sorted(self.module_values(recv, fn))
            if mods:
                refs = [self._follow(t) if (t := self.files[self.dotted_rel[d]].names.get(m)) else None
                        for d in mods]
                if all(t is not None and t[0] in ("func", "class") for t in refs):
                    targets, ctors = [], []
                    for t in refs:
                        if t[0] == "func":
                            targets.append(t[1])
                        else:
                            init = self.lookup(t[1], "__init__")
                            if init:
                                targets.append(init)
                            ctors.append(t[1])
                    if targets:
                        return _Res(sorted(set(targets)), "proj", text, bound=False,
                                      ctors=tuple(sorted(set(ctors))))
            inst = self._instance_call(f, fn, text)
            if inst:
                return inst
            if proj:
                return _Res([], "unresolved", text)
            return _Res([], "unresolved" if m in self.method_names or m in self.attr_names else "ext", text)
        return _Res([], "unresolved", _text(f))

    def _instance_call(self, f, fn, text) -> _Res | None:
        """Calling a value whose inferred class is a project class: its ``__call__``. Calling a class object
        held in a parameter, local or attribute (``self._emitter_class(...)``): a constructor of each class
        it may be."""
        ts = [] if self._cls_receiver(f, fn) else [t for t in self.types(f, fn) if t in self.classes]
        targets = sorted({x for t in ts for x in self.virtual(t, "__call__")})
        if targets:
            return _Res(targets, "proj", text)
        if not ts and any(t.startswith(_REF) for t in self.types(f, fn)):
            return _Res([], "ext", text)           # dereferencing a weakref.ref: no project code runs
        cs = sorted(self.class_values(f, fn))
        inits = sorted({i for c in cs for i in [self.lookup(c, "__init__")] if i})
        if cs:
            return _Res(inits, "proj", text, ctor=cs[0] if len(cs) == 1 else None, ctors=tuple(cs))
        return None

    def _cls_receiver(self, e, fn: _Fn | None) -> bool:
        """``e`` is a classmethod's ``cls``: a class object, not an instance."""
        if not isinstance(e, ast.Name):
            return False
        b = self.binder(fn, e.id)
        return b is not None and b.cls_receiver and e.id == b.self_name and e.id not in b.assigns \
            and e.id not in b.other_binds

    def class_object(self, e, fn: _Fn | None, d: int = 0) -> set:
        """The project class whose class attributes ``e.attr`` reads: a class named
        directly (``Logger._enabled``, ``mod.C.x``), ``type(obj)`` and ``obj.__class__`` of a typed instance.
        (``cls.x`` needs nothing here: ``cls`` is already typed as its class.)"""
        if isinstance(e, ast.Attribute) and e.attr == "__class__":
            return {t for t in self.types(e.value, fn, d + 1) if t in self.classes}
        if isinstance(e, (ast.Name, ast.Attribute)):
            r = self.expr_ref(e, fn)
            return {r[1]} if r and r[0] == "class" else set()
        if isinstance(e, ast.Call) and isinstance(e.func, ast.Name) and e.func.id == "type" and len(e.args) == 1 \
                and not e.keywords and not isinstance(e.args[0], ast.Starred) \
                and self.expr_ref(e.func, fn) == ("builtin", "type"):
            return {t for t in self.types(e.args[0], fn, d + 1) if t in self.classes}
        return set()

    def class_attr_owners(self, c: str, a: str) -> list[str]:
        """The owners of class attribute ``a`` read through class object ``c``: none for a method, property or
        nested class, or a name no class in ``c``'s MRO assigns."""
        if self.prop(c, a) or self.is_method(c, a) or f"{c}.{a}" in self.classes:
            return []
        if not any(a in self.classes[x].attrs for x in self.mro(c)):
            return []
        return self.owners(c, a)

    def class_values(self, e, fn: _Fn | None, d: int = 0, f: _File | None = None) -> set:
        """The project classes an expression may hold as a class object (not an instance): a class name, a
        parameter given class objects at its call sites or annotated ``type[C]`` (C and its subclasses), a
        local bound to one, or an attribute assigned one. A class attribute bound in a class body to a class
        (``Channel = Channel``) read through an instance or class of type T (``self.Channel``, ``cls.Channel``)
        is, for T and each subclass of T, the value of the first class in its MRO that binds it in its body: the
        receiver may be any of them. ``f``: the module a class-body value is read in (``fn`` is None there)."""
        if e is None or d > 8:
            return set()
        if isinstance(e, ast.Name):
            b = self.binder(fn, e.id)
            if b is None:
                r = self.ref(e.id, fn, f)
                return {r[1]} if r and r[0] == "class" else set()
            if self._cls_receiver(e, fn):
                return {b.cls} | self.subclasses(b.cls)       # cls: the class, or a subclass it is called on
            out = set()
            if e.id in b.params:
                out |= self.cls_param.get((b.q, e.id), set()) | self.type_ann(b.param_ann.get(e.id), b)
            for v in b.assigns.get(e.id, ()):
                out |= self.class_values(v, b, d + 1)
            return out
        if isinstance(e, ast.Attribute):
            r = self.expr_ref(e, fn, f)
            if r is not None:
                return {r[1]} if r[0] == "class" else set()
            out = set()
            for t in self.types(e.value, fn, d + 1):
                if t in self.classes and not self.is_method(t, e.attr) and not self.prop(t, e.attr):
                    for o in self.owners(t, e.attr):
                        out |= self.cls_attr.get((o, e.attr), set())
                    for s in sorted({t} | self.subclasses(t)):            # the class-body binding s sees
                        x = next((x for x in self.mro(s) if (x, e.attr) in self.cls_body), None)
                        if x is not None:
                            out |= self.cls_body[(x, e.attr)]
            return out
        if isinstance(e, ast.IfExp):
            return self.class_values(e.body, fn, d + 1) | self.class_values(e.orelse, fn, d + 1)
        return set()

    def threadlocal_keys(self, recv, fn: _Fn | None) -> list[str]:
        """The state keys of ``recv`` when it holds a ``threading.local()``: its only class is
        ``local`` and every value stored in the attribute or global that holds it is built by ``threading.local()``
        (or ``_threading_local.local()``). [] otherwise, and for a local variable."""
        ts = {t for t in self.types(recv, fn) if t != "ext:NoneType"}
        if ts != {"ext:local"}:
            return []
        keys, _ = self.state_keys(recv, fn)
        cache = self.__dict__.setdefault("_tl_cache", {})
        out = []
        for k in keys:
            if k not in cache:
                vals = []
                for g in self.fns.values():
                    for t, v, _ in g.attr_assigns:
                        if v is not None and k in self.state_keys(t, g)[0]:
                            vals.append((v, g))
                for f in self.files.values():
                    for name, vs in f.module_assigns.items():
                        if f"{f.dotted}.{name}" == k:
                            vals += [(v, None) for v in vs if v is not None]
                cache[k] = bool(vals) and all(
                    isinstance(v, ast.Call) and self.ext_name(v.func, g) in ("threading.local", "_threading_local.local")
                    or (isinstance(v, ast.Constant) and v.value is None) for v, g in vals) and any(
                    isinstance(v, ast.Call) for v, _ in vals)
            if cache[k]:
                out.append(k)
        return out

    def await_targets(self, x, fn: _Fn | None, coroutines: bool = True) -> list[str]:
        """The project code ``await x`` (or ``x.__await__()``) runs: the ``__await__`` of x's project classes, or,
        when x is a call of project coroutine functions (and ``coroutines``), those functions."""
        out = set()
        for t in self.types(x, fn):
            if t in self.classes:
                g = self.lookup(t, "__await__")
                if g:
                    out.add(g)
        if coroutines and isinstance(x, ast.Call):
            r = self.resolve_call(x, fn)
            if r.targets and all(t in self.fns and self.fns[t].is_async for t in r.targets):
                out |= set(r.targets)
        return sorted(out)

    def type_ann(self, a, fn: _Fn | None, f: _File | None = None) -> set:
        """The project classes a ``type[C]`` / ``Type[C]`` annotation admits (C and its subclasses)."""
        if a is None:
            return set()
        if isinstance(a, ast.Constant) and isinstance(a.value, str):
            try:
                a = ast.parse(a.value, mode="eval").body
            except SyntaxError:
                return set()
        if isinstance(a, ast.BinOp) and isinstance(a.op, ast.BitOr):
            return self.type_ann(a.left, fn, f) | self.type_ann(a.right, fn, f)
        if isinstance(a, ast.Subscript) and _last_name(a.value) in ("Optional", "Union"):
            elts = a.slice.elts if isinstance(a.slice, ast.Tuple) else [a.slice]
            return set().union(*(self.type_ann(x, fn, f) for x in elts))
        if isinstance(a, ast.Subscript) and _last_name(a.value) in ("type", "Type"):
            return {t for t in self.ann(a.slice, fn, f) if t in self.classes}
        return set()

    def func_refs(self, e, fn: _Fn) -> list[str]:
        """The project functions a callable expression names (a callback or thread target)."""
        if e is None:
            return []
        if isinstance(e, ast.Call) and _last_name(e.func) == "partial" and e.args:
            return self.func_refs(e.args[0], fn)
        if isinstance(e, ast.Lambda):
            out = []
            for n in ast.walk(e.body):
                if isinstance(n, ast.Call):
                    out += self.resolve_call(n, fn).targets
            return sorted(set(out))
        if isinstance(e, ast.Name):
            nd = self.nested_def(fn, e.id)
            if nd and nd[0] == "func":
                return [nd[1]]
            if self.binder(fn, e.id) is not None:
                return []
            r = self.ref(e.id, fn)
            return [r[1]] if r and r[0] == "func" else []
        if isinstance(e, ast.Attribute):
            r = self.expr_ref(e, fn)
            if r is not None:
                return [r[1]] if r[0] == "func" else []
            ts = [t for t in self.types(e.value, fn) if t in self.classes]
            vs = {x for t in ts for x in self.virtual(t, e.attr)}
            return sorted(vs | {x for t in ts for x in self.shadowed(t, e.attr)} if vs else vs)   # stored callables
        return []

    # -- state ------------------------------------------------------------------------------
    def state_keys(self, e, fn: _Fn) -> tuple[list[str], str]:
        """State items an expression names (``self.a`` -> ``mod.C.a``; a module global), and how."""
        if isinstance(e, ast.Name):
            if e.id in fn.globals:
                return [f"{fn.f.dotted}.{e.id}"], "global"
            if self.binder(fn, e.id) is not None:
                return [], ""
            r = self.ref(e.id, fn)
            if r and r[0] == "global" and r[1] in self.state_globals:
                return [r[1]], "global"
            return [], ""
        if isinstance(e, ast.Attribute):
            r = self.expr_ref(e, fn)
            if r is not None:
                return ([r[1]], "global") if r[0] == "global" and r[1] in self.state_globals else ([], "")
            ts = self.types(e.value, fn)
            proj = [t for t in ts if t in self.classes]
            keys = []
            cand = []
            for t in proj:
                if self.prop(t, e.attr):
                    b = self.prop_backing(t, e.attr)
                    if b is not None:                       # ``return self._x``: state C._x
                        cand += [(o, b) for o in self.owners(t, b)]
                    continue
                if self.is_method(t, e.attr) and not self._stored_attr(t, e.attr):
                    continue
                cand += [(o, e.attr) for o in self.owners(t, e.attr)]
            # a generic factory (``build(cls, ...)`` returning a type variable unions
            # every call site's class into the receiver type, so one store attributed to 11 classes (Protocols
            # included). When some candidate defines the attribute, keep only definers; otherwise keep all
            # (dynamic/undeclared attribute: honest uncertainty, as before).
            defined = [(o, a) for (o, a) in cand if self.defines_attr(o, a)]
            keys += [f"{o}.{a}" for (o, a) in (defined or cand)]
            co = self.class_object(e.value, fn)     # Logger._enabled, type(self).x: the state self.x names
            for t in co:
                keys += [f"{o}.{e.attr}" for o in self.class_attr_owners(t, e.attr)]
            if co:
                return sorted(set(keys)), "attribute"
            if not proj and not ts and e.attr in self.attr_names:
                self.unresolved_accesses += 1
            return sorted(set(keys)), "attribute"
        return [], ""

    def alias_keys(self, e, fn: _Fn, d: int = 0) -> list[str]:
        """State items a local name aliases, for a mutation made through it: every binding of the name
        in this function is an attribute (``q = self.q``) or a ``for`` loop over a literal tuple or list
        of attributes (``for q in (self.a, self.b)``). Iterating anything else yields its elements, not
        the container, and a parameter or any other binding makes the alias unknown: no state, except a
        parameter that is a must-alias (``compute_aliases``: every call site passes one item's object), named
        ``function.param``, and a local bound only to such names."""
        if not isinstance(e, ast.Name) or self.binder(fn, e.id) is not fn or d > 6:
            return []
        n = e.id
        if n in fn.params and n not in fn.assigns and n not in fn.other_binds and f"{fn.q}.{n}" in self.canon:
            return [f"{fn.q}.{n}"]                 # a parameter every call site passes one item's object to
        if n in fn.params and n not in fn.assigns and n not in fn.other_binds \
                and f"{fn.q}.{n}" in getattr(self, "elem_binds", {}):
            # a parameter every call site passes one container's elements to: ``rec[k]``
            # reads/writes the elements' state ``container[]`` (races on records in a dict pair there)
            return [getattr(self, "elem_binds", {})[f"{fn.q}.{n}"] + "[]"]
        if n in fn.params or n in fn.other_binds:
            return []
        srcs = list(fn.assigns.get(n, []))
        for it in fn.for_iters.get(n, []):
            if not isinstance(it, (ast.Tuple, ast.List)) or not it.elts:
                return []
            srcs += it.elts
        if not srcs or not all(isinstance(s, ast.Attribute) or (isinstance(s, ast.Name) and s.id != n)
                               for s in srcs):
            return []
        keys: set[str] = set()
        for s in srcs:
            ks = self.state_keys(s, fn)[0] if isinstance(s, ast.Attribute) else self.alias_keys(s, fn, d + 1)
            if not ks:
                return []                          # one source we cannot name: the alias is unknown
            keys |= set(ks)
        return sorted(keys)

    # -- one object under two names -------------------------------------------------------------
    @staticmethod
    def _join_src(outs) -> tuple[frozenset, bool]:
        keys, unknown = set(), not outs
        for k, u in outs:
            keys |= k
            unknown |= u
        return frozenset(keys), unknown

    def _value_src(self, v, fn: _Fn | None, d: int = 0) -> tuple[frozenset, bool]:
        """The state items a value is the object of (``self.x`` -> ``mod.A.x``; a parameter, a local, a
        property getter or a project call that returns one), and whether some path gives another value."""
        if v is None or fn is None or d > 8:
            return EMPTY, True
        if isinstance(v, ast.NamedExpr):
            v = v.value
        if isinstance(v, ast.Attribute):
            getters = {g for t in self.types(v.value, fn) if t in self.classes for g in [self.prop(t, v.attr)] if g}
            if getters:
                return self._returns_src(getters, d + 1)
            ks = self.container_keys(v, fn)
            return (frozenset(ks), False) if ks else (EMPTY, True)
        if isinstance(v, ast.Name):
            b = self.binder(fn, v.id)
            if b is None:
                r = self.ref(v.id, fn)
                return (frozenset([r[1]]), False) if r and r[0] == "global" and r[1] in self.state_globals \
                    else (EMPTY, True)
            if v.id == b.self_name or v.id in b.other_binds or v.id in b.for_iters:
                return EMPTY, True
            if v.id in b.params:
                if v.id in b.assigns:
                    return EMPTY, True
                return self._param_src.get((b.q, v.id), (EMPTY, True))
            srcs = b.assigns.get(v.id, [])
            return self._join_src([self._value_src(x, b, d + 1) for x in srcs]) if srcs else (EMPTY, True)
        if isinstance(v, ast.Call):
            res = self.resolve_call(v, fn)
            if res.status == "proj" and res.targets and not res.ctor and not res.ctors:
                return self._returns_src(set(res.targets), d + 1)
        return EMPTY, True

    def _returns_src(self, targets: set, d: int) -> tuple[frozenset, bool]:
        outs = []
        for g in sorted(targets):
            gf = self.fns.get(g)
            if gf is None or not gf.returns or gf.is_gen or gf.is_async:
                return EMPTY, True
            outs += [self._value_src(r, gf, d + 1) for r in gf.returns]
        return self._join_src(outs)

    def _immutable(self, key: str) -> bool:
        """The object of a state item is (maybe) an immutable value: its identity shares nothing."""
        owner, _, attr = key.rpartition(".")
        ts = self.attr_types.get((owner, attr), set()) if owner in self.classes else self.global_types.get(key, set())
        return bool(set(ts) & _IMMUTABLE)

    def _stable(self, key: str, stores: dict) -> bool:
        """The object of ``key`` is created once per owner: every store of the attribute is in ``__init__`` on
        ``self``; a module global is bound once at module level and never assigned in a function."""
        if key in self.state_globals:
            mod, _, name = key.rpartition(".")
            f = self.files.get(self.dotted_rel.get(mod, ""))
            return f is not None and len(f.module_assigns.get(name, [])) == 1 and not any(
                name in g.globals and name in g.assigns for g in self.fns.values() if g.f is f)
        sts = stores.get(key)
        return bool(sts) and all(ctor for _, _, ctor in sts)

    def compute_aliases(self) -> bool:
        """Must-aliases: a parameter every resolved call site passes the same object to (the object of one
        state item, ``f(self.x)`` / ``B(q=self.x)``, also through forwarded parameters and property getters),
        and an attribute every store of which stores that one object (``self.y = q``). Accesses through such
        a name are attributed to one canonical item, the creator's attribute (whose object is created once,
        in ``__init__``). Otherwise a name that may hold a state item's object is a may-alias, never merged.
        Returns whether the aliases changed."""
        old = (dict(self.canon), {k: list(v) for k, v in self.may_alias.items()})
        self.canon = {}
        self._cache = {}
        sites: dict[str, list] = {}
        for fn in self.fns.values():
            for c in fn.call_nodes:
                res = self.resolve_call(c, fn)
                for g in res.targets:
                    if g in self.fns:
                        sites.setdefault(g, []).append((fn, c, res))
        self._param_src: dict[tuple, tuple] = {}
        for _ in range(12):
            new: dict[tuple, tuple] = {}
            for g, ss in sites.items():
                gf = self.fns[g]
                skip = 1 if gf.kind in ("method", "property", "setter", "classmethod") and gf.positional else 0
                names = gf.positional[skip:] + [x.arg for x in gf.node.args.kwonlyargs]
                for p in names:
                    outs = []
                    for fn, c, res in ss:
                        a = _param_arg(self, c, g, p, res.bound, fn)
                        outs.append(self._value_src(a, fn) if a is not None else (EMPTY, True))
                    src = self._join_src(outs)
                    if src[0]:
                        new[(g, p)] = src
            if new == self._param_src:
                break
            self._param_src = new
            self._cache = {}
        stores: dict[str, list] = {}               # raw attribute key -> (fn, value, in __init__ on self)
        for fn in self.fns.values():
            ctor = fn.node.name == "__init__" and fn.self_name is not None
            for target, value, _ in fn.attr_assigns:
                own = ctor and isinstance(target.value, ast.Name) and target.value.id == fn.self_name
                for k in self.container_keys(target, fn):
                    stores.setdefault(k, []).append((fn, value, own))
        for c in self.classes.values():
            for name, value, _ in c.class_values:
                if value is not None and not (isinstance(value, ast.Constant) and value.value is None):
                    stores.setdefault(f"{c.q}.{name}", []).append((None, value, False))
        edges: dict[str, tuple] = {}               # name -> (source key, evidence)
        may: dict[str, set] = {}

        def place(fn, v):
            return f"{fn.f.rel}:{v.lineno}" if fn is not None and hasattr(v, "lineno") else ""

        for k, sts in stores.items():
            outs = []
            for fn, v, _ in sts:
                if isinstance(v, ast.Constant) and v.value is None:
                    continue                       # cleared: it holds no other object
                outs.append(self._value_src(v, fn) if fn is not None else (EMPTY, True))
            keys, unknown = self._join_src(outs)
            keys = keys - {k}
            if keys and all(self._immutable(x) for x in keys):
                continue
            if keys and not unknown and len(keys) == 1:
                (src,) = keys
                if self._stable(src, stores):
                    where = ", ".join(sorted({place(fn, v) for fn, v, _ in sts if fn is not None}))
                    edges[k] = (src, f"{k} <- {src} ({where})")
                    continue
            if keys:
                may[k] = set(keys)
        for (g, p), (keys, unknown) in self._param_src.items():
            gf = self.fns[g]
            name = f"{g}.{p}"
            if p in gf.assigns or p in gf.other_binds or all(self._immutable(x) for x in keys):
                continue
            if not unknown and len(keys) == 1:
                (src,) = keys
                if self._stable(src, stores):
                    n = len(sites.get(g, ()))
                    edges[name] = (src, f"{name} <- {src} ({n} call site{'s' if n != 1 else ''})")
                    continue
            may[name] = set(keys)

        def root(x, seen=()):
            if x in seen or x not in edges:
                return x if x not in seen else None
            return root(edges[x][0], seen + (x,))
        canon, names, ev = {}, {}, {}
        for x in edges:
            r = root(x)
            if r is None or r == x:
                continue
            canon[x] = r
            names.setdefault(r, set()).add(x)
            ev.setdefault(r, []).append(edges[x][1])
        self.canon = canon
        self.alias_names = {r: sorted(v) for r, v in names.items()}
        self.alias_evidence = {r: sorted(v) for r, v in ev.items()}
        self.may_alias = {k: sorted({canon.get(x, x) for x in v}) for k, v in may.items() if k not in canon}
        self._cache = {}

    def compute_elements(self) -> None:
        """Element binds: a parameter every resolved call site passes an element of one
        container to, named ``container[]``. A site passes an element when its argument is a name
        bound by ``for`` loops over the container's values, loaded from the container (``d[k]``,
        ``d.get(k)``, ``d.pop(k)``), or stored into it (``d[k] = v``); a parameter already
        element-bound forwards. Unanimous across the resolved sites: a site known not to pass an
        element voids the bind, while a not-yet-bound parameter drops out (element chains run
        through callbacks). The container need not be stable: it is the mutable shared state (task
        records in ``self.tasks``). Accesses through such a parameter (``rec[k]``) are attributed
        to the elements' state, so races on records in a dict pair; a bare ``for k in d`` binds
        keys, never elements."""
        sites: dict[str, list] = {}
        for fn in self.fns.values():
            for c in fn.call_nodes:
                res = self.resolve_call(c, fn)
                for g in res.targets:
                    if g in self.fns:
                        sites.setdefault(g, []).append((fn, c, res))
                # a callback registration binding arguments now (``fut.add_done_callback(
                # partial(self.handle, rec))``): a call site of the callback for element purposes
                cb = None
                if isinstance(c.func, ast.Attribute) and c.func.attr in _CALLBACK_METHODS and c.args \
                        and not isinstance(c.args[0], ast.Starred):
                    cb = c.args[0]
                else:
                    for kw in c.keywords:
                        if kw.arg in _CALLBACK_KEYWORDS:
                            cb = kw.value
                if isinstance(cb, ast.Call) and _last_name(cb.func) == "partial" and len(cb.args) >= 2 \
                        and not any(isinstance(x, ast.Starred) for x in cb.args):
                    for g in self.func_refs(cb.args[0], fn):
                        if g in self.fns:
                            sites.setdefault(g, []).append((fn, cb, "partial"))
        stored: dict[tuple, set] = {}          # (fn, name) -> containers the name is stored into
        for fn in self.fns.values():
            for n in ast.walk(fn.node):
                if isinstance(n, ast.Assign) and len(n.targets) == 1 \
                        and isinstance(n.targets[0], ast.Subscript) and isinstance(n.value, ast.Name) \
                        and self.binder(fn, n.value.id) is fn:
                    keys, _ = self.state_keys(n.targets[0].value, fn)
                    if len(keys) == 1:
                        stored.setdefault((fn.q, n.value.id), set()).update(keys)
        binds: dict[tuple, str] = {}
        for _ in range(12):
            new: dict[tuple, str] = {}
            for g, ss in sites.items():
                gf = self.fns[g]
                skip = 1 if gf.kind in ("method", "property", "setter", "classmethod") and gf.positional else 0
                names = gf.positional[skip:] + [x.arg for x in gf.node.args.kwonlyargs]
                for p in names:
                    if p in gf.assigns or p in gf.other_binds:
                        continue
                    outs = []
                    for fn, c, res in ss:
                        if res == "partial":
                            a = _partial_arg(self, c, g, p)
                        else:
                            a = _param_arg(self, c, g, p, res.bound, fn)
                        outs.append(self._elem_src(a, fn, binds, stored) if a is not None
                                    else (EMPTY, True, False))
                    if any(unk and not drop for _, unk, drop in outs):
                        continue                       # a site known not to pass an element: void
                    known = {k for keys, unk, _ in outs if not unk for k in keys}
                    if len(known) == 1:
                        (s,) = known
                        new[(g, p)] = s
            if new == binds:
                break
            binds = new
        self.elem_binds = {f"{g}.{p}": s for (g, p), s in binds.items()}

    def _container_of(self, it, fn) -> str | None:
        """The container state an iterable names: exactly one, else None. Unwraps one
        ``list/sorted/...`` call (``for r in list(d.values())``)."""
        while isinstance(it, ast.Call) and isinstance(it.func, ast.Name) and it.func.id in _ITER_WRAPPERS \
                and len(it.args) == 1 and not it.keywords:
            it = it.args[0]
        if isinstance(it, ast.Call) and isinstance(it.func, ast.Attribute) \
                and it.func.attr in ("values", "items"):
            it = it.func.value
        elif isinstance(it, ast.Call):
            return None
        keys, _ = self.state_keys(it, fn)
        return next(iter(keys)) if len(keys) == 1 else None

    def _collection_of(self, n: str, fn) -> str | None:
        """The container a name's view aliases: ``recs = self.tasks.values()``, unanimous,
        so ``for r in recs`` binds elements."""
        vals = fn.assigns.get(n, [])
        if not vals:
            return None
        out = set()
        for v in vals:
            while isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id in _ITER_WRAPPERS \
                    and len(v.args) == 1 and not v.keywords:
                v = v.args[0]
            if not (isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute)
                    and v.func.attr == "values"):
                return None
            keys, _ = self.state_keys(v.func.value, fn)
            if len(keys) != 1:
                return None
            out.update(keys)
        return next(iter(out)) if len(out) == 1 else None

    def _elem_src(self, a, fn, binds: dict, stored: dict) -> tuple:
        """The container whose element ``a`` is: a bare name bound by ``for`` loops over the
        container's values (``for rec in self.tasks.values()``), the value position of ``items()``
        (``for k, v``), loaded from the container (``rec = d[k]``, ``d.get(k)``, ``d.pop(k)``), or
        stored into it (``d[k] = rec``); a parameter already element-bound forwards. Returns (keys,
        unknown, droppable): an argument that is a not-yet-bound parameter drops out of the join
        (element chains run through callbacks: ``launch`` takes what ``handle`` takes from what
        ``submit`` stored, and unanimity over the resolved sites still holds), while anything known
        not to be an element (keys, tuples, fresh literals, mixed sources) voids the bind."""
        if not isinstance(a, ast.Name):
            return EMPTY, True, False
        bf = self.binder(fn, a.id)                  # the binding scope: a closure reads its outer one
        if bf is None:
            return EMPTY, True, False
        n = a.id
        if n in bf.params:
            s = binds.get((bf.q, n))
            return (frozenset([s]), False, False) if s else (EMPTY, True, True)
        if n in bf.other_binds and n not in bf.for_pairs:
            return EMPTY, True, False
        fn = bf
        out: set[str] = set()
        for it in fn.for_iters.get(n, ()):          # bare ``for x``: values() only (else keys/tuples)
            u = it
            while isinstance(u, ast.Call) and isinstance(u.func, ast.Name) and u.func.id in _ITER_WRAPPERS \
                    and len(u.args) == 1 and not u.keywords:
                u = u.args[0]
            if isinstance(u, ast.Name):
                s = self._collection_of(u.id, fn)
            elif isinstance(u, ast.Call) and isinstance(u.func, ast.Attribute) and u.func.attr == "values":
                keys, _ = self.state_keys(u.func.value, fn)
                s = next(iter(keys)) if len(keys) == 1 else None
            else:
                s = None
            if s is None:
                return EMPTY, True, False
            out.add(s)
        for it in fn.for_pairs.get(n, ()):          # ``for k, v``: the value position, items() only
            if not (isinstance(it, ast.Call) and isinstance(it.func, ast.Attribute)
                    and it.func.attr == "items"):
                return EMPTY, True, False
            s = self._container_of(it, fn)
            if s is None:
                return EMPTY, True, False
            out.add(s)
        for v in fn.assigns.get(n, []):              # loaded from the container, or freshly built
            if isinstance(v, (ast.Dict, ast.List, ast.ListComp, ast.Set, ast.SetComp,
                              ast.GeneratorExp)):
                continue                           # a fresh container: neutral (it binds only if stored)
            if isinstance(v, ast.Call) and isinstance(v.func, ast.Name) \
                    and v.func.id in ("dict", "list", "set", "tuple"):
                continue                           # freshly built: neutral, as above
            s = None
            if isinstance(v, ast.Subscript) and isinstance(v.ctx, ast.Load):
                keys, _ = self.state_keys(v.value, fn)
                s = next(iter(keys)) if len(keys) == 1 else None
            elif isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) \
                    and v.func.attr in ("get", "pop", "popitem"):
                keys, _ = self.state_keys(v.func.value, fn)
                s = next(iter(keys)) if len(keys) == 1 else None
            if s is None:
                return EMPTY, True, False
            out.add(s)
        out.update(stored.get((fn.q, n), ()))
        if not out:
            return EMPTY, True, False
        return (frozenset(out), False, False) if len(out) == 1 else (EMPTY, True, False)
        return (canon, self.may_alias) != old

    # -- which object: owner paths and allocation sites -----------------------------------------------
    def class_level(self, cls: str, attr: str) -> bool:
        """Some class in ``cls``'s hierarchy binds ``attr`` in its body to a value that is not a literal constant
        (``registry = []``, ``lock = Lock()``): one object every instance shares, whatever object ``self`` is."""
        hier = set(self.mro(cls)) | self.subclasses(cls)
        for q in hier:
            c = self.classes.get(q)
            for name, value, _ in (c.class_values if c else ()):
                if name == attr and value is not None and not isinstance(value, ast.Constant):
                    return True
        return False

    def owner_desc(self, x, fn: _Fn, call: bool = False):
        """Which object an expression is, for owner paths: "self" for the method's own receiver (and
        ``super()`` as a call receiver), the owner attribute keys of an attribute, a global or a local bound only
        to attributes (``self.protocol`` -> frozenset({``mod.Conn.protocol``})), else None (unknown)."""
        if isinstance(x, ast.Name) and fn.self_name and x.id == fn.self_name and not fn.cls_receiver \
                and self.binder(fn, x.id) is fn:
            return "self"
        if call and isinstance(x, ast.Call) and isinstance(x.func, ast.Name) and x.func.id == "super" \
                and fn.self_name and not fn.cls_receiver:
            return "self"
        if isinstance(x, (ast.Attribute, ast.Name)):
            ks = self.container_keys(x, fn)
            if ks:
                return frozenset(ks)
        return None

    def compute_obj_sources(self) -> None:
        """Allocation sites: for every attribute key, module global and parameter, the project
        construction sites (``file:line:col`` of a ``C(...)`` call, also through a class object) whose objects
        may flow into it, following assignments, constructor and call arguments (resolved sites, also
        ``super().__init__`` and module-level code), return values and property getters; plus flags: "?" when
        some flow is untraceable (a library call's result, ``self``, an unpacking or ``+=``, ``*args``, a
        function also used as a value, a private function or attribute no project code calls or stores): it may
        hold any object; "user" when it is a parameter of a public function no project code calls (a public
        constructor): it holds what user code passes. Least fixpoint over the tables (``obj_src``)."""
        sites: dict[str, list] = {}
        for fn in self.fns.values():
            for c in fn.call_nodes:
                res = self.resolve_call(c, fn)
                for g in res.targets:
                    if g in self.fns:
                        sites.setdefault(g, []).append((fn, None, c, res))
        for f in self.files.values():
            for c in f.calls:
                res = self._res_ref(self.expr_ref(c.func, None, f), _text(c.func), bound=False)
                for g in res.targets:
                    if g in self.fns:
                        sites.setdefault(g, []).append((None, f, c, res))
        stores: dict[str, list] = {}
        wild: set[str] = set()                     # attribute names stored on a receiver of no known class
        for fn in self.fns.values():
            bare = {id(n.target) for n in _own_nodes(fn.node) if isinstance(n, ast.AnnAssign) and n.value is None}
            for target, value, _ in fn.attr_assigns:
                if value is None and id(target) in bare:
                    continue                       # ``self.x: T`` declares, binds nothing
                keys = self.container_keys(target, fn)
                if not keys and not self.types(target.value, fn) and not self.class_object(target.value, fn):
                    wild.add(target.attr)          # ``x.p = v`` with x of no known class: any ``*.p`` may get v
                for k in keys:
                    # an unpacking or ``+=`` (value None): untraceable
                    stores.setdefault(k, []).append((fn, None, value))
            for c in fn.call_nodes:                # setattr(x, "p", v)
                if isinstance(c.func, ast.Name) and c.func.id == "setattr" and len(c.args) >= 2:
                    n = c.args[1]
                    if isinstance(n, ast.Constant) and isinstance(n.value, str):
                        wild.add(n.value)
                    else:
                        wild.add("*")
            for name in fn.globals:
                for v in fn.assigns.get(name, []):
                    stores.setdefault(f"{fn.f.dotted}.{name}", []).append((fn, None, v))
                if name in fn.other_binds:
                    stores.setdefault(f"{fn.f.dotted}.{name}", []).append((fn, None, None))   # untraceable
        for c in self.classes.values():
            for name, value, _ in c.class_values:
                if value is not None:
                    stores.setdefault(f"{c.q}.{name}", []).append((None, c.f, value))
        for f in self.files.values():
            for name, values in f.module_assigns.items():
                for v in values:
                    stores.setdefault(f"{f.dotted}.{name}", []).append((None, f, v))
        # a function also used as a value (a thread target, a callback, ``partial(f)``, stored) is called by code
        # the facts do not see, with arguments they do not see: its parameters may hold any object
        names = {fn.node.name for fn in self.fns.values()}
        escaped: set[str] = set()
        for fn in self.fns.values():
            funcs = {id(c.func) for c in fn.call_nodes}
            for n in _own_nodes(fn.node):
                if isinstance(n, (ast.Name, ast.Attribute)) and isinstance(n.ctx, ast.Load) and id(n) not in funcs \
                        and _last_name(n) in names:
                    escaped |= set(self.func_refs(n, fn))
        for f in self.files.values():
            for v in [v for vs in f.module_assigns.values() for v in vs if v is not None] + list(f.calls):
                funcs = {id(n.func) for n in ast.walk(v) if isinstance(n, ast.Call)}
                for n in ast.walk(v):
                    if isinstance(n, ast.Name) and n.id in names and id(n) not in funcs:
                        r = self.ref(n.id, None, f)
                        if r and r[0] == "func":
                            escaped.add(r[1])
        self._osites, self._ostores, self._oescaped, self._owild = sites, stores, escaped, wild
        self.obj_src: dict = {}
        self._oparam: dict = {}
        for _ in range(40):
            changed = False
            for k, sts in stores.items():
                new = self._ojoin([self._obj_value(v, fn, f) if v is not None else _OUNK for fn, f, v in sts])
                if new != self.obj_src.get(k):
                    self.obj_src[k], changed = new, True
            for g, ss in sites.items():
                gf = self.fns[g]
                a = gf.node.args
                pos = a.posonlyargs + a.args
                defaults = dict(zip([x.arg for x in pos[len(pos) - len(a.defaults):]], a.defaults))
                defaults.update({x.arg: d for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is not None})
                skip = 1 if gf.kind in ("method", "property", "setter", "classmethod") and gf.positional else 0
                for p in gf.positional[skip:] + [x.arg for x in a.kwonlyargs]:
                    if g in escaped:
                        self._oparam[(g, p)] = _OUNK
                        continue
                    outs = []
                    for fn, f, c, res in ss:
                        hidden = any(isinstance(x, ast.Starred) for x in c.args) or any(k.arg is None
                                                                                          for k in c.keywords)
                        arg = _param_arg(self, c, g, p, res.bound, fn)
                        if arg is not None:
                            outs.append(self._obj_value(arg, fn, f))
                        elif p in defaults and not hidden:
                            outs.append(self._obj_value(defaults[p], None, gf.f))
                        else:
                            outs.append(_OUNK)
                    new = self._ojoin(outs)
                    if new != self._oparam.get((g, p)):
                        self._oparam[(g, p)], changed = new, True
            if not changed:
                break
        else:                                      # no fixpoint in 40 rounds: every table may hold any object
            self.obj_src = {k: (v[0], v[1] | {"?"}) for k, v in self.obj_src.items()}
            self._oparam = {k: (v[0], v[1] | {"?"}) for k, v in self._oparam.items()}

    @staticmethod
    def _ojoin(outs) -> tuple[frozenset, frozenset]:
        sites, flags = set(), set()
        for s_, f_ in outs:
            sites |= s_
            flags |= f_
        return frozenset(sites), frozenset(flags)

    def _param_flags(self, b: _Fn, name: str) -> tuple[frozenset, frozenset]:
        """The bottom-or-default value of a parameter: bottom until computed when the function has resolved call
        sites; "user" for a public top-level function or method no project code calls (user code calls it);
        "?" for ``*args`` / ``**kw``, a function also used as a value, or a private one no project code calls."""
        ba = b.node.args
        if name in {x.arg for x in (ba.vararg, ba.kwarg) if x is not None} or b.q in self._oescaped:
            return _OUNK
        if (b.q, name) in self._oparam:
            return self._oparam[(b.q, name)]
        if b.q in self._osites:
            return EMPTY, EMPTY
        n = b.node.name
        public = (not n.startswith("_") or (n.startswith("__") and n.endswith("__"))) and b.outer is None and (
            not b.cls or not self.classes[b.cls].node.name.startswith("_"))
        return (EMPTY, frozenset(["user"])) if public else _OUNK

    def _obj_value(self, v, fn: _Fn | None, f: _File | None, d: int = 0) -> tuple[frozenset, frozenset]:
        """(allocation sites, flags) of a value, reading the current ``obj_src`` / ``_oparam`` tables; ``fn``
        None: module-level code of ``f``."""
        if v is None or d > 8:
            return _OUNK
        if isinstance(v, ast.Constant):
            return EMPTY, EMPTY                     # None or a literal: no project object
        if isinstance(v, ast.NamedExpr):
            return self._obj_value(v.value, fn, f, d + 1)
        if isinstance(v, ast.IfExp):
            return self._ojoin([self._obj_value(v.body, fn, f, d + 1), self._obj_value(v.orelse, fn, f, d + 1)])
        if isinstance(v, ast.BoolOp):
            return self._ojoin([self._obj_value(x, fn, f, d + 1) for x in v.values])
        rel = fn.f.rel if fn is not None else f.rel if f is not None else "?"
        if isinstance(v, ast.Call):
            if fn is None:
                res = self._res_ref(self.expr_ref(v.func, None, f), _text(v.func), bound=False)
            else:
                res = self.resolve_call(v, fn)
            if res.ctor or res.ctors:
                return frozenset([f"{rel}:{v.lineno}:{v.col_offset}"]), EMPTY
            if _last_name(v.func) == "cast" and len(v.args) == 2:
                return self._obj_value(v.args[1], fn, f, d + 1)
            if res.status == "proj" and res.targets:
                outs = []
                for g in res.targets:
                    gf = self.fns.get(g)
                    if gf is None or gf.is_gen or gf.is_async:
                        return _OUNK
                    outs += [self._obj_value(r, gf, None, d + 1) for r in gf.returns] or [(EMPTY, EMPTY)]
                return self._ojoin(outs)
            return _OUNK
        if isinstance(v, ast.Name):
            if fn is None:
                r = self.expr_ref(v, None, f)
                return self._osrc(r[1]) if r and r[0] == "global" else _OUNK
            b = self.binder(fn, v.id)
            if b is None or v.id in fn.globals:
                k = f"{fn.f.dotted}.{v.id}" if v.id in fn.globals else None
                if k is None:
                    r = self.ref(v.id, fn)
                    k = r[1] if r and r[0] == "global" else None
                return self._osrc(k) if k else _OUNK
            if v.id == b.self_name or v.id in b.other_binds or v.id in b.for_iters:
                return _OUNK
            outs = [self._param_flags(b, v.id)] if v.id in b.params else []
            outs += [self._obj_value(x, b, None, d + 1) for x in b.assigns.get(v.id, [])]
            return self._ojoin(outs) if outs else _OUNK
        if isinstance(v, ast.Attribute):
            if fn is None:
                r = self.expr_ref(v, None, f)
                return self._osrc(r[1]) if r and r[0] == "global" else _OUNK
            getters = {g for t in self.types(v.value, fn) if t in self.classes for g in [self.prop(t, v.attr)] if g}
            if getters:
                outs = []
                for g in sorted(getters):
                    gf = self.fns[g]
                    outs += [self._obj_value(r, gf, None, d + 1) for r in gf.returns] or [_OUNK]
                return self._ojoin(outs)
            ks = self.container_keys(v, fn)
            if not ks:
                return _OUNK
            return self._ojoin([self._osrc(k) for k in ks])
        return _OUNK

    def _osrc(self, k: str) -> tuple[frozenset, frozenset]:
        """The current table value of a key: bottom until computed when something stores into it; a key nothing
        in the project stores into may hold any object, and so may an attribute some code stores on a receiver
        of no known class (or through ``setattr``)."""
        if k.rpartition(".")[2] in self._owild or "*" in self._owild:
            return _OUNK
        return self.obj_src.get(k, (EMPTY, EMPTY) if k in self._ostores else _OUNK)

    def obj_of(self, k: str) -> tuple[frozenset, frozenset]:
        """(allocation sites, flags) an owner key may hold, after ``compute_obj_sources`` ("?": any object)."""
        return self._osrc(k) if hasattr(self, "obj_src") else _OUNK

    def may_share(self, a, b) -> bool:
        """May two owners (sets of owner attribute keys; None: unknown) hold one object? Unknown may be any. Two
        keys may when they are one key, their allocation sites meet, either may hold an untraceable object ("?"),
        or both hold what user code passes ("user": the user may pass one object to both)."""
        if a is None or b is None or a & b:
            return True
        for x in a:
            sx, fx = self.obj_of(x)
            if "?" in fx:
                return True
            for y in b:
                sy, fy = self.obj_of(y)
                if "?" in fy or sx & sy or ("user" in fx and "user" in fy):
                    return True
        return False

    def owned(self, keys) -> bool:
        """Every object these owner keys may hold is built by project code at a known site (no flag): an object
        of theirs is the owner's own, used elsewhere only if code takes it out of the owner."""
        return keys is not None and all(not self.obj_of(k)[1] and self.obj_of(k)[0] for k in keys)

    def user_fed(self, k: str) -> bool:
        """Owner key ``k`` holds objects user code passes in (flag "user"), and nothing untraceable."""
        f = self.obj_of(k)[1]
        return "user" in f and "?" not in f

    def lock_ids(self, e, fn: _Fn) -> list[str]:
        name = _last_name(e)
        ts = self.types(e, fn)
        if not (ts & _LOCK_TYPES or _LOCK_NAME.search(name or "")):
            return []
        if isinstance(e, ast.Call):
            return []                              # a lock made per use protects nothing shared
        keys, _ = self.state_keys(e, fn)
        if keys:
            return sorted({self.canon.get(k, k) for k in keys})
        if isinstance(e, ast.Attribute):
            proj = [t for t in self.types(e.value, fn) if t in self.classes]
            if proj:
                return sorted({self.canon.get(k, k) for t in proj for o in self.owners(t, e.attr)
                               for k in [f"{o}.{e.attr}"]})
        r = self.expr_ref(e, fn)
        if r and r[0] == "global":
            return [r[1]]
        if isinstance(e, ast.Name) and self.binder(fn, e.id) is not None:
            b = self.binder(fn, e.id)
            k = f"{b.q}:{e.id}"
            if self.fresh_lock(b, e.id):
                self.fresh_locks.add(k)
            return [k]
        return [f"?{_text(e)}@{fn.q}"]

    def fresh_lock(self, fn: _Fn, name: str) -> bool:
        """A lock ``fn`` builds in its local ``name`` on each call, or each loop pass (``concurrent.futures``'
        ``safe_guard_lock = self._context.BoundedSemaphore(1)`` in ``_adjust_process_count``). Every binding of
        the name is a call that constructs a lock; it is no parameter, global, import or other binding; and no
        function, lambda or class nested in ``fn`` reads it (a closure would share one call's object with the
        threads it starts). Two calls, or two passes, never hold one such object, so it excludes nothing between
        threads: the facts still key it (``function:name``, for tags and acquisitions) but never count it as
        held. The facts do not show it shared; a lock stored on ``self`` or a module is keyed there instead."""
        ck = (fn.q, name)
        if ck in self._fresh_cache:
            return self._fresh_cache[ck]
        self._fresh_cache[ck] = False                 # re-entry through types() reads it as not fresh
        ok = not (name in fn.params or name in fn.globals or name in fn.other_binds or name in fn.for_iters
                  or name in fn.imports)
        srcs = fn.assigns.get(name) or []
        ok = ok and bool(srcs) and all(isinstance(v, ast.Call) and (_last_name(v.func) in _LOCK_CTOR_NAMES
                                                                    or bool(self.types(v, fn) & _LOCK_TYPES))
                                       for v in srcs)
        if ok:
            for n in ast.walk(fn.node):
                if n is not fn.node and isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda,
                                                       ast.ClassDef)) \
                        and any(isinstance(x, ast.Name) and x.id == name for x in ast.walk(n)):
                    ok = False
                    break
        self._fresh_cache[ck] = ok
        return ok


def _param_arg(e, c: ast.Call, g: str, pname: str, bound: bool, fn: _Fn):
    """The argument expression a call passes for parameter ``pname`` of ``g`` (also through ``**d`` with
    ``d`` a local dict literal)."""
    gf = e.fns[g]
    params = list(gf.positional)
    if bound and gf.kind in ("method", "property", "setter", "classmethod") and params:
        params = params[1:]
    for k in c.keywords:
        if k.arg == pname:
            return k.value
        if k.arg is None and isinstance(k.value, ast.Name):
            b = e.binder(fn, k.value.id)
            srcs = b.assigns.get(k.value.id, []) if b else []
            if len(srcs) == 1 and isinstance(srcs[0], ast.Dict):
                for kk, vv in zip(srcs[0].keys, srcs[0].values):
                    if isinstance(kk, ast.Constant) and kk.value == pname:
                        return vv
    if pname in params:
        i = params.index(pname)
        if i < len(c.args) and not any(isinstance(x, ast.Starred) for x in c.args[:i + 1]):
            return c.args[i]
    return None


def _partial_arg(e, c: ast.Call, g: str, pname: str):
    """The argument a ``partial`` binds for parameter ``pname`` of ``g``: ``partial(F, a1,
    ...)`` binds positionally after ``self`` when F is named as a bound method (``self.handle``),
    else from the first parameter; keywords by name."""
    gf = e.fns[g]
    params = list(gf.positional)
    if isinstance(c.args[0], ast.Attribute) and gf.kind in ("method", "property", "setter", "classmethod") \
            and params:
        params = params[1:]
    for k in c.keywords:
        if k.arg == pname:
            return k.value
    if pname in params:
        i = params.index(pname) + 1
        if i < len(c.args):
            return c.args[i]
    return None


def _is_none(v) -> bool:
    """``None`` (project-loop overlay): a local re-bound to it holds no container and no callable, so it adds
    nothing to what the name may hold (``callbacks = callback = None`` after a drain, to release them)."""
    return isinstance(v, ast.Constant) and v.value is None


def _pl_param_arg(e, c: ast.Call, g: str, pname: str, bound: bool, fn: _Fn):
    """``_param_arg`` for the project-loop overlay only: also through ``**kw`` with ``kw`` a local bound once to
    ``dict(name=value, ...)`` (``kwargs = dict(timeouts=timeouts); Poller(**kwargs)``)."""
    a = _param_arg(e, c, g, pname, bound, fn)
    if a is not None:
        return a
    for k in c.keywords:
        if k.arg is None and isinstance(k.value, ast.Name):
            b = e.binder(fn, k.value.id)
            srcs = b.assigns.get(k.value.id, []) if b else []
            if len(srcs) == 1 and isinstance(srcs[0], ast.Call) and isinstance(srcs[0].func, ast.Name) \
                    and srcs[0].func.id == "dict" and not srcs[0].args:
                for kw in srcs[0].keywords:
                    if kw.arg == pname:
                        return kw.value
    return None


# ----------------------------------------------------------------------------- the walk

class _Walk:
    """One function's calls, accesses, context starts and locks held, in statement order."""

    def __init__(self, eng: _Engine, fn: _Fn):
        self.e, self.fn = eng, fn
        self.call_funcs: set[int] = set()
        self.sync_recv: set[int] = set()          # receivers of a sync-object call (their load is internally locked)

    def run(self) -> None:
        self.loops: list[dict] = []
        self.body(self.fn.node.body, frozenset())

    # -- locks ----------------------------------------------------------------------------------
    @staticmethod
    def _is_try(c: ast.Call) -> bool:
        """``acquire(False)``, ``acquire(blocking=False)``, ``acquire(0)`` or one with a timeout: an
        acquisition that may fail, so it holds the lock only where its result said it succeeded."""
        def false(x):
            return isinstance(x, ast.Constant) and x.value in (False, 0) and x.value is not None
        if c.args and false(c.args[0]):
            return True
        if len(c.args) >= 2 and not (isinstance(c.args[1], ast.Constant) and c.args[1].value in (-1, None)):
            return True
        for k in c.keywords:
            if k.arg == "blocking" and false(k.value):
                return True
            if k.arg == "timeout" and not (isinstance(k.value, ast.Constant) and k.value.value in (-1, None)):
                return True
        return False

    def _lock_call(self, e) -> tuple | None:
        """("acquire" | "release", lock ids, try-lock?) for a call of a lock's acquire/release."""
        if isinstance(e, ast.Await):
            e = e.value
        if isinstance(e, ast.Call) and isinstance(e.func, ast.Attribute) and \
                e.func.attr in ("acquire", "release", "acquire_lock", "release_lock"):
            ids = self.e.lock_ids(e.func.value, self.fn)
            if ids:
                acq = "acquire" in e.func.attr
                return ("acquire" if acq else "release", ids, acq and self._is_try(e))
        return None

    def _released_inside(self, s) -> set[str]:
        out = set()
        for n in ast.walk(s):
            if isinstance(n, ast.Call):
                lc = self._lock_call(n)
                if lc and lc[0] == "release":
                    out |= set(lc[1])
        return out

    def _released_in(self, stmts) -> set[str]:
        out: set[str] = set()
        for s in stmts:
            out |= self._released_inside(s)
        return out

    def _cm_locks(self, c: ast.Call, is_async: bool) -> tuple[list[str], str | None]:
        """The locks a ``with`` item ``c`` = ``h(...)`` holds for the with-body when every project function it
        may call is a ``@contextmanager`` (``@asynccontextmanager`` for ``async with``) holding them at each of
        its yields (``_Engine.cm_locks``); the intersection over those functions. A lock a helper takes
        through its parameter is the lock the call passes. ([], None) otherwise."""
        e = self.e
        res = e.resolve_call(c, self.fn)
        if res.status != "proj" or not res.targets:
            return [], None
        out = None
        for g in res.targets:
            gf = e.fns.get(g)
            if gf is None or _cm_kind(gf) != ("async" if is_async else "sync") or not e.cm_locks.get(g):
                return [], None
            mine = set()
            for lk in e.cm_locks[g]:
                if lk.startswith(g + ":"):
                    a = _param_arg(e, c, g, lk[len(g) + 1:], res.bound, self.fn)
                    mine |= set(e.lock_ids(a, self.fn)) if a is not None else set()
                else:
                    mine.add(lk)
            out = mine if out is None else out & mine
        out = {x for x in (out or ()) if not x.startswith("?")}
        return (sorted(out), ",".join(sorted(res.targets))) if out else ([], None)

    def _shared(self, ids) -> set[str]:
        """The lock ids that may exclude another thread: all but locks built afresh per call."""
        return {x for x in ids if x not in self.e.fresh_locks}

    def _mark(self, s, held) -> None:
        for ln in range(s.lineno, (s.end_lineno or s.lineno) + 1):
            self.fn.line_locks[ln] = frozenset(held)

    def _acquired(self, ids, line, held, try_lock) -> None:
        self.fn.acquires.extend((x, line, frozenset(held), try_lock) for x in ids)

    def _snapshot(self) -> tuple:
        fn = self.fn
        return (len(fn.calls), len(fn.accs), len(fn.starts), len(fn.acquires), self.e.unresolved_accesses,
                len(fn.blocking), len(fn.arg_edges))

    def _restore(self, snap) -> None:
        fn = self.fn
        del fn.calls[snap[0]:], fn.accs[snap[1]:], fn.starts[snap[2]:], fn.acquires[snap[3]:]
        del fn.blocking[snap[5]:], fn.arg_edges[snap[6]:]
        self.e.unresolved_accesses = snap[4]

    @staticmethod
    def _join(outs) -> frozenset | None:
        """The locks held after paths meet: the intersection over the paths that fall through
        (None: no path does)."""
        live = [o for o in outs if o is not None]
        if not live:
            return None
        return frozenset.intersection(*live)

    def body(self, stmts, held: frozenset) -> frozenset | None:
        """Walk a statement list from ``held``; the locks held where it falls through, or None when
        every path leaves it (return, raise, break, continue). Dead code after such a statement is
        still walked, with the locks held before it."""
        cur: frozenset | None = frozenset(held)
        last = cur
        for s in stmts:
            at = cur if cur is not None else last
            last = at
            out = self._step(s, at)
            cur = out if cur is not None else None
        return cur

    def _step(self, s, cur: frozenset) -> frozenset | None:
        if isinstance(s, ast.Expr):
            lc = self._lock_call(s.value)
            if lc:
                self._mark(s, cur)
                self.expr(s.value, cur)
                if lc[0] == "acquire":
                    self._acquired(lc[1], s.lineno, cur, lc[2])
                    return cur if lc[2] else cur | self._shared(lc[1])     # a try-lock's result was dropped
                return cur - set(lc[1])
        if isinstance(s, ast.If):
            test, neg = s.test, False
            if isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not):
                test, neg = test.operand, True
            lc = self._lock_call(test)
            if lc and lc[0] == "acquire":
                self._mark(s, cur)
                self.expr(s.test, cur)
                self._acquired(lc[1], s.lineno, cur, lc[2])
                got = cur | self._shared(lc[1])
                if neg:                                 # if not l.acquire(False): ... else: <held>
                    return self._join([self.body(s.body, cur), self.body(s.orelse, got)])
                return self._join([self.body(s.body, got), self.body(s.orelse, cur)])
        return self.stmt(s, cur)

    def _loop(self, s, held: frozenset) -> frozenset | None:
        """A for/while loop: the locks held at the head are those held on entry and at the end of
        every iteration (a fixpoint over a side-effect-free pre-walk when the body releases a lock)."""
        self._mark(s, held)
        is_for = isinstance(s, (ast.For, ast.AsyncFor))
        if is_for:
            self.expr(s.iter, held)
            self._iter_read(s.iter, held)      # the loop iterates the container: a read
        head = held
        if self._released_in(s.body) & held:
            for _ in range(4):
                snap = self._snapshot()
                self.loops.append({"breaks": [], "conts": []})
                if not is_for:
                    self.expr(s.test, head)
                bo = self.body(s.body, head)
                fr = self.loops.pop()
                self._restore(snap)
                new = self._join([head, bo] + fr["conts"])
                if new == head:
                    break
                head = new
        self.loops.append({"breaks": [], "conts": []})
        if is_for:
            self.store(s.target, head)
        else:
            self.expr(s.test, head)
        self.body(s.body, head)
        fr = self.loops.pop()
        forever = not is_for and isinstance(s.test, ast.Constant) and bool(s.test.value)
        outs = list(fr["breaks"])
        orelse = self.body(s.orelse, head)
        if not forever:
            outs.append(orelse)
        return self._join(outs)

    def _try(self, s, held: frozenset) -> frozenset | None:
        self._mark(s, held)
        handler_in = held - self._released_in(s.body)  # an exception may come after a release in the body
        bo = self.body(s.body, held)
        outs = [self.body(s.orelse, bo)] if bo is not None else []
        for h in s.handlers:
            if h.type is not None:
                self.expr(h.type, handler_in)
            outs.append(self.body(h.body, handler_in))
        normal = self._join(outs)
        if not s.finalbody:
            return normal
        f_in = handler_in if normal is None else handler_in & normal
        fo = self.body(s.finalbody, f_in)
        if normal is None or fo is None:
            return None
        return fo | ((normal - f_in) - self._released_in(s.finalbody))

    def stmt(self, s, held: frozenset) -> frozenset | None:
        if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for d in s.decorator_list:
                self.expr(d, held)
            return held
        self._mark(s, held)
        if isinstance(s, (ast.With, ast.AsyncWith)):
            inner = set(held)
            for it in s.items:
                self.expr(it.context_expr, held)
                ids = self.e.lock_ids(it.context_expr, self.fn)
                via = None
                if not ids and isinstance(it.context_expr, ast.Call):
                    ids, via = self._cm_locks(it.context_expr, isinstance(s, ast.AsyncWith))
                self._acquired(ids, s.lineno, inner, False)
                if via:
                    self.fn.acquire_via.update({(x, s.lineno): via for x in ids})
                if ids and isinstance(s, ast.With) and not via:  # the helper's own ``with L`` is its blocking call
                    typed = bool(self.e.types(it.context_expr, self.fn) & _LOCK_TYPES)
                    self.fn.blocking.append({"line": s.lineno, "call": f"with {_text(it.context_expr)}",
                                             "op": "acquire", "on": "Lock", "timeout": False,
                                             "locks": frozenset(inner), "confidence": "type" if typed else "name",
                                             "_recv": it.context_expr, "_keys": ids})
                inner |= self._shared(ids)
                for t in self.e.types(it.context_expr, self.fn):
                    if t in self.e.classes:
                        for m in ("__enter__", "__exit__", "__aenter__", "__aexit__"):
                            g = self.e.lookup(t, m)
                            if g:
                                self.fn.calls.append(([g], s.lineno, held, "proj", f"with {m}", None))
                if it.optional_vars is not None:
                    self.store(it.optional_vars, frozenset(inner))
            bo = self.body(s.body, frozenset(inner))
            return None if bo is None else bo - (frozenset(inner) - held)
        if isinstance(s, ast.If):
            self.expr(s.test, held)
            return self._join([self.body(s.body, held), self.body(s.orelse, held)])
        if isinstance(s, (ast.While, ast.For, ast.AsyncFor)):
            return self._loop(s, held)
        if isinstance(s, ast.Try) or (hasattr(ast, "TryStar") and isinstance(s, ast.TryStar)):
            return self._try(s, held)
        if isinstance(s, ast.Match):
            self.expr(s.subject, held)
            outs = [held]
            for case in s.cases:
                if case.guard is not None:
                    self.expr(case.guard, held)
                outs.append(self.body(case.body, held))
            return self._join(outs)
        if isinstance(s, (ast.Break, ast.Continue)):
            if self.loops:
                self.loops[-1]["breaks" if isinstance(s, ast.Break) else "conts"].append(held)
            return None
        self._simple(s, held)
        if isinstance(s, (ast.Return, ast.Raise)):
            return None
        return held - self._released_inside(s)

    def _simple(self, s, held: frozenset) -> None:
        if isinstance(s, ast.Assign):
            self.expr(s.value, held)
            for t in s.targets:
                self.store(t, held)
            return
        if isinstance(s, ast.AnnAssign):
            if s.value is not None:
                self.expr(s.value, held)
                self.store(s.target, held)
            return
        if isinstance(s, ast.AugAssign):
            self.expr(s.value, held)
            t = s.target
            if isinstance(t, ast.Attribute):
                self.expr(t.value, held)
                keys, via = self.e.state_keys(t, self.fn)
                for k in keys:
                    self._acc(k, "read", t, ("LOAD_ATTR",), held, via, rebind=True)
                    self._acc(k, "write", t, ("STORE_ATTR",), held, via, rebind=True)
                self._prop_call(t, held, store=True)
            elif isinstance(t, ast.Name):
                keys, via = self.e.state_keys(t, self.fn)
                for k in keys:
                    self._acc(k, "read", t, ("LOAD_GLOBAL", "LOAD_NAME", "LOAD_DEREF"), held, via, rebind=True)
                    self._acc(k, "write", t, ("STORE_GLOBAL", "STORE_NAME"), held, via, rebind=True)
            elif isinstance(t, ast.Subscript):
                self.expr(t.slice, held)
                self.expr(t.value, held)
                keys, _ = self.e.state_keys(t.value, self.fn)
                if not keys:
                    keys = self.e.alias_keys(t.value, self.fn)
                for k in keys:
                    # ``d[k] += 1`` reads the item before writing it (read-modify-write)
                    self._acc(k, "read", t, ("BINARY_SUBSCR",), held, "item")
                    self._acc(k, "write", t, ("STORE_SUBSCR",), held, "item")
            return
        if isinstance(s, ast.Delete):
            for t in s.targets:
                self.store(t, held, delete=True)
            return
        for c in ast.iter_child_nodes(s):
            if isinstance(c, ast.stmt):
                self.stmt(c, held)
            elif isinstance(c, ast.expr):
                self.expr(c, held)

    def store(self, t, held: frozenset, delete: bool = False) -> None:
        if isinstance(t, (ast.Tuple, ast.List)):
            for e in t.elts:
                self.store(e, held, delete)
            return
        if isinstance(t, ast.Starred):
            self.store(t.value, held, delete)
            return
        if isinstance(t, ast.Attribute):
            self.expr(t.value, held)
            keys, via = self.e.state_keys(t, self.fn)
            construction = self.fn.node.name == "__init__" and isinstance(t.value, ast.Name) \
                and t.value.id == (self._owner_self())
            for k in keys:
                self._acc(k, "write", t, ("DELETE_ATTR",) if delete else ("STORE_ATTR",), held,
                          "construction" if construction else via, construction=construction, rebind=True)
            if not keys:
                # an attribute store on a ``threading.local()`` (``self._flag.acquired = True``) writes the state
                # the local holds: recorded on the attribute that holds the local, marked ``threadlocal:<attr>``
                # It is per OS thread: never paired across contexts (``run``), and shared by
                # every task of one event loop, which runs on one thread
                for k in self.e.threadlocal_keys(t.value, self.fn):
                    self._acc(k, "write", t, ("DELETE_ATTR",) if delete else ("STORE_ATTR",), held,
                              f"threadlocal:{t.attr}")
            self._prop_call(t, held, store=True)
            return
        if isinstance(t, ast.Subscript):
            self.expr(t.value, held)
            self.expr(t.slice, held)
            keys, _ = self.e.state_keys(t.value, self.fn)
            if not keys:
                keys = self.e.alias_keys(t.value, self.fn)     # d[k] = v where d is self.d
            for k in keys:
                self._acc(k, "write", t, ("DELETE_SUBSCR",) if delete else ("STORE_SUBSCR", "STORE_SLICE"), held,
                          "item")
            return
        if isinstance(t, ast.Name):
            keys, via = self.e.state_keys(t, self.fn)
            if t.id in self.fn.globals:
                for k in keys:
                    self._acc(k, "write", t, ("DELETE_GLOBAL",) if delete else ("STORE_GLOBAL",), held, via,
                              rebind=True)
            return
        self.expr(t, held)

    def _owner_self(self) -> str | None:
        return self.fn.self_name

    def _acc(self, state, rw, node, ops, held, via, sync=False, construction=False, rebind=False) -> None:
        # an alias: attributed to the one object's item; rebinding the name itself (``self.y = ...``) is not
        canon = state if rebind else self.e.canon.get(state, state)
        recv = self._recv(node, state) if canon == state else None
        self.fn.accs.append(_Acc(canon, rw, node.lineno, _span(node), ops, held, via, sync, construction,
                                 state if canon != state else "", recv))

    def _recv(self, node, state: str):
        """The receiver whose object holds ``state`` at this access (owner paths): the attribute expression naming the
        state is found in ``node`` (``X.a``; ``X.a[k] = v``; ``X.a.append(v)``; ``heapq.heappush(X.a, v)``) and
        ``X`` described by ``owner_desc``. None when the access is not an instance attribute of a project class
        named that way, or the attribute holds a class-level mutable object (one object shared by every instance)."""
        a = node
        if isinstance(a, ast.Subscript):
            a = a.value
        elif isinstance(a, ast.Call):
            f = a.func
            if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Attribute):
                a = f.value
            elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.attr in _ARG0_MUTATOR_NAMES \
                    and a.args:
                a = a.args[0]
            else:
                return None
        if not isinstance(a, ast.Attribute):
            return None
        cls, _, attr = state.rpartition(".")
        if cls not in self.e.classes or a.attr != attr or self.e.class_level(cls, attr):
            return None
        return self.e.owner_desc(a.value, self.fn)

    def _prop_call(self, a: ast.Attribute, held, store=False) -> None:
        for t in self.e.types(a.value, self.fn):
            if t in self.e.classes:
                g = None
                for x in self.e.mro(t):
                    c = self.e.classes[x]
                    if a.attr in (c.setters if store else c.props):
                        g = (c.setters if store else c.props)[a.attr]
                        break
                if g:
                    self.fn.calls.append(([g], a.lineno, held, "proj", f"property {a.attr}", _span(a)))
                    self.fn.call_recv[_span(a)] = self.e.owner_desc(a.value, self.fn)

    def expr(self, e, held: frozenset) -> None:
        if e is None:
            return
        stack = [e]
        while stack:
            n = stack.pop()
            if isinstance(n, (ast.Lambda, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            self.fn.spans.setdefault(_span(n), []).append(n) if hasattr(n, "lineno") else None
            if isinstance(n, ast.Call):
                self.call_funcs.add(id(n.func))
                self.call(n, held)
            elif isinstance(n, ast.Await):
                self._await(n, held)
            elif isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load) and id(n) not in self.call_funcs:
                keys, via = self.e.state_keys(n, self.fn)
                for k in keys:
                    self._acc(k, "read", n, ("LOAD_ATTR",), held, via, sync=id(n) in self.sync_recv)
                self._prop_call(n, held)
            elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                keys, via = self.e.state_keys(n, self.fn)
                for k in keys:
                    self._acc(k, "read", n, ("LOAD_GLOBAL", "LOAD_NAME", "LOAD_DEREF"), held, via)
            elif isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Load):
                # a subscript load reads the container's item (``d[k]``), like a store
                # writes it; without the read, check-then-act across ``d[k]`` is invisible
                keys, _ = self.e.state_keys(n.value, self.fn)
                if not keys:
                    keys = self.e.alias_keys(n.value, self.fn)
                for k in keys:
                    self._acc(k, "read", n, ("BINARY_SUBSCR",), held, "item")
            elif isinstance(n, ast.comprehension):
                # a comprehension iterates (``[x for x in self.tasks]``): an iter read of
                # the iterable's container, beside the base read the walk below records
                self._iter_read(n.iter, held)
            stack.extend(reversed(list(ast.iter_child_nodes(n))))

    def _iter_read(self, it, held: frozenset) -> None:
        """An iter read: iterating a container reads it (mutating during the iteration
        raises), recorded beside the base read the normal walk takes. ``it`` is a for/comprehension
        iterable: a container attribute, or a values()/items()/keys() view of one (the call itself
        is recorded at ``call`` instead: a view call returns here without recording)."""
        if isinstance(it, ast.Call) and isinstance(it.func, ast.Attribute) and it.func.attr in _ITER_READERS:
            return
        e = it.func.value if isinstance(it, ast.Call) and isinstance(it.func, ast.Attribute) else it
        keys, _ = self.e.state_keys(e, self.fn)
        if not keys:
            keys = self.e.alias_keys(e, self.fn)
        for k in keys:
            self._acc(k, "read", it, ("GET_ITER", "CALL", "CALL_KW", "CALL_FUNCTION_EX", "LOAD_ATTR"),
                      held, "iter")

    def _await(self, n: ast.Await, held: frozenset) -> None:
        """``await x`` where x is an instance of a project class that defines ``__await__`` runs that ``__await__``
        here: a call edge, so contexts and locks propagate to it."""
        gs = self.e.await_targets(n.value, self.fn, coroutines=False)    # ``await f()``: the call is an edge already
        if gs:
            self.fn.calls.append((gs, n.lineno, held, "proj", f"await {_text(n.value)}", None))

    def call(self, c: ast.Call, held: frozenset) -> None:
        res = self.e.resolve_call(c, self.fn)
        if not res.targets and isinstance(c.func, ast.Attribute) and c.func.attr == "__await__" and not c.args:
            # ``x.__await__()``: the __await__ of x's project class, or the coroutine an async function returns
            # (``yield from handler.complete_async().__await__()``)
            gs = self.e.await_targets(c.func.value, self.fn)
            if gs:
                res = _Res(gs, "proj", res.text)
        self.fn.calls.append((res.targets, c.lineno, held, res.status, res.text, _span(c)))
        if res.status == "proj" and isinstance(c.func, ast.Attribute) and not res.ctor and not res.ctors:
            self.fn.call_recv[_span(c)] = self.e.owner_desc(c.func.value, self.fn, call=True)
        n_starts = len(self.fn.starts)
        self.starts(c, res)
        self._loop_and_fork(c, held)
        if res.status == "proj" and len(self.fn.starts) == n_starts:
            # a function passed to project code may be called by it, on this thread
            for a in list(c.args) + [k.value for k in c.keywords]:
                if isinstance(a, (ast.Name, ast.Attribute)) or (isinstance(a, ast.Call) and _last_name(a.func) == "partial"):
                    refs = self.e.func_refs(a, self.fn)
                    if refs:
                        entry = (refs, c.lineno, held, "arg:" + ",".join(res.targets), f"{res.text}(<{_text(a)}>)",
                                 None)
                        self.fn.calls.append(entry)
                        self.fn.arg_edges.append((entry, c, a))
        f = c.func
        if res.status == "ext" and c.args and not isinstance(c.args[0], ast.Starred):
            mod, _, name = res.text.rpartition(".")
            if name in _ARG0_MUTATORS.get(mod, {}):        # heapq.heappush(self.h, x) writes self.h
                keys, _ = self.e.state_keys(c.args[0], self.fn)
                if not keys:
                    keys = self.e.alias_keys(c.args[0], self.fn)
                for k in keys:
                    self._acc(k, "write", c, ("CALL", "CALL_KW", "CALL_FUNCTION_EX"), held, name)
        self._blocking(c, res, held)
        if isinstance(f, ast.Attribute) and self._queue_op(c, held):
            return
        if isinstance(f, ast.Attribute) and res.status != "proj" and self._sync_op(c, held):
            return
        if isinstance(f, ast.Attribute) and res.status != "proj" and f.attr in _MUTATORS:
            recv = f.value
            while isinstance(recv, ast.Subscript):
                recv = recv.value      # self.d[k].add(v) mutates self.d (as store() unwraps)
            keys, _ = self.e.state_keys(recv, self.fn)
            if not keys:
                keys = self.e.alias_keys(recv, self.fn)      # q.put(...) where q is self.q, or loops over them
            for k in keys:
                self._acc(k, "write", c, ("CALL", "CALL_KW", "CALL_FUNCTION_EX"), held, f.attr, sync=f.attr in _SYNC)
            if f.attr in _POP_READERS:
                # pop/popitem remove AND return an item: a read as well as the write
                for k in keys:
                    self._acc(k, "read", c, ("CALL", "CALL_KW", "CALL_FUNCTION_EX"), held, "item")
        if isinstance(f, ast.Attribute) and res.status != "proj" and f.attr in _ITER_READERS:
            # a values()/items()/keys() view iterates the container: an iter read
            keys, _ = self.e.state_keys(f.value, self.fn)
            if not keys:
                keys = self.e.alias_keys(f.value, self.fn)
            for k in keys:
                self._acc(k, "read", c, ("CALL", "CALL_KW", "CALL_FUNCTION_EX"), held, "iter")
        if isinstance(f, ast.Attribute) and res.status != "proj" and f.attr in _ITEM_READERS:
            # d.get(k) reads an item, like a subscript load
            keys, _ = self.e.state_keys(f.value, self.fn)
            if not keys:
                keys = self.e.alias_keys(f.value, self.fn)
            for k in keys:
                self._acc(k, "read", c, ("CALL", "CALL_KW", "CALL_FUNCTION_EX"), held, "item")

    # -- sync objects and blocking calls -------------------------------------------------------
    def _ext_classes(self, recv) -> set[str]:
        """The library classes (``ext:`` types, last part) of a receiver, plus "Thread" for an instance of
        a project subclass of ``threading.Thread``."""
        out = set()
        for t in self.e.types(recv, self.fn):
            if t.startswith("ext:"):
                out.add(t[4:])
            elif t in self.e.classes:
                bases = {b for x in self.e.mro(t) for b in self.e.classes[x].ext_bases}
                if "threading.Thread" in bases:
                    out.add("Thread")
                out |= {b.rsplit(".", 1)[-1] for b in bases} & _B_QUEUE    # class EventQueue(queue.Queue)
        return out

    def _queue_kind(self, recv) -> str | None:
        """"queue" for a ``queue.Queue`` kind (also a project subclass of one), "deque" for a
        ``collections.deque``, by the receiver's inferred classes; None otherwise or when it may be another."""
        kinds = set()
        for t in self.e.types(recv, self.fn):
            if t == "ext:NoneType":
                continue                           # cleared (``self.q = None``): holds no other object
            if t.startswith("ext:"):
                n = t[4:].rsplit(".", 1)[-1]
                kinds.add("queue" if n in _B_QUEUE else "deque" if n == "deque" else None)
            elif t in self.e.classes:
                bases = {b.rsplit(".", 1)[-1] for x in self.e.mro(t) for b in self.e.classes[x].ext_bases}
                kinds.add("queue" if bases & _B_QUEUE else "deque" if "deque" in bases else None)
            else:
                kinds.add(None)
        return kinds.pop() if len(kinds) == 1 else None

    def _queue_op(self, c: ast.Call, held) -> bool:
        """``put*`` / ``get*`` / ``task_done`` on a ``queue.Queue`` kind write the queue object, ``qsize`` /
        ``empty`` / ``full`` read it: internally locked accesses (never paired with each other), like a
        ``threading.Event``'s. A deque's ``append*`` / ``pop*`` / ``extend*`` ... write it, unlocked. Recorded on
        the attribute, global, alias or (queue only) local that holds the object."""
        f = c.func
        kind = self._queue_kind(f.value)
        ops = _QUEUE_OPS if kind == "queue" else _DEQUE_OPS if kind == "deque" else {}
        rw = ops.get(f.attr)
        if rw is None:
            return False
        keys, _ = self.e.state_keys(f.value, self.fn)
        if not keys:
            keys = self.e.alias_keys(f.value, self.fn) or (self._local_key(f.value) if kind == "queue" else [])
        sync = kind == "queue"
        if sync:
            self.sync_recv.add(id(f.value))
        for k in keys:
            self._acc(k, rw, c, ("CALL", "CALL_KW", "CALL_FUNCTION_EX"), held, f.attr, sync=sync)
        return True

    def _local_key(self, recv) -> list[str]:
        """``function.local`` for a local (or closure) variable, the name confirm.py uses for locals."""
        if isinstance(recv, ast.Name):
            b = self.e.binder(self.fn, recv.id)
            if b is not None and recv.id != b.self_name:
                return [f"{b.q}.{recv.id}"]
        return []

    def _sync_op(self, c: ast.Call, held) -> bool:
        """``ev.set()`` / ``ev.clear()`` on a ``threading.Event`` (and ``notify`` on a Condition, ``wait``
        on a Barrier) write the object's state; ``wait`` / ``is_set`` read it. Recorded as an internally
        locked access of the attribute, global or local that holds the object."""
        f = c.func
        cls = self._ext_classes(f.value) & set(_SYNC_OBJECTS)
        rw = next((_SYNC_OBJECTS[k][f.attr] for k in sorted(cls) if f.attr in _SYNC_OBJECTS[k]), None)
        if rw is None:
            return False
        keys, _ = self.e.state_keys(f.value, self.fn)
        if not keys:
            keys = self.e.alias_keys(f.value, self.fn) or self._local_key(f.value)
        self.sync_recv.add(id(f.value))
        for k in keys:
            self._acc(k, rw, c, ("CALL", "CALL_KW", "CALL_FUNCTION_EX"), held, f.attr, sync=True)
        return True

    def recv_key(self, e) -> str | None:
        """The key of an executor or loop receiver: its state key (``mod.C._pool``), ``function.local`` for a
        local, else its text."""
        if e is None or (isinstance(e, ast.Constant) and e.value is None):
            return None
        ks = self.e.container_keys(e, self.fn)
        if ks:
            return ks[0]
        lk = self._local_key(e)
        return lk[0] if lk else _text(e)

    def _blocking(self, c: ast.Call, res: _Res, held) -> None:
        """Record a blocking call: one that may park this thread (and so releases the GIL there)."""
        f = c.func
        rec = None

        def kw(name):
            return next((k.value for k in c.keywords if k.arg == name), None)

        def has_timeout(pos):
            t = kw("timeout") if kw("timeout") is not None else (c.args[pos] if len(c.args) > pos else None)
            return t is not None and not (isinstance(t, ast.Constant) and t.value is None)

        if res.status == "ext":
            en = res.text
            if en == "time.sleep":
                rec = ("sleep", "time", True, "type")
            elif en in ("select.select",):
                rec = ("select", "select", len(c.args) > 3 or kw("timeout") is not None, "type")
            elif en == "concurrent.futures.wait":
                rec = ("wait", "Future", has_timeout(1), "type")
        if rec is None and isinstance(f, ast.Attribute) and res.status != "proj":
            m, cls = f.attr, self._ext_classes(f.value)
            proj = any(t in self.e.classes for t in self.e.types(f.value, self.fn))
            if m in ("wait", "wait_for"):
                on = next((x for x in ("Event", "Condition", "Barrier") if x in cls), None)
                if on:
                    rec = ("wait", on, has_timeout(1 if m == "wait_for" else 0), "type")
                elif not proj and not cls and self.e.expr_ref(f.value, self.fn) is None:
                    rec = ("wait", "?", has_timeout(0), "name")
            elif m in ("acquire", "acquire_lock"):
                first = c.args[0] if c.args else kw("blocking")
                nonblocking = isinstance(first, ast.Constant) and first.value in (False, 0) and first.value is not None
                if not nonblocking and self.e.lock_ids(f.value, self.fn):
                    typed = bool(self.e.types(f.value, self.fn) & _LOCK_TYPES)
                    rec = ("acquire", "Lock", has_timeout(1), "type" if typed else "name")
            elif m == "join":
                if cls & _B_THREAD:
                    rec = ("join", "Thread", has_timeout(0), "type")
                elif cls & _B_QUEUE:
                    rec = ("join", "Queue", False, "type")
                elif not proj and not cls and self.e.expr_ref(f.value, self.fn) is None and \
                        all(isinstance(x, ast.Constant) and isinstance(x.value, (int, float)) for x in c.args) and \
                        all(k.arg == "timeout" for k in c.keywords):
                    rec = ("join", "?", has_timeout(0), "name")      # t.join() / t.join(5) on an unknown receiver
            elif m in ("get", "put") and cls & _B_QUEUE:
                bpos = 0 if m == "get" else 1
                b = kw("block") if kw("block") is not None else (c.args[bpos] if len(c.args) > bpos else None)
                if not (isinstance(b, ast.Constant) and b.value in (False, 0) and b.value is not None):
                    rec = (f"queue-{m}", "Queue", has_timeout(bpos + 1), "type")
            elif m == "shutdown" and (cls & _B_EXECUTOR or (not proj and not cls and _last_name(f.value) and
                                                           "pool" in _last_name(f.value).lower())):
                w = kw("wait") if kw("wait") is not None else (c.args[0] if c.args else None)
                if not (isinstance(w, ast.Constant) and w.value in (False, 0) and w.value is not None):
                    rec = ("shutdown", "Executor", False, "type" if cls & _B_EXECUTOR else "name")
            elif m == "result" and (cls & _B_FUTURE):
                rec = ("result", "Future", has_timeout(0), "type")
            elif m in ("select", "poll", "control") and cls & _B_POLLER:
                rec = ("select", sorted(cls & _B_POLLER)[0], bool(c.args) or kw("timeout") is not None, "type")
            elif _cffi_receiver(f):
                rec = ("cffi", "cffi", False, "name")
        if rec is None:
            return
        op, on, timeout, conf = rec
        self.fn.blocking.append({"line": c.lineno, "call": _text(f), "op": op, "on": on, "timeout": bool(timeout),
                                 "locks": frozenset(held), "confidence": conf,
                                 "_recv": f.value if isinstance(f, ast.Attribute) else None, "_keys": None})

    def _ext_receiver(self, c: ast.Call) -> bool:
        """The receiver of method call ``c`` is a library object (every inferred class external), not project code."""
        ts = self.e.types(c.func.value, self.fn)
        return bool(ts) and not any(t in self.e.classes for t in ts) and self.e.resolve_call(c, self.fn).status == "ext"

    def _thread_subclass(self, fn: _Fn) -> bool:
        e = self.e
        cls = fn.cls
        return bool(cls) and cls in e.classes and any(
            b == "threading.Thread" for k in e.mro(cls) if k in e.classes for b in e.classes[k].ext_bases)

    def _loop_and_fork(self, c: ast.Call, held: frozenset) -> None:
        """``asyncio.start_server(cb, ...)`` / ``asyncio.start_unix_server(cb, ...)`` hand ``cb`` to
        the running loop, which calls it for each client (``loop_cbs``). ``os.fork()`` call sites
        (``fork_sites``) and ``os.register_at_fork(before=, after_in_parent=, after_in_child=)`` callbacks
        (``at_fork``)."""
        e, fn = self.e, self.fn
        en = e.ext_name(c.func, fn)
        if en in ("asyncio.start_server", "asyncio.start_unix_server"):
            cb = next((k.value for k in c.keywords if k.arg == "client_connected_cb"),
                      c.args[0] if c.args and not isinstance(c.args[0], ast.Starred) else None)
            refs = sorted(set(e.func_refs(cb, fn))) if cb is not None else []
            if refs:
                fn.loop_cbs.append((refs, c.lineno, held, en))
        elif en in ("os.fork", "os.forkpty", "posix.fork"):
            fn.fork_sites.append((c.lineno, held))
        elif isinstance(c.func, ast.Attribute) and c.func.attr in ("run_forever", "run_until_complete") \
                and self._ext_receiver(c):
            k = self.recv_key(c.func.value)        # this code runs library loop ``k`` on its thread
            if k:
                fn.loop_runs.append((k, c.lineno, c.func.attr))
        elif en == "os.register_at_fork":
            for k in c.keywords:
                if k.arg in ("before", "after_in_parent", "after_in_child"):
                    fn.at_fork += [q for q in e.func_refs(k.value, fn) if q not in fn.at_fork]
                    for q in e.func_refs(k.value, fn):
                        fn.at_fork_roles.setdefault(q, set()).add(k.arg)

    def _forwarded_target(self, c: ast.Call, kind: str, model: str, via: str) -> None:
        """A class-bound factory (``def _start_task(self, *args, **kwargs): return
        threading.Thread(*args, **kwargs)``). A thread constructor whose ``target`` is hidden in this function's own
        ``**kwargs`` (and ``*args``) forwards its callers' ``target=``: the function is a spawner, its callers start
        the thread (``fwd_starts``: (kind, model, call, via, the target's position at a call site, or None))."""
        fn = self.fn
        a = fn.node.args
        kw = a.kwarg.arg if a.kwarg is not None else None
        var = a.vararg.arg if a.vararg is not None else None
        fwd_kw = kw is not None and any(k.arg is None and isinstance(k.value, ast.Name) and k.value.id == kw
                                        and self.e.binder(fn, kw) is fn and kw not in fn.assigns for k in c.keywords)
        star = [i for i, x in enumerate(c.args) if isinstance(x, ast.Starred)]
        fwd_var = var is not None and len(star) == 1 and isinstance(c.args[star[0]].value, ast.Name) \
            and c.args[star[0]].value.id == var and var not in fn.assigns and star[0] <= 1
        if not (fwd_kw or fwd_var):
            return
        i = None
        if fwd_var:                               # Thread(group, target, ...): the target is element 1 - npre
            npos = len(fn.positional) - (1 if fn.self_name is not None and fn.kind != "staticmethod" else 0)
            i = npos + (1 - star[0])
        fn.fwd_starts.append((kind, model, c, via, i))

    def _thread_ctor_alias(self, name: str) -> str:
        """A thread constructor alias (``Task = Process if process else Thread``): a callee
        that is a local name bound to ``threading.Thread`` / ``threading.Timer`` — directly, through another
        local, or on one branch of an ``if`` expression or an ``or`` — is a thread start. The constructor's
        external name, or "" when no binding resolves to one (several plain assignments union; a parameter,
        a loop variable, or any other binding the walk does not track as a plain assignment is not followed)."""
        e, fn = self.e, self.fn
        g = e.binder(fn, name)
        if g is None or name in g.params or name in g.other_binds or name in g.for_iters:
            return ""
        hit = set()

        def leaves(v):
            if isinstance(v, ast.IfExp):
                yield from leaves(v.body)
                yield from leaves(v.orelse)
            elif isinstance(v, ast.BoolOp):
                for x in v.values:
                    yield from leaves(x)
            else:
                yield v

        seen, stack = set(), [name]
        while stack:
            n = stack.pop()
            if n in seen:
                continue
            seen.add(n)
            h = e.binder(fn, n)
            if h is None or n in h.params or n in h.other_binds or n in h.for_iters:
                continue
            for v in h.assigns.get(n, []):
                for leaf in leaves(v):
                    if isinstance(leaf, ast.Name) and e.binder(fn, leaf.id) is not None:
                        stack.append(leaf.id)
                        continue
                    r = e.expr_ref(leaf, h)
                    if r and r[0] in ("ext", "builtin") and r[1] in ("threading.Thread", "threading.Timer"):
                        hit.add(r[1])
        return "threading.Thread" if "threading.Thread" in hit else next(iter(hit), "")

    def starts(self, c: ast.Call, res: _Res) -> None:
        e, fn = self.e, self.fn
        f = c.func
        en = e.ext_name(f, fn)
        alias_of = ""
        if not en and isinstance(f, ast.Name):
            alias_of = self._thread_ctor_alias(f.id)
            if alias_of:
                en = alias_of
        last = _last_name(f)
        attr_call = isinstance(f, ast.Attribute)
        via_alias = f" as {f.id}" if alias_of else ""

        def arg(i, kw=None):
            if kw:
                for k in c.keywords:
                    if k.arg == kw:
                        return k.value
            return c.args[i] if i < len(c.args) and not isinstance(c.args[i], ast.Starred) else None

        def add(kind, model, target, via, note=""):
            if target is not None:
                fn.starts.append((kind, model, [target], c, via, note))

        root = en.split(".")[0] if en else ""
        if en in ("threading.Thread",):
            add("thread", "threads", arg(1, "target"), f"threading.Thread(target=...){via_alias}")
            if arg(1, "target") is None:
                self._forwarded_target(c, "thread", "threads", "threading.Thread(*args, **kwargs)")
        elif en == "threading.Thread.__init__":
            # a Thread subclass's own initializer: ``threading.Thread.__init__(self, target=self._run)``
            add("thread", "threads", arg(2, "target"), "threading.Thread.__init__(self, target=...)")
        elif last == "__init__" and attr_call and isinstance(f.value, ast.Call) and _last_name(f.value.func) == "super" \
                and self._thread_subclass(fn):
            add("thread", "threads", arg(1, "target"), "super().__init__(target=...) in a threading.Thread subclass")
        elif en == "threading.Timer":
            add("thread", "threads", arg(1, "function"), f"threading.Timer{via_alias}")
        elif en.endswith("start_new_thread") or en == "_thread.start_new":
            add("thread", "threads", arg(0), en)
        elif en == "asyncio.to_thread":
            add("thread", "threads", arg(0), en)
        elif en in ("atexit.register",):
            add("callback", "threads", arg(0), en)
        elif en == "signal.signal":
            add("callback", "threads", arg(1), en)
        elif en in ("asyncio.run",) or (root == "asyncio" and last in _ASYNC_STARTS):
            targets = list(c.args) if last == "gather" else [arg(0)]
            for t in targets:
                if isinstance(t, ast.Call):
                    fn.task_args.add(_span(t))
                    if en == "asyncio.run":
                        fn.run_args.add(_span(t))     # runs on this thread's new loop
                add("async-task", "asyncio", t.func if isinstance(t, ast.Call) else t, en)
            if last == "run_coroutine_threadsafe":
                fn.tsafe[id(c)] = self.recv_key(arg(1, "loop"))     # the loop the coroutine is handed to
        elif root in ("gevent", "eventlet") and last in _GREEN:
            add("greenlet", root, arg(_GREEN[last]), en)
        elif attr_call and last in _CALLBACK_METHODS:
            add("callback", "threads", arg(_CALLBACK_METHODS[last]), f".{last}()")
        elif attr_call and last == "submit" and res.status != "proj":
            fn.start_groups[id(c)] = ("pool", self.recv_key(f.value))
            add("thread", "threads", arg(0), ".submit()")
        elif attr_call and last == "map" and res.status != "proj" and arg(0) is not None \
                and e.func_refs(arg(0), fn):
            fn.start_groups[id(c)] = ("pool", self.recv_key(f.value))
            add("thread", "threads", arg(0), ".map()")
        elif attr_call and last == "run_in_executor":
            fn.start_groups[id(c)] = ("pool", self.recv_key(arg(0)) or "asyncio.default-executor")
            add("thread", "threads", arg(1), ".run_in_executor()")
        elif attr_call and last in ("run_callback", "run_callback_threadsafe") \
                and _loop_receiver(f.value):
            # a loop's run_callback (gevent's Loop API):
            # the callable runs on that loop, not on the caller's context. The
            # receiver's attribute chain must name a loop; the name alone, on an
            # arbitrary object, is not evidence.
            fn.start_groups[id(c)] = ("loop", self.recv_key(f.value) or "loop")
            add("callback", "gevent" if fn.q.split(".")[0] == "gevent" else "threads",
                arg(0), f".{last}()")
        elif attr_call and last in _LOOP_HANDOFFS and res.status == "ext":
            # a library event loop (asyncio): the callable runs on the loop's thread, one per loop
            fn.start_groups[id(c)] = ("loop", self.recv_key(f.value) or "asyncio")
            add("callback", "asyncio", arg(_LOOP_HANDOFFS[last]), f".{last}()")
        elif attr_call and last in _ASYNC_STARTS and res.status != "proj":
            targets = list(c.args) if last == "gather" else [arg(0)]
            for t in targets:
                if isinstance(t, ast.Call):
                    fn.task_args.add(_span(t))
                add("async-task", "asyncio", t.func if isinstance(t, ast.Call) else t, f".{last}()")
        else:
            for k in c.keywords:
                if k.arg in _CALLBACK_KEYWORDS:
                    add("callback", "threads", k.value, f"{k.arg}=")
        # project spawners are resolved after every function is walked (they need the whole graph)


# ----------------------------------------------------------------------------- bytecode

class _Code:
    """One function's instructions, its forward control-flow reachability and switch points."""

    def __init__(self, eng: _Engine, fn: _Fn, code, gil, runtime: str = "cpython-gil"):
        self.e, self.fn, self.gil, self.runtime = eng, fn, gil, runtime
        self.cffi_calls: set[int] = set()
        self.ins = list(dis.get_instructions(code))
        n = len(self.ins)
        idx = {i.offset: k for k, i in enumerate(self.ins)}
        succ: list[list[int]] = [[] for _ in range(n)]
        for k, i in enumerate(self.ins):
            jt = getattr(i, "jump_target", None)
            if jt is None and (i.opcode in dis.hasjrel or i.opcode in dis.hasjabs):
                jt = i.argval
            t = idx.get(jt) if isinstance(jt, int) else None
            if i.opname in _UNCOND:
                succ[k] = [t] if t is not None else []
            elif i.opname not in _TERMINAL:
                if k + 1 < n:
                    succ[k].append(k + 1)
                if t is not None:
                    succ[k].append(t)
        # an await/yield-from loops back to its SEND; it continues where the SEND exits
        for k in range(n):
            for t in list(succ[k]):
                if t <= k and self.ins[t].opname == "SEND":
                    succ[k] += [x for x in succ[t] if x > k]
        self.nsucc = [list(s) for s in succ]       # normal control flow only (no exception edges)
        for ent in dis.Bytecode(code).exception_entries:
            t = idx.get(ent.target)
            if t is None:
                continue
            for k, i in enumerate(self.ins):
                if ent.start <= i.offset < ent.end:
                    succ[k].append(t)
        self.succ = succ
        self.reach = [0] * n
        for k in range(n - 1, -1, -1):
            r = 0
            for s in succ[k]:
                if s > k:                          # forward edges only: one loop iteration
                    r |= (1 << s) | self.reach[s]
            self.reach[k] = r
        self.pos: dict[tuple, list[int]] = {}
        for k, i in enumerate(self.ins):
            p = i.positions
            if p is not None and p.lineno is not None:
                self.pos.setdefault((p.lineno, p.col_offset, p.end_lineno, p.end_col_offset), []).append(k)
        self.kind: dict[str, dict[int, str]] = {}
        self.maybe: dict[str, dict[int, str]] = {}
        self.pre: dict[str, dict[int, str]] = {}   # a switch inside the instruction, before its effect

    def node_at(self, k: int, types) -> object | None:
        p = self.ins[k].positions
        if p is None:
            return None
        for n in self.fn.spans.get((p.lineno, p.col_offset, p.end_lineno, p.end_col_offset), ()):
            if isinstance(n, types):
                return n
        return None

    def line(self, k: int) -> int:
        p = self.ins[k].positions
        return p.lineno if p is not None and p.lineno else self.fn.node.lineno

    def classify(self, model: str) -> None:
        if model in self.kind:
            return
        kind, maybe, pre = {}, {}, {}
        e, gil = self.e, self.gil
        for k, i in enumerate(self.ins):
            op = i.opname
            if model == "asyncio":
                if op == "YIELD_VALUE":
                    if _coroutine_def(self.fn):
                        kind[k] = "await/yield"
                    else:
                        # a plain generator's yield (a @contextmanager's) hands a value to its caller on the same
                        # thread; it suspends the task only when a coroutine drives it with ``yield from``
                        maybe[k] = "a yield in a generator that is not a coroutine (a suspension only when a " \
                                   "coroutine drives it with yield from)"
                continue
            if model in ("gevent", "eventlet"):
                if op in gil.CALLS:
                    c = self.node_at(k, ast.Call)
                    if c is None:
                        maybe[k] = "a call the analysis could not match"
                        continue
                    res = e.resolve_call(c, self.fn)
                    name = _last_name(c.func)
                    if name in gil.BLOCKING_METHODS or name in gil.BLOCKING_FUNCS or \
                            any(t in e.may_block for t in res.targets):
                        kind[k] = f"blocking call {res.text}"
                        pre[k] = kind[k]
                    elif res.status == "unresolved":
                        maybe[k] = f"unresolved call {res.text} (may block)"
                continue
            if op == "RESUME" and ((i.arg or 0) & 3) < 2:
                kind[k] = "RESUME"
            elif op == "JUMP_BACKWARD":
                kind[k] = "JUMP_BACKWARD (loop back-edge)"
            elif op in gil.CALLS:
                c = self.node_at(k, ast.Call)
                res = e.resolve_call(c, self.fn) if c is not None else None
                if res is not None and res.targets and not res.ctor and \
                        all(e.fns[t].is_gen or e.fns[t].is_async for t in res.targets):
                    continue                       # only creates a generator/coroutine
                text = res.text if res is not None else "?"
                inline = _inline_c_builtin(e, self.fn, c) if c is not None else None
                if inline is not None:
                    # CPython 3.13+ may specialise this call inline with no eval-breaker
                    # check after it (measured: 0 switches in 3M windows for len), so it
                    # is not a known switch point; unspecialised it checks, so it is not its
                    # absence either. Same policy as confirm's _gil_positive.
                    maybe[k] = (f"a C call that CPython 3.13+ may specialise inline with no "
                                f"eval-breaker check after it ({inline}): maybe a switch point")
                    continue
                kind[k] = f"call {text}"
                parks = self.blocks_inside(k)
                if parks:
                    kind[k] = f"call {text} (blocks inside: {parks})"
                if c is not None and _cffi_receiver(c.func):
                    pre[k] = f"inside the cffi call {text}, before its effect (cffi releases the GIL)"
                    self.cffi_calls.add(k)
                elif res is not None and res.targets and not gil.PY_RETURN_IS_SWITCH:
                    pre[k] = f"RESUME of the Python callee {text}"
                elif _last_name(c.func if c is not None else None) in gil.BLOCKING_METHODS:
                    pre[k] = f"inside the blocking call {text}, before its effect"
            elif op in ("BEFORE_WITH", "BEFORE_ASYNC_WITH", "IMPORT_NAME", "YIELD_VALUE"):
                kind[k] = op
            elif op in ("LOAD_ATTR", "STORE_ATTR") and "NULL|self" not in (i.argrepr or ""):
                a = self.node_at(k, ast.Attribute)
                if a is None:
                    continue
                store = op == "STORE_ATTR"
                ts = [t for t in e.types(a.value, self.fn) if t in e.classes]
                hit = any((a.attr in e.classes[x].setters) if store else (a.attr in e.classes[x].props)
                          for t in ts for x in e.mro(t))
                if hit:
                    kind[k] = f"property {a.attr}"
                    pre[k] = kind[k]
                elif not ts and a.attr in e.prop_names:
                    maybe[k] = f"{a.attr} is a property of some project class and the receiver's class is unknown"
                elif any(d in e.classes[x].dunders for t in ts for x in e.mro(t)
                         for d in (("__setattr__",) if store else ("__getattr__", "__getattribute__"))):
                    maybe[k] = f"the receiver's class defines Python attribute access ({a.attr})"
            elif op in _OP_DUNDERS or op.startswith("POP_JUMP_IF"):
                dunders = _OP_DUNDERS.get(op, _OP_DUNDERS["TO_BOOL"])
                p = i.positions
                nodes = self.fn.spans.get((p.lineno, p.col_offset, p.end_lineno, p.end_col_offset), ()) if p else ()
                for n in nodes:
                    operands = [x for x in ast.iter_child_nodes(n) if isinstance(x, ast.expr)] or [n]
                    hits = {d for x in operands for t in e.types(x, self.fn) if t in e.classes
                            for y in e.mro(t) for d in e.classes[y].dunders & dunders}
                    if hits:
                        maybe[k] = f"{op} may call Python {sorted(hits)[0]} of a project class"
                        break
        self.kind[model], self.maybe[model], self.pre[model] = kind, maybe, pre

    def blocks_inside(self, k: int) -> str:
        """The call at instruction ``k`` reaches a project function that makes a blocking call: the thread
        may park inside it after part of the callee's effect, so CPython can switch threads there (after the
        call's own effects, not only at the callee's RESUME). "" when it does not."""
        if self.ins[k].opname not in self.gil.CALLS:
            return ""
        c = self.node_at(k, ast.Call)
        if c is None:
            return ""
        blocking = getattr(self.e, "blocking_fns", {})
        for t in self.e.resolve_call(c, self.fn).targets:
            if t in blocking:
                return ", ".join(sorted(blocking[t]))
        return ""

    def _counts_at_start(self, a: int, model: str) -> bool:
        """Does the switch point at the window's first instruction itself count (it happens after its
        effect)? A C call switches after it returns; a Python callee only at its RESUME, before its effect,
        unless it makes a blocking call inside. A cffi call is a C call with a park inside: its ``pre``
        records the before-effect park, but the C return still switches after the effect, so it counts
        (setting the ``pre`` must not disqualify the return switch)."""
        if model != "threads" or self.ins[a].opname not in self.gil.CALLS:
            return False
        return a not in self.pre.get(model, {}) or bool(self.blocks_inside(a)) or a in self.cffi_calls

    def find(self, acc: _Acc) -> int | None:
        ks = [k for k in self.pos.get(acc.span, ()) if self.ins[k].opname in acc.ops
              and not (self.ins[k].opname == "LOAD_ATTR" and "NULL|self" in (self.ins[k].argrepr or ""))]
        if not ks:
            return None
        return ks[0] if acc.rw == "read" else ks[-1]

    def _reach_through_back_edge(self, a: int, b: int) -> bool:
        """Is b reachable from a using forward edges plus JUMP_BACKWARD edges (no exception or
        await-loop back edges)? Normal control flow only: on 3.12 a ``with`` block's suppressed-exception
        handler ends in a JUMP_BACKWARD to the code after the block (3.13+ use
        JUMP_BACKWARD_NO_INTERRUPT), and following the exception edge into it reported a "loop back-edge"
        switch point in code with no loop (on 3.12)."""
        seen, todo = {a}, [a]
        while todo:
            k = todo.pop()
            for s in self.nsucc[k]:
                if s <= k and self.ins[k].opname != "JUMP_BACKWARD":
                    continue
                if s == b:                         # also b == a: the same access, one iteration later
                    return True
                if s in seen:
                    continue
                seen.add(s)
                todo.append(s)
        return False

    def window(self, a: int | None, b: int | None, model: str) -> tuple[bool | None, str]:
        if a is None or b is None:
            return None, "an access was not matched to an instruction"
        if model == "threads" and self.runtime == "cpython2-gil" and a == b:
            # a same-line collapse (``self.x += 1`` reads and writes on one line): the line's bytecodes
            # separate the true accesses, and Python 2 switches between any two bytecodes.
            return True, ("Python 2 with the GIL switches threads between any two bytecodes, so a switch can "
                          "land between this line's accesses (the CPython 3.12-3.14 window analysis does not "
                          "apply)")
        if a == b:
            return False, "no switch point between them (the window is one instruction twice)"
        if not (self.reach[a] >> b) & 1:
            # No path within one iteration. A path that leaves a loop, or goes round to the loop's next
            # iteration, runs through the loop's back-edge: JUMP_BACKWARD, where CPython with the GIL can
            # switch threads (dxshim.gil, checked empirically). So under threads such a path has a
            # switch point; a cooperative model does not switch there, so it stays undecided.
            if self._reach_through_back_edge(a, b):
                if model == "threads":
                    return True, f"switch point between them: the loop back-edge (JUMP_BACKWARD) on the only path"
                return None, "the only path runs through a loop back-edge, which is not a switch point here"
            return None, "no path from the first access to the second in one iteration"
        if model == "threads" and self.runtime == "cpython2-gil":
            # Python 2 switches threads between any two bytecodes once its check interval elapses, so
            # every boundary on the path is a switch point and the 3.12-3.14 window analysis does not apply.
            return True, ("Python 2 with the GIL switches threads between any two bytecodes, so a switch can "
                          "land in this window (the CPython 3.12-3.14 window analysis does not apply)")
        self.classify(model)
        kind, maybe, pre = self.kind[model], self.maybe[model], self.pre[model]
        # the join double-read: when the second access is a
        # call that re-dereferences the window's own item through its receiver (``self.__thread.join()``
        # re-reads the checked ``__thread`` before ``join`` is entered), a switch inside it before its effect
        # lies after those loads, so it cannot serve a failure the loads raise. A load of anything else, or
        # of the item as an argument, leaves the failure to the call's effect, which the in-call switch serves
        # (``_call_loads_between``). Then the in-call switch establishes nothing: only a switch on another
        # line (which runs before the loads) still serves, and with none the window is undecided, never
        # without a switch point.
        downgrade = (b in pre and self.ins[b].opname in self.gil.CALLS and
                     self._call_loads_between(a, b))
        if b in pre and not downgrade:
            return True, f"switch point inside the second access, before its effect: {pre[b]} (line {self.line(b)})"
        for table, verdict in ((kind, True), (maybe, None)):
            for s, desc in sorted(table.items()):
                if s == b or s < a:
                    continue
                if s == a and not self._counts_at_start(a, model):
                    continue
                if s != a and not (self.reach[a] >> s) & 1:
                    continue
                if (self.reach[s] >> b) & 1:
                    if downgrade and verdict and s != a and self.line(s) == self.line(b):
                        continue         # on the call's own line, after its loads: establishes nothing
                    if verdict:
                        return True, f"switch point between them: {desc} (line {self.line(s)})"
                    return None, f"maybe a switch point between them: {desc} (line {self.line(s)})"
        if downgrade:
            return None, (f"the only switch point is inside the later call, before its effect ({pre[b]}, line "
                          f"{self.line(b)}), after the call's own loads on that line: it cannot serve a failure "
                          "raised before the call is entered")
        what = {"threads": "no RESUME, back-edge, call or property access",
                "asyncio": "no await, async for/with or yield",
                "gevent": "no call that may block", "eventlet": "no call that may block"}[model]
        return False, f"no switch point between them ({what}); assumes C-level operators (see assumption)"

    def _call_loads_between(self, a: int | None, b: int) -> bool:
        """Does a load of the call at ``b`` lie on the path from ``a`` (None: the function's entry): an
        attribute or subscript read on the call's own line? A method call's own machinery
        (``LOAD_ATTR`` with ``NULL|self``) and a bare global (``f()``: the race is on the call's effect,
        not on loading ``f``) do not count. The load must re-dereference the window's own
        item through the call's receiver (``self.__thread.join()`` re-reads the checked ``__thread``), which
        is when the failure is raised before entry; a load of anything else, or of the item as an argument
        (``free(self.queue)``), leaves the failure to the call's effect, which an in-call switch serves.
        Unmapped instructions and entry-anchored windows keep the plain rule (any load on the line),
        so the receiver condition only ever lifts the downgrade, never adds one."""
        lo = a + 1 if a is not None else 0
        loads = [s for s in range(lo, b)
                 if self.line(s) == self.line(b) and (a is None or (self.reach[a] >> s) & 1)
                 and (self.reach[s] >> b) & 1
                 and (self.ins[s].opname == "BINARY_SUBSCR" or
                      (self.ins[s].opname == "LOAD_ATTR" and "NULL|self" not in (self.ins[s].argrepr or "")))]
        if not loads or a is None:
            return bool(loads)
        c = self.node_at(b, ast.Call)
        na = self.node_at(a, (ast.Attribute, ast.Subscript, ast.Name))
        if c is None or na is None:
            return True
        key = ast.dump(na, include_attributes=False)
        derefs = {ast.dump(n.value, include_attributes=False)
                  for n in ast.walk(c.func) if isinstance(n, (ast.Attribute, ast.Subscript))}
        if isinstance(c.func, (ast.Attribute, ast.Subscript)):
            derefs.add(ast.dump(c.func, include_attributes=False))
        return key in derefs


# ----------------------------------------------------------------------------- the analysis

def _resolve_bundle(index: CodeIndex, bundle) -> tuple[str, ...] | None:
    if bundle is None:
        return None
    if isinstance(bundle, (tuple, list)):
        bundle = "+".join(bundle)
    b = next((b for b in index.bundles if "+".join(b) == bundle or bundle in b), None)
    if b is None:
        raise Refusal(f"no module or bundle named {bundle!r} in this clone")
    return b


def interpreter() -> str:
    return f"{sys.implementation.name} {sys.version.split()[0]}"


def version_note() -> str:
    """The interpreter version is an assumption of every switch-point verdict: the
    switch points are read from this interpreter's bytecode, and they move between versions. Quoted by the
    census boundary (``switch_note``) and at the end of ``switch_analysis``, which verdicts quote."""
    return (f"GIL verdicts are for the interpreter whose bytecode was read ({interpreter()}) and may differ on other "
            f"Python versions, whose switch points differ (iterating a WeakSet snapshots it in one C call on 3.14 "
            f"but is a Python loop with back-edges on 3.9)")


def script_files(index) -> set[str]:
    """Files outside the package, decided by structure: a module that is a lone file (no ``__init__.py`` in its
    directory, so not part of a package), that no module of the clone imports, in a directory where no module
    is imported either (``example.py``, ``benchmarks/load_example.py``). Empty when the clone holds no package
    directory at all (a single-file project is its own library). Test directories are not indexed."""
    modules = getattr(index, "modules", None) or {}
    imports = getattr(index, "imports", None) or {}
    if not any(not str(m.path).endswith(".py") for m in modules.values()):
        return set()
    imported = {x for vs in imports.values() for x in vs}
    lone = {n: m for n, m in modules.items() if str(m.path).endswith(".py")}
    used_dirs = {str(Path(m.path).parent) for n, m in lone.items() if n in imported}
    out: set[str] = set()
    for n, m in lone.items():
        if n not in imported and str(Path(m.path).parent) not in used_dirs:
            out |= set(m.files)
    return out



def _raw_order(x) -> tuple:
    """A total order on raw accesses ``(ctx, _Acc, function, lockset, parents, owner keys, node)`` that never
    follows the hash seed (so output is deterministic): the same access reached through several owner nodes, or two writes of one
    pair, are ordered by these fields, not by the worklist's order."""
    return (x[0].id, x[2], x[1].line, x[1].rw, len(x[3]), sorted(x[3]), str(x[6]), sorted(x[5]))

def _detect_runtime(index: CodeIndex) -> tuple[str, str]:
    """``(runtime, why)`` for the switch analysis: the census's ``python_target`` decides — ``2.x``
    (including ``2.x and 3.x``, whose Python 2 deployment has the superset of the switch points) means
    ``cpython2-gil``; anything else, or an unreadable target, means ``cpython-gil``."""
    try:
        from ..survey.census import python_target
        target, _ev = python_target(index)
    except Exception:  # noqa: BLE001 - an index without the census's fields: assume CPython 3
        return "cpython-gil", "python_target unreadable"
    short = target.split(";")[0]
    if target.startswith("2.x"):
        return "cpython2-gil", f"census python_target: {short}"
    return "cpython-gil", f"census python_target: {short}"


class _Analysis:
    def __init__(self, index: CodeIndex, runtime: str | None = None):
        self.t0 = time.perf_counter()
        self.index = index
        self.runtime, self.runtime_why = (runtime, "explicit") if runtime else _detect_runtime(index)
        self.script_files = script_files(index)
        self.e = _Engine(index)
        self.e.infer()
        for _ in range(3):                         # aliases sharpen types (one queue's elements), and back
            if not self.e.compute_aliases():
                break
            self.e.infer()
        self.e.compute_elements()                 # parameters bound to one container's elements
        self.gil = _gil()
        self._contextmanager_locks()
        for fn in list(self.e.fns.values()):
            _Walk(self.e, fn).run()
        self._fork_edges()
        self._iter_edges()
        self._confined_iters()                    # confined iterators: after the iteration edges it marks
        self._unpublished_calls()                 # objects filled before they are published
        self._collection_dispatch()
        self._name_dispatch()
        self._queue_dispatch()
        self._slots()
        self._may_block()
        self._blocking_closure()
        self._compile()
        self.e.compute_obj_sources()

    # -- at-fork callbacks and queue hand-offs ----------------------------------------------------------
    def _fork_edges(self) -> None:
        """``os.register_at_fork(before=f, after_in_parent=g, after_in_child=h)`` callbacks run inside
        ``os.fork()``, on the thread that forks: each ``os.fork()`` call site is a call edge to every registered
        callback (``fn.calls``, status "proj", no span: not counted among the calls), so they run in the contexts
        that reach a fork site, under the locks held there. No fork site in the project: they stay unreached."""
        e = self.e
        cbs = {q for fn in e.fns.values() for q in fn.at_fork if q in e.fns}
        roles: dict[str, set] = {}
        for fn in e.fns.values():
            for q, rs in fn.at_fork_roles.items():
                roles.setdefault(q, set()).update(rs)
        for f in e.files.values():               # registered in module-level code (a library's lock machinery)
            for c in f.calls:
                r = e.expr_ref(c.func, None, f)
                if not (r and r[0] in ("ext", "builtin") and r[1] == "os.register_at_fork"):
                    continue
                for k in c.keywords:
                    if k.arg in ("before", "after_in_parent", "after_in_child"):
                        t = e.expr_ref(k.value, None, f)
                        if t and t[0] == "func" and t[1] in e.fns:
                            cbs.add(t[1])
                            roles.setdefault(t[1], set()).add(k.arg)
        cbs = sorted(cbs)
        self.at_fork_callbacks = cbs
        self.at_fork_child: list[str] = []
        if PROCESS_SHARING:
            # ``Process.start()`` that may fork is a fork site too; an ``after_in_child`` callback runs in the
            # child (an entry of each fork child's process context), not on the forking thread
            from .process_sharing import process_fork_sites
            sites = [(fn, line, held, "os.fork()") for fn in e.fns.values() for line, held in fn.fork_sites]
            sites += [(fn, line, held, "Process.start() (may fork)") for fn, line, held in process_fork_sites(self)]
            self.at_fork_child = [q for q in cbs if roles.get(q, set()) == {"after_in_child"}]
            cbs = [q for q in cbs if q not in self.at_fork_child]
            if not cbs:
                return
            for fn, line, held, how in sites:
                fn.calls.append((list(cbs), line, held, "proj", f"{how} runs the os.register_at_fork callbacks",
                                 None))
            return
        if not cbs:
            return
        for fn in e.fns.values():
            for line, held in fn.fork_sites:
                fn.calls.append((list(cbs), line, held, "proj", "os.fork() runs the os.register_at_fork callbacks",
                                 None))

    def _iter_edges(self) -> None:
        """The iterator protocol is a call: ``for x in E`` (a comprehension
        too) calls ``E.__iter__()`` once and then ``__next__`` of what it returns, each step; ``next(E)`` calls
        ``E.__next__()`` and ``iter(E)`` ``E.__iter__()`` (``async for``: ``__aiter__`` / ``__anext__``). For E of a
        project class: a call edge (``fn.calls``, status "proj") to that class's (virtual) ``__iter__``, and to the
        ``__next__`` of the classes it returns (``return self``: E's classes; a generator ``__iter__`` runs its own
        body, no ``__next__``), under the locks held on that line. ``for message in self.consumer`` in a consumer
        thread's ``run`` reaches ``_RedisConsumer.__next__``. A library iterable adds nothing."""
        e = self.e
        self.iter_edges: list[dict] = []
        for fn in list(e.fns.values()):
            for n in _own_nodes(fn.node):
                it, mi, mn, call = None, "", "", None
                if isinstance(n, (ast.For, ast.AsyncFor)):
                    it, line = n.iter, n.lineno
                    mi, mn = ("__aiter__", "__anext__") if isinstance(n, ast.AsyncFor) else ("__iter__", "__next__")
                elif isinstance(n, ast.comprehension):
                    it, line = n.iter, n.iter.lineno
                    mi, mn = ("__aiter__", "__anext__") if n.is_async else ("__iter__", "__next__")
                elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("next", "iter") \
                        and n.args and not isinstance(n.args[0], ast.Starred) and e.binder(fn, n.func.id) is None \
                        and e.ref(n.func.id, fn) == ("builtin", n.func.id):
                    it, line, call = n.args[0], n.lineno, n
                    mi, mn = ("", "__next__") if n.func.id == "next" else ("__iter__", "")
                if it is None:
                    continue
                proj = sorted(t for t in e.types(it, fn) if t in e.classes)
                if not proj:
                    continue
                targets: set[str] = set()
                nxt: set[str] = set(proj) if not mi else set()
                for t in proj:
                    for g in (e.virtual(t, mi) if mi else ()):
                        if e.fns[g].kind != "method":
                            continue
                        targets.add(g)
                        gf = e.fns[g]
                        if gf.is_gen:
                            continue              # a generator: its body is the iteration
                        for r in gf.returns:
                            if isinstance(r, ast.Name) and r.id == gf.self_name:
                                nxt.add(t)        # ``return self``: the iterated object
                            else:
                                nxt |= {x for x in e.types(r, gf) if x in e.classes}
                if mn:
                    targets |= {g for t in sorted(nxt) for g in e.virtual(t, mn) if e.fns[g].kind == "method"}
                if not targets:
                    continue
                targets_l = sorted(targets)
                held = fn.line_locks.get(line, frozenset())
                text = f"iteration of {_text(it)}"
                if call is not None:
                    span = _span(call)
                    for i, entry in enumerate(fn.calls):
                        if entry[5] == span and not entry[0]:
                            fn.calls[i] = (targets_l, entry[1], entry[2], "proj", entry[4], span)
                            break
                    else:
                        continue
                else:
                    fn.calls.append((targets_l, line, held, "proj", text, None))
                self.iter_edges.append({"function": fn.q, "line": line, "iterable": _text(it), "targets": targets_l})

    # -- an iterator over an object confined to one thread ----------------------------------------
    def _confined_iters(self) -> None:
        """``self._K = iter(E)`` in a method, E fresh (``_fresh``), every class E may build letting no object
        out (``_no_leak``), ``_K`` private (not a dunder), and every load of an attribute named ``_K`` in the project
        only tested or advanced (``_tested``, ``_advances``): the ``iter(E)`` edge's receiver is marked
        ``("conf", owner, holder key)`` in ``call_recv``. ``owner_closure`` turns the mark into the owner
        ``conf:<classes>@<file>:<line>`` in a thread context that runs once and alone reaches the holder's
        accesses; ``_pair_kind`` pairs that owner with nothing in another context."""
        e = self.e
        fn_of = {id(n): fn for fn in e.fns.values() for n in _own_nodes(fn.node)}
        loads: dict[str, list] = {}
        for f in e.files.values():
            parent = _parents(f.tree)
            for n in ast.walk(f.tree):
                if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load):
                    loads.setdefault(n.attr, []).append((n, parent, fn_of.get(id(n)), f))
        held_ok: dict[str, bool] = {}
        for fn in e.fns.values():
            s = fn.self_name
            if s is None or fn.cls_receiver:
                continue
            for n in _own_nodes(fn.node):
                if not (isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.value, ast.Call)):
                    continue
                t, v = n.targets[0], n.value
                if not (isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == s
                        and t.attr.startswith("_") and not (t.attr.startswith("__") and t.attr.endswith("__"))):
                    continue
                if not (isinstance(v.func, ast.Name) and v.func.id == "iter" and len(v.args) == 1 and not v.keywords
                        and not isinstance(v.args[0], ast.Starred) and e.binder(fn, "iter") is None
                        and e.ref("iter", fn) == ("builtin", "iter")):
                    continue
                span = _span(v)
                if not any(c[5] == span and c[3] == "proj" and c[0] for c in fn.calls):
                    continue                      # no iteration edge into project code
                cs = self._fresh(v.args[0], fn)
                if not cs or not all(self._no_leak(c) for c in cs):
                    continue
                keys = e.container_keys(t, fn)
                if len(keys) != 1:
                    continue
                if t.attr not in held_ok:
                    held_ok[t.attr] = all(_tested(x, p) or self._advanced(x, p, g, f) for x, p, g, f in loads.get(t.attr, []))
                if held_ok[t.attr]:
                    fn.call_recv[span] = ("conf", f"conf:{','.join(sorted(cs))}@{fn.f.rel}:{v.lineno}", keys[0])

    def _fresh(self, x, fn: _Fn) -> set | None:
        """The project classes a fresh object ``x`` may be: a construction ``C(...)``, or a call of one project
        function (not a generator or coroutine) whose every ``return`` is a construction. Else None."""
        e = self.e

        def built(c, g) -> set | None:
            if not isinstance(c, ast.Call):
                return None
            r = e.resolve_call(c, g)
            cs = ({r.ctor} if r.ctor else set()) | set(r.ctors)
            return cs if cs and all(k in e.classes for k in cs) else None
        if not isinstance(x, ast.Call):
            return None
        cs = built(x, fn)
        if cs:
            return cs
        r = e.resolve_call(x, fn)
        if r.status != "proj" or len(r.targets) != 1 or r.targets[0] not in e.fns:
            return None
        g = e.fns[r.targets[0]]
        if g.is_gen or g.is_async or not g.returns:
            return None
        out: set = set()
        for v in g.returns:
            b = built(v, g)
            if not b:
                return None
            out |= b
        return out

    def _no_leak(self, c: str) -> bool:
        """No method of ``c`` (its project MRO) lets its object out: the receiver appears only as ``self.x``, a
        method only called (``self.m(...)``), and no nested ``def``, ``lambda`` or class mentions it. ``c`` has no
        library base."""
        e = self.e
        cache = self.__dict__.setdefault("_no_leak_cache", {})
        if c not in cache:
            cache[c] = self._no_leak_of(c)
        return cache[c]

    def _no_leak_of(self, c: str) -> bool:
        e = self.e
        if c not in e.classes or e.has_ext_base(c):
            return False
        for x in e.mro(c):
            if x not in e.classes:
                continue
            cl = e.classes[x]
            for q in sorted({*cl.methods.values(), *cl.props.values(), *cl.setters.values()}):
                fn = e.fns.get(q)
                if fn is None:
                    return False
                s = fn.self_name
                if s is None or fn.cls_receiver:
                    continue
                parent = _parents(fn.node)
                for n in ast.walk(fn.node):
                    if n is not fn.node and isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda,
                                                           ast.ClassDef)) \
                            and any(isinstance(m, ast.Name) and m.id == s for m in ast.walk(n)):
                        return False
                    if not (isinstance(n, ast.Name) and n.id == s):
                        continue
                    p = parent.get(id(n))
                    if not (isinstance(p, ast.Attribute) and p.value is n):
                        return False              # ``return self``, ``f(self)``, ``x.y = self``
                    up = parent.get(id(p))
                    if e.is_method(c, p.attr) and not (isinstance(up, ast.Call) and up.func is p):
                        return False              # ``self.cb = self.m``: a bound method holds the object
        return True

    def _advanced(self, n, parent: dict, fn: _Fn | None, f) -> bool:
        """``n`` is the only argument of a call that advances it: the builtin ``next``, or a name whose every binding
        in its module is the builtin ``next`` or a function that only advances its argument (``_advancer_def``)."""
        e = self.e
        c = parent.get(id(n))
        if not (isinstance(c, ast.Call) and len(c.args) == 1 and c.args[0] is n and not c.keywords
                and isinstance(c.func, ast.Name)):
            return False
        name = c.func.id
        g = fn
        while g is not None:
            if name in g.locals or name in g.imports:
                return False                      # a local or a function-level import: not the module's binding
            g = e.fns.get(g.outer) if g.outer else None
        binds, stack = [], list(f.tree.body)
        while stack:
            s = stack.pop()
            if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if s.name == name:
                    binds.append(s)
                continue
            if isinstance(s, (ast.Import, ast.ImportFrom)) and any((a.asname or a.name.split(".")[0]) == name
                                                                   for a in s.names):
                return False
            if isinstance(s, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
                ts = s.targets if isinstance(s, ast.Assign) else [s.target]
                if any(isinstance(m, ast.Name) and m.id == name for t in ts for m in ast.walk(t)):
                    binds.append(s)
                continue
            for _, b in _child_blocks(s):
                stack += b
        if not binds:
            return name == "next" and e.ref(name, fn, f) == ("builtin", "next")
        return all((isinstance(b, ast.Assign) and len(b.targets) == 1 and isinstance(b.targets[0], ast.Name)
                    and isinstance(b.value, ast.Name) and b.value.id == "next") or
                   (isinstance(b, ast.FunctionDef) and _advancer_def(b)) for b in binds)

    # -- an object filled before it is published --------------------------------------------------
    def _unpublished_calls(self) -> None:
        """``v = E`` (E fresh, ``_fresh``; its classes ``_no_leak``), ``v`` a local bound once, not a
        parameter, global or loop variable, mentioned by no nested ``def``/``lambda``/class: each ``v.m(...)`` whose
        arguments do not mention ``v``, whose statement follows the binding's and precedes every other use of ``v``
        (no loop around either pair), is marked ``("fresh", owner)`` in ``call_recv``: nothing but this function
        can reach the object yet."""
        e = self.e
        for fn in e.fns.values():
            body = fn.node.body
            if not isinstance(body, list) or not fn.assigns:
                continue
            parent = None
            for v, vals in fn.assigns.items():
                if len(vals) != 1 or v in fn.params or v in fn.other_binds or v in fn.for_iters or v in fn.globals \
                        or e.binder(fn, v) is not fn:
                    continue
                cs = self._fresh(vals[0], fn)
                if not cs or not all(self._no_leak(c) for c in cs):
                    continue
                if parent is None:
                    parent = _parents(fn.node)
                nested = [n for n in ast.walk(fn.node) if n is not fn.node and isinstance(
                    n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef))]
                if any(isinstance(m, ast.Name) and m.id == v for n in nested for m in ast.walk(n)):
                    continue
                binds = [n for n in _own_nodes(fn.node) if isinstance(n, ast.Assign) and n.value is vals[0]]
                if len(binds) != 1 or len(binds[0].targets) != 1 or not isinstance(binds[0].targets[0], ast.Name):
                    continue
                pb = _stmt_path(body, _span(binds[0]))
                calls, uses = [], []
                for n in _own_nodes(fn.node):
                    if not (isinstance(n, ast.Name) and n.id == v and isinstance(n.ctx, ast.Load)):
                        continue
                    at = parent.get(id(n))
                    up = parent.get(id(at))
                    if isinstance(at, ast.Attribute) and at.value is n and isinstance(at.ctx, ast.Store):
                        continue                  # ``v.x = ...``: a store into the object, not an escape
                    if isinstance(at, ast.Attribute) and at.value is n and isinstance(up, ast.Call) and up.func is at \
                            and not any(isinstance(m, ast.Name) and m.id == v
                                        for x in up.args + [k.value for k in up.keywords] for m in ast.walk(x)):
                        calls.append(up)
                    else:
                        uses.append(n)
                if pb is None or not calls:
                    continue
                pus = [_stmt_path(body, _span(u)) for u in uses]
                if any(p is None for p in pus):
                    continue
                site = f"fresh:{','.join(sorted(cs))}@{fn.f.rel}:{binds[0].lineno}"
                for c in calls:
                    pc = _stmt_path(body, _span(c))
                    if pc is None or _precedes(pb, pc) != (True, []):
                        continue
                    if all(_precedes(pc, pu) == (True, []) for pu in pus):
                        fn.call_recv[_span(c)] = ("fresh", site)

    def _name_dispatch(self) -> None:
        """A *computed-name dispatch*: ``getattr(obj, NAME)(...)`` (or a local
        bound only to such a ``getattr`` and then called), NAME built from string literals and the function's own
        parameters (``"before_" + signal``, an f-string). Each name it can spell is a method name, called as a
        protocol: from the topmost class in each of ``obj``'s classes' MRO that defines the name, to every override
        below it (``self.middleware`` holds objects of any ``Middleware`` subclass the user registers, so
        ``emit_before("process_message", ...)`` reaches every ``before_process_message``). With no project class for
        ``obj``: by name, only when every project method of that name lies under one root class (the spawner rule's
        fallback; confidence "structure+name"). A literal NAME is a call edge where the ``getattr`` call is. A NAME
        that uses parameters is spelled per resolved project call site of the dispatching function (the site's
        arguments, or a default it omits; a forwarded parameter takes the literals of every site above): the edge
        is the SITE's (``fn.calls`` of the caller, status "proj", under the locks held at the site and at the
        dispatch line), so only the hooks that site names run in the contexts that reach it. Any part not literal
        resolves nothing; the dispatch call itself stays unresolved."""
        e = self.e
        self.name_dispatch: list[dict] = []

        def getattr_call(x, fn):
            return isinstance(x, ast.Call) and isinstance(x.func, ast.Name) and x.func.id == "getattr" \
                and e.binder(fn, "getattr") is None and e.ref("getattr", fn) == ("builtin", "getattr") \
                and len(x.args) in (2, 3) and not x.keywords and not any(isinstance(a, ast.Starred) for a in x.args)

        dyn = []
        for fn in e.fns.values():
            for c in fn.call_nodes:
                f = c.func
                if getattr_call(f, fn):
                    dyn.append((fn, c, f))
                elif isinstance(f, ast.Name) and f.id in fn.assigns and f.id not in fn.params \
                        and f.id not in fn.other_binds and f.id not in fn.for_iters:
                    srcs = fn.assigns[f.id]
                    if len(srcs) == 1 and getattr_call(srcs[0], fn):
                        dyn.append((fn, c, srcs[0]))
        if not dyn:
            return
        sites: dict[str, list] = {}
        for fn in e.fns.values():
            for c in fn.call_nodes:
                res = e.resolve_call(c, fn)
                for g in res.targets:
                    sites.setdefault(g, []).append((fn, c, res.bound))
        memo: dict[tuple, frozenset | None] = {}

        def site_arg(g: str, p: str, s_, c, bound):
            """(expression, function it is read in) a site passes for parameter ``p`` of ``g`` (its default)."""
            a = _param_arg(e, c, g, p, bound, s_)
            if a is not None:
                return a, s_
            if any(isinstance(x, ast.Starred) for x in c.args) or any(k.arg is None for k in c.keywords):
                return None, None
            a_ = e.fns[g].node.args
            pos = [x.arg for x in a_.posonlyargs + a_.args]
            if p in pos:
                k = pos.index(p) - (len(pos) - len(a_.defaults))
                return (a_.defaults[k], e.fns[g]) if k >= 0 else (None, None)
            for x, d in zip(a_.kwonlyargs, a_.kw_defaults):
                if x.arg == p:
                    return d, e.fns[g]
            return None, None

        def literals(g: str, p: str, depth: int):
            """Every literal parameter ``p`` of ``g`` takes over its resolved sites (None: some site is not literal)."""
            key = (g, p)
            if key in memo:
                return memo[key]
            memo[key] = None                       # a cycle resolves nothing
            ss = sites.get(g, [])
            if not ss or depth > 4:
                return None
            out: set[str] = set()
            for s_, c, bound in ss:
                a, af = site_arg(g, p, s_, c, bound)
                v = values(a, af, depth + 1, None, c if af is s_ else None) if a is not None else None
                if v is None:
                    return None
                out |= v
            memo[key] = frozenset(out)
            return memo[key]

        def guard(name: str, at, fn):
            """The string literals ``name`` may hold at call ``at``: the call sits in the body of an ``if name
            in ("a", "b")`` / ``if name == "a"`` of ``fn`` that nothing in between re-binds (None: no such guard)."""
            for n in ast.walk(fn.node):
                if not isinstance(n, ast.If):
                    continue
                t = n.test
                if not (isinstance(t, ast.Compare) and len(t.ops) == 1 and isinstance(t.left, ast.Name)
                        and t.left.id == name and isinstance(t.ops[0], (ast.In, ast.Eq))):
                    continue
                cmp = t.comparators[0]
                elts = cmp.elts if isinstance(t.ops[0], ast.In) and isinstance(cmp, (ast.List, ast.Tuple, ast.Set)) \
                    else [cmp] if isinstance(t.ops[0], ast.Eq) else []
                if not elts or not all(isinstance(x, ast.Constant) and isinstance(x.value, str) for x in elts):
                    continue
                inside = any(at is x for st in n.body for x in ast.walk(st))
                rebound = any(isinstance(x, (ast.Name,)) and x.id == name and isinstance(x.ctx, ast.Store)
                              for st in n.body for x in ast.walk(st))
                if inside and not rebound:
                    return {x.value for x in elts}
            return None

        def values(x, fn, depth: int, env, at=None):
            if isinstance(x, ast.Constant) and isinstance(x.value, str):
                return {x.value}
            if isinstance(x, ast.Name) and at is not None:
                g_ = guard(x.id, at, fn)
                if g_ is not None:
                    return g_
            if isinstance(x, ast.BinOp) and isinstance(x.op, ast.Add):
                l, r = values(x.left, fn, depth, env), values(x.right, fn, depth, env)
                return None if l is None or r is None else {a + b for a in l for b in r}
            if isinstance(x, ast.BinOp) and isinstance(x.op, ast.Mod) and isinstance(x.left, ast.Constant) \
                    and isinstance(x.left.value, str):
                # ``"on_%s" % frame_type``: only ``%s`` conversions, of literal-valued parts
                parts = x.right.elts if isinstance(x.right, ast.Tuple) else [x.right]
                if x.left.value.replace("%%", "").count("%") != len(parts) or \
                        x.left.value.replace("%%", "").count("%s") != len(parts):
                    return None
                vs = [values(pt, fn, depth, env) for pt in parts]
                if any(v is None for v in vs):
                    return None
                acc: set = set()
                for combo in itertools.product(*[sorted(v) for v in vs]):
                    acc.add(x.left.value % combo)
                return acc
            if isinstance(x, ast.JoinedStr):
                acc = {""}
                for v in x.values:
                    if isinstance(v, ast.Constant) and isinstance(v.value, str):
                        part = {v.value}
                    elif isinstance(v, ast.FormattedValue) and v.conversion == -1 and v.format_spec is None:
                        part = values(v.value, fn, depth, env)
                    else:
                        return None
                    if part is None:
                        return None
                    acc = {a + b for a in acc for b in part}
                return acc
            if isinstance(x, ast.Name) and x.id in fn.params and x.id != fn.self_name and x.id not in fn.assigns \
                    and x.id not in fn.other_binds and x.id not in fn.for_iters:
                if env is not None:
                    a, af, at_ = env(x.id)
                    return values(a, af, depth + 1, None, at_) if a is not None else None
                return literals(fn.q, x.id, depth)
            return None

        def uses_params(x, fn) -> bool:
            return any(isinstance(n, ast.Name) and n.id in fn.params and n.id != fn.self_name for n in ast.walk(x))

        def targets_of(names, recv, fn):
            proj = sorted(t for t in e.types(recv, fn) if t in e.classes)
            if not proj and isinstance(recv, ast.Name) and (fn.q, recv.id) in getattr(self, "_coll_classes", {}):
                proj = sorted(self._coll_classes[(fn.q, recv.id)][0])        # a collection's elements
            out, conf = set(), "structure"
            for nm in sorted(names):
                tops = set()
                for t in proj:
                    top = [x for x in e.mro(t) if nm in e.classes[x].methods]
                    if top:
                        tops.add(top[-1])
                if not proj:
                    rs = roots_by_name.get(nm, set())
                    if len(rs) == 1:
                        tops, conf = rs, "structure+name"
                out |= {g for r in tops for g in e.virtual(r, nm) if e.fns[g].kind == "method"}
            return sorted(out), conf

        roots_by_name: dict[str, set] = {}
        for q, f_ in e.fns.items():
            if f_.cls and f_.kind == "method":
                top = [x for x in e.mro(f_.cls) if f_.node.name in e.classes[x].methods]
                roots_by_name.setdefault(f_.node.name, set()).add(top[-1])
        for fn, c, ga in dyn:
            if not uses_params(ga.args[1], fn):
                names = values(ga.args[1], fn, 0, None)
                tl, conf = targets_of(names or (), ga.args[0], fn)
                if not tl:
                    continue
                span = _span(c)
                for i, entry in enumerate(fn.calls):
                    if entry[5] == span and not entry[0]:
                        fn.calls[i] = (tl, entry[1], entry[2], "proj", entry[4], span)
                        break
                else:
                    continue
                self.name_dispatch.append({"function": fn.q, "line": c.lineno, "names": sorted(names), "targets": tl,
                                           "confidence": conf, "site": None})
                continue
            inner = fn.line_locks.get(c.lineno, frozenset())
            for s_, sc, bound in sites.get(fn.q, []):
                names = values(ga.args[1], fn, 0,
                               lambda p, s_=s_, sc=sc, bound=bound: (lambda r: r + (sc if r[1] is s_ else None,))(
                                   site_arg(fn.q, p, s_, sc, bound)))
                if not names:
                    continue
                tl, conf = targets_of(names, ga.args[0], fn)
                if not tl:
                    continue
                held = s_.line_locks.get(sc.lineno, frozenset()) | inner
                s_.calls.append((tl, sc.lineno, held, "proj", f"{_text(sc.func)}(...) dispatches {fn.q} by name "
                                 f"({', '.join(sorted(names))})", None))
                self.name_dispatch.append({"function": fn.q, "line": c.lineno, "names": sorted(names),
                                           "targets": tl, "confidence": conf, "site": [s_.q, sc.lineno]})

    def _collection_dispatch(self) -> None:
        """By structure. An *observer dispatch*: a method called on a
        local bound only by ``for`` loops over a container attribute or global (``for listener in
        self.listeners.values()``, ``for _, listener in sorted(self.listeners.items())`` also through a local bound
        to such a copy, ``for h in self.handlers`` when every element store into it is a sequence store), where the
        type rules resolve no callee (``listener.on_send(frame)``). The objects put into that container are followed
        back through forwarders to the sites that pass a project object, as queue drains do
        (``_handed_classes``: ``transport.set_listener("protocol-listener", self)``); the call is then a call edge
        (status "proj") to that method of those classes and their subclasses, so it runs in the contexts that reach
        the dispatching code (``collection_dispatch``). A computed name on such a local (``getattr(listener, "on_%s"
        % frame_type)``) is a computed-name dispatch, with these classes as the receiver's (``_coll_classes``). Not a hand-
        off: nothing is queued; the listeners run on the thread that iterates them."""
        e = self.e
        self.collection_dispatch: list[dict] = []
        self._coll_classes: dict[tuple, tuple] = {}
        hows: dict[str, set] = {}
        for fn in e.fns.values():
            for cont, _, how in fn.elem_stores:
                for k in e.container_keys(cont, fn):
                    hows.setdefault(k, set()).add(how)

        def iter_keys(it, fn, pair: bool, d: int = 0) -> frozenset:
            if d > 3:
                return frozenset()
            if isinstance(it, ast.Call) and isinstance(it.func, ast.Name) and len(it.args) == 1 and not it.keywords \
                    and it.func.id in ("sorted", "list", "tuple", "reversed") and e.binder(fn, it.func.id) is None:
                return iter_keys(it.args[0], fn, pair, d + 1)
            if isinstance(it, ast.Call) and isinstance(it.func, ast.Attribute) and not it.args and not it.keywords:
                if it.func.attr == ("items" if pair else "values"):
                    return frozenset(e.container_keys(it.func.value, fn))
                if it.func.attr == "copy":
                    return iter_keys(it.func.value, fn, pair, d + 1)
                return frozenset()
            if isinstance(it, ast.Name) and e.binder(fn, it.id) is fn and it.id not in fn.params \
                    and it.id not in fn.other_binds and it.id not in fn.for_iters and fn.assigns.get(it.id):
                ks = [iter_keys(v, fn, pair, d + 1) for v in fn.assigns[it.id]]
                return frozenset().union(*ks) if all(ks) else frozenset()
            if not pair and isinstance(it, (ast.Attribute, ast.Name)):
                ks = frozenset(e.container_keys(it, fn))
                if ks and all(hows.get(k) == {"seq"} for k in ks):
                    return ks
            return frozenset()
        for fn in e.fns.values():
            loopvars: dict[str, frozenset] = {}
            for name, its in list(fn.for_iters.items()) + list(fn.for_pairs.items()):
                pair = name not in fn.for_iters
                if name in fn.params or name in fn.assigns or name == fn.self_name or e.binder(fn, name) is not fn:
                    continue
                if name in fn.for_iters and name in fn.for_pairs:
                    continue
                ks = [iter_keys(it, fn, pair) for it in its]
                if ks and all(ks):
                    loopvars[name] = frozenset().union(*ks)
            for name, keys in sorted(loopvars.items()):
                classes, where, conf = self._handed_classes(keys)
                if conf != "structure":
                    classes = set()               # a by-name forwarder fallback decides nothing here (names never decide)
                self._coll_classes[(fn.q, name)] = (classes, keys, conf)
                for c in fn.call_nodes:
                    F = c.func
                    if not (isinstance(F, ast.Attribute) and isinstance(F.value, ast.Name) and F.value.id == name):
                        continue
                    res = e.resolve_call(c, fn)
                    if res.targets:                # typed by the container's element classes: the call graph's
                        targets = [t for t in res.targets if t in e.fns and e.fns[t].kind == "method"]
                        if targets:
                            self.collection_dispatch.append({"function": fn.q, "line": c.lineno,
                                                             "slots": sorted(keys), "method": F.attr,
                                                             "targets": sorted(targets), "classes": [], "sites": [],
                                                             "confidence": "type"})
                        continue
                    targets = sorted({t for cl in classes for t in e.virtual(cl, F.attr)
                                      if e.fns[t].kind == "method"})
                    if not targets:
                        continue
                    span = _span(c)
                    for i, entry in enumerate(fn.calls):
                        if entry[5] == span and not entry[0]:
                            fn.calls[i] = (targets, entry[1], entry[2], "proj", entry[4], span)
                    self.collection_dispatch.append({"function": fn.q, "line": c.lineno, "slots": sorted(keys),
                                                     "method": F.attr, "targets": targets,
                                                     "classes": sorted(classes), "sites": where,
                                                     "confidence": conf})

    def _handed_classes(self, keys: frozenset) -> tuple[set, list, str]:
        """(Shared by queue drains and collection dispatch) The project classes of the objects put into the containers
        ``keys`` (any element store), followed back through *forwarders* (a function storing its own parameter there,
        or passing it to a forwarder) to the call sites that pass a value of a project class; a site whose receiver has
        no class reaches a forwarder by method name only when every project method of that name is a forwarder
        (confidence "structure+name"). Returns (classes, [(function, line)] of those sites, confidence)."""
        e = self.e
        if "_handed_tables" not in self.__dict__:
            # resolved call sites per callee, and unresolved method calls per method name
            sites: dict[str, list] = {}
            by_name: dict[str, list] = {}
            for fn in e.fns.values():
                for c in fn.call_nodes:
                    res = e.resolve_call(c, fn)
                    for g in res.targets:
                        sites.setdefault(g, []).append((fn, c, res.bound))
                    if not res.targets and res.status == "unresolved" and isinstance(c.func, ast.Attribute):
                        by_name.setdefault(c.func.attr, []).append((fn, c))
            names: dict[str, list[str]] = {}
            for q, fn in e.fns.items():
                if fn.cls:
                    names.setdefault(fn.node.name, []).append(q)
            self._handed_tables = (sites, by_name, names, {})
        sites, by_name, names, memo = self._handed_tables

        def plain_param(x, fn) -> bool:
            return isinstance(x, ast.Name) and x.id in fn.params and x.id != fn.self_name \
                and x.id not in fn.assigns and x.id not in fn.other_binds

        if keys in memo:
            return memo[keys]
        fw: dict[str, set] = {}                # forwarder -> its parameters that reach the container
        terminal: list[tuple] = []             # (value, function, line)
        for fn in e.fns.values():
            for cont, val, _ in fn.elem_stores:
                if not keys & set(e.container_keys(cont, fn)):
                    continue
                if plain_param(val, fn):
                    fw.setdefault(fn.q, set()).add(val.id)
                else:
                    terminal.append((val, fn, getattr(val, "lineno", fn.node.lineno)))
        conf = "structure"
        done: set[tuple] = set()
        changed = True
        while changed:
            changed = False
            for g, ps in list(fw.items()):
                for p in sorted(ps):
                    if (g, p) in done:
                        continue
                    done.add((g, p))
                    gname = e.fns[g].node.name
                    cands = [(s, c, b, False) for s, c, b in sites.get(g, ())]
                    same = names.get(gname, [])
                    if e.fns[g].cls and same and all(x in fw for x in same):
                        cands += [(s, c, True, True) for s, c in by_name.get(gname, ())]
                    for s, c, bound, by_nm in cands:
                        a = _param_arg(e, c, g, p, bound, s)
                        if a is None:
                            continue
                        if by_nm:
                            conf = "structure+name"
                        if plain_param(a, s):
                            if a.id not in fw.get(s.q, set()):
                                fw.setdefault(s.q, set()).add(a.id)
                                changed = True
                        else:
                            terminal.append((a, s, c.lineno))
        classes, where = set(), []
        for val, fn, line in terminal:
            cs = {t for t in e.types(val, fn) if t in e.classes}
            if cs:
                classes |= cs
                where.append((fn.q, line))
        memo[keys] = (classes, sorted(set(where)), conf)
        return memo[keys]

    def _queue_dispatch(self) -> None:
        """By structure. A *queue drain*: a local bound only to elements popped from a container
        (``task = self.queue.popleft()``, ``.pop()`` / ``.get()`` / ``.get_nowait()``, ``heapq.heappop(self.h)``)
        inside a ``while`` loop, whose method is then called (``task.service()``) where the type rules resolve no
        callee. The objects put into that container (``self.queue.append(task)``, any element store) are followed
        back through *forwarders* (a function storing its own parameter, or passing it to a forwarder) to the call
        sites that pass a value of a project class (``self.server.add_task(self)``: an ``HTTPChannel``). A call
        site whose receiver has no known class reaches a forwarder by method name only when every project method of
        that name is a forwarder of the container (the spawner rule's fallback; confidence "structure+name"). The
        drained call is then a call edge (status "proj") to that method of those classes, so it runs in whatever
        context runs the drain: a worker thread's loop runs the handed object's methods (``queue_dispatch``)."""
        e = self.e
        self.queue_dispatch: list[dict] = []
        getters = {"pop", "popleft", "get", "get_nowait"}

        def popped_keys(s, fn) -> set:
            if not isinstance(s, ast.Call) or _span(s) not in fn.while_spans:
                return set()
            f = s.func
            if isinstance(f, ast.Attribute) and f.attr in getters:
                return set(e.container_keys(f.value, fn))
            if e.ext_name(f, fn) == "heapq.heappop" and s.args:
                return set(e.container_keys(s.args[0], fn))
            return set()

        drains = []                                # (fn, call, method, keys)
        for fn in e.fns.values():
            for c in fn.call_nodes:
                f = c.func
                if not (isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name)):
                    continue
                v = f.value.id
                if v in fn.params or v in fn.other_binds or v in fn.for_iters or v == fn.self_name:
                    continue
                srcs = fn.assigns.get(v, [])
                keys = set()
                for s in srcs:
                    k = popped_keys(s, fn)
                    if not k:
                        keys = set()
                        break
                    keys |= k
                if not keys or e.resolve_call(c, fn).targets:
                    continue
                drains.append((fn, c, f.attr, frozenset(keys)))
        if not drains:
            return
        handed = self._handed_classes
        for fn, c, m, keys in drains:
            classes, where, conf = handed(keys)
            targets = sorted({t for cl in classes for t in e.virtual(cl, m)})
            if not targets:
                continue
            span = _span(c)
            for i, entry in enumerate(fn.calls):
                if entry[5] == span and not entry[0]:
                    fn.calls[i] = (targets, entry[1], entry[2], "proj", entry[4], span)
            self.queue_dispatch.append({"drain": fn.q, "line": c.lineno, "slots": sorted(keys), "method": m,
                                        "targets": targets, "classes": sorted(classes), "sites": where,
                                        "confidence": conf})

    # -- @contextmanager helpers that hold a lock across their yield ------------------------------
    def _contextmanager_locks(self) -> None:
        """``_Engine.cm_locks``: per ``@contextmanager`` / ``@asynccontextmanager`` generator, the locks it holds
        at every one of its own yields, from a side-effect-free walk of the helper. Two rounds, each reading the
        previous one's table: a helper, and a helper that uses one (two levels)."""
        e = self.e
        cms = [fn for fn in e.fns.values() if _cm_kind(fn)]
        for _ in range(2):
            new = {}
            for fn in cms:
                held = self._held_at_yields(fn)
                if held:
                    new[fn.q] = held
            if new == e.cm_locks:
                break
            e.cm_locks = new

    def _held_at_yields(self, fn: _Fn) -> frozenset:
        e = self.e
        clone = copy.copy(fn)
        for a in ("calls", "accs", "starts", "acquires", "blocking", "arg_edges"):
            setattr(clone, a, [])
        clone.spans, clone.line_locks, clone.start_groups, clone.acquire_via = {}, {}, {}, {}
        clone.call_recv = {}
        n0 = e.unresolved_accesses
        _Walk(e, clone).run()
        e.unresolved_accesses = n0
        ys = [n for n in _own_nodes(fn.node) if isinstance(n, (ast.Yield, ast.YieldFrom))]
        if not ys:
            return frozenset()
        held = frozenset.intersection(*(clone.line_locks.get(y.lineno, frozenset()) for y in ys))
        return frozenset(x for x in held if not x.startswith("?"))

    # -- stored callables: dynamic dispatch and project event loops -----------------------------
    @staticmethod
    def _held_at(fn: _Fn, c) -> frozenset:
        sp = _span(c)
        for _, _, held, _, _, span in fn.calls:
            if span == sp:
                return held
        return frozenset(fn.line_locks.get(c.lineno, frozenset()))

    def _iter_keys(self, it, fn: _Fn, d: int = 0) -> list[str]:
        """The containers a ``for`` iterates the elements of (through ``list()``, ``.values()``, ``.copy()``)."""
        e = self.e
        if d > 5:
            return []
        if isinstance(it, ast.Call):
            f = it.func
            if isinstance(f, ast.Name) and f.id in _ITER_WRAPPERS and len(it.args) == 1:
                return self._iter_keys(it.args[0], fn, d + 1)
            if isinstance(f, ast.Attribute) and f.attr in ("values", "copy") and not it.args:
                return e.container_keys(f.value, fn)
            return []
        return e.container_keys(it, fn)

    def _value_slots(self, v, fn: _Fn) -> tuple[list[str], bool]:
        """The slots a value is read from, and whether it was taken out (popped) of a container."""
        e = self.e
        if isinstance(v, ast.Attribute):
            return e.container_keys(v, fn), False
        if isinstance(v, ast.Subscript) and not isinstance(v.slice, ast.Slice):
            return e.container_keys(v.value, fn), False
        if isinstance(v, ast.Call):
            g = v.func
            if isinstance(g, ast.Attribute) and g.attr in ("pop", "popleft", "popitem", "get", "get_nowait"):
                queue = bool({t[4:] for t in e.types(g.value, fn) if t.startswith("ext:")} & _B_QUEUE)
                return e.container_keys(g.value, fn), g.attr != "get" or queue
            if v.args and _last_name(g) in ("heappop", "heapreplace", "heappushpop") \
                    and e.ext_name(g, fn) in _ARG0_GETTERS:
                return e.container_keys(v.args[0], fn), True
        return [], False

    def _callee_slots(self, c: ast.Call, fn: _Fn, res: _Res) -> tuple[list[str], bool]:
        """The slots (state keys that hold callables) whose value the call ``X(...)`` calls, and whether the
        value was popped first: ``self.cb()``, ``self.d[k]()``, ``cb()`` with ``cb`` bound from
        ``self.q.popleft()`` / ``heapq.heappop(self.h)`` / ``self.d[k]`` / ``self.cb``, or a ``for`` over
        ``self.q`` (also ``.values()``, ``.items()``). A call the analysis resolves is no slot call."""
        if res.targets:
            return [], False
        e, F = self.e, c.func
        if isinstance(F, ast.Name):
            b = e.binder(fn, F.id)
            if b is None or F.id in b.params:
                return [], False
            keys, popped = set(), False
            for v in b.assigns.get(F.id, ()):
                ks, p = self._value_slots(v, b)
                keys |= set(ks)
                popped |= p and bool(ks)
            for it in b.for_iters.get(F.id, ()):
                keys |= set(self._iter_keys(it, b))
            for it in b.for_pairs.get(F.id, ()):
                if isinstance(it, ast.Call) and isinstance(it.func, ast.Attribute) and it.func.attr == "items":
                    keys |= set(e.container_keys(it.func.value, b))
            return sorted(keys), popped
        if isinstance(F, (ast.Attribute, ast.Subscript, ast.Call)):
            return self._value_slots(F, fn)
        return [], False

    def _param_arg(self, c: ast.Call, g: str, pname: str, bound: bool, fn: _Fn):
        return _param_arg(self.e, c, g, pname, bound, fn)

    def _dispatch_tables(self) -> tuple[dict, list]:
        """Handler tables: dicts of functions built from literals, ``{key: Class.method}`` / ``{key: func}`` /
        ``{key: method}`` in a class body. Read from a class body (``_t = {...}``, ``_t.update({...})``,
        ``_t[k] = f``, ``_t = Base._t.copy()`` / ``dict(Base._t)``), a module's top level (the same forms on a
        global), and any method's ``self._t = {...}`` / ``self._t.update({...})``. Returns ({state key: project
        functions}, [(key, key it copies)]). Calling ``self._t[k](self, m)`` dispatches to every function of the
        table: the explicit first argument is the bound ``self`` of a method value."""
        e = self.e
        tables: dict[str, set] = {}
        copies: list[tuple] = []
        self._literal_vals: set[int] = set()      # value nodes of the method-level literals read here

        def cls_key(cq: str, attr: str) -> str:
            k = f"{e.owners(cq, attr)[0]}.{attr}"
            return e.canon.get(k, k)

        def body_ref(v, cq: str | None, f: _File) -> list[str]:
            if isinstance(v, ast.Name) and cq and v.id in e.classes[cq].methods:
                return [e.classes[cq].methods[v.id]]
            if isinstance(v, ast.Call) and _last_name(v.func) in ("staticmethod", "classmethod") and v.args:
                return body_ref(v.args[0], cq, f)
            if isinstance(v, (ast.Name, ast.Attribute)):
                r = e.expr_ref(v, None, f)
                return [r[1]] if r and r[0] == "func" else []
            return []

        def dict_refs(d, cq, f) -> set:
            out = set()
            if isinstance(d, ast.Dict):
                for k, v in zip(d.keys, d.values):
                    if k is not None:
                        out |= set(body_ref(v, cq, f))
            elif isinstance(d, ast.Call) and _last_name(d.func) == "dict":
                for kw in d.keywords:
                    if kw.arg:
                        out |= set(body_ref(kw.value, cq, f))
            return out

        def source_key(v, cq, f) -> str | None:
            """The table a value copies: ``X.copy()``, ``dict(X)``, ``copy.copy(X)``, or ``X`` itself."""
            if isinstance(v, ast.Call):
                if isinstance(v.func, ast.Attribute) and v.func.attr == "copy" and not v.args:
                    v = v.func.value
                elif _last_name(v.func) in ("dict", "copy") and len(v.args) == 1:
                    v = v.args[0]
                else:
                    return None
            if isinstance(v, ast.Name):
                if cq and v.id in e.classes[cq].attrs:
                    return cls_key(cq, v.id)
                r = e.ref(v.id, None, f)
                return e.canon.get(r[1], r[1]) if r and r[0] == "global" else None
            if isinstance(v, ast.Attribute):
                r = e.expr_ref(v.value, None, f)
                if r and r[0] == "class" and r[1] in e.classes:
                    return cls_key(r[1], v.attr)
                r = e.expr_ref(v, None, f)
                return e.canon.get(r[1], r[1]) if r and r[0] == "global" else None
            return None

        def scope_stmts(body, key_of, cq, f):
            for s in body:
                if isinstance(s, (ast.Assign, ast.AnnAssign)) and s.value is not None:
                    for t in (s.targets if isinstance(s, ast.Assign) else [s.target]):
                        if isinstance(t, ast.Name):
                            k = key_of(t.id)
                            if k is None:
                                continue
                            refs = dict_refs(s.value, cq, f)
                            if refs:
                                tables.setdefault(k, set()).update(refs)
                            src = source_key(s.value, cq, f)
                            if src and src != k:
                                tables.setdefault(k, set())
                                copies.append((k, src))
                        elif isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name):
                            k = key_of(t.value.id)
                            refs = set(body_ref(s.value, cq, f)) if k else set()
                            if refs:
                                tables.setdefault(k, set()).update(refs)
                elif isinstance(s, ast.Expr) and isinstance(s.value, ast.Call) \
                        and isinstance(s.value.func, ast.Attribute) and s.value.func.attr == "update" \
                        and isinstance(s.value.func.value, ast.Name):
                    k = key_of(s.value.func.value.id)
                    if k is None:
                        continue
                    refs = set()
                    for a in s.value.args:
                        refs |= dict_refs(a, cq, f)
                        src = source_key(a, cq, f)
                        if src and src != k:
                            copies.append((k, src))
                    for kw in s.value.keywords:
                        if kw.arg:
                            refs |= set(body_ref(kw.value, cq, f))
                    if refs:
                        tables.setdefault(k, set()).update(refs)
                elif isinstance(s, (ast.If, ast.Try)):
                    for block in ("body", "orelse", "finalbody"):
                        scope_stmts(getattr(s, block, []) or [], key_of, cq, f)

        for cq, c in e.classes.items():
            scope_stmts(c.node.body, lambda n, cq=cq: cls_key(cq, n) if n in e.classes[cq].attrs else None, cq, c.f)
        for f in self.e.files.values():
            def gkey(n, f=f):
                k = f"{f.dotted}.{n}"
                return e.canon.get(k, k) if n in f.module_assigns else None
            scope_stmts(f.tree.body, gkey, None, f)
        # in a method: ``self._t = {k: self._on_x, ...}`` and ``self._t.update({...})``
        for fn in e.fns.values():
            for n in _own_nodes(fn.node):
                d, cont = None, None
                if isinstance(n, ast.Assign) and isinstance(n.value, ast.Dict) and len(n.targets) == 1 \
                        and isinstance(n.targets[0], ast.Attribute):
                    d, cont = n.value, n.targets[0]
                elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "update" \
                        and len(n.args) == 1 and isinstance(n.args[0], ast.Dict) and isinstance(n.func.value, ast.Attribute):
                    d, cont = n.args[0], n.func.value
                if d is None:
                    continue
                refs = set()
                for k, v in zip(d.keys, d.values):
                    if k is not None and isinstance(v, (ast.Name, ast.Attribute)):
                        refs |= set(e.func_refs(v, fn))
                        self._literal_vals.add(id(v))
                if refs:
                    for k in e.container_keys(cont, fn):
                        tables.setdefault(k, set()).update(refs)
        for _ in range(len(copies) + 1):
            changed = False
            for k, src in copies:
                new = tables.get(src, set()) - tables.get(k, set())
                if new:
                    tables.setdefault(k, set()).update(new)
                    changed = True
            if not changed:
                break
        return {k: v for k, v in tables.items() if v}, copies

    def _slots(self) -> None:
        """Stored callables. A *slot* is an attribute or container that holds callables some function calls
        (``self.cb()``, ``cb = self.q.popleft(); cb()``, ``for cb in self.cbs: cb()``). Its callables are the
        project functions stored into it, directly or through a parameter forwarded by any chain of calls
        (``add_callback(self, cb): self._cbs.append(cb)``). A call of a slot is a *dispatch* call edge to
        them. A *drain* is a slot call inside a loop or of a popped value, in a function that runs under a
        ``while`` loop (the call is in one, or some function calls it, transitively, from one): the slot is
        then a *hand-off* slot (an event loop's queue, timer heap or handler table) unless the function that
        drains it also stores into it. Passing a callable into a hand-off slot is a hand-off, not a call: the
        callable runs in whatever context runs the drain."""
        e = self.e
        resolved: list[tuple] = []
        sites: list[tuple] = []
        for fn in e.fns.values():
            for c in fn.call_nodes:
                res = e.resolve_call(c, fn)
                resolved.append((fn, c, res))
                keys, popped = self._callee_slots(c, fn, res)
                if keys:
                    sites.append((fn, c, keys, popped))
        called = {k for s in sites for k in s[2]}
        values: dict[str, set] = {}
        setters: dict[str, set] = {}               # function -> {(slot, parameter)}
        storers: dict[str, set] = {}               # slot -> functions that store into it themselves
        stores: list[tuple] = []                   # (fn, call | None, argument, slot, refs, api, setter | None)
        # handler tables (dicts of functions built from literals): their calls are dispatch edges, never drains,
        # unless something also stores callables into them at run time (``dynamic``)
        tables, _ = self._dispatch_tables()
        table_keys = {k for k in tables if k in called}
        for k in table_keys:
            values.setdefault(k, set()).update(tables[k])
        dynamic: set[str] = set()

        def refs_of(v, fn):
            if isinstance(v, (ast.Name, ast.Attribute, ast.Lambda)) or \
                    (isinstance(v, ast.Call) and _last_name(v.func) == "partial"):
                return e.func_refs(v, fn)
            return []

        for fn in e.fns.values():
            direct = [(cont, val, f"{_text(cont)} <- ") for cont, val, _ in fn.elem_stores] + \
                [(t, v, f"{_text(t)} = ") for t, v, _ in fn.attr_assigns if v is not None]
            for cont, val, api in direct:
                for k in e.container_keys(cont, fn):
                    if k not in called:
                        continue
                    if isinstance(val, ast.Name) and e.binder(fn, val.id) is fn and val.id in fn.params:
                        setters.setdefault(fn.q, set()).add((k, val.id))
                        storers.setdefault(k, set()).add(fn.q)
                        dynamic.add(k)
                        continue
                    refs = refs_of(val, fn)
                    if refs:                      # (clearing a slot, `self.cb = None`, stores no callable)
                        if id(val) not in self._literal_vals:
                            dynamic.add(k)
                        storers.setdefault(k, set()).add(fn.q)
                        values.setdefault(k, set()).update(refs)
                        stores.append((fn, None, val, k, refs, api + _text(val), None))
        seen: set = set()
        for _ in range(len(e.fns) + 1):
            changed = False
            for fn, c, res in resolved:
                for g in res.targets:
                    for slot, pname in sorted(setters.get(g, ())):
                        a = self._param_arg(c, g, pname, res.bound, fn)
                        if a is None:
                            continue
                        if isinstance(a, ast.Name) and e.binder(fn, a.id) is fn and a.id in fn.params:
                            if (slot, a.id) not in setters.setdefault(fn.q, set()):
                                setters[fn.q].add((slot, a.id))
                                changed = True
                            continue
                        refs = refs_of(a, fn)
                        if refs and (id(c), slot) not in seen:
                            seen.add((id(c), slot))
                            values.setdefault(slot, set()).update(refs)
                            stores.append((fn, c, a, slot, refs, f"{res.text}()", g))
                            changed = True
            if not changed:
                break
        # which slot calls run under a while loop (a loop runner: start/run/poll …, by structure only)
        site_targets = {id(c): set().union(*(values.get(k, set()) for k in keys)) & set(e.fns)
                        for fn, c, keys, _ in sites}
        edges: dict[str, set] = {}
        roots: set[str] = set()
        for fn in e.fns.values():
            for targets, line, held, status, text, span in fn.calls:
                edges.setdefault(fn.q, set()).update(t for t in targets if t in e.fns)
                if span is not None and span in fn.while_spans:
                    roots.update(t for t in targets if t in e.fns)
        for fn, c, keys, _ in sites:
            edges.setdefault(fn.q, set()).update(site_targets[id(c)])
            if _span(c) in fn.while_spans:
                roots |= site_targets[id(c)]
        under, work = set(roots), list(roots)
        while work:
            for g in edges.get(work.pop(), ()):
                if g not in under:
                    under.add(g)
                    work.append(g)

        def drains(fn, c, popped):
            # a popped callable is a queue's (a hand-off by structure); a stored one called in a loop is drained
            # only by a function that runs under a while loop (an event loop, not an observer's notify())
            return popped or (id(c) in fn.loop_calls and (fn.q in under or _span(c) in fn.while_spans))
        static_tables = table_keys - dynamic
        handoff = {k for fn, c, keys, popped in sites if drains(fn, c, popped)
                   for k in keys if values.get(k) and fn.q not in storers.get(k, ()) and k not in static_tables}
        drain_fns: dict[str, set] = {}
        for fn, c, keys, popped in sites:
            t = sorted(site_targets[id(c)])
            if not t:
                continue
            hk = [k for k in keys if k in handoff]
            is_drain = bool(hk) and drains(fn, c, popped)
            if is_drain:
                for k in hk:
                    drain_fns.setdefault(k, set()).add(fn.q)
            fn.calls.append((t, c.lineno, self._held_at(fn, c), ("drain:" if is_drain else "dispatch:") + ",".join(keys),
                             f"{_text(c.func)}() [stored callables]", None))
        # hand-offs into hand-off slots: not calls; drop the "arg:" call edges the walk recorded for them
        self._loop_handoffs: list[dict] = []
        drop: set[int] = set()
        for fn, c, a, slot, refs, api, g in stores:
            if slot not in handoff:
                continue
            name = e.fns[g].node.name if g else ""
            line = c.lineno if c is not None else a.lineno
            held = self._held_at(fn, c) if c is not None else fn.line_locks.get(line, frozenset())
            self._loop_handoffs.append({
                "function": fn.q, "line": line, "targets": sorted(refs), "api": api, "slot": slot,
                "locks": frozenset(held), "confidence": "structure+name" if name in _HANDOFF_NAMES else "structure"})
            if c is not None:
                drop |= {id(entry) for entry, cc, aa in fn.arg_edges if cc is c and aa is a}
        if drop:
            for fn in e.fns.values():
                if fn.arg_edges:
                    fn.calls[:] = [x for x in fn.calls if id(x) not in drop]
        e.slot_values = {k: sorted(v) for k, v in values.items()}
        self._slot_stores, self._slot_tables = stores, tables      # where each callable is registered
        e.dispatch_tables = {k: sorted(values[k]) for k in sorted(static_tables)}
        e.handoff_slots = {k: sorted(v) for k, v in drain_fns.items()}

    def _blocking_closure(self) -> None:
        """Per function, the blocking operations it makes itself or through its callees (every call edge,
        dispatch included; never a hand-off)."""
        e = self.e
        bf: dict[str, set] = {fn.q: {b["op"] for b in fn.blocking} for fn in e.fns.values() if fn.blocking}
        changed = True
        while changed:
            changed = False
            for fn in e.fns.values():
                for targets, *_ in fn.calls:
                    for t in targets:
                        new = bf.get(t, set()) - bf.get(fn.q, set())
                        if new:
                            bf.setdefault(fn.q, set()).update(new)
                            changed = True
        e.blocking_fns = bf

    # -- support ----------------------------------------------------------------------------
    def _may_block(self) -> None:
        gil = self.gil
        blocking = set(gil.BLOCKING_METHODS) | set(gil.BLOCKING_FUNCS)
        mb = {fn.q for fn in self.e.fns.values()
              if any(c[4].split(".")[-1] in blocking and c[3] != "proj" for c in fn.calls)}
        changed = True
        while changed:
            changed = False
            for fn in self.e.fns.values():
                if fn.q not in mb and any(t in mb for c in fn.calls for t in c[0]):
                    mb.add(fn.q)
                    changed = True
        self.e.may_block = mb

    def _compile(self) -> None:
        self.supported = sys.implementation.name == "cpython" and (3, 12) <= sys.version_info[:2] <= (3, 14)
        self.codes: dict[str, _Code] = {}
        if not self.supported:
            return
        by_key = {}
        for fn in self.e.fns.values():
            by_key.setdefault((fn.f.rel, fn.base), []).append(fn)
        for f in self.e.files.values():
            try:
                top = compile(f.source, f.rel, "exec", dont_inherit=True)
            except (SyntaxError, ValueError):
                continue
            stack = [top]
            while stack:
                co = stack.pop()
                for k in co.co_consts:
                    if hasattr(k, "co_code"):
                        stack.append(k)
                if co is top or "<" in co.co_qualname.replace(".<locals>", ""):
                    continue
                base = f"{f.dotted}.{co.co_qualname.replace('.<locals>', '')}"
                for fn in by_key.get((f.rel, base), ()):
                    if fn.first_line == co.co_firstlineno and fn.q not in self.codes:
                        self.codes[fn.q] = _Code(self.e, fn, co, self.gil, self.runtime)
                        break

    def code(self, q: str) -> _Code | None:
        return self.codes.get(q)

    def model_of(self, q: str, default: str = "threads") -> str:
        fn = self.e.fns.get(q)
        return "asyncio" if fn is not None and fn.is_async else default

    def can_switch_between(self, func: str, line_a: int, line_b: int, model: str | None = None):
        q = func if func in self.e.fns else next((k for k in self.e.fns if k.endswith("." + func)), None)
        c = self.code(q) if q else None
        if c is None:
            return None, "no bytecode for this function"
        model = model or self.model_of(q)
        # CONTAINS_OP completes a membership check, so the window starts after it, not at a
        # method call on the checked state earlier in the same expression (``x in self.d.values()``).
        access_ops = {"LOAD_ATTR", "LOAD_GLOBAL", "STORE_ATTR", "STORE_GLOBAL", "STORE_SUBSCR", "BINARY_SUBSCR",
                      "CONTAINS_OP", "DELETE_ATTR", "DELETE_SUBSCR"} | set(self.gil.CALLS)
        write_ops = {"STORE_ATTR", "STORE_GLOBAL", "STORE_SUBSCR", "DELETE_ATTR", "DELETE_SUBSCR"} | set(self.gil.CALLS)
        on_a = [k for k in range(len(c.ins)) if c.line(k) == line_a and c.ins[k].opname != "RESUME"]
        on_b = [k for k in range(len(c.ins)) if c.line(k) == line_b and c.ins[k].opname != "RESUME"]
        if not on_a or not on_b:
            return None, "no instruction on one of the lines"
        a = max((k for k in on_a if c.ins[k].opname in access_ops
                 and "NULL|self" not in (c.ins[k].argrepr or "")), default=on_a[-1])
        b = max((k for k in on_b if c.ins[k].opname in write_ops), default=on_b[-1])
        return c.window(a, b, model)

    def _ends(self, c: _Code, line_a: int | None, line_b: int | None):
        access_ops = {"LOAD_ATTR", "LOAD_GLOBAL", "STORE_ATTR", "STORE_GLOBAL", "STORE_SUBSCR", "BINARY_SUBSCR",
                      "CONTAINS_OP", "DELETE_ATTR", "DELETE_SUBSCR"} | set(self.gil.CALLS)
        write_ops = {"STORE_ATTR", "STORE_GLOBAL", "STORE_SUBSCR", "DELETE_ATTR", "DELETE_SUBSCR"} | set(self.gil.CALLS)
        a = b = None
        if line_a is not None:
            on_a = [k for k in range(len(c.ins)) if c.line(k) == line_a and c.ins[k].opname != "RESUME"]
            if on_a:
                a = max((k for k in on_a if c.ins[k].opname in access_ops
                         and "NULL|self" not in (c.ins[k].argrepr or "")), default=on_a[-1])
        if line_b is not None:
            on_b = [k for k in range(len(c.ins)) if c.line(k) == line_b and c.ins[k].opname != "RESUME"]
            if on_b:
                b = max((k for k in on_b if c.ins[k].opname in write_ops), default=on_b[-1])
        return a, b

    def switch_window(self, func: str, line_a: int | None, line_b: int | None, model: str | None = None):
        """Is there a switch point between the access on ``line_a`` (None: the function's entry) and the
        write on ``line_b`` (None: any exit of the function)?

        In a function only child processes run (``process_only``), "no switch point" never holds: the GIL of
        one process orders nothing in another, so the code can be interleaved anywhere by another process (model
        "processes", or the thread rules' answer turned around). Over-approximating: a thread of the child itself
        is ordered by the child's GIL, which this does not model; it may confirm such a pause, never refute one."""
        if model == "processes":
            model = "threads"
            procs = self.process_only(func if func in self.e.fns else
                                      next((k for k in self.e.fns if k.endswith("." + func)), func))
        else:
            procs = None
        r = self._switch_window(func, line_a, line_b, model)
        if r[0] is False:
            if procs is None:
                q = func if func in self.e.fns else next((k for k in self.e.fns if k.endswith("." + func)), func)
                procs = self.process_only(q)
            if procs:
                return True, (f"{r[1]} by the thread rules, but only child processes run this code "
                              f"({', '.join(procs)}): another process is not ordered by its GIL and can run at any "
                              "point")
        return r

    def _switch_window(self, func: str, line_a: int | None, line_b: int | None, model: str | None = None):
        q = func if func in self.e.fns else next((k for k in self.e.fns if k.endswith("." + func)), None)
        c = self.code(q) if q else None
        if c is None:
            return None, "no bytecode for this function"
        model = model or self.model_of(q)
        if line_a is not None and line_b is not None:
            return self.can_switch_between(q, line_a, line_b, model)
        a, b = self._ends(c, line_a, line_b)
        if (line_a is not None and a is None) or (line_b is not None and b is None):
            return None, "no instruction on the line"
        if model == "threads" and self.runtime == "cpython2-gil":
            # entry/exit-anchored windows span bytecodes, and Python 2 switches between any two.
            return True, ("Python 2 with the GIL switches threads between any two bytecodes, so a switch can "
                          "land on this path (the CPython 3.12-3.14 window analysis does not apply)")
        c.classify(model)
        kind, maybe, pre = c.kind[model], c.maybe[model], c.pre[model]
        if line_a is None:                         # entry .. b
            downgrade = (b in pre and c.ins[b].opname in self.gil.CALLS and c._call_loads_between(None, b))
            if b in pre and not downgrade:
                return True, f"switch point inside the access, before its effect: {pre[b]} (line {c.line(b)})"
            hits = [(s, d) for s, d in kind.items() if s < b and (c.reach[s] >> b) & 1
                    and (not downgrade or c.line(s) != c.line(b))]
            if hits:
                s, d = min(hits)
                return True, f"switch point before it: {d} (line {c.line(s)})"
            if any(s < b and (c.reach[s] >> b) & 1 for s in maybe):
                return None, "maybe a switch point before it"
            if downgrade:
                return None, (f"the only switch point is inside the access's call, before its effect ({pre[b]}, "
                              f"line {c.line(b)}), after the call's own loads on that line: it cannot serve a "
                              "failure raised before the call is entered")
            return False, "no switch point between the function's entry and it"
        # a .. exit
        for table, verdict in ((kind, True), (maybe, None)):
            for s, d in sorted(table.items()):
                if s < a:
                    continue
                if s == a and not c._counts_at_start(a, model):
                    continue
                if s != a and not (c.reach[a] >> s) & 1:
                    continue
                return verdict, (f"switch point after it: {d} (line {c.line(s)})" if verdict
                                 else f"maybe a switch point after it: {d} (line {c.line(s)})")
        return False, "no switch point between it and the function's exit"

    def function_at(self, file: str, line: int) -> str | None:
        best = None
        for q, fn in self.e.fns.items():
            if fn.f.rel != file or "#" in q:
                continue
            lo, hi = fn.first_line, fn.node.end_lineno or fn.node.lineno
            if lo <= line <= hi and (best is None or hi - lo < best[0]):
                best = (hi - lo, q)
        return best[1] if best else None

    def contexts_reaching(self, func: str) -> dict[str, frozenset]:
        """The contexts whose closure holds ``func``, with the locks held on entry there. A
        function no thread, task, callback or caller context reaches, but some process
        context does (``process_contexts``: a ``Process`` target, also through a context object's ``Process(...)``
        whose start method is unanswered, or a fork child), is reached from those process contexts. Only then: a
        function the parent's threads also run keeps its thread contexts alone, so a child's copy of an object never
        pairs with the parent's object here (the cross-process candidates say what a child shares)."""
        out = {cid: entry[func] for cid, (entry, _) in self.closures.items() if func in entry}
        if out:
            return out
        return {cid: entry[func] for cid, (entry, _) in sorted(getattr(self, "pclosures", {}).items())
                if func in entry}

    def process_only(self, func: str) -> list[str]:
        """The process contexts reaching ``func`` when only process contexts reach it, else []."""
        if any(func in entry for entry, _ in self.closures.values()):
            return []
        return sorted(cid for cid, (entry, _) in getattr(self, "pclosures", {}).items() if func in entry)

    def held_lines(self, q: str) -> dict[int, frozenset]:
        """Per line of ``q``'s own body, the locks the function holds there (the walk's lock rules:
        ``with``, explicit acquire/release with the paths that leave early, try-locks on the branch
        where they succeeded)."""
        fn = self.e.fns.get(q)
        return {} if fn is None else dict(fn.line_locks)

    def held_on_paths(self, q: str, line_a: int, ends) -> tuple[frozenset, dict[str, str]] | None:
        """The locks ``q`` holds on EVERY normal control-flow path from line ``line_a`` to the first
        instruction on any line of ``ends``: the intersection of the held locks of every line
        such a path runs through, ``line_a`` and the end line included. Also, for each lock held on
        ``line_a`` that some such path releases, where it does (a ``with`` left on a branch, a
        ``release()`` in an if or else, an early release). Forward edges only (one loop iteration);
        exception edges are not followed (the model's step does not raise). None when no such path is
        found (no bytecode, no instruction on a line, or no forward path): the caller keeps its own
        reading."""
        fn = self.e.fns.get(q)
        c = self.code(q)
        if fn is None or c is None or not getattr(c, "nsucc", None):
            return None
        ends = {e for e in ends if e is not None and e != line_a}
        starts = [k for k in range(len(c.ins)) if c.line(k) == line_a and c.ins[k].opname != "RESUME"
                  and c.ins[k].positions is not None and c.ins[k].positions.lineno is not None]
        if not starts or not ends:
            return None
        is_end = [c.ins[k].positions is not None and c.ins[k].positions.lineno in ends for k in range(len(c.ins))]
        seen, todo = set(starts), list(starts)
        while todo:                                 # forward from line_a, stopping at an end instruction
            k = todo.pop()
            if is_end[k]:
                continue
            for s in c.nsucc[k]:
                if s > k and s not in seen:
                    seen.add(s)
                    todo.append(s)
        hit = {k for k in seen if is_end[k]}
        if not hit:
            return None
        pred: dict[int, list[int]] = {}
        for k in seen:
            if is_end[k]:
                continue
            for s in c.nsucc[k]:
                if s > k and s in seen:
                    pred.setdefault(s, []).append(k)
        on, todo = set(hit), list(hit)            # ... and back from the end instructions
        while todo:
            k = todo.pop()
            for p in pred.get(k, ()):
                if p not in on:
                    on.add(p)
                    todo.append(p)
        lines = fn.line_locks
        path_lines = sorted({c.ins[k].positions.lineno for k in on
                             if c.ins[k].positions is not None and c.ins[k].positions.lineno is not None
                             and c.ins[k].positions.lineno in lines})
        if not path_lines:
            return None
        held = frozenset.intersection(*(lines[x] for x in path_lines))
        released: dict[str, str] = {}
        for lock in sorted(lines.get(line_a, frozenset()) - held):
            # the first instruction, in a path's order, on a line that does not hold the lock
            k = min((k for k in on if c.ins[k].positions is not None and c.ins[k].positions.lineno in lines
                     and lock not in lines[c.ins[k].positions.lineno]), default=None)
            if k is None:
                continue
            ln = c.ins[k].positions.lineno
            released[lock] = self._release_site(fn, lock, ln, path_lines)
        return held, released

    def _release_site(self, fn: _Fn, lock: str, line: int, path_lines: list[int]) -> str:
        """Words for where a path gives up ``lock``: ``line`` is the first line it runs without it."""
        for n in ast.walk(fn.node):
            if isinstance(n, (ast.With, ast.AsyncWith)) and n.lineno == line:
                return f"leaving the `with` block opened at line {n.lineno}, on a branch"
        rel = [n.lineno for n in ast.walk(fn.node)
               if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
               and n.func.attr in ("release", "release_lock") and n.lineno in path_lines and n.lineno <= line
               and lock in self.e.lock_ids(n.func.value, fn)]
        if rel:
            return f"release() at line {max(rel)}, on a branch"
        return f"line {line}, which runs without it on that path"

    def acquisitions(self, q: str) -> list[tuple]:
        """(lock, line, locks held before, try-lock?) for each lock ``q`` takes itself. A try-lock
        (``acquire(False)``, ``blocking=False``, a timeout) never waits, so it cannot close a
        lock-order cycle."""
        fn = self.e.fns.get(q)
        return [] if fn is None else list(fn.acquires)

    def _entry_locks(self) -> dict[str, frozenset]:
        """Context-free entry locksets: a function every one of whose resolved project call sites holds
        lock L (at the site, or on entry to the calling function) holds L on entry. Fixpoint, intersecting
        over the call sites. A function with no project caller, a public function (the user may call it)
        and the entry of any context hold nothing on entry; a function passed as an argument may run
        anywhere, so it holds nothing either."""
        e = self.e
        sites: dict[str, list] = {}
        passed: set[str] = set()
        for fn in e.fns.values():
            for targets, line, held, status, text, _ in fn.calls:
                for g in targets:
                    if g not in e.fns:
                        continue
                    if status.startswith(("arg:", "drain:", "dispatch:")):
                        passed.add(g)             # passed, stored or queued: it may run anywhere
                    else:
                        sites.setdefault(g, []).append((fn.q, held))
        passed |= {t for h in getattr(self, "_loop_handoffs", []) for t in h["targets"]}
        roots = {q for q, fn in e.fns.items() if self._public(fn)} | passed
        for c in getattr(self, "_ctxs", []):
            if c.kind != "caller":
                roots |= set(c.entries)
        top = None                                  # "every lock": the start of a must-analysis
        out: dict[str, frozenset | None] = {q: (frozenset() if q in roots or q not in sites else top)
                                             for q in e.fns}
        for _ in range(len(e.fns) + 1):
            changed = False
            for q, ss in sites.items():
                if q in roots:
                    continue
                acc = None
                for caller, held in ss:
                    base = out.get(caller)
                    if base is None:
                        continue                    # a caller not yet reached: no constraint yet
                    x = base | held
                    acc = x if acc is None else acc & x
                if acc is not None:
                    nv = acc if out[q] is None else out[q] & acc
                    if nv != out[q]:
                        out[q] = nv
                        changed = True
            if not changed:
                break
        return {q: (v if v is not None else frozenset()) for q, v in out.items()}

    def entry_locks(self, q: str) -> frozenset:
        return self._entry.get(q, frozenset()) if hasattr(self, "_entry") else frozenset()

    _PYTHON_C_APIS = ("subprocess.Popen", "subprocess.run", "subprocess.call", "subprocess.check_call",
                      "subprocess.check_output")

    def _python_c_entries(self, c: ast.Call, fn: _Fn) -> tuple[str, list[str]]:
        """A ``subprocess`` call whose argument list (a list or tuple literal, first positional or
        ``args=``) holds ``"-c"`` followed by a string literal, or by a name bound once (in the function or at
        module level) to one: the project functions that code calls by name, through ``from M import f`` then
        ``f(...)``, or ``import M [as A]`` then ``M.f(...)``. The string is parsed, never run; ``M`` may be named
        by its full dotted path or by its unique dotted suffix in the analysed tree (a package-rooted index)."""
        e = self.e
        api = e.ext_name(c.func, fn)
        if api not in self._PYTHON_C_APIS:
            return "", []
        argv = c.args[0] if c.args else next((k.value for k in c.keywords if k.arg == "args"), None)
        if not isinstance(argv, (ast.List, ast.Tuple)):
            return api, []
        elts = argv.elts
        idx = next((i for i, x in enumerate(elts) if isinstance(x, ast.Constant) and x.value == "-c"), None)
        if idx is None or idx + 1 >= len(elts):
            return api, []
        code = self._string_value(elts[idx + 1], fn)
        if code is None:
            return api, []
        try:
            tree = ast.parse(code)
        except (SyntaxError, ValueError):
            return api, []
        names: dict[str, str] = {}               # name in the code -> dotted module or module.function
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and n.module and not n.level:
                for a in n.names:
                    names[a.asname or a.name] = f"{n.module}.{a.name}"
            elif isinstance(n, ast.Import):
                for a in n.names:
                    names[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
        out: set[str] = set()
        for n in ast.walk(tree):
            if not isinstance(n, ast.Call):
                continue
            text = _text(n.func)
            head, _, rest = text.partition(".")
            if head not in names:
                continue
            q = self._project_function(names[head] + (f".{rest}" if rest else ""))
            if q:
                out.add(q)
        return api, sorted(out)

    def _string_value(self, x, fn: _Fn) -> str | None:
        if isinstance(x, ast.Constant) and isinstance(x.value, str):
            return x.value
        if not isinstance(x, ast.Name):
            return None
        vals = fn.assigns.get(x.id) if x.id in fn.locals else self.e.files[fn.f.rel].module_assigns.get(x.id)
        if vals and len(vals) == 1 and isinstance(vals[0], ast.Constant) and isinstance(vals[0].value, str):
            return vals[0].value
        return None

    def _project_function(self, dotted: str) -> str | None:
        fns = self.e.fns
        if dotted in fns:
            return dotted
        parts = dotted.split(".")
        for i in range(1, len(parts) - 1):        # the module's unique dotted suffix (a package-rooted index)
            hits = [q for q in fns if q == ".".join(parts[i:])]
            if len(hits) == 1:
                return hits[0]
        return None

    def _processes(self, ctxs: list[Context]) -> dict[str, frozenset]:
        """The processes each context may run in, when a ``python -c`` child entry exists (else {}): the
        caller context the main process, a ``subprocess:`` context its own, any other context the processes of
        the contexts that reach its start sites (a fixpoint). A start site no other context reaches, or a context
        with no start record, may run anywhere ("*")."""
        subs = {c.id for c in ctxs if c.id.startswith("subprocess:")}
        if not subs:
            return {}
        reach = {c.id: set(self.closures[c.id][0]) if c.id in self.closures else set() for c in ctxs}
        fixed = {c.id for c in ctxs if c.id in subs or (c.kind == "caller" and not c.loop_thread)}
        procs = {c.id: ({c.id} if c.id in subs else {"main"} if c.id in fixed else set()) for c in ctxs}
        sites = {cid: [x[0] for x in v] for cid, v in getattr(self, "_ctx_starts", {}).items()}
        changed = True
        while changed:
            changed = False
            for c in ctxs:
                if c.id in fixed:
                    continue
                new: set[str] = set()
                for fq in sites.get(c.id) or [None]:
                    by = [d.id for d in ctxs if d.id != c.id and fq is not None and fq in reach[d.id]]
                    if not by:
                        new.add("*")
                    for d in by:
                        new |= procs[d]
                if not new <= procs[c.id]:
                    procs[c.id] |= new
                    changed = True
        return {k: frozenset(v or {"*"}) for k, v in procs.items()}

    def _same_process(self, a: str, b: str) -> bool:
        procs = getattr(self, "_procs", {})
        pa, pb = procs.get(a, frozenset("*")), procs.get(b, frozenset("*"))
        return "*" in pa or "*" in pb or bool(pa & pb)

    # -- contexts ---------------------------------------------------------------------------
    def contexts(self) -> list[Context]:
        e = self.e
        # (kind, model, entries, evidence, via, note, group, start call id, starting function)
        starts = []
        tsafe_cid: dict[int, str | None] = {}     # start call id -> the loop key a coroutine is handed to
        for fn in e.fns.values():
            for kind, model, targets, c, via, note in fn.starts:
                if isinstance(targets[0], ast.Name) and targets[0].id in fn.params:
                    continue                      # a spawner forwarding its parameter: its callers start contexts
                if id(c) in fn.tsafe:
                    tsafe_cid[id(c)] = fn.tsafe[id(c)]
                entries = sorted({q for t in targets for q in e.func_refs(t, fn)})
                starts.append((kind, model, entries, f"{fn.f.rel}:{c.lineno}", f"{via} in {fn.q}",
                               note if entries else f"target not resolved: {_text(targets[0])}",
                               fn.start_groups.get(id(c)), id(c), fn.q, c))
        # Thread subclasses
        for cls in e.classes.values():
            if any(b in ("threading.Thread",) for c in e.mro(cls.q) for b in e.classes[c].ext_bases):
                run = e.lookup(cls.q, "run")
                if run:
                    starts.append(("thread", "threads", [run], f"{cls.f.rel}:{cls.node.lineno}",
                                   f"subclass of threading.Thread: {cls.q}", "", None, cls.q, None, None))
        # a project function a ``python -c`` string runs in a child process is that process's main thread
        self._pyc_cids: set[int] = set()
        for fn in e.fns.values():
            for c in fn.call_nodes:
                api, entries = self._python_c_entries(c, fn)
                if entries:
                    self._pyc_cids.add(id(c))
                    starts.append(("thread", "threads", entries, f"{fn.f.rel}:{c.lineno}",
                                   f"python -c in {api} in {fn.q}", "", None, id(c), fn.q, c))
        # project spawners: a function that passes its own parameter to a context start
        spawners: dict[str, tuple] = {}
        spawner_tsafe: dict[str, str | None] = {}
        for fn in e.fns.values():
            for kind, model, targets, c, via, _ in fn.starts:
                t = targets[0]
                if isinstance(t, ast.Name) and t.id in fn.params:
                    pos = fn.positional
                    i = pos.index(t.id) if t.id in pos else None
                    if i is not None and fn.kind in ("method",) and i > 0:
                        i -= 1
                    spawners[fn.q] = (i, t.id, kind, model, fn.start_groups.get(id(c)))
                    if id(c) in fn.tsafe:
                        spawner_tsafe[fn.q] = fn.tsafe[id(c)]
            for kind, model, c, via, i in fn.fwd_starts:      # ``threading.Thread(*args, **kwargs)``
                spawners.setdefault(fn.q, (i, "target", kind, model, None))
        self._class_spawners(spawners)                        # ``_start_task = threading.Thread``
        changed = True
        while changed:
            changed = False
            for fn in e.fns.values():
                if fn.q in spawners:
                    continue
                for c in fn.call_nodes:
                    res = e.resolve_call(c, fn)
                    for g in self._spawner_hits(res, spawners) + self._factory_spawners(c, fn, res, spawners)[0] \
                            + self._class_factory_spawners(c, fn, res, spawners)[0]:
                        if g in spawners:
                            a = self._spawn_arg(c, spawners[g])
                            if isinstance(a, ast.Name) and a.id in fn.params:
                                pos = fn.positional
                                i = pos.index(a.id) if a.id in pos else None
                                if i is not None and fn.kind == "method" and i > 0:
                                    i -= 1
                                spawners[fn.q] = (i, a.id) + spawners[g][2:]
                                if g in spawner_tsafe:
                                    spawner_tsafe[fn.q] = spawner_tsafe[g]
                                changed = True
                                break
                    if fn.q in spawners:
                        break
            changed = self._class_spawners(spawners) or changed
        by_name: dict[str, list[str]] = {}
        for q, fn in e.fns.items():
            if fn.cls:
                by_name.setdefault(fn.node.name, []).append(q)
        self.spawners = spawners
        # a function whose decorator starts it on a thread or a process: every call of its name is a start,
        # never a call edge (``closure`` skips it); the thread kind is a context here, the process kind a process context
        self.deco = self._deco_starts()
        self._deco_cut = set(self.deco)
        self._deco_called: set[str] = set()
        for fn in e.fns.values():
            for c in fn.call_nodes:
                res = e.resolve_call(c, fn)
                if res.status == "proj":
                    for g in res.targets:
                        if g not in self.deco:
                            continue
                        self._deco_called.add(g)
                        seen_kinds = set()
                        for r in self.deco[g]:
                            if r["kind"] == "process" or (r["kind"], r["model"]) in seen_kinds:
                                continue
                            seen_kinds.add((r["kind"], r["model"]))
                            starts.append((r["kind"], r["model"], [g], f"{fn.f.rel}:{c.lineno}",
                                           f"{r['decorator']} -> {r['api']} in {fn.q}",
                                           f"{g} is decorated {r['decorator']}, whose wrapper starts it "
                                           f"({r['api']} in {r['in']}): a call of it runs it there, not on the "
                                           f"calling thread", None, id(c), fn.q, c))
                hits = self._spawner_hits(res, spawners)
                note = ""
                factory = ""
                per_class = False
                if not hits:
                    hits, note = self._factory_spawners(c, fn, res, spawners)     # a stored thread factory
                    factory = _text(c.func) if hits else ""
                    if hits and len({self._spawn_arg(c, spawners[g]) for g in hits}) != 1:
                        hits, note, factory = [], "", ""   # candidates that start different arguments
                if not hits:
                    hits, note = self._class_factory_spawners(c, fn, res, spawners)     # per-class bindings
                    per_class = bool(hits)
                    factory = _text(c.func) if hits else ""
                if not hits and res.status == "unresolved" and isinstance(c.func, ast.Attribute):
                    same = by_name.get(c.func.attr, [])
                    if same and all(g in spawners for g in same):
                        hits = same
                        note = (f"receiver class unknown; every project method named {c.func.attr!r} starts "
                                f"concurrent execution")
                for g in hits:
                    a = self._spawn_arg(c, spawners[g])
                    if a is None or (isinstance(a, ast.Name) and a.id in fn.params):
                        continue
                    if spawners[g][2] == "async-task" and isinstance(a, ast.Call) and _last_name(a.func) != "partial":
                        fn.task_args.add(_span(a))
                        a = a.func                # a task helper given a coroutine: ``start(self._routine(x))``
                    entries = sorted(set(e.func_refs(a, fn)))
                    if g in spawner_tsafe:
                        tsafe_cid[id(c)] = spawner_tsafe[g]
                    starts.append((spawners[g][2], spawners[g][3], entries, f"{fn.f.rel}:{c.lineno}",
                                   (f"{factory} -> " if factory else "") + f"{g}() in {fn.q}",
                                   note if entries else f"target not resolved: {_text(a)}",
                                   spawners[g][4], id(c), fn.q, c))
                    if factory and not per_class:
                        break                     # one start per call: every candidate starts the same argument
        merged: dict[tuple, Context] = {}
        start_key: dict = {}                       # start call id (or Thread subclass) -> merge key
        handoffs: list[tuple] = []                 # (function, call, entries, via, merge key)
        start_fns: dict[tuple, list] = {}          # merge key -> [(starting function, api, file:line)]
        start_calls: dict[tuple, list] = {}        # merge key -> [(starting function, start call, start id)]
        for kind, model, entries, where, via, note, group, cid, fq, c in starts:
            if not entries and kind != "callback" and not note:
                continue
            if group is not None and entries:
                key = ("group",) + tuple(group)
            else:
                key = (kind, model, tuple(entries) if entries else ("?" + where,))
            ctx = merged.get(key)
            if ctx is None:
                name = entries[0] if entries else f"? at {where}"
                ctx = merged[key] = Context(id="", kind=kind, model=model, entries=list(entries), evidence=[], note=note)
                if group is not None and entries:
                    ctx.id, ctx.handoff = f"{group[0]}:{group[1]}", group[0]
                    if group[0] == "pool":
                        ctx.workers = self._pool_workers(group[1])
                        ctx.note = (f"an executor: the functions submitted to it run on its worker threads; "
                                    + ("one worker, so they run one at a time" if ctx.workers == 1 else
                                       "several workers, so two of them may run at once"))
                    else:
                        ctx.note = "an event loop: the callables handed to it run on the loop's thread, one at a time"
                else:
                    ctx.id = f"{kind}:{name}" + (f" (+{len(entries) - 1})" if len(entries) > 1 else "")
            elif group is not None and entries:
                ctx.entries = sorted(set(ctx.entries) | set(entries))
            ctx.evidence.append(f"{where} ({via})")
            start_fns.setdefault(key, []).append((fq, via.split(" in ")[0], where))
            start_calls.setdefault(key, []).append((fq, c, cid))
            start_key[cid] = key
            if fq is not None and entries:
                handoffs.append((fq, c, entries, via, key))
        for cid in self._pyc_cids:
            ctx = merged.get(start_key.get(cid))
            if ctx is not None and not ctx.id.startswith("subprocess:"):
                ctx.id = "subprocess:" + ctx.id.split(":", 1)[1]
                ctx.note = ("the main thread of a child process a python -c string starts: it shares no Python "
                            "objects with the parent's contexts")
        out = sorted(merged.values(), key=lambda c: (c.kind, c.id))
        scripts = self.script_files
        for c in out:                              # started only outside the package: a script thread
            files = {ev.split(" (", 1)[0].rsplit(":", 1)[0] for ev in c.evidence}
            if files and files <= scripts:
                c.origin = "script"
        seen: dict[str, int] = {}
        for c in out:
            if c.id in seen:
                seen[c.id] += 1
                c.id = f"{c.id} [{c.model} #{seen[c.id]}]"
            else:
                seen[c.id] = 1
        self._start_ctx = {cid: merged[k].id for cid, k in start_key.items()}
        self._ctx_starts = {merged[k].id: v for k, v in start_fns.items()}
        self._ctx_start_calls = {merged[k].id: v for k, v in start_calls.items()}
        # per async-task context, the loop key of each start (None: not a run_coroutine_threadsafe start)
        self._ctx_tsafe: dict[str, list] = {}
        for cid, k in start_key.items():
            self._ctx_tsafe.setdefault(merged[k].id, []).append(tsafe_cid.get(cid))
        self._ctx_handoffs: dict[str, list[dict]] = {}
        for fq, c, entries, via, key in handoffs:
            ctx = merged[key]
            self._ctx_handoffs.setdefault(fq, []).append({
                "line": c.lineno, "targets": list(entries), "api": via.split(" in ")[0], "kind": ctx.handoff or ctx.kind,
                "contexts": [ctx.id], "locks": sorted(self._held_at(e.fns[fq], c)), "confidence": "type"})
        # a public function that is the body of a thread, greenlet or task (a client's connection loop) runs on that
        # context, not on the user's threads; callback entries stay, since a public stop() registered with
        # atexit is also called by users
        bodies = {x for c in out if c.kind in ("thread", "greenlet", "async-task") for x in c.entries}
        # a function a decorator starts on a process (and called by the project) never runs on a user thread
        bodies |= {g for g in self._deco_called if any(r["kind"] == "process" for r in self.deco[g])}
        bodies |= self._queue_bodies(out, bodies)
        callers = sorted(q for q, fn in e.fns.items() if self._public(fn) and q not in bodies)
        # a public function that returns an awaitable of a project class (``Logger.complete`` returns an
        # ``AwaitableCompleter``): the user's code may await it, which runs its ``__await__`` on the caller's
        # thread
        awaits = {g for q in callers for t in e.ret_types.get(q, ()) if t in e.classes
                  for g in [e.lookup(t, "__await__")] if g and g not in bodies}
        callers = sorted(set(callers) | awaits)
        out.append(Context(id="caller", kind="caller", model="threads", entries=callers,
                           evidence=["every public function and method: the user's threads may call it"],
                           note="whether one object is shared between caller threads is not known statically"))
        return out

    def _queue_bodies(self, out: list[Context], bodies: set) -> set:
        """The methods a queue drain dispatches (``_queue_dispatch``) are a thread's work, like a thread's
        body, when a thread context reaches the drain and the caller context (its entries less ``bodies``) does
        not: they run on the worker threads, not on the user's threads, so they are no caller entries. (The
        collection dispatch is deliberately not here: dropping the caller entries of the listener methods a
        thread-only site dispatches turned a listener-held state from GIL-reachable to unreachable, which
        would hide a real race.)"""
        qd = getattr(self, "queue_dispatch", [])
        thr = [c for c in out if c.kind == "thread"]
        if not qd or not thr:
            return set()
        treach: set[str] = set()
        for c in thr:
            treach |= set(self.closure(c)[0])
        probe = sorted(q for q, fn in self.e.fns.items() if self._public(fn) and q not in bodies)
        creach = set(self.closure(Context("caller", "caller", "threads", probe, []))[0])
        out_ = set()
        for r in qd:
            if r["drain"] in treach and r["drain"] not in creach:
                out_ |= set(r["targets"])
        self._queue_handed = out_
        return out_

    def _thread_loops(self, ctxs: list[Context]) -> None:
        """A thread whose work is one asyncio event loop. A thread context follows the coroutine it
        hands to ``asyncio.run`` and the callbacks a server on that loop dispatches (``closure``). Then:
        (1) the async-task context ``asyncio.run`` started is dropped when every function that starts it is reached
        by thread contexts only (its work is theirs; the context note says so); (2) a library loop context
        (``loop:<key>``, ``call_soon_threadsafe`` ...) whose key every store binds to ``asyncio.get_running_loop()`` /
        ``asyncio.get_event_loop()`` in code only such threads reach is that thread's loop: its callbacks join the
        thread's entries; (3) an async task started (``create_task`` ...) only in code that one such thread alone
        reaches runs on that thread's loop (``_task_thread``): pairs among the thread and its tasks only are judged
        by the one-loop rules, a pair with any other context by the thread rules."""
        e = self.e
        self._task_thread: dict[str, str] = {}
        thr = [c for c in ctxs if c.kind == "thread" and c.id in self.closures]
        if not thr or not any(fn.run_args or fn.loop_cbs or fn.loop_runs for fn in e.fns.values()):
            return
        reach = {c.id: set(self.closures[c.id][0]) for c in ctxs if c.id in self.closures}

        def owners(q: str, skip=()) -> list[str] | None:
            """The thread contexts reaching ``q`` when only thread contexts (besides ``skip``) reach it."""
            ts, other = [], False
            for c in ctxs:
                if c.id in skip or q not in reach.get(c.id, ()):
                    continue
                if c.kind == "thread":
                    ts.append(c.id)
                else:
                    other = True
            return None if other or not ts else sorted(ts)

        by_id = {c.id: c for c in ctxs}
        starts = getattr(self, "_ctx_starts", {})
        drop: dict[str, list[str]] = {}
        loops: dict[str, set] = {}                 # thread id -> "asyncio.run at file:line"
        for x in ctxs:                             # (1) the loops ``asyncio.run`` starts on threads
            st = starts.get(x.id, [])
            if x.kind != "async-task" or not st or any(api != "asyncio.run" for _, api, _ in st):
                continue
            tids: set[str] = set()
            for fq, api, where in st:
                o = owners(fq, {x.id}) if fq else None
                o = [t for t in (o or []) if set(x.entries) <= reach[t]]
                if not o:
                    tids = set()
                    break
                tids |= set(o)
                for t in o:
                    loops.setdefault(t, set()).add(f"asyncio.run at {where}")
            if tids:
                drop[x.id] = sorted(tids)
            else:
                for t in list(loops):
                    loops[t] = {w for w in loops[t] if not any(w.endswith(f" at {wh}") for _, _, wh in st)}
                    if not loops[t]:
                        del loops[t]
        gone_ids = set(drop)
        run_keys: dict[str, set] = {}              # loop key -> the threads that run it (run_forever ...)
        for fn in e.fns.values():
            for k, line, api in fn.loop_runs:
                o = owners(fn.q, gone_ids)
                if not o:
                    continue
                run_keys.setdefault(k, set()).update(o)
                for t in o:
                    loops.setdefault(t, set()).add(f"{api}() at {fn.f.rel}:{line}")
        for x in ctxs:                             # (3) tasks started only on one such thread's loop
            st = starts.get(x.id, [])
            if x.kind != "async-task" or x.id in drop or not st:
                continue
            tids = set()
            for fq, api, where in st:
                o = owners(fq, gone_ids | {x.id}) if fq else None
                if not o or len(o) != 1 or o[0] not in loops:
                    tids = set()
                    break
                tids |= set(o)
            if len(tids) == 1:
                t = next(iter(tids))
                self._task_thread[x.id] = t
                x.note = ((x.note + "; ") if x.note else "") + f"an asyncio task on the event loop the thread {t} runs"
        # library loop contexts bound to such a thread's running loop
        merged: dict[str, list[str]] = {}
        tsafe_merged: set[str] = set()
        for x in ctxs:                             # coroutines handed to a loop a thread runs
            ks = self._ctx_tsafe.get(x.id) if hasattr(self, "_ctx_tsafe") else None
            if x.kind != "async-task" or x.id in drop or x.id in self._task_thread or not x.entries or not ks \
                    or not all(k in run_keys for k in ks):
                continue
            merged[x.id] = sorted(set().union(*(run_keys[k] for k in ks)))
            tsafe_merged.add(x.id)
        for lc in ctxs:
            if lc.handoff != "loop" or lc.model != "asyncio" or not lc.id.startswith("loop:"):
                continue
            key = lc.id[len("loop:"):]
            if key in run_keys:                    # the loop a thread runs (``self.loop.run_forever()``)
                merged[lc.id] = sorted(run_keys[key])
                continue
            vals = []
            for fn in e.fns.values():
                for t, v, _ in fn.attr_assigns:
                    if v is not None and key in e.container_keys(t, fn):
                        vals.append((v, fn))
            tids: set[str] = set()
            ok = bool(vals)
            for v, fn in vals:
                if isinstance(v, ast.Constant) and v.value is None:
                    continue
                if not (isinstance(v, ast.Call) and e.ext_name(v.func, fn) in (
                        "asyncio.get_running_loop", "asyncio.get_event_loop")):
                    ok = False
                    break
                o = owners(fn.q, gone_ids | {lc.id})
                o = [t for t in (o or []) if t in loops]
                if not o:
                    ok = False
                    break
                tids |= set(o)
            if ok and tids:
                merged[lc.id] = sorted(tids)
        if not drop and not merged and not self._task_thread:
            return
        for xid, tids in sorted(drop.items()):
            for t in tids:
                tc = by_id[t]
                tc.note = ((tc.note + "; ") if tc.note else "") + \
                    (f"runs an asyncio event loop on this thread ({', '.join(sorted(loops.get(t, ())))}): its "
                     f"coroutine {', '.join(by_id[xid].entries)} and the callbacks the loop dispatches run here")
        for lid, tids in sorted(merged.items()):
            for t in tids:
                tc = by_id[t]
                tc.entries = sorted(set(tc.entries) | set(by_id[lid].entries))
                tc.evidence = list(tc.evidence) + [ev for ev in by_id[lid].evidence if ev not in tc.evidence]
                tc.note = ((tc.note + "; ") if tc.note else "") + (
                    f"the coroutines handed to its loop by run_coroutine_threadsafe ({lid}) run on this thread"
                    if lid in tsafe_merged else f"the callbacks handed to {lid} run on this thread (its running loop)")
        gone = {**drop, **merged}
        ctxs[:] = [c for c in ctxs if c.id not in gone]
        for cid in gone:
            self.closures.pop(cid, None)
        for t in sorted({t for ts in merged.values() for t in ts}):
            self.closures[t] = self.closure(by_id[t])
        remap = {k: v for k, v in gone.items()}
        for k, v in list(self._start_ctx.items()):
            if v in remap:
                self._start_ctx[k] = remap[v][0]
        for hs in getattr(self, "_ctx_handoffs", {}).values():
            for h in hs:
                h["contexts"] = sorted({y for x in h["contexts"] for y in remap.get(x, [x])})
        self._thread_loop_gone = gone

    def _queue_handoffs(self, ctxs: list[Context]) -> None:
        """Each call site that puts an object on a drained queue (``_queue_dispatch``) hands the methods the
        drain calls to the contexts that run the drain (``handoffs``, kind "queue")."""
        for r in getattr(self, "queue_dispatch", []):
            cs = sorted(c.id for c in ctxs if r["drain"] in self.closures.get(c.id, ({}, {}))[0])
            if not cs:
                continue
            for fq, line in r["sites"]:
                mine = self._ctx_handoffs.setdefault(fq, [])
                h = {"line": line, "targets": list(r["targets"]), "api": f"queue {', '.join(r['slots'])}",
                     "kind": "queue", "contexts": cs,
                     "locks": sorted(self.held_lines(fq).get(line, frozenset())), "confidence": r["confidence"]}
                if h not in mine:
                    mine.append(h)

    def _abstract(self, q: str) -> bool:
        """A method with no behaviour of its own: ``@abstractmethod``, or a body of only a docstring, ``pass``,
        ``...`` or ``raise NotImplementedError``."""
        fn = self.e.fns.get(q)
        if fn is None:
            return False
        if any(_last_name(d) == "abstractmethod" for d in fn.node.decorator_list):
            return True
        for st in fn.node.body:
            if isinstance(st, ast.Pass) or (isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant)):
                continue
            if isinstance(st, ast.Raise) and st.exc is not None and _last_name(st.exc) == "NotImplementedError":
                continue
            return False
        return True

    def _spawner_hits(self, res: _Res, spawners: dict) -> list[str]:
        """The spawners a call reaches. A virtual call whose implementations disagree (one hands its callable
        to an executor or a library event loop, another does something else, e.g. queues it on a project
        loop) is no start of that pool or loop: which implementation runs is not known statically."""
        hits = [g for g in res.targets if g in spawners]
        if any(spawners[g][4] for g in hits):
            concrete = [g for g in res.targets if not self._abstract(g)]
            if any(g not in spawners for g in concrete):
                hits = [g for g in hits if not spawners[g][4]]
        return hits

    def _factory_spawners(self, c: ast.Call, fn: _Fn, res: _Res, spawners: dict) -> tuple[list[str], str]:
        """A stored thread factory, ``self.create_thread_fc(self.__receiver_loop)``. A call of a callable
        stored on an object (``x.attr(...)``, no project callee) whose every candidate starts its argument: the
        values stored into that attribute anywhere (``self.create_thread_fc = default_create_thread``), followed
        through a parameter stored there (``override_threading(self, create_thread_fc)``) to what resolved call
        sites pass, through ``a or b`` and ``a if c else b``, are each a spawner of one kind, model and pool. Then the
        call is a start of that kind, like a call of the spawner. A stored value that is not a project function (a
        lambda, a ``partial``, a call's result, a library callable) or a candidate that is no spawner: nothing. A
        parameter no project call site passes (the user's override) adds no candidate; the note says so.
        Returns (the candidate spawners, note)."""
        if res.targets or not isinstance(c.func, ast.Attribute):
            return [], ""
        e = self.e
        keys = [k for k in e.state_keys(c.func, fn)[0] if not k.startswith("?")]
        if not keys:
            return [], ""
        key = tuple(keys)
        cache = self.__dict__.setdefault("_factory_cache", {})
        if key not in cache:
            if "_factory_sites" not in self.__dict__:
                sites: dict[str, list] = {}
                for g in e.fns.values():
                    for cc in g.call_nodes:
                        r = e.resolve_call(cc, g)
                        for t in r.targets:
                            sites.setdefault(t, []).append((g, cc, r.bound))
                self._factory_sites = sites
            sites = self._factory_sites
            unknown = object()
            cands: set = set()
            external: list[str] = []

            def values(v, g, d=0):
                if d > 4:
                    cands.add(unknown)
                elif isinstance(v, ast.Constant) and v.value is None:
                    return
                elif isinstance(v, ast.BoolOp):
                    for x in v.values:
                        values(x, g, d + 1)
                elif isinstance(v, ast.IfExp):
                    values(v.body, g, d + 1)
                    values(v.orelse, g, d + 1)
                elif isinstance(v, ast.Name) and v.id in g.params and v.id != g.self_name \
                        and e.binder(g, v.id) is g and v.id not in g.assigns and v.id not in g.other_binds:
                    ss = sites.get(g.q, [])
                    if not ss:
                        external.append(f"{g.q}({v.id})")
                    for s_, sc, bound in ss:
                        a = _param_arg(e, sc, g.q, v.id, bound, s_)
                        if a is not None:
                            values(a, s_, d + 1)
                        elif not any(isinstance(x, ast.Starred) for x in sc.args) \
                                and not any(k.arg is None for k in sc.keywords):
                            # omitted: the parameter's default
                            a_ = g.node.args
                            pos = [x.arg for x in a_.posonlyargs + a_.args]
                            dflt = None
                            if v.id in pos and pos.index(v.id) - (len(pos) - len(a_.defaults)) >= 0:
                                dflt = a_.defaults[pos.index(v.id) - (len(pos) - len(a_.defaults))]
                            for x, dv in zip(a_.kwonlyargs, a_.kw_defaults):
                                if x.arg == v.id:
                                    dflt = dv
                            if dflt is None:
                                cands.add(unknown)
                            else:
                                values(dflt, g, d + 1)
                        else:
                            cands.add(unknown)
                elif isinstance(v, (ast.Name, ast.Attribute)):
                    refs = e.func_refs(v, g)
                    if not refs and isinstance(v, ast.Name) and e.binder(g, v.id) is None:
                        refs = self._star_func(v.id, g)        # ``from pkg.utils import *``
                    if refs:
                        cands.update(refs)
                    else:
                        cands.add(unknown)
                else:
                    cands.add(unknown)
            found = False
            for g in e.fns.values():
                for t, v, _ in g.attr_assigns:
                    if v is not None and set(e.state_keys(t, g)[0]) & set(keys):
                        found = True
                        values(v, g)
            cache[key] = (None if not found or unknown in cands else sorted(cands), sorted(set(external)))
        cands, external = cache[key]
        if not cands or any(g not in spawners for g in cands):
            return [], ""
        if len({spawners[g][2:] for g in cands}) != 1:
            return [], ""
        note = (f"started through the callable stored in {keys[0]}: every candidate the code stores there "
                f"({', '.join(cands)}) starts its argument")
        if external:
            note += f"; a value the user passes ({', '.join(external)}) is assumed to do the same"
        return list(cands), note

    def _class_bindings(self) -> dict[tuple, tuple]:
        """(class, attribute) -> what a class-body binding of a callable holds: ("lib", name) for a library
        callable (``_start_task = threading.Thread``), ("func", q, static) for a project function (``staticmethod(f)``
        or a bare ``f``, which an instance call binds ``self`` to), ("other",) for anything else. Unwraps
        ``staticmethod(...)``; ``None`` binds nothing."""
        if "_cls_bindings" in self.__dict__:
            return self._cls_bindings
        e = self.e
        out: dict[tuple, tuple] = {}
        for cq, cl in e.classes.items():
            for name, v in _class_body_values(cl.node):
                if isinstance(v, ast.Constant) and v.value is None:
                    continue
                static = False
                if isinstance(v, ast.Call) and _last_name(v.func) == "staticmethod" and len(v.args) == 1 \
                        and not v.keywords:
                    v, static = v.args[0], True
                r = e.expr_ref(v, None, cl.f) if isinstance(v, (ast.Name, ast.Attribute)) else None
                if r and r[0] in ("ext", "builtin"):
                    out[(cq, name)] = ("lib", r[1])
                elif r and r[0] == "func" and r[1] in e.fns and e.fns[r[1]].cls is None:
                    out[(cq, name)] = ("func", r[1], static)
                else:
                    out[(cq, name)] = ("other",)
        self._cls_bindings = out
        return out

    def _class_spawners(self, spawners: dict) -> bool:
        """Enter each class-body binding that starts its callers' ``target=`` into ``spawners`` under the key
        ``<class>.<attribute>``: ``threading.Thread`` itself, or a project spawner function (its target's position
        moved by one when an instance call binds ``self`` to a bare function). True when something was added."""
        added = False
        for (cq, name), b in self._class_bindings().items():
            key = f"{cq}.{name}"
            if key in spawners or key in self.e.fns:
                continue
            sp = None
            if b[0] == "lib" and b[1] == "threading.Thread":
                sp = (1, "target", "thread", "threads", None)
            elif b[0] == "func" and b[1] in spawners and not spawners[b[1]][4]:
                i = spawners[b[1]][0]
                if not b[2]:
                    i = i - 1 if i else None
                sp = (i,) + spawners[b[1]][1:]
            if sp is not None:
                spawners[key] = sp
                added = True
        return added

    def _class_factory_spawners(self, c: ast.Call, fn: _Fn, res: _Res, spawners: dict) -> tuple[list[str], str]:
        """Class-bound factories (a ``_SpawnerBase`` family). A call ``x.attr(...)`` with no project callee, where
        ``x`` is typed as a project class, no code stores ``x.attr`` on an instance, and classes of ``x``'s family
        (its bases and subclasses) bind ``attr`` in their bodies: each binding is its own subclass's, so each that
        starts its argument (``_class_spawners``) is a start of its kind, and a binding that starts nothing adds
        nothing. Returns (the ``<class>.<attribute>`` spawner keys, note)."""
        if res.targets or not isinstance(c.func, ast.Attribute):
            return [], ""
        e = self.e
        attr = c.func.attr
        recv = {t for t in e.types(c.func.value, fn) if t in e.classes}
        if not recv:
            return [], ""
        if "_inst_stored" not in self.__dict__:
            self._inst_stored = {t.attr for g in e.fns.values() for t, v, _ in g.attr_assigns
                                 if isinstance(t, ast.Attribute)}
        if attr in self._inst_stored:
            return [], ""                          # an instance value may override the class's: the stored-factory rule only
        fam: set[str] = set()
        for t in recv:
            fam |= set(e.mro(t)) | e.subclasses(t)
        binds = self._class_bindings()
        hits = sorted(f"{k}.{attr}" for k in fam if (k, attr) in binds and f"{k}.{attr}" in spawners)
        if not hits:
            return [], ""
        note = (f"started through the class attribute {attr!r}: " + ", ".join(hits) + " bind"
                + ("s" if len(hits) == 1 else "") + " a callable that starts its argument (each class its own)")
        return hits, note

    def _star_func(self, name: str, fn: _Fn) -> list[str]:
        """The project function ``name`` names in ``fn``'s module through a star import of a project module
        (``from pkg.utils import *``) that binds it (and lists it in a literal ``__all__``, when it has one). The
        call graph does not read star imports; only the stored-factory rule asks."""
        e = self.e
        f = fn.f
        if name in f.names:
            return []
        for n in f.tree.body if isinstance(f.tree, ast.Module) else []:
            for x in ast.walk(n):
                if not (isinstance(x, ast.ImportFrom) and any(a.name == "*" for a in x.names)):
                    continue
                base = x.module or ""
                if x.level:
                    parts = f.dotted.split(".") if f.is_pkg else f.dotted.split(".")[:-1]
                    up = parts[:len(parts) - (x.level - 1)] if x.level > 1 else parts
                    base = ".".join(up + ([base] if base else []))
                rel = e.dotted_rel.get(base)
                f2 = e.files.get(rel) if rel else None
                if f2 is None or name not in f2.names:
                    continue
                alls = [v for v in f2.module_assigns.get("__all__", []) if v is not None]
                if alls and not any(isinstance(v, (ast.List, ast.Tuple)) and any(
                        isinstance(el, ast.Constant) and el.value == name for el in v.elts) for v in alls):
                    continue
                r = e._follow(f2.names[name])
                if r and r[0] == "func" and r[1] in e.fns:
                    return [r[1]]
        return []

    def _pool_workers(self, key: str) -> int | None:
        """``max_workers`` of the executor stored in ``key`` when every value stored there is an executor built
        with one literal value; None otherwise (unknown: maybe several)."""
        e = self.e
        vals = []
        for fn in e.fns.values():
            for t, v, _ in fn.attr_assigns:
                if v is not None and key in e.container_keys(t, fn):
                    vals.append(v)
            for name, vs in fn.assigns.items():
                if f"{fn.q}.{name}" == key:
                    vals += vs
        for f in e.files.values():
            for name, vs in f.module_assigns.items():
                if f"{f.dotted}.{name}" == key:
                    vals += [v for v in vs if v is not None]
        got = set()
        for v in vals:
            if isinstance(v, ast.Constant) and v.value is None:
                continue
            if not isinstance(v, ast.Call):
                return None
            w = next((k.value for k in v.keywords if k.arg == "max_workers"), v.args[0] if v.args else None)
            if not (isinstance(w, ast.Constant) and isinstance(w.value, int)):
                return None
            got.add(w.value)
        return got.pop() if len(got) == 1 else None

    def _spawn_arg(self, c: ast.Call, sp: tuple):
        i, name = sp[0], sp[1]
        for k in c.keywords:
            if k.arg == name:
                return k.value
        if i is not None and i < len(c.args) and not isinstance(c.args[i], ast.Starred):
            return c.args[i]
        return None

    # -- decorators that start the function they decorate --------------------------------
    # The values of a small evaluator over function objects, read statically: ("fn", q, env) a project function (a
    # nested one with the enclosing frames' bindings), ("tgt",) the decorated function, ("args",) / ("kwargs",) the
    # positional / keyword arguments of a call of the decorated name, ("tuple", [value lists] | None), ("lambda",
    # node, scope, env). Nothing is run.
    _DV_TGT, _DV_ARGS, _DV_KWARGS = ("tgt",), ("args",), ("kwargs",)
    _DV_DEPTH, _DV_WIDTH = 8, 8
    _DV_SKIP = {"property", "staticmethod", "classmethod", "cached_property", "abstractmethod", "wraps",
                "contextmanager", "asynccontextmanager", "overload", "setter", "deleter", "getter", "lru_cache",
                "cache", "dataclass", "total_ordering", "singledispatch", "coroutine"}

    @staticmethod
    def _dv_add(out: list, vals) -> None:
        for v in vals:
            if len(out) >= _Analysis._DV_WIDTH:
                return
            if not any(v is x or (v[0] != "fn" and v == x) or (v[0] == "fn" and x[0] == "fn" and v[1] == x[1]
                                                                 and v[2] is x[2]) for x in out):
                out.append(v)

    def _dv_eval(self, x, fn, f, env: dict, depth: int) -> list:
        """The values expression ``x`` (written in ``fn``, or at module level of ``f`` when ``fn`` is None) may have;
        a call is applied (its returns), never run for its starts."""
        e = self.e
        if x is None or depth > self._DV_DEPTH:
            return []
        if isinstance(x, ast.Name):
            if x.id in env:
                return list(env[x.id])
            nd = e.nested_def(fn, x.id) if fn is not None else None
            if nd and nd[0] == "func":
                return [("fn", nd[1], env)]
            if fn is not None and e.binder(fn, x.id) is not None:
                return []
            r = e.expr_ref(x, fn, f)
            if r and r[0] == "module":
                r = self._dv_pkg_binding(x.id, fn, f) or r
            return [("fn", r[1], {})] if r and r[0] == "func" and r[1] in e.fns else []
        if isinstance(x, ast.Attribute):
            if isinstance(x.value, ast.Name) and x.value.id in env:
                return []
            r = e.expr_ref(x, fn, f)
            return [("fn", r[1], {})] if r and r[0] == "func" and r[1] in e.fns else []
        if isinstance(x, ast.Call):
            out: list = []
            for cv in self._dv_eval(x.func, fn, f, env, depth + 1):
                if cv[0] == "fn":
                    a, rest, k = self._dv_call_args(x, fn, f, env, depth)
                    self._dv_add(out, self._dv_apply(cv[1], cv[2], a, rest, k, depth + 1, None, (), None))
            return out
        if isinstance(x, ast.Subscript):
            i = x.slice
            if isinstance(i, ast.Constant) and isinstance(i.value, int):
                out = []
                for v in self._dv_eval(x.value, fn, f, env, depth + 1):
                    if v[0] == "tuple" and v[1] is not None and 0 <= i.value < len(v[1]):
                        self._dv_add(out, v[1][i.value])
                return out
            return []
        if isinstance(x, (ast.Tuple, ast.List)) and not any(isinstance(y, ast.Starred) for y in x.elts):
            return [("tuple", [self._dv_eval(y, fn, f, env, depth + 1) for y in x.elts])]
        if isinstance(x, ast.IfExp):
            out = []
            self._dv_add(out, self._dv_eval(x.body, fn, f, env, depth + 1))
            self._dv_add(out, self._dv_eval(x.orelse, fn, f, env, depth + 1))
            return out
        if isinstance(x, ast.BoolOp):
            out = []
            for y in x.values:
                self._dv_add(out, self._dv_eval(y, fn, f, env, depth + 1))
            return out
        if isinstance(x, ast.Lambda):
            return [("lambda", x, fn, env)]
        return []

    def _dv_pkg_binding(self, name: str, fn, f):
        """``from pkg import spawn`` where ``pkg/spawn.py`` exists AND ``pkg/__init__.py`` binds ``spawn`` (``from .spawn
        import spawn``): Python returns the package's attribute, which the ``__init__`` binding has replaced, so the
        name is that function (``from ..thread import spawn as spawn_thread``). The code index reads it
        as the submodule; only this evaluator corrects it."""
        e = self.e
        t = None
        g = fn
        while g is not None and t is None:
            t = g.imports.get(name)
            g = e.fns.get(g.outer) if g.outer else None
        if t is None and f is not None:
            t = f.names.get(name)
        if not t or t[0] != "from":
            return None
        base, attr = t[1]
        rel = e.dotted_rel.get(base)
        if rel is None or rel not in e.files:
            return None
        inner = e.files[rel].names.get(attr)
        if not inner or inner[0] == "import":
            return None
        r = e._follow(inner)
        return r if r and r[0] == "func" else None

    def _dv_call_args(self, c: ast.Call, fn, f, env: dict, depth: int) -> tuple[list, list | None, dict]:
        """(the positional argument values, the values of a starred tail the evaluator cannot spread or None, the
        keyword values; ``**`` of the decorated call's keywords under the key None)."""
        args: list = []
        rest = None
        for a in c.args:
            if isinstance(a, ast.Starred):
                vs = self._dv_eval(a.value, fn, f, env, depth + 1)
                if len(vs) == 1 and vs[0][0] == "tuple" and vs[0][1] is not None and rest is None:
                    args.extend(vs[0][1])
                    continue
                rest = vs or [("tuple", None)]
                break
            if rest is None:
                args.append(self._dv_eval(a, fn, f, env, depth + 1))
        kws: dict = {}
        for k in c.keywords:
            v = self._dv_eval(k.value, fn, f, env, depth + 1)
            if k.arg is None:
                kws.setdefault(None, [])
                self._dv_add(kws[None], v)
            else:
                kws[k.arg] = v
        return args, rest, kws

    def _dv_apply(self, q: str, cenv: dict, args, rest, kws, depth: int, out: list | None, stack: tuple,
                  origin) -> list:
        """Apply project function ``q`` (closure bindings ``cenv``) to argument values; returns its return values.
        ``args`` None: a call of the decorated name (arguments unknown: ``*args`` is ("args",), ``**kwargs``
        ("kwargs",)). With ``out``, the call is run: every start of the decorated function found in its body, or in
        the project functions it calls with the values bound, is appended (``origin``: the call in the outermost
        frame that led to it)."""
        e = self.e
        g = e.fns.get(q)
        if g is None or depth > self._DV_DEPTH or stack.count(q) >= 2:
            return []
        stack = stack + (q,)
        a_ = g.node.args
        var = a_.vararg.arg if a_.vararg is not None else None
        kwv = a_.kwarg.arg if a_.kwarg is not None else None
        frame = dict(cenv)
        for p in g.params:
            frame[p] = []
        pos = list(g.positional)
        if g.self_name is not None and g.kind != "staticmethod" and pos:
            pos = pos[1:]
        if args is None:
            if var:
                frame[var] = [self._DV_ARGS]
            if kwv:
                frame[kwv] = [self._DV_KWARGS]
        else:
            for i, p in enumerate(pos):
                if i < len(args):
                    frame[p] = list(args[i])
            if var:
                frame[var] = list(rest) if rest is not None else [("tuple", list(args[len(pos):]))]
            for k, v in kws.items():
                if k is None:
                    if kwv and self._DV_KWARGS in v:
                        frame[kwv] = [self._DV_KWARGS]
                elif k in g.params and k not in (var, kwv):
                    frame[k] = list(v)
        own = sorted((n for n in _own_nodes(g.node)), key=lambda n: (getattr(n, "lineno", 0),
                                                                      getattr(n, "col_offset", 0)))
        f = g.f
        for n in own:                              # locals, in order: ``target = function``
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                name = n.targets[0].id
                vals = list(frame.get(name, []))
                self._dv_add(vals, self._dv_eval(n.value, g, f, frame, depth + 1))
                frame[name] = vals
        ret: list = []
        for n in own:
            if isinstance(n, ast.Return) and n.value is not None:
                self._dv_add(ret, self._dv_eval(n.value, g, f, frame, depth + 1))
        if out is None:
            return ret
        for n in own:
            if not isinstance(n, ast.Call):
                continue
            o = origin or (g, n, frame)
            if self._dv_proc_call(n, g):
                t = next((k.value for k in n.keywords if k.arg == "target"),
                         n.args[1] if len(n.args) > 1 and not isinstance(n.args[1], ast.Starred) else None)
                if t is not None and self._dv_runs(t, g, f, frame, depth):
                    ak = next((k.value for k in n.keywords if k.arg == "args"), None)
                    out.append({"kind": "process", "model": "processes", "api": _text(n.func), "in": g.q,
                                "pcall": n, "origin": o, "args": ak is not None and self._DV_ARGS in
                                self._dv_eval(ak, g, f, frame, depth + 1)})
                continue
            for cv in self._dv_eval(n.func, g, f, frame, depth + 1):
                if cv[0] != "fn":
                    continue
                a2, r2, k2 = self._dv_call_args(n, g, f, frame, depth)
                sp = self.spawners.get(cv[1])
                if sp is not None:
                    i, pname, kind, model = sp[0], sp[1], sp[2], sp[3]
                    v = k2.get(pname) or (a2[i] if i is not None and i < len(a2) else [])
                    if self._DV_TGT in v:
                        out.append({"kind": kind, "model": model, "api": f"{cv[1]}()", "in": g.q, "origin": o})
                    continue
                self._dv_apply(cv[1], cv[2], a2, r2, k2, depth + 1, out, stack, o)
        for kind, model, targets, c, via, note in g.starts:
            if self._dv_runs(targets[0], g, f, frame, depth):
                out.append({"kind": kind, "model": model, "api": via, "in": g.q, "origin": origin or (g, c, frame)})
        return ret

    def _dv_proc_call(self, n: ast.Call, g: _Fn) -> bool:
        """``multiprocessing.Process(...)`` or ``<context>.Process(...)``: process_sharing decides whether it starts
        a process; here it only marks where the decorated function would be the target."""
        en = self.e.ext_name(n.func, g)
        return en in ("multiprocessing.Process", "multiprocessing.context.Process", "multiprocessing.process.Process") \
            or (not en and isinstance(n.func, ast.Attribute) and n.func.attr == "Process")

    def _dv_runs(self, t, g: _Fn, f, frame: dict, depth: int) -> bool:
        """Target expression ``t`` runs the decorated function: it is it, a ``partial`` of it, or a lambda or nested
        function whose own body calls it."""
        if isinstance(t, ast.Call) and _last_name(t.func) == "partial" and t.args:
            t = t.args[0]
        for v in self._dv_eval(t, g, f, frame, depth + 1):
            if v is self._DV_TGT or v == self._DV_TGT:
                return True
            if v[0] == "lambda":
                if any(isinstance(n, ast.Call) and self._DV_TGT in self._dv_eval(n.func, v[2], f, v[3], depth + 1)
                       for n in ast.walk(v[1].body)):
                    return True
            elif v[0] == "fn" and v[2] and v[1] in self.e.fns:
                h = self.e.fns[v[1]]
                env = dict(v[2])
                for p in h.params:
                    env[p] = []
                if any(isinstance(n, ast.Call) and self._DV_TGT in self._dv_eval(n.func, h, h.f, env, depth + 1)
                       for n in _own_nodes(h.node)):
                    return True
        return False

    def _deco_starts(self) -> dict[str, list[dict]]:
        """Decorator starts (``@thread.spawn(daemon=True, name='task_scheduler') def
        task_scheduler_loop(context)``). A decorated function whose decorator returns a wrapper that, called, starts a
        thread or a process running the function: per function, the starts found ({"kind", "model", "api", "in",
        "origin", and for a process "pcall" / "args"}). The decorator expression is evaluated (a call is applied to
        its arguments; a decorator factory's result is applied to the function), then the wrapper it returns is run
        with unknown arguments: a ``threading.Thread(target=...)`` (or another thread start the walk records), a
        project spawner, or a ``Process(target=...)`` whose target is the function (a closure variable bound to it, a
        ``partial`` of it, or a lambda or nested function calling it) is a start, found also in project functions the
        wrapper calls with it (``launcher(function, ...)`` where ``launcher`` was bound to ``launch_thread``),
        through parameters, closures, ``*args`` tuples and locals, up to eight calls deep."""
        e = self.e
        out: dict[str, list[dict]] = {}
        for q in sorted(e.fns):
            fn = e.fns[q]
            if not fn.node.decorator_list:
                continue
            scope = e.fns.get(fn.outer) if fn.outer else None
            for d in fn.node.decorator_list:
                if _last_name(d.func if isinstance(d, ast.Call) else d) in self._DV_SKIP:
                    continue
                recs: list[dict] = []
                for dv in self._dv_eval(d, scope, fn.f, {}, 0):
                    if dv[0] != "fn":
                        continue
                    for wv in self._dv_apply(dv[1], dv[2], [[self._DV_TGT]], None, {}, 1, None, (), None):
                        if wv[0] == "fn":
                            self._dv_apply(wv[1], wv[2], None, None, {}, 1, recs, (), None)
                for r in recs:
                    r["decorator"] = "@" + _text(d)
                if recs:
                    out.setdefault(q, []).extend(recs)
        return out

    def _public(self, fn: _Fn) -> bool:
        if fn.outer is not None or "#" in fn.q:
            return False
        name = fn.node.name
        dunder = name.startswith("__") and name.endswith("__")
        if name.startswith("_") and not dunder:
            return False
        if fn.cls and self.e.classes[fn.cls].node.name.startswith("_"):
            return False
        return True

    # -- closure ----------------------------------------------------------------------------
    def _calls_of(self, q: str, runs: bool, ctx: Context | None = None) -> list:
        """``fn.calls``, and in a thread context the callbacks a server on the thread's running asyncio loop
        dispatches (``asyncio.start_server(cb)``): a call edge with the locks held where the server was started
        (status "loopcb:<api>"; ``cb`` runs as its own task on that loop, on that thread). In a thread context
        whose entry ``q`` is, the callables its starts pass in ``args``/``kwargs`` and ``q`` calls through the
        parameter that receives them (``_thread_arg_calls``)."""
        fn = self.e.fns[q]
        extra = self._thread_arg_calls(q, ctx) if runs and ctx is not None and q in ctx.entries else []
        if (not runs or not fn.loop_cbs) and not extra:
            return fn.calls
        out = fn.calls + extra
        if runs and fn.loop_cbs:
            out = out + [(refs, line, frozenset(), f"loopcb:{api}", f"{api}(<callback>)", None)
                         for refs, line, held, api in fn.loop_cbs]
        return out

    def _thread_arg_map(self) -> dict[str, dict[str, set]]:
        """Callables handed to a thread through its arguments (a queue feeder: ``threading.Thread(target=Queue._feed, args=(...,
        self._on_queue_feeder_error, ...))``, and ``_feed`` calls ``onerror(e, obj)``): per thread target, its
        parameters -> the project callables a ``threading.Thread`` / ``Thread.__init__`` / ``threading.Timer`` /
        ``start_new_thread`` start passes them in a literal ``args`` tuple or ``kwargs`` dict (a bound method, a
        function, a ``partial``; virtual dispatch as for any callback). Built once."""
        got = getattr(self, "_targ_map", None)
        if got is not None:
            return got
        e = self.e
        out: dict[str, dict[str, set]] = {}
        for fn in e.fns.values():
            for kind, _model, targets, c, _via, _note in fn.starts:
                if kind != "thread" or not isinstance(c, ast.Call):
                    continue
                en = e.ext_name(c.func, fn)
                if en in ("threading.Thread", "threading.Thread.__init__") or _last_name(c.func) == "__init__":
                    off = 1 if en == "threading.Thread.__init__" else 0
                    args_e = next((k.value for k in c.keywords if k.arg == "args"),
                                  c.args[3 + off] if len(c.args) > 3 + off else None)
                    kw_e = next((k.value for k in c.keywords if k.arg == "kwargs"),
                                c.args[4 + off] if len(c.args) > 4 + off else None)
                elif en == "threading.Timer":
                    args_e = next((k.value for k in c.keywords if k.arg == "args"),
                                  c.args[2] if len(c.args) > 2 else None)
                    kw_e = next((k.value for k in c.keywords if k.arg == "kwargs"),
                                c.args[3] if len(c.args) > 3 else None)
                elif en.endswith("start_new_thread") or en == "_thread.start_new":
                    args_e = c.args[1] if len(c.args) > 1 else None
                    kw_e = c.args[2] if len(c.args) > 2 else None
                else:
                    continue
                pos = list(args_e.elts) if isinstance(args_e, (ast.Tuple, ast.List)) else []
                kws = ({k.value: v for k, v in zip(kw_e.keys, kw_e.values) if isinstance(k, ast.Constant)
                        and isinstance(k.value, str)} if isinstance(kw_e, ast.Dict) else {})
                if not pos and not kws:
                    continue
                for t in targets:
                    for g in e.func_refs(t, fn):
                        gf = e.fns.get(g)
                        if gf is None:
                            continue
                        params = list(gf.positional)
                        bound = isinstance(t, ast.Attribute) and gf.kind in ("method", "property", "setter",
                                                                              "classmethod") \
                            and not e.class_object(t.value, fn)
                        if (bound or gf.kind == "classmethod") and params:
                            params = params[1:]
                        slots: list[tuple[str, object]] = []
                        for i, a in enumerate(pos):
                            if isinstance(a, ast.Starred) or i >= len(params):
                                break
                            slots.append((params[i], a))
                        slots += [(k, v) for k, v in kws.items() if k in gf.params]
                        for p, a in slots:
                            refs = e.func_refs(a, fn)
                            if refs:
                                out.setdefault(g, {}).setdefault(p, set()).update(refs)
        self._targ_map = out
        return out

    def _thread_arg_calls(self, q: str, ctx: Context) -> list:
        """The call edges added in thread context ``ctx`` from its entry ``q``: each unresolved call of a
        parameter of ``q`` (``onerror(e, obj)``) that a start of ``q`` fills with project callables, to those
        callables, with the locks ``q`` holds there (status "threadarg:<parameter>")."""
        if ctx.kind != "thread" or ctx.handoff:
            return []
        m = self._thread_arg_map().get(q)
        if not m:
            return []
        fn = self.e.fns[q]
        out = []
        for targets, line, held, status, text, span in fn.calls:
            if status != "unresolved" or targets or text not in m or self.e.binder(fn, text) is not fn \
                    or text in fn.assigns:
                continue
            out.append((sorted(m[text]), line, held, f"threadarg:{text}", f"{text}(...)", None))
        return out

    def closure(self, ctx: Context, cut: frozenset = frozenset()) -> tuple[dict[str, frozenset], dict[str, tuple]]:
        """Per reachable function, the locks always held on entry in this context (the
        intersection over the call sites reached), and one parent call site for the path. ``cut``: call
        edges ``(caller, line, target)`` not followed."""
        e = self.e
        entries = set(ctx.entries)
        spawners = set(getattr(self, "spawners", {}))
        deco_cut = getattr(self, "_deco_cut", set())
        # sorted, not set order: the worklist order picks ``parent`` (the path), so it must not follow the hash seed
        entry: dict[str, frozenset] = {q: frozenset() for q in sorted(entries) if q in e.fns}
        parent: dict[str, tuple] = {}
        work = list(entry)
        # the callables an event loop drains run in the context that runs the drain; the caller context (any
        # user thread) is not the loop's thread, so it does not follow a drain (the loop's own context does)
        drains = ctx.kind != "caller" or getattr(ctx, "loop_thread", False)
        runs = ctx.kind == "thread"               # a thread runs the loop ``asyncio.run`` starts on it
        while work:
            q = work.pop()
            base = entry[q]
            task_args = e.fns[q].task_args
            run_args = e.fns[q].run_args if runs else ()
            for targets, line, held, status, text, span in self._calls_of(q, runs, ctx):
                if status.startswith("arg:") and set(status[4:].split(",")) & spawners:
                    continue                      # passed to a spawner: it runs in another context
                if span is not None and span in task_args and span not in run_args:
                    continue                      # a coroutine handed to a task start: its body runs in the task
                if not drains and status.startswith("drain:"):
                    continue
                for g in targets:
                    if g not in e.fns or (status == "proj" and g in deco_cut):
                        continue                  # a call of a decorated start runs it elsewhere
                    if cut and (q, line, g) in cut:
                        continue
                    new = base | held
                    old = entry.get(g)
                    if g in entries:
                        continue                 # an entry is also called directly: nothing held
                    nl = new if old is None else (old & new)
                    if nl != old:
                        entry[g] = nl
                        work.append(g)
                    if g not in parent:
                        parent[g] = (q, line)
        return entry, parent

    def owner_closure(self, ctx: Context, entry: dict) -> tuple[dict, dict]:
        """Owner paths. The functions ``ctx`` reaches, split by which object their receiver ``self`` is:
        nodes ``(function, owner)``, ``owner`` an owner attribute key that holds the object
        (``websockets.sync.connection.Connection.protocol``) or "?" (unknown: any object). An entry's receiver is
        unknown. A call through ``self`` (``self.m()``, ``super().m()``, a property of ``self``) keeps the
        caller's owner; one through an owner attribute (``self.protocol.m()``, ``conn.protocol.m()``, a local
        bound only to attributes) gives each of that attribute's keys; any other edge (a plain call, a callable
        passed as an argument, a drain, ``with``) gives "?". Every path from an entry reaches one node, so the
        nodes partition the paths ``closure`` joins. Per node, the locks held on entry: the intersection over
        the call sites that reach it (an entry's "?" node: none), so a lock taken only on the owner's paths
        (``Connection.send_context``'s ``protocol_mutex``) is held there. Returns (node -> entry locks, node -> (parent node, line))."""
        e = self.e
        entries = set(ctx.entries)
        spawners = set(getattr(self, "spawners", {}))
        deco_cut = getattr(self, "_deco_cut", set())
        drains = ctx.kind != "caller" or getattr(ctx, "loop_thread", False)
        runs = ctx.kind == "thread"
        # sorted, not set order: the worklist order sets the node order and ``parent`` (so runs are deterministic)
        locks: dict[tuple, frozenset] = {(q, "?"): frozenset() for q in sorted(entries) if q in entry}
        parent: dict[tuple, tuple] = {}
        work = list(locks)
        while work:
            node = work.pop()
            q, t = node
            base = locks[node]
            fn = e.fns[q]
            run_args = fn.run_args if runs else ()
            for targets, line, held, status, text, span in self._calls_of(q, runs, ctx):
                if status.startswith("arg:") and set(status[4:].split(",")) & spawners:
                    continue
                if span is not None and span in fn.task_args and span not in run_args:
                    continue                      # a coroutine handed to a task start (``closure``)
                if not drains and status.startswith("drain:"):
                    continue
                d = fn.call_recv.get(span) if status == "proj" and span is not None else None
                if isinstance(d, tuple):          # a confined iterator's object, or an unpublished one
                    nts = (d[1],) if d[0] == "fresh" or self._confined_in(ctx, d[2]) else ("?",)
                else:
                    nts = (t,) if d == "self" else tuple(sorted(d)) if d else ("?",)
                for g in targets:
                    if g not in entry or (status == "proj" and g in deco_cut):
                        continue
                    for nt in nts:
                        ng = (g, nt)
                        if nt == "?" and g in entries:
                            continue              # the entry's own node: nothing held
                        new = base | held
                        old = locks.get(ng)
                        nl = new if old is None else (old & new)
                        if nl != old:
                            locks[ng] = nl
                            work.append(ng)
                        if ng not in parent:
                            parent[ng] = (node, line)
        return locks, parent

    @staticmethod
    def _owner_of(a: _Acc, t: str) -> frozenset:
        """The owner keys of one access in a node whose receiver has owner ``t`` ("?": unknown)."""
        if a.recv == "self":
            return frozenset([t])
        return a.recv if isinstance(a.recv, frozenset) else frozenset(["?"])

    # -- happens-before at Thread.start and at join -----------------------------------------
    def _hb_sites(self, ctx_id: str):
        """The start sites of thread context ``ctx_id`` as (starting function, span of the ``.start()`` call,
        receiver key or None), or None when some start site is not a ``threading.Thread(...)`` started in its own
        function (then neither rule applies)."""
        cache = self.__dict__.setdefault("_hb_cache", {})
        if ctx_id in cache:
            return cache[ctx_id]
        e, ctx, sites = self.e, self.ctx_by_id.get(ctx_id), []
        calls = self._ctx_start_calls.get(ctx_id, [])
        if ctx is None or ctx.kind != "thread" or ctx.handoff or not calls:
            calls = []
        for fq, c, _ in calls:
            fn = e.fns.get(fq) if fq is not None else None
            if fn is None or c is None or e.ext_name(c.func, fn) != "threading.Thread":
                sites = None
                break
            parent = {id(k): n for n in _own_nodes(fn.node) for k in ast.iter_child_nodes(n)}
            up = parent.get(id(c))
            if isinstance(up, ast.Attribute) and up.attr == "start" and isinstance(parent.get(id(up)), ast.Call):
                sites.append((fq, _span(parent[id(up)]), None))
                continue
            key = None
            if isinstance(up, ast.Assign) and len(up.targets) == 1 and up.value is c:
                tg = up.targets[0]
                if isinstance(tg, ast.Name):
                    key = ("name", tg.id, fn.self_name)
                elif isinstance(tg, ast.Attribute) and isinstance(tg.value, ast.Name) and tg.value.id == fn.self_name:
                    key = ("attr", tg.attr, fn.self_name)
            starts = [n for n in _own_nodes(fn.node) if key and isinstance(n, ast.Call) and not n.args
                      and isinstance(n.func, ast.Attribute) and n.func.attr == "start" and _recv_is(n.func.value, key)]
            if len(starts) != 1:
                sites = None
                break
            sites.append((fq, _span(starts[0]), key))
        cache[ctx_id] = sites or None
        return cache[ctx_id]

    def _hb_path(self, q: str, span: tuple, header: bool | None = None):
        cache = self.__dict__.setdefault("_hb_paths", {})
        k = (q, span, header)
        if k not in cache:
            r = _stmt_path(self.e.fns[q].node.body, span)
            cache[k] = r if r is None or header is None else (r[0], header)
        return cache[k]

    def _hb_joins(self, s, fn, key) -> bool:
        """Loop rule: does statement ``s`` join ``key``'s thread -- a ``join()`` with no timeout in it, or a call
        of a method of ``fn``'s class whose own body holds one (under any condition: a known limit)?"""
        e = self.e
        for n in ast.walk(s):
            if _join_call(n, key):
                return True
            if key[0] == "attr" and fn.cls and isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) \
                    and isinstance(n.func.value, ast.Name) and n.func.value.id == fn.self_name:
                m = e.lookup(fn.cls, n.func.attr)
                g = e.fns.get(m) if m else None
                if g is not None and g.self_name and any(
                        _join_call(x, ("attr", key[1], g.self_name)) for x in _own_nodes(g.node)):
                    return True
        return False

    def _hb_loop_ok(self, fn, pc: list, level: int, key) -> bool:
        """Loop rule: from the start (statement path ``pc``) to the next iteration of the loop at ``pc[level]``,
        every path leaves the loop or passes a statement that joins the thread."""
        if key is None:
            return False

        def walk(stmts, k) -> bool:
            for i, s in enumerate(stmts):
                rest = stmts[i + 1:]
                if isinstance(s, (ast.Break, ast.Return, ast.Raise)):
                    return True
                if isinstance(s, ast.Continue):
                    return False
                if isinstance(s, ast.If):
                    return walk(s.body + rest, k) and walk(s.orelse + rest, k)
                if isinstance(s, (ast.With, ast.AsyncWith)):
                    return walk(s.body + rest, k)
                if isinstance(s, ast.Try) or type(s).__name__ == "TryStar":
                    return walk(s.body + s.orelse + s.finalbody + rest, k) and all(
                        walk(h.body + s.finalbody + rest, k) for h in s.handlers)
                if isinstance(s, (_LOOPS, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue                      # an inner loop is opaque: it may run its body no times
                if self._hb_joins(s, fn, key):
                    return True
            return ascend(k)

        def ascend(k) -> bool:
            if k - 1 == level:
                return False                      # the end of the loop's body: the next iteration, unjoined
            block, i, _ = pc[k - 1]
            parent, tag = block[i], pc[k][2]
            rest = block[i + 1:]
            if isinstance(parent, ast.Try) or type(parent).__name__ == "TryStar":
                tail = parent.finalbody + rest if tag != "finalbody" else rest
                if tag == "body":
                    return walk(parent.orelse + tail, k - 1) and all(walk(h.body + tail, k - 1) for h in parent.handlers)
                return walk(tail, k - 1)
            return walk(rest, k - 1)

        block, i, _ = pc[-1]
        return walk(block[i + 1:], len(pc) - 1)

    def _ordered(self, x, y) -> bool:
        """Raw accesses ``x`` and ``y`` cannot race because one is in a thread context and the other comes
        before that thread's every start (rule S) or after its join (rule J). See ``_stmt_path``."""
        return self._hb_one(x, y) or self._hb_one(y, x) or self._reg_one(x, y) or self._reg_one(y, x)

    def _hb_one(self, a, b) -> bool:
        sites = self._hb_sites(b[0].id)
        if not sites or a[0].id == b[0].id:
            return False
        e, q = self.e, a[2]
        fn = e.fns.get(q)
        span = getattr(a[1], "span", None)
        if fn is None or not span:
            return False
        pa = self._hb_path(q, span)
        if pa is None:
            return False
        if all(fq == q for fq, _, _ in sites):    # rule S: before every start
            ok = True
            for fq, sspan, key in sites:
                pc = self._hb_path(q, sspan)
                if pc is None:
                    ok = False
                    break
                before, common = _precedes(pa, pc)
                if not before or len(common) > 1:
                    ok = False
                    break
                if common:
                    lvl = common[0]
                    if any(isinstance(pc[0][k][0][pc[0][k][1]], _LOOPS) for k in range(lvl + 1, len(pc[0]) - 1)) \
                            or not self._hb_loop_ok(fn, pc[0], lvl, key):
                        ok = False
                        break
            if ok:
                return True
        keys = {key for _, _, key in sites}
        if len(keys) != 1 or None in keys:
            return False
        kind, name, _ = next(iter(keys))
        if kind == "name":                        # a local thread: joined in its own function, before ``a``
            if any(fq != q for fq, _, _ in sites):
                return False
            fq, sspan, key = sites[0]
            pc = self._hb_path(q, sspan)
            return any(_precedes(pc, pj)[0] and not _precedes(pc, pj)[1]
                       and _precedes(pj, pa)[0] and not _precedes(pj, pa)[1]
                       for pj in (self._hb_path(q, _span(s), False) for s in _own_nodes(fn.node)
                                  if isinstance(s, ast.stmt) and _strict_join(s, key)) if pj is not None and pc)
        # rule J: an attribute-bound thread, joined in another method of the class family before ``a``
        clss = {e.fns[fq].cls for fq, _, _ in sites}
        if q in {fq for fq, _, _ in sites} or not fn.cls or not fn.self_name or len(clss) != 1 or None in clss:
            return False
        cls = next(iter(clss))
        if not (cls in e.mro(fn.cls) or fn.cls in e.mro(cls)):
            return False
        key = ("attr", name, fn.self_name)
        for s in _own_nodes(fn.node):
            if isinstance(s, ast.stmt) and _strict_join(s, key):
                pj = self._hb_path(q, _span(s), False)
                if pj is not None:
                    before, common = _precedes(pj, pa)
                    if before and not common:
                        return True
        return False

    # -- rule R: before the registration -------------------------------------------------------
    def _reg_one(self, a, b) -> bool:
        """Rule R: ``b`` (thread context T) runs only through slot edges whose callables are all stored in
        ``a``'s own function, after ``a``, with no loop around both: T's closure without those *late* edges does not
        reach ``b``'s function."""
        ctx = b[0]
        if ctx.kind != "thread" or a[0].id == ctx.id:
            return False
        q, span = a[2], getattr(a[1], "span", None)
        if q not in self.e.fns or not span:
            return False
        pa = self._hb_path(q, span)
        if pa is None:
            return False
        cut = self._late_edges(ctx, q, pa)
        if not cut:
            return False
        cache = self.__dict__.setdefault("_reg_reach", {})
        k = (ctx.id, cut)
        if k not in cache:
            cache[k] = frozenset(self.closure(ctx, cut)[0])
        return b[2] not in cache[k]

    def _late_edges(self, ctx: Context, q: str, pa) -> frozenset:
        """The slot edges ``(caller, line, target)`` in ``ctx``'s closure late for an access at statement path ``pa``
        of ``q`` (rule R)."""
        e = self.e
        stores: dict[tuple, list] = {}
        for fn, c, val, slot, refs, _, _ in self._slot_stores:
            for g in refs:
                stores.setdefault((slot, g), []).append((fn, c if c is not None else val))
        out = set()
        runs = ctx.kind == "thread"
        for p in sorted(self.closures[ctx.id][0]):
            for targets, line, _, status, _, _ in self._calls_of(p, runs, ctx):
                if not status.startswith(("drain:", "dispatch:")):
                    continue
                keys = status.split(":", 1)[1].split(",")
                for g in targets:
                    ks = [k for k in keys if g in e.slot_values.get(k, ())]
                    if ks and all(self._late(k, g, stores.get((k, g), []), q, pa) for k in ks):
                        out.add((p, line, g))
        return frozenset(out)

    def _late(self, k: str, g: str, sts: list, q: str, pa) -> bool:
        if not sts or g in self._slot_tables.get(k, ()):
            return False
        for fn, node in sts:
            if fn.q != q:
                return False
            pc = self._hb_path(q, _span(node))
            if pc is None:
                return False
            before, common = _precedes(pa, pc)
            if not before or common:
                return False
        return True

    def _confined_in(self, ctx: Context, key: str) -> bool:
        """``ctx`` is a thread context that runs once (the own-threads test) and the only context reaching a function with
        a non-construction access of the holder ``key``."""
        if ctx.kind != "thread" or self._r86_handed(ctx.id)[2]:
            return False
        cache = self.__dict__.setdefault("_conf_ctxs", {})
        if key not in cache:
            fs = {q for q, fn in self.e.fns.items() if any(a.state == key and not a.construction for a in fn.accs)}
            cache[key] = {cid for cid, (entry, _) in self.closures.items() if fs & set(entry)}
        return cache[key] == {ctx.id}

    def _pair_kind(self, x, y) -> str | None:
        """How two raw accesses may meet on one object: "hard" (owners that may hold one object; an
        unknown receiver in a thread, task or callback; an unknown on both sides), "escaped" (only through the
        caller context using an object directly, "?", while the other side's owner holds only objects the project
        builds itself; or an owner fed only by user code, a public constructor no project code calls, beside one
        holding only project-built objects: they meet only if code takes an object out of its owner; a sharing
        question, not a fact), "private" (a private owner in two contexts: an object only one context can
        reach; not a pair, named by the callers), or None (owners that never hold one object: not a pair)."""
        kind = None
        e = self.e
        private = False
        for a in x[5]:
            for b in y[5]:
                if a.startswith(_PRIVATE_OWNERS) or b.startswith(_PRIVATE_OWNERS):
                    if x[0].id != y[0].id:
                        private = True
                        continue                  # an object only one context can reach
                    # within one context the private owner reads as the unknown it was before (unaffected)
                    a, b = ("?" if a.startswith(_PRIVATE_OWNERS) else a), ("?" if b.startswith(_PRIVATE_OWNERS) else b)
                if a != "?" and b != "?":
                    if e.may_share(frozenset([a]), frozenset([b])):
                        return "hard"
                    if (e.user_fed(a) and e.obj_of(b)[0]) or (e.user_fed(b) and e.obj_of(a)[0]):
                        kind = "escaped"           # user code would have to pass one owner's object to the other
                    continue
                if a == "?" and b == "?":
                    return "hard"
                u, k = (x, b) if a == "?" else (y, a)
                if u[0].id == "caller" and not u[0].loop_thread and self.e.owned(frozenset([k])):
                    kind = "escaped"
                else:
                    return "hard"
        return kind if kind is not None else ("private" if private else None)

    @staticmethod
    def path_node(parent: dict, node: tuple) -> list[str]:
        out, seen = [], set()
        cur = node
        while cur in parent and cur not in seen:
            seen.add(cur)
            p, line = parent[cur]
            out.append(f"{p[0]}:{line}")
            cur = p
        return list(reversed(out)) + [node[0]]

    @staticmethod
    def path(parent: dict, q: str) -> list[str]:
        out, seen = [], set()
        cur = q
        while cur in parent and cur not in seen:
            seen.add(cur)
            p, line = parent[cur]
            out.append(f"{p}:{line}")
            cur = p
        return list(reversed(out)) + [q]

    def _loop_contexts(self, ctxs: list[Context]) -> list[Context]:
        """A project event loop whose draining functions no thread, task or callback context reaches runs on
        some caller thread: one context per group of drains that reach each other, kind "caller" but marked
        ``loop_thread`` (id ``loop:<class>``), so the callables handed to it are distinct from the callers."""
        e = self.e
        slots = getattr(e, "handoff_slots", {})
        reached: set[str] = set(getattr(self, "_caller_run", ()))     # a loop answered run by the caller
        for c in ctxs:
            if c.kind != "caller":
                reached |= set(self.closures[c.id][0])
        pending = sorted({q for qs in slots.values() for q in qs if q not in reached})
        if not pending:
            return []
        reach = {q: set(self.closure(Context("loop:probe", "thread", "threads", [q], []))[0]) for q in pending}
        root = {q: q for q in pending}

        def find(x):
            while root[x] != x:
                x = root[x]
            return x
        for a in pending:
            for b in pending:
                if b in reach[a] and find(a) != find(b):
                    root[find(b)] = find(a)
        groups: dict[str, list[str]] = {}
        for q in pending:
            groups.setdefault(find(q), []).append(q)
        out, used = [], {c.id for c in ctxs}
        for members in sorted(groups.values()):
            minimal = sorted(q for q in members if not any(q in reach[o] for o in members if o != q)) or members
            owner = e.fns[minimal[0]].cls or minimal[0]
            cid = f"loop:{owner}"
            while cid in used:
                cid += "'"
            used.add(cid)
            ev = [f"{e.fns[q].f.rel}:{e.fns[q].node.lineno} ({q} drains "
                  f"{', '.join(sorted(k for k, qs in slots.items() if q in qs))})" for q in sorted(members)]
            out.append(Context(
                id=cid, kind="caller", model="threads", entries=list(minimal), evidence=ev,
                note=("the loop thread: the callables handed to this event loop run where it is drained; no thread "
                      "start reaches the drain, so it runs on a caller thread, but on one thread, the loop's"),
                handoff="loop", loop_thread=True))
        return out

    def _finish_handoffs(self) -> None:
        """The contexts of the hand-offs into project event loops: those that run a drain of the slot."""
        slots = getattr(self.e, "handoff_slots", {})
        self._handoffs = {k: list(v) for k, v in getattr(self, "_ctx_handoffs", {}).items()}
        for h in getattr(self, "_loop_handoffs", []):
            drains = set(slots.get(h["slot"], ()))
            ctxs = sorted(cid for cid, (entry, _) in self.closures.items()
                          if (self.ctx_by_id[cid].kind != "caller" or self.ctx_by_id[cid].loop_thread)
                          and drains & set(entry))
            mine = self._handoffs.setdefault(h["function"], [])
            same = next((x for x in mine if x["kind"] == "loop" and x["line"] == h["line"]
                         and x["targets"] == h["targets"]), None)
            if same is not None:                  # one call into a virtual hand-off with several implementations
                same["contexts"] = sorted(set(same["contexts"]) | set(ctxs))
                same["slots"] = sorted(set(same["slots"]) | {h["slot"]})
                continue
            mine.append({"line": h["line"], "targets": h["targets"], "api": h["api"], "kind": "loop",
                         "contexts": ctxs, "locks": sorted(h["locks"]), "confidence": h["confidence"],
                         "slots": [h["slot"]]})

    def _finish_blocking(self) -> None:
        """What each blocking call waits on, when known: the thread context a ``join`` waits for (the loop's
        context when that thread runs the loop), the pool a ``shutdown(wait=True)`` or a future's ``result``
        waits for, the contexts that ``set``/``notify`` the Event or Condition a ``wait`` waits on."""
        e = self.e
        start_ctx = getattr(self, "_start_ctx", {})
        setters: dict[str, set] = {}
        for state, xs in self.raw.items():
            for ctx, a, q, locks, parent, _, _ in xs:
                if a.via in ("set", "notify", "notify_all", "notifyAll"):
                    setters.setdefault(state, set()).add(ctx.id)

        def started(v, fn, d=0) -> list[str]:
            if d > 4 or v is None:
                return []
            if isinstance(v, ast.Call) and id(v) in start_ctx:
                return [start_ctx[id(v)]]
            if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) and v.func.attr in ("start",):
                return started(v.func.value, fn, d + 1)
            out = []
            for t in e.types(v, fn):
                if t in e.classes:
                    for x in e.mro(t):
                        if x in start_ctx:
                            out.append(start_ctx[x])
            if isinstance(v, ast.Name):
                b = e.binder(fn, v.id)
                for s in (b.assigns.get(v.id, []) if b else []):
                    out += started(s, b, d + 1)
            elif isinstance(v, ast.Attribute):
                keys = set(e.container_keys(v, fn))
                if keys:
                    for g in e.fns.values():
                        for t, val, _ in g.attr_assigns:
                            if val is not None and keys & set(e.container_keys(t, g)):
                                out += started(val, g, d + 1)
            return out

        for fn in e.fns.values():
            for b in fn.blocking:
                recv, waits = b.get("_recv"), []
                if b["op"] in ("join", "result") and recv is not None:
                    waits = started(recv, fn)
                elif b["op"] == "shutdown" and recv is not None:
                    w = _Walk(e, fn)
                    k = w.recv_key(recv)
                    waits = [f"pool:{k}"] if f"pool:{k}" in self.ctx_by_id else []
                elif b["op"] == "wait" and recv is not None and b["on"] in ("Event", "Condition", "?"):
                    w = _Walk(e, fn)
                    keys, _ = e.state_keys(recv, fn) if isinstance(recv, ast.Attribute) else ([], "")
                    keys = keys or e.alias_keys(recv, fn) or w._local_key(recv)
                    waits = sorted(set().union(*(setters.get(k, set()) for k in keys))) if keys else []
                b["waits_on"] = sorted(set(waits))

    @staticmethod
    def _blocking_public(b: dict, via: str = "", line: int | None = None) -> dict:
        return {"line": b["line"] if line is None else line, "call": b["call"], "op": b["op"], "on": b["on"],
                "timeout": b["timeout"], "waits_on": list(b.get("waits_on", [])), "locks": sorted(b["locks"]),
                "confidence": b["confidence"], "via": via}

    def blocking_of(self, q: str, transitive: bool = True) -> list[dict]:
        fn = self.e.fns.get(q)
        if fn is None:
            return []
        out = [self._blocking_public(b) for b in fn.blocking]
        if not transitive:
            return out
        bf = getattr(self.e, "blocking_fns", {})
        seen = set()
        for targets, line, held, status, text, span in fn.calls:
            for t in targets:
                if t in bf and t != q and (t, line) not in seen:
                    seen.add((t, line))
                    sub = self._first_blocking(t)
                    for b in sub:
                        d = self._blocking_public(b[1], via=t, line=line)
                        d["inner"] = f"{b[0]}:{b[1]['line']}"
                        out.append(d)
        return out

    def _first_blocking(self, q: str) -> list[tuple]:
        """(function, raw record) for one blocking call per operation reachable from ``q`` (breadth first)."""
        e = self.e
        bf = getattr(e, "blocking_fns", {})
        out, ops, seen, work = [], set(), {q}, [q]
        while work and ops != bf.get(q, set()):
            nxt = []
            for g in work:
                for b in e.fns[g].blocking:
                    if b["op"] not in ops:
                        ops.add(b["op"])
                        out.append((g, b))
                for targets, *_ in e.fns[g].calls:
                    for t in targets:
                        if t in bf and t not in seen:
                            seen.add(t)
                            nxt.append(t)
            work = nxt
        return out

    def handoffs_of(self, q: str) -> list[dict]:
        return [dict(h) for h in getattr(self, "_handoffs", {}).get(q, [])]

    # -- candidates -------------------------------------------------------------------------
    def _apply_loop_threads(self, ctxs: list[Context]) -> list[Context]:
        """Who runs a library object's loop. Without an answer, every proposal pairs the caller with ``loop_start``'s
        ``_thread_main`` even when the person runs the loop on a thread of their own, or on their only thread.

        The answer ``loop_thread:<object>`` (answers.yaml ``usage: {<object>: {..., loop: <who>}}``; ``usage: none``
        with no ``loop`` key reads as ``caller_thread`` unless ``loop:<object>`` is answered no) names who runs the
        object's loop. The *library's loop threads* of the object: thread contexts (not a pool or loop hand-off)
        started from code the object's public methods reach on the caller's thread, whose entry calls one of the
        object's public methods directly (e.g. ``loop_start`` starts ``_thread_main``, which calls
        ``loop_forever``): those methods are the *loop methods*.

        - ``library_thread``: nothing changes (the code's own reading).
        - ``own_thread``: each such context is replaced by ``app-thread:<loop methods>`` (kind thread, entries the loop
          methods): the application's own loop thread, never started through the library, so no start site is
          known for it (confirm never takes it for one thread).
        - ``caller_thread``: each such context is removed; its code runs in the caller context, where the loop
          methods already are (a public entry of the removed context joins the caller's entries), and no separate
          ``loop:<class>`` caller thread is made for the drains it reached (``_loop_contexts``).

        Recorded in ``self.loop_thread_record`` (``ConcurrencyFacts.deployment["loop_threads"]``), with the objects an
        answer names but no such context matches (``unmatched``)."""
        self.loop_thread_record: list[dict] = []
        self._caller_run: set[str] = set()
        root = getattr(self.e, "root", None)
        if root is None:
            return ctxs
        from ..deploy.answers import facts_answers
        ans = {k: v for k, v in facts_answers(root).items() if k.startswith(("usage:", "loop_thread:", "loop:"))}
        objs: dict[str, tuple[str, dict, bool]] = {}
        for k, v in sorted(ans.items()):
            if k.startswith("loop_thread:") and v.get("answer") in ("library_thread", "own_thread", "caller_thread"):
                objs[k.split(":", 1)[1]] = (v["answer"], v, False)
        for k, v in sorted(ans.items()):
            obj = k.split(":", 1)[1]
            if k.startswith("usage:") and v.get("answer") == "none" and obj not in objs \
                    and (ans.get(f"loop:{obj}") or {}).get("answer") is not False:
                objs[obj] = ("caller_thread", v, True)
        if not objs:
            return ctxs
        from ..deploy.answers import answered_by
        e = self.e
        start_of = self._starts_of_ctx()
        out = list(ctxs)
        for obj, (who, rec, derived) in sorted(objs.items()):
            label = (f"usage:{obj} none ({answered_by(rec)}): one thread uses it, so its loop runs on that thread"
                     if derived else f"loop_thread:{obj} {who} ({answered_by(rec)})")
            row = {"object": obj, "answer": who, "derived_from_usage_none": derived, "by": answered_by(rec),
                   "library_contexts": [], "loop_methods": [], "replaced_by": None}
            if who == "library_thread" or obj not in e.classes:
                row["why"] = ("the library's own thread runs the loop: the contexts are the code's own"
                              if obj in e.classes else f"{obj} is no class of this package")
                if obj not in e.classes:
                    row["unmatched"] = True
                self.loop_thread_record.append(row)
                continue
            hits = self.library_loops(obj, out)
            if not hits:
                if derived:
                    continue                      # usage none of an object with no loop thread: nothing to say
                row["unmatched"] = True
                row["why"] = (f"no thread the library starts from {obj}'s public methods runs one of them as its loop: "
                              "the answer acts on nothing")
                self.loop_thread_record.append(row)
                continue
            for c, loops in hits:
                row["library_contexts"].append(c.id)
                row["loop_methods"] = sorted(set(row["loop_methods"]) | set(loops))
                i = out.index(c)
                if who == "own_thread":
                    new = Context(id="app-thread:" + "+".join(loops), kind="thread", model=c.model, entries=list(loops),
                                  evidence=[f"{label}: replaces {c.id}"],
                                  note=(f"the application's own thread running {', '.join(loops)} ({label}); "
                                        f"{c.id}, the thread the library would start, is not started"))
                    out[i] = new
                    row["replaced_by"] = new.id
                else:
                    # its code (the drains of the object's project loop among it) runs on the caller's thread: no
                    # separate loop thread either (``_loop_contexts``)
                    self._caller_run |= set(self.closure(c)[0])
                    out.pop(i)
                    caller = next((x for x in out if x.id == "caller"), None)
                    pub = [q for q in c.entries if q in e.fns and self._public(e.fns[q])]
                    if caller is not None and pub:
                        caller.entries = sorted(set(caller.entries) | set(pub))
                for k in start_of.get(c.id, ()):
                    self._start_ctx.pop(k, None)
                for hs in getattr(self, "_ctx_handoffs", {}).values():
                    for h in hs:
                        if c.id in h.get("contexts", ()):
                            h["contexts"] = sorted({row["replaced_by"] if x == c.id else x
                                                    for x in h["contexts"]} - {None})
            row["why"] = (f"{', '.join(row['library_contexts'])} (the library's loop thread) "
                          + (f"replaced by {row['replaced_by']}: the application runs {', '.join(row['loop_methods'])} "
                             f"on a thread of its own" if who == "own_thread" else
                             f"removed: {', '.join(row['loop_methods'])} run on the caller's thread (the caller "
                             f"context)") + f" ({label})")
            self.loop_thread_record.append(row)
        return out

    def _starts_of_ctx(self) -> dict[str, list[int]]:
        start_of: dict[str, list[int]] = {}
        for cid_call, cid in getattr(self, "_start_ctx", {}).items():
            if isinstance(cid_call, int):
                start_of.setdefault(cid, []).append(cid_call)
        return start_of

    def library_loops(self, obj: str, ctxs: list[Context] | None = None) -> list[tuple[Context, list[str]]]:
        """The library's loop threads of class ``obj`` among ``ctxs`` (default: the analysed contexts), each with
        its loop methods (``_apply_loop_threads``): thread contexts (no pool or loop hand-off) started from code
        ``obj``'s public methods reach on the caller's thread, whose entry calls a public method of ``obj``."""
        e = self.e
        if obj not in e.classes:
            return []
        ctxs = list(ctxs if ctxs is not None else getattr(self, "_ctxs", []))
        start_of = self._starts_of_ctx()
        public = {q for k in e.mro(obj) if k in e.classes for name, q in e.classes[k].methods.items()
                  if q in e.fns and (not name.startswith("_") or name == "__init__")}
        reach: set[str] = set()
        for m in sorted(public):
            reach |= set(self.closure(Context(f"usage:{obj}", "caller", "threads", [m], []))[0])
        calls_in = {id(c) for q in reach for c in e.fns[q].call_nodes}
        hits = []
        for c in ctxs:
            if c.kind != "thread" or c.handoff:
                continue
            if not any(x in calls_in for x in start_of.get(c.id, ())):
                continue
            loops = sorted({t for q in c.entries if q in e.fns for targets, *_r in e.fns[q].calls
                            for t in targets if t in public and t not in c.entries})
            if loops:
                hits.append((c, loops))
        return hits

    def run(self, bundle: tuple[str, ...] | None) -> ConcurrencyFacts:
        e = self.e
        ctxs = self.contexts()
        # the person's answer on who runs an object's loop (``loop_thread:<object>``, or ``usage: none``)
        # replaces or removes the library's loop thread before anything is computed from the contexts; nothing
        # changes without such an answer
        ctxs = self._apply_loop_threads(ctxs)
        self.closures: dict[str, tuple] = {}
        for ctx in ctxs:
            memguard.check()  # refuse a crossed ceiling mid-analysis instead of at the end
            self.closures[ctx.id] = self.closure(ctx)
        for ctx in self._loop_contexts(ctxs):
            ctxs.insert(len(ctxs) - 1, ctx)       # before "caller", which stays last
            self.closures[ctx.id] = self.closure(ctx)
        self._thread_loops(ctxs)
        self._queue_handoffs(ctxs)
        self._ctxs = ctxs
        self._entry = self._entry_locks()
        self._model_of_ctx = {c.id: c.model for c in ctxs}
        self._entries_of = {c.id: tuple(c.entries) for c in ctxs}
        self._procs = self._processes(ctxs)       # the processes each context may run in
        self._loop_model(ctxs)
        raw: dict[str, list[tuple]] = {}          # state -> (ctx id, _Acc, fn q, lockset, path)
        self.ctx_by_id = {c.id: c for c in ctxs}
        # objects shared with a started thread or pool task (``index/start_sharing.py``): their
        # accesses (``_Fn.start_shared_accs``) go to ``raw_start_shared``, apart from ``raw`` (which confirm reads as the state items)
        self._start_sharing: dict[str, dict] = {}
        if START_SHARING:
            from .start_sharing import start_sharing
            self._start_sharing = start_sharing(self)
        raw_start_shared: dict[str, list[tuple]] = {}
        # process contexts, shared-memory objects and lifecycle facts (``index/process_sharing.py``):
        # their accesses (``_Fn.process_shared_accs``) go to ``raw_process_shared``; the process contexts are not in ``ctxs``/``closures``
        # the person's typed answers (``deploy/answers.py``): the cross-process lock question and the project loop's
        # question; empty when none is stored, and then nothing reads differently
        from ..deploy.answers import facts_answers
        self._q_answers = {k: v for k, v in facts_answers(getattr(e, "root", None)).items()
                           if k.startswith(("process_lock:", "loop:"))}
        self._process_sharing: dict = {"items": {}, "contexts": []}
        self._pp_drops: list[dict] = []      # parent-parent pairs the thread rules dropped (named, not silent)
        self._priv_drops: list[dict] = []    # private-owner cross-context pairs dropped with no survivor (named)
        self._cc_drops: list[dict] = []      # caller-caller candidates the GIL-erase dropped whole (named)
        self._ss_drops: list[dict] = []      # start-shared pairs the rules dropped, per state and reason (named)
        if PROCESS_SHARING:
            from .process_sharing import process_sharing
            self._process_sharing = process_sharing(self, ctxs)
        raw_process_shared: dict[str, list[tuple]] = {}
        # signal masks at start sites and the gated wait signal (``index/signal_masks.py``): facts
        # only, read by the slice proposer; nothing here changes an access, context, candidate or question
        self._signal_masks: dict = {}
        if SIGNAL_MASKS:
            from .signal_masks import signal_masks
            self._signal_masks = signal_masks(self, ctxs)
        for ctx in ctxs:
            entry, parent = self.closures[ctx.id]
            ctx.reach = len(entry)
            # per owner node: (ctx, access, function, locks, node parents, owner keys, node)
            nlocks, nparent = self.owner_closure(ctx, entry)
            for node, base in nlocks.items():
                q = node[0]
                for a in e.fns[q].accs:
                    raw.setdefault(a.state, []).append((ctx, a, q, base | a.held, nparent, self._owner_of(a, node[1]),
                                                        node))
                for a in e.fns[q].start_shared_accs:
                    role, cids = a.sharing
                    if (role == "callee") != (ctx.id in cids):
                        continue                  # the started side in its own context; the starter in the others
                    raw_start_shared.setdefault(a.state, []).append((ctx, a, q, base | a.held, nparent, frozenset(["?"]), node))
                for a in e.fns[q].process_shared_accs:
                    if a.sharing[0] == "parent":      # the parent's side, in the contexts that run it
                        raw_process_shared.setdefault(a.state, []).append((ctx, a, q, base | a.held, nparent, frozenset(["?"]),
                                                               node))
        self.pclosures: dict[str, tuple] = {}
        for pc in self._process_sharing.get("contexts", []):  # the children's side, in their process contexts
            entry, parent = self.closure(pc)
            self.pclosures[pc.id] = (entry, parent)
            pc.reach = len(entry)
            nlocks, nparent = self.owner_closure(pc, entry)
            ff = self._process_sharing["extra"].get(pc.id, {}).get("fork_fn")
            nodes = dict(nlocks)
            if ff is not None and (ff, "?") not in nodes:
                nodes[(ff, "?")] = EMPTY          # the forking function's own child branch
            for node, base in nodes.items():
                q = node[0]
                for a in e.fns[q].process_shared_accs:
                    if a.sharing[0] == "child" and pc.id in a.sharing[1]:
                        raw_process_shared.setdefault(a.state, []).append((pc, a, q, base | a.held, nparent, frozenset(["?"]),
                                                               node))
        self.raw = raw
        self.raw_start_shared = raw_start_shared
        self.raw_process_shared = raw_process_shared
        self._loop_reach(ctxs, raw)
        self._finish_handoffs()
        self._finish_blocking()
        candidates: list[Candidate] = []
        caller_only: list[tuple] = []
        for state, accs in sorted(raw.items()):
            # a store into a threading.local is per OS thread: no other context sees it
            live = [x for x in accs if not x[1].construction and not str(x[1].via).startswith("threadlocal:")]
            if not any(x[1].rw == "write" for x in live):
                continue
            pairs, escaped = [], []
            priv_drops: dict[tuple, int] = {}      # (private owner, ctx, ctx) -> dropped access pairs
            by_ctx: dict[str, list] = {}
            for x in live:
                by_ctx.setdefault(x[0].id, []).append(x)
            ids = sorted(by_ctx)
            for i, c1 in enumerate(ids):
                for c2 in ids[i + 1:]:
                    if self._entries_of[c1] == self._entries_of[c2] and not (
                            self.ctx_by_id[c1].handoff or self.ctx_by_id[c2].handoff):
                        continue                  # one start seen under two models (alternatives, not concurrent)
                    if not self._same_process(c1, c2):
                        continue                  # a python -c child's objects are its own copies
                    for x in by_ctx[c1]:
                        for y in by_ctx[c2]:
                            if x[1].rw != "write" and y[1].rw != "write":
                                continue
                            if _quiet(x[1], y[1]):
                                continue
                            if x[3] & y[3]:
                                continue
                            if self._ordered(x, y):
                                continue          # ordered by a thread's start or join, never concurrent
                            k = self._pair_kind(x, y)
                            if k == "private":
                                for o in sorted({kk for kk in x[5] | y[5]
                                                  if kk.startswith(_PRIVATE_OWNERS)}):
                                    priv_drops[(o, c1, c2)] = priv_drops.get((o, c1, c2), 0) + 1
                                continue          # a private owner in two contexts: named below, never silent
                            if k is None:
                                continue          # two owners that never hold one object
                            (pairs if k == "hard" else escaped).append((x, y))
            pooled = []
            cb_pooled = []
            for cid in ids:                       # two workers of one executor run its tasks at once
                cx = self.ctx_by_id[cid]
                if cx.handoff == "pool" and cx.workers != 1:
                    pooled += self._caller_pairs(by_ctx[cid])
                elif cx.kind == "callback" and self._reentrant_callback(cid):
                    # two runs of one re-entrant callback overlap (a done-callback per future
                    # completing on several threads): same-context conflicts pair, like pool workers
                    cb_pooled += self._caller_pairs(by_ctx[cid])
            pairs += pooled
            cpairs = self._caller_pairs(by_ctx.get("caller", []))
            if pairs:
                # a thread started outside the package (a script, benchmark or example, each building its own
                # objects) is not the second context of an item a pair of package contexts already conflicts on
                pkg = [p for p in pairs if p[0][0].origin != "script" and p[1][0].origin != "script"]
                sctx = sorted({x[0].id for p in pairs for x in p if x[0].origin == "script"})
                c = self._candidate(state, "cross-context", pkg or pairs, live)
                if sctx and pkg:
                    c.script_contexts = sctx
                    c.notes.append(f"script threads not counted (started outside the package): {', '.join(sctx)}")
                    dropped_script = [p for p in pairs
                                      if p[0][0].origin == "script" or p[1][0].origin == "script"]
                    c.script_pairs, c.script_pairs_total = self._sample(dropped_script)
                elif sctx:
                    c.script_contexts, c.script_only, c.depends_on_sharing = sctx, True, True
                    c.notes.append(f"script thread: every conflicting pair has a thread started outside the package "
                                   f"on one side ({', '.join(sctx)}); it races the package only if the script "
                                   f"shares the object with another thread")
                if pooled:
                    c.notes.append("two workers of one executor (several workers) conflict on this item")
                if escaped:
                    c.owners = self._owner_keys(escaped)
                    c.escaped_pairs, c.escaped_pairs_total = self._sample(escaped)
                    c.notes.append(f"{len(escaped)} more pair(s) need an object used outside its owner "
                                   f"({', '.join(c.owners)}): kept in escaped_pairs "
                                   f"({c.escaped_pairs_total} total)")
                candidates.append(c)
            elif escaped:
                # every pair has, on one side, the caller using the object directly and, on the other, the object
                # inside an owner that builds its own: a race only if user code takes it out of the owner
                c = self._candidate(state, "cross-context", escaped, live)
                c.owners, c.owner_only, c.depends_on_sharing = self._owner_keys(escaped), True, True
                c.notes.append(f"owner: every pair has, on one side, an object held by its owner "
                               f"({', '.join(c.owners)}) that the project builds itself, and on the other the caller "
                               f"using such an object directly or an owner fed by user code: this races only if code "
                               f"uses an owner's object outside it")
                candidates.append(c)
            elif cb_pooled:
                # conflicts between two runs of one re-entrant callback. A cross-context
                # candidate (two runs are two threads), but depending on sharing: whether two runs
                # overlap is asked, not assumed
                c = self._candidate(state, "cross-context", cb_pooled, live)
                c.depends_on_sharing = True
                who = sorted({x[0].id for p in cb_pooled for x in p})
                c.notes.append(f"two runs of one callback ({', '.join(who)}) conflict on this item: "
                               f"it races only if the callback runs twice at once")
                candidates.append(c)
            else:
                rmw = self._read_then_write(by_ctx["caller"]) if "caller" in by_ctx else []
                if rmw:
                    c = self._candidate(state, "caller-read-then-write", rmw, live)
                elif cpairs:
                    c = self._candidate(state, "caller-caller", cpairs, live)
                    c.contexts = ["caller", "caller"]
                else:
                    if priv_drops:
                        self._priv_drops.extend({"state": state, "owner": o, "contexts": [a, b],
                                                 "count": n} for (o, a, b), n in sorted(priv_drops.items()))
                    continue
                caller_only.append(c)
            if cpairs:
                self._attach_caller_pairs(c, cpairs)
            if priv_drops:
                for (o, a, b), n in sorted(priv_drops.items()):
                    c.notes.append(f"private owner {o} in two contexts ({a}, {b}): {n} pair(s) "
                                   f"dropped (an object only one context can reach)")
        candidates += caller_only
        candidates += self._start_sharing_candidates(raw_start_shared)
        candidates += self._process_sharing_candidates(raw_process_shared)
        # caller-caller items do not widen the other candidates' windows: their verdicts stay as before
        racy = {c.state for c in candidates if c.kind != "caller-caller"}
        for c in candidates:
            self._windows(c, racy | {c.state}, raw)
            if self._start_sharing.get(c.state, {}).get("kind") in ("io", "fd"):
                # the GIL does not protect a file descriptor; a window verdict may only move to "n/a"
                if c.gil == "unreachable":
                    c.gil = "unknown"
                    c.gil_note = (f"GIL n/a for an OS resource: the thread rules found no switch point in "
                                  f"the windows ({c.gil_note}), but that does not protect the I/O object's state")
                else:
                    c.gil_note += "; GIL n/a for the OS resource itself: the verdict is the windows' only"
            if isinstance(c, ProcessCandidate):
                # separate processes; the GIL orders nothing between them. The verdict may only move to "n/a"
                c.gil_note = (f"separate processes: the GIL does not apply between them, every window is reachable"
                              f"; the thread rules' windows, for reference: {c.gil} ({c.gil_note})")
                c.gil = NA_PROCESS_GIL
        dropped = set()
        for c in candidates:
            if c.caller_pairs:
                fns = {a.function for p in c.caller_pairs for a in p}
                spans = getattr(self, "_span_of", {})
                c.caller_gil = self._verdict([w for w in c._all_windows if w.function in fns
                                              or spans.get(id(w), set()) & fns])[0]
                if c.caller_gil == "unreachable" and not c.one_loop and any(
                        a.via == "iter" for p in c.caller_pairs for a in p):
                    # as above: iteration spans switch points, so the pairs stay, reachable
                    c.caller_gil = "reachable"
                    c.notes.append(f"iteration of {c.state} spans switch points (mutation during iteration "
                                   f"raises): the caller pairs stay although no single-access window switches")
                if c.caller_gil == "unreachable":
                    erased_total = c.caller_pairs_total
                    erased_fns = sorted({a.function for p in c.caller_pairs for a in p})
                    c.caller_pairs, c.caller_caller = [], False
                    c.notes = [n for n in c.notes if not n.startswith("caller-vs-caller")]
                    if c.kind == "caller-caller":
                        dropped.add(id(c))
                        self._cc_drops.append({"state": c.state, "functions": erased_fns,
                                               "caller_pairs_total": erased_total})
                    else:
                        c.notes.append(f"caller pairs erased from scoring (GIL verdict unreachable): "
                                       f"{erased_total} pair(s) dropped; caller_pairs_total is the "
                                       f"pre-erase count")
        candidates = [c for c in candidates if id(c) not in dropped]
        self._r86(candidates, raw)
        for c in candidates:
            self._score(c)
            c.aliases = list(e.alias_names.get(c.state, []))
            c.may_aliases = sorted({n for n, v in e.may_alias.items() if c.state in v})
        questions = self._questions(candidates)
        questions += self._process_sharing_questions(candidates)
        if bundle is not None:
            mods = set(bundle)
            keep = lambda q: (e.index.module_of_file(self._file_of(q)) in mods)  # noqa: E731
            candidates = [c for c in candidates if keep(c.state)]
            questions = [q for q in questions if any(keep(s) for s in q.states)]
            ctxs = [c for c in ctxs if c.id == "caller" or any(keep(x) for x in c.entries)]
            ctxs = [c if c.id != "caller" else replace(c, entries=[x for x in c.entries if keep(x)]) for c in ctxs]
        candidates.sort(key=lambda c: (-c.score, c.state))
        calls = {"resolved": 0, "external": 0, "unresolved": 0}
        top: dict[str, int] = {}
        for fn in e.fns.values():
            for targets, line, held, status, text, span in fn.calls:
                if span is None:
                    continue
                k = {"proj": "resolved", "ext": "external"}.get(status, "unresolved")
                calls[k] += 1
                if k == "unresolved":
                    top[text] = top.get(text, 0) + 1
        calls["top_unresolved"] = [[k, v] for k, v in sorted(top.items(), key=lambda kv: (-kv[1], kv[0]))[:25]]
        facts = ConcurrencyFacts(
            root=str(e.root), bundle="+".join(bundle) if bundle else None, interpreter=interpreter(),
            switch_analysis=((f"runtime {self.runtime} ({self.runtime_why}): Python 2 switches threads "
                                 "between any two bytecodes; " if self.runtime == "cpython2-gil" else "")
                             + ("bytecode of this interpreter (CPython 3.12-3.14 rules from dxshim.gil); "
                                + version_note() if self.supported
                                else f"unavailable: GIL switch points are known for CPython 3.12-3.14 only "
                                     f"({interpreter()})")),
            runtime=self.runtime,
            contexts=ctxs, candidates=candidates, questions=questions, calls=calls,
            unresolved_accesses=e.unresolved_accesses, seconds=0.0, limits=list(LIMITS),
            state_aliases={r: {"aliases": list(v), "evidence": list(e.alias_evidence.get(r, []))}
                           for r, v in sorted(e.alias_names.items())},
            may_aliases={k: list(v) for k, v in sorted(e.may_alias.items())},
            ctypes_targets={k: dict(v) for k, v in sorted(e.ctypes["targets"].items())},
            script_files=sorted(self.script_files), asyncio_only=self.asyncio_only)
        if self._process_sharing.get("contexts") or self._process_sharing.get("starts") or self._process_sharing.get("unresolved"):
            pcs = self._process_sharing.get("contexts", [])
            if bundle is not None:
                pcs = [c for c in pcs if any(keep(x) for x in c.entries) or any(
                    keep(ev.rsplit(" in ", 1)[-1].rstrip(")")) for ev in c.evidence)]
            facts.process_contexts = pcs
            facts.process_facts = {k: self._process_sharing.get(k, []) for k in (
                "starts", "not_shared", "fork_while_threads", "unresolved")}
            facts.process_facts["items"] = {k: dict(v) for k, v in sorted(self._process_sharing.get("items", {}).items())}
            facts.process_facts["at_fork_child"] = list(getattr(self, "at_fork_child", []))
            if self._pp_drops:
                facts.process_facts["parent_parent_dropped"] = self._pp_drops
        if self._priv_drops:
            facts.process_facts["private_owner_dropped"] = self._priv_drops
        if self._cc_drops:
            facts.process_facts["caller_caller_dropped"] = self._cc_drops
        if self._ss_drops:
            facts.process_facts["start_shared_dropped"] = self._ss_drops
        if self._signal_masks:
            facts.signal_facts = self._signal_masks
        if self._procs:
            facts.processes = {k: sorted(v) for k, v in sorted(self._procs.items())}
        facts.functions = self._detail()
        # project event loops across the package: read after every other fact is final, and written
        # only to its own two fields, so nothing above (and nothing confirm, repro or the census reads) can change
        facts.project_loops, facts.loop_candidates = self._project_loops(bundle)
        sched_loops, sched_cands = self._sched_loops(bundle)   # deferred-callback schedulers: ranking only, like the above
        facts.project_loops.update(sched_loops)

        def _lc_cls(c):
            cid = c.project_loop or ""
            return cid.split(":", 1)[1] if ":" in cid else cid

        # the project-loop rules subsume the overlay per (state, class): a sched candidate for a state of a class they
        # already cover is the same evidence twice (the ranking would count it double, and the project-loop candidate's
        # one_loop/caller_only verdict stands). Sched-only states stay: the unit is complementary there.
        r48_states = {(c.state, _lc_cls(c)) for c in facts.loop_candidates}
        sched_cands = [c for c in sched_cands if (c.state, _lc_cls(c)) not in r48_states]
        facts.loop_candidates = list(facts.loop_candidates) + sched_cands
        facts.seconds = round(time.perf_counter() - self.t0, 3)
        facts._engine = self
        facts._question_subjects = dict(getattr(self, "_question_subjects", {}))
        # answered option values and the deployment's scope (deploy/effects.py): read last, from the finished facts;
        # nothing is set (and nothing reads differently) without such an answer
        from ..deploy.effects import apply_deployment
        apply_deployment(facts, getattr(e, "root", None))
        return facts

    def _file_of(self, state_or_fn: str) -> str:
        parts = state_or_fn.split(".")
        for i in range(len(parts), 0, -1):
            pre = ".".join(parts[:i])
            if pre in self.e.classes:
                return self.e.classes[pre].f.rel
            if pre in self.e.fns:
                return self.e.fns[pre].f.rel
            if pre in self.e.dotted_rel:
                return self.e.dotted_rel[pre]
        return ""

    def _access(self, x) -> Access:
        ctx, a, q, locks, parent, owner, node = x
        fn = self.e.fns[q]
        return Access(a.state, a.rw, q, fn.f.rel, a.line, sorted(locks), a.via, ctx.id, self.path_node(parent, node),
                      a.name, sorted(owner))

    @staticmethod
    def _owner_keys(pairs: list) -> list[str]:
        return sorted({k for p in pairs for x in p for k in x[5] if k != "?"})

    def _read_then_write(self, xs: list) -> list[tuple]:
        """Read-then-write of one item inside one function, with no lock in common (on one object: owners that
        may hold one)."""
        out = []
        by_fn: dict[str, list] = {}
        for x in xs:
            by_fn.setdefault(x[2], []).append(x)
        for q, ys in sorted(by_fn.items()):
            reads = [y for y in ys if y[1].rw == "read"]
            writes = [y for y in ys if y[1].rw == "write" and not y[1].sync]
            for r in reads:
                for w in writes:
                    if (w[1].line, w[1].span) >= (r[1].line, r[1].span) and not (r[3] & w[3]) \
                            and r[6] == w[6]:     # one run of the function: one owner node
                        out.append((r, w))
        return out

    def _reentrant_callback(self, cid: str) -> bool:
        """A callback context whose registration API runs it per event: it may overlap with
        itself, so same-context conflicts pair. One-shot and sequential callbacks never do."""
        return any(v in _REENTRANT_CALLBACKS for _, v, _ in getattr(self, "_ctx_starts", {}).get(cid, []))

    def _caller_pairs(self, xs: list) -> list[tuple]:
        """Caller-vs-caller conflicts on one item: two user threads, both in the caller context. Only
        for an item with a read-then-write (check-then-act) in caller context, more than one caller
        writer function, or a plain read in one caller function beside a write in another (the
        cross-function check-then-act). Pairs: two distinct writes, or a read with a write in a
        different function (a read-then-write read, an iteration read, or a plain read so placed);
        never with a lock in common, never two internally locked queue calls, never owners that
        hold no one object. An iteration read pairs with a write even with one writer (iterating
        while another thread mutates raises): the gate opens for it, and iteration reads join
        the sides."""
        if not xs:
            return []
        rmw = self._read_then_write(xs)
        writers = {x[2] for x in xs if x[1].rw == "write" and not x[1].sync}
        iters = [x for x in xs if x[1].via == "iter"]
        reads = {x[2] for x in xs if x[1].rw == "read"}
        if not rmw and len(writers) < 2 and not iters and not any(r != w for r in reads for w in writers):
            return []
        rmw_reads = {id(r[1]) for r, _ in rmw}
        sides = [x for x in xs if x[1].rw == "write" or id(x[1]) in rmw_reads or x[1].via == "iter"
                 or (x[1].rw == "read" and any(x[2] != w for w in writers))]
        out = []
        for i, x in enumerate(sides):
            for y in sides[i:]:
                if x[1] is y[1] or (x[1].rw != "write" and y[1].rw != "write"):
                    continue
                if _quiet(x[1], y[1]):
                    continue
                if x[3] & y[3] or self._pair_kind(x, y) in (None, "private"):
                    continue                      # a lock in common, or owners that never hold one object
                if x[1].rw == "write" and y[1].rw == "write":
                    # two writes: a canonical order, not the input's (which follows the worklist)
                    r, w = sorted((x, y), key=_raw_order)
                else:
                    r, w = (x, y) if x[1].rw == "read" else (y, x)
                out.append((r, w))
        return out

    def _sample(self, pairs: list, n: int = 6) -> tuple[list[list[Access]], int]:
        """The ranked, deduped head of ``pairs`` plus its pre-cap distinct count (0.8.0 D2: the
        count is over every distinct pair, not the kept head, so callers can disclose the drop)."""
        prio = {"thread": 0, "greenlet": 1, "async-task": 1, "caller": 2, "callback": 3, "process": 0}
        ranked = sorted(pairs, key=lambda p: (p[0][2] == p[1][2] and p[0][1].line == p[1][1].line,
                                              min(prio[p[0][0].kind], prio[p[1][0].kind]),
                                              max(prio[p[0][0].kind], prio[p[1][0].kind]),
                                              p[0][1].sync or p[1][1].sync, p[0][2] == p[1][2],
                                              # a pair with an iteration side first (mutating during
                                              # iteration raises: the deterministic-crash class), before the
                                              # alphabetical tiebreak buries a cross-module reader of
                                              # a shared dict under same-module pairs
                                              p[0][1].via != "iter" and p[1][1].via != "iter",
                                              p[0][2], p[0][1].line, p[1][2], p[1][1].line,
                                              _raw_order(p[0]), _raw_order(p[1])))
        deduped, seen = [], set()
        for p in ranked:
            k = (p[0][2], p[0][1].line, p[1][2], p[1][1].line)
            if k in seen:
                continue
            seen.add(k)
            deduped.append(p)
        sample = [[self._access(p[0]), self._access(p[1])] for p in deduped[:n]]
        return sample, len(deduped)

    # -- one event loop ---------------------------------------------------------
    def _loop_model(self, ctxs: list[Context]) -> None:
        """Which code runs on an asyncio event loop. ``asyncio_only``: the package (script files aside) starts an
        asyncio task or loop callback and no OS thread (no thread, pool, greenlet or project-loop thread context).
        ``_thread_callable``: the functions a user thread may run directly -- the closure of the synchronous public
        caller entries over call edges that do not enter a coroutine function (calling an ``async def`` only
        creates a coroutine; its body runs where it is awaited or started, on a loop)."""
        e = self.e
        # a done-callback registered on a future an executor thread may complete
        # (``_done_thread_sites``) runs on that thread: a thread context for these rules (an OS thread; the items it
        # touches keep the thread rules, no "one event loop" label)
        done = {f"{e.fns[d['function']].f.rel}:{d['line']} (.add_done_callback() in {d['function']})"
                for d in self._done_thread_sites()[1]}
        self._done_thread_ctx = {c.id for c in ctxs if c.kind == "callback" and set(c.evidence) & done}
        pkg = [c for c in ctxs if c.origin != "script" and c.kind != "caller"]
        threads = any(c.kind in ("thread", "greenlet") or c.id in self._done_thread_ctx for c in pkg) \
            or any(c.loop_thread for c in ctxs)
        self.asyncio_only = not threads and any(c.model == "asyncio" for c in pkg)
        caller = next((c for c in ctxs if c.id == "caller"), None)
        seeds = [q for q in (caller.entries if caller else []) if q in e.fns and not _coroutine_def(e.fns[q])]
        spawners = set(getattr(self, "spawners", {}))
        seen, work = set(seeds), list(seeds)
        while work:
            q = work.pop()
            for targets, line, held, status, text, _ in e.fns[q].calls:
                if status.startswith("drain:") or (status.startswith("arg:") and set(status[4:].split(",")) & spawners):
                    continue
                for g in targets:
                    if g in e.fns and g not in seen and not _coroutine_def(e.fns[g]):
                        seen.add(g)
                        work.append(g)
        self._thread_callable = seen

    def _ctx_on_loop(self, ctx: Context) -> bool:
        """A non-caller context that runs on an asyncio event loop: an async task or a library loop's callback
        (model asyncio); in an asyncio-only package also a callback context (``add_done_callback``, a listener),
        except one registered with ``atexit`` or ``signal.signal`` (outside the loop, or between any two bytecodes
        of the main thread)."""
        if ctx.model == "asyncio":
            return True
        if ctx.kind == "callback" and self.asyncio_only:
            return not _os_callback(ctx) and ctx.id not in getattr(self, "_done_thread_ctx", ())
        return False

    def _loop_reach(self, ctxs: list[Context], raw: dict) -> None:
        """Per object: which state the package's thread contexts reach,
        and which state loop code uses. ``_thread_fns``: the functions a thread, pool worker or greenlet of the
        package runs (script files aside), or a callback registered with ``atexit`` or ``signal.signal`` (a project
        loop's draining thread, ``loop_thread``, is not one: it is the one caller thread that drains the loop, judged
        like caller code in ``_loop_side``); ``_thread_states``: the state items they access (construction and thread-local stores
        aside, as for candidates); ``_loop_states``: the items some access of which is on the loop for certain --
        in an async task or loop callback, or in caller code reached only through coroutines."""
        tctx = {c.id for c in ctxs if c.origin != "script" and (
            c.kind in ("thread", "greenlet") or (c.kind == "callback" and _os_callback(c))
            or c.id in self._done_thread_ctx)}
        self._thread_fns = set()
        for cid in tctx:
            self._thread_fns |= set(self.closures.get(cid, ({}, {}))[0])
        self._thread_states, self._loop_states = set(), set()
        # the at-fork callbacks and what they call run on whichever thread forks, here an asyncio
        # loop's when a task forks: that is no evidence that loop code uses an item (a fork handler stopping a
        # server thread), so their accesses do not make an item a loop state
        forks = getattr(self, "at_fork_callbacks", [])
        fork_fns = set(self.closure(Context("fork:probe", "callback", "threads", list(forks), []))[0]) if forks else set()
        for state, accs in raw.items():
            for x in accs:
                if x[1].construction or str(x[1].via).startswith("threadlocal:"):
                    continue
                ctx = x[0]
                if ctx.id in tctx:
                    self._thread_states.add(state)
                elif x[2] in fork_fns:
                    continue
                elif (ctx.kind == "caller" and not ctx.loop_thread and x[2] not in self._thread_callable) or \
                        self._ctx_on_loop(ctx):
                    self._loop_states.add(state)

    def _loop_side(self, x) -> bool:
        """Synchronous code that runs on the loop unless a thread reaches its state. Caller code a user thread
        could call (thread-callable), a callback context (``add_done_callback`` and the like) in a package that
        also starts threads, or a project loop's draining thread (``loop_thread``: a caller thread), is assumed to run on the loop's thread when (a) loop code also uses the accessed item
        (``_loop_states``: an asyncio object, used from the loop), (b) no thread context of the package reaches
        that item (``_thread_states``: the threads touch other state), and (c) no thread context runs the
        accessing function, nor (for a callback) the function that registers it. Otherwise the thread rules
        stand."""
        st, ctx = x[1].state, x[0]
        if st not in self._loop_states or st in self._thread_states or x[2] in self._thread_fns:
            return False
        if ctx.kind == "callback":
            regs = [_REGISTERED_IN.search(ev) for ev in ctx.evidence]
            return (not _os_callback(ctx) and bool(regs) and all(regs)
                    and not any(m.group(1) in self._thread_fns for m in regs))
        return True

    def _on_loop(self, xs) -> tuple[bool, str]:
        """Do these raw accesses all run on one asyncio event loop (no OS thread involved)? And why."""
        tt = getattr(self, "_task_thread", {})
        if tt and xs:
            ids = {x[0].id for x in xs}
            hosts = {tt.get(i, i) for i in ids}
            if len(hosts) == 1 and ids & set(tt) and self.ctx_by_id.get(next(iter(hosts))) is not None \
                    and self.ctx_by_id[next(iter(hosts))].kind == "thread":
                return True, (f"the asyncio event loop the thread {next(iter(hosts))} runs: its tasks and the "
                              f"callbacks it dispatches take turns on that one thread")
        why = set()
        for x in xs:
            ctx = x[0]
            if ctx.kind == "caller" and ctx.loop_thread:
                if not self._loop_side(x):
                    return False, ""
                why.add("a project loop drained by caller code, on state that loop code also uses and no thread "
                        "context of the package reaches (its drain assumed run on the asyncio loop's thread)")
            elif ctx.kind == "caller":
                if x[2] not in self._thread_callable:
                    why.add("caller code reached only through coroutines")
                elif self.asyncio_only:
                    why.add("synchronous caller code in an asyncio-only package (assumed called on the loop's "
                            "thread, as asyncio objects require)")
                elif self._loop_side(x):
                    why.add("synchronous caller code on state that loop code also uses and no thread context of "
                            "the package reaches (assumed called on the loop's thread, as asyncio objects require; "
                            "the package's threads touch other state)")
                else:
                    return False, ""
            elif self._ctx_on_loop(ctx):
                why.add("asyncio tasks or loop callbacks")
            elif ctx.kind == "callback" and self._loop_side(x):
                why.add("callbacks registered by loop code on state no thread context of the package reaches "
                        "(assumed run on the loop)")
            else:
                return False, ""
        return bool(xs), "; ".join(sorted(why))

    def _set_one_loop(self, c: Candidate, xs) -> None:
        ok, why = self._on_loop(xs)
        c.one_loop, c.loop_note = ok, (f"one event loop: {why}" if ok else "")

    def _attach_caller_pairs(self, c: Candidate, cpairs: list) -> None:
        if c.one_loop and not self._on_loop([x for p in cpairs for x in p])[0]:
            c.one_loop, c.loop_note = False, ""
        c.caller_caller = True
        c.caller_pairs, c.caller_pairs_total = self._sample(cpairs)
        if c.kind != "caller-caller":
            c.notes.append("caller-vs-caller: two user threads in the caller context also conflict on this "
                           "item (caller_pairs); that part depends on one object being shared between them")
        if c.caller_pairs_total > len(c.caller_pairs):
            # the "caller-vs-caller" prefix is what the GIL-erase strip matches, so the note goes with
            # the erased pairs; the total survives erasure (the erased triple: [] pairs, total kept)
            c.notes.append(f"caller-vs-caller: {len(c.caller_pairs)} of {c.caller_pairs_total} pairs shown "
                           f"(ranked sample); {c.caller_pairs_total - len(c.caller_pairs)} unlisted")

    def _start_sharing_candidates(self, raw_start_shared: dict) -> list[Candidate]:
        """Candidates on objects shared with a started thread or pool task. A pair is two accesses in
        different contexts, a write on one side, no lock in common;
        never two uses by the starter, and a starter's use only with a context it may run in parallel with (between
        that start and its join). The thread rules judge the windows (``_windows``)."""
        out = []
        for state, xs in sorted(raw_start_shared.items()):
            if not any(x[1].rw == "write" for x in xs):
                continue
            pairs = []
            drops: dict[str, dict] = {}

            def drop(x, y, reason: str, locks: frozenset = frozenset()) -> None:
                rec = drops.setdefault(reason, {"functions": set(), "contexts": set(), "locks": set(),
                                                "count": 0})
                rec["functions"].add(x[2])
                rec["functions"].add(y[2])
                rec["contexts"].add(x[0].id)
                rec["contexts"].add(y[0].id)
                rec["locks"] |= locks
                rec["count"] += 1

            for i, x in enumerate(xs):
                for y in xs[i + 1:]:
                    if x[1] is y[1] or (x[1].rw != "write" and y[1].rw != "write"):
                        continue                  # one access twice, or two reads: not a drop
                    rx, ry = x[1].sharing, y[1].sharing
                    if rx[0] == ry[0] == "starter":
                        drop(x, y, "starter–starter")
                        continue
                    if x[0].id == y[0].id:
                        drop(x, y, "same context (two tasks of one pool)")
                        continue                  # one context (two tasks of one pool: not built, see start_sharing)
                    if (rx[0] == "starter" and y[0].id not in rx[1]) or (ry[0] == "starter" and x[0].id not in ry[1]):
                        drop(x, y, "starter use outside the start's parallel window")
                        continue
                    if x[3] & y[3]:
                        drop(x, y, "lock in common", x[3] & y[3])
                        continue
                    pairs.append(tuple(sorted((x, y), key=lambda z: (z[0].id, _raw_order(z)))))
            for reason, rec in sorted(drops.items()):
                reason_text = (f"lock in common: {', '.join(sorted(rec['locks']))}"
                               if reason == "lock in common" else reason)
                self._ss_drops.append({
                    "state": state,
                    "functions": sorted(rec["functions"]),
                    "contexts": sorted(rec["contexts"]),
                    "reason": reason_text,
                    "count": rec["count"],
                    **({"locks": sorted(rec["locks"])} if rec["locks"] else {}),
                })
            if not pairs:
                continue
            c = self._candidate(state, "cross-context", pairs, xs)
            info = self._start_sharing.get(state, {})
            what = {"io": "an I/O object (Connection, socket or file)", "fd": "a file descriptor",
                    "container": "a container", "generic": "an object of unknown class",
                    "cell": "a closure cell"}.get(info.get("kind"), "an object")
            c.notes.append(f"{what} shared with a started thread or pool task ({', '.join(info.get('starts', []))};"
                           f" {'; '.join(info.get('how', []))}); the starter's uses counted lie between the start and "
                           f"the matching join")
            for reason, rec in sorted(drops.items()):
                reason_text = (f"lock in common: {', '.join(sorted(rec['locks']))}"
                               if reason == "lock in common" else reason)
                c.notes.append(f"{rec['count']} start-shared pair(s) dropped ({reason_text})")
            out.append(c)
        return out

    def _process_sharing_candidates(self, raw_process_shared: dict) -> list[Candidate]:
        """Cross-process candidates on shared-memory objects, manager proxies and child lifecycles
        (``index/process_sharing.py``). A pair is a parent access against a child's (the child's process context
        among the parent access's), or two children's (two process contexts; one started several times, not on its
        own lifecycle), a write on one side. A lock in common never drops a pair: it is counted, and when every pair
        has one the candidate carries ``lock_question``. Nothing here refutes."""
        out: list[Candidate] = []
        items = self._process_sharing.get("items", {})
        extra = self._process_sharing.get("extra", {})
        fwt: dict[str, list[str]] = {}
        for f in self._process_sharing.get("fork_while_threads", []):
            fwt.setdefault(f["context"], []).extend(f"{f['fork']} ({f['how']} in {f['function']}): {t}"
                                                    for t in f["threads"])
        for state, xs in sorted(raw_process_shared.items()):
            info = items.get(state)
            if info is None or info["kind"] not in ("shm", "proxy", "lifecycle"):
                continue
            if not any(x[1].rw == "write" for x in xs):
                continue
            life = info["kind"] == "lifecycle"
            what = {"shm": "a shared-memory object (multiprocessing Value/Array/RawValue/RawArray or shared_memory)",
                    "proxy": "a multiprocessing manager proxy (each method one RPC: a read-modify-write is two)",
                    "lifecycle": "a child process's lifecycle (its exit is a write by the child; exitcode, "
                                 "is_alive() and waitpid read and reap; join(timeout) reads)"}[info["kind"]]
            pairs, locked = [], 0
            pp: list[tuple] = []              # parent-parent write-involving pairs: judged by the thread rules below
            for i, x in enumerate(xs):
                rx = x[1].sharing
                if rx[0] == "child" and x[1].rw == "write" and not life and extra.get(x[0].id, {}).get("several"):
                    pairs.append((x, x))          # one child code run by two children at once
                    locked += bool(x[3])
                for y in xs[i + 1:]:
                    if x[1].rw != "write" and y[1].rw != "write":
                        continue
                    ry = y[1].sharing
                    if rx[0] == ry[0] == "parent":
                        pp.append((x, y))         # the parent's own uses: judged by the thread rules below
                        continue
                    if (rx[0] == "parent" and y[0].id not in rx[1]) or (ry[0] == "parent" and x[0].id not in ry[1]):
                        continue
                    if rx[0] == ry[0] == "child":
                        if life:
                            continue              # a child's exit races its parent, not its siblings
                        if x[0].id == y[0].id and not extra.get(x[0].id, {}).get("several"):
                            continue
                    if x[3] & y[3]:
                        locked += 1               # counted, never dropped
                    pairs.append(tuple(sorted((x, y), key=lambda z: (z[0].id, _raw_order(z)))))
            if not pairs and not pp:
                continue
            c = self._process_candidate(state, pairs, xs, info, extra, fwt, locked, what) if pairs else None
            if pp:
                self._parent_parent_pairs(state, xs, pp, life, what, c, out)
            if c is not None:
                out.append(c)
        return out

    def _process_candidate(self, state: str, pairs: list, xs: list, info: dict, extra: dict, fwt: dict,
                           locked: int, what: str) -> ProcessCandidate:
        """The unchanged cross-process candidate (parent-child or child-child), built only when ``pairs`` is
        non-empty. Parent-parent pairs never enter it: they are judged by the thread rules and emitted as
        separate plain Candidates by ``_parent_parent_pairs``."""
        c0 = self._candidate(state, "cross-context", pairs, xs)
        c = ProcessCandidate(**{f.name: getattr(c0, f.name) for f in fields(Candidate)})
        c.one_loop, c.loop_note = False, ""
        pcs = sorted({x[0].id for p in pairs for x in p if x[0].kind == "process"})
        c.item_kind, c.process_contexts, c.inherited = info["kind"], pcs, bool(info.get("inherited"))
        c.start_method = sorted(set().union(*(extra.get(p, {}).get("methods", set()) for p in pcs)))
        c.locked_pairs = locked
        lock_ans = self._q_answers.get(f"process_lock:{state}") if locked == len(pairs) else None
        if locked == len(pairs):
            common = sorted(set().union(*(x[3] & y[3] for x, y in pairs)))
            c.lock_question = (
                f"Is {', '.join('`' + k + '`' for k in common)} one object in both processes, held around both "
                f"accesses? Threading locks copy on fork; spawn/forkserver make new ones; name matches may "
                f"differ.")   # no "Answer ..." sentence: the form's numbered choices name yes/no/unknown,
                              # and the message must fit FORM_LIMIT with them
            if lock_ans is None:
                c.notes.append(f"every pair holds a lock in common ({', '.join(common)}); across processes "
                               f"it may exclude nothing, so the candidate stays, ranked lower, with a question")
            else:
                from ..deploy.answers import UNKNOWN, answered_by
                yes = lock_ans.get("answer") is True
                c._lock_answer = yes          # not a dataclass field: the facts' JSON keeps its bytes
                if yes:
                    c.notes.append(f"every pair holds a lock in common ({', '.join(common)}), and it is one "
                                   f"object in both processes, held around both accesses ({answered_by(lock_ans)}, "
                                   f"process_lock:{state}): the lock excludes the pairs, so the candidate ranks "
                                   f"lower still (never dropped)")
                elif lock_ans.get("answer") == UNKNOWN:
                    # unknown maps to no (the provisional benefit-of-doubt ends once unsure is declared)
                    c.lock_question = ""
                    c.notes.append(f"every pair holds a lock in common ({', '.join(common)}), assumed "
                                   f"(person unsure, {answered_by(lock_ans)}, process_lock:{state}): it excludes "
                                   f"nothing, so the candidate is not ranked lower for it")
                else:
                    c.lock_question = ""
                    c.notes.append(f"every pair holds a lock in common ({', '.join(common)}), but it is not "
                                   f"one object held around both accesses ({answered_by(lock_ans)}, "
                                   f"process_lock:{state}): it excludes nothing, so the candidate is not ranked "
                                   f"lower for it")
        elif locked:
            c.notes.append(f"{locked} of {len(pairs)} pair(s) hold a lock in common (not dropped)")
        c.notes.append(f"{what}; shared with {', '.join(pcs)} ({'; '.join(info.get('how', []))}); start "
                       f"method {', '.join(c.start_method) or '?'}; the parent's uses counted lie between the start "
                       f"and a join() with no timeout")
        if info["kind"] == "shm":
            c.notes.append("Value(lock=True) takes its lock for each .value access, so a read-modify-write "
                           "(v.value += 1) is two locked steps, not one")
        ft = sorted({t for p in pcs for t in fwt.get(p, [])})
        if ft:
            c.fork_threads = ft
            c.notes.append("fork while other threads may be live (a lock another thread holds at the fork "
                           "stays held in the child): " + "; ".join(ft[:3]))
        return c

    def _parent_parent_pairs(self, state: str, xs: list, pp: list, life: bool, what: str,
                             sibling: Candidate | None, out: list) -> None:
        """Judge a process-shared state's parent-parent write-involving pairs by the thread rules and append any
        surviving plain Candidate(s) to ``out``; name every dropped subset in ``self._pp_drops`` and, when a sibling
        ProcessCandidate exists, in its notes.

        Order matters: the cids intersection gate comes first (a pair over disjoint child stretches is two different
        runs, not a dropped conflict — silent), then lifecycle, ``_quiet``, common locks (thread polarity: dropped,
        opposite of the cross-process loop), ``_ordered``, ``_pair_kind``, then the context split. Same-context caller
        pairs go through ``_caller_pairs`` (caller-caller), except a same-function pair (``x[2] == y[2]``): a single
        parent read-modify-write is the parent side of the parent-child candidate already emitted, so it is out of
        scope here (C1 alternative)."""
        cross, escaped = [], []
        caller_entries: dict[int, tuple] = {}      # caller-ctx entries of the caller pairs that survive every gate
        drops: dict[str, dict] = {}

        def drop(x, y, reason: str, locks: frozenset = frozenset()) -> None:
            rec = drops.setdefault(reason, {"functions": set(), "contexts": set(), "locks": set(), "count": 0})
            rec["functions"].add(x[2])
            rec["functions"].add(y[2])
            rec["contexts"].add(x[0].id)
            rec["contexts"].add(y[0].id)
            rec["locks"] |= locks
            rec["count"] += 1

        for x, y in pp:
            rx, ry = x[1].sharing, y[1].sharing
            if not (rx[1] & ry[1]):
                continue                              # disjoint child stretches: two runs, not a conflict (silent)
            if life:
                drop(x, y, "lifecycle parent–parent")
                continue
            if x[0].id == y[0].id == "caller" and x[2] == y[2]:
                continue                              # a single parent's own read-modify-write (or sequential
                                                      # writes): the parent side of the parent-child candidate already
                                                      # emitted, out of scope here (C1 alternative)
            if _quiet(x[1], y[1]):
                drop(x, y, "quiet/sync")
                continue
            if x[3] & y[3]:
                drop(x, y, "lock in common", x[3] & y[3])
                continue
            if self._ordered(x, y):
                drop(x, y, "ordered by start/join")
                continue
            k = self._pair_kind(x, y)
            if k == "private":
                drop(x, y, "private owners across contexts")
                continue
            if k is None:
                drop(x, y, "owners never hold one object")
                continue
            if x[0].id == y[0].id:
                if x[0].id != "caller":
                    drop(x, y, "same context")
                else:
                    caller_entries[id(x[1])] = x
                    caller_entries[id(y[1])] = y
                continue                              # caller context: caller-caller below
            (cross if k == "hard" else escaped).append((x, y))
        pp_pcs = sorted(set().union(*(z[1].sharing[1] for p in pp for z in p)))
        if cross:
            pc = self._candidate(state, "cross-context", cross, xs)
            pc.notes.append(f"parent-process pairs on {what} (shared with {', '.join(pp_pcs)}): "
                            f"judged by the thread rules, not cross-process")
            out.append(pc)
        elif escaped:
            pc = self._candidate(state, "cross-context", escaped, xs)
            pc.owners, pc.owner_only, pc.depends_on_sharing = self._owner_keys(escaped), True, True
            pc.notes.append(f"owner: parent-process pairs on {what} (shared with {', '.join(pp_pcs)}): "
                            f"the thread rules can only pair them through an object code takes out of its owner")
            out.append(pc)
        caller_xs = sorted(caller_entries.values(), key=_raw_order) if not life else []
        cpairs = [p for p in self._caller_pairs(caller_xs) if p[0][2] != p[1][2]]
        if cpairs:
            cc = self._candidate(state, "caller-caller", cpairs, xs)
            cc.contexts = ["caller", "caller"]
            self._attach_caller_pairs(cc, cpairs)
            cc.notes.append(f"parent-process caller-vs-caller pairs on {what} (shared with {', '.join(pp_pcs)}): "
                            f"judged by the thread rules")
            out.append(cc)
        for reason, rec in sorted(drops.items()):
            reason_text = (f"lock in common: {', '.join(sorted(rec['locks']))}"
                           if reason == "lock in common" else reason)
            self._pp_drops.append({
                "state": state,
                "functions": sorted(rec["functions"]),
                "contexts": sorted(rec["contexts"]),
                "reason": reason_text,
                **({"locks": sorted(rec["locks"])} if rec["locks"] else {}),
            })
            if sibling is not None:
                if reason == "lifecycle parent–parent":
                    sibling.notes.append(f"{rec['count']} parent–parent lifecycle read pair(s) not paired "
                                         f"(the exit races the parent, already above)")
                else:
                    sibling.notes.append(f"{rec['count']} parent–parent pair(s) dropped ({reason_text})")

    def _process_sharing_questions(self, cands: list[Candidate]) -> list[Question]:
        """"Which start method?" for every start whose method the code does not set on every path, and "is the
        lock one object in both processes?" for every candidate whose every pair holds a lock in common."""
        out = []
        pc = [c for c in cands if isinstance(c, ProcessCandidate)]
        # each question's stable subject, for ``answer_question`` (``deploy/answers.py``): never serialised, so the
        # facts' JSON keeps its bytes
        subjects = self._question_subjects = {}
        for i, mq in enumerate(self._process_sharing.get("method_questions", []), 1):
            qid = f"QP{i}"
            subjects[qid] = (("process_target", f"process_target:{mq['function']}#{mq['object']}")
                             if mq.get("kind") == "target" and mq.get("object") else
                             ("process_target", f"process_target:{mq['function']}") if mq.get("kind") == "target"
                             else ("start_method", f"start_method:{mq['function']}"))
            states = list(mq["states"])
            for c in pc:
                if c.inherited and any(mq["start"] in ev for p in c.process_contexts
                                       for ev in getattr(self._pctx_by_id().get(p), "evidence", [])):
                    states.append(c.state)
                    c.depends_on_sharing = True
                    if not c.question:
                        c.question = qid
            out.append(Question(qid, mq["text"], mq["function"], sorted(set(states)), [mq["start"]]))
        n = 0
        for c in pc:
            if not c.lock_question or getattr(c, "_lock_answer", None) is not None:
                continue                          # answered: no question (the note and rank say what it decided)
            n += 1
            qid = f"QL{n}"
            subjects[qid] = ("process_lock", f"process_lock:{c.state}")
            ev = [f"{c.state}: {p[0].function}:{p[0].line} ({p[0].context}) / {p[1].function}:{p[1].line} "
                  f"({p[1].context}), locks {', '.join(sorted(set(p[0].locks) & set(p[1].locks)))}" for p in c.pairs[:6]]
            out.append(Question(qid, c.lock_question, c.state, [c.state], ev))
            if not c.question:
                c.question = qid
        return out

    def _pctx_by_id(self) -> dict:
        return {c.id: c for c in self._process_sharing.get("contexts", [])}

    def _candidate(self, state: str, kind: str, pairs: list, live: list) -> Candidate:
        ctx_ids = sorted({x[0].id for p in pairs for x in p})
        involved = [x for x in live if x[0].id in ctx_ids]
        common = frozenset.intersection(*[x[3] for x in involved]) if involved else frozenset()
        wl = [x[3] for x in involved if x[1].rw == "write"]
        wcommon = frozenset.intersection(*wl) if wl else frozenset()
        sample, pairs_total = self._sample(pairs)
        accs, seen = [], set()
        # one access reached through several owner nodes with different locksets is one access per lockset: which
        # one survived used to follow the worklist (the hash seed), and with it whether "one write lacks a lock
        # another write holds". Ordered by ``_raw_order``: fewest locks first
        for x in sorted(involved, key=_raw_order):
            k = (x[0].id, x[2], x[1].line, x[1].rw, tuple(sorted(x[3])))
            if k not in seen:
                seen.add(k)
                a = self._access(x)
                a.path = []                       # paths are kept on the sample pairs only
                accs.append(a)
        # the why-text total: distinct read functions of the uncapped ``accs`` under the same filters
        # ``_reader_union`` applies (rw == "read", ``.$init`` dropped, deployment-dead reads dropped).
        # The deployment answers are applied last (``apply_deployment``), so at candidate-build time the
        # dead-read filter reads the deployment as none -- the no-answer predicate, which is also what the
        # slice snapshot uses when no answers exist.
        from ..deploy.effects import dead_reason
        readers_total = len({a.function for a in accs if a.rw == "read"
                             and not a.function.endswith(".$init")
                             and not dead_reason(getattr(self, "deployment", None) or {},
                                                 a.function, a.file, a.line)})
        notes = []
        if kind != "caller-caller" and all(p[0][2] == p[1][2] and p[0][1].line == p[1][1].line for p in pairs):
            notes.append("every conflicting pair is the same code reached from two contexts")
        if all(p[0][1].sync or p[1][1].sync for p in pairs):
            notes.append("every conflicting pair involves an internally locked queue call on one side")
        if wcommon and not common:
            notes.append(f"every write holds {', '.join(sorted(wcommon))}; only unlocked reads lack it")
        if pairs_total > len(sample):
            notes.append(f"{len(sample)} of {pairs_total} conflicting pairs shown (ranked sample); "
                         f"{pairs_total - len(sample)} unlisted")
        if len(accs) > 20:
            notes.append(f"20 of {len(accs)} accesses shown; {len(accs) - 20} unlisted")
        c = Candidate(state=state, kind=kind, contexts=ctx_ids, pairs=sample, accesses=accs[:20],
                      common_lockset=sorted(common), windows=[], gil="no-window", gil_note="",
                      depends_on_sharing=kind != "cross-context", pairs_total=pairs_total,
                      caller_pairs_total=0, accesses_total=len(accs), readers_total=readers_total,
                      notes=notes, write_lockset=sorted(wcommon))
        self._set_one_loop(c, involved)
        return c

    def _windows(self, c: Candidate, racy: set[str], raw: dict) -> None:
        e = self.e
        fns = sorted({a.function for p in c.pairs for a in p} | {a.function for a in c.accesses
                                                                if c.kind != "cross-context"})
        if c.kind == "cross-context":
            fns = sorted({a.function for a in c.accesses})
        default = "threads"
        models = {ctx_model for ctx_model in self._ctx_models(c)}
        if c.one_loop:
            default = "asyncio"                   # one event loop: a synchronous function never suspends
        elif models and models <= {"gevent"}:
            default = "gevent"
        elif models and models <= {"eventlet"}:
            default = "eventlet"
        out: list[Window] = []
        for q in fns:
            fn = e.fns[q]
            code = self.code(q)
            model = self.model_of(q, default)
            accs = [a for a in fn.accs if a.state in racy and not a.construction]
            if c.state in self._start_sharing:              # its own accesses are kept apart (``_Fn.start_shared_accs``)
                accs += [a for a in fn.start_shared_accs if a.state == c.state]
            if c.state in self._process_sharing.get("items", {}):     # process-shared objects likewise (``_Fn.process_shared_accs``)
                accs += [a for a in fn.process_shared_accs if a.state == c.state]
            mine = [a for a in accs if a.state == c.state]
            if not mine or code is None:
                if mine and code is None:
                    out.append(Window(q, fn.f.rel, "", "", model, None, "no bytecode for this function"))
                continue
            for a in accs:
                if a.idx is None:
                    a.idx = code.find(a)
            seen = set()
            for a in accs:
                for b in accs:
                    # one event loop: the use after a check may be a read of the same item (the item replaced by
                    # another task while this one was suspended: ``self._f = create_future(); await wait([self._f]);
                    # self._f.exception()``)
                    stale = c.one_loop and b.rw == "read" and a.state == b.state == c.state
                    if b is a or (b.rw != "write" and not stale) or (a.state != c.state and b.state != c.state):
                        continue
                    if a.idx is None or b.idx is None or a.idx >= b.idx:
                        continue
                    if a.span == b.span and a.state != b.state:
                        continue                  # one expression, two possible classes of its receiver
                    if a.state == b.state and a.rw == "read" and b.via in _MUTATORS and a.line == b.line:
                        continue                  # the load of the container a call then mutates
                    key = (a.line, a.state, a.rw, b.line, b.state, b.rw)
                    if key in seen:
                        continue
                    seen.add(key)
                    sw, why = code.window(a.idx, b.idx, model)
                    if sw is None and why.startswith("no path"):
                        continue
                    if stale and sw is False:
                        continue                  # two reads with no suspension between them: nothing can change
                    out.append(Window(q, fn.f.rel, f"{a.rw} {a.state} at line {a.line}",
                                      f"{b.rw} {b.state} at line {b.line}", model, sw, why))
        span = self._span_windows(c) if default == "threads" and getattr(self, "supported", False) else []
        in_pairs = {a.function for p in c.pairs for a in p}
        key = lambda w: (w.function not in in_pairs, w.switch is not False, w.function, w.first, w.second)  # noqa: E731
        out.sort(key=key)
        span.sort(key=key)
        # the windows across calls follow the per-function sample (which stays as it was), at least
        # two of them shown when there are any
        c.windows = out[:12] + span[:max(12 - len(out[:12]), 2)]
        out += span
        c._all_windows = out
        same = [w for w in out if c.state in w.first and c.state in w.second and w.first.startswith("read")
                and w.second.startswith("write")]
        c.gil, c.gil_note = self._verdict(out)
        if c.gil == "unreachable" and not c.one_loop and any(
                a.via == "iter" and a.state == c.state for q in fns for a in e.fns[q].accs):
            # the windows judge single accesses, but iterating is not one access: a loop over
            # the item spans switch points (the loop body runs between iterations), so another thread's
            # write lands mid-iteration. On one event loop the verdict stands (no suspension, no race).
            c.gil = "reachable"
            c.gil_note = (f"iteration of {c.state} spans switch points (mutation during iteration raises); "
                          f"the windows above judge single accesses only ({c.gil_note})")
        if c.one_loop:
            c.gil_note = (f"{c.loop_note}; GIL n/a; windows judged by the asyncio rules (a suspension: await, async "
                          f"for/with, yield): " + {
                              "reachable": "a suspension lies inside at least one window",
                              "unreachable": "no window has a suspension between the check and the use, so this "
                                             "is not a race on one event loop",
                              "unknown": "no definite suspension, but at least one window holds an unknown one",
                              "no-window": "no access is followed by a write in the same function: each runs "
                                           "between suspensions; only the order between tasks is open"}[c.gil])
        if same and all(w.switch is False for w in same):
            c.notes.append("every read-then-write of this item has no switch point in between")

    # -- windows across calls --------------------------------------------------------
    def _rev_calls(self) -> dict[str, set]:
        """callee -> the functions that call it (call edges a run follows: "proj", not a coroutine handed to a task
        start)."""
        if not hasattr(self, "_rev_memo"):
            rev: dict[str, set] = {}
            for q, fn in self.e.fns.items():
                for targets, line, held, status, text, span in fn.calls:
                    if status != "proj" or (span is not None and span in fn.task_args):
                        continue
                    for g in targets:
                        rev.setdefault(g, set()).add(q)
            self._rev_memo = rev
        return self._rev_memo

    def _rw_reach(self, state: str) -> tuple[set, set]:
        """(the functions that read ``state`` themselves and never write it -- a *check* a call returns to its
        caller: a getter, ``done()``; one that also writes it reads for its own update, judged inside it; the
        functions that write it themselves or in a function they call -- an *act* one or two calls deep:
        ``set_result`` -> ``_set_done``). Construction aside."""
        memo = self.__dict__.setdefault("_rw_memo", {})
        if state in memo:
            return memo[state]
        rev = self._rev_calls()

        def own(rw):
            return {q for q, fn in self.e.fns.items()
                    if any(a.state == state and a.rw == rw and not a.construction
                           and not str(a.via).startswith("threadlocal:") for a in fn.accs + fn.start_shared_accs
                           + fn.process_shared_accs)}
        readers, writers = own("read"), own("write")
        readers -= writers
        writers |= {p for w in list(writers) for p in rev.get(w, ())}
        memo[state] = (readers, writers)
        return memo[state]

    def _to_exit(self, code: _Code, a: int) -> tuple[bool | None, str]:
        """A switch point (threads) on some path from instruction ``a`` to the function's exit, ``a`` itself
        counting only when its switch comes after its effect."""
        code.classify("threads")
        kind, maybe = code.kind["threads"], code.maybe["threads"]
        for table, verdict in ((kind, True), (maybe, None)):
            for s_, d in sorted(table.items()):
                if s_ < a or (s_ == a and not code._counts_at_start(a, "threads")):
                    continue
                if s_ != a and not (code.reach[a] >> s_) & 1:
                    continue
                return verdict, d + f" (line {code.line(s_)})"
        return False, ""

    def _pseudo(self, fn: _Fn, state: str, rset: set, wset: set) -> tuple[list, list]:
        """Call sites of ``fn`` (calls, property reads and writes) whose callees read / write ``state``: one
        pseudo access each, at the call's instruction (``via`` "call:<callee>")."""
        e, calls = self.e, tuple(self.gil.CALLS) + ("BEFORE_WITH", "BEFORE_ASYNC_WITH")
        if not hasattr(self, "_accessor_fns"):
            self._accessor_fns = ({q for c in e.classes.values() for q in c.setters.values()},
                                  {q for c in e.classes.values() for q in c.props.values()})
        setters, getters = self._accessor_fns
        reads, writes = [], []
        for targets, line, held, status, text, span in fn.calls:
            if status != "proj" or span is None or span in fn.task_args:
                continue
            gs = [g for g in targets if g in e.fns and not (e.fns[g].is_gen or e.fns[g].is_async)]
            if not gs:
                continue
            ops = ("STORE_ATTR",) if all(g in setters for g in gs) else \
                ("LOAD_ATTR",) if all(g in getters for g in gs) else calls
            r = sorted(g for g in gs if g in rset)
            w = sorted(g for g in gs if g in wset)
            if r:
                reads.append(_Acc(state, "read", line, span, ops, held, "call:" + r[0]))
            if w:
                writes.append(_Acc(state, "write", line, span, ops, held, "call:" + w[0]))
        return reads, writes

    def _tail(self, g: str, state: str) -> tuple[bool | None, str]:
        """Inside ``g``: a switch point between some read of ``state`` (its own) and ``g``'s return."""
        memo = self.__dict__.setdefault("_tail_memo", {})
        if (g, state) in memo:
            return memo[(g, state)]
        memo[(g, state)] = (None, "recursion")
        fn, code = self.e.fns[g], self.code(g)
        best: tuple[bool | None, str] = (None, f"no bytecode for {g}") if code is None else (False, "")
        if code is not None:
            reads = [a for a in fn.accs + fn.start_shared_accs + fn.process_shared_accs if a.state == state and a.rw == "read"
                     and not a.construction]
            for a in reads:
                k = code.find(a)
                if k is None:
                    continue
                sw, why = self._to_exit(code, k)
                if sw:
                    best = (True, f"{why} in {g}, after its read")
                    break
                if sw is None:
                    best = (None, why)
        memo[(g, state)] = best
        return best

    def _span_windows(self, c: Candidate) -> list[Window]:
        """A check-then-act on one item that spans calls: in a function the candidate's contexts
        run, a read of the item (its own, or inside a callee: a call or a property read) followed by a write of it
        (its own, or inside a callee: a call or a property write), at least one side inside a callee. Judged by
        the thread rules across the calls: a write inside a Python callee follows the callee's RESUME, a switch
        point before its effect (property setters included); after a read inside a callee, a switch point left in
        the callee, or in the caller up to the write, keeps the window open. Two plain attribute operations with
        no call between them stay as the per-function rule judges them."""
        e, X = self.e, c.state
        rset, wset = self._rw_reach(X)
        reached: set[str] = set()
        for cid in c.contexts:
            reached |= set(self.closures.get(cid, ({}, {}))[0])
        spans = self.__dict__.setdefault("_span_of", {})
        out: list[Window] = []
        rev = self._rev_calls()
        wcall = wset | {p for w in wset for p in rev.get(w, ())}
        for q in sorted(reached & wcall):
            fn, code = e.fns[q], self.code(q)
            if code is None or fn.is_async:
                continue
            pr, pw = self._pseudo(fn, X, rset, wset)
            if not pw and not pr:
                continue
            dr = [a for a in fn.accs + fn.start_shared_accs + fn.process_shared_accs if a.state == X and a.rw == "read"
                  and not a.construction]
            dw = [a for a in fn.accs + fn.start_shared_accs + fn.process_shared_accs if a.state == X and a.rw == "write"
                  and not a.construction]
            seen = set()
            for a in dr + pr:
                ka = code.find(a)
                if ka is None:
                    continue
                for b in dw + pw:
                    if not (a.via.startswith("call:") or b.via.startswith("call:")):
                        continue                  # both its own: the per-function windows judge them
                    kb = code.find(b)
                    if kb is None or ka >= kb:
                        continue
                    key = (a.line, a.via, b.line, b.via)
                    if key in seen:
                        continue
                    seen.add(key)
                    sw, why = code.window(ka, kb, "threads")
                    if sw is None and why.startswith("no path"):
                        continue
                    if sw is not True and b.via.startswith("call:"):
                        sw, why = True, (f"switch point before the write: the RESUME of the Python callee "
                                         f"{b.via[5:]} (line {b.line}), entered after the read")
                    if sw is not True and a.via.startswith("call:"):
                        t, tw = self._tail(a.via[5:], X)
                        if t:
                            sw, why = True, f"switch point after the read: {tw}"
                        elif t is None and sw is False:
                            sw, why = None, f"maybe a switch point after the read inside {a.via[5:]}: {tw}"
                    first = f"read {X} at line {a.line}" + (f" (inside {a.via[5:]})" if a.via.startswith("call:")
                                                            else "")
                    second = f"write {X} at line {b.line}" + (f" (inside {b.via[5:]})" if b.via.startswith("call:")
                                                              else "")
                    w = Window(q, fn.f.rel, first, second, "threads", sw, f"across calls: {why}")
                    spans[id(w)] = {x.via[5:] for x in (a, b) if x.via.startswith("call:")}
                    out.append(w)
        return out

    @staticmethod
    def _verdict(judged: list) -> tuple[str, str]:
        """The GIL verdict over a list of windows: reachable | unknown | unreachable | no-window."""
        if not judged:
            return "no-window", ("no access of this item is followed by a write in the same function: each "
                                 "access is atomic under the GIL; only the order between the contexts is open")
        if any(w.switch is True for w in judged):
            unreach = [w for w in judged if w.switch is False]
            return "reachable", "a switch point exists in at least one window" + (
                f"; {len(unreach)} window(s) have none (GIL-unreachable there)" if unreach else "")
        if any(w.switch is None for w in judged):
            return "unknown", "no definite switch point, but at least one window holds an unknown one"
        return "unreachable", ("no window has a switch point: under the GIL these interleavings cannot happen in "
                               "these functions (real on free-threaded Python)")

    def _ctx_models(self, c: Candidate) -> set[str]:
        return {self._model_of_ctx.get(a.context, "threads") for a in c.accesses if a.context != "caller"}

    def _score(self, c: Candidate) -> None:
        s = 4 if c.kind == "cross-context" and not c.script_only and not c.owner_only else 0
        kinds = set()
        for x in c.contexts:
            cx = self.ctx_by_id.get(x)
            if x != "caller":
                kinds.add("thread" if cx is not None and cx.loop_thread else cx.kind if cx is not None
                          else x.split(":")[0])
        if kinds & {"thread", "greenlet", "async-task"}:
            s += 2
        elif kinds:
            s += 1
        s += {"reachable": 3, "unknown": 1, "unreachable": -3, "no-window": 0, NA_PROCESS_GIL: 3}[c.gil]
        if isinstance(c, ProcessCandidate) and c.lock_question:
            s -= 2                                 # a lock in common lowers the rank, never drops
            if getattr(c, "_lock_answer", None) is True:
                s -= 2                             # answered: one object, held around both accesses
        if any(not (p[0].via in _SYNC or p[1].via in _SYNC) for p in c.pairs):
            s += 1
        if "every conflicting pair is the same code reached from two contexts" in c.notes:
            s -= 2
        if c.caller_caller and c.caller_gil == "reachable" and c.kind != "cross-context":
            s += 1                                 # two user threads, with a switch point in the window
        c.score = s

    def _r86_handed(self, ctx_id: str) -> tuple[set, list, bool]:
        """(The project classes of the objects the starts of thread context ``ctx_id`` hand to it -- the start's
        arguments, the elements of ``args=`` / ``kwargs=`` literals, a bound-method target's receiver, a
        ``threading.Thread`` subclass's own object --, the start sites, several runs?). Several: more than one start
        site, a start inside a loop, or an executor with several workers."""
        e = self.e
        handed: set = set()
        sites: list = []
        calls = self._ctx_start_calls.get(ctx_id, [])
        ctx = self.ctx_by_id[ctx_id]
        several = len(calls) > 1 or (ctx.handoff == "pool" and ctx.workers != 1)
        for fq, c, cid in calls:
            if fq is None or c is None:
                if isinstance(cid, str) and cid in e.classes:
                    handed.add(cid)
                continue
            fn = e.fns[fq]
            sites.append(f"{fn.f.rel}:{c.lineno}")
            if id(c) in fn.loop_calls:
                several = True
            exprs = []
            for a in list(c.args) + [k.value for k in c.keywords]:
                if isinstance(a, ast.Starred):
                    continue
                if isinstance(a, (ast.Tuple, ast.List)):
                    exprs += [x for x in a.elts if not isinstance(x, ast.Starred)]
                elif isinstance(a, ast.Dict):
                    exprs += [v for v in a.values if v is not None]
                elif isinstance(a, ast.Attribute) and e.func_refs(a, fn):
                    exprs.append(a.value)         # a bound-method target: its receiver is handed over
                else:
                    exprs.append(a)
            for x in exprs:
                handed |= {t for t in e.types(x, fn) if t in e.classes}
        todo = list(handed)                       # what those objects hold is handed too (reachable from them)
        while todo:
            h = todo.pop()
            for (o, a), ts in e.attr_types.items():
                if o in e.classes and h in e.mro(o):
                    for t in ts:
                        if t in e.classes and t not in handed:
                            handed.add(t)
                            todo.append(t)
        return handed, sites, several

    def _r86(self, cands: list[Candidate], raw: dict) -> None:
        """Sharing questions about state only the pool's own threads use. A candidate
        that depends on sharing whose every touching context other than the caller is a thread context the project
        starts in the package and hands the object to (the object's class, or the class of an owner attribute the
        access reaches it through, is a class of an object a start of that context passes: a hand-off), and
        whose every caller-context access lies in a function those threads run (the caller reaches the accesses only
        through public entries of the threads' own code). With several runs of those threads (two contexts, or one
        started at several sites, in a loop, or an executor with several workers), the code answers the question:
        the object is shared by construction, so it is not raised (``depends_on_sharing`` False, ``owner_only``
        False, a note says why). With one run, the question stays (answering it "no" could refute) and its text says
        what the code shows. Never a refutation: an answered question only removes a dependency."""
        e = self.e
        self._r86_text: dict[str, str] = {}

        def fits(cls: str, hs: set) -> bool:
            return cls in e.classes and any(cls == h or h in e.mro(cls) for h in hs)

        for c in cands:
            if not c.depends_on_sharing or c.script_only or isinstance(c, ProcessCandidate) or c.state not in raw:
                continue
            xs = [x for x in raw[c.state] if not x[1].construction and not str(x[1].via).startswith("threadlocal:")]
            ts = sorted({x[0].id for x in xs if x[0].id != "caller"})
            if not ts or any(self.ctx_by_id[t].kind != "thread" or self.ctx_by_id[t].origin == "script"
                             or self.ctx_by_id[t].handoff == "loop" for t in ts):
                continue
            reach: set = set()
            for t in ts:
                reach |= set(self.closures[t][0])
            callers = sorted({x[2] for x in xs if x[0].id == "caller"})
            if any(q not in reach for q in callers):
                continue
            info = {t: self._r86_handed(t) for t in ts}
            hs = set().union(*(h for h, _, _ in info.values()))
            cls = c.state.rsplit(".", 1)[0]

            def handed(x) -> bool:
                keys = [k for k in x[5] if k != "?"]
                return all(fits(k.rsplit(".", 1)[0], hs) for k in keys) if keys else fits(cls, hs)
            if not all(handed(x) for x in xs if x[0].id != "caller"):
                continue
            several = len(ts) > 1 or any(sev for _, _, sev in info.values())
            where = "; ".join(f"`{t}` (started at {', '.join(s) or 'its class'}"
                              f"{', several runs' if sev else ''})" for t, (h, s, sev) in sorted(info.items()))
            what = (f"every context touching it is a thread the project starts and hands the object to ({where}), "
                    f"and the caller context reaches its accesses only through functions those threads run "
                    f"({', '.join(callers) or 'none'})")
            if several:
                c.depends_on_sharing = False
                if c.owner_only:
                    c.owner_only = False
                    c.notes = [n for n in c.notes if not n.startswith("owner: every pair has")]
                c.notes.append(f"sharing answered by the code: {what}; the object is shared by construction "
                               f"between several runs of the project's own threads, so no sharing question is raised")
            else:
                self._r86_text[c.state] = (where, callers)
                c.notes.append(f"own threads: {what}; one run of that thread, so the sharing question stays")

    def _questions(self, cands: list[Candidate]) -> list[Question]:
        groups: dict[str, list[Candidate]] = {}
        for c in cands:
            if c.depends_on_sharing:
                groups.setdefault(c.state.rsplit(".", 1)[0], []).append(c)
        out = []
        for i, (owner, cs) in enumerate(sorted(groups.items()), 1):
            held_by = sorted({k for c in cs if c.owner_only for k in c.owners})
            if owner in self.e.classes and held_by:
                text = (f"Is one `{owner}` object used by several threads at once? Each one the project builds "
                        f"belongs to {', '.join('`' + k + '`' for k in held_by)} (its owner); the conflicting "
                        f"pairs need code to use an owner's object outside it, from another thread or task.")
            elif owner in self.e.classes:
                text = f"Is one `{owner}` object used by several threads at once?"
            else:
                text = (f"Do several threads use module `{owner}` at once? It keeps "
                        f"{', '.join('`' + c.state.rsplit('.', 1)[1] + '`' for c in cs)} at module level.")
            r86 = [getattr(self, "_r86_text", {}).get(c.state) for c in cs]
            if r86 and all(r86):                  # what the code shows about the project's own threads
                text += (f" The code shows only the project's own thread using {'them' if len(cs) > 1 else 'it'}: "
                         f"every context touching {'them' if len(cs) > 1 else 'it'} is a thread the project starts "
                         f"once and hands the object to ({'; '.join(sorted({w for w, _ in r86}))}), and the caller "
                         f"context reaches the accesses only through functions that thread runs "
                         f"({', '.join(sorted({q for _, qs in r86 for q in qs}))}); whether user code shares the "
                         f"object is still asked.")
            ev = []
            for c in cs:
                for p in c.pairs[:3]:
                    ev.append(f"{c.state}: {p[0].function} reads at {p[0].file}:{p[0].line}, writes at line "
                              f"{p[1].line} (locks in common: none)")
                for w in c.windows[:3]:
                    ev.append(f"{w.function}: {w.first} -> {w.second}: "
                              f"{'switch point' if w.switch else 'no switch point' if w.switch is False else 'unknown'}")
            qid = f"Q{i}"
            out.append(Question(qid, text, owner, sorted(c.state for c in cs), ev[:12]))
            for c in cs:
                c.question = qid
        return out

    # -- project event loops across the package, ranking only -------------
    def _pl_keys(self, x, fn: _Fn, d: int = 0) -> list[str]:
        """``_Engine.container_keys`` plus two local shapes, for the project-loop overlay only: a local bound by a
        tuple unpacking of attributes (``readers, writers = self.readers, self.writers``) and a local bound to
        ``a if c else b`` of containers (``dest = self.readers if r else self.writers``). Every value must name one."""
        e = self.e
        if d > 6 or fn is None:
            return []
        if isinstance(x, ast.IfExp):
            a, b = self._pl_keys(x.body, fn, d + 1), self._pl_keys(x.orelse, fn, d + 1)
            return sorted(set(a) | set(b)) if a and b else []
        ks = e.container_keys(x, fn)
        if ks or not isinstance(x, ast.Name):
            return ks
        b = e.binder(fn, x.id)
        if b is None or x.id in b.params or x.id in b.for_iters:
            return []
        vals = [(v, None) for v in b.assigns.get(x.id, ()) if not _is_none(v)] + list(b.unpacks.get(x.id, ()))
        out: set[str] = set()
        for v, i in vals:
            if i is not None:
                v = v.elts[i] if isinstance(v, (ast.Tuple, ast.List)) and i < len(v.elts) else None
            ks = self._pl_keys(v, b, d + 1) if isinstance(v, (ast.Attribute, ast.Name, ast.IfExp)) else []
            if not ks:
                return []
            out |= set(ks)
        return sorted(out)

    def _pl_iter_keys(self, it, fn: _Fn, d: int = 0) -> list[str]:
        """The slots a ``for`` iterates (``_iter_keys``), also through ``copy(x)`` / ``copy.copy(x)`` and through a
        local bound only to calls of project functions that return such a container (``todo = self._pop_ready()``
        returning ``self._ready``)."""
        e = self.e
        if d > 5:
            return []
        if isinstance(it, ast.Call):
            f = it.func
            if len(it.args) == 1 and not it.keywords and not isinstance(it.args[0], ast.Starred) and (
                    (isinstance(f, ast.Name) and f.id in _ITER_WRAPPERS) or e.ext_name(f, fn) == "copy.copy"):
                return self._pl_iter_keys(it.args[0], fn, d + 1)
            if isinstance(f, ast.Attribute) and f.attr in ("values", "copy") and not it.args:
                return self._pl_keys(f.value, fn, d + 1)
            targets = [t for t in e.resolve_call(it, fn).targets if t in e.fns]
            out: set[str] = set()
            for t in targets:
                g = e.fns[t]
                for r in g.returns:
                    ks = self._pl_keys(r, g, d + 1)
                    if not ks:
                        return []
                    out |= set(ks)
            return sorted(out)
        if isinstance(it, ast.Name):
            b = e.binder(fn, it.id)
            vals = [v for v in b.assigns.get(it.id, []) if not _is_none(v)] if b is not None \
                and it.id not in b.params else []
            if vals and all(isinstance(v, ast.Call) for v in vals):
                out = set()
                for v in vals:
                    ks = self._pl_iter_keys(v, b, d + 1)
                    if not ks:
                        return []
                    out |= set(ks)
                return sorted(out)
        return self._pl_keys(it, fn, d + 1)

    def _pl_value_slots(self, v, fn: _Fn) -> tuple[list[str], bool]:
        """``_value_slots`` with ``_pl_keys`` for the container (a tuple element taken out of it: ``cb, args =
        readers[fd]``)."""
        if isinstance(v, ast.Subscript) and not isinstance(v.slice, ast.Slice):
            return self._pl_keys(v.value, fn) or self._pl_sel_item(v, fn), False   # ``cb, a = key.data[ev]``
        if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) and \
                v.func.attr in ("pop", "popleft", "popitem", "get", "get_nowait"):
            ks = self._pl_keys(v.func.value, fn) or self._pl_sel_item(v, fn)     # ``key.data.get(ev)``
            return ks, bool(ks) and v.func.attr != "get"
        if isinstance(v, ast.Call) and v.args and _last_name(v.func) in ("heappop", "heapreplace", "heappushpop") \
                and self.e.ext_name(v.func, fn) in _ARG0_GETTERS:
            ks = self._pl_keys(v.args[0], fn)      # ``_, _, cb, args = heapq.heappop(self._timers)``
            return ks, bool(ks)
        if isinstance(v, ast.Attribute):
            return self._pl_sel_data(v, fn), False  # ``cb, args = key.data``
        return [], False

    # -- a textbook reactor's containers (selector data, tuple loop targets, handle objects) ---------------
    def _pl_selector(self, x, fn: _Fn) -> list[str]:
        """The slots of a ``selectors`` selector: an expression every type of which is one of the standard
        library's selector classes (``self._selector = selectors.DefaultSelector()``), as a container of the
        ``data`` its ``register`` / ``modify`` store. [] otherwise."""
        ts = self.e.types(x, fn)
        return self._pl_keys(x, fn) if ts and all(t in _SELECTOR_TYPES for t in ts) else []

    def _pl_lib_stores(self, fn: _Fn) -> list[tuple]:
        """Stores into a selector, by the library's semantics: ``S.register(fileobj, events, data)`` and
        ``S.modify(fileobj, events, data)`` (positional or ``data=``) store ``data`` into ``S``.
        [(container expression, value)]."""
        cache = self.__dict__.setdefault("_pl_libst", {})
        if fn.q not in cache:
            own, out = self._pl_own(fn), []
            for c in fn.call_nodes:
                F = c.func
                if id(c) not in own or not isinstance(F, ast.Attribute) or F.attr not in ("register", "modify") \
                        or any(isinstance(a, ast.Starred) for a in c.args):
                    continue
                data = c.args[2] if len(c.args) >= 3 else next((k.value for k in c.keywords if k.arg == "data"), None)
                if data is not None and self._pl_selector(F.value, fn):
                    vals = self._pl_sel_dict_values(data, fn)
                    out.extend((F.value, v) for v in vals) if vals is not None else out.append((F.value, data))
            cache[fn.q] = out
        return cache[fn.q]

    def _pl_sel_dict_values(self, data, fn: _Fn) -> list | None:
        """Selector data that is a mapping of handles by event (``register(f, ev, {EVENT_READ: h, EVENT_WRITE:
        None})``; ``data = dict(key.data); data[ev] = h; modify(f, mask, data)``): the values it carries, which
        ``key.data[ev]`` / ``key.data.get(ev)`` take out (``_pl_taken_from``, ``_pl_value_slots``). ``data`` is a dict
        display, or a local of ``fn`` bound only to dict displays and copies (``dict(x)``, ``x.copy()``); its values
        are the displays' values and the items ``fn`` stores into the local, never ``None``. None for any other
        value (a reactor's ``data``, stored whole)."""
        def is_copy(v):
            return isinstance(v, ast.Call) and not v.keywords and (
                (isinstance(v.func, ast.Name) and v.func.id == "dict" and len(v.args) <= 1) or
                (isinstance(v.func, ast.Attribute) and v.func.attr == "copy" and not v.args))
        if isinstance(data, ast.Dict):
            binds, items = [data], []
        elif isinstance(data, ast.Name):
            b = self.e.binder(fn, data.id)
            if b is not fn or data.id in fn.params or data.id in fn.other_binds or data.id in fn.unpacks:
                return None
            binds = list(fn.assigns.get(data.id, ()))
            if not binds or not all(isinstance(v, ast.Dict) or is_copy(v) for v in binds):
                return None
            items = [v for c_, v, how in fn.elem_stores if how == "item" and isinstance(c_, ast.Name) and c_.id == data.id]
        else:
            return None
        vals = [v for d in binds if isinstance(d, ast.Dict) for k, v in zip(d.keys, d.values) if k is not None] + items
        return [v for v in vals if not _is_none(v)]

    def _pl_sel_item(self, v, fn: _Fn) -> list[str]:
        """One value of selector data read as a mapping, ``key.data[ev]`` or ``key.data.get(ev)``: the
        selector's slots (``_pl_sel_data``; the values ``_pl_sel_dict_values`` stores); [] otherwise."""
        if isinstance(v, ast.Subscript) and not isinstance(v.slice, ast.Slice):
            return self._pl_sel_data(v.value, fn)
        if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) and v.func.attr == "get" and v.args:
            return self._pl_sel_data(v.func.value, fn)
        return []

    def _pl_sel_data(self, x, fn: _Fn) -> list[str]:
        """``key.data`` of a selector key: the selector's slots, when every binding of ``key`` is one of the
        selector's keys: ``for key, mask in S.select(t)`` (also over a local bound only to ``S.select(...)``),
        ``for key in S.get_map().values()``, or ``key = S.get_key(f)``. [] otherwise."""
        e = self.e
        if not (isinstance(x, ast.Attribute) and x.attr == "data" and isinstance(x.value, ast.Name)):
            return []
        name = x.value.id
        b = e.binder(fn, name)
        if b is None or name in b.params or name in b.unpacks or name == b.self_name:
            return []

        def sel_call(v, meths) -> list[str]:
            if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) and v.func.attr in meths:
                return self._pl_selector(v.func.value, b)
            return []

        def selected(it) -> list[str]:
            ks = sel_call(it, ("select",))
            if ks or not isinstance(it, ast.Name):
                return ks
            lb = e.binder(b, it.id)
            vals = lb.assigns.get(it.id, []) if lb is not None and it.id not in lb.params \
                and it.id not in lb.other_binds else []
            # an empty list or tuple bound on the other path adds no key (``events = self._sel.select(t)``
            # or ``events = []`` when nothing is registered)
            got = [sel_call(v, ("select",)) for v in vals
                   if not (isinstance(v, (ast.List, ast.Tuple)) and not v.elts)]
            return sorted(set().union(*got)) if got and all(got) else []
        srcs = [sel_call(v, ("get_key",)) for v in b.assigns.get(name, ())]
        own = self._pl_own(b)
        for n in ast.walk(b.node):
            if id(n) not in own or not isinstance(n, (ast.For, ast.AsyncFor)):
                continue
            t = n.target
            if isinstance(t, ast.Name) and t.id == name:
                it = n.iter
                ok = isinstance(it, ast.Call) and isinstance(it.func, ast.Attribute) and it.func.attr == "values" \
                    and not it.args
                srcs.append(sel_call(it.func.value, ("get_map",)) if ok else [])
            elif isinstance(t, ast.Tuple) and any(isinstance(x_, ast.Name) and x_.id == name for x_ in t.elts):
                ok = len(t.elts) == 2 and isinstance(t.elts[0], ast.Name) and t.elts[0].id == name
                srcs.append(selected(n.iter) if ok else [])
        if not srcs or not all(srcs):
            return []
        return sorted(set().union(*srcs))

    def _pl_elts(self, v, fn: _Fn) -> list:
        """The values an element stored into a container carries: a tuple's or list's elements, also through a
        local bound only to tuples (``handle = (tm, next(self._tie_break), callback)``; ``heapq.heappush(self._alarms,
        handle)``); the value itself otherwise."""
        if isinstance(v, (ast.Tuple, ast.List)):
            return list(v.elts)
        if isinstance(v, ast.Name):
            b = self.e.binder(fn, v.id)
            vals = b.assigns.get(v.id, []) if b is fn and v.id not in fn.params and v.id not in fn.other_binds else []
            if vals and all(isinstance(x, ast.Tuple) for x in vals):
                return [x for t in vals for x in t.elts]
        return [v]

    def _pl_tuple_target_keys(self, name: str, b: _Fn) -> list[str]:
        """The containers a ``for`` with a tuple target iterates, for a callable that is one element of the
        target (``for cb, args in ready: cb(*args)``, ``ready`` a swapped-out ``self._ready``)."""
        out: set[str] = set()
        own = self._pl_own(b)
        for n in ast.walk(b.node):
            if id(n) in own and isinstance(n, (ast.For, ast.AsyncFor)) and isinstance(n.target, ast.Tuple) \
                    and any(isinstance(x, ast.Name) and x.id == name for x in n.target.elts):
                out |= set(self._pl_iter_keys(n.iter, b))
        return sorted(out)

    def _pl_slot_keys(self, c: ast.Call, fn: _Fn) -> tuple[list[str], bool]:
        """The slots a call calls a stored callable of (``_callee_slots``), plus the overlay's shapes: a loop variable
        over ``copy(self.s)`` or over a returned container, and a callable unpacked from a container element."""
        e = self.e
        res = e.resolve_call(c, fn)
        if res.targets:
            return [], False
        keys, popped = self._callee_slots(c, fn, res)
        if not keys and isinstance(c.func, ast.Attribute):
            return self._pl_sel_data(c.func, fn), False         # ``key.data(mask)``
        if keys or not isinstance(c.func, ast.Name):
            return keys, popped
        b = e.binder(fn, c.func.id)
        if b is None or c.func.id in b.params:
            return [], False
        out: set[str] = set()
        for it in b.for_iters.get(c.func.id, ()):
            out |= set(self._pl_iter_keys(it, b))
        for v, _ in b.unpacks.get(c.func.id, ()):
            ks, p = self._pl_value_slots(v, b)
            out |= set(ks)
            popped |= p
        for v in b.assigns.get(c.func.id, ()):
            out |= set(self._pl_sel_data(v, b))                # ``callback = key.data``
            out |= set(self._pl_sel_item(v, b))                # ``callback = key.data.get(ev)``
        if c.func.id in b.other_binds:
            out |= set(self._pl_tuple_target_keys(c.func.id, b))   # ``for cb, args in ready``
        return sorted(out), popped

    def _pl_refs(self, v, fn: _Fn) -> list[str]:
        """The project functions a stored value names (``func_refs``), also through a local bound only to such
        names (``on_readable = self.on_readable``)."""
        e = self.e
        if isinstance(v, (ast.Attribute, ast.Lambda)) or (isinstance(v, ast.Call) and _last_name(v.func) == "partial"):
            return e.func_refs(v, fn)
        if not isinstance(v, ast.Name):
            return []
        refs = e.func_refs(v, fn)
        if refs:
            return refs
        b = e.binder(fn, v.id)
        vals = b.assigns.get(v.id, []) if b is not None and v.id not in b.params else []
        if vals and all(isinstance(x, (ast.Attribute, ast.Name)) for x in vals):
            return sorted({q for x in vals for q in e.func_refs(x, b)})
        return []

    def _pl_taken_from(self, name: str, fn: _Fn) -> set[tuple]:
        """The containers a local holds an element of, when every binding of it takes one out: a pop
        (``self._ready.popleft()``, ``heapq.heappop(self._h)``, ``x.pop()``, a bound ``get``: ``_pl_taken_cont``), an
        item (``self._d[k]``), one element of such a value unpacked (``_, _, handle = heapq.heappop(self._h)``), or a
        loop over a local list filled only with such values. {(container key, tuple index or None)}; empty
        otherwise."""
        e = self.e
        b = e.binder(fn, name)
        if b is None or name in b.params or name == b.self_name:
            return set()

        def taken(v, g, i=None) -> set:
            if isinstance(v, ast.Subscript) and not isinstance(v.slice, ast.Slice):
                return {(k, i) for k in self._pl_keys(v.value, g) or self._pl_sel_item(v, g)}
            if sk := self._pl_sel_item(v, g) or self._pl_sel_data(v, g):
                return {(k, i) for k in sk}        # ``h = key.data[ev]`` / ``key.data.get(ev)``; ``h = key.data``
            tc = self._pl_taken_cont(v, g)
            return {(k, i) for k in self._pl_keys(tc, g)} if tc is not None else set()
        def listed(it, i=None) -> set:
            """A local list filled only with taken elements (``due.append(heapq.heappop(self.timers))``)."""
            lb = e.binder(b, it.id) if isinstance(it, ast.Name) else None
            inits = [v for v in lb.assigns.get(it.id, ()) if not _is_none(v)] if lb is not None \
                and it.id not in lb.params and it.id not in lb.other_binds else []
            if inits and all(isinstance(v, (ast.List, ast.Tuple)) and not v.elts for v in inits):
                vals = [v for c_, v, _ in lb.elem_stores if isinstance(c_, ast.Name) and c_.id == it.id]
                got = [{(k, i) for k, _ in taken(v, lb)} for v in vals]
                return set().union(*got) if got and all(got) else set()
            return set()
        srcs = [taken(v, b) for v in b.assigns.get(name, ()) if not _is_none(v)]
        srcs += [taken(v, b, i) for v, i in b.unpacks.get(name, ())]
        srcs += [listed(it) for it in b.for_iters.get(name, ())]
        tuple_for = False
        own = self._pl_own(b)
        for n in ast.walk(b.node):                 # ``for _, _, t in due``: element j of the listed tuples
            if id(n) in own and isinstance(n, (ast.For, ast.AsyncFor)) and isinstance(n.target, ast.Tuple):
                js = [j for j, x in enumerate(n.target.elts) if isinstance(x, ast.Name) and x.id == name]
                if js:
                    tuple_for = True
                    srcs.append(listed(n.iter, js[0]) if len(js) == 1 and not any(
                        isinstance(x, ast.Starred) for x in n.target.elts) else set())
        if name in b.other_binds and name not in b.unpacks and not tuple_for:
            srcs.append(set())                     # bound some other way (``with``, a nested target, ...)
        return set().union(*srcs) if srcs and all(srcs) else set()

    def _pl_containers_of(self, name: str, fn: _Fn) -> set[str]:
        """The containers local ``name`` holds an element of: taken out (``_pl_taken_from``), iterated
        directly (``for t in self._timers``; ``for k, v in self._d.items()``), or bound from ``x.get(k[,
        default])``. {container key}. A drain candidate only: the fill rules below still gate the loop."""
        e = self.e
        out = {k for k, _ in self._pl_taken_from(name, fn)}
        b = e.binder(fn, name)
        if b is None or name in b.params or name == b.self_name:
            return out
        for it in b.for_iters.get(name, ()):
            out |= set(self._pl_iter_keys(it, b))
        for it in b.for_pairs.get(name, ()):
            if isinstance(it, ast.Call) and isinstance(it.func, ast.Attribute) and it.func.attr == "items" \
                    and not it.args and not it.keywords:
                out |= set(self._pl_keys(it.func.value, b))
        for v in b.assigns.get(name, ()):
            if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) and v.func.attr == "get" and v.args \
                    and not any(isinstance(a, ast.Starred) for a in v.args):
                out |= set(self._pl_keys(v.func.value, b))
        return out

    def _pl_rebind_locals(self, fn: _Fn) -> dict[str, list[str]]:
        """Locals of ``fn`` copied out of a container and written back (``ts = list(self._t); ...;
        self._t = ts``): local -> the slot keys written back. ``_pl_elem_classes`` reads appends to such a local
        as elements of the slot."""
        e = self.e
        out: dict[str, list[str]] = {}
        for t, v, _ in fn.attr_assigns:
            if v is None or not isinstance(v, ast.Name) or v.id in fn.params:
                continue
            slots = self._pl_keys(t, fn)
            if not slots:
                continue
            b = e.binder(fn, v.id)
            if b is None or v.id in b.params:
                continue
            copied = False
            for src in b.assigns.get(v.id, ()):
                if _is_none(src):
                    continue
                if isinstance(src, ast.Call) and isinstance(src.func, ast.Name) and src.func.id == "list" \
                        and len(src.args) == 1 and not src.keywords \
                        and not isinstance(src.args[0], ast.Starred) and e.binder(b, "list") is None:
                    arg = src.args[0]
                elif isinstance(src, ast.Call) and isinstance(src.func, ast.Attribute) \
                        and src.func.attr == "copy" and not src.args and not src.keywords:
                    arg = src.func.value
                elif isinstance(src, ast.Subscript) and isinstance(src.slice, ast.Slice) \
                        and src.slice.lower is None and src.slice.upper is None and src.slice.step is None:
                    arg = src.value
                else:
                    continue
                if set(self._pl_keys(arg, b)) & set(slots):
                    copied = True
            if copied:
                out.setdefault(v.id, []).extend(k for k in slots if k not in out.get(v.id, ()))
        return out

    def _pl_elem_classes(self, key: str, index, d: int = 0) -> set[str]:
        """The project classes of the elements stored into container ``key`` (of element ``index`` of the
        tuples stored, when ``index`` is not None): ``self._ready.append(Handle(cb, args))``, ``heapq.heappush(
        self._h, (when, seq, timer))``, a value itself taken out of another container (``self._ready.append(
        timer)``, ``_, _, timer = heapq.heappop(self._h)``), and an append to a local copied out of the slot
        and written back (``ts = list(self._t); ts.append(v); self._t = ts``). Every stored value must have one;
        empty otherwise."""
        cache = self.__dict__.setdefault("_pl_ecls", {})
        if (key, index) in cache:
            return cache[(key, index)]
        cache[(key, index)] = set()                # a cycle gives nothing
        if d > 4:
            return set()
        e = self.e
        out: set[str] = set()
        ok = True
        for fn in e.fns.values():
            own = self._pl_own(fn)
            for cont, val in [(c_, v) for c_, v, _ in fn.elem_stores if id(v) in own] + self._pl_lib_stores(fn):
                if key not in self._pl_keys(cont, fn):
                    continue
                v = val
                if index is not None:
                    v = v.elts[index] if isinstance(v, ast.Tuple) and index < len(v.elts) \
                        and not any(isinstance(x, ast.Starred) for x in v.elts) else None
                cs = {t for t in e.types(v, fn) if t in e.classes} if v is not None else set()
                if not cs and isinstance(v, ast.Name):
                    for k2, i2 in sorted(self._pl_taken_from(v.id, fn), key=str):
                        cs |= self._pl_elem_classes(k2, i2, d + 1)
                if not cs:
                    ok = False
                out |= cs
        for fn in e.fns.values():          # copy-append-rebind: appends to the copied-out local
            rebind = self._pl_rebind_locals(fn)
            if not rebind:
                continue
            own = self._pl_own(fn)
            for cont, val, _ in fn.elem_stores:
                if not isinstance(cont, ast.Name) or cont.id not in rebind or id(val) not in own:
                    continue
                if key not in rebind[cont.id]:
                    continue
                v = val
                if index is not None:
                    v = v.elts[index] if isinstance(v, ast.Tuple) and index < len(v.elts) \
                        and not any(isinstance(x, ast.Starred) for x in v.elts) else None
                cs = {t for t in e.types(v, fn) if t in e.classes} if v is not None else set()
                if not cs and isinstance(v, ast.Name):
                    for k2, i2 in sorted(self._pl_taken_from(v.id, fn), key=str):
                        cs |= self._pl_elem_classes(k2, i2, d + 1)
                if not cs:
                    ok = False
                out |= cs
        cache[(key, index)] = out if ok else set()
        return cache[(key, index)]

    def _pl_elem_slot_calls(self, q: str) -> list[tuple]:
        """The calls method ``q`` makes of a callable its object stores: ``self.attr(...)`` with ``attr`` no
        method or property of the class (``self._callback(*self._args)``), outside ``except`` handlers.
        [(slot key, line)]."""
        e = self.e
        g = e.fns.get(q)
        if g is None or g.self_name is None or g.cls_receiver or g.cls is None or g.self_name in g.assigns \
                or g.self_name in g.other_binds:
            return []
        own, exc, out = self._pl_own(g), self._pl_except_calls(g), []

        def stored(x) -> str | None:
            """``self.attr`` with ``attr`` no method or property of the class."""
            if not isinstance(x, ast.Attribute) or not isinstance(x.value, ast.Name) or x.value.id != g.self_name \
                    or e.is_method(g.cls, x.attr) or e.prop(g.cls, x.attr):
                return None
            return x.attr

        def alias(name) -> str | None:
            """A local bound only to one such attribute (``cb = self._callback``; ``cb, args = self._callback,
            self._args``): ``cb(*args)`` calls it."""
            if e.binder(g, name) is not g or name in g.params or name in g.for_iters:
                return None
            got = [stored(v) for v in g.assigns.get(name, ())]
            for v, i in g.unpacks.get(name, ()):
                got.append(stored(v.elts[i]) if isinstance(v, (ast.Tuple, ast.List)) and i < len(v.elts)
                           and not any(isinstance(x, ast.Starred) for x in v.elts) else None)
            if name in g.other_binds and name not in g.unpacks:
                got.append(None)
            return got[0] if got and all(got) and len(set(got)) == 1 else None
        for c in g.call_nodes:
            F = c.func
            if id(c) not in own or id(c) in exc:
                continue
            attr = stored(F) if isinstance(F, ast.Attribute) else alias(F.id) if isinstance(F, ast.Name) else None
            if attr is None:
                continue
            k = f"{e.owners(g.cls, attr)[0]}.{attr}"
            out.append((e.canon.get(k, k), c.lineno))
        return out

    def _pl_attr_pairs(self, fn: _Fn) -> list[tuple]:
        """``fn``'s attribute assignments with a value (``attr_assigns``), and each element of a tuple
        assignment of a tuple display (``self._callback, self._args = callback, args``), which ``attr_assigns``
        records with no value. [(target, value)]."""
        cache = self.__dict__.setdefault("_pl_apairs", {})
        if fn.q not in cache:
            own = self._pl_own(fn)
            out = [(t, v) for t, v, _ in fn.attr_assigns if v is not None and id(t) in own]
            for n in ast.walk(fn.node):
                if id(n) not in own or not isinstance(n, ast.Assign) or not isinstance(n.value, (ast.Tuple, ast.List)):
                    continue
                for t in n.targets:
                    if isinstance(t, (ast.Tuple, ast.List)) and len(t.elts) == len(n.value.elts) and not any(
                            isinstance(x, ast.Starred) for x in list(t.elts) + list(n.value.elts)):
                        out += [(a, v) for a, v in zip(t.elts, n.value.elts) if isinstance(a, ast.Attribute)]
            cache[fn.q] = out
        return cache[fn.q]

    def _pl_param_calls(self, calls: list, drains: dict, callables_stored) -> dict[str, list]:
        """What a call of a parameter runs, for the runs of a project loop: function -> [(callee,
        line)]. The parameter may be the calling function's own or an enclosing function's (a closure variable:
        an accept handler defined in ``add_accept_handler(sock, callback)`` calling ``callback(conn, addr)``; a
        ``wrapper`` defined in ``_run_callback(self, callback)`` calling ``callback()``), and the call graph leaves it
        unresolved. Its callees are the callables the resolved call sites pass for it: a project function or bound
        method (``add_accept_handler(sock, self._handle_connection)``), through wrappers and ``partial``, forwarded
        through the callers' own parameters, or read from a slot the project stores callables into (``callback =
        self._write_callback``, filled by ``write(data, callback)``'s callers). A drained slot's callables are runs of
        their own (``_run_callback(self._callbacks.popleft())``), never part of the run that calls them."""
        e = self.e
        fns = e.fns
        called: dict[tuple, dict] = {}             # (binder, parameter) -> {calling function: line}
        for fn in fns.values():
            own = self._pl_own(fn)
            for c in fn.call_nodes:
                if id(c) in own and isinstance(c.func, ast.Name):
                    b = e.binder(fn, c.func.id)
                    if b is not None and c.func.id in b.params and c.func.id != b.self_name \
                            and not e.resolve_call(c, fn).targets:
                        called.setdefault((b.q, c.func.id), {}).setdefault(fn.q, c.lineno)
        if not called:
            return {}
        stored: dict | None = None
        need = set(called)
        src: dict[tuple, set] = {}
        fwd: dict[tuple, set] = {}
        for _ in range(len(fns) + 1):
            changed = False
            for fn, c, r in calls:
                if not r.targets or id(c) not in self._pl_own(fn):
                    continue
                for g in r.targets:
                    if g not in fns:
                        continue
                    for pn in fns[g].params:
                        if (g, pn) not in need:
                            continue
                        a = _pl_param_arg(e, c, g, pn, r.bound, fn)
                        if a is None:
                            continue
                        a = self._pl_unwrap(a, fn)
                        bb = e.binder(fn, a.id) if isinstance(a, ast.Name) else None
                        if bb is not None and a.id in bb.params and a.id != bb.self_name:
                            key = (bb.q, a.id)
                            if key not in fwd.setdefault((g, pn), set()):
                                fwd[(g, pn)].add(key)
                                need.add(key)
                                changed = True
                            continue
                        new = set(self._pl_refs(a, fn))
                        if not new:
                            ks, _ = self._pl_arg_slots(a, fn)
                            ks = [k for k in ks if k not in drains]
                            if ks:
                                if stored is None:
                                    stored = callables_stored(None)
                                new = {q for k in ks for q in stored.get(k, ())}
                        new = {q for q in new if q in fns} - src.get((g, pn), set())
                        if new:
                            src.setdefault((g, pn), set()).update(new)
                            changed = True
            if not changed:
                break
        out: dict[str, list] = {}
        for key, callers in sorted(called.items()):
            seen, work, ts = {key}, [key], set()
            while work:
                k = work.pop()
                ts |= src.get(k, set())
                for k2 in fwd.get(k, ()):
                    if k2 not in seen:
                        seen.add(k2)
                        work.append(k2)
            for q, line in callers.items():
                out.setdefault(q, []).extend((t, line) for t in sorted(ts))
        return out

    def _pl_closure(self, entries: list[str], pcall: dict | None = None, skip=(),
                    skip_arg: bool = False) -> tuple[dict, dict]:
        """What one run of a project loop reaches: ``closure``'s call edges (not a drain's: each drained callable is
        a run of its own), plus the overlay's own edge, a call of a local bound to one method of a typed receiver
        (``cycle_poll_start = cycle.on_poll_start``, then ``cycle_poll_start()``), which the call graph leaves
        unresolved. ``skip_arg``: also skip ``arg:`` edges (passing a callable as an argument does not run
        it: a scheduler step's closure is what the step synchronously executes). Returns (function -> None,
        function -> (caller, line)), the shapes ``path`` reads."""
        e = self.e
        spawners = set(getattr(self, "spawners", {}))
        seen = {q: None for q in sorted(entries) if q in e.fns}
        parent: dict[str, tuple] = {}
        work = list(seen)
        while work:
            q = work.pop()
            fn = e.fns[q]
            out = []
            for targets, line, held, status, text, span in fn.calls:
                if status.startswith("arg:") and set(status[4:].split(",")) & spawners:
                    continue
                if skip_arg and status.startswith("arg:"):
                    continue
                if span is not None and span in fn.task_args:
                    continue
                if status.startswith("drain:"):
                    continue                      # a drained callable is a run of its own, not part of this one
                if (q, line) in skip:
                    continue                      # a stored callable an element method calls is a run of its own
                out += [(g, line) for g in targets]
            own = self._pl_own(fn)
            for c in fn.call_nodes:
                if id(c) in own and (q, c.lineno) not in skip:
                    out += [(g, c.lineno) for g in self._pl_extra_targets(c, fn)]
            out += (pcall or {}).get(q, [])        # a call of a parameter: what the callers pass
            for g, line in out:
                if g in e.fns and g not in seen:
                    seen[g] = None
                    parent[g] = (q, line)
                    work.append(g)
        return seen, parent

    def _pl_extra_targets(self, c: ast.Call, fn: _Fn) -> list[str]:
        """The overlay's own call edges, beside the call graph's: a call of a local bound only to project
        functions or to methods of typed receivers (``poll_fun = poll2`` / ``poll_fun = poll``, then ``poll_fun(t, m)``;
        ``cycle_poll_start = cycle.on_poll_start``), which the call graph leaves unresolved; and ``self.m()`` reaching,
        for each subclass of the method's class, the ``m`` that subclass inherits, a mixin's included
        (``class trigger(_triggerbase, file_dispatcher)``: ``dispatcher.handle_read_event``'s ``self.handle_read()``
        runs ``_triggerbase.handle_read``), where the call graph adds only methods defined in the subclasses; and
        a modelled library method run on ``self`` (``asynchat.async_chat.handle_read(self)``) reaching the
        methods of ``self`` the library calls (``_pl_lib_self_call``)."""
        e = self.e
        out: list[str] = []
        F = c.func
        if isinstance(F, ast.Name):
            if e.resolve_call(c, fn).targets:
                return []
            b = e.binder(fn, F.id)
            vals = b.assigns.get(F.id, []) if b is not None and F.id not in b.params else []
            if vals and all(isinstance(v, (ast.Name, ast.Attribute)) for v in vals):
                refs = [e.func_refs(v, b) for v in vals]
                if all(refs):
                    out = sorted({q for r in refs for q in r})
        elif isinstance(F, ast.Attribute) and isinstance(F.value, ast.Name):
            b = e.binder(fn, F.value.id)
            if b is not None and b.cls and F.value.id == b.self_name and not b.cls_receiver \
                    and F.value.id not in b.assigns and F.value.id not in b.other_binds and e.is_method(b.cls, F.attr):
                out = sorted({t for s in e.subclasses(b.cls) for t in [e.lookup(s, F.attr)] if t})
        if isinstance(F, ast.Attribute):
            out = sorted(set(out) | set(self._pl_lib_self_call(c, fn)))     # a library method run on self
        return [q for q in out if q in e.fns]

    def _pl_except_calls(self, fn: _Fn) -> set[int]:
        """Ids of the calls in ``fn``'s own body that sit inside an ``except`` handler: they run only when something
        failed, so a stored callable called there is reported to, not run as the loop's work."""
        cache = self.__dict__.setdefault("_pl_exc_ids", {})
        if fn.q not in cache:
            own, out = self._pl_own(fn), set()
            for n in ast.walk(fn.node):
                if isinstance(n, ast.ExceptHandler) and id(n) in own:
                    for s in n.body:
                        stack = [s]
                        while stack:
                            x = stack.pop()
                            if id(x) not in own:
                                continue
                            if isinstance(x, ast.Call):
                                out.add(id(x))
                            stack.extend(ast.iter_child_nodes(x))
            cache[fn.q] = out
        return cache[fn.q]

    def _pl_work_spans(self, fn: _Fn) -> set:
        """Spans of the calls in ``fn``'s own body that run inside a while loop that keeps taking work (for
        precision), which the overlay uses wherever the project-loop rules use ``while_spans``. Not one:
        - a *backlog* loop, whose test reads a container the loop body takes items out of (``while self._pending[t]:
          ... self._get_pending_msg(t)``, ``while self._free_list and self._requests: ... self._requests.popleft()``,
          also one call deep): it stops when the backlog is empty, and runs inside whatever called it;
        - for a given call, a while loop the call's own block leaves right after it (a trailing ``break``,
          ``return`` or ``raise``: ``while 1: R = self._resource.get() ... R = self.prepare(R); break``, a retry
          loop that takes one item and stops)."""
        cache = self.__dict__.setdefault("_pl_work", {})
        if fn.q in cache:
            return cache[fn.q]
        e = self.e
        own = self._pl_own(fn)
        parents: dict[int, object] = {}
        for n in ast.walk(fn.node):
            if n is fn.node or id(n) in own:
                for ch in ast.iter_child_nodes(n):
                    parents[id(ch)] = n
        pops = ("pop", "popleft", "popitem", "get_nowait")

        def keys_of(x, g):
            ks = set(self._pl_keys(x, g))
            if isinstance(x, ast.Subscript):
                ks |= set(self._pl_keys(x.value, g))
            return ks

        def popped_in(nodes, g, deep):
            out = set()
            for n in nodes:
                for c in ast.walk(n):
                    if not isinstance(c, ast.Call):
                        continue
                    if isinstance(c.func, ast.Attribute) and c.func.attr in pops:
                        out |= keys_of(c.func.value, g)
                    elif c.args and _last_name(c.func) in ("heappop", "heapreplace", "heappushpop"):
                        out |= keys_of(c.args[0], g)
                    if deep:
                        for t in e.resolve_call(c, g).targets:
                            if t in e.fns and t != g.q:
                                out |= popped_in([e.fns[t].node], e.fns[t], False)
            return out
        backlog: dict[int, bool] = {}
        for w in ast.walk(fn.node):
            if isinstance(w, ast.While) and id(w) in own:
                tk = set()
                for x in ast.walk(w.test):
                    if isinstance(x, (ast.Attribute, ast.Name, ast.Subscript)):
                        tk |= keys_of(x, fn)
                backlog[id(w)] = bool(tk & popped_in(w.body, fn, True))
        out = set()
        for c in fn.call_nodes:
            if id(c) not in own:
                continue
            node, brk, leave, ok = c, False, False, False
            while id(node) in parents and not ok:
                par = parents[id(node)]
                for field in ("body", "orelse", "finalbody"):
                    blk = getattr(par, field, None)
                    if isinstance(blk, list):
                        i = next((i for i, x in enumerate(blk) if x is node), None)
                        if i is not None and i + 1 < len(blk):
                            last = blk[-1]
                            leave |= isinstance(last, (ast.Return, ast.Raise))
                            brk |= isinstance(last, ast.Break)
                if isinstance(par, (ast.For, ast.AsyncFor, ast.While)) and (
                        any(x is node for x in par.body) or node is getattr(par, "test", None)):
                    if isinstance(par, ast.While) and not brk and not leave and not backlog.get(id(par)):
                        ok = True
                    brk = False                    # a break leaves only the innermost loop
                node = par
            if ok:
                out.add(_span(c))
        cache[fn.q] = out
        return out

    def _pl_arg_slots(self, a, fn: _Fn) -> tuple[list[str], bool]:
        """The slots an argument value is taken from, for a helper that calls its parameter
        (``self._run_callback(self._callbacks.popleft())``): ``_callee_slots``' value shapes, applied to the
        argument instead of the called expression. An argument naming a function or method is no slot value."""
        e = self.e
        if a is None or e.func_refs(a, fn):
            return [], False
        if isinstance(a, ast.Name):
            b = e.binder(fn, a.id)
            if b is None or a.id in b.params:
                return [], False
            keys, popped = set(), False
            for v in b.assigns.get(a.id, ()):
                ks, p = self._value_slots(v, b)
                keys |= set(ks)
                popped |= p and bool(ks)
            for it in b.for_iters.get(a.id, ()):
                keys |= set(self._pl_iter_keys(it, b))
            for v, _ in b.unpacks.get(a.id, ()):
                ks, p = self._pl_value_slots(v, b)
                keys |= set(ks)
                popped |= p
            for v in b.assigns.get(a.id, ()):
                keys |= set(self._pl_sel_data(v, b))           # ``callback = key.data``
            return sorted(keys), popped
        if isinstance(a, ast.Attribute) and (ks := self._pl_sel_data(a, fn)):
            return ks, False                                  # ``self._run(key.data)``
        if isinstance(a, (ast.Attribute, ast.Subscript, ast.Call)):
            return self._value_slots(a, fn)
        return [], False

    def _pl_wrappers(self) -> dict[str, str]:
        """Project functions that return a callable of one of their parameters: every ``return`` gives the
        parameter itself, ``functools.partial(p, ...)``, a lambda that calls it, or a function defined inside that
        calls it (``stack_context.wrap(fn)`` returning ``fn`` or a nested ``wrapped`` that calls ``fn(*args)``).
        function -> that parameter. A callable passed through one is still the parameter's callable."""
        e = self.e
        if "_pl_wrap" in self.__dict__:
            return self._pl_wrap
        out: dict[str, str] = {}

        def calls_name(node, name, owner):
            for n in ast.walk(node):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == name:
                    return True
            return False
        for fn in e.fns.values():
            own = self._pl_own(fn)
            rets = [r for r in fn.returns if id(r) in own]
            if not rets:
                continue
            ps = [x for x in fn.positional if x != fn.self_name]
            for p in ps:
                if p in fn.assigns or p in fn.other_binds:
                    continue
                ok = True
                for r in rets:
                    if isinstance(r, ast.Name) and r.id == p:
                        continue
                    if isinstance(r, ast.Call) and self._pl_partial(r, fn) and r.args \
                            and isinstance(r.args[0], ast.Name) and r.args[0].id == p:
                        continue
                    if isinstance(r, ast.Call) and self._pl_partial(r, fn) and self._pl_bound_call(r, p, fn):
                        continue
                    if isinstance(r, ast.Lambda) and calls_name(r.body, p, fn):
                        continue
                    if isinstance(r, ast.Name):
                        nd = [q for q in e.func_refs(r, fn) if q in e.fns and e.fns[q].outer == fn.q]
                        if nd and all(any(isinstance(c.func, ast.Name) and c.func.id == p
                                          and e.binder(e.fns[q], p) is fn for c in e.fns[q].call_nodes) for q in nd):
                            continue
                    ok = False
                    break
                if ok:
                    out[fn.q] = p
                    break
        self._pl_wrap = out
        return out

    def _pl_partial(self, c: ast.Call, fn: _Fn) -> bool:
        """A call that builds a ``functools.partial``: ``partial(f, ...)`` itself, or the constructor of a project class
        deriving from it (tornado <= 4.0's ``class _StackContextWrapper(functools.partial)``, built as
        ``_StackContextWrapper(fn)``). Calling the object calls ``f`` with the bound arguments first."""
        e = self.e
        if _last_name(c.func) == "partial":
            return True
        r = e.expr_ref(c.func, fn) if isinstance(c.func, (ast.Name, ast.Attribute)) else None
        return bool(r and r[0] == "class" and any(b == "functools.partial" for x in e.mro(r[1])
                                                  for b in e.classes[x].ext_bases))

    def _pl_bound_call(self, r: ast.Call, p: str, fn: _Fn) -> bool:
        """``partial(g, ..., p, ...)`` (or a partial subclass) returned by ``fn``, where ``g`` is a function defined in
        ``fn`` that calls the argument bound at ``p``'s position: by name (``def wrapped(callback,
        contexts, *args)``: ``callback(*args)``), or, past its positional parameters, through its ``*args``
        (``callback, contexts, args = args[0], args[1], args[2:]``; ``callback(*args)``). Calling the returned object
        calls ``p``."""
        e = self.e
        if not r.args or any(isinstance(a, ast.Starred) for a in r.args[1:]):
            return False
        js = [j for j, a in enumerate(r.args[1:]) if isinstance(a, ast.Name) and a.id == p]
        nd = [q for q in e.func_refs(r.args[0], fn) if q in e.fns and e.fns[q].outer == fn.q]
        if len(js) != 1 or len(nd) != 1:
            return False
        g, j = e.fns[nd[0]], js[0]
        names: set[str] = set()
        if j < len(g.positional):
            names.add(g.positional[j])
        elif g.node.args.vararg is not None:
            va, k = g.node.args.vararg.arg, j - len(g.positional)

            def is_k(x):
                return isinstance(x, ast.Subscript) and isinstance(x.value, ast.Name) and x.value.id == va \
                    and isinstance(x.slice, ast.Constant) and x.slice.value == k
            for n, vals in g.assigns.items():
                if any(is_k(v) for v in vals):
                    names.add(n)
            for n, vals in g.unpacks.items():
                for v, i in vals:
                    if isinstance(v, (ast.Tuple, ast.List)) and i is not None and i < len(v.elts) and is_k(v.elts[i]):
                        names.add(n)
        own = self._pl_own(g)
        return any(id(c) in own and isinstance(c.func, ast.Name) and c.func.id in names and e.binder(g, c.func.id) is g
                   for c in g.call_nodes)

    def _pl_unwrap(self, v, fn: _Fn):
        """The callable a stored value wraps: ``functools.partial(f, ...)`` is ``f``, and a call of a project
        wrapper (``_pl_wrappers``) is its argument for the wrapped parameter, repeatedly
        (``partial(stack_context.wrap(callback), *args)`` is ``callback``)."""
        e = self.e
        wr = self._pl_wrappers()
        for _ in range(6):
            if not isinstance(v, ast.Call):
                break
            if self._pl_partial(v, fn) and v.args and not isinstance(v.args[0], ast.Starred):
                v = v.args[0]
                continue
            res = e.resolve_call(v, fn)
            ts = [t for t in res.targets if t in wr]
            if not ts or len(ts) != len(res.targets):
                break
            args = {id(a): a for t in ts for a in [_pl_param_arg(e, v, t, wr[t], res.bound, fn)] if a is not None}
            if len(args) != 1:
                break
            v = next(iter(args.values()))
        return v

    def _pl_own(self, fn: _Fn) -> set[int]:
        """Ids of the nodes of ``fn``'s own body, never those of a function, class or lambda defined in it, at any
        depth (``_own_nodes`` keeps the body of a def that is a direct statement of the body). The overlay attributes
        a call, store or use to the innermost function that holds it."""
        cache = self.__dict__.setdefault("_pl_own_ids", {})
        if fn.q not in cache:
            body = fn.node.body
            stack, out = list(body) if isinstance(body, list) else [body], set()
            while stack:
                n = stack.pop()
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                    continue
                out.add(id(n))
                stack.extend(ast.iter_child_nodes(n))
            cache[fn.q] = out
        return cache[fn.q]

    def _pl_holders(self, x, keys, fn: _Fn) -> dict[str, set]:
        """For a slot value ``o.attr`` (called, or passed to a helper that calls it) whose slot is an
        attribute of ``o``'s class: the containers ``o`` is taken out of, when every binding of ``o`` is one: a
        pop of a container (``o = heapq.heappop(self._timeouts)``, ``self.q.popleft()``, ``self.d[k]``), or a loop
        over a container or over a local list filled only with such pops (``due.append(heapq.heappop(self._timeouts))``;
        ``for o in due``). slot -> container keys; {} otherwise. The callable is the object's, the object the
        container's: the container's loop runs it."""
        e = self.e
        if not (isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name)):
            return {}
        b = e.binder(fn, x.value.id)
        name = x.value.id
        if b is None or name in b.params or name in b.other_binds or name == b.self_name:
            return {}
        pops = ("pop", "popleft", "popitem", "get_nowait")

        def cont(ce, g) -> set:
            ks = self._pl_keys(ce, g)
            cls_ = {t for t in e.elems(ce, g)[0] if t in e.classes}
            return {(k, c_) for k in ks for c_ in cls_} | {(k, None) for k in ks if not cls_}

        def taken(v, g) -> set:
            if isinstance(v, ast.Subscript) and not isinstance(v.slice, ast.Slice):
                return cont(v.value, g)
            if isinstance(v, ast.Call):
                if isinstance(v.func, ast.Attribute) and v.func.attr in pops:
                    return cont(v.func.value, g)
                if v.args and _last_name(v.func) in ("heappop", "heapreplace", "heappushpop") \
                        and e.ext_name(v.func, g) in _ARG0_GETTERS:
                    return cont(v.args[0], g)
            return set()

        def iterated(it, g) -> set:
            if isinstance(it, ast.Name):
                lb = e.binder(g, it.id)
                if lb is None or it.id in lb.params or it.id in lb.other_binds:
                    return set()
                inits = [v for v in lb.assigns.get(it.id, ()) if not _is_none(v)]
                if inits and all(isinstance(v, (ast.List, ast.Tuple)) and not v.elts for v in inits):
                    vals = [v for c_, v, _ in lb.elem_stores if isinstance(c_, ast.Name) and c_.id == it.id]
                    out: set = set()
                    for v in vals:
                        t = taken(v, lb)
                        if not t:
                            return set()
                        out |= t
                    return out
            return cont(it, g) if isinstance(it, (ast.Attribute, ast.Name)) else set()
        srcs = [taken(v, b) for v in b.assigns.get(name, ()) if not _is_none(v)] + \
            [iterated(it, b) for it in b.for_iters.get(name, ())]
        if not srcs or not all(srcs):
            return {}
        pairs = set().union(*srcs)
        hs = {k for k, _ in pairs}
        if not keys:                               # the element's class, from the containers' element classes
            cs = {c_ for _, c_ in pairs}
            if None in cs or e.is_method(next(iter(cs)), x.attr) if cs else True:
                return {}
            keys = sorted({e.canon.get(f"{o}.{x.attr}", f"{o}.{x.attr}") for c_ in cs for o in e.owners(c_, x.attr)[:1]})
        return {k: hs for k in keys if k.rsplit(".", 1)[1] == x.attr and k not in hs}

    _EXECUTOR_FUTURES = {"ext:submit", "ext:run_coroutine_threadsafe"}   # a call that returns an executor's future
    _LOOP_FUTURES = {"ext:create_future", "ext:ensure_future", "ext:create_task", "ext:wrap_future"}

    def _pl_done_threads(self) -> tuple[set, list]:
        """The functions a done-callback runs when the future it is registered on may be completed
        by another thread. ``f.add_done_callback(cb)``: a ``concurrent.futures.Future`` runs ``cb`` on the thread
        that completes it (an executor's worker), so ``cb`` is not loop code. The receiver may be such a future when
        its value comes from an executor (``x.submit(...)``, ``run_coroutine_threadsafe``: classes ``ext:submit``
        ...), or when it is untraceable (an unknown flow or a public function's parameter, "?" / "user") and not an
        asyncio future, in a package that hands work to an executor itself (a ``.submit()`` / ``.map()`` /
        ``.run_in_executor()`` start outside script files): nothing then shows the future is the loop's. A receiver
        holding only project-built futures (``locks.Condition.wait``'s ``waiter = Future()``) is not one: the project
        code that completes it is followed by call edges. Returns (functions, [site evidence])."""
        entries, sites = self._done_thread_sites()
        return (set(self._pl_closure(sorted(entries))[0]) if entries else set()), sites

    def _done_thread_sites(self) -> tuple[set, list]:
        """The callbacks and registration sites of ``_pl_done_threads``, before any closure: also read by the
        main facts (``_loop_reach``)."""
        if hasattr(self, "_done_sites_memo"):
            return self._done_sites_memo
        e = self.e
        fns = e.fns
        scripts = set(getattr(self, "script_files", ()) or ())
        executor = any(st[4] in (".submit()", ".map()", ".run_in_executor()") and fn.f.rel not in scripts
                       for fn in fns.values() for st in fn.starts)
        entries, sites = set(), []
        for fn in fns.values():
            if fn.f.rel in scripts:
                continue
            for kind, model, targets, c, via, note in fn.starts:
                if via != ".add_done_callback()" or not isinstance(c.func, ast.Attribute):
                    continue
                r = c.func.value
                ts = set(e.types(r, fn))
                if ts & self._LOOP_FUTURES or any(t.startswith("ext:asyncio") for t in ts):
                    continue
                why = ""
                if ts & self._EXECUTOR_FUTURES:
                    why = "a value an executor returns"
                elif executor and "user" in e._obj_value(r, fn, fn.f)[1]:
                    why = "a future user code passes in, in a package that uses an executor"
                if not why:
                    continue
                qs = {q for t in targets for q in e.func_refs(t, fn) if q in fns}
                if qs:
                    entries |= qs
                    sites.append({"function": fn.q, "line": c.lineno, "callbacks": sorted(qs), "why": why})
        self._done_sites_memo = (entries, sites)
        return entries, sites

    _PL_TAKEN_TYPES = frozenset({"ext:pop", "ext:get", "ext:popleft", "ext:popitem", "ext:setdefault",
                                 "ext:get_nowait"})

    def _pl_attr_recv(self, x, fn: _Fn, taken_ok: bool = False) -> str | None:
        """The attribute key of ``self.x`` when no value of it has a known class (the type rules cannot
        resolve a call on it): tornado's ``self.io_loop = io_loop or IOLoop.current()``, whose return no rule types. Such an
        attribute is a receiver the overlay may resolve by interface, as an untyped parameter is (rule 2)."""
        e = self.e
        if not (isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name)):
            return None
        b = e.binder(fn, x.value.id)
        if b is None or not b.cls or x.value.id != b.self_name or b.cls_receiver or x.value.id in b.assigns \
                or x.value.id in b.other_binds or e.is_method(b.cls, x.attr) or e.prop(b.cls, x.attr):
            return None
        os_ = e.owners(b.cls, x.attr)
        ts = e.types(x, fn)
        if not os_ or (ts and not (taken_ok and ts <= self._PL_TAKEN_TYPES)):
            return None                            # some value of it has a class (a project class, or a set ...)
        k = f"{os_[0]}.{x.attr}"
        return e.canon.get(k, k)

    @staticmethod
    def _pl_accepts(g: _Fn, c: ast.Call, bound: bool) -> bool:
        """Can function ``g`` take call ``c``'s arguments (``bound``: the receiver fills its first parameter)?
        Positional count against its positional parameters (or ``*args``), keyword names against its parameters (or
        ``**kw``), and its required positional parameters filled. A starred argument or ``**`` only bounds from
        below."""
        a = g.node.args
        pos = [x.arg for x in a.posonlyargs + a.args]
        if bound and g.self_name is not None and pos:
            pos = pos[1:]
        star = any(isinstance(x, ast.Starred) for x in c.args) or any(k.arg is None for k in c.keywords)
        n = sum(1 for x in c.args if not isinstance(x, ast.Starred))
        if n > len(pos) and a.vararg is None:
            return False
        names = {x.arg for x in a.posonlyargs + a.args + a.kwonlyargs}
        kws = {k.arg for k in c.keywords if k.arg is not None}
        if a.kwarg is None and kws - names:
            return False
        if star:
            return True
        required = pos[:len(pos) - len(a.defaults)] if a.defaults else pos
        kwreq = [x.arg for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is None]
        return all(i < n or p in kws for i, p in enumerate(required)) and all(p in kws for p in kwreq)

    def _pl_recv_key(self, x, fn: _Fn, locals_ok: bool = False):
        """The key of an untyped receiver, as rule 2 of ``_project_loops`` collects them: (binder, parameter)
        for a parameter with no annotation, no class from any call site and no other binding; ("attr", key) for an
        untyped attribute of ``self`` (``_pl_attr_recv``). ``locals_ok``: also (binder, local) for a local
        assigned only from calls (``toolhead = printer.lookup_object("toolhead")``) with no inferred class. None
        otherwise."""
        e = self.e
        if isinstance(x, ast.Name):
            b = e.binder(fn, x.id)
            p = x.id
            if b is not None and p in b.params and p != b.self_name and p not in b.param_ann \
                    and p not in b.assigns and p not in b.other_binds \
                    and not any(t for t in e.param_types.get((b.q, p), ())):
                return (b.q, p)
            if locals_ok and b is not None and p not in b.params and p != b.self_name \
                    and p not in b.other_binds and p not in b.for_iters:
                inits = [v for v in b.assigns.get(p, ()) if not _is_none(v)]
                if inits and all(isinstance(v, ast.Call) for v in inits) and not e.types(x, fn):
                    return (b.q, p)
            return None
        k = self._pl_attr_recv(x, fn, taken_ok=True)       # also an element taken out of a container (``kw.pop(k)``)
        return ("attr", k) if k is not None else None

    def _pl_iface_calls(self, want: set, locals_ok: bool = False) -> list[tuple]:
        """Calls of a method named in ``want`` on an untyped receiver, resolved by interface, for the
        registration and forwarding rules of the project-loop overlays: ``(function, call, targets, True, text,
        "structure+interface")``. The receiver's uses (every member used on it, and every call made on it, in every
        function: ``self.poller`` across a class hierarchy) must fit the classes of exactly one hierarchy: each such
        class has every member, and a method that accepts each call's arguments (``_pl_accepts``). The targets are the
        method as that hierarchy's classes define or inherit it. Names never decide: two unrelated hierarchies
        fitting, or none, resolve nothing. ``locals_ok``: receivers also include factory-shaped locals
        (``_pl_recv_key``); the registry callers pass nothing and see exactly the old collection (a separate cache)."""
        e = self.e
        fns = e.fns
        cache = "_pl_iface_uses_locals" if locals_ok else "_pl_iface_uses"
        if not hasattr(self, cache):
            uses: dict = {}                        # key -> (members used, [(member, call)])
            sites: list[tuple] = []                # (function, call, key, member)
            for fn in fns.values():
                own = self._pl_own(fn)
                fcall = {id(c.func): c for c in fn.call_nodes if id(c) in own}
                for n in _own_nodes(fn.node):
                    if id(n) not in own or not isinstance(n, ast.Attribute):
                        continue
                    k = self._pl_recv_key(n.value, fn, locals_ok)
                    if k is None:
                        continue
                    u = uses.setdefault(k, (set(), []))
                    u[0].add(n.attr)
                    c = fcall.get(id(n))
                    if c is not None:
                        u[1].append((n.attr, c))
                        if not e.resolve_call(c, fn).targets:
                            sites.append((fn, c, k, n.attr))
            setattr(self, cache, (uses, sites, {}, {}, {}))
        uses, sites, roots_, mcache, meth = getattr(self, cache)

        def members(x):
            if x not in mcache:
                mcache[x] = self._pl_members(x)
            return mcache[x]

        def root(k, m0):
            if k not in roots_:
                used, cs = uses[k]
                if m0 not in meth:
                    meth[m0] = sorted(x for x in e.classes if e.is_method(x, m0))
                fits = []
                for x in meth[m0]:
                    if not used <= members(x):
                        continue
                    ok = True
                    for m, c in cs:
                        t = e.lookup(x, m)
                        if t is None or t not in fns or not e.is_method(x, m) or not self._pl_accepts(fns[t], c, True):
                            ok = False
                            break
                    if ok:
                        fits.append(x)
                rs = [x for x in fits if not any(y != x and y in fits for y in e.mro(x))]
                roots_[k] = rs[0] if len(rs) == 1 else None
            return roots_[k]
        out = []
        for fn, c, k, m in sites:
            if m not in want:
                continue
            r = root(k, m)
            if r is None:
                continue
            ts = sorted({t for x in {r} | e.subclasses(r) for t in [e.lookup(x, m)] if t in fns})
            if ts:
                out.append((fn, c, ts, True, _text(c.func), "structure+interface"))
        return out

    def _pl_taken_cont(self, v, fn: _Fn):
        """The container a value takes an element out of, beyond ``x.get(k)`` and ``x[k]``: a call of a local
        bound only to ``x.get`` (``smap_get = self.socket_map.get``; ``smap_get(fd)``), ``x.pop()`` / ``popleft`` /
        ``popitem`` / ``get_nowait``, and ``heapq.heappop(x)``. None otherwise."""
        e = self.e
        if not isinstance(v, ast.Call):
            return None
        f = v.func
        if isinstance(f, ast.Attribute) and f.attr in ("pop", "popleft", "popitem", "get_nowait"):
            return f.value
        if v.args and _last_name(f) in ("heappop", "heapreplace", "heappushpop") and e.ext_name(f, fn) in _ARG0_GETTERS:
            return v.args[0]
        if isinstance(f, ast.Name) and v.args:
            b = e.binder(fn, f.id)
            vals = b.assigns.get(f.id, []) if b is not None and f.id not in b.params and f.id not in b.other_binds \
                else []
            if len(vals) == 1 and isinstance(vals[0], ast.Attribute) and vals[0].attr == "get":
                return vals[0].value
        return None

    def _pl_members(self, cls: str) -> set[str]:
        """A class's interface: its methods, properties and attributes, through its project bases."""
        e = self.e
        out: set[str] = set()
        for x in e.mro(cls):
            c = e.classes[x]
            out |= set(c.methods) | set(c.props) | set(c.attrs)
        return out

    # -- library dispatch (asyncore / asynchat) -----------------------------------------
    def _pl_lib_func(self, c: ast.Call, fn: _Fn) -> str:
        """The library function a call names: its external name (``asyncore.read(obj)``), or, for a module global
        bound once at module level to one (``_read = asyncore.read``; ``_read(obj)``), that one's; "" otherwise."""
        e = self.e
        en = e.ext_name(c.func, fn)
        if en or not isinstance(c.func, ast.Name) or e.binder(fn, c.func.id) is not None:
            return en
        r = e.ref(c.func.id, fn)
        if not r or r[0] != "global":
            return ""
        vs = fn.f.module_assigns.get(c.func.id, [])
        if len(vs) != 1 or not isinstance(vs[0], (ast.Name, ast.Attribute)):
            return ""
        r2 = e.expr_ref(vs[0], None, fn.f)
        return r2[1] if r2 and r2[0] in ("ext", "builtin") else ""

    def _pl_lib_base(self, cls: str) -> str | None:
        """The modelled library class (``_LIB_SELF_CALLS``) a project class extends, first in its MRO; None if none."""
        e = self.e
        for x in e.mro(cls):
            if x in e.classes:
                for b in e.classes[x].ext_bases:
                    if b in _LIB_SELF_CALLS:
                        return b
        return None

    def _pl_lib_expand(self, cls: str, names, seen=None) -> set[str]:
        """The project methods that run when library code calls ``names`` on an object of class ``cls``:
        a name the class defines or inherits from project code is that method; one it inherits from a modelled
        library class runs the library's method, which calls the names ``_LIB_SELF_CALLS`` lists on ``self``, each
        looked up the same way (``handle_read_event`` -> ``handle_read`` as the class defines it)."""
        e = self.e
        seen = set() if seen is None else seen
        out: set[str] = set()
        lb = self._pl_lib_base(cls)
        for m in names:
            if m in seen:
                continue
            seen.add(m)
            t = e.lookup(cls, m)
            if t in e.fns:
                out.add(t)
                continue
            b = lb
            while b is not None and m not in _LIB_SELF_CALLS.get(b, {}):
                b = _LIB_BASE.get(b)
            if b is not None:
                out |= self._pl_lib_expand(cls, _LIB_SELF_CALLS[b][m], seen)
        return out

    def _pl_lib_self_call(self, c: ast.Call, fn: _Fn) -> list[str]:
        """A method's call that runs a modelled library method on ``self``: ``asynchat.async_chat.handle_read(
        self)``, ``super().handle_read()``, or ``self.m()`` with ``m`` inherited from the library only. The library
        method calls methods of ``self`` (``found_terminator`` ...): those, as each subclass of the method's class
        defines or inherits them."""
        e = self.e
        if not fn.cls or fn.self_name is None or fn.cls_receiver or fn.self_name in fn.assigns \
                or fn.self_name in fn.other_binds or self._pl_lib_base(fn.cls) is None:
            return []
        F = c.func
        if not isinstance(F, ast.Attribute):
            return []
        m, virtual = None, False
        en = e.ext_name(F, fn)
        if en and en.rsplit(".", 1)[0] in _LIB_SELF_CALLS and c.args and isinstance(c.args[0], ast.Name) \
                and c.args[0].id == fn.self_name:
            m = F.attr
        elif isinstance(F.value, ast.Call) and _last_name(F.value.func) == "super" and not e.resolve_call(c, fn).targets:
            m = F.attr
        elif isinstance(F.value, ast.Name) and F.value.id == fn.self_name and e.lookup(fn.cls, F.attr) is None:
            m, virtual = F.attr, True
        if m is None:
            return []
        out: set[str] = set()
        for s in {fn.cls} | e.subclasses(fn.cls):
            if virtual and e.lookup(s, m) in e.fns:
                continue                          # a subclass defining ``m``: the call graph's edge
            b = self._pl_lib_base(s)
            while b is not None and m not in _LIB_SELF_CALLS.get(b, {}):
                b = _LIB_BASE.get(b)
            if b is not None:
                out |= self._pl_lib_expand(s, _LIB_SELF_CALLS[b][m], {m})
        return sorted(out)

    @staticmethod
    def _pl_merged_registry(regs: list) -> dict | None:
        """One registry record for loops merged into one (``_pl_merge_units``): the union of their drains,
        callbacks, methods called and registrations; one record alone is returned as it is."""
        if not regs:
            return None
        if len(regs) == 1:
            return regs[0]
        out: dict = {"drains": set(), "callbacks": set(), "called": set(), "sites": set()}
        for r in regs:
            for k in ("drains", "callbacks", "called", "sites"):
                out[k] |= set(r.get(k, ()))
            for k in ("stored", "library"):
                for kk, v in (r.get(k) or {}).items():
                    out.setdefault(k, {}).setdefault(kk, set()).update(v)
            if r.get("how") == "structure+interface":
                out["how"] = "structure+interface"
        if "stored" in out:
            out["stored"] = {k: sorted(v) for k, v in out["stored"].items()}
        return out

    def _pl_merge_units(self, loops: dict, drains: dict, registry: dict, wcalls: list, reach) -> tuple[list, dict]:
        """Loops one driver drains (e.g. ``_IOLoop.loop``'s while loop calls ``poll`` and ``sched.poll``, the
        drains of the ``AsyncChat`` registry and of the ``_CallLater`` timers). A *driver* of a loop is a function
        whose calls inside a while loop reach one of the loop's drains; an *outer* driver is one no other driver's
        while loop reaches (``_Scheduler.poll``'s own while loop runs inside ``_IOLoop.loop``'s). Loops with the same
        non-empty set of outer drivers run on whatever thread runs those drivers, one callback at a time between
        them, so they are one loop: its id is ``loop:<the drivers' class>`` (one project class owning every outer
        driver, not itself a loop class outside the group), its member loops' ids are its ``aliases``. Loops driven
        apart (two threads each running its own while loop) are never merged. Returns ([(name class, member
        classes)], {name class: {"drivers", "why"}}), every unmerged loop its own unit, sorted by id."""
        e, fns = self.e, self.e.fns
        wroot: dict[str, set] = {}
        for g, ts in wcalls:
            wroot.setdefault(g.q, set()).update(ts)
        reached = {g: reach(ts) for g, ts in wroot.items() if ts}

        def drain_set(m):
            return {q for k in loops[m] for q in drains[k]} | (set(registry[m]["drains"]) if m in registry else set())
        drivers = {m: {g for g, r in reached.items() if r & drain_set(m)} for m in loops}
        alld = set().union(*drivers.values()) if drivers else set()
        outer = {g for g in alld if not any(g in reached[o] for o in alld if o != g)}
        groups: dict[frozenset, list] = {}
        for m in sorted(loops):
            od = frozenset(drivers[m] & outer)
            if od:
                groups.setdefault(od, []).append(m)
        units, info, used = [], {}, set()
        for od, ms in sorted(groups.items(), key=lambda x: x[1]):
            if len(ms) < 2:
                continue
            owners = {(fns[g].cls if fns[g].cls else None) for g in od}
            if len(owners) != 1 or None in owners:
                continue                           # no one class names the driver: left apart
            name = next(iter(owners))
            if name in loops and name not in ms:
                continue                           # the name is another loop's
            units.append((name, list(ms)))
            used |= set(ms)
            info[name] = {"drivers": sorted(od), "why": (
                f"one while loop drives the drains of {', '.join(ms)} ({', '.join(sorted(od))}); their callbacks "
                f"run on the thread running it, one at a time, so they are one loop, named by the driver's class; "
                f"the member loops' ids are aliases")}
        units += [(m, [m]) for m in sorted(loops) if m not in used]
        units.sort(key=lambda u: u[0])
        return units, info

    def _project_loops(self, bundle) -> tuple[dict, list]:
        """Project event loops across the whole package, and their one-loop ordering candidates (module docstring,
        "Project event loops"). Ranking only: it reads the finished analysis and writes nothing
        back, so contexts, candidates, questions and the per-function detail are those of the rules above.

        1. *Loop classes, by structure.* A drain (a slot call in a loop, of a popped value or under a while loop;
           ``_slots``' rule) in any function, with three more shapes of the slot (``_pl_slot_keys``). The class that
           owns a drained slot is a loop class when some function stores a callable, or forwards its own parameter,
           into the slot; a handler table and a slot its draining function fills itself are not hand-off slots.
        2. *Receivers by interface.* A parameter with no annotation and no class from any call site (the Hub that
           Celery passes to ``register_with_event_loop(self, connection, loop)``) resolves to a loop class when it is
           the only loop class whose methods, properties and attributes contain every member the code uses on it
           (in its function and the functions nested in it), and one use hands off: a call of a method that stores
           its parameter into a drained slot, or a store into such a slot. Two fitting classes, or none: nothing.
        3. *Hand-offs from any bundle.* Callables passed to those methods (through resolved calls and resolved
           receivers, also a bound-method alias ``add = loop.add_reader``) or stored into the slots are the loop's
           callbacks. Each callback, and the draining code, is one *run*: the loop runs it whole, on its thread.
        4. *Thread rules stand* for an item a thread, pool or greenlet context reaches (``_thread_states``), an item a
           function such a context runs accesses, and an item a *cross-thread entry* accesses: a hand-off method
           that such a context reaches, or a public one that takes a lock (``Hub.call_soon`` under ``_ready_lock``:
           the code saying other threads call it). Such an item gets no ordering candidate.
           A registry's objects may register themselves through a parameter of a loop method, on a receiver
           resolved by type or by interface; the callables a registered object stores and a drained method of it
           calls are callbacks too (module docstring, "Registration through a parameter").
        5. *Ordering candidates.* Two accesses of one other item in two runs, at least one a write, give a
           ``LoopCandidate`` (``gil`` "no-window": only the order of whole callbacks is open). No window is judged
           and nothing is called unreachable: until the code proves loop-only, project-loop reasoning only raises
           and labels; the question that would prove it is recorded in ``loop_question``."""
        e = self.e
        fns = e.fns
        # overlay call edges: the call graph's, plus ``_pl_extra_targets``; and the calls made inside a while loop
        edges: dict[str, set] = {}
        wcalls: list[tuple] = []                   # (function, targets) of calls inside a while loop
        for fn in fns.values():
            for targets, line, held, status, text, span in fn.calls:
                ts = {t for t in targets if t in fns}
                edges.setdefault(fn.q, set()).update(ts)
                if span is not None and span in self._pl_work_spans(fn):
                    wcalls.append((fn, ts))
            own = self._pl_own(fn)
            for c in fn.call_nodes:
                if id(c) in own:
                    ts = set(self._pl_extra_targets(c, fn))
                    if ts:
                        edges[fn.q] |= ts
                        if _span(c) in self._pl_work_spans(fn):
                            wcalls.append((fn, ts))

        # a call of a stored callable the call graph leaves unresolved (``self._process_timeouts()``, given
        # ``IOLoop.process_timeouts`` through a constructor's ``**kwargs``): an edge to every callable stored into
        # that slot, directly or through parameters (also when the slot is configuration, never a hand-off)
        calls = [(fn, c, e.resolve_call(c, fn)) for fn in fns.values() for c in fn.call_nodes]
        slot_calls = []
        for fn, c, r in calls:
            if not r.targets and id(c) in self._pl_own(fn):
                ks = self._pl_slot_keys(c, fn)[0]
                if ks:
                    slot_calls.append((fn, c, ks))

        def callables_stored(want, extra=()) -> dict[str, set]:
            """slot -> the project callables stored into it, directly or through parameters forwarded by any chain
            of calls (only the slots in ``want``; every slot when ``want`` is None). ``extra``: more resolved calls,
            ``(function, call, resolution)`` (calls resolved by interface)."""
            vals: dict[str, set] = {}
            psets: dict[str, set] = {}
            for fn in fns.values():
                own = self._pl_own(fn)
                pairs = [(cont, v, True) for cont, v, _ in fn.elem_stores if id(v) in own] + \
                    [(t, v, False) for t, v in self._pl_attr_pairs(fn)] + \
                    [(cont, v, True) for cont, v in self._pl_lib_stores(fn)]   # ``sel.register(s, ev, (cb, a))``
                for cont, v, el in pairs:
                    ks = [k for k in self._pl_keys(cont, fn) if want is None or k in want]
                    for x in (self._pl_elts(v, fn) if el else v.elts if isinstance(v, (ast.Tuple, ast.List)) else [v]) \
                            if ks else ():
                        x = self._pl_unwrap(x, fn)
                        if isinstance(x, ast.Name) and e.binder(fn, x.id) is fn and x.id in fn.params:
                            psets.setdefault(fn.q, set()).update((k, x.id) for k in ks)
                        else:
                            for k in ks:
                                vals.setdefault(k, set()).update(self._pl_refs(x, fn))
            for _ in range(len(fns) + 1):
                changed = False
                for fn, c, r in list(calls) + list(extra):
                    for g in r.targets:
                        for k, pn in sorted(psets.get(g, ())):
                            a = _pl_param_arg(e, c, g, pn, r.bound, fn) if g in fns else None
                            if a is None:
                                continue
                            a = self._pl_unwrap(a, fn)
                            if isinstance(a, ast.Name) and e.binder(fn, a.id) is fn and a.id in fn.params:
                                if (k, a.id) not in psets.setdefault(fn.q, set()):
                                    psets[fn.q].add((k, a.id))
                                    changed = True
                            else:
                                new = set(self._pl_refs(a, fn)) - vals.get(k, set())
                                if new:
                                    vals.setdefault(k, set()).update(new)
                                    changed = True
                if not changed:
                    break
            return vals
        if slot_calls:
            vals = callables_stored({k for _, _, ks in slot_calls for k in ks})
            for fn, c, ks in slot_calls:
                ts = {q for k in ks for q in vals.get(k, ()) if q in fns}
                if ts:
                    edges.setdefault(fn.q, set()).update(ts)
                    if _span(c) in self._pl_work_spans(fn):
                        wcalls.append((fn, ts))

        def reach(roots) -> set:
            out, work = set(roots), list(roots)
            while work:
                for g in edges.get(work.pop(), ()):
                    if g not in out:
                        out.add(g)
                        work.append(g)
            return out

        def hier(c: str) -> frozenset:
            """The classes whose objects may be a ``c``: its bases, its subclasses and their bases (a mixin's
            sibling: ``dispatcher`` for ``_triggerbase``, through ``trigger``)."""
            down = {c} | e.subclasses(c)
            out = set(e.mro(c)) | down
            for x in down:
                out |= set(e.mro(x))
            return frozenset(out)

        def owner_cls(fn):
            m = e._method_owner(fn)
            return m.cls if m is not None else None
        own_cache: dict = {}

        def owned(c: str) -> frozenset:
            """The loop's own code: ``c``'s hierarchy, and the hierarchies of the objects it builds and holds
            (an attribute its ``__init__`` assigns a call's result: ``IOLoop._poller = self._get_poller(...)``,
            whose ``start`` runs the while loop), never objects handed in from outside (a parameter)."""
            if c not in own_cache:
                h = set(hier(c))
                for g in fns.values():
                    if g.node.name != "__init__" or g.cls not in h or g.self_name is None:
                        continue
                    for t, v, _ in g.attr_assigns:
                        if isinstance(v, ast.Call) and isinstance(t.value, ast.Name) and t.value.id == g.self_name:
                            for x in e.types(t, g):
                                if x in e.classes:
                                    h |= hier(x)
                own_cache[c] = frozenset(h)
            return own_cache[c]
        builders: dict[str, set] = {}             # class -> the hierarchies whose ``__init__`` builds and holds one
        for g in fns.values():
            if g.node.name != "__init__" or not g.cls or g.self_name is None:
                continue
            for t, v, _ in g.attr_assigns:
                if isinstance(v, ast.Call) and isinstance(t.value, ast.Name) and t.value.id == g.self_name:
                    for x in e.types(t, g):
                        if x in e.classes:
                            builders.setdefault(x, set()).update(hier(g.cls))

        def up(c: str) -> frozenset:
            """A registry's own code: ``c``'s hierarchy and the hierarchies of the objects that build and
            hold one (``self.sched = Scheduler()`` in the poller's ``__init__``, whose while loop polls it)."""
            h = set(hier(c))
            for x in list(h):
                h |= builders.get(x, set())
            return frozenset(h)
        scope_cache: dict = {}

        def own_loop(classes: frozenset, module: str | None) -> set:
            """(For precision) The functions a while loop of the loop's OWN code reaches: a while loop in a method
            of a class in ``classes`` (or, for a module-level drain, a function of ``module``)."""
            key = (classes, module)
            if key not in scope_cache:
                roots: set = set()
                for g, ts in wcalls:
                    oc = owner_cls(g)
                    if (oc is not None and oc in classes) or (oc is None and module is not None and g.f.dotted == module):
                        roots |= ts
                scope_cache[key] = reach(roots)
            return scope_cache[key]
        trun_cache: dict = {}

        def thread_run(classes: frozenset) -> set:
            """(For precision) What the ``run`` of a ``threading.Thread`` subclass among ``classes`` reaches: a drain
            there runs on that thread, a thread context the thread rules already model, not a project loop."""
            if classes not in trun_cache:
                roots = set()
                for t in classes:
                    if t in e.classes and any(b == "threading.Thread" for x in e.mro(t) for b in e.classes[x].ext_bases):
                        run = e.lookup(t, "run")
                        if run in fns:
                            roots.add(run)
                trun_cache[classes] = reach(roots)
            return trun_cache[classes]
        # functions that call a parameter (``_run_callback(self, callback)``: ``callback()``), directly or by passing
        # it on to one that does
        calls_param: dict[str, set] = {}
        for fn in fns.values():
            own = self._pl_own(fn)
            for c in fn.call_nodes:
                if id(c) in own and isinstance(c.func, ast.Name) and c.func.id in fn.params \
                        and e.binder(fn, c.func.id) is fn:
                    calls_param.setdefault(fn.q, set()).add(c.func.id)
        for _ in range(8):
            changed = False
            for fn, c, r in calls:
                for g in r.targets:
                    for pn in sorted(calls_param.get(g, ())):
                        a = _pl_param_arg(e, c, g, pn, r.bound, fn) if g in fns else None
                        if isinstance(a, ast.Name) and a.id in fn.params and e.binder(fn, a.id) is fn \
                                and a.id not in calls_param.setdefault(fn.q, set()):
                            calls_param[fn.q].add(a.id)
                            changed = True
            if not changed:
                break
        # registries: objects that store themselves into a container (``map[fd] = self``), and a function
        # that, in a loop under a while loop of its own code, takes them back out (``obj = map.get(fd)``, ``for fd,
        # obj in map.items()``) and calls their methods, itself or through a helper (``read(obj)``:
        # ``obj.handle_read_event()``). Linked when the two containers have a common origin (the attribute or global
        # they are, or are assigned from: ``map = self._map``, ``self._map = socket_map``; ``map = socket_map``) and
        # every member used on the taken objects is one of the registering class's (the called ones its methods).
        # The methods called, as each subclass inherits them, are the loop's callbacks
        regs = []                                  # (function, container, registering class, site, how)
        for fn in fns.values():
            if fn.self_name is None or fn.cls_receiver:
                continue
            own = self._pl_own(fn)
            for cont, val, how in fn.elem_stores:
                if how == "item" and id(val) in own and isinstance(val, ast.Name) and val.id == fn.self_name \
                        and val.id not in fn.assigns and val.id not in fn.other_binds:
                    regs.append((fn, cont, fn.cls, (fn.q, cont.lineno, f"{_text(cont)}[...] = self"), "structure"))
        # registration through a parameter: a function stores its parameter into a container (``register(self,
        # fd, instance, events)``: ``self.socket_map[fd] = instance``; ``heapq.heappush(self._tasks, what)``), also
        # through callers forwarding their own parameter to it, and a method passes ``self`` for it
        # (``self.poller.register(self._fileno, self, events)``; ``self._sched.register(self)``). The call is resolved
        # by type, or, on an untyped receiver, by interface (``_pl_iface_calls``)
        pstore: dict[str, set] = {}                # function -> {(parameter, container, the function holding it)}
        for fn in fns.values():
            own = self._pl_own(fn)
            for cont, val, how in fn.elem_stores:
                if id(val) in own and isinstance(val, ast.Name) and val.id in fn.params and val.id != fn.self_name \
                        and e.binder(fn, val.id) is fn and val.id not in fn.assigns and val.id not in fn.other_binds:
                    pstore.setdefault(fn.q, set()).add((val.id, cont, fn.q))
        r69_calls: list = []
        if pstore:
            names = {fns[q].node.name for q in pstore}
            r69_calls = [(fn, c, [t for t in r.targets if t in fns], r.bound, "structure")
                         for fn, c, r in calls if r.targets and id(c) in self._pl_own(fn)] + \
                [(fn, c, ts, True, how) for fn, c, ts, _, _, how in self._pl_iface_calls(names)]
            for _ in range(8):
                changed = False
                for fn, c, ts, bound, how in r69_calls:
                    for g in ts:
                        for pn, cont, holder_q in sorted(pstore.get(g, ()), key=lambda x: (x[0], x[2], id(x[1]))):
                            a = _pl_param_arg(e, c, g, pn, bound, fn)
                            if isinstance(a, ast.Name) and a.id in fn.params and a.id != fn.self_name \
                                    and e.binder(fn, a.id) is fn and a.id not in fn.assigns:
                                if (a.id, cont, holder_q) not in pstore.setdefault(fn.q, set()):
                                    pstore[fn.q].add((a.id, cont, holder_q))
                                    changed = True
                if not changed:
                    break
            for fn, c, ts, bound, how in r69_calls:
                if fn.self_name is None or fn.cls_receiver or fn.self_name in fn.assigns \
                        or fn.self_name in fn.other_binds:
                    continue
                for g in ts:
                    for pn, cont, holder_q in sorted(pstore.get(g, ()), key=lambda x: (x[0], x[2], id(x[1]))):
                        a = _pl_param_arg(e, c, g, pn, bound, fn)
                        if isinstance(a, ast.Name) and a.id == fn.self_name and e.binder(fn, a.id) is fn:
                            regs.append((fns[holder_q], cont, fn.cls, (fn.q, c.lineno, f"{_text(c.func)}(..., self)"),
                                         how))
        registry: dict[str, dict] = {}             # registering class -> {drains, callbacks, sites, used}
        if regs:
            attr_vals: dict[str, list] = {}
            for g in fns.values():
                for t, v, _ in g.attr_assigns:
                    if v is not None:
                        for k in e.state_keys(t, g)[0]:
                            attr_vals.setdefault(k, []).append((g, v))

            def origins(x, fn, d=0) -> set:
                if x is None or d > 5:
                    return set()
                if isinstance(x, ast.Call):
                    f = x.func
                    if isinstance(f, ast.Name) and f.id in _ITER_WRAPPERS and len(x.args) == 1:
                        return origins(x.args[0], fn, d + 1)
                    if isinstance(f, ast.Attribute) and f.attr in ("items", "values", "keys", "copy") and not x.args:
                        return origins(f.value, fn, d + 1)
                    return set()
                if isinstance(x, ast.IfExp):
                    return origins(x.body, fn, d + 1) | origins(x.orelse, fn, d + 1)
                if isinstance(x, ast.Name):
                    b = e.binder(fn, x.id)
                    if b is None:
                        r = e.expr_ref(x, fn)
                        return {e.canon.get(r[1], r[1])} if r and r[0] == "global" else set()
                    return {o for v in b.assigns.get(x.id, ()) for o in origins(v, b, d + 1)}
                if isinstance(x, ast.Attribute):
                    ks = set(e.state_keys(x, fn)[0])
                    out = set(ks)
                    for k in ks:
                        for g, v in attr_vals.get(k, ()):
                            out |= origins(v, g, d + 1)
                    return out
                return set()
            reg_origins: dict[str, set] = {}
            for fn, cont, k, _, _ in regs:
                reg_origins.setdefault(k, set()).update(origins(cont, fn))

            def taken_list(it, fn) -> list:
                """The containers whose elements a local list holds, when the list starts empty and every
                element stored into it is taken out of a container (``call = heapq.heappop(self._tasks)``;
                ``calls.append(call)``; ``for call in calls``); [] otherwise."""
                if not isinstance(it, ast.Name):
                    return []
                lb = e.binder(fn, it.id)
                if lb is None or it.id in lb.params or it.id in lb.other_binds:
                    return []
                inits = [v for v in lb.assigns.get(it.id, ()) if not _is_none(v)]
                if not inits or not all(isinstance(v, (ast.List, ast.Tuple)) and not v.elts for v in inits):
                    return []
                vals = [v for c_, v, _ in lb.elem_stores if isinstance(c_, ast.Name) and c_.id == it.id]
                out = []
                for v in vals:
                    tc = self._pl_taken_cont(v, lb)
                    if tc is None and isinstance(v, ast.Name) and v.id not in lb.params:
                        vs = lb.assigns.get(v.id, [])
                        tcs = [self._pl_taken_cont(x, lb) for x in vs]
                        if vs and all(t is not None for t in tcs):
                            out.extend(tcs)
                            continue
                    if tc is None:
                        return []
                    out.append(tc)
                return out

            def k_members(k):
                """The registering class's interface; when a library base may supply members (an external base),
                also what its subclasses define (e.g. ``readable`` defined only by the handlers' subclasses)."""
                out = set(self._pl_members(k))
                if e.has_ext_base(k):
                    for x in e.subclasses(k):
                        out |= self._pl_members(x)
                return out

            def k_method(k, m):
                return e.is_method(k, m) or (e.has_ext_base(k) and any(e.is_method(x, m) for x in e.subclasses(k)))

            def obj_uses(fn, name, d=0):
                """Members used and called on local ``name`` in ``fn`` (and in a helper it is passed to), the
                calls in ``fn`` that use it (outside ``except`` handlers), and {library function: the methods
                it calls on ``name``} for a modelled library function given it (``_read(obj)``: ``asyncore.read``)."""
                own, exc = self._pl_own(fn), self._pl_except_calls(fn)
                used, called, sites_, lib = set(), set(), [], {}
                for n in ast.walk(fn.node):
                    if id(n) in own and isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) \
                            and n.value.id == name:
                        used.add(n.attr)
                for c in fn.call_nodes:
                    if id(c) not in own or id(c) in exc:
                        continue
                    F = c.func
                    if isinstance(F, ast.Attribute) and isinstance(F.value, ast.Name) and F.value.id == name:
                        called.add(F.attr)
                        sites_.append(c)
                        continue
                    lf = self._pl_lib_func(c, fn)
                    if lf in _LIB_OBJ_CALLS:
                        i, ms = _LIB_OBJ_CALLS[lf]
                        a = c.args[i] if i < len(c.args) and not any(isinstance(x, ast.Starred) for x in c.args[:i + 1]) \
                            else None
                        if isinstance(a, ast.Name) and a.id == name:
                            lib.setdefault(lf, set()).update(ms)
                            sites_.append(c)
                        continue
                    if d < 2:
                        r = e.resolve_call(c, fn)
                        for g in r.targets:
                            if g not in fns:
                                continue
                            for pn in fns[g].params:
                                a = _pl_param_arg(e, c, g, pn, r.bound, fn)
                                if isinstance(a, ast.Name) and a.id == name:
                                    u2, c2, _, l2 = obj_uses(fns[g], pn, d + 1)
                                    if c2 or l2:
                                        used |= u2
                                        called |= c2
                                        for k_, v_ in l2.items():
                                            lib.setdefault(k_, set()).update(v_)
                                        sites_.append(c)
                return used, called, sites_, lib
            for fn in fns.values():
                srcs: dict[str, list] = {}
                for name, vals in fn.assigns.items():
                    if name in fn.params:
                        continue
                    for v in vals:
                        if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) and v.func.attr == "get" \
                                and v.args:
                            srcs.setdefault(name, []).append(v.func.value)
                        elif isinstance(v, ast.Subscript) and not isinstance(v.slice, ast.Slice):
                            srcs.setdefault(name, []).append(v.value)
                        elif (tc := self._pl_taken_cont(v, fn)) is not None:
                            srcs.setdefault(name, []).append(tc)        # ``smap_get(fd)``, ``heappop(h)``
                for name, its in fn.for_pairs.items():
                    srcs.setdefault(name, []).extend(its)
                for name, its in fn.for_iters.items():
                    srcs.setdefault(name, []).extend(it for it in its if isinstance(it, ast.Call)
                                                     and isinstance(it.func, ast.Attribute) and it.func.attr == "values")
                    for it in its:                 # a local list filled only with taken elements (``calls``)
                        srcs.setdefault(name, []).extend(taken_list(it, fn))
                for name, conts in sorted(srcs.items()):
                    if not conts or name in fn.params:
                        continue
                    used, called, sites_, lib = obj_uses(fn, name)
                    sites_ = [c for c in sites_ if id(c) in fn.loop_calls]
                    if not (called or lib) or not sites_:
                        continue
                    oc = owner_cls(fn)
                    if not any(_span(c) in self._pl_work_spans(fn) for c in sites_) and \
                            fn.q not in own_loop(up(oc) if oc else frozenset(), None if oc else fn.f.dotted):
                        continue
                    if oc and fn.q in thread_run(up(oc)):
                        continue
                    orig = {o for x in conts for o in origins(x, fn)}
                    fits = [k for k, ro in sorted(reg_origins.items()) if orig & ro
                            and used <= k_members(k) and all(k_method(k, m) for m in called)
                            and (not lib or self._pl_lib_base(k) is not None
                                 or all(k_method(k, m) for ms in lib.values() for m in ms))]
                    fits = [k for k in fits if not any(k2 != k and k2 in e.mro(k) for k2 in fits)]
                    if len(fits) != 1:
                        continue
                    k = fits[0]
                    d = registry.setdefault(k, {"drains": set(), "callbacks": set(), "called": set(), "sites": set()})
                    d["drains"].add(fn.q)
                    d["called"] |= called
                    direct = {t for m in called for x in {k} | e.subclasses(k) for t in [e.lookup(x, m)] if t in fns}
                    d["callbacks"] |= direct
                    d.setdefault("direct", set()).update(direct)
                    for lf, ms in sorted(lib.items()):          # what the library function calls
                        got = {t for x in {k} | e.subclasses(k) for t in self._pl_lib_expand(x, sorted(ms))}
                        d["callbacks"] |= got
                        d.setdefault("library", {}).setdefault(lf, set()).update(got)
                    # the methods the drain calls itself (the element-method drains); a library function's are
                    # runs of the loop, not element methods
                    d["methods"] = set(d["direct"])
                    d["sites"] |= {r[3] for r in regs if r[2] == k}
                    if any(r[4] == "structure+interface" for r in regs if r[2] == k):
                        d["how"] = "structure+interface"
        # an element-method drain to a stored callable: a method the drain calls on each registered object
        # calls a callable the object stores (``call.call()``; ``self._target(*self._args)``). The callables stored
        # there (``loop.call_later(5, self.on_timeout)``, forwarded through ``Timer(seconds, target)``'s parameter, by
        # type or by interface) are the loop's callbacks, each a run of its own, and that call is no part of the
        # method's run. The objects are queued into the loop's container, so their constructor's stores are
        # hand-offs, not configuration (as for element slots)
        r69_skip: set = set()
        if registry:
            want: dict[str, set] = {}              # slot -> registry classes
            sites69: dict[str, list] = {}
            for k, d in registry.items():
                for q in sorted(d["methods"]):
                    g = fns[q]
                    if g.self_name is None or g.cls_receiver or g.self_name in g.assigns or g.cls is None:
                        continue
                    own, exc = self._pl_own(g), self._pl_except_calls(g)
                    for c in g.call_nodes:
                        F = c.func
                        if id(c) not in own or id(c) in exc or not isinstance(F, ast.Attribute) \
                                or not isinstance(F.value, ast.Name) or F.value.id != g.self_name \
                                or e.is_method(g.cls, F.attr) or e.prop(g.cls, F.attr):
                            continue
                        sk = f"{e.owners(g.cls, F.attr)[0]}.{F.attr}"
                        sk = e.canon.get(sk, sk)
                        want.setdefault(sk, set()).add(k)
                        sites69.setdefault(sk, []).append((q, c.lineno))
            if want:
                extra = [(fn, c, types.SimpleNamespace(targets=ts, bound=True))
                         for fn, c, ts, _, _, _ in self._pl_iface_calls({x.node.name for x in fns.values()})]
                plain = callables_stored(set(want))
                vals69 = callables_stored(set(want), extra)
                for sk in sorted(want):
                    ts = {q for q in vals69.get(sk, ()) if q in fns}
                    if not ts:
                        continue
                    for k in want[sk]:
                        d = registry[k]
                        d["callbacks"] |= ts
                        d.setdefault("stored", {})[sk] = sorted(ts)
                        if ts - set(plain.get(sk, ())):
                            d["how"] = "structure+interface"
                    r69_skip |= set(sites69[sk])
        reg_reach: dict = {}

        def by_registry(classes: frozenset) -> set:
            """What the callbacks of a registry loop whose registered class is among ``classes`` reach: a drain
            there runs inside a run of that loop (the trigger's ``handle_read`` draining its thunks)."""
            if classes not in reg_reach:
                reg_reach[classes] = reach({q for k, d in registry.items() if k in classes for q in d["callbacks"]})
            return reg_reach[classes]
        # 1. drains, by structure: a slot call in a loop (also an argument of a helper that calls its parameter),
        # outside an ``except`` handler, inside a while loop of the slot's own class hierarchy or reached from
        # one (or from a registry loop's callbacks of that hierarchy), and not on a Thread subclass's ``run``
        sites = []
        holder: dict[str, set] = {}               # element slot -> the loop containers its objects are taken from
        r82_skip: set = set()                      # (method, line) of an element method's stored-callable call
        for fn in fns.values():
            own = self._pl_own(fn)
            exc = self._pl_except_calls(fn)
            for c in fn.call_nodes:
                if id(c) not in own or id(c) in exc:
                    continue
                if id(c) not in fn.loop_calls:
                    # a popped callable called once per pass, in a function a while loop runs (``tm, _, cb =
                    # heapq.heappop(self._alarms); cb()`` in ``_loop``, which ``run``'s while loop calls): the main
                    # rule's popped drain, held to the overlay's while-loop precision below
                    keys, popped = self._pl_slot_keys(c, fn)
                    if keys and popped:
                        sites.append((fn, c, keys, True))
                    continue
                # a direct stored-callable call: ``t.callback(eventtime)`` / ``hdl.read_callback(
                # eventtime)`` on an element of containers of one project class. The attribute is an element slot
                # of the container's loop; the call contributes no closure edge (unresolved, not a parameter, not
                # on ``self``), so the stored callables are runs of their own with no cut to make. What the slot
                # holds is the fill rules' decision, as for the reactor drains (a method-named attribute never fills:
                # no container key).
                if isinstance(c.func, ast.Attribute) and isinstance(c.func.value, ast.Name) \
                        and not e.resolve_call(c, fn).targets:
                    dk: set[str] = set()
                    for k2 in self._pl_containers_of(c.func.value.id, fn):
                        for cls2 in sorted(self._pl_elem_classes(k2, None)):
                            sk2 = f"{e.owners(cls2, c.func.attr)[0]}.{c.func.attr}"
                            sk2 = e.canon.get(sk2, sk2)
                            dk.add(sk2)
                            holder.setdefault(sk2, set()).add(k2)
                    if dk:
                        sites.append((fn, c, sorted(dk), True))
                keys, popped = self._pl_slot_keys(c, fn)
                hd = self._pl_holders(c.func, keys, fn) if not e.resolve_call(c, fn).targets else {}
                keys = keys or sorted(hd)
                if keys:
                    sites.append((fn, c, keys, popped))
                    for k, hs in hd.items():
                        holder.setdefault(k, set()).update(hs)
                    continue
                r = e.resolve_call(c, fn)
                hk: set = set()
                for g in r.targets:
                    for pn in sorted(calls_param.get(g, ())):
                        a = _pl_param_arg(e, c, g, pn, r.bound, fn) if g in fns else None
                        ks, _ = self._pl_arg_slots(a, fn)
                        hd = self._pl_holders(a, ks, fn)
                        hk |= set(ks) | set(hd)
                        for k, hs in hd.items():
                            holder.setdefault(k, set()).update(hs)
                if hk:
                    sites.append((fn, c, sorted(hk), False))
                    continue
                # an element-method drain: a method called on an object taken out of a container
                # (``handle = self._ready.popleft()``; ``handle._run()``) that calls a callable the object stores
                # (``self._callback(*self._args)``): that attribute is an element slot of the container's loop, and
                # the stored callable's call is a run of its own, no part of the method's
                tc = self._pl_taken_from(c.func.value.id, fn) if isinstance(c.func, ast.Attribute) \
                    and isinstance(c.func.value, ast.Name) else set()
                tg = [t for t in r.targets if t in fns]
                if tc and not r.targets:           # an element of no inferred class: the classes stored there
                    ecs = [self._pl_elem_classes(k, i) for k, i in sorted(tc, key=str)]
                    if all(ecs):
                        tg = sorted({t for cs in ecs for x in cs for t in [e.lookup(x, c.func.attr)] if t in fns})
                ek: set = set()
                for g in tg if tc else ():
                    for sk, line in self._pl_elem_slot_calls(g):
                        ek.add(sk)
                        r82_skip.add((g, line))
                if ek:
                    for k in ek:
                        holder.setdefault(k, set()).update(x for x, _ in tc)
                    sites.append((fn, c, sorted(ek), True))
        # an element slot is the loop's when every object it is called on was taken out of containers of
        # one project class (``timeout = heapq.heappop(self._timeouts)``; ``self._run_callback(timeout.callback)``)
        holder = {k: hs for k, hs in holder.items()
                  if len({h.rsplit(".", 1)[0] for h in hs}) == 1 and next(iter(hs)).rsplit(".", 1)[0] in e.classes}

        def slot_cls(k: str) -> str:
            """The class whose loop drains slot ``k``: the slot's own class, or, for an element slot, the class of the
            containers its objects are taken from."""
            return next(iter(holder[k])).rsplit(".", 1)[0] if k in holder else k.rsplit(".", 1)[0]
        if not sites and not registry:
            return {}, []
        tables = set(getattr(e, "dispatch_tables", {}))
        drains: dict[str, set] = {}
        for fn, c, keys, popped in sites:
            for k in keys:
                o = slot_cls(k)
                if k in tables or o not in e.classes or k.rsplit(".", 1)[0] not in e.classes:
                    continue
                h = hier(o)
                if fn.q in thread_run(h):
                    continue
                if _span(c) in self._pl_work_spans(fn) or fn.q in own_loop(owned(o), None) or fn.q in by_registry(h):
                    drains.setdefault(k, set()).add(fn.q)
        if not drains and not registry:
            return {}, []
        # stores into drained slots: direct, and through parameters forwarded by any chain of calls
        setters: dict[str, set] = {}               # function -> {(slot, parameter)}
        stores: list[tuple] = []                   # (fn, call | None, value, slot, refs, api, how)
        storers: dict[str, set] = {}

        elem_storers: dict[str, set] = {}          # slot -> functions that store an element into it (a container)

        def store(fn, cont_keys, val, api, call=None, how="structure", elem=False):
            vals = self._pl_elts(val, fn) if elem else val.elts if isinstance(val, (ast.Tuple, ast.List)) else [val]
            for k in cont_keys:
                if k not in drains:
                    continue
                if elem:
                    elem_storers.setdefault(k, set()).add(fn.q)
                for v in vals:
                    v = self._pl_unwrap(v, fn)          # partial(stack_context.wrap(callback), *a): callback
                    if isinstance(v, ast.Name) and e.binder(fn, v.id) is fn and v.id in fn.params:
                        setters.setdefault(fn.q, set()).add((k, v.id))
                        storers.setdefault(k, set()).add(fn.q)
                        continue
                    refs = self._pl_refs(v, fn)
                    if refs:
                        storers.setdefault(k, set()).add(fn.q)
                        stores.append((fn, call, v, k, refs, api, how))
        for fn in fns.values():
            own = self._pl_own(fn)
            for cont, val, _ in fn.elem_stores:
                if id(val) in own:
                    store(fn, self._pl_keys(cont, fn), val, f"{_text(cont)} <- {_text(val)}", elem=True)
            for cont, val in self._pl_lib_stores(fn):   # selector data
                store(fn, self._pl_keys(cont, fn), val, f"{_text(cont)} <- {_text(val)} (selector data)", elem=True)
            for t, v in self._pl_attr_pairs(fn):          # also ``self._cb, self._args = cb, args``
                store(fn, self._pl_keys(t, fn), v, f"{_text(t)} = {_text(v)}")
        resolved = [(fn, c, [t for t in r.targets if t in fns], r.bound, r.text, "structure")
                    for fn, c, r in calls if r.targets and id(c) in self._pl_own(fn)]

        seen: set = set()

        def propagate(call_list):
            for _ in range(len(fns) + 1):
                changed = False
                for fn, c, targets, bound, text, how in call_list:
                    for g in targets:
                        for slot, pname in sorted(setters.get(g, ())):
                            a = _pl_param_arg(e, c, g, pname, bound, fn)
                            if a is None:
                                continue
                            a = self._pl_unwrap(a, fn)
                            if isinstance(a, ast.Name) and e.binder(fn, a.id) is fn and a.id in fn.params:
                                if (slot, a.id) not in setters.setdefault(fn.q, set()):
                                    setters[fn.q].add((slot, a.id))
                                    changed = True
                                continue
                            refs = self._pl_refs(a, fn)
                            if refs and (id(c), slot) not in seen:
                                seen.add((id(c), slot))
                                stores.append((fn, c, a, slot, refs, f"{text}()", how + ("+name" if how == "structure"
                                               and fns[g].node.name in _HANDOFF_NAMES else "")))
                                changed = True
                if not changed:
                    break
        propagate(resolved)
        # a drain that fills its own slot is an observer's notify, not a loop; the slot must hold something. A slot
        # that no function fills through a parameter, and that only ``__init__`` and its own callables (and code they
        # call) fill, is a state machine's next-step handler (``self._recv_handler = self._recv_pkthdr`` inside the
        # handlers): nothing outside hands it work, so it is no hand-off slot
        def chained(k):
            if any(sl == k for ss in setters.values() for sl, _ in ss):
                return False
            own = {q for x in stores if x[3] == k for q in x[4]}
            work = list(own)
            while work:
                for g in edges.get(work.pop(), ()):
                    if g not in own:
                        own.add(g)
                        work.append(g)
            return all(q in own or fns[q].node.name == "__init__" for q in storers[k])

        # (for precision) a slot only constructors fill (``self._on_body = on_body`` in ``__init__``, from a
        # constructor parameter) is configuration, set once per object: a parser's callbacks, a reloader's
        # ``callback``, a request's ``streaming_callback`` (also as another object's attribute, assigned in that
        # object's constructor). Nothing hands it work while the loop runs, so it is no hand-off queue. A container
        # slot some other class's constructor appends to stays a queue: that is a hand-off at construction time
        def configured(k):
            if k in holder:
                return False                       # its objects are queued into the loop's container
            h = hier(k.rsplit(".", 1)[0])
            return all(fns[q].node.name in ("__init__", "__new__") and
                       (owner_cls(fns[q]) in h or q not in elem_storers.get(k, ())) for q in storers[k])

        def fill():
            return {k for k in drains if storers.get(k) and not (drains[k] & storers[k]) and not chained(k)
                    and not configured(k)}
        filled = fill()
        if not filled and not registry:
            return {}, []
        loops: dict[str, set] = {k: set() for k in registry}
        for k in filled:
            loops.setdefault(slot_cls(k), set()).add(k)
        handoff_methods = {cls: sorted({g for g, ss in setters.items() if any(s in ks for s, _ in ss)})
                           for cls, ks in loops.items()}
        members = {cls: self._pl_members(cls) for cls in loops}
        # 2. untyped receivers, resolved by interface
        uses: dict[tuple, dict] = {}               # (function, parameter) -> {member: [(fn, Attribute node)]}
        for fn in fns.values():
            own = self._pl_own(fn)
            for n in _own_nodes(fn.node):
                if id(n) in own and isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name):
                    b = e.binder(fn, n.value.id)
                    p = n.value.id
                    if b is not None and p in b.params and p != b.self_name and p not in b.param_ann \
                            and p not in b.assigns and p not in b.other_binds:
                        uses.setdefault((b.q, p), {}).setdefault(n.attr, []).append((fn, n))
                    continue
                k = self._pl_attr_recv(n.value, fn) if id(n) in own and isinstance(n, ast.Attribute) else None
                if k is not None:
                    uses.setdefault(("attr", k), {}).setdefault(n.attr, []).append((fn, n))
        receivers: dict[tuple, str] = {}
        ambiguous: list[dict] = []
        evidence: dict[str, list] = {}
        for (bq, p), used in sorted(uses.items()):
            if bq != "attr" and any(t for t in e.param_types.get((bq, p), ())):
                continue                          # a class from some call site: the type rules decide
            fits = sorted(cls for cls in loops if loops[cls] and set(used) <= members[cls])   # slot loops only
            if not fits:
                continue
            if len(fits) > 1:
                ambiguous.append({"function": bq, "parameter": p, "members": sorted(used), "fits": fits}
                                 if bq != "attr" else
                                 {"function": "", "parameter": "", "attribute": p, "members": sorted(used), "fits": fits})
                continue
            cls = fits[0]
            slot_attrs = {k.rsplit(".", 1)[1] for k in loops[cls] if k not in holder}
            hands = sorted(m for m in used if e.lookup(cls, m) in handoff_methods[cls]) + \
                sorted(m for m in used if m in slot_attrs)
            if not hands:
                continue
            receivers[(bq, p)] = cls
            evidence.setdefault(cls, []).append({
                **({"function": bq, "parameter": p} if bq != "attr" else {"function": "", "parameter": "", "attribute": p}),
                "members": sorted(used), "handoff_uses": hands,
                "confidence": "structure+interface",
                "why": f"the only one of {len(loops)} structurally detected loop class(es) whose methods, properties "
                       f"and attributes contain every member used on `{p}`"})

        def recv_cls(x, fn):
            """The loop class a receiver expression was resolved to by interface, or None: an untyped parameter,
            or an untyped attribute of ``self``."""
            if isinstance(x, ast.Name):
                b = e.binder(fn, x.id)
                return receivers.get((b.q, x.id)) if b is not None else None
            k = self._pl_attr_recv(x, fn)
            return receivers.get(("attr", k)) if k is not None else None
        # 3. hand-offs through resolved receivers (and a bound-method alias of one), and slot stores on them
        icalls = []
        for fn in fns.values():
            own = self._pl_own(fn)
            for c in fn.call_nodes:
                if id(c) not in own:
                    continue
                F, cls, m = c.func, None, None
                if isinstance(F, ast.Attribute):
                    cls, m = recv_cls(F.value, fn), F.attr
                elif isinstance(F, ast.Name):
                    b = e.binder(fn, F.id)
                    vals = b.assigns.get(F.id, []) if b is not None and F.id not in b.params else []
                    if len(vals) == 1 and isinstance(vals[0], ast.Attribute):
                        cls, m = recv_cls(vals[0].value, b), vals[0].attr
                g = e.lookup(cls, m) if cls else None
                if g:
                    icalls.append((fn, c, [g], True, _text(F), "structure+interface"))
            for cont, val, _ in fn.elem_stores:
                if id(val) in own and isinstance(cont, ast.Attribute) and (cls := recv_cls(cont.value, fn)):
                    k = f"{e.owners(cls, cont.attr)[0]}.{cont.attr}"
                    store(fn, [e.canon.get(k, k)], val, f"{_text(cont)} <- {_text(val)}", how="structure+interface",
                          elem=True)
        propagate(resolved + icalls)
        # the slots and hand-off methods again, with what the resolved receivers store (``loop.on_tick.add(f)``)
        filled = fill()
        loops = {cls: {k for k in filled if slot_cls(k) == cls} for cls in loops}
        loops = {cls: ks for cls, ks in loops.items() if ks or cls in registry}
        handoff_methods = {cls: sorted({g for g, ss in setters.items() if any(s in ks for s, _ in ss)})
                           for cls, ks in loops.items()}
        # accesses of loop state through a resolved receiver (``loop.on_tick.remove(f)``): not in the facts
        iaccs: dict[str, list] = {}                # function -> [(state, rw, line, via)]
        for (bq, p), cls in receivers.items():
            for m, ns in uses[(bq, p)].items():
                if e.is_method(cls, m) or e.prop(cls, m):
                    continue
                k = f"{e.owners(cls, m)[0]}.{m}"
                k = e.canon.get(k, k)
                for fn, n in ns:
                    rw, via = ("write", "attribute") if not isinstance(n.ctx, ast.Load) else ("read", "attribute")
                    for c in fn.call_nodes:
                        if isinstance(c.func, ast.Attribute) and c.func.value is n and c.func.attr in _MUTATORS:
                            rw, via = "write", c.func.attr
                    for cont, _, how in fn.elem_stores:
                        if cont is n and how == "item":
                            rw, via = "write", "item"
                    iaccs.setdefault(fn.q, []).append((k, rw, n.lineno, via))
        pcall = self._pl_param_calls(calls, drains, callables_stored)
        # the loops and their callbacks
        out_loops: dict[str, dict] = {}
        cands: list[LoopCandidate] = []
        tfns = set(getattr(self, "_thread_fns", set()))
        tstates = set(getattr(self, "_thread_states", set()))
        # a future's done-callbacks run on the thread that completes it: a done-callback registered
        # on a future that may be an executor's is a thread context here, and its items keep the thread rules
        done_threads, done_sites = self._pl_done_threads()
        tfns |= done_threads
        cctx = getattr(self, "ctx_by_id", {}).get("caller")
        caller_entries = sorted(cctx.entries) if cctx is not None else []
        step_cache: dict[str, tuple] = {}
        # function -> the classes whose methods it calls directly (by type, or through a receiver resolved by
        # interface)
        loop_calls: dict[str, set] = {}            # function -> {(method called, its class)}
        loop_lines: dict[tuple, int] = {}
        for fn, c, ts, *_ in [(fn, c, r.targets) for fn, c, r in calls if id(c) in self._pl_own(fn)] + icalls:
            for t in ts:
                if t in fns and owner_cls(fns[t]):
                    loop_calls.setdefault(fn.q, set()).add((t, owner_cls(fns[t])))
                    loop_lines.setdefault((fn.q, t), c.lineno)
        tstates |= {a.state for q in done_threads for a in fns[q].accs
                    if not a.construction and not str(a.via).startswith("threadlocal:")}
        # loops one driver loop drains: merged into one loop named by the driver's class (``units``)
        units, merged_info = self._pl_merge_units(loops, drains, registry, wcalls, reach)
        for cls, members in units:
            slots = set().union(*(loops[m] for m in members))
            hs = [s for s in stores if s[3] in slots]       # no callable known yet: listed, with no runs
            cid = f"loop:{cls}"
            reg = self._pl_merged_registry([registry[m] for m in members if m in registry])
            cbs = sorted({q for s in hs for q in s[4] if q in fns} | (reg["callbacks"] if reg else set()))
            # a registry's hand-off is the registration (``add_channel``: ``map[fd] = self``)
            hm = sorted(set().union(*(handoff_methods[m] for m in members))
                        | ({x[0] for x in reg["sites"]} if reg else set()))
            # 4. cross-thread entries: a hand-off method a thread context reaches, or a public one that locks
            cross = []
            for g in hm + sorted({s[0].q for s in hs if s[1] is None and s[0].cls in members}):
                gf = fns[g]
                why = ("a thread, pool or greenlet context reaches it" if g in tfns else
                       "public and takes a lock" if self._public(gf) and gf.acquires else "")
                if why and not any(x["function"] == g for x in cross):
                    cross.append({"function": g, "why": why})
            kept_out = set(tstates)
            for x in cross:
                kept_out |= {a.state for a in fns[x["function"]].accs}
            runs: dict[str, tuple] = {}
            for q in cbs:
                runs[q] = self._pl_closure([q], pcall, r69_skip | r82_skip)
            runs["<drain>"] = self._pl_closure(sorted({q for k in slots for q in drains[k]} |
                                                      (reg["drains"] if reg else set())), pcall, r82_skip)
            conf = "structure+interface" if any(s[6] == "structure+interface" for s in hs) or \
                (reg and reg.get("how") == "structure+interface") else \
                "structure+name" if any(s[6].endswith("+name") for s in hs) else "structure"
            hnames = sorted({fns[g].node.name for g in hm if fns[g].cls == cls}) or sorted({fns[g].node.name for g in hm})
            short = cls.rsplit(".", 1)[1]
            question = (f"Are `{short}`'s callbacks and "
                        f"{' / '.join(f'`{short}.{h}`' for h in hnames) or f'`{short}`'} called only from the "
                        f"loop's thread?")
            if cls in merged_info:                 # the member loops' hand-offs, by their own classes
                hq = sorted({(fns[g].cls or "").rsplit(".", 1)[-1] + "." + fns[g].node.name for g in hm
                             if fns[g].cls in members}) or sorted({fns[g].node.name for g in hm})
                question = (f"Are the callbacks of `{short}`'s loop (the loops of "
                            f"{', '.join(f'`{m.rsplit('.', 1)[1]}`' for m in members)} it drains) and "
                            f"{' / '.join(f'`{h}`' for h in hq) or f'`{short}`'} called only from the loop's thread?")
            by_state: dict[str, list] = {}
            for run, (entry, parent) in sorted(runs.items()):
                for q in sorted(entry):
                    if q in tfns:
                        continue
                    accs = [(a.state, a.rw, a.line, a.via, a) for a in fns[q].accs
                            if not a.construction and not str(a.via).startswith("threadlocal:")]
                    accs += [(k, rw, line, via, None) for k, rw, line, via in iaccs.get(q, ())]
                    for st, rw, line, via, a in accs:
                        by_state.setdefault(st, []).append((run, q, rw, line, via, a, parent))
            blocked = set(kept_out) | {a.state for q in tfns if q in fns for a in fns[q].accs}
            # caller steps: a public function of the caller context, outside the loop's class hierarchy and not
            # itself a run, a drain or thread code, that calls into the loop (a call resolved, by type or by interface,
            # to a method of the loop's hierarchy other than a hand-off method, which only queues work in the loop's
            # own order: ``self.io_loop.remove_handler(fd)`` in ``TCPServer.stop``). Its
            # step is what those loop calls reach (the overlay's call edges), never the drain: a function whose call
            # runs the loop (``main()`` calling ``IOLoop.start()``) is the loop, not a step between its callbacks, and a
            # constructor (``__init__`` / ``__new__``) builds a new object, none of whose callbacks can be pending yet
            in_runs = set(cbs) | {q for k in slots for q in drains[k]} | (reg["drains"] if reg else set())
            drain_fns = {q for k in slots for q in drains[k]} | (reg["drains"] if reg else set())
            # the loop's family: the classes of its hierarchy whose subclasses all belong to it (a generic base such
            # as a ``Configurable`` that unrelated classes also derive from is not the loop)
            lh = {x for m in members for x in hier(m) if e.subclasses(x) <= hier(m)}
            steps_by_state: dict[str, list] = {}
            for E in caller_entries:
                if E in in_runs or E in tfns or E in hm or E not in fns or owner_cls(fns[E]) in lh \
                        or fns[E].node.name in ("__init__", "__new__"):
                    continue                       # a constructor builds a new object: no callback of it is pending
                into = sorted(t for t, oc in loop_calls.get(E, set()) if oc in lh and t not in hm)
                if not into:
                    continue
                if E not in step_cache:
                    step_cache[E] = self._pl_closure(into, pcall)
                entry, parent = step_cache[E]
                if drain_fns & set(entry):
                    continue
                parent = {**{t: (E, loop_lines.get((E, t), 0)) for t in into}, **parent}
                for q in sorted(entry):
                    if q in tfns or any(x.split(":")[0].rsplit(".", 1)[-1] in ("__init__", "__new__")
                                        for x in self.path(parent, q)[1:]):
                        continue                   # reached through a constructor: a new object, nothing pending
                    for a in fns[q].accs:
                        if a.construction or str(a.via).startswith("threadlocal:") or a.state not in by_state:
                            continue
                        steps_by_state.setdefault(a.state, []).append((E, q, a.rw, a.line, a.via, a, parent))
            for st in sorted(by_state):
                if st in blocked:
                    continue
                xs = by_state[st]
                spairs, sseen = [], set()
                for y in steps_by_state.get(st, ()):
                    for x in xs:
                        if x[2] != "write" and y[2] != "write":
                            continue
                        if x[5] is not None and y[5] is not None and _quiet(x[5], y[5]):
                            continue
                        k = (y[0], y[1], y[3], y[2], x[0], x[1], x[3], x[2])
                        if k not in sseen:
                            sseen.add(k)
                            spairs.append((y, x))
                pairs, seen = [], set()
                for i, x in enumerate(xs):
                    for y in xs[i + 1:]:
                        if x[0] == y[0] or (x[2] != "write" and y[2] != "write"):
                            continue
                        if x[5] is not None and y[5] is not None and _quiet(x[5], y[5]):
                            continue
                        r, w = (x, y) if (x[2], x[0], x[1], x[3]) <= (y[2], y[0], y[1], y[3]) else (y, x)
                        k = (r[0], r[1], r[3], r[2], w[0], w[1], w[3], w[2])
                        if k not in seen:
                            seen.add(k)
                            pairs.append((r, w))
                if not pairs and not spairs:
                    continue
                pairs.sort(key=lambda p: (p[0][1] == p[1][1], p[0][1], p[0][3], p[1][1], p[1][3], p[0][0], p[1][0]))
                # the steps nearest the access first (the public call that itself, or through the fewest calls,
                # touches the item), then by name
                spairs.sort(key=lambda p: (len(self.path(p[0][6], p[0][1])), p[0][0], p[0][1], p[0][3], p[1][0],
                                           p[1][1], p[1][3]))
                caller_only = not pairs

                def acc(x, step=False):
                    run, q, rw, line, via, a, parent = x
                    path = self.path(parent, q)
                    return Access(st, rw, q, fns[q].f.rel, line, sorted(a.held) if a is not None else [], via,
                                  "caller" if step else cid,
                                  ([f"{run} (caller step)"] if step else [] if run == "<drain>" else
                                   [f"{run} (callback)"]) + path,
                                  a.name if a is not None else "", [])
                ssample = [[acc(p[0], True), acc(p[1])] for p in spairs[:6]]
                steps = sorted({p[0][0] for p in spairs})
                step_ids: set = set()
                if caller_only:
                    pairs = [(p[1], p[0]) for p in spairs]          # (run access, step access): for the lists below
                    step_ids = {id(y) for y in steps_by_state.get(st, ())}
                    xs = xs + list(steps_by_state.get(st, ()))
                sample = ssample if caller_only else [[acc(p[0]), acc(p[1])] for p in pairs[:6]]
                involved, dup = [], set()
                for x in sorted(xs, key=lambda x: (x[1], x[3], x[2], x[0])):
                    if (x[1], x[3], x[2]) not in dup:
                        dup.add((x[1], x[3], x[2]))
                        a = acc(x, id(x) in step_ids)
                        a.path = []
                        involved.append(a)
                readers = sorted({x[1] for p in pairs for x in p if x[2] == "read"})
                writers = sorted({x[1] for p in pairs for x in p if x[2] == "write"})
                runs_in = sorted({x[0] for p in pairs for x in p} - set(steps)) if caller_only else \
                    sorted({x[0] for p in pairs for x in p})
                notes = ([f"project event loop {cid}: caller code ({', '.join(steps[:6])}"
                          f"{', ...' if len(steps) > 6 else ''}) and {len(runs_in)} run(s) of the loop "
                          f"({', '.join(runs_in[:6])}{', ...' if len(runs_in) > 6 else ''}) access it: on the loop's "
                          f"thread one runs whole before the other (ordering); from another thread the thread rules "
                          f"apply (ranking only)"] if caller_only else
                         [f"project event loop {cid}: accesses in {len(runs_in)} runs of the loop "
                          f"({', '.join(runs_in[:6])}{', ...' if len(runs_in) > 6 else ''}); one runs whole before the "
                          f"other, so the open question is their order, not an interleaving (ranking only)"])
                if steps and not caller_only:
                    notes.append(f"caller code also accesses it ({', '.join(steps[:6])}"
                                 f"{', ...' if len(steps) > 6 else ''}): ordered against the loop's callbacks on its "
                                 f"thread, the thread rules otherwise")
                if all(p[0][1] == p[1][1] and p[0][3] == p[1][3] for p in pairs):
                    notes.append("every conflicting pair is the same code reached from two contexts")
                if any(fns[r].is_gen for r in runs_in if r in fns):
                    notes.append("a callback is a generator: the loop may resume it, so it may also be suspended at a "
                                 "yield (not modelled)")
                pairs_total = len(spairs) if caller_only else len(pairs)
                if pairs_total > len(sample):
                    notes.append(f"{len(sample)} of {pairs_total} conflicting pairs shown; "
                                 f"{pairs_total - len(sample)} unlisted")
                if len(involved) > 20:
                    notes.append(f"20 of {len(involved)} accesses shown; {len(involved) - 20} unlisted")
                if not caller_only and len(spairs) > len(ssample):
                    # C-A2: off the caller-only path step_pairs keeps its own head of spairs beside the
                    # kept sample, so it discloses its own cut (on the caller-only path sample IS ssample
                    # and the pairs note above already covers the kept list)
                    notes.append(f"{len(ssample)} of {len(spairs)} caller-step pairs shown; "
                                 f"{len(spairs) - len(ssample)} unlisted")
                cands.append(LoopCandidate(
                    state=st, kind="cross-context", contexts=[cid] + (["caller"] if caller_only else []),
                    pairs=sample, accesses=involved[:20],
                    pairs_total=pairs_total, accesses_total=len(involved),
                    common_lockset=[], windows=[], gil="no-window",
                    gil_note=(f"project event loop ({cid}, {conf}): caller code and a callback the loop runs whole; "
                              f"if the caller runs on the loop's thread only their order is open, otherwise the thread "
                              f"rules apply. No window is judged and none is called unreachable"
                              if caller_only else
                              f"one project event loop ({cid}, {conf}): each access runs inside one callback, which "
                              f"the loop runs whole; only the order of whole callbacks is open. No window is judged "
                              f"and none is called unreachable: until the code shows the loop's callbacks run only on "
                              f"its thread, the thread rules stand for every other context"),
                    depends_on_sharing=False, notes=notes, one_loop=not caller_only,
                    loop_note=(f"project event loop {cid} ({conf}): caller code vs its callbacks" if caller_only else
                               f"one project event loop: callbacks of {cid} ({conf})"),
                    project_loop=cid, confidence=conf, callbacks=runs_in, readers=readers, writers=writers,
                    loop_question=question, caller_steps=steps, step_pairs=ssample,
                    step_pairs_total=len(spairs), caller_only=caller_only))
            out_loops[cid] = {
                "class": cls,
                "drains": {k: sorted(drains[k]) for k in sorted(slots)},
                "handoff_methods": hm,
                "callbacks": cbs,
                "handoffs": [{"function": s[0].q, "line": (s[1] or s[2]).lineno, "targets": sorted(s[4]),
                              "api": s[5], "slot": s[3], "confidence": s[6]}
                             for s in sorted(hs, key=lambda s: (s[0].q, (s[1] or s[2]).lineno, s[3]))],
                "receivers": [x for m in members for x in evidence.get(m, [])],
                "cross_thread": cross,
                "question": question,
                "done_callback_threads": done_sites,
            }
            loop_ans = self._q_answers.get(cid)
            if loop_ans is not None and isinstance(loop_ans.get("answer"), bool):
                from ..deploy.answers import answered_by
                # the project-loop question answered (``answer_question`` / the answers file): read by confirm's project-loop checks
                out_loops[cid]["answer"] = {"only_loop_thread": loop_ans["answer"], "by": answered_by(loop_ans)}
            if cls in merged_info:                 # one driver loop drains the member loops
                out_loops[cid]["aliases"] = [f"loop:{m}" for m in members]
                out_loops[cid]["merged"] = merged_info[cls]
                out_loops[cid]["members"] = {}
                for m in members:
                    mr = registry.get(m)
                    rec = {"class": m, "drains": {k: sorted(drains[k]) for k in sorted(loops[m])}}
                    if mr:
                        rec["registry"] = {"drains": sorted(mr["drains"]), "methods_called": sorted(mr["called"]),
                                           "registrations": [{"function": q, "line": line, "api": text}
                                                             for q, line, text in sorted(mr["sites"])]}
                    out_loops[cid]["members"][f"loop:{m}"] = rec
            elif reg:
                out_loops[cid]["registry"] = {
                    "drains": sorted(reg["drains"]), "methods_called": sorted(reg["called"]),
                    "registrations": [{"function": q, "line": line, "api": text}
                                      for q, line, text in sorted(reg["sites"])]}
                if reg.get("stored"):              # callables stored on the registered objects, run by the drain
                    out_loops[cid]["registry"]["stored_callables"] = reg["stored"]
                if reg.get("library"):             # methods a library function the drain calls runs
                    out_loops[cid]["registry"]["library_dispatch"] = {k: sorted(v) for k, v in
                                                                     sorted(reg["library"].items())}
        if ambiguous:
            out_loops["ambiguous_receivers"] = ambiguous
        if bundle is not None:
            mods = set(bundle)
            cands = [c for c in cands if e.index.module_of_file(self._file_of(c.state)) in mods]
        return out_loops, cands

    def _sched_loops(self, bundle) -> tuple[dict, list]:
        """Deferred-callback schedulers: ``register`` + dispatch without a driving ``while`` loop
        (``register_lookahead_callback`` / ``_process_lookahead``). Ranking only, like
        ``_project_loops``: it reads the finished analysis and writes nothing back.

        A method that stores one of its parameters into a slot is a *register* method; a method of the same
        class that calls the slot's contents -- a direct call, a ``for`` or a comprehension over them -- is a
        *dispatch* method, as is a loop over a same-class helper that reads the slot and never writes it
        (an event dispatcher's ``__handleEvent`` iterates ``self._getHandlers``). The class is then a *scheduler*
        of that slot, whether or not any ``while`` loop drives it (the key relaxation vs the project-loop rules: a flush or
        teardown may drive the dispatch instead). The registered callables, and the dispatching code, are
        the scheduler's *runs*: resolved refs as before, plus decorator-marked methods when a register call's
        argument flows from ``inspect.getmembers`` (the mark and the consumer are structural, never
        a name). Public caller-context functions calling into it, or siblings of a registered callback (its
        lifecycle, inside the hierarchy too when components extend the loop), are *steps*.
        Hand-off-only callers (they only feed the queue) and callers that run the dispatch are no steps.
        Two accesses of one item in two runs, or in a run and a step, give a ``LoopCandidate`` with id
        ``sched:<class>`` (``gil`` "no-window": only the order of whole runs is open).

        Two bridges the project-loop rules do not need. Register calls on untyped receivers resolve by interface
        (``_pl_iface_calls``: ``registry.lookup_object("worker")`` is untyped). A dispatch over ``X.<attr>``
        with ``X`` untyped links by attribute name to an established sched slot (confidence "structure+name"):
        the slot and its register are structural, the name only links the dispatch side. A typed receiver that
        is not the slot's class never links. Guards, as in the project-loop rules: a dispatch that stores into its own slot is an
        observer's notify, not a scheduler; constructor-only slots form nothing (registers are never
        constructors); fewer than two registration sites form caller-vs-callback candidates only. Four more
        unit boundaries keep the overlay from re-modelling what the rules already cover: a
        dispatch reached from a ``threading.Thread`` subclass's ``run`` is that thread's; a dispatch
        that takes a single item outside any loop is a one-shot ``next``, not a scheduler (with no driving
        ``while`` the repetition is in the dispatch: it iterates the slot); a dispatch that nulls or deletes
        its slot fires once, by construction; and a unit wired only from constructors, whose dispatch nothing
        calls, is lifecycle wiring, not an operated scheduler. At merge, the project-loop rules subsume the overlay per (state,
        class): a sched candidate they already cover is dropped, sched-only states stay.
        """
        e = self.e
        fns = e.fns
        calls = [(fn, c, e.resolve_call(c, fn)) for fn in fns.values() for c in fn.call_nodes]
        # 1. registers: a method (never a constructor) storing its own parameter into a slot
        setters: dict[str, set] = {}               # function -> {(slot, parameter)}
        stores: list[tuple] = []                   # (fn, call | None, value, slot, refs, api, how)
        storers: dict[str, set] = {}
        for fn in fns.values():
            if fn.cls is None or fn.node.name in ("__init__", "__new__"):
                continue
            own = self._pl_own(fn)
            pairs = [(cont, v) for cont, v, _ in fn.elem_stores if id(v) in own] + \
                [(t, v) for t, v in self._pl_attr_pairs(fn)]
            for cont, val in pairs:
                ks = self._pl_keys(cont, fn)
                if not ks:
                    continue
                for v in val.elts if isinstance(val, (ast.Tuple, ast.List)) else [val]:
                    v = self._pl_unwrap(v, fn)
                    if isinstance(v, ast.Name) and e.binder(fn, v.id) is fn and v.id in fn.params \
                            and v.id != fn.self_name and v.id not in fn.assigns and v.id not in fn.other_binds:
                        for k in ks:
                            setters.setdefault(fn.q, set()).add((k, v.id))
                            storers.setdefault(k, set()).add(fn.q)
                        continue
                    refs = self._pl_refs(v, fn)
                    if refs:
                        for k in ks:
                            storers.setdefault(k, set()).add(fn.q)
                            stores.append((fn, None, v, k, refs, f"{_text(cont)} <- {_text(v)}",
                                           "structure"))
        if not setters:
            return {}, []
        # 2. dispatches: a method calling a registered slot's contents (no while requirement). Typed
        # receivers go through the slot rules; an untyped ``X.<attr>`` links by attribute name.
        slot_regs: dict[str, set] = {}
        for g, ss in setters.items():
            for k, _ in ss:
                slot_regs.setdefault(k, set()).add(g)
        dispatches: dict[str, dict] = {}           # slot -> {function: confidence}
        disp_lines: dict[str, set] = {}            # slot -> {(function, line)} of the dispatch calls

        def disp_attr(it):
            if isinstance(it, ast.Call) and isinstance(it.func, ast.Attribute) \
                    and it.func.attr in ("values", "copy", "items") and not it.args and not it.keywords:
                it = it.func.value
            if isinstance(it, ast.Attribute) and isinstance(it.value, ast.Name):
                return it.attr, it.value
            return None, None

        def helper_iterated(fn, c):
            # some loop in fn iterates exactly this call, and a name it binds is called
            for node in ast.walk(fn.node):
                if isinstance(node, (ast.For, ast.AsyncFor)):
                    pairs = [(node.target, node.iter)]
                elif isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
                    pairs = [(g.target, g.iter) for g in node.generators]
                else:
                    continue
                for target, it in pairs:
                    if it is not c:
                        continue
                    bound = {n.id for n in ast.walk(target) if isinstance(n, ast.Name)}
                    for c2 in fn.call_nodes:
                        if isinstance(c2.func, ast.Name) and c2.func.id in bound:
                            return True
            return False

        for fn in fns.values():
            if fn.cls is None:
                continue
            own = self._pl_own(fn)
            for c in fn.call_nodes:
                if id(c) in own:
                    for k in self._pl_slot_keys(c, fn)[0]:
                        if k in slot_regs:
                            dispatches.setdefault(k, {}).setdefault(fn.q, "structure")
                            disp_lines.setdefault(k, set()).add((fn.q, c.lineno))
                if isinstance(c.func, ast.Name) and not e.resolve_call(c, fn).targets:
                    b = e.binder(fn, c.func.id)
                    iters = b.for_iters.get(c.func.id, ()) if b is not None else ()
                    for it in iters:
                        attr, recv = disp_attr(it)
                        if attr is None:
                            continue
                        for k in slot_regs:
                            if k.rsplit(".", 1)[-1] != attr:
                                continue
                            ts = {t for t in e.types(recv, b or fn) if t in e.classes}
                            kp = k.rsplit(".", 1)[0]
                            if not ts or kp in ts or any(kp in e.mro(t) for t in ts):
                                dispatches.setdefault(k, {}).setdefault(fn.q, "structure+name")
                                disp_lines.setdefault(k, set()).add((fn.q, c.lineno))
                # a dispatch through a same-class helper. `for h in self._handlers_for(c): h()`
                # dispatches the slots the helper reads, when the helper never writes them (a helper that
                # writes the slot computes it; one whose result is iterated but never called only inspects).
                if isinstance(c.func, ast.Attribute) and isinstance(c.func.value, ast.Name) \
                        and c.func.value.id in ("self", "cls"):
                    for t in e.resolve_call(c, fn).targets or ():
                        if t == fn.q or t not in fns or fns[t].cls != fn.cls:
                            continue
                        reads = {a.state for a in fns[t].accs if a.rw == "read"}
                        writes = {a.state for a in fns[t].accs if a.rw == "write"}
                        if not helper_iterated(fn, c):
                            continue
                        for k in sorted(slot_regs):
                            if k in reads and k not in writes:
                                dispatches.setdefault(k, {}).setdefault(fn.q, "structure+helper")
                                disp_lines.setdefault(k, set()).add((fn.q, c.lineno))
        # scheduler units: one class with a register and a dispatch of one slot. A dispatch that stores
        # into its own slot is an observer's notify, not a scheduler.
        units: dict[tuple, dict] = {}
        for k, regs in slot_regs.items():
            for disp, dconf in dispatches.get(k, {}).items():
                if disp in storers.get(k, ()):
                    continue
                for reg in regs:
                    C = fns[reg].cls
                    if C is None or fns[disp].cls != C:
                        continue
                    u = units.setdefault((C, k), {"regs": {}, "disps": {}})
                    u["regs"][reg] = {p for s, p in setters[reg] if s == k}
                    prev = u["disps"].get(disp)
                    u["disps"][disp] = dconf if prev is None else \
                        (prev if prev == dconf else "structure+name")
        if not units:
            return {}, []
        # as for project loops: a dispatch reached from a Thread subclass's ``run`` is that thread's work;
        # and a dispatch that takes a single item outside any loop is a one-shot ``next``, not a scheduler
        succ: dict[str, set] = {}
        for _fn, _c, _r in calls:
            if id(_c) in self._pl_own(_fn):
                succ.setdefault(_fn.q, set()).update(t for t in _r.targets if t in fns)
        truns = set()
        for _C, _k in units:
            if _C in e.classes and any(b == "threading.Thread" for x in e.mro(_C)
                                       for b in e.classes[x].ext_bases):
                _run = e.lookup(_C, "run")
                if _run in fns:
                    truns.add(_run)
        treach = set(truns)
        stack = list(truns)
        while stack:
            _g = stack.pop()
            for _t in succ.get(_g, ()):
                if _t not in treach:
                    treach.add(_t)
                    stack.append(_t)

        def _iter_ranges(_fn):
            out = []
            work = [_fn.node]
            while work:
                _n = work.pop()
                for _m in ast.iter_child_nodes(_n):
                    if isinstance(_m, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                        continue   # a loop inside a nested closure is not the dispatch iterating
                    if isinstance(_m, (ast.For, ast.AsyncFor, ast.While, ast.ListComp, ast.SetComp,
                                      ast.DictComp, ast.GeneratorExp)):
                        out.append((_m.lineno, _m.end_lineno))
                    work.append(_m)
            return out

        for _key in list(units):
            _u = units[_key]
            if set(_u["disps"]) & treach:
                del units[_key]     # the dispatch runs on a Thread subclass's thread
                continue
            _attr = _key[1].rsplit(".", 1)[-1]
            _consumed = False
            for _d in _u["disps"]:
                _self = fns[_d].self_name
                for _n in ast.walk(fns[_d].node):
                    _tgs = _n.targets if isinstance(_n, ast.Delete) else \
                        (list(_n.targets) if isinstance(_n, ast.Assign) else [])
                    for _t in _tgs:
                        if isinstance(_t, ast.Attribute) and _t.attr == _attr and \
                                isinstance(_t.value, ast.Name) and _t.value.id == _self and \
                                (isinstance(_n, ast.Delete) or
                                 (isinstance(_n, ast.Assign) and isinstance(_n.value, ast.Constant)
                                  and _n.value.value is None)):
                            _consumed = True
            if _consumed:
                del units[_key]     # the dispatch nulls or deletes its slot: it fires once
                continue
            _lines = {ln for g, ln in disp_lines.get(_key[1], ()) if g in _u["disps"]}
            if not any(lo <= ln <= hi for d in _u["disps"] for lo, hi in _iter_ranges(fns[d])
                       for ln in _lines):
                del units[_key]     # one-shot take: no dispatch call iterates the slot
        if not units:
            return {}, []
        # 3. callbacks: callables passed to the registers, through resolved calls and receivers resolved
        # by interface, with parameters forwarded by any chain of calls
        reg_of = {}
        for (C, k), u in units.items():
            for reg in u["regs"]:
                reg_of.setdefault(reg, set()).add(k)
        resolved = [(fn, c, [t for t in r.targets if t in fns], r.bound, r.text, "structure")
                    for fn, c, r in calls if r.targets and id(c) in self._pl_own(fn)]
        inames = {fns[g].node.name for g in reg_of}
        icalls = [(fn, c, [t for t in ts if t in reg_of], True, _text(c.func), how)
                  for fn, c, ts, _, _, how in self._pl_iface_calls(inames, locals_ok=True)]
        seen: set = set()

        def propagate(call_list):
            for _ in range(len(fns) + 1):
                changed = False
                for fn, c, targets, bound, text, how in call_list:
                    for g in targets:
                        for slot, pname in sorted(setters.get(g, ())):
                            if slot not in reg_of.get(g, ()):
                                continue
                            a = _pl_param_arg(e, c, g, pname, bound, fn) if g in fns else None
                            if a is None:
                                continue
                            a = self._pl_unwrap(a, fn)
                            if isinstance(a, ast.Name) and e.binder(fn, a.id) is fn and a.id in fn.params:
                                if (slot, a.id) not in setters.setdefault(fn.q, set()):
                                    setters[fn.q].add((slot, a.id))
                                    changed = True
                                continue
                            refs = self._pl_refs(a, fn)
                            if refs and (id(c), slot) not in seen:
                                seen.add((id(c), slot))
                                stores.append((fn, c, a, slot, refs, f"{text}()", how))
                                changed = True
                if not changed:
                    break
        propagate(resolved + icalls)
        tfns = set(getattr(self, "_thread_fns", set()))
        tstates = set(getattr(self, "_thread_states", set()))
        done_threads, done_sites = self._pl_done_threads()
        tfns |= done_threads
        tstates |= {a.state for q in done_threads for a in fns[q].accs
                    if not a.construction and not str(a.via).startswith("threadlocal:")}
        cctx = getattr(self, "ctx_by_id", {}).get("caller")
        caller_entries = sorted(cctx.entries) if cctx is not None else []
        loop_calls: dict[str, set] = {}
        loop_lines: dict[tuple, int] = {}
        called: set = set()
        for fn, c, ts, *_ in [(fn, c, r.targets) for fn, c, r in calls if id(c) in self._pl_own(fn)] + \
                [(fn, c, ts) for fn, c, ts, _, _, _ in icalls]:
            for t in ts:
                called.add(t)
                m = e._method_owner(fns[t]) if t in fns else None
                if t in fns and m is not None and m.cls:
                    loop_calls.setdefault(fn.q, set()).add((t, m.cls))
                    loop_lines.setdefault((fn.q, t), c.lineno)

        def hier(c: str) -> frozenset:
            down = {c} | e.subclasses(c)
            out = set(e.mro(c)) | down
            for x in down:
                out |= set(e.mro(x))
            return frozenset(out)

        def arg_from_getmembers(fn, node) -> bool:
            # the argument flows from inspect.getmembers: a Name through assigns, for-iters and
            # comprehensions (the introspection idiom that collects decorated handlers)
            seen: set[str] = set()
            stack = [node]
            for _ in range(8):
                if not stack:
                    return False
                x = stack.pop()
                if isinstance(x, ast.Name):
                    if x.id in seen:
                        continue
                    seen.add(x.id)
                    b = e.binder(fn, x.id)
                    if b is None:
                        continue
                    stack.extend(b.for_iters.get(x.id, ()))
                    stack.extend(b.for_pairs.get(x.id, ()))
                    stack.extend(b.assigns.get(x.id, ()))
                    continue
                if isinstance(x, ast.Call) and e.ext_name(x.func, fn) == "inspect.getmembers":
                    return True
                if isinstance(x, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
                    stack.extend(g.iter for g in x.generators)
            return False

        def own_body(root):
            out = []
            stack = [root]
            while stack:
                n = stack.pop()
                out.append(n)
                for ch in ast.iter_child_nodes(n):
                    if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)) and ch is not root:
                        continue
                    stack.append(ch)
            return out

        def marks(dfn) -> bool:
            # the decorator assigns an attribute on the function it decorates and returns that same
            # function (directly, or through a nested def it returns): a marker. A wrapper returning
            # a new function marks nothing.
            returned = {n.value.id for n in own_body(dfn.node) if isinstance(n, ast.Return)
                        and isinstance(n.value, ast.Name)}
            cands = [(dfn.params, dfn.node)]
            for n in ast.walk(dfn.node):
                if isinstance(n, ast.FunctionDef) and n.name in returned and n is not dfn.node:
                    cands.append(([a.arg for a in n.args.posonlyargs + n.args.args], n))
            for params, node in cands:
                if not params:
                    continue
                p = params[0]
                if p in ("self", "cls"):
                    if len(params) < 2:
                        continue
                    p = params[1]
                wrote = gives_back = False
                for n in own_body(node):
                    if isinstance(n, ast.Return) and isinstance(n.value, ast.Name) and n.value.id == p:
                        gives_back = True
                    tgts = n.targets if isinstance(n, ast.Assign) else \
                        [n.target] if isinstance(n, (ast.AnnAssign, ast.AugAssign)) else []
                    for tg in tgts:
                        if isinstance(tg, ast.Attribute) and isinstance(tg.value, ast.Name) \
                                and tg.value.id == p:
                            wrote = True
                    if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call) \
                            and isinstance(n.value.func, ast.Name) and n.value.func.id == "setattr" \
                            and n.value.args and isinstance(n.value.args[0], ast.Name) \
                            and n.value.args[0].id == p:
                        wrote = True
                if wrote and gives_back:
                    return True
            return False

        def marked(m) -> bool:
            for d in m.node.decorator_list:
                f = d.func if isinstance(d, ast.Call) else d
                r = e.expr_ref(f, m)
                if r is None or r[1] not in fns:
                    continue
                if marks(fns[r[1]]):
                    return True
            return False

        # decorator-marked callbacks fed by introspection. A register call whose argument flows
        # from inspect.getmembers (never a resolved ref) registers the marked methods of the site class's
        # hierarchy: the mark is structural (the decorator assigns attributes on the function and returns
        # it), the consumer is structural (getmembers into the register), never a name.
        deco_done: set = set()
        for sfn, c, r in calls:
            if id(c) not in self._pl_own(sfn):
                continue
            for g in [t for t in r.targets or () if t in reg_of]:
                if g not in fns:
                    continue
                for slot, pname in sorted(setters.get(g, ())):
                    if slot not in reg_of.get(g, ()) or (id(c), slot) in deco_done:
                        continue
                    a = _pl_param_arg(e, c, g, pname, r.bound, sfn)
                    if a is None:
                        continue
                    a = self._pl_unwrap(a, sfn)
                    if self._pl_refs(a, sfn):
                        continue
                    if not isinstance(a, ast.Name) or not arg_from_getmembers(sfn, a):
                        continue
                    if sfn.cls is None:
                        continue
                    found = sorted(q for q, m in fns.items() if m.cls in hier(sfn.cls) and marked(m))
                    if not found:
                        continue
                    deco_done.add((id(c), slot))
                    stores.append((sfn, c, a, slot, frozenset(found),
                                   f"{fns[g].node.name}() via getmembers", "structure+decorator"))

        out_loops: dict[str, dict] = {}
        cands: list[LoopCandidate] = []
        step_cache: dict[tuple, tuple] = {}
        for (C, k), u in sorted(units.items()):
            cid = f"sched:{C}"
            hs = [s for s in stores if s[3] == k]
            if not any(s[0].node.name not in ("__init__", "__new__") for s in hs) and \
                    not (set(u["disps"]) & called):
                continue   # wired only from constructors, dispatch never called: lifecycle, not a scheduler
            cbs = sorted({q for s in hs for q in s[4] if q in fns})
            hm = sorted(u["regs"])
            cross = []
            for g in hm + sorted({s[0].q for s in hs if s[1] is None and s[0].cls == C}):
                gf = fns[g]
                why = ("a thread, pool or greenlet context reaches it" if g in tfns else
                       "public and takes a lock" if self._public(gf) and gf.acquires else "")
                if why and not any(x["function"] == g for x in cross):
                    cross.append({"function": g, "why": why})
            kept_out = set(tstates)
            for x in cross:
                kept_out |= {a.state for a in fns[x["function"]].accs}
            runs: dict[str, tuple] = {}
            for q in cbs:
                runs[q] = self._pl_closure([q])
            runs["<drain>"] = self._pl_closure(sorted(u["disps"]), skip=disp_lines.get(k, ()))
            conf = "structure+interface" if any(s[6] == "structure+interface" for s in hs) else \
                "structure+decorator" if any(s[6] == "structure+decorator" for s in hs) else \
                "structure+name" if (any(s[6].endswith("+name") for s in hs) or
                                     any(v == "structure+name" for v in u["disps"].values())) else \
                "structure+helper" if any(v == "structure+helper" for v in u["disps"].values()) \
                else "structure"
            hnames = sorted({fns[g].node.name for g in hm})
            short = C.rsplit(".", 1)[1]
            question = (f"Are `{short}`'s callbacks and "
                        f"{' / '.join(f'`{short}.{h}`' for h in hnames) or f'`{short}`'} called only from one "
                        f"thread?")
            by_state: dict[str, list] = {}
            for run, (entry, parent) in sorted(runs.items()):
                for q in sorted(entry):
                    if q in tfns:
                        continue
                    for a in fns[q].accs:
                        if a.construction or str(a.via).startswith("threadlocal:") or a.state == k:
                            continue       # the slot itself is the mechanism, never the race
                        by_state.setdefault(a.state, []).append((run, q, a.rw, a.line, a.via, a, parent))
            blocked = set(kept_out) | {a.state for q in tfns if q in fns for a in fns[q].accs}
            in_runs = set(cbs) | set(u["disps"])
            lh = {x for x in hier(C) if e.subclasses(x) <= hier(C)}
            cb_classes = {fns[q].cls for q in cbs if q in fns}
            cregs = {g for g in setters if g in fns and fns[g].cls == C}
            steps_by_state: dict[str, list] = {}
            for E in caller_entries:
                mE = e._method_owner(fns[E]) if E in fns else None
                ocE = mE.cls if mE is not None else None
                if E in in_runs or E in tfns or E in hm or E not in fns \
                        or fns[E].node.name in ("__init__", "__new__"):
                    continue
                into = sorted(t for t, oc in loop_calls.get(E, set()) if oc in lh and t not in hm)
                # A sibling of a registered callback (its object's lifecycle: setup/teardown) competes with
                # the deferred callback even when it never calls the scheduler (a session's end hook):
                # the callback runs after its registration returns, so their order is open.
                sibling = ocE is not None and ocE in cb_classes
                if ocE in lh and not sibling:
                    continue   # the loop's own internals are not steps; a lifecycle sibling is even
                    # inside the hierarchy (components that extend the loop)
                if not into and not sibling:
                    continue
                if into and all(t in cregs for t in into):
                    continue   # hand-off-only callers feed the queue; they are not steps
                if (E, C) not in step_cache:
                    step_cache[(E, C)] = self._pl_closure(into or [E], skip_arg=True)
                entry, parent = step_cache[(E, C)]
                if set(u["disps"]) & set(entry):
                    continue
                if sibling and into:
                    entry = {**entry, E: None}   # a lifecycle sibling that calls into the loop
                    # competes with its own frame too (a connect that reads _poller in its frame
                    # while _on_registered writes it); a pure caller's frame stays out (its reads
                    # precede the callbacks it fires: causal, not open; pairs with others'
                    # callbacks stay uncovered, conservative)
                parent = {**{t: (E, loop_lines.get((E, t), 0)) for t in into}, **parent}
                for q in sorted(entry):
                    if q in tfns or any(x.split(":")[0].rsplit(".", 1)[-1] in ("__init__", "__new__")
                                        for x in self.path(parent, q)[1:]):
                        continue
                    for a in fns[q].accs:
                        if a.construction or str(a.via).startswith("threadlocal:") or a.state not in by_state:
                            continue
                        steps_by_state.setdefault(a.state, []).append((E, q, a.rw, a.line, a.via, a, parent))
            _dec = {q for s in hs if s[6] == "structure+decorator" for q in s[4]}
            _res_sites = {(s[0].q, (s[1] or s[2]).lineno) for s in hs if s[6] != "structure+decorator"}
            weak = (len(_res_sites) + len(_dec)) < 2
            for st in sorted(by_state):
                if st in blocked:
                    continue
                xs = by_state[st]
                spairs, sseen = [], set()
                for y in steps_by_state.get(st, ()):
                    for x in xs:
                        if x[2] != "write" and y[2] != "write":
                            continue
                        if x[5] is not None and y[5] is not None and _quiet(x[5], y[5]):
                            continue
                        kk = (y[0], y[1], y[3], y[2], x[0], x[1], x[3], x[2])
                        if kk not in sseen:
                            sseen.add(kk)
                            spairs.append((y, x))
                pairs, seen = [], set()
                for i, x in enumerate(xs):
                    for y in xs[i + 1:]:
                        if x[0] == y[0] or (x[2] != "write" and y[2] != "write"):
                            continue
                        if x[5] is not None and y[5] is not None and _quiet(x[5], y[5]):
                            continue
                        r, w = (x, y) if (x[2], x[0], x[1], x[3]) <= (y[2], y[0], y[1], y[3]) else (y, x)
                        kk = (r[0], r[1], r[3], r[2], w[0], w[1], w[3], w[2])
                        if kk not in seen:
                            seen.add(kk)
                            pairs.append((r, w))
                if not pairs and not spairs:
                    continue
                pairs.sort(key=lambda p: (p[0][1] == p[1][1], p[0][1], p[0][3], p[1][1], p[1][3], p[0][0], p[1][0]))
                spairs.sort(key=lambda p: (len(self.path(p[0][6], p[0][1])), p[0][0], p[0][1], p[0][3], p[1][0],
                                           p[1][1], p[1][3]))
                caller_only = not pairs
                if weak and not caller_only:
                    continue           # one registration site: a callback-vs-teardown pair only

                def acc(x, step=False):
                    run, q, rw, line, via, a, parent = x
                    path = self.path(parent, q)
                    return Access(st, rw, q, fns[q].f.rel, line, sorted(a.held) if a is not None else [], via,
                                  "caller" if step else cid,
                                  ([f"{run} (caller step)"] if step else [] if run == "<drain>" else
                                   [f"{run} (callback)"]) + path,
                                  a.name if a is not None else "", [])
                ssample = [[acc(p[0], True), acc(p[1])] for p in spairs[:6]]
                steps = sorted({p[0][0] for p in spairs})
                step_ids: set = set()
                if caller_only:
                    pairs = [(p[1], p[0]) for p in spairs]
                    step_ids = {id(y) for y in steps_by_state.get(st, ())}
                    xs = xs + list(steps_by_state.get(st, ()))
                sample = ssample if caller_only else [[acc(p[0]), acc(p[1])] for p in pairs[:6]]
                involved, dup = [], set()
                for x in sorted(xs, key=lambda x: (x[1], x[3], x[2], x[0])):
                    if (x[1], x[3], x[2]) not in dup:
                        dup.add((x[1], x[3], x[2]))
                        a = acc(x, id(x) in step_ids)
                        a.path = []
                        involved.append(a)
                readers = sorted({x[1] for p in pairs for x in p if x[2] == "read"})
                writers = sorted({x[1] for p in pairs for x in p if x[2] == "write"})
                runs_in = sorted({x[0] for p in pairs for x in p} - set(steps)) if caller_only else \
                    sorted({x[0] for p in pairs for x in p})
                notes = ([f"deferred-callback scheduler {cid}: caller code ({', '.join(steps[:6])}"
                          f"{', ...' if len(steps) > 6 else ''}) and {len(runs_in)} run(s) of the scheduler "
                          f"({', '.join(runs_in[:6])}{', ...' if len(runs_in) > 6 else ''}) access it: on one "
                          f"thread one runs whole before the other (ordering); from another thread the thread "
                          f"rules apply (ranking only)"] if caller_only else
                         [f"deferred-callback scheduler {cid}: accesses in {len(runs_in)} runs of the scheduler "
                          f"({', '.join(runs_in[:6])}{', ...' if len(runs_in) > 6 else ''}); one runs whole before "
                          f"the other, so the open question is their order, not an interleaving "
                          f"(ranking only)"])
                if steps and not caller_only:
                    notes.append(f"caller code also accesses it ({', '.join(steps[:6])}"
                                 f"{', ...' if len(steps) > 6 else ''}): ordered against the scheduler's callbacks "
                                 f"on its thread, the thread rules otherwise")
                if all(p[0][1] == p[1][1] and p[0][3] == p[1][3] for p in pairs):
                    notes.append("every conflicting pair is the same code reached from two contexts")
                if any(fns[r].is_gen for r in runs_in if r in fns):
                    notes.append("a callback is a generator: the loop may resume it, so it may also be suspended at a "
                                 "yield (not modelled)")
                pairs_total = len(spairs) if caller_only else len(pairs)
                if pairs_total > len(sample):
                    notes.append(f"{len(sample)} of {pairs_total} conflicting pairs shown; "
                                 f"{pairs_total - len(sample)} unlisted")
                if len(involved) > 20:
                    notes.append(f"20 of {len(involved)} accesses shown; {len(involved) - 20} unlisted")
                if not caller_only and len(spairs) > len(ssample):
                    # C-A2: off the caller-only path step_pairs keeps its own head of spairs beside the
                    # kept sample, so it discloses its own cut (on the caller-only path sample IS ssample
                    # and the pairs note above already covers the kept list)
                    notes.append(f"{len(ssample)} of {len(spairs)} caller-step pairs shown; "
                                 f"{len(spairs) - len(ssample)} unlisted")
                cands.append(LoopCandidate(
                    state=st, kind="cross-context", contexts=[cid] + (["caller"] if caller_only else []),
                    pairs=sample, accesses=involved[:20],
                    pairs_total=pairs_total, accesses_total=len(involved),
                    common_lockset=[], windows=[], gil="no-window",
                    gil_note=(f"deferred-callback scheduler ({cid}, {conf}): caller code and a callback the "
                              f"scheduler runs whole; if the caller runs on the scheduler's thread only their order "
                              f"is open, otherwise the thread rules apply. No window is judged and none is called "
                              f"unreachable" if caller_only else
                              f"one deferred-callback scheduler ({cid}, {conf}): each access runs inside one "
                              f"callback, which the scheduler runs whole; only the order of whole callbacks is open. "
                              f"No window is judged and none is called unreachable: until the code shows the "
                              f"scheduler's callbacks run only on its thread, the thread rules stand for every "
                              f"other context"),
                    depends_on_sharing=False, notes=notes, one_loop=not caller_only,
                    loop_note=(f"deferred-callback scheduler {cid} ({conf}): caller code vs its callbacks"
                               if caller_only else f"one scheduler: callbacks of {cid} ({conf})"),
                    project_loop=cid, confidence=conf, callbacks=runs_in, readers=readers, writers=writers,
                    loop_question=question, caller_steps=steps, step_pairs=ssample,
                    step_pairs_total=len(spairs), caller_only=caller_only))
            out_loops[cid] = {
                "class": C,
                "slot": k,
                "drains": {k: sorted(u["disps"])},
                "handoff_methods": hm,
                "callbacks": cbs,
                "handoffs": [{"function": s[0].q, "line": (s[1] or s[2]).lineno, "targets": sorted(s[4]),
                              "api": s[5], "slot": s[3], "confidence": s[6]}
                             for s in sorted(hs, key=lambda s: (s[0].q, (s[1] or s[2]).lineno, s[3]))],
                "receivers": [],
                "cross_thread": cross,
                "question": question,
                "done_callback_threads": done_sites,
            }
        if bundle is not None:
            mods = set(bundle)
            cands = [c for c in cands if e.index.module_of_file(self._file_of(c.state)) in mods]
        return out_loops, cands

    def _detail(self) -> dict:
        out = {}
        bf = getattr(self.e, "blocking_fns", {})
        for q, fn in sorted(self.e.fns.items()):
            code = self.code(q)
            pts = []
            if code is not None:
                code.classify(self.model_of(q))
                pts = sorted({(code.line(k), d.split(" (")[0][:60]) for k, d in code.kind[self.model_of(q)].items()})
            entry = self.entry_locks(q)
            out[q] = {
                "file": fn.f.rel, "line": fn.node.lineno, "async": fn.is_async,
                "entry_locks": sorted(entry),
                "calls": [{"line": line, "targets": t, "status": st, "text": text, "locks": sorted(h)}
                          for t, line, h, st, text, span in fn.calls],
                "accesses": [{"state": a.state, "rw": a.rw, "line": a.line, "locks": sorted(a.held),
                              "locks_with_entry": sorted(a.held | entry), "via": a.via,
                              **({"name": a.name} if a.name else {})}
                             for a in fn.accs],
                # accesses of objects shared with a started thread (never in "accesses"); only when there are some
                **({"start_shared": [{"state": a.state, "rw": a.rw, "line": a.line, "locks": sorted(a.held),
                                      "locks_with_entry": sorted(a.held | entry), "via": a.via, "role": a.sharing[0]}
                                     for a in fn.start_shared_accs]} if fn.start_shared_accs else {}),
                # accesses of shared-memory objects and lifecycles (never in "accesses"); only when there are some
                **({"process_shared": [{"state": a.state, "rw": a.rw, "line": a.line, "locks": sorted(a.held),
                                        "via": a.via, "role": a.sharing[0], "contexts": sorted(a.sharing[1])}
                                       for a in fn.process_shared_accs]} if fn.process_shared_accs else {}),
                "acquires": [{"lock": lock, "line": line, "held": sorted(held), "try": tr,
                              **({"via": fn.acquire_via[(lock, line)]} if (lock, line) in fn.acquire_via else {})}
                             for lock, line, held, tr in fn.acquires],
                "switch_points": [list(p) for p in pts],
                "handoffs": self.handoffs_of(q),
                "blocking": [self._blocking_public(b) for b in fn.blocking],
                "blocks_via": [{"line": line, "callee": t, "ops": sorted(bf[t])}
                               for t, line in sorted({(t, line) for targets, line, *_ in fn.calls
                                                      for t in targets if t in bf and t != q}, key=lambda x: (x[1], x[0]))],
            }
        return out


@heavy
def concurrency_facts(index: CodeIndex, bundle=None, runtime: str | None = None) -> ConcurrencyFacts:
    """The static concurrency facts of a code index (see the module docstring for every rule).
    ``bundle`` limits the reported contexts, candidates and questions to one module or bundle;
    the analysis itself always covers the whole clone, since calls cross bundles. ``runtime``
    (``cpython-gil`` | ``cpython2-gil``) judges the switch windows; None detects it from the census's
    ``python_target``."""
    b = _resolve_bundle(index, bundle)
    return _Analysis(index, runtime=runtime).run(b)
