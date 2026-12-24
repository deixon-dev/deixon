"""Silence counters on pairs and accesses (0.8.0 D2, §4 items 1-3).

``Candidate`` carries the pre-cap counts beside its capped lists (``pairs_total``,
``caller_pairs_total``, ``accesses_total``; ``step_pairs_total`` on ``LoopCandidate``), and a
binding cap appends a "shown ... unlisted" note. Fixtures are synthetic packages built by
``silence_counters_fixtures``, read statically and never run.
"""

import ast
from pathlib import Path

import silence_counters_fixtures as fx
from deixon_engine.index.concurrency import ProcessCandidate

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src" / "deixon_engine"


def _cand(facts, state):
    return next(c for c in facts.candidates if c.state == state)


# ---------------------------------------------------------------- §4 item 1: the pairs sample

def test_main_pairs_sample_carries_its_total_and_note(tmp_path):
    c = _cand(fx.facts_of(fx.table_tree(tmp_path / "t")), "pkg.table.Table.rows")
    assert c.pairs_total == 58 > 6 == len(c.pairs)
    assert "6 of 58 conflicting pairs shown (ranked sample); 52 unlisted" in c.notes


def test_project_loop_pairs_clip_carries_its_total_and_loop_worded_note(tmp_path):
    facts = fx.facts_of(fx.ploop_wide_tree(tmp_path / "t"))
    (c,) = [c for c in facts.loop_candidates if c.state == "pkg.transport.redis.Poller._fd_to_chan"]
    assert c.caller_only is False
    assert c.pairs_total == 24 > 6 == len(c.pairs)
    assert "6 of 24 conflicting pairs shown; 18 unlisted" in c.notes
    assert not any("(ranked sample)" in n for n in c.notes)   # a positional head, not _sample


def test_sched_loop_pairs_clip_carries_its_total_and_loop_worded_note(tmp_path):
    facts = fx.facts_of(fx.sched_wide_tree(tmp_path / "t"))
    (c,) = [c for c in facts.loop_candidates if c.state == "pkg.work.Box.n"]
    assert c.caller_only is False
    assert c.pairs_total == 198 > 6 == len(c.pairs)
    assert "6 of 198 conflicting pairs shown; 192 unlisted" in c.notes
    assert not any("(ranked sample)" in n for n in c.notes)


def test_process_copy_carries_the_totals_with_no_new_code(tmp_path):
    facts = fx.facts_of(fx.small_process_tree(tmp_path / "t"))
    (c,) = [c for c in facts.candidates if isinstance(c, ProcessCandidate)]
    assert (c.pairs_total, c.accesses_total) == (len(c.pairs), len(c.accesses)) == (1, 4)


# ------------------------------------------------- §4 item 1 (C-A2): the step-pairs head

def test_sched_step_pairs_head_carries_its_own_total_and_note(tmp_path):
    facts = fx.facts_of(fx.sched_wide_tree(tmp_path / "t"))
    (c,) = [c for c in facts.loop_candidates if c.state == "pkg.work.Box.n"]
    assert c.step_pairs_total == 24 > 6 == len(c.step_pairs)
    assert "6 of 24 caller-step pairs shown; 18 unlisted" in c.notes


def test_caller_only_loop_discloses_the_kept_head_once(tmp_path):
    facts = fx.facts_of(fx.costop_tree(tmp_path / "t"))
    (c,) = [c for c in facts.loop_candidates if c.state == "pkg.loop.ioloop.Loop._handlers"]
    assert c.caller_only and c.pairs == c.step_pairs           # the kept sample IS the step head
    assert (c.pairs_total, c.step_pairs_total) == (9, 9) > (6, 6)
    assert "6 of 9 conflicting pairs shown; 3 unlisted" in c.notes
    assert not any("caller-step pairs shown" in n for n in c.notes)   # the pairs note covers it


def test_project_loop_without_steps_keeps_a_quiet_zero_step_total(tmp_path):
    facts = fx.facts_of(fx.ploop_wide_tree(tmp_path / "t"))
    (c,) = [c for c in facts.loop_candidates if c.state == "pkg.transport.redis.Poller._fd_to_chan"]
    assert c.step_pairs == [] and c.step_pairs_total == 0
    assert not any("caller-step pairs shown" in n for n in c.notes)


# ------------------------------------------------------- §4 item 2: the caller pairs

def test_caller_pairs_sample_carries_its_total_and_prefixed_note(tmp_path):
    c = _cand(fx.facts_of(fx.caller_rmw_tree(tmp_path / "t")), "pkg.gen.Gen.count")
    assert c.caller_pairs_total == 92 > 6 == len(c.caller_pairs)
    assert c.caller_gil == "reachable"
    assert "caller-vs-caller: 6 of 92 pairs shown (ranked sample); 86 unlisted" in c.notes


