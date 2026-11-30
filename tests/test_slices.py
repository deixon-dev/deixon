"""The slice proposer (survey/slices.py): signals, merging, writers, GIL labels, claims, history,
patterns availability, enforced choosing and stable ids. Fixtures are read statically, never run."""

import json
from policy_helper import person_chose  # a weaker setting the person chose
import math
import shutil
import subprocess
import sys
from collections import namedtuple
from pathlib import Path

import pytest
import yaml

from deixon_engine.index.python import build_index
from deixon_engine.survey import slices as S
from deixon_engine.survey.slices import (CLAIM_LABEL, History, SliceChoiceRefused, _refuse_unscreened,
                                            choose_slices, function_history, history_factor, propose_slices,
                                            write_proposals)

FIX = Path(__file__).resolve().parent / "fixtures" / "slices"
Pattern = namedtuple("Pattern", "kind function file line state property evidence")


def _copy(tmp_path, name):
    dst = tmp_path / name
    shutil.copytree(FIX / name, dst)
    return dst


def _propose(root, **kw):
    kw.setdefault("patterns", None)
    kw.setdefault("history_root", None)
    return propose_slices(build_index(root), root=root, **kw)


def _by_state(res, state):
    return next(p for p in res if state in p.state)


# ----------------------------------------------------------------------------- merging and writers

def test_signals_on_one_state_or_one_function_merge():
    pats = [Pattern("wait-without-predicate-loop", "svc.box.Box.bump", "svc/box.py", 24, None, None, "wait()"),
            # on a function the items race does not touch, so only its state can merge it
            Pattern("late-binding-closure-in-loop", "svc.box.Box.__init__", "svc/box.py", 8, "svc.box.Box.items",
                    None, "lambda in loop"),
            Pattern("lock-order-cycle", "svc.box.Elsewhere.f", "svc/box.py", 1, None, None, "A then B")]
    res = _propose(FIX / "single", patterns=lambda index: pats)
    count = _by_state(res, "svc.box.Box.count")
    items = _by_state(res, "svc.box.Box.items")
    kinds = lambda p: sorted({s.kind for s in p.signals if s.kind in ("race", "pattern")})  # noqa: E731
    # same function: the bump pattern (no state) joins the race whose pairs touch bump
    assert kinds(count) == ["pattern", "race"] and "eventual progress" in count.properties
    # same state: the items pattern joins the items race
    assert kinds(items) == ["pattern", "race"] and "exactly-once" in items.properties
    # an unrelated pattern is its own proposal, with the catalogue property for its kind
    lone = next(p for p in res if "svc.box.Elsewhere.f" in p.functions)
    assert kinds(lone) == ["pattern"] and lone.properties == ["deadlock freedom"] and lone.gil == "n/a"
    assert res.total == 4
    # count has 3 writers in 2 contexts, read-modify-write; its race is 3.0 * S, its caller-vs-caller pairs
    # (two user threads in bump) 2.5 * S, and the pattern 3.0; merged evidence decays by 0.5 per rank
    S_count = math.sqrt((1 + 0.3 * math.log2(3)) * 1.5 * 1.25)
    assert count.structure["svc.box.Box.count"]["factor"] == pytest.approx(S_count, abs=1e-4)
    ev = sorted((s.contribution for s in count.signals if s.kind in ("race", "pattern")), reverse=True)
    assert ev == pytest.approx([3.0 * S_count, 2.5 * S_count, 3.0], abs=1e-3)
    assert count.score_breakdown.startswith(f"E={ev[0] + ev[1] * 0.5 + ev[2] * 0.25:.3f}")


def test_writers_include_functions_that_did_not_trigger_the_signal():
    count = _by_state(_propose(FIX / "single"), "svc.box.Box.count")
    assert "svc.box.Box._rebuild" not in count.functions          # never called: no context reaches it
    assert count.writers["svc.box.Box.count"] == ["svc.box.Box._rebuild", "svc.box.Box._work", "svc.box.Box.bump"]


def test_state_written_across_bundles_needs_composition():
    (p,) = _propose(FIX / "multi")
    assert p.modules == ["store", "worker"] and p.needs_composition
    assert p.writers["store.ledger.Ledger.total"] == ["store.ledger.Ledger.add", "worker.pump.Pump.run"]
    single = _propose(FIX / "single")
    assert not any(x.needs_composition for x in single)


