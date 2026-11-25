"""A write before its handler is registered (rule R), and an object filled through a local
before it is published (rule P), are not paired with the thread that runs the handler or reads the object;
look-alikes that are not ordered still are."""
from pathlib import Path

import pytest

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

FIX = Path(__file__).parent / "fixtures" / "concurrency" / "registration"


@pytest.fixture(scope="module")
def thread_paired():
    """state -> the functions with an access in a pair that has a thread context on one side."""
    out = {}
    for c in concurrency_facts(build_index(str(FIX))).candidates:
        for a, b in c.pairs:
            if "thread:" in a.context + b.context:
                out.setdefault(c.state, set()).update(x.function.rsplit(".", 1)[-1] for x in (a, b))
    return out


def test_write_before_registration_is_not_paired_with_the_handler(thread_paired):
    assert "f1.handlers.Late.x" not in thread_paired


@pytest.mark.parametrize("cls", ["AfterReg", "TwoPlaces", "InCallee", "InLoop", "SelfDrain"])
def test_unordered_registrations_still_pair(thread_paired, cls):
    assert {"connect", "_h"} <= thread_paired.get(f"f1.handlers.{cls}.x", set())


def test_fill_before_publication_is_not_paired_with_the_reader(thread_paired):
    assert "f1.parsers._GoodParser.table" not in thread_paired


@pytest.mark.parametrize("cls", ["_AfterParser", "_PassedParser", "_LeakParser", "_TwiceParser"])
def test_objects_reachable_during_the_fill_still_pair(thread_paired, cls):
    assert {"fill", "get"} <= thread_paired.get(f"f1.parsers.{cls}.table", set())


def test_a_private_owner_reads_as_unknown_within_one_context():
    # pairs within one context are unaffected: a fresh/conf owner there kinds a pair as "?" did
    import deixon_engine.index.concurrency as C
    an = C._Analysis(build_index(str(FIX)))
    an.run(None)
    checked = 0
    for xs in an.raw.values():
        for x in xs:
            if not any(o.startswith(C._PRIVATE_OWNERS) for o in x[5]):
                continue
            for y in xs:
                if y[0].id != x[0].id or y is x:
                    continue
                as_unknown = x[:5] + (frozenset("?" if o.startswith(C._PRIVATE_OWNERS) else o for o in x[5]),) + x[6:]
                assert an._pair_kind(x, y) == an._pair_kind(as_unknown, y)
                checked += 1
    assert checked
