"""A queue operation never conflicts with a plain load of the attribute holding the queue."""
from pathlib import Path

from deixon_engine.index.concurrency import _quiet, concurrency_facts
from deixon_engine.index.python import build_index

FIX = Path(__file__).parent / "fixtures" / "concurrency" / "queue_load"


def _cands():
    return {c.state: c for c in concurrency_facts(build_index(str(FIX))).candidates}


def test_a_handed_on_queue_is_no_race():
    # a queue logger: ``Handler(ql.bg_queue)`` loads the binding; the worker's ``get`` changes the insides
    assert "qload.logs.Listener.bg_queue" not in _cands()


def test_a_rebind_still_conflicts():
    c = _cands()["qload.logs.Restarting.jobs"]
    sides = {(a.rw, a.function.rsplit(".", 1)[-1], a.via) for p in c.pairs for a in p}
    assert ("write", "stop", "attribute") in sides            # ``self.jobs = queue.Queue()`` in stop()
    assert ("write", "_run", "get") not in sides               # the get no longer pairs with a load


class _A:
    def __init__(self, rw, via, sync):
        self.rw, self.via, self.sync = rw, via, sync


def test_quiet_keeps_writes_and_item_reads():
    get, load = _A("write", "get", True), _A("read", "attribute", False)
    assert _quiet(get, load) and _quiet(load, get)
    assert _quiet(get, _A("read", "attribute", True))
    assert not _quiet(get, _A("write", "attribute", False))   # a rebind
    assert not _quiet(get, _A("read", "item", False))          # an item read
    assert not _quiet(load, _A("write", "attribute", False))