def test_gil_unreachable_is_kept_ranked_lower_and_labelled():
    res = _propose(FIX / "single")
    flag = _by_state(res, "svc.box.Tally.flag")
    assert flag.gil == "free-threaded only"
    assert [s.label for s in flag.signals if s.kind == "race"] == ["free-threaded only"]
    assert flag.rank > _by_state(res, "svc.box.Box.count").rank
    assert "free-threaded Python" in flag.why
    # the 0.3 factor times flag's structure (2 writers in 2 contexts, read-modify-write)
    S_flag = math.sqrt((1 + 0.3 * math.log2(2)) * 1.5 * 1.25)
    assert flag.score_breakdown.startswith(f"E={3.0 * 0.3 * S_flag:.3f}")


def test_docstring_claims_are_hints_only():
    count = _by_state(_propose(FIX / "single"), "svc.box.Box.count")
    texts = [h["text"] for h in count.hints]
    assert "This method is thread-safe and empties nothing." in texts
    assert "the worker never blocks" in texts
    assert "Callers may rely on it." not in texts                   # no claim word
    assert all(h["label"] == CLAIM_LABEL for h in count.hints)
    claims = [s for s in count.signals if s.kind == "claim"]
    assert claims and all(s.label == CLAIM_LABEL for s in claims)
    # a claim never creates a proposal on its own
    assert all(any(s.kind in ("race", "pattern") for s in p.signals) for p in _propose(FIX / "single"))


# ----------------------------------------------------------------------------- history

def _git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)


def _repo(tmp_path):
    root = _copy(tmp_path, "single")
    _git(root, "init", "-q")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "initial import")
    box = root / "svc" / "box.py"
    src = box.read_text()
    box.write_text(src.replace("        v = self.count\n        time.sleep(0)\n        self.count = v + 1\n\n    def drain",
                               "        v = self.count\n        time.sleep(0)  # yield\n        self.count = v + 1\n\n"
                               "    def drain"))
    _git(root, "commit", "-q", "-am", "Fix race in bump")
    src = box.read_text()
    box.write_text(src.replace("        # the worker never blocks\n", "        # the worker never blocks (really)\n"))
    _git(root, "commit", "-q", "-am", "change wording in worker")     # "change" must not count as "hang"
    return root


def test_history_counts_commits_and_fix_like_commits_per_function(tmp_path):
    root = _repo(tmp_path)
    h = function_history(build_index(root))
    assert h.available and h.scanned == 3
    assert h.commits["svc.box.Box.bump"] == 2 and h.fixes["svc.box.Box.bump"] == 1
    assert h.commits["svc.box.Box._work"] == 2 and h.fixes.get("svc.box.Box._work", 0) == 0
    res = propose_slices(build_index(root), root=root, patterns=None)
    count = _by_state(res, "svc.box.Box.count")
    raw = 1 + 0.5 * math.log10(1 + 2) + 1.0 * math.log10(1 + 1)
    assert raw > S.HIST_CAP == 1.2                      # the raw value would bury low-history code
    assert "H=1.200 (C=2, F=1)" in count.score_breakdown  # capped; the raw counts stay visible
    hist = next(s for s in count.signals if s.kind == "history")
    assert hist.effect == "x1.200"


def test_history_weighting_is_log10():
    h = History("history from 9 non-merge commits", commits={"f": 9, "g": 99}, fixes={"f": 3})
    factor, c, f = history_factor(h, ["f", "g"])
    assert (c, f) == (99, 3)
    assert factor == S.HIST_CAP == 1.2                  # raw 1 + 0.5*2 + log10(4) would be 2.602
    small = History("history from 1 commit", commits={"f": 1}, fixes={})
    assert history_factor(small, ["f"])[0] == pytest.approx(1 + 0.5 * math.log10(2))  # below the cap
    assert history_factor(History("no history: x"), ["f"])[0] == 1.0
    assert history_factor(h, ["unknown"])[0] == 1.0


def test_the_bottom_history_quartile_is_marked_for_the_coverage_floor(tmp_path):
    root = _repo(tmp_path)
    res = propose_slices(build_index(root), root=root, patterns=None)
    floored = [p for p in res if p.floor]
    assert floored and len(floored) < len(res)

    def H(p):
        return float(next(s.effect[1:] for s in p.signals if s.kind == "history"))
    assert max(H(p) for p in floored) <= min(H(p) for p in res if not p.floor)
    assert S.weights()["history"].startswith("min(1.2, 1 + ")


