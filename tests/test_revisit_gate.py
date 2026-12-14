"""The revisit gate: checking a spec whose code moved is refused.

A regen that finds code changed under an ``@origin agent`` element reports it
under ``revisit`` and records it in ``revisits.json`` beside the spec, where it
stands until the element is really edited (or the code drifted back) and the
spec regenerated. ``require_no_pending_revisits`` refuses the check while
entries stand — or while the mapping's digests drift, even with no regen in
between. No Java runs here: every refusal lands before any checker starts.
"""

import json
import shutil
from pathlib import Path

import pytest

from deixon_engine.errors import Refusal
from deixon_engine.index.python import build_index
from deixon_engine.mcp.server import build_server
from deixon_engine.skeleton.regen import (
    pending_revisits,
    require_no_pending_revisits,
    update_pending_revisits,
)
from deixon_engine.skeleton.tla import (
    element_sha,
    mapping,
    merge,
    record_mapping,
    refresh_mapping,
)

FIX = Path(__file__).resolve().parent / "fixtures" / "confirm" / "confapp"

MOD = '''"""A counter with a worker."""

import threading


class Counter:
    def __init__(self):
        self.val = 0
        self._lock = threading.Lock()

    def incr(self):
        with self._lock:
            v = self.val
            self.val = v + 1
            return self.val
'''

AGENT_DEF = """\\* @origin agent
\\* @code pkg.mod.Counter.incr
Count(t) == pc[t] = "idle" /\\ UNCHANGED vars
"""


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


@pytest.fixture
def pkg(tmp_path) -> Path:
    root = tmp_path / "pkgroot"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "mod.py").write_text(MOD)
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "revisit tests run outside a run")
    return root


def _spec_with_agent_def(text: str) -> str:
    return text.replace("\n====\n", "\n" + AGENT_DEF + "====\n", 1)


def test_record_mapping_tracks_agent_defs_and_skips_unresolvable_refs(pkg):
    from deixon_engine.skeleton.tla import generate
    index = build_index(pkg)
    sk = generate(index, ("pkg",))
    assert record_mapping(sk.text, index) == {}          # no agent elements yet
    refined = _spec_with_agent_def(sk.text)
    rec = record_mapping(refined, index)
    assert rec == {"Count": {"pkg.mod.Counter.incr": index.resolve("pkg.mod.Counter.incr").digest}}
    sql = refined.replace("@code pkg.mod.Counter.incr",
                          "@code pkg.mod.Counter.incr\n\\* @code sql:orders.status")
    assert record_mapping(sql, index) == rec            # nothing to digest: not tracked


def test_merge_reports_drift_once_and_stays_silent_for_the_already_gone(pkg):
    from deixon_engine.skeleton.tla import generate
    index = build_index(pkg)
    refined = _spec_with_agent_def(generate(index, ("pkg",)).text)
    m = mapping(index, {"Count": ["pkg.mod.Counter.incr"]})
    assert merge(refined, generate(index, ("pkg",)).text, index, m).revisit == []
    (pkg / "pkg" / "mod.py").write_text(MOD.replace("self.val = v + 1", "self.val = v + 1  # counted"))
    changed = build_index(pkg)
    res = merge(refined, generate(changed, ("pkg",)).text, changed, m)
    assert res.revisit == ["Count: pkg.mod.Counter.incr changed"]
    # a symbol already gone when the mapping was recorded is not re-reported ...
    (pkg / "pkg" / "mod.py").write_text(MOD.replace("    def incr(self):", "    def incr2(self):"))
    no_incr = build_index(pkg)
    assert no_incr.resolve("pkg.mod.Counter.incr") is None
    gone = {"Count": {"pkg.mod.Counter.incr": None}}
    assert merge(refined, generate(no_incr, ("pkg",)).text, no_incr, gone).revisit == []
    # ... but one that vanishes after the record is reported once
    res = merge(refined, generate(no_incr, ("pkg",)).text, no_incr, m)
    assert res.revisit == ["Count: pkg.mod.Counter.incr no longer exists"]


def test_element_sha_ignores_whitespace_but_nothing_else(pkg):
    from deixon_engine.skeleton.tla import generate
    refined = _spec_with_agent_def(generate(build_index(pkg), ("pkg",)).text)
    assert element_sha(refined, "Nope") is None
    before = element_sha(refined, "Count")
    assert element_sha(refined.replace('pc[t] = "idle"', 'pc[t]  =  "idle"'), "Count") == before
    assert element_sha(refined.replace('"idle"', '"busy"'), "Count") != before


