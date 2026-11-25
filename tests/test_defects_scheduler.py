"""Engine defects in the scheduler and the first-look budget.

1. ``locate`` returned only the first matching line of a module.
2. On Python 3.14 a ``with`` line fires a second line event at block exit, with the lock held,
    so an interleaving point on it re-parked the thread holding the condition.
3. ``first_look``'s ``checker_seconds_spent`` did not count all the checker time it spent.
"""

import json
import shutil
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures" / "defects_scheduler"
sys.path[:0] = [str(ROOT / "shims" / "python"), str(FIX)]

import flag  # noqa: E402
from flag import Flag, Lock  # noqa: E402
from dxshim.scheduler import DeterministicScheduler, ScheduleError, locate  # noqa: E402

SRC = Path(flag.__file__).read_text().splitlines()


def _line(fragment, nth=1, after=None):
    """Line of the nth match of ``fragment`` in flag.py, counting from the ``def after(`` line."""
    first = 1 if after is None else _line(f"def {after}(")
    hits = [i for i, text in enumerate(SRC, start=1) if fragment in text and i >= first]
    return hits[nth - 1]


# ---------------------------------------------------------------- 19: locate

def test_locate_default_still_returns_the_first_match_of_the_file():
    # existing harnesses pass any object of a file and rely on the first match in the file
    assert locate(flag, "self.node = None") == (flag.__file__, _line("self.node = None"))
    assert locate(Lock._inner_release, "self._reset()") == (flag.__file__, _line("self._reset()"))


def test_locate_within_a_method_searches_only_its_source():
    path, line = locate(flag, "self.node = None", within=Lock._inner_release)
    assert path == flag.__file__ and line == _line("self.node = None", after="_inner_release")
    assert line != locate(flag, "self.node = None")[1]          # the old first-match answer
    assert locate(flag, "self.is_acquired = False", within=Lock._inner_release)[1] == \
        _line("self.is_acquired = False", after="_inner_release")
    assert locate(flag, "self._reset()", within=Lock._inner_release)[1] == \
        _line("self._reset()", after="_inner_release")
    assert locate(flag, "with self._condition:", within=Flag.wait)[1] == \
        _line("with self._condition:", after="wait")
    with pytest.raises(ScheduleError, match="no line of Lock.acquire"):
        locate(flag, "self._reset()", within=Lock.acquire)


def test_locate_occurrence_picks_the_nth_match():
    assert locate(flag, "self.node = None", occurrence=2)[1] == _line("self.node = None", 2)
    assert locate(flag, "self.node = None", occurrence=1, within=Lock._inner_release)[1] == \
        _line("self.node = None", after="_inner_release")
    n = sum("self.node = None" in t for t in SRC)
    with pytest.raises(ScheduleError, match=f"occurrence {n + 1}"):
        locate(flag, "self.node = None", occurrence=n + 1)


def test_locate_strict_refuses_an_ambiguous_fragment_and_lists_the_matches():
    with pytest.raises(ScheduleError) as exc:
        locate(flag, "self.node = None", strict=True)
    msg = str(exc.value)
    n = sum("self.node = None" in t for t in SRC)
    assert n >= 3 and f"{n} lines match" in msg
    for nth in range(1, n + 1):
        assert f":{_line('self.node = None', nth)}:" in msg
    # unambiguous, or disambiguated, is fine under strict
    assert locate(flag, "self._condition.notify_all()", strict=True)[1] == _line("notify_all")
    assert locate(flag, "self.node = None", strict=True, within=Lock._inner_release)[1] == \
        _line("self.node = None", after="_inner_release")


# ---------------------------------------------------------------- 20: with on Python 3.14

def test_a_with_line_is_one_arrival_with_a_real_condition():
    """A sets the flag while B waits on it. With a step on each ``with self._condition:``,
    A must not park again at block exit while it still holds the condition."""
    for _ in range(20):
        f = Flag()
        s = DeterministicScheduler({"A": lambda: f.set("v"), "B": f.wait}, timeout=2.0)
        out = s.run([("A", "set"), ("B", "wait")])
        assert out == {"A": None, "B": "v"}
        assert s.log == [("A", "set"), ("B", "wait")]