def test_without_git_it_says_no_history(tmp_path):
    root = _copy(tmp_path, "single")
    res = propose_slices(build_index(root), root=root, patterns=None)
    assert res.sources["history"].startswith("no history")
    assert any(n.startswith("no history") for n in res.notes)
    assert all("C=0, F=0" in p.score_breakdown for p in res)
    assert not any(p.floor for p in res)                # no history: no quartile to mark


def test_partial_clone_skips_history_without_reading_blobs(tmp_path):
    # on blobless clones the full log -p walk fetches
    # every blob lazily (hours); refuse up front instead.
    root = _repo(tmp_path)
    _git(root, "config", "extensions.partialClone", "true")
    _git(root, "config", "remote.origin.partialclonefilter", "blob:none")
    h = function_history(build_index(root))
    assert not h.available
    assert h.status.startswith("no history: partial clone")
    assert h.scanned == 0
    res = propose_slices(build_index(root), root=root, patterns=None)
    assert res.sources["history"].startswith("no history: partial clone")


def test_hunks_map_to_the_innermost_function():
    src = "def a():\n    x = 1\n    def inner():\n        return 2\n    return x\n\n\nclass C:\n    def m(self):\n        pass\n"
    ranges = S._function_ranges(src)
    assert S._hunk_functions(ranges, 4, 1) == {"a.inner"}
    assert S._hunk_functions(ranges, 10, 1) == {"C.m"}
    assert S._hunk_functions(ranges, 1, 0) == {"a"}                 # inserted after line 1, inside a
    assert S._hunk_functions(ranges, 6, 1) == set()                  # between functions
    py2 = "def a():\n    print 'x'\n    return 1\n\nclass K:\n    def m(self):\n        print 'y'\n"
    assert S._hunk_functions(S._function_ranges(py2), 7, 1) == {"K.m"}
    diff = "--- a/p.py\n+++ b/p.py\n@@ -3,0 +4,2 @@\n+x\n+y\n@@ -9 +11 @@\n-a\n+b\n"
    assert S.parse_hunks(diff, "new") == {"p.py": [(4, 2), (11, 1)]}
    assert S.parse_hunks(diff, "old") == {"p.py": [(3, 0), (9, 1)]}


# ----------------------------------------------------------------------------- patterns availability

def test_absent_patterns_module_is_reported_and_the_run_continues(monkeypatch):
    monkeypatch.setitem(sys.modules, "deixon_engine.index.patterns", None)     # import now raises
    res = propose_slices(build_index(FIX / "single"), root=FIX / "single", history_root=None)
    assert res.sources["patterns"].startswith("patterns unavailable")
    assert any(n.startswith("patterns unavailable") for n in res.notes)
    assert res.total == 3


def test_a_failing_patterns_provider_is_reported():
    def boom(index):
        raise RuntimeError("detector crashed")
    res = _propose(FIX / "single", patterns=boom)
    assert res.sources["patterns"] == "patterns unavailable: RuntimeError: detector crashed"
    assert res.total == 3


# ----------------------------------------------------------------------------- choosing

def _saved(tmp_path):
    root = _copy(tmp_path, "single")
    res = _propose(root)
    write_proposals(root, res)
    return root, [p.id for p in res]


def _screen(ids, verdict="survivor", reason="read it: a glance could not falsify it"):
    return [{"id": i, "verdict": verdict, "reason": reason} for i in ids]


def test_choose_refuses_an_unexplained_skip(tmp_path):
    root, ids = _saved(tmp_path)
    with pytest.raises(SliceChoiceRefused, match="neither chosen nor skipped"):
        choose_slices(root, [ids[2]], [{"id": ids[0], "reason": "out of budget"}], screened=_screen(ids))
    with pytest.raises(SliceChoiceRefused, match="skipped without a reason"):
        choose_slices(root, [ids[2]], [{"id": ids[0], "reason": "x"}, {"id": ids[1], "reason": "  "}],
                      screened=_screen(ids))
    with pytest.raises(SliceChoiceRefused, match="unknown proposal"):
        choose_slices(root, ["sl-nope"], [])
    with pytest.raises(SliceChoiceRefused, match="at least one"):
        choose_slices(root, [], [])
    with pytest.raises(SliceChoiceRefused, match="both chosen and skipped"):
        choose_slices(root, [ids[0]], [{"id": ids[0], "reason": "x"}])
    assert not (root / ".deixon" / "slices" / "choices.jsonl").exists()


