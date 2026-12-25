"""The owed-skip feed: owed skips plus lapsed settlements surface at the next run's start.

``owed_due`` reads ``choices.jsonl`` (plus ``entry.json`` for the run boundary and ``proposals.json`` for
tracks) and returns the due items, oldest first, five per track per run, the page turning per run. ``propose_slices`` carries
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


# ------------------------------------------------------------------ the sweep reads the language's own index (F1)

_JAVA = ("package p;\npublic class Counter {\n    private int total;\n"
         "    public void add(int n) { total += n; }\n"
         "    public synchronized void addLocked(int n) { total += n; }\n}\n")
_GO = "package main\n\nvar count int\n\nfunc Bump() {\n\tcount++\n}\n\nfunc main() {\n\tBump()\n}\n"
_NODE = ("let total = 0;\nasync function add(n) {\n  const v = total;\n  await Promise.resolve();\n"
         "  total = v + n;\n}\nmodule.exports = { add };\n")
_LEAN = "def incr (r : IO.Ref Nat) : IO Unit := do\n  let v ← r.get\n  r.set (v + 1)\n"


def _lang_tree(root: Path, lang: str) -> tuple[Path, str, Path, str, str]:
    """A one-function tree per language: (root, the function's symbol, its file, old text, changed text)."""
    root.mkdir(parents=True, exist_ok=True)
    if lang == "python":
        _tiny_tree(root)
        f = root / "pkg" / "worker.py"
        return root, "pkg.worker.add", f, "    total += n\n", "    total += n + 0\n"
    if lang == "java":
        f = root / "src" / "main" / "java" / "p" / "Counter.java"
        f.parent.mkdir(parents=True)
        f.write_text(_JAVA)
        return root, "p.Counter.add", f, "{ total += n; }\n    public synchronized", \
            "{ total += n + 0; }\n    public synchronized"
    if lang == "go":
        (root / "go.mod").write_text("module example.com/owed\n\ngo 1.22\n")
        f = root / "main.go"
        f.write_text(_GO)
        return root, "Bump", f, "\tcount++\n", "\tcount += 2\n"
    if lang == "node":
        (root / "package.json").write_text('{"name": "owed", "version": "1.0.0"}\n')
        f = root / "counter.js"
        f.write_text(_NODE)
        return root, "counter.add", f, "total = v + n;", "total = v + n + 0;"
    (root / "lakefile.lean").write_text("import Lake\nopen Lake DSL\n\npackage owed where\n\n"
                                        "@[default_target]\nlean_lib M where\n")
    (root / "lean-toolchain").write_text("leanprover/lean4:v4.36.0\n")
    f = root / "M.lean"
    f.write_text(_LEAN)
    return root, "incr", f, "r.set (v + 1)", "r.set (v + 2)"


_NEEDS = {"go": "go", "node": "node", "lean": "lean", "java": "java"}


@pytest.mark.parametrize("lang", ["python", "java", "go", "node", "lean"])
def test_sweep_lapses_read_the_index_propose_hashes_on(tmp_path, monkeypatch, lang):
    """A settlement on unchanged code is not lapsed at the sweep, on every language; changed code is.

    ``propose_slices`` records ``code_hash`` on the language's own index. On Java, Go, Node and Lean the Python
    index does not hold the function, so a sweep that hashed on it would read every settlement as lapsed."""
    import shutil
    from types import SimpleNamespace

    from deixon_engine.mcp.server import _inputs_for, _proposal_index
    from deixon_engine.refine.begin import note_stateless

    if lang in _NEEDS and shutil.which(_NEEDS[lang]) is None:
        pytest.skip(f"needs {_NEEDS[lang]}")
    monkeypatch.setenv("DX_NODE_CACHE", "0")
    root, fn, src, old, new = _lang_tree(tmp_path / lang, lang)
    note_stateless(str(root), "the owed-feed language test drives sweeps")
    assert _inputs_for(str(root))[1] == lang
    shape = SimpleNamespace(functions=[fn], writers={}, container_callers={})
    _, index = _proposal_index(str(root))
    assert fn in index.symbols
    recorded = code_hash(index, shape)
    if lang != "python":       # the precondition that makes this test bite: the Python index disagrees
        assert code_hash(build_index(str(root)), shape) != recorded
    ids = ["sl-fals0000", "sl-choice000", "sl-x1", "sl-x2"]
    _write(root, ids, hashes={"sl-fals0000": recorded})
    body = json.loads((root / ".deixon/slices/proposals.json").read_text())
    for p in body["proposals"]:
        p["functions"] = [fn]
    (root / ".deixon/slices/proposals.json").write_text(json.dumps(body))
    choose_slices(root, ["sl-choice000"], [{"id": "sl-x1", "reason": "r"}, {"id": "sl-x2", "reason": "r"}],
                  screened=[{"id": "sl-fals0000", "verdict": "falsified", "reason": FALSIFIED_WHY},
                            *_screen("sl-choice000")])
    assert _records(root)[-1]["code_hashes"]["sl-fals0000"] == recorded
    sweep = _tool_fn("next_sweep_modules")
    out = sweep(root=str(root))
    assert "refused" not in out, out
    assert [d["id"] for d in out["owed_proposals"]] == []          # unchanged code: settled, not lapsed
    src.write_text(src.read_text().replace(old, new, 1))
    out = sweep(root=str(root))
    assert "refused" not in out, out
    assert [(d["id"], d["why"]) for d in out["owed_proposals"]] == [("sl-fals0000", ["lapsed-settlement"])]


@pytest.mark.parametrize("lang", ["python", "java", "go", "node", "lean"])
def test_propose_hashes_on_the_index_the_sweep_reads(tmp_path, monkeypatch, lang):
    """``propose_slices`` computes its index inline and ``next_sweep_modules`` reads ``_proposal_index``: every
    ``code_hash`` the tool writes to ``proposals.json`` is the hash on the sweep's index, on every language.

    The sweep test above builds ``proposals.json`` itself, so it pins only the sweep's half; this pins propose's.
    On Java, Go, Node and Lean the Python index hashes the same functions differently, so a propose that hashed
    on it would leave every later settlement reading as lapsed."""
    import shutil
    from types import SimpleNamespace

    from deixon_engine.mcp.server import _proposal_index
    from deixon_engine.refine.begin import note_stateless

    if lang in _NEEDS and shutil.which(_NEEDS[lang]) is None:
        pytest.skip(f"needs {_NEEDS[lang]}")
    monkeypatch.setenv("DX_NODE_CACHE", "0")
    root, fn, _src, _old, _new = _lang_tree(tmp_path / lang, lang)
    note_stateless(str(root), "the owed-feed language test drives one propose")
    out = _tool_fn("propose_slices")(root=str(root))
    assert "refused" not in out, out
    written = json.loads((root / ".deixon/slices/proposals.json").read_text())["scored_proposals"]
    assert any(fn in p["functions"] for p in written), written
    _, sweep_index = _proposal_index(str(root))
    for p in written:
        shape = SimpleNamespace(functions=p["functions"], writers=p.get("writers") or {},
                                container_callers=p.get("container_callers") or {})
        assert p["code_hash"] == code_hash(sweep_index, shape), p["id"]
        if lang != "python":   # the precondition that makes this test bite: the Python index disagrees
            assert code_hash(build_index(str(root)), shape) != p["code_hash"], p["id"]


# ------------------------------------------------------------------ the page turns per run (F2), and F3-F5


def _run(root: Path, at: float) -> None:
    """Begin a run at ``at`` (fixture construction: ``choose_slices`` stamps its record with it)."""
    _set_entry(root, at)


def test_choose_stamps_its_record_with_the_run(tmp_path):
    ids = [f"sl-{c * 10}" for c in "abcdef"]
    root = _write(tmp_path / "plain", ids)
    choose_slices(root, [ids[0]], [{"id": ids[1], "reason": "r"}], screened=_screen(*ids[:2]),
                  below_screen_reason=WHY)
    assert "run_at" not in _records(root)[-1]                 # outside a run: unstamped
    _run(root, 1700000000.0)
    choose_slices(root, [ids[0]], [{"id": ids[1], "reason": "r"}], screened=_screen(*ids[:2]),
                  below_screen_reason=WHY)
    assert _records(root)[-1]["run_at"] == 1700000000.0
    (root / ".deixon" / "entry.json").write_text(
        json.dumps({"goal": "g", "entry": "E1", "skill": "s", "at": "yesterday"}) + "\n")
    choose_slices(root, [ids[0]], [{"id": ids[1], "reason": "r"}], screened=_screen(*ids[:2]),
                  below_screen_reason=WHY)                    # an unreadable entry does not block the choice
    assert "run_at" not in _records(root)[-1]


def test_the_page_turns_once_per_run_however_many_choices_it_records(tmp_path):
    scored = [f"sl-owed-{i:02d}" for i in range(12)]          # 3 pages of 5
    root = _write(tmp_path, ["sl-top-0", "sl-top-1", *scored])
    screened = _screen("sl-top-0", "sl-top-1")
    skipped = [{"id": "sl-top-1", "reason": "r"}]

    def choose(stamp):
        choose_slices(root, ["sl-top-0"], skipped, screened=screened, below_screen_reason=WHY)
        _retime(root, len(_records(root)) - 1, stamp)

    def page():
        return [d["id"] for d in owed_due(root) if d["track"] == "scored"]

    _run(root, _epoch(T0) - 60)                               # run A owes all twelve
    choose(T0)
    _run(root, _epoch(T0) + 3600)                             # run B: the first page
    assert page() == scored[:5]
    choose(T1)
    choose(T1)                                                # two choose calls in run B
    assert page() == scored[:5]                               # the same page all run long
    _run(root, _epoch(T1) + 3600)                             # run C: the next page, not the one after
    assert page() == scored[5:10]
    _run(root, _epoch(T2) + 3600)                             # run D: run C recorded no choice
    assert page() == scored[5:10]
    choose(T3)
    _run(root, _epoch(T3) + 3600)                             # run E: run D chose once
    assert page() == scored[10:]


def test_debt_re_owed_this_run_stays_due_and_new_debt_waits(tmp_path):
    ids = [f"sl-{c * 10}" for c in "abcdef"]
    root = _write(tmp_path, ids)
    _run(root, _epoch(T0) - 60)
    choose_slices(root, [ids[0]], [{"id": ids[1], "reason": "r"}], screened=_screen(*ids[:2]),
                  below_screen_reason=WHY)
    _retime(root, 0, T0)
    _run(root, _epoch(T0) + 3600)
    assert [d["id"] for d in owed_due(root)] == ids[2:]
    choose_slices(root, [ids[0]], [{"id": ids[1], "reason": "r"}], screened=_screen(*ids[:2]),
                  below_screen_reason=WHY)                    # this run re-owes them below the screen
    _retime(root, 1, T1)
    assert [d["id"] for d in owed_due(root)] == ids[2:]       # still due: first owed in an earlier run
    fresh = _write(tmp_path / "fresh", ids)
    _run(fresh, _epoch(T0) - 60)
    choose_slices(fresh, [ids[0]], [{"id": ids[1], "reason": "r"}], screened=_screen(*ids[:2]),
                  below_screen_reason=WHY)
    _retime(fresh, 0, T0)
    assert owed_due(fresh) == []                              # first owed this run: not yet due


def test_an_examined_skip_clears_an_earlier_below_screen_debt(tmp_path):
    ids = [f"sl-{c * 10}" for c in "abcdef"]
    root = _write(tmp_path, ids)
    choose_slices(root, [ids[0]], [{"id": ids[1], "reason": "r"}], screened=_screen(*ids[:2]),
                  below_screen_reason=WHY)
    _retime(root, 0, T0)
    p = root / ".deixon/slices/choices.jsonl"                 # run N+1 read ids[2] and skipped it with a reason
    rec = {"time": T1, "chosen": [], "screen": [],
           "skipped": [{"id": ids[2], "rank": 3, "reason": "read it: one writer only"}]}
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, sort_keys=True) + "\n")
    _set_entry(root, _epoch(T1) + 3600)
    assert [d["id"] for d in owed_due(root)] == ids[3:]