def test_erased_record_keeps_the_triple_and_loses_the_shown_note(tmp_path):
    c = _cand(fx.facts_of(fx.caller_erase_tree(tmp_path / "t")), "pkg.gen.Gen.ticks")
    assert c.caller_pairs == [] and c.caller_gil == "unreachable"   # the pinned erased shape
    assert c.caller_pairs_total == 64 > 0                            # the pre-erase count survives
    assert not any(n.startswith("caller-vs-caller") for n in c.notes)   # the strip took the note
    assert [n for n in c.notes if "shown" in n] == \
        ["6 of 8 conflicting pairs shown (ranked sample); 2 unlisted"]   # only the main note stays


def test_erased_caller_caller_kind_vanishes_whole_with_its_totals(tmp_path):
    assert fx.facts_of(fx.caller_vanish_tree(tmp_path / "t")).candidates == []   # :8683-8685


def test_vanish_shape_with_a_switch_point_survives(tmp_path):
    c = _cand(fx.facts_of(fx.caller_vanish_twin_tree(tmp_path / "t")), "pkg.gen.Gen.mode")
    assert c.kind == "caller-caller" and c.caller_gil == "reachable" and c.caller_pairs


# ------------------------------------------------------------ §4 item 2: the accesses clip

def test_main_accesses_clip_carries_its_total_and_note(tmp_path):
    c = _cand(fx.facts_of(fx.table_tree(tmp_path / "t")), "pkg.table.Table.rows")
    assert c.accesses_total == 88 > 20 == len(c.accesses)
    assert "20 of 88 accesses shown; 68 unlisted" in c.notes


def test_project_loop_accesses_clip_carries_its_total_and_note(tmp_path):
    facts = fx.facts_of(fx.ploop_wide_tree(tmp_path / "t"))
    (c,) = [c for c in facts.loop_candidates if c.state == "pkg.transport.redis.Poller._fd_to_chan"]
    assert c.accesses_total == 26 > 20 == len(c.accesses)
    assert "20 of 26 accesses shown; 6 unlisted" in c.notes


def test_sched_loop_accesses_clip_carries_its_total_and_note(tmp_path):
    facts = fx.facts_of(fx.sched_wide_tree(tmp_path / "t"))
    (c,) = [c for c in facts.loop_candidates if c.state == "pkg.work.Box.n"]
    assert c.accesses_total == 24 > 20 == len(c.accesses)
    assert "20 of 24 accesses shown; 4 unlisted" in c.notes


# ------------------------------------------------- §4 item 3: windows stay untouched

def test_windows_keep_the_full_list_beside_the_bound(tmp_path):
    c = _cand(fx.facts_of(fx.table_tree(tmp_path / "t")), "pkg.table.Table.rows")
    assert len(c._all_windows) == 392 > 12 == len(c.windows)
    assert all(w in c._all_windows for w in c.windows)


# ------------------------------------------- C-A1 tripwire: the construction enumeration
#
# Python-engine-scoped: facts/raw.py's parallel sampler is live but §9-scoped-out, so
# extractor-built records keep the unwired 0 totals (a total below the length kept means
# unwired there, never undisclosed).

def _constructions():
    out = []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                    and node.func.id in ("Candidate", "LoopCandidate", "ProcessCandidate"):
                out.append((path.relative_to(SRC).as_posix(), node.lineno, node.func.id,
                            {k.arg for k in node.keywords}))
    return sorted(out, key=lambda t: (t[0], t[1], t[2]))


def test_every_engine_construction_wires_its_totals():
    required = {"Candidate": {"pairs_total", "caller_pairs_total", "accesses_total"},
                "LoopCandidate": {"pairs_total", "accesses_total", "step_pairs_total"}}
    sites = [(f, n, cls, kw) for f, n, cls, kw in _constructions() if f != "facts/raw.py"]
    assert [(f, cls) for f, _, cls, _ in sites] == [("index/concurrency.py", "ProcessCandidate"),
                                                   ("index/concurrency.py", "Candidate"),
                                                   ("index/concurrency.py", "LoopCandidate"),
                                                   ("index/concurrency.py", "LoopCandidate")]
    for f, n, cls, kw in sites:
        if cls == "ProcessCandidate":
            assert None in kw, f"{f}:{n} must copy every Candidate field"
        else:
            assert required[cls] <= kw, f"{f}:{n} clips without wiring {required[cls] - kw}"


def test_extractor_constructions_keep_the_scoped_out_zero():
    sites = [(f, n, cls, kw) for f, n, cls, kw in _constructions() if f == "facts/raw.py"]
    assert len(sites) == 1 and sites[0][2] == "Candidate"
    f, n, _, kw = sites[0]
    assert not (kw & {"pairs_total", "caller_pairs_total", "accesses_total"}), \
        f"{f}:{n} wires totals: the extractor scope-out moved, say so"