def test_choose_refuses_without_proposals(tmp_path):
    with pytest.raises(SliceChoiceRefused, match="propose_slices first"):
        choose_slices(tmp_path, ["sl-x"], [])


def test_choose_accepts_reasoned_skips_and_records_them(tmp_path):
    root, ids = _saved(tmp_path)
    out = choose_slices(root, [ids[2]], [{"id": ids[0], "reason": "modelled last week"},
                                         {"id": ids[1], "reason": "needs a connection-loss model"}],
                        screened=_screen(ids))
    d = root / ".deixon" / "slices"
    doc = yaml.safe_load((d / f"{ids[2]}.yaml").read_text())
    assert doc["id"] == ids[2] and doc["writers"] and doc["functions"] and doc["modules"] == ["svc"]
    assert doc["properties"] and doc["signals"]
    rec = [json.loads(x) for x in (d / "choices.jsonl").read_text().splitlines()]
    assert rec[-1]["skipped"][1]["reason"] == "needs a connection-loss model"
    assert out["record"]["lowest_chosen_rank"] == 3 and out["record"]["own_slices"] == 0
    assert out["record"]["accounted_above_rank"] == 3
    # choosing the top one still needs the eligible tail accounted for
    choose_slices(root, [ids[0]], [{"id": i, "reason": "x"} for i in ids[1:]], screened=_screen(ids))
    assert len((d / "choices.jsonl").read_text().splitlines()) == 2


def test_choose_refuses_without_a_screen_and_records_it(tmp_path):
    root, ids = _saved(tmp_path)
    with pytest.raises(SliceChoiceRefused, match="carry no verdict"):
        choose_slices(root, [ids[0]], [], screened=[])
    with pytest.raises(SliceChoiceRefused, match="carry no verdict"):
        choose_slices(root, [ids[0]], [], screened=_screen(ids[:2]))
    with pytest.raises(SliceChoiceRefused, match="screen verdicts without a reason"):
        choose_slices(root, [ids[0]], [], screened=[*_screen(ids[:2]), {"id": ids[2], "verdict": "survivor",
                                                                        "reason": " "}])
    with pytest.raises(SliceChoiceRefused, match="survivor' or 'falsified"):
        choose_slices(root, [ids[0]], [], screened=[{"id": ids[0], "verdict": "maybe", "reason": "x"}])
    with pytest.raises(SliceChoiceRefused, match="unknown proposal"):
        choose_slices(root, [ids[0]], [], screened=[*_screen(ids), {"id": "sl-nope", "verdict": "survivor",
                                                                    "reason": "x"}])
    with pytest.raises(SliceChoiceRefused, match="falsified by the screen"):
        choose_slices(root, [ids[2]], [], screened=[*_screen(ids[:2]), {"id": ids[2], "verdict": "falsified",
                                                                        "reason": "no second writer"}])
    # a falsified verdict with a reason counts as skipped: choosing #3 needs no skip entries
    out = choose_slices(root, [ids[2]], [], screened=_screen(ids[:2], "falsified", "one look rules it out")
                        + _screen(ids[2:]))
    rec = out["record"]
    assert [s["verdict"] for s in rec["screen"]] == ["falsified", "falsified", "survivor"]
    assert rec["budget"]["screen_slices"] == 50


@pytest.mark.parametrize("reason", ["library code, ignore it", "probably single-threaded",
                                    "likely guarded by the GIL", "presumably called once",
                                    "assumed one writer", "assuming no reentrancy"])
def test_choose_refuses_ungrounded_falsification_reasons(tmp_path, reason):
    root, ids = _saved(tmp_path)
    skips = [{"id": i, "reason": "out of budget"} for i in ids if i not in (ids[0], ids[2])]
    base = [{"id": i, "verdict": "survivor", "reason": "read it"} for i in ids if i != ids[2]]
    screen = base + [{"id": ids[2], "verdict": "falsified", "reason": reason}]
    with pytest.raises(SliceChoiceRefused, match="unchecked assumption"):
        choose_slices(root, [ids[0]], skips, screened=screen)
    ok = base + [{"id": ids[2], "verdict": "falsified",
                  "reason": "put closes both files on reading"}]
    choose_slices(root, [ids[0]], skips, screened=ok)