def test_propose_refuses_a_bad_entry_before_writing_proposals(tmp_path):
    from deixon_engine.refine.begin import note_stateless

    root = _tiny_tree(tmp_path / "project")
    note_stateless(str(root), "the owed-feed tool test drives one propose")
    (root / ".deixon" / "entry.json").write_text(
        json.dumps({"goal": "g", "entry": "E1", "skill": "s", "at": "yesterday"}) + "\n")
    out = _tool_fn("propose_slices")(root=str(root))
    assert out.get("refused") == "StateTreeRefused", out
    assert not (root / ".deixon" / "slices" / "proposals.json").exists()


# ------------------------------------------------------------------ mutation rows: each fix, removed, reddens its test

_SERVER = "src/deixon_engine/mcp/server.py"
_REFUT = "src/deixon_engine/survey/refutations.py"
_SLICES = "src/deixon_engine/survey/slices.py"

MUTATIONS = {
    "sweep-hashes-on-the-python-index": {
        "rel": _SERVER,
        "old": "            _, lapse_index = _proposal_index(root)\n",
        "new": "            lapse_index = build_index(root)\n",
        "test": "test_sweep_lapses_read_the_index_propose_hashes_on",
    },
    "page-turns-per-record": {
        "rel": _REFUT,
        "old": "        page = (_runs_since(records, first, run_start) - 1) % pages\n",
        "new": "        page = (len(records) - 1 - first) % pages\n",
        "test": "test_the_page_turns_once_per_run_however_many_choices_it_records",
    },
    "choice-records-unstamped": {
        "rel": _SLICES,
        "old": "**_run_stamp(root),\n",
        "new": "\n",
        "test": "test_choose_stamps_its_record_with_the_run",
    },
    "re-owed-debt-filtered-on-its-latest-owing": {
        "rel": _REFUT,
        "old": "        owed = {i: o for i, o in owed.items() if o[\"first_since\"] < run_start}\n",
        "new": "        owed = {i: o for i, o in owed.items() if o[\"since\"] < run_start}\n",
        "test": "test_debt_re_owed_this_run_stays_due_and_new_debt_waits",
    },
    "examined-skip-keeps-the-debt": {
        "rel": _REFUT,
        "old": "                owed.pop(k[\"id\"], None)       # an explicit or below-budget skip was examined: not debt\n",
        "new": "                pass\n",
        "test": "test_an_examined_skip_clears_an_earlier_below_screen_debt",
    },
    "entry-read-after-the-save": {
        "rel": _SERVER,
        "old": "        run_start = run_started_at(root)   # a malformed entry.json refuses here, before proposals.json is written\n",
        "new": "        run_start = None\n",
        "test": "test_propose_refuses_a_bad_entry_before_writing_proposals",
    },
    "propose-hashes-on-the-python-index": {
        "rel": _SERVER,
        "old": "        index = ext.index if ext is not None else build_index(root)\n",
        "new": "        index = build_index(root)\n",
        "test": "test_propose_hashes_on_the_index_the_sweep_reads",
    },
    "propose-rehashes-before-the-save": {
        "rel": _SERVER,
        "old": "        path = write_proposals(root, res)\n",
        "new": ("        from ..survey.refutations import annotate as _rehash\n"
                "        _rehash(None, build_index(root), list(res) + list(res.init) + list(res.structural))\n"
                "        path = write_proposals(root, res)\n"),
        "test": "test_propose_hashes_on_the_index_the_sweep_reads",
    },
}

