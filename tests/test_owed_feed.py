"""The owed-skip feed: owed skips plus lapsed settlements surface at the next run's start.

``owed_due`` reads ``choices.jsonl`` (plus ``entry.json`` for the run boundary and ``proposals.json`` for
tracks) and returns the due items, oldest first, five per track per run, rotating. ``propose_slices`` carries
them as ``owed_due``; ``next_sweep_modules`` as ``owed_proposals``. The view reads; it writes nothing.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest

from deixon_engine.errors import StateTreeRefused
from deixon_engine.index.python import build_index
from deixon_engine.survey.refutations import (
    annotate,
    code_hash,
    owed_due,
    run_started_at,
    saved_lapsed,
)
from deixon_engine.survey.slices import choose_slices

WHY = "below the screen, not examined in this look"
FALSIFIED_WHY = "no second writer in pkg/worker.py"

T0 = "2026-11-01T10:00:00+0000"   # run N's choice
T1 = "2026-11-02T10:00:00+0000"   # run N+1's choice
T2 = "2026-11-03T10:00:00+0000"
T3 = "2026-11-04T10:00:00+0000"


def _epoch(stamp: str) -> float:
    return dt.datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%S%z").timestamp()


def _prop(pid, tr, score=3.0, track="scored", code_hash=None):
    prop = {"id": pid, "rank": tr, "track": track, "track_rank": tr, "score": score, "why": "w",
            "properties": ["lost update"], "meta_patterns": [], "state": [f"m.A.{pid[-2:]}"],
            "functions": ["pkg.worker.add"], "writers": {}, "modules": ["m"], "needs_composition": False,
            "contexts": [], "sharing_questions": [], "gil": "reachable", "hints": [], "structure": {},
            "signals": []}
    if code_hash is not None:
        prop["code_hash"] = code_hash
    return prop


def _write(root: Path, ids, *, screen=2, pattern=(), hashes=None):
    """Crafted proposals: ``ids`` scored, ``pattern`` pattern-track, all eligible unless scored low."""
    d = root / ".deixon" / "slices"
    d.mkdir(parents=True, exist_ok=True)
    hashes = hashes or {}
    props = [_prop(pid, i, code_hash=hashes.get(pid)) for i, pid in enumerate(ids, 1)]
    pats = [_prop(pid, i, 3.0, "pattern", code_hash=hashes.get(pid))
            for i, pid in enumerate(pattern, 1)]
    (d / "proposals.json").write_text(json.dumps({"proposals": props, "pattern_proposals": pats, "budget": {
        "depth_slices": 3, "screen_slices": screen, "depth_threshold": 1.5, "from": "test"}}))
    return root


def _screen(*ids, verdict="survivor", reason="read it"):
    return [{"id": i, "verdict": verdict, "reason": reason} for i in ids]


def _records(root: Path) -> list[dict]:
    p = root / ".deixon/slices/choices.jsonl"
    return [json.loads(ln) for ln in p.read_text().splitlines() if ln.strip()]


def _retime(root: Path, idx: int, stamp: str) -> None:
    """Pin a record's clock (fixture construction: the run boundary reads record times)."""
    p = root / ".deixon/slices/choices.jsonl"
    recs = _records(root)
    recs[idx]["time"] = stamp
    p.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in recs))


def _set_entry(root: Path, at: float) -> None:
    p = root / ".deixon" / "entry.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"goal": "g", "entry": "E1", "skill": "s", "at": at}) + "\n")


def _tiny_tree(root: Path) -> Path:
    (root / "pkg").mkdir(parents=True, exist_ok=True)
    (root / "pkg" / "__init__.py").write_text("X = 1\n")
    (root / "pkg" / "worker.py").write_text(
        "import threading\n"
        "total = 0\n"
        "lock = threading.Lock()\n"
        "def add(n):\n"
        "    global total\n"
        "    total += n\n"
        "def add_locked(n):\n"
        "    global total\n"
        "    with lock:\n"
        "        total += n\n")
    return root


# ------------------------------------------------------------------ the owed half


