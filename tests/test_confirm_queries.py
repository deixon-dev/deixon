"""The Python confirmer's questions through the query interface (``queries.PythonQueries``), with parity:
the interface answers what the engine answers.

``confirm.py`` takes its per-thread contexts from ``PythonQueries.contexts``; every Python confirm test is the parity
check on whole confirmations. Here, the interface is compared with the facts directly, function by function."""
from pathlib import Path

import pytest

from deixon_engine.confirm import _Code
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.queries import PythonQueries

FIXTURES = [Path(__file__).parent / "fixtures" / "concurrency" / d for d in ("start_join/hb", "confined", "registration")]


@pytest.fixture(scope="module", params=[f for f in FIXTURES if f.is_dir()], ids=lambda p: p.name)
def code(request):
    index = build_index(request.param)
    return _Code(index, concurrency_facts(index))


def test_contexts_and_entry_locks_equal_the_engines(code):
    q = PythonQueries(code)
    fns = sorted(code.fns)
    assert fns
    for f in fns:
        reach = code.facts.contexts_reaching(f)
        assert q.contexts(f) == set(reach), f
        for c, locks in reach.items():
            assert q.entry_locks(f, c) == frozenset(locks), (f, c)


def test_the_python_answers_name_their_limits(code):
    q = PythonQueries(code)
    f = sorted(code.fns)[0]
    assert q.interleaving_point(f, f)[0] is None and "bytecode switch analysis" in q.interleaving_point(f, f)[1]
    assert set(q.region(f)) >= {f}
    # flows and guards are answered now; across two functions a flow is not decided
    from deixon_engine.queries import Flow, Site
    g = sorted(code.fns)
    other = next((x for x in g if x != f), f)
    fl = q.flows(Site(f, "", 1), Site(other, "", 1))
    assert isinstance(fl, Flow) and (fl.answer == "unknown" or other == f)
    assert isinstance(q.guards(f, 1), list)
