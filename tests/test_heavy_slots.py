"""The Python heavy calls share the machine-wide heavy slots.

Eight concurrent breadth roots in one server process stacked RSS past the
per-process ceiling and the watchdog's ``os._exit`` killed the server for
everyone (``MCP stdio connection is closed``). The extractor paths already
serialize through ``rawcache.heavy_slot``; the in-process Python hogs
(``build_index``, ``concurrency_facts``) did not. They take a slot each now.
No nesting: neither calls slot-taking code (verified against ``cached_raw`` /
``cached_inputs``), and slots self-deadlock when nested.
"""

from __future__ import annotations

import inspect
import threading

import deixon_engine.index.rawcache as rawcache


def _tiny_tree(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "a.py").write_text("import b\nX = b.Y\n")
    (tmp_path / "b.py").write_text("Y = 1\n")
    return tmp_path


def test_heavy_decorator_serializes_two_threads(tmp_path, monkeypatch):
    import tempfile
    import time
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setenv("DX_HEAVY_SLOTS", "1")
    inside, peak = 0, 0
    lock = threading.Lock()

    @rawcache.heavy
    def hold():
        nonlocal inside, peak
        with lock:
            inside += 1
            peak = max(peak, inside)
        time.sleep(0.2)
        with lock:
            inside -= 1

    ts = [threading.Thread(target=hold) for _ in range(2)]
    [t.start() for t in ts]
    [t.join(timeout=10) for t in ts]
    assert peak == 1 and not [t for t in ts if t.is_alive()]


def test_heavy_decorator_keeps_name_and_signature():
    @rawcache.heavy
    def fn(a: int, b: str = "x"):
        """Doc."""
        return (a, b)

    assert fn.__name__ == "fn" and fn.__doc__ == "Doc."
    assert list(inspect.signature(fn).parameters) == ["a", "b"]
    assert fn(1) == (1, "x")


def test_build_index_takes_a_slot(tmp_path, monkeypatch):
    from contextlib import contextmanager
    entered = []

    @contextmanager
    def record():
        entered.append(True)
        yield

    monkeypatch.setattr(rawcache, "heavy_slot", record)
    from deixon_engine.index.python import build_index
    build_index(_tiny_tree(tmp_path))
    assert entered == [True]


def test_concurrency_facts_takes_a_slot(tmp_path, monkeypatch):
    from contextlib import contextmanager
    entered = []

    @contextmanager
    def record():
        entered.append(True)
        yield

    monkeypatch.setattr(rawcache, "heavy_slot", record)
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.index.python import build_index
    concurrency_facts(build_index(_tiny_tree(tmp_path)))
    assert len(entered) == 2  # the index's hold plus the facts' own


def test_concurrent_heavy_calls_complete(tmp_path, monkeypatch):
    import tempfile
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))
    monkeypatch.setenv("DX_HEAVY_SLOTS", "1")
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.index.python import build_index
    root = _tiny_tree(tmp_path / "proj")
    errors, done = [], []

    def work():
        try:
            facts = concurrency_facts(build_index(root))
            done.append(len(facts.functions))
        except Exception as exc:  # noqa: BLE001 - collected, asserted below
            errors.append(exc)

    ts = [threading.Thread(target=work) for _ in range(4)]
    [t.start() for t in ts]
    [t.join(timeout=60) for t in ts]
    assert not errors and not [t for t in ts if t.is_alive()]
    assert done == [done[0]] * 4