def test_pending_revisits_stand_until_a_real_edit_or_a_drift_back(pkg, tmp_path):
    from deixon_engine.skeleton.tla import generate
    index = build_index(pkg)
    refined = _spec_with_agent_def(generate(index, ("pkg",)).text)
    spec = tmp_path / "M.tla"
    spec.write_text(refined)
    old = mapping(index, {"Count": ["pkg.mod.Counter.incr"]})
    (pkg / "pkg" / "mod.py").write_text(MOD.replace("self.val = v + 1", "self.val = v + 1  # counted"))
    drifted = build_index(pkg)
    pending = update_pending_revisits(spec, refined, ["Count: pkg.mod.Counter.incr changed"], old, drifted)
    assert [e["element"] for e in pending] == ["Count"]
    assert pending_revisits(spec) == pending            # recorded beside the spec
    # a regen without an update keeps the entry and adds no duplicate
    kept = update_pending_revisits(spec, refined, ["Count: pkg.mod.Counter.incr changed"], old, drifted)
    assert [e["element"] for e in kept] == ["Count"]
    # a whitespace-only touch is not an update
    ws = refined.replace('pc[t] = "idle"', 'pc[t]  =  "idle"')
    assert len(update_pending_revisits(spec, ws, [], old, drifted)) == 1
    # a real edit clears it, and the file goes away
    edited = refined.replace('"idle"', '"busy"')
    assert update_pending_revisits(spec, edited, [], old, drifted) == []
    assert not (tmp_path / "revisits.json").exists()
    # deleting the element clears it too
    update_pending_revisits(spec, refined, ["Count: pkg.mod.Counter.incr changed"], old, drifted)
    assert update_pending_revisits(spec, refined.replace(AGENT_DEF, ""), [], old, drifted) == []
    # and so does the code drifting back
    update_pending_revisits(spec, refined, ["Count: pkg.mod.Counter.incr changed"], old, drifted)
    (pkg / "pkg" / "mod.py").write_text(MOD)
    assert update_pending_revisits(spec, refined, [], old, build_index(pkg)) == []


def test_refresh_mapping_keeps_pre_drift_digests_for_pending_elements(pkg):
    from deixon_engine.skeleton.tla import generate
    index = build_index(pkg)
    refined = _spec_with_agent_def(generate(index, ("pkg",)).text)
    old = mapping(index, {"Count": ["pkg.mod.Counter.incr"]})
    (pkg / "pkg" / "mod.py").write_text(MOD.replace("self.val = v + 1", "self.val = v + 1  # counted"))
    drifted = build_index(pkg)
    pending = [{"element": "Count", "detail": "Count: pkg.mod.Counter.incr changed", "sha": "x"}]
    assert refresh_mapping(refined, drifted, old, pending) == old
    assert refresh_mapping(refined, drifted, old, [])["Count"] != old["Count"]
    assert refresh_mapping(refined, drifted)["Count"] != old["Count"]


def test_require_no_pending_revisits_refuses_entries_and_mapping_drift(pkg, tmp_path):
    from deixon_engine.skeleton.tla import generate
    refined = _spec_with_agent_def(generate(build_index(pkg), ("pkg",)).text)
    spec = tmp_path / "M.tla"
    spec.write_text(refined)
    require_no_pending_revisits(spec)                   # nothing recorded: silent
    (tmp_path / "revisits.json").write_text("{oops")
    with pytest.raises(Refusal, match="revisits.json is not JSON"):    # an entry may stand in it: refused
        require_no_pending_revisits(spec)
    (tmp_path / "revisits.json").unlink()               # a store nothing can read is removed, not merged
    update_pending_revisits(spec, refined, ["Count: pkg.mod.Counter.incr changed"])
    with pytest.raises(Refusal, match="Count: pkg.mod.Counter.incr changed"):
        require_no_pending_revisits(spec)
    # mapping drift refuses with an index even when no regen reported it yet
    (tmp_path / "revisits.json").unlink()
    index = build_index(pkg)
    (tmp_path / "mapping.json").write_text(json.dumps(mapping(index, {"Count": ["pkg.mod.Counter.incr"]})))
    require_no_pending_revisits(spec, index)
    (pkg / "pkg" / "mod.py").write_text(MOD.replace("self.val = v + 1", "self.val = v + 1  # counted"))
    with pytest.raises(Refusal, match="Count: pkg.mod.Counter.incr changed"):
        require_no_pending_revisits(spec, build_index(pkg))