def test_owed_skip_surfaces_next_run_and_not_same_run(tmp_path):
    ids = [f"sl-{c * 10}" for c in "abcdef"]
    root = _write(tmp_path, ids)
    choose_slices(root, [ids[0]], [{"id": ids[1], "reason": "r"}], screened=_screen(*ids[:2]),
                  below_screen_reason=WHY)
    _retime(root, 0, T0)
    assert [d["id"] for d in owed_due(root)] == ids[2:]          # no entry: every owed skip is due
    _set_entry(root, _epoch(T0) + 3600)                          # run N+1 begins after run N's choice
    due = owed_due(root)
    assert [d["id"] for d in due] == ids[2:]
    first = due[0]
    assert first["track"] == "scored" and first["why"] == ["owed-skip"]
    assert first["since"] == _epoch(T0) and first["at"] == T0
    assert first["reasons"] == {"owed-skip": WHY}
    _set_entry(root, _epoch(T0) - 3600)                          # the choice is this run's own: not due
    assert owed_due(root) == []


def test_chosen_or_screened_since_clears_the_debt(tmp_path):
    ids = [f"sl-{c * 10}" for c in "abcdef"]
    root = _write(tmp_path, ids)
    choose_slices(root, [ids[0]], [{"id": ids[1], "reason": "r"}], screened=_screen(*ids[:2]),
                  below_screen_reason=WHY)
    _retime(root, 0, T0)
    choose_slices(root, [ids[0], ids[2]],
                  [{"id": ids[1], "reason": "r"}],
                  screened=_screen(*ids[:3]) + [{"id": ids[3], "verdict": "falsified",
                                                 "reason": FALSIFIED_WHY}],
                  below_screen_reason=WHY)
    _retime(root, 1, T1)
    _set_entry(root, _epoch(T1) + 3600)
    due = owed_due(root)
    assert [d["id"] for d in due] == [ids[4], ids[5]]   # ids[2] chosen, ids[3] screened, rest re-owed
    assert all(d["since"] == _epoch(T0) for d in due)   # re-owed debt still ages from its first owing


def test_below_budget_and_explicit_skips_are_not_debt(tmp_path):
    ids = [f"sl-{c * 10}" for c in "abcdef"]
    root = _write(tmp_path, ids)
    choose_slices(root, [ids[0]], [{"id": ids[1], "reason": "r"}], screened=_screen(*ids[:2]),
                  below_screen_reason=WHY)
    _retime(root, 0, T0)
    p = root / ".deixon/slices/choices.jsonl"          # a judged-below survivor: examined, not unexamined
    rec = {"time": T1, "chosen": [], "screen": [],
           "skipped": [{"id": "sl-judged000", "rank": 9, "reason": "judged lower", "below_budget": True}]}
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, sort_keys=True) + "\n")
    _set_entry(root, _epoch(T1) + 3600)
    assert [d["id"] for d in owed_due(root)] == ids[2:]


def test_floor_caps_each_track_and_runs_rotate(tmp_path):
    scored = [f"sl-owed-{i:02d}" for i in range(12)]
    pattern = [f"sl-pat-{i:02d}" for i in range(6)]
    root = _write(tmp_path, ["sl-top-0", "sl-top-1", *scored], pattern=["sl-ptop-0", "sl-ptop-1", *pattern])
    screened = _screen("sl-top-0", "sl-top-1", "sl-ptop-0", "sl-ptop-1")
    skipped = [{"id": i, "reason": "r"} for i in ("sl-top-1", "sl-ptop-0", "sl-ptop-1")]
    choose_slices(root, ["sl-top-0"], skipped, screened=screened, below_screen_reason=WHY)
    _retime(root, 0, T0)
    _set_entry(root, _epoch(T0) + 3600)
    due = owed_due(root)
    assert [d["id"] for d in due if d["track"] == "scored"] == scored[:5]
    assert [d["id"] for d in due if d["track"] == "pattern"] == pattern[:5]
    for stamp, want in ((T1, scored[5:10]), (T2, scored[10:]), (T3, scored[:5])):
        choose_slices(root, ["sl-top-0"], skipped, screened=screened, below_screen_reason=WHY)
        _retime(root, len(_records(root)) - 1, stamp)
        _set_entry(root, _epoch(stamp) + 3600)
        got = [d["id"] for d in owed_due(root) if d["track"] == "scored"]
        assert got == want


def test_unknown_track_and_live_track_precedence(tmp_path):
    ids = [f"sl-{c * 10}" for c in "abcdef"]
    root = _write(tmp_path, ids)
    choose_slices(root, [ids[0]], [{"id": ids[1], "reason": "r"}], screened=_screen(*ids[:2]),
                  below_screen_reason=WHY)
    _retime(root, 0, T0)
    (root / ".deixon/slices/proposals.json").unlink()
    assert {d["track"] for d in owed_due(root)} == {"unknown"}
    live = [{"id": ids[2], "track": "pattern"}]
    assert {d["id"]: d["track"] for d in owed_due(root, live)}[ids[2]] == "pattern"


