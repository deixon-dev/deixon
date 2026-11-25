"""Slice proposer: one event loop judged per object, not per package.

Synchronous caller code was judged one-loop only when the whole package was asyncio-only. A package that starts a few
executor threads (signing, GSS) that touch their own state, so every synchronous public method was "thread-callable"
and its pairs were judged by the thread rules: caller-as-thread "GIL: reachable" pairs filled every top 10. Now a
thread-callable synchronous access (or a callback context, or a project loop's draining thread) is assumed to run on
the loop's thread when loop code also uses the item and no thread context of the package reaches it
(``concurrency.py`` ``_loop_side``); an item a thread context reaches keeps the thread rules. Fixtures are synthetic,
written to ``tmp_path`` and read statically, never run."""

import textwrap

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.survey.slices import ONE_LOOP_GIL, propose_slices

# a library task and synchronous public writers on loop state (``_offsets``: a call between check and use, no await)
CONSUMER = """\
    import asyncio


    class Consumer:
        def __init__(self, loop):
            self._loop = loop
            self._pending = None
            self._offsets = {}
            self._task = asyncio.ensure_future(self._routine(), loop=loop)

        async def _routine(self):
            while True:
                if self._pending is None:
                    await asyncio.sleep(0.1)
                    self._pending = []
                self._bump()

        def _bump(self):
            if "n" not in self._offsets:
                self._log("bump")
                self._offsets = {"n": 1}

        def _log(self, m):
            print(m)

        async def subscribe(self, topics):
            self._pending = list(topics)

        def seek(self, n):
            self._log("seek")
            self._offsets = {"n": n}

        def reset(self):
            self._log("reset")
            self._offsets = {}
"""

# an executor helper (one pool thread) touching only its own state, as a signing helper might
SIGNER = """\
    import asyncio


    class Signer:
        def __init__(self):
            self._cache = {}

        def _sign(self, data):
            if data not in self._cache:
                self._compute(data)
                self._cache[data] = 1
            return self._cache[data]

        def _compute(self, data):
            print(data)

        async def sign(self, data):
            loop = asyncio.get_event_loop()
            return await loop.run_in_executor(None, self._sign, data)

        def clear(self):
            self._compute("clear")
            self._cache = {}
"""

# the executor helper writes the consumer's own state: ``_offsets`` is reached by a thread context
SHARED = CONSUMER + """\

        async def commit(self):
            await self._loop.run_in_executor(None, self._flush)

        def _flush(self):
            self._log("flush")
            self._offsets = {}
"""

# state only synchronous public code touches (no task, no coroutine): nothing ties it to the loop
REGISTRY = """\
    class Registry:
        def __init__(self):
            self._items = {}

        def add(self, k):
            if k not in self._items:
                self._note(k)
                self._items[k] = 1

        def drop(self, k):
            self._note(k)
            self._items = {}

        def _note(self, k):
            print(k)
"""


def _write(root, files: dict) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))


def _run(root, files):
    _write(root, {"pkg/__init__.py": "", **files})
    index = build_index(str(root))
    facts = concurrency_facts(index)
    return facts, propose_slices(index, root=root, patterns=None, history_root=None, facts=facts)


def _cand(facts, suffix):
    return next(c for c in facts.candidates if c.state.endswith(suffix))


def _prop(props, suffix):
    return next(p for p in props if any(s.endswith(suffix) for s in p.state))


def _race_labels(p):
    return [s.label for s in p.signals if s.kind == "race"]


def _pool(facts):
    return [c for c in facts.contexts if c.kind == "thread" and c.handoff == "pool"]