def test_module_check_refuses_pending_revisits_before_any_checker_runs(tmp_path):
    root = tmp_path / "confapp"
    shutil.copytree(FIX, root)
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "revisit tests run outside a run")
    d = root / "confapp" / ".deixon"
    args = {"root": str(root), "bundle": "confapp", "module": str(d / "Counter.tla"),
            "cfg": str(d / "Counter.cfg")}
    (d / "revisits.json").write_text(json.dumps(
        [{"element": "Read", "detail": "Read: confapp.counters.Counter.incr changed", "sha": "x"}]))
    out = _tool("module_check")(**args)
    assert out["refused"] == "Refusal" and "Read: confapp.counters.Counter.incr changed" in out["reason"]
    assert "regenerate" in out["reason"]
    # mapping drift refuses through the tool too, with no pending file
    (d / "revisits.json").unlink()
    (d / "mapping.json").write_text(json.dumps({"Read": {"confapp.counters.Counter.incr": "0" * 64}}))
    out = _tool("module_check")(**args)
    assert out["refused"] == "Refusal" and "confapp.counters.Counter.incr" in out["reason"]
    (d / "mapping.json").unlink()


def test_skeleton_write_records_the_mapping_and_reports_pending_revisits(pkg):
    out = _tool("generate_skeleton")(root=str(pkg), bundle="pkg", functions=["Counter.incr"],
                                     module="CountSlice", write=True)
    assert out["pending_revisits"] == []
    spec = Path(out["path"])
    mp = spec.parent / "mapping.json"
    assert json.loads(mp.read_text()) == {}             # no agent elements: empty record
    # the agent's element, marked as the skill requires
    spec.write_text(_spec_with_agent_def(spec.read_text()))
    again = _tool("generate_skeleton")(root=str(pkg), bundle="pkg", functions=["Counter.incr"],
                                       module="CountSlice", write=True)
    assert again["revisit"] == [] and again["pending_revisits"] == []
    first = json.loads(mp.read_text())
    assert set(first["Count"]) == {"pkg.mod.Counter.incr"}
    # the code moves: the next regen lists the revisit and the mapping keeps the old digest
    (pkg / "pkg" / "mod.py").write_text(MOD.replace("self.val = v + 1", "self.val = v + 1  # counted"))
    third = _tool("generate_skeleton")(root=str(pkg), bundle="pkg", functions=["Counter.incr"],
                                       module="CountSlice", write=True)
    assert third["pending_revisits"] == ["Count: pkg.mod.Counter.incr changed"]
    assert json.loads(mp.read_text()) == first
    with pytest.raises(Refusal, match="Count: pkg.mod.Counter.incr changed"):
        require_no_pending_revisits(spec, build_index(pkg))
    # updating the element and regenerating clears the gate
    spec.write_text(spec.read_text().replace('"idle"', '"busy"'))
    fourth = _tool("generate_skeleton")(root=str(pkg), bundle="pkg", functions=["Counter.incr"],
                                        module="CountSlice", write=True)
    assert fourth["pending_revisits"] == []
    assert json.loads(mp.read_text()) != first
    require_no_pending_revisits(spec, build_index(pkg))


def test_skeleton_write_refuses_a_corrupt_store_before_it_writes_anything(pkg):
    """A store nothing can read is a refusal **body**, and it is read before the write.

    The regen used to rewrite the spec, record its snapshot and only then fold the store in, so the
    refusal came out of the tool as an exception with the tree already changed: the spec was this
    regen's output beside a mapping that described the one before it, and every later regen refused
    with nothing saying which file to repair or remove."""
    out = _tool("generate_skeleton")(root=str(pkg), bundle="pkg", functions=["Counter.incr"],
                                     module="CountSlice", write=True)
    spec = Path(out["path"])
    mapping = spec.parent / "mapping.json"
    before, mapping_before = spec.read_text(), mapping.read_text()
    (spec.parent / "revisits.json").write_text("{oops\n")
    refused = _tool("generate_skeleton")(root=str(pkg), bundle="pkg", functions=["Counter.incr"],
                                         module="CountSlice", write=True)
    assert refused["refused"] == "RegenRefused", refused
    assert "repair it, or remove it" in refused["reason"], refused["reason"]
    assert spec.read_text() == before, "the spec was rewritten over a store nothing can read"
    assert mapping.read_text() == mapping_before, "the mapping was rewritten beside an unwritten spec"
    assert (spec.parent / "revisits.json").read_text() == "{oops\n", "the store was overwritten"
    (spec.parent / "revisits.json").unlink()
    again = _tool("generate_skeleton")(root=str(pkg), bundle="pkg", functions=["Counter.incr"],
                                       module="CountSlice", write=True)
    assert again.get("refused") is None and again["pending_revisits"] == [], "the wall stayed up"