# ------------------------------------------------------------------ the lapse half


def test_lapsed_settlement_is_due_and_settled_is_not(tmp_path):
    from types import SimpleNamespace

    root = _tiny_tree(tmp_path / "project")
    index = build_index(str(root))
    shape = SimpleNamespace(functions=["pkg.worker.add"], writers={}, container_callers={})
    current = code_hash(index, shape)
    wrong = "0" * 16
    assert wrong != current
    ids = ["sl-lapsed000", "sl-settled00", "sl-unbound000", "sl-choice000", "sl-owed-000", "sl-owed-001"]
    root = _write(root, ids, hashes={"sl-lapsed000": wrong, "sl-settled00": current})
    choose_slices(root, ["sl-choice000"], [{"id": "sl-owed-000", "reason": "r"}],
                  screened=[{"id": "sl-lapsed000", "verdict": "falsified", "reason": FALSIFIED_WHY},
                            {"id": "sl-settled00", "verdict": "falsified", "reason": FALSIFIED_WHY},
                            {"id": "sl-unbound000", "verdict": "falsified", "reason": FALSIFIED_WHY},
                            *_screen("sl-choice000")],
                  below_screen_reason=WHY)
    _retime(root, 0, T0)
    proposals = [SimpleNamespace(id=pid, functions=["pkg.worker.add"], writers={},
                                 container_callers={}) for pid in ids[:3]]
    annotate(str(root), index, proposals)
    assert proposals[0].settled.get("lapsed") is True
    assert proposals[1].settled.get("lapsed", False) is False
    assert "lapsed" not in proposals[2].settled
    live = [{"id": p.id, "track": "scored", "settled": p.settled} for p in proposals]
    due = owed_due(root, live, run_start=_epoch(T0) + 3600)
    by_id = {d["id"]: d for d in due}
    assert by_id["sl-lapsed000"]["why"] == ["lapsed-settlement"]
    assert by_id["sl-lapsed000"]["reasons"] == {"lapsed-settlement": FALSIFIED_WHY}
    assert "sl-settled00" not in by_id and "sl-unbound000" not in by_id


def test_falsified_then_owed_carries_both_whys(tmp_path):
    ids = [f"sl-{c * 10}" for c in "abcdef"]
    root = _write(tmp_path, ids)
    choose_slices(root, [ids[0]], [{"id": ids[1], "reason": "r"}],
                  screened=_screen(*ids[:2]) + [{"id": ids[4], "verdict": "falsified",
                                                 "reason": FALSIFIED_WHY}],
                  below_screen_reason=WHY)
    _retime(root, 0, T0)
    choose_slices(root, [ids[0]], [{"id": ids[1], "reason": "r"}], screened=_screen(*ids[:2]),
                  below_screen_reason=WHY)
    _retime(root, 1, T1)
    _set_entry(root, _epoch(T1) + 3600)
    live = [{"id": ids[4], "track": "scored", "settled": {"lapsed": True, "reason": FALSIFIED_WHY}}]
    (both,) = [d for d in owed_due(root, live) if d["id"] == ids[4]]
    assert both["why"] == ["lapsed-settlement", "owed-skip"]
    assert both["reasons"] == {"lapsed-settlement": FALSIFIED_WHY, "owed-skip": WHY}


def test_saved_lapsed_recomputes_from_the_save(tmp_path):
    from types import SimpleNamespace

    root = _tiny_tree(tmp_path / "project")
    index = build_index(str(root))
    shape = SimpleNamespace(functions=["pkg.worker.add"], writers={}, container_callers={})
    current = code_hash(index, shape)
    ids = ["sl-lapsed000", "sl-settled00", "sl-choice000", "sl-x-000", "sl-x-001", "sl-x-002"]
    root = _write(root, ids, hashes={"sl-lapsed000": "0" * 16, "sl-settled00": current})
    assert "0" * 16 != current
    choose_slices(root, ["sl-choice000"], [{"id": "sl-x-000", "reason": "r"}],
                  screened=[{"id": "sl-lapsed000", "verdict": "falsified", "reason": FALSIFIED_WHY},
                            {"id": "sl-settled00", "verdict": "falsified", "reason": FALSIFIED_WHY},
                            *_screen("sl-choice000")],
                  below_screen_reason=WHY)
    got = saved_lapsed(str(root), index)
    assert got == [{"id": "sl-lapsed000",
                    "settled": {"lapsed": True, "reason": FALSIFIED_WHY}}]