def test_executor_thread_on_unrelated_state_leaves_loop_side_candidates_one_loop(tmp_path):
    facts, props = _run(tmp_path, {"pkg/consumer.py": CONSUMER, "pkg/signer.py": SIGNER})
    assert not facts.asyncio_only                  # the asyncio-only gate is off: the package starts a pool thread
    assert _pool(facts) and any("Signer._sign" in q for c in _pool(facts) for q in c.entries)
    off = _cand(facts, "Consumer._offsets")        # seek/reset: synchronous public writers (thread-callable)
    assert off.one_loop and off.gil == "unreachable" and "GIL n/a" in off.gil_note
    assert "no thread context of the package reaches" in off.loop_note
    assert off.caller_gil != "reachable"           # two user tasks cannot interleave without a suspension
    eng = facts._engine                            # per access: ``seek`` alone is loop-side
    seek = [x for x in eng.raw[off.state] if x[0].id == "caller" and x[2].endswith("Consumer.seek")]
    assert seek and eng._on_loop(seek)[0]
    pend = _cand(facts, "Consumer._pending")
    assert pend.one_loop and pend.gil == "reachable"
    p_off, p_pend = _prop(props, "Consumer._offsets"), _prop(props, "Consumer._pending")
    assert p_off.gil == ONE_LOOP_GIL and p_pend.gil == ONE_LOOP_GIL
    labs = _race_labels(p_off)
    assert labs and all(lab.startswith("one event loop") for lab in labs)
    assert not any("free-threaded" in lab or "needs sharing" in lab for lab in labs)
    assert p_pend.rank < p_off.rank                # the await race ranks above the no-suspension window


def test_state_the_executor_thread_reaches_keeps_the_thread_rules(tmp_path):
    facts, props = _run(tmp_path, {"pkg/consumer.py": SHARED, "pkg/signer.py": SIGNER})
    off = _cand(facts, "Consumer._offsets")        # written by ``_flush`` in the pool thread
    assert not off.one_loop and off.loop_note == ""
    assert off.gil == "reachable" and "GIL n/a" not in off.gil_note
    p = _prop(props, "Consumer._offsets")
    assert p.gil == "reachable"
    assert not any(lab.startswith("one event loop") for lab in _race_labels(p))
    # per access: ``seek`` (a synchronous public writer no thread runs) is not loop-side, because the pool thread
    # reaches ``_offsets`` -- whether or not that thread access is in the candidate's pairs
    eng = facts._engine
    seek = [x for x in eng.raw[off.state] if x[0].id == "caller" and x[2].endswith("Consumer.seek")]
    assert seek and off.state in eng._thread_states and not any(x[2] in eng._thread_fns for x in seek)
    assert eng._on_loop(seek) == (False, "")
    cache = _cand(facts, "Signer._cache")          # the helper's own state: pool thread vs ``clear``
    assert not cache.one_loop and cache.gil == "reachable"
    assert _prop(props, "Signer._cache").gil == "reachable"
    # an item no thread reaches is still one-loop in the same package
    assert _cand(facts, "Consumer._pending").one_loop


def test_sync_only_state_in_a_mixed_package_keeps_the_thread_rules(tmp_path):
    """No loop code uses ``Registry._items``: its synchronous public methods are not assumed to run on a loop."""
    facts, props = _run(tmp_path, {"pkg/consumer.py": CONSUMER, "pkg/signer.py": SIGNER,
                                   "pkg/registry.py": REGISTRY})
    reg = _cand(facts, "Registry._items")
    assert not reg.one_loop
    assert _cand(facts, "Consumer._offsets").one_loop


def test_asyncio_only_package_is_unchanged(tmp_path):
    """The asyncio-only rule stands: there synchronous caller code is loop-side without a loop anchor."""
    facts, _ = _run(tmp_path, {"pkg/consumer.py": CONSUMER, "pkg/registry.py": REGISTRY})
    assert facts.asyncio_only
    assert _cand(facts, "Consumer._offsets").one_loop
    assert "asyncio-only package" in _cand(facts, "Consumer._offsets").loop_note


# a done callback on the library's own task (``add_done_callback``): a callback context, model "threads" outside an
# asyncio-only package
CALLBACK = CONSUMER.replace(
    "            self._task = asyncio.ensure_future(self._routine(), loop=loop)\n",
    "            self._task = asyncio.ensure_future(self._routine(), loop=loop)\n"
    "            self._task.add_done_callback(self._done)\n") + """\

        def _done(self, task):
            self._pending = None
"""


def test_callback_registered_by_loop_code_on_loop_state_is_one_loop(tmp_path):
    facts, _ = _run(tmp_path, {"pkg/consumer.py": CALLBACK, "pkg/signer.py": SIGNER})
    cb = [c for c in facts.contexts if c.kind == "callback" and any(q.endswith("Consumer._done") for q in c.entries)]
    assert cb and cb[0].model == "threads"
    pend = _cand(facts, "Consumer._pending")
    assert any(x == cb[0].id for x in pend.contexts)
    assert pend.one_loop and "callbacks registered by loop code" in pend.loop_note