def test_refuse_unscreened_covers_top_depth_and_survivors():
    ranked = [{"id": "sl-a", "track": "scored", "track_rank": 1},
              {"id": "sl-b", "track": "scored", "track_rank": 2},
              {"id": "sl-c", "track": "pattern", "track_rank": 1}]
    by_id = {x["id"]: x for x in ranked}
    ok = {"sl-a": ("survivor", "looks real"), "sl-b": ("survivor", "x"), "sl-c": ("survivor", "y")}
    _refuse_unscreened(ranked, by_id, ["sl-a"], ok, 2)
    with pytest.raises(SliceChoiceRefused, match="carry no verdict"):
        _refuse_unscreened(ranked, by_id, ["sl-a"], {"sl-a": ("survivor", "x")}, 2)
    with pytest.raises(SliceChoiceRefused, match="falsified by the screen"):
        bad = dict(ok)
        bad["sl-a"] = ("falsified", "ruled out")
        _refuse_unscreened(ranked, by_id, ["sl-a"], bad, 2)


def test_the_screen_depth_comes_from_the_policy_and_zero_disables_it(tmp_path):
    root = _copy(tmp_path, "single")
    (root / ".deixon").mkdir(parents=True)
    (root / ".deixon" / "policy.yaml").write_text("first_look:\n  screen_slices: 2\n")
    person_chose(root)
    res = _propose(root)
    write_proposals(root, res)
    ids = [p.id for p in res]
    # the third proposal is outside the screen: choosing it is refused as unscreened, not uncovered
    with pytest.raises(SliceChoiceRefused, match="chosen without a screen verdict"):
        choose_slices(root, [ids[2]], [{"id": i, "reason": "x"} for i in ids[:2]], screened=_screen(ids[:2]))
    out = choose_slices(root, [ids[1]], [{"id": ids[0], "reason": "x"}, {"id": ids[2], "reason": "x"}],
                        screened=_screen(ids[:2]))
    assert out["record"]["budget"]["screen_slices"] == 2
    # zero disables the screen
    (root / ".deixon" / "policy.yaml").write_text("first_look:\n  screen_slices: 0\n")
    person_chose(root)
    res = _propose(root)
    write_proposals(root, res)
    ids = [p.id for p in res]
    out = choose_slices(root, [ids[0]], [{"id": i, "reason": "x"} for i in ids[1:]])   # eligible tail
    assert out["record"]["screen"] == [] and out["record"]["budget"]["screen_slices"] == 0


def test_propose_reminds_what_the_screen_leaves_unexamined(tmp_path):
    root = _copy(tmp_path, "single")
    (root / ".deixon").mkdir(parents=True)
    (root / ".deixon" / "policy.yaml").write_text("first_look:\n  screen_slices: 2\n")
    person_chose(root)
    res = _propose(root)
    totals = {}
    for p in res:
        totals[p.track] = totals.get(p.track, 0) + 1
    assert totals.get("scored", 0) > 2                       # the fixture reaches past the screen
    below = totals["scored"] - 2
    note = next(n for n in res.notes if n.startswith("scored track:"))
    assert f"{below} of {totals['scored']} proposals sit below the screen" in note
    assert "screen_slices=2 from .deixon/policy.yaml" in note
    for how in ("limit=null", "choose_slices", "own slices", "over_budget_reason",
                "first_look.screen_slices in .deixon/policy.yaml"):
        assert how in note
    # the default screen covers this small fixture: no reminder
    (root / ".deixon" / "policy.yaml").unlink()
    res = _propose(root)
    assert not [n for n in res.notes if "below the screen" in n or "screen is disabled" in n]
    # a disabled screen says so instead of counting
    (root / ".deixon" / "policy.yaml").write_text("first_look:\n  screen_slices: 0\n")
    person_chose(root)
    res = _propose(root)
    assert any(n.startswith("the falsification screen is disabled (screen_slices=0") for n in res.notes)
    assert not [n for n in res.notes if "below the screen" in n]


