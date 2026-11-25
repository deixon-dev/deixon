"""A callable stored into an instance attribute that shadows a method of the same name.

A redis transport does ``cycle._on_connection_disconnect = _on_disconnect`` (a nested function) over the method
``MultiChannelPoller._on_connection_disconnect``. A call ``x._on_connection_disconnect(conn)`` on a poller may run
either one, but the call graph knew only the method, so no context reached the nested function. Now
(``concurrency.py`` header, "Call graph") such a call has both targets, never only the stored one; stores of values
that are not resolved callables, and stores into attributes that are not methods, change nothing. Fixtures are written
to ``tmp_path`` and read statically, never run."""

import textwrap
from dataclasses import asdict

import pytest

from deixon_engine.index import concurrency as conc
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

POLLER = """\
    import threading


    class Poller:
        def __init__(self):
            self.fds = {}

        def _on_disconnect(self, conn):
            self.fds.pop(conn, None)

        def on_lost(self):
            pass


    class Transport:
        def __init__(self):
            self.cycle = Poller()
            self.state = {}

        def register(self):
            cycle = self.cycle

            def _on_disconnect(conn):
                self.state.clear()
    {store}

        def _forget(self, conn):
            self.state.pop(conn, None)

        def lost(self, conn):
            self.cycle.{call}


    def start():
        t = Transport()
        threading.Thread(target=t.lost, args=(1,)).start()
"""

MOD = "pkg.mod"
NESTED = f"{MOD}.Transport.register._on_disconnect"
METHOD = f"{MOD}.Poller._on_disconnect"


def _facts(root, store, call="_on_disconnect(conn)"):
    src = textwrap.dedent(POLLER).replace("{store}", textwrap.indent(store, " " * 8)).replace("{call}", call)
    (root / "pkg").mkdir(parents=True, exist_ok=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "mod.py").write_text(src)
    return concurrency_facts(build_index(str(root)))


def _targets(facts, q, attr):
    fn = facts._engine.e.fns[q]
    return [set(t) for t, _, _, _, text, _ in fn.calls if text.endswith("." + attr)]


def _thread_reaches(facts, q):
    return sorted(c for c in facts.contexts_reaching(q) if c.startswith("thread:"))


@pytest.mark.parametrize("store, stored", [
    ("cycle._on_disconnect = _on_disconnect", NESTED),            # a nested def (the transport's shape)
    ("cycle._on_disconnect = self._forget", f"{MOD}.Transport._forget"),   # a bound method
], ids=["nested-def", "bound-method"])
def test_a_callable_stored_over_a_method_is_a_second_call_target(tmp_path, store, stored):
    facts = _facts(tmp_path, store)
    # both targets, never only the stored one
    assert _targets(facts, f"{MOD}.Transport.lost", "_on_disconnect") == [{METHOD, stored}]
    # so the thread that runs ``lost`` reaches the stored callable as well as the method
    assert _thread_reaches(facts, METHOD)
    assert _thread_reaches(facts, stored) == _thread_reaches(facts, METHOD)


def _without_r56(monkeypatch):
    monkeypatch.setattr(conc._Engine, "_shadow_store", lambda self, target, value, fn: False)


@pytest.mark.parametrize("store, call", [
    ("cycle._on_disconnect = None", "_on_disconnect(conn)"),                # not a callable
    ("cycle._on_disconnect = lambda c: None", "_on_disconnect(conn)"),      # a lambda: not resolved as a callable
    ("cycle.on_closed = _on_disconnect", "on_closed(conn)"),                # an attribute that is no method
    ("cycle.fds = _on_disconnect", "fds(conn)"),                            # a plain data attribute
], ids=["not-callable", "lambda", "not-a-method", "data-attribute"])
def test_controls_change_nothing(tmp_path, monkeypatch, store, call):
    """The rule's guards: with and without the rule, every fact is equal. (A callable stored into an attribute that is no
    method was already a call target before the rule, through the attribute's stored values; the rule leaves that as it is.)"""
    with_r56 = _facts(tmp_path / "a", store, call)
    assert not with_r56._engine.e.shadow_stores
    _without_r56(monkeypatch)
    without = _facts(tmp_path / "b", store, call)
    for k in ("contexts", "candidates", "questions", "functions", "calls"):
        a, b = getattr(with_r56, k), getattr(without, k)
        if k in ("contexts", "candidates", "questions"):
            a, b = [asdict(x) for x in a], [asdict(x) for x in b]
        assert str(a).replace(str(tmp_path / "a"), "R") == str(b).replace(str(tmp_path / "b"), "R"), k


def test_the_not_callable_control_keeps_the_method_as_the_only_target(tmp_path):
    facts = _facts(tmp_path, "cycle._on_disconnect = None")
    assert _targets(facts, f"{MOD}.Transport.lost", "_on_disconnect") == [{METHOD}]
    assert not _thread_reaches(facts, NESTED)