# ------------------------------------------------------------------ the boundary and the read-only contract


def test_run_started_at_reads_the_entry_or_refuses_its_clock(tmp_path):
    assert run_started_at(tmp_path / "no-entry") is None
    root = tmp_path / "project"
    _set_entry(root, 1700000000.0)
    assert run_started_at(root) == 1700000000.0
    (root / ".deixon" / "entry.json").write_text(
        json.dumps({"goal": "g", "entry": "E1", "skill": "s", "at": "yesterday"}) + "\n")
    with pytest.raises(StateTreeRefused):
        run_started_at(root)


def test_the_feed_writes_nothing(tmp_path):
    ids = [f"sl-{c * 10}" for c in "abcdef"]
    root = _tiny_tree(_write(tmp_path, ids))
    choose_slices(root, [ids[0]], [{"id": ids[1], "reason": "r"}], screened=_screen(*ids[:2]),
                  below_screen_reason=WHY)
    _retime(root, 0, T0)
    _set_entry(root, _epoch(T0) + 3600)
    before = {str(p): p.read_bytes() for p in ((root / ".deixon/slices/choices.jsonl"),
                                                (root / ".deixon/slices/proposals.json"),
                                                (root / ".deixon/entry.json"))}
    index = build_index(str(root))
    owed_due(root, saved_lapsed(root, index))
    assert {str(p): p.read_bytes() for p in (Path(k) for k in before)} == before


# ------------------------------------------------------------------ the tools


def _tool_fn(name):
    from deixon_engine.mcp.server import build_server

    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def test_propose_slices_surfaces_owed_due(tmp_path):
    from deixon_engine.refine.begin import note_stateless

    root = _tiny_tree(tmp_path / "project")
    note_stateless(str(root), "the owed-feed tool test drives two proposes")
    first = _tool_fn("propose_slices")(root=str(root))
    assert "refused" not in first
    (live,) = [p for p in first["scored_proposals"]]
    assert live["track"] == "scored"
    ids = [live["id"], "sl-choice000", "sl-owed-000", "sl-owed-001", "sl-owed-002", "sl-owed-003"]
    _write(root, ids, hashes={live["id"]: "0" * 16})
    assert "0" * 16 != live["code_hash"]
    choose_slices(root, ["sl-choice000"], [{"id": "sl-owed-000", "reason": "r"}],
                  screened=[{"id": live["id"], "verdict": "falsified", "reason": FALSIFIED_WHY},
                            *_screen("sl-choice000")],
                  below_screen_reason=WHY)
    _retime(root, 0, T0)
    _set_entry(root, _epoch(T0) + 3600)
    second = _tool_fn("propose_slices")(root=str(root))
    assert "refused" not in second
    by_id = {d["id"]: d for d in second["owed_due"]}
    assert by_id[live["id"]]["why"] == ["lapsed-settlement"]
    assert by_id[live["id"]]["track"] == "scored"
    assert by_id["sl-owed-001"]["why"] == ["owed-skip"]
    assert "sl-owed-000" not in by_id and "sl-choice000" not in by_id


def test_next_sweep_modules_lists_owed_proposals(tmp_path):
    from deixon_engine.refine.begin import note_stateless

    root = _tiny_tree(tmp_path / "project")
    note_stateless(str(root), "the owed-feed tool test drives one sweep")
    ids = ["sl-lapsed000", "sl-choice000", "sl-owed-000", "sl-owed-001", "sl-owed-002", "sl-owed-003"]
    _write(root, ids, hashes={"sl-lapsed000": "0" * 16})
    choose_slices(root, ["sl-choice000"], [{"id": "sl-owed-000", "reason": "r"}],
                  screened=[{"id": "sl-lapsed000", "verdict": "falsified", "reason": FALSIFIED_WHY},
                            *_screen("sl-choice000")],
                  below_screen_reason=WHY)
    _retime(root, 0, T0)
    _set_entry(root, _epoch(T0) + 3600)
    out = _tool_fn("next_sweep_modules")(root=str(root))
    assert "refused" not in out and isinstance(out["due"], list)
    by_id = {d["id"]: d for d in out["owed_proposals"]}
    assert by_id["sl-lapsed000"]["why"] == ["lapsed-settlement"]
    assert by_id["sl-owed-001"]["why"] == ["owed-skip"]
    assert "sl-owed-000" not in by_id and "sl-choice000" not in by_id