# ----------------------------------------------------------------------------- ids

def test_ids_are_stable_and_derived_from_content(tmp_path):
    a = [(p.id, p.state) for p in _propose(FIX / "single")]
    b = [(p.id, p.state) for p in _propose(_copy(tmp_path, "single"))]
    assert sorted(a) == sorted(b)
    assert len({i for i, _ in a}) == len(a)
    with_pattern = _propose(FIX / "single", patterns=lambda index: [
        Pattern("callback-under-lock", "svc.box.Box.drain", "svc/box.py", 31, "svc.box.Box.items", None, "")])
    assert _by_state(with_pattern, "svc.box.Box.items").id != dict((s[0], i) for i, s in a)["svc.box.Box.items"]


# ----------------------------------------------------------------------------- MCP tools

def test_mcp_tools_propose_and_choose(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.mcp.server import build_server
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    root = _copy(tmp_path, "single")
    note_stateless(str(root), "slice tools run outside a run in tests")
    out = tools["propose_slices"].fn(root=str(root), limit=2)
    assert out["total"] == 3 and len(out["scored_proposals"]) == 2
    assert {k: out["budget"][k] for k in ("depth_slices", "from")} == {"depth_slices": 3, "from": "default"}
    assert "one per companion group" in out["budget"]["counting"] and not any("beyond" in k for k in out)
    assert (root / ".deixon" / "slices" / "proposals.json").exists()
    ids = [p["id"] for p in out["scored_proposals"]]
    saved = json.loads((root / ".deixon" / "slices" / "proposals.json").read_text())
    screen = [{"id": x["id"], "verdict": "survivor", "reason": "read it"}
              for x in saved["scored_proposals"] + saved.get("pattern_proposals", [])]
    refused = tools["choose_slices"].fn(root=str(root), chosen=[ids[1]], skipped=[], screened=screen)
    assert refused["refused"] == "SliceChoiceRefused"
    third = [x["id"] for x in saved["scored_proposals"] if x["id"] not in ids][0]   # eligible tail
    ok = tools["choose_slices"].fn(root=str(root), chosen=[ids[1]], skipped=[{"id": ids[0], "reason": "dup"},
                                                                             {"id": third, "reason": "x"}],
                                   screened=screen)
    assert ok["record"]["skipped"][0]["reason"] == "dup"


def test_an_own_slice_is_recorded_and_the_proposals_it_displaces_need_reasons(tmp_path):
    root, ids = _saved(tmp_path)
    mine = {"description": "a reader waits on a writer queued after it", "functions": ["svc.lock.Lock._pred"],
            "property": "deadlock freedom", "reason": "read in the code: the predecessor regex skips read locks"}
    with pytest.raises(SliceChoiceRefused, match="neither chosen nor skipped"):
        choose_slices(root, [], [], [mine], screened=_screen(ids))   # it displaces the top proposal
    with pytest.raises(SliceChoiceRefused, match="own slice"):
        choose_slices(root, [], [{"id": ids[0], "reason": "x"}], [{**mine, "reason": " "}])
    out = choose_slices(root, [], [{"id": ids[0], "reason": "my own slice is the stronger lead"},
                                   {"id": ids[1], "reason": "x"}, {"id": ids[2], "reason": "x"}], [mine],
                        screened=_screen(ids))   # the eligible tail needs reasons too
    own_file = next(p for p in out["chosen"] if "own-" in p)
    assert yaml.safe_load(open(own_file).read())["origin"] == "agent"
    assert out["record"]["own"] == [mine]
    # only an own slice: no proposal was chosen, and the own slice is counted separately
    assert out["record"]["lowest_chosen_rank"] is None and out["record"]["own_slices"] == 1
    assert out["record"]["accounted_above_rank"] == 2
    # one proposal and one own slice use two slices of budget: the top two must be accounted for
    with pytest.raises(SliceChoiceRefused, match="neither chosen nor skipped"):
        choose_slices(root, [ids[0]], [], [mine], screened=_screen(ids))
    out = choose_slices(root, [ids[0]], [{"id": ids[1], "reason": "same state as my own slice"},
                                         {"id": ids[2], "reason": "x"}], [mine],
                        screened=_screen(ids))   # ids[2] is eligible below the bar
    # the lowest chosen PROPOSAL is #1, although the own slice pushes the bar to #3
    assert out["record"]["lowest_chosen_rank"] == 1 and out["record"]["accounted_above_rank"] == 3


def test_each_proposal_names_the_meta_patterns_its_signals_point_to():
    pats = [Pattern("wait-without-predicate-loop", "svc.box.Box.bump", "svc/box.py", 24, None, None, "wait()"),
            Pattern("lock-order-cycle", "svc.box.Elsewhere.f", "svc/box.py", 1, None, None, "A then B")]
    res = _propose(FIX / "single", patterns=lambda index: pats)
    count = _by_state(res, "svc.box.Box.count")
    # the race's properties and the merged wait pattern both reach the catalogue
    assert "progress" in count.meta_patterns and "data-consistency" in count.meta_patterns
    lone = next(p for p in res if "svc.box.Elsewhere.f" in p.functions)
    assert lone.meta_patterns == ["deadlock"]


# ----------------------------------------------------------------------------- tracks and companions

def _saved_with_patterns(tmp_path):
    root = _copy(tmp_path, "single")
    pats = [Pattern("lock-order-cycle", "svc.box.Elsewhere.f", "svc/box.py", 1, None, None, "A then B"),
            Pattern("process-global-state", "svc.box.Elsewhere.g", "svc/box.py", 2, None, None, "chdir")]
    res = _propose(root, patterns=lambda index: pats)
    write_proposals(root, res)
    return root, res


def test_pattern_proposals_are_their_own_track_and_the_bar_applies_within_it(tmp_path):
    root, res = _saved_with_patterns(tmp_path)
    race = [p for p in res if p.track == "scored"]
    pats = [p for p in res if p.track == "pattern"]
    assert [p.track_rank for p in race] == [1, 2, 3] and [p.track_rank for p in pats] == [1, 2]
    assert all(_by_state(res, "svc.box.Box.count").rank < p.rank for p in pats)       # ranked below by score
    saved = json.loads((root / ".deixon" / "slices" / "proposals.json").read_text())
    assert [x["id"] for x in saved["pattern_proposals"]] == [p.id for p in pats]
    assert {x["id"] for x in saved["scored_proposals"]} == {p.id for p in race}
    # the first pattern proposal: the BAR needs no skip reason for any race above it in the score
    # order (the eligible race proposals still need accounting under the threshold rule)
    screen = _screen([p.id for p in res])
    rest = [{"id": p.id, "reason": "x"} for p in res if p.id != pats[0].id]
    out = choose_slices(root, [pats[0].id], rest, screened=screen)
    assert out["record"]["tracks"]["pattern"]["accounted_above_track_rank"] == 1
    assert out["record"]["chosen"][0]["track"] == "pattern"
    # the second needs a reason for the first pattern proposal only
    with pytest.raises(SliceChoiceRefused, match=f"pattern #1 {pats[0].id}") as e:
        choose_slices(root, [pats[1].id], [], screened=screen)
    assert race[0].id not in str(e.value).split("eligible for depth")[0]   # the bar stays per-track
    choose_slices(root, [pats[1].id], [{"id": pats[0].id, "reason": "same lock as the race chosen last week"},
                                       *[{"id": p.id, "reason": "x"} for p in race]], screened=screen)
    # race and pattern choices together: each track's bar on its own
    with pytest.raises(SliceChoiceRefused, match=f"scored #1 {race[0].id}"):
        choose_slices(root, [race[1].id, pats[0].id], [], screened=screen)
    rest = [{"id": p.id, "reason": "x"} for p in res if p.id not in (race[1].id, pats[0].id, race[0].id)]
    out = choose_slices(root, [race[1].id, pats[0].id], [{"id": race[0].id, "reason": "free-threaded only"}, *rest],
                        screened=screen)
    assert out["record"]["accounted_above_rank"] == 2 and out["record"]["tracks"]["scored"] == \
        {"accounted_above_track_rank": 2}
    doc = yaml.safe_load((root / ".deixon" / "slices" / f"{pats[0].id}.yaml").read_text())
    assert doc["track"] == "pattern" and doc["track_rank"] == 1


def test_an_own_slice_displaces_race_track_proposals_only(tmp_path):
    root, res = _saved_with_patterns(tmp_path)
    race = [p for p in res if p.track == "scored"]
    pats = [p for p in res if p.track == "pattern"]
    mine = {"description": "d", "functions": ["svc.box.Box.bump"], "property": "p", "reason": "r"}
    screen = _screen([p.id for p in res])
    with pytest.raises(SliceChoiceRefused, match=f"scored #1 {race[0].id}"):
        choose_slices(root, [pats[0].id], [], [mine], screened=screen)
    rest = [{"id": p.id, "reason": "x"} for p in res if p.id not in (pats[0].id, race[0].id)]
    out = choose_slices(root, [pats[0].id], [{"id": race[0].id, "reason": "my own slice covers it"}, *rest],
                        [mine], screened=screen)   # the eligible tail needs reasons too
    assert out["record"]["accounted_above_rank"] == 2


def test_companions_share_a_spec_without_raising_the_bar(tmp_path):
    root = tmp_path / "ranking"
    shutil.copytree(FIX / "ranking", root)
    res = _propose(root)
    write_proposals(root, res)
    inv = lambda p: set(p.functions) | {w for ws in p.writers.values() for w in ws}  # noqa: E731
    # the highest pair sharing a function or writer with at least one proposal between them
    top, low = next((a, b) for a in res for b in res if b.rank > a.rank + 1 and inv(a) & inv(b))
    between = [p.id for p in res if top.rank < p.rank < low.rank]
    above = [{"id": p.id, "reason": "x"} for p in res if p.rank < top.rank]
    assert between
    screen = _screen([p.id for p in res])
    # without companions, choosing the lower one raises the bar to it
    with pytest.raises(SliceChoiceRefused, match="neither chosen nor skipped"):
        choose_slices(root, [top.id, low.id], above, screened=screen)
    others = [{"id": p.id, "reason": "outside this companion pair"}   # the eligible tail
              for p in res if p.id not in (top.id, low.id)]
    out = choose_slices(root, [top.id], others, companions=[[low.id, top.id]], screened=screen)
    assert {c["id"] for c in out["record"]["chosen"]} == {top.id, low.id}       # the companion is chosen too
    assert out["record"]["companions"] == [{"chosen": top.id, "companion": low.id}]
    assert out["record"]["accounted_above_rank"] == top.track_rank
    doc = yaml.safe_load((root / ".deixon" / "slices" / f"{low.id}.yaml").read_text())
    assert doc["companion_of"] == top.id
    # an unlinked pair: no shared function, writer or state item, and no direct call between them
    from dataclasses import asdict
    from deixon_engine.survey.slices import _companion_link
    # Since direct calls link companions, every pair in this small fixture is linked; the refusal of an
    # unlinked pair is covered by test_slices_companions.py and test_facts_6f08.py.
    unlinked = next(((a, b) for a in res for b in res if b.rank > a.rank and not _companion_link(asdict(a), asdict(b))),
                    None)
    if unlinked is not None:
        a, b = unlinked
        with pytest.raises(SliceChoiceRefused, match="not linked"):
            choose_slices(root, [a.id], [{"id": p.id, "reason": "x"} for p in res if p.rank < a.rank],
                          companions=[[a.id, b.id]], screened=screen)
    with pytest.raises(SliceChoiceRefused, match="pair"):
        choose_slices(root, [top.id], above, companions=[[top.id]])
    with pytest.raises(SliceChoiceRefused, match="unknown proposal"):
        choose_slices(root, [top.id], above, companions=[[top.id, "sl-nope"]])


def test_raw_sql_lease_surfaces_on_the_pattern_track():
    res = propose_slices(build_index(FIX / "sqllease"), root=FIX / "sqllease", history_root=None)
    got = [p for p in res if p.track == "pattern"]
    assert got, "no pattern-track proposals for the lease shape"
    assert "jobs.state" in {s for p in got for s in p.state}
    fns = {f for p in got for f in p.functions}
    assert {"lq.queue.fetch_job", "lq.queue.reclaim_job", "lq.queue.fail_job"} <= fns


def test_refuse_ungrounded_names_the_hedge_and_passes_grounded_reasons():
    from deixon_engine.survey.slices import _refuse_ungrounded
    with pytest.raises(SliceChoiceRefused, match="unchecked assumption"):
        _refuse_ungrounded("sl-1", "library code, ignore it")
    _refuse_ungrounded("sl-1", "put closes both files on reading")   # grounded: silent