_REPO = Path(__file__).resolve().parents[1]


def test_mutation_rows_have_unique_anchors_and_named_tests():
    assert len(MUTATIONS) == 8
    for name, row in MUTATIONS.items():
        text = (_REPO / row["rel"]).read_text()
        assert text.count(row["old"]) == 1, f"{name}: anchor matches {text.count(row['old'])} times"
        assert row["new"] != row["old"], name
        assert callable(globals().get(row["test"])), (name, row["test"])


def _run_test_against(src: Path, test: str):
    """Run one test of this file with ``deixon_engine`` imported from ``src`` (no ini file, so the repository's
    ``pythonpath = ["src"]`` cannot put the healthy tree back in front of the copy)."""
    import os
    import subprocess
    import sys

    env = dict(os.environ, PYTHONPATH=str(src))
    probe = "import deixon_engine; print(deixon_engine.__file__)"
    where = subprocess.run([sys.executable, "-B", "-c", probe], env=env, cwd=str(src.parent),
                           capture_output=True, text=True, timeout=60).stdout.strip()
    assert where.startswith(str(src)), (where, src)
    return subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-c", os.devnull, "-p", "no:cacheprovider",
                           "--rootdir", str(src.parent), f"{Path(__file__).resolve()}::{test}"],
                          env=env, cwd=str(src.parent), capture_output=True, text=True, timeout=900)


def test_mutation_rows_bite(tmp_path):
    """Each row, applied to a copy of ``src/``, turns its named test red; the unmutated copy keeps it green."""
    import shutil

    for name, row in MUTATIONS.items():
        for mutate in (True, False):
            src = tmp_path / name / "src"
            shutil.copytree(_REPO / "src", src, ignore=shutil.ignore_patterns("__pycache__"))
            # the engine finds dxshim at <checkout>/shims/python (index/concurrency.SHIMS, repro._shims), so the
            # copy carries it beside its src/, as a checkout does
            shutil.copytree(_REPO / "shims", src.parent / "shims", ignore=shutil.ignore_patterns("__pycache__"))
            if mutate:
                target = src.parent / row["rel"]
                text = target.read_text()
                target.write_text(text.replace(row["old"], row["new"], 1))
            run = _run_test_against(src, row["test"])
            if mutate:
                assert run.returncode != 0 and " failed" in run.stdout, \
                    f"{name}: {row['test']} stayed green\n{run.stdout[-2000:]}"
            else:
                assert run.returncode == 0, (name, run.stdout[-2000:])
            shutil.rmtree(src.parent)