def test_a_with_line_inside_a_loop_still_parks_on_every_entry():
    f = Flag()

    def twice():
        for v in ("x", "y"):
            f.set(v)

    s = DeterministicScheduler({"A": twice}, timeout=2.0)
    s.run([("A", "set"), ("A", "set")])
    assert s.log == [("A", "set"), ("A", "set")] and f.value == "y"


def test_a_with_line_entered_again_without_a_loop_header_parks_again():
    """``while True`` emits no line event of its own, so the next entry follows the exit
    event directly: the exit is skipped, the entry is an arrival."""
    from flag_loop import spin
    box = []
    s = DeterministicScheduler({"A": lambda: spin(box, 3)}, timeout=2.0)
    s.run([("A", "enter")] * 3)
    assert box == [0, 1, 2] and s.log == [("A", "enter")] * 3


# ---------------------------------------------------------------- 24: first look checker time

@pytest.fixture
def shop(tmp_path) -> Path:
    dest = tmp_path / "shop"
    shutil.copytree(ROOT / "tests" / "fixtures" / "shop", dest)
    return dest


def test_first_look_checker_seconds_count_every_checker_process_it_ran(shop, monkeypatch):
    """Every checker subprocess the first look starts (TLC, falsification mutants, Alloy for the
    data model) is timed by the process runner; the report's figure must cover all of it."""
    from deixon_engine.checker import process
    from deixon_engine.survey.policy import Policy
    from deixon_engine.survey.report import first_look

    runs = []
    real = process.run

    def timed(cmd, **kw):
        r = real(cmd, **kw)
        runs.append((Path(cmd[-1]).name if cmd else "?", r.seconds))
        return r

    for name, mod in list(sys.modules.items()):
        if name.startswith("deixon_engine") and getattr(mod, "run", None) is real:
            monkeypatch.setattr(mod, "run", timed)
    import deixon_engine.checker.alloy as alloy_mod
    import deixon_engine.checker.tlc as tlc_mod
    monkeypatch.setattr(tlc_mod, "run", timed)
    monkeypatch.setattr(alloy_mod, "run", timed)

    r = first_look(shop, "shop", policy=Policy(depth_slices=1, checker_seconds=600))
    total = sum(s for _, s in runs)
    assert len(runs) >= 2 and total > 0
    budget = r["budget"]
    assert budget["checker_seconds_spent"] >= round(total, 1) - 0.1, (budget, runs)
    # and it says what it covers, so it is not read as the session's total
    assert "this first_look call" in budget["checker_seconds_covers"]
    assert set(budget["checker_seconds_by_layer"]) == {"2_data_model", "3_depth"}
    assert budget["checker_seconds_by_layer"]["2_data_model"] > 0


# ---------------------------------------------------------------- 22 (census side)

def test_census_counts_every_check_then_act_site_the_index_reports(shop):
    """Detection lives in the index; the census must count whatever it reports, whatever the
    target (a table, or in-memory state such as ``KazooClient._call``'s ``self._state``)."""
    from deixon_engine.index.python import Site, build_index
    from deixon_engine.survey.census import census
    index = build_index(shop)
    before = census(index)
    mod = sorted(index.modules)[0]
    index.sites.append(Site("check-then-act", mod, f"{mod}.Client._call", "x.py", 7,
                            "Client._state", "in-memory"))
    after = census(index)
    j = json.loads(after.to_json())
    assert j["counts"]["check_then_act"] == len(before.sites["check-then-act"]) + 1
    assert any(s["function"] == f"{mod}.Client._call" for s in after.sites["check-then-act"])
    row = next(r for r in after.risk if r["module"] == mod)
    assert row["reasons"].get("check-then-act", 0) >= 1
