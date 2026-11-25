"""Concurrency facts (src/deixon_engine/index/concurrency.py): calls through handler tables (dicts of functions
built from literals) are ``dispatch:<table>`` call edges, so the contexts that run the dispatching loop reach the
handlers; ``threading.Thread.__init__(self, target=...)`` in a Thread subclass starts a thread context; and a
Python 2 package (read through the index's Python 2 rewrite) carries all of it."""

import textwrap
from pathlib import Path

import pytest

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

FIXTURE = Path(__file__).parent / "fixtures" / "py2pkg"


def _reach(facts, entries):
    edges = {q: {t for c in d["calls"] for t in c["targets"]} for q, d in facts.functions.items()}
    seen, work = set(entries), list(entries)
    while work:
        for g in edges.get(work.pop(), ()):
            if g not in seen:
                seen.add(g)
                work.append(g)
    return seen


def _ctx(facts, entry):
    return next(c for c in facts.contexts if entry in c.entries)


def _facts(tmp_path, files):
    for rel, src in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(src))
    return concurrency_facts(build_index(tmp_path))


@pytest.fixture(scope="module")
def py2facts():
    return concurrency_facts(build_index(FIXTURE))


def test_a_python2_package_has_its_thread_context(py2facts):
    c = _ctx(py2facts, "wire.link.Link._loop")
    assert c.kind == "thread" and "threading.Thread.__init__(self, target=...)" in c.evidence[0]


def test_the_thread_reaches_the_handlers_of_both_tables(py2facts):
    reach = _reach(py2facts, ["wire.link.Link._loop"])
    assert {"wire.link.Link._on_open", "wire.link.Link._on_ready", "wire.link.Link._on_close",
            "wire.session.Session._on_data", "wire.session.Session._on_eof"} <= reach
    # a subclass's table copies the base's and adds to it; the key is the base's attribute
    assert "wire.secure.SecureLink._on_auth" in reach


def test_table_calls_are_dispatch_edges_not_drains(py2facts):
    calls = py2facts.functions["wire.link.Link._loop"]["calls"]
    st = {c["status"] for c in calls if c["status"].startswith(("dispatch:", "drain:"))}
    assert st == {"dispatch:wire.link.Link._handlers", "dispatch:wire.link.Link._session_handlers"}
    # no hand-off: the handlers are not stored at run time
    assert not py2facts.functions["wire.link.Link._loop"]["handoffs"]


def test_handler_state_is_shared_with_the_callers(py2facts):
    # Session.eof is written by the handler on the link's thread and read by Session.read on a caller thread
    assert any(c.kind == "cross-context" and c.state == "wire.session.Session.eof" for c in py2facts.candidates)


def test_a_table_built_in_init_and_updated(tmp_path):
    f = _facts(tmp_path, {"pk/__init__.py": "", "pk/m.py": """
        import threading

        class Server:
            def __init__(self):
                self.handlers = {"a": self.on_a}
                self.handlers.update({"b": self.on_b})
                threading.Thread(target=self.serve).start()

            def serve(self):
                while True:
                    k, m = self.next()
                    self.handlers[k](m)

            def next(self):
                return "a", 1

            def on_a(self, m):
                self.x = m

            def on_b(self, m):
                self.y = m
        """})
    reach = _reach(f, ["pk.m.Server.serve"])
    assert {"pk.m.Server.on_a", "pk.m.Server.on_b"} <= reach
    st = [c["status"] for c in f.functions["pk.m.Server.serve"]["calls"] if "handlers" in c["status"]]
    assert st == ["dispatch:pk.m.Server.handlers"]


def test_a_module_level_table_with_get(tmp_path):
    f = _facts(tmp_path, {"pk/__init__.py": "", "pk/m.py": """
        import threading

        def on_ping(m):
            pass

        def on_quit(m):
            pass

        HANDLERS = {"ping": on_ping}
        HANDLERS["quit"] = on_quit

        def loop(q):
            while True:
                k, m = q.get()
                HANDLERS.get(k)(m)

        def start(q):
            threading.Thread(target=loop, args=(q,)).start()
        """})
    assert {"pk.m.on_ping", "pk.m.on_quit"} <= _reach(f, ["pk.m.loop"])
    assert _ctx(f, "pk.m.loop").kind == "thread"


def test_a_table_filled_at_run_time_is_still_a_hand_off(tmp_path):
    """Control: a slot that also receives callables through a parameter keeps the stored-callable drain semantics."""
    f = _facts(tmp_path, {"pk/__init__.py": "", "pk/m.py": """
        import threading

        class Loop:
            def __init__(self):
                self.cbs = {"x": self.on_x}
                threading.Thread(target=self.run).start()

            def on(self, k, cb):
                self.cbs[k] = cb

            def run(self):
                while True:
                    for cb in list(self.cbs.values()):
                        cb()

            def on_x(self):
                pass
        """})
    st = [c["status"] for c in f.functions["pk.m.Loop.run"]["calls"] if "cbs" in c["status"]]
    assert st and all(s.startswith("drain:") for s in st)


def test_super_init_with_target_in_a_thread_subclass(tmp_path):
    f = _facts(tmp_path, {"pk/__init__.py": "", "pk/m.py": """
        import threading

        class Worker(threading.Thread):
            def __init__(self):
                super().__init__(target=self._work, daemon=True)

            def _work(self):
                pass
        """})
    assert _ctx(f, "pk.m.Worker._work").kind == "thread"
