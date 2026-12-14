"""The revisit gate: checking a spec whose code moved is refused.

A regen that finds code changed under an ``@origin agent`` element reports it
under ``revisit`` and records it in ``revisits.json`` beside the spec, where it
stands until the element is really edited (or the code drifted back) and the
spec regenerated. ``require_no_pending_revisits`` refuses the check while
entries stand — or while the mapping's digests drift, even with no regen in
between. No Java runs here: every refusal lands before any checker starts.
"""

import hashlib
import json
import shutil
from pathlib import Path

import pytest

from thread_mutations import Mutation, measure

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


def _tree_state(root: Path) -> dict[str, tuple[int, int, str]]:
    """Every file under ``root``, with its mtime in nanoseconds, its size, and a digest of its bytes.

    The three together are what a write can be seen by, and each one covers a case the others miss. Content
    alone cannot see a regen that rewrote a spec with the bytes it already held, and a snapshot rewritten
    beside it says nothing in its bytes about when it arrived. ``(mtime, size)`` alone cannot see a rewrite
    of the same length that lands inside one clock tick -- the digest can, so it is taken beside them; the
    fixture trees here are a handful of small files, so hashing them costs less than the regen under test.

    **The limit, stated rather than implied:** a write that puts back the *identical bytes* within one mtime
    tick leaves nothing in this snapshot to see -- not the digest (same bytes), not the size (same length),
    not the mtime (same tick). Only a write whose content or length differs, or whose mtime is observable,
    is caught; the pin is a stat-and-hash snapshot, not a record of every write syscall."""
    out: dict[str, tuple[int, int, str]] = {}
    for f in sorted(root.rglob("*")):
        if not f.is_file():
            continue
        st = f.stat()
        out[str(f.relative_to(root))] = (
            st.st_mtime_ns, st.st_size, hashlib.sha256(f.read_bytes()).hexdigest())
    return out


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
    tree_before = _tree_state(pkg)      # the corrupt store is part of the tree the refusal must leave alone
    refused = _tool("generate_skeleton")(root=str(pkg), bundle="pkg", functions=["Counter.incr"],
                                         module="CountSlice", write=True)
    assert refused["refused"] == "RegenRefused", refused
    assert "repair it, or remove it" in refused["reason"], refused["reason"]
    assert spec.read_text() == before, "the spec was rewritten over a store nothing can read"
    assert mapping.read_text() == mapping_before, "the mapping was rewritten beside an unwritten spec"
    # The bytes above are the same either way: the merge of unchanged code produces the text the spec
    # already held, so a regen that wrote first and refused after leaves them untouched. What a write
    # always moves is the file's mtime, and the snapshot beside it. The assertion below cannot pass
    # unless the store is read before the first write.
    after = _tree_state(pkg)
    rewritten = sorted(k for k in set(after) | set(tree_before) if after.get(k) != tree_before.get(k))
    assert not rewritten, ("the refused regen wrote before it refused: " + ", ".join(rewritten) +
                           " changed (mtime or size) under a store nothing can read")
    assert (spec.parent / "revisits.json").read_text() == "{oops\n", "the store was overwritten"
    (spec.parent / "revisits.json").unlink()
    again = _tool("generate_skeleton")(root=str(pkg), bundle="pkg", functions=["Counter.incr"],
                                       module="CountSlice", write=True)
    assert again.get("refused") is None and again["pending_revisits"] == [], "the wall stayed up"


# ---------------------------------------------------------------------------------- rule 12: the replay row
#
# The pre-read's own row. Dropping the ``pending_revisits`` call before the write leaves the tool answering the
# same ``RegenRefused`` body, so no assertion on the *answer* can redden the test above: what changes is the
# tree, the spec and its snapshot written first. The row is measured on that, and it names the test it reddens.

_PRE_READ = """            try:
                pending_revisits(path)
            except Refusal as exc:
                return _refusal(exc)
"""


def _pkg_at(root: Path) -> Path:
    """The repository the probe regenerates: one package, one module, nothing to run."""
    (root / "pkg").mkdir(parents=True, exist_ok=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "mod.py").write_text(MOD)
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "the pre-read row drives one regen outside a run")
    return root


def _probe_pre_read_dropped(module, ctx) -> None:
    """One corrupt-store regen through ``module``'s own ``generate_skeleton``: it refuses, writes nothing."""
    root = _pkg_at(ctx.root)
    fn = module.build_server(prerequisite_problems=[])._tool_manager._tools["generate_skeleton"].fn
    args = dict(root=str(root), bundle="pkg", functions=["Counter.incr"], module="CountSlice", write=True)
    spec = Path(fn(**args)["path"])
    (spec.parent / "revisits.json").write_text("{oops\n")
    before = _tree_state(root)
    refused = fn(**args)
    assert refused.get("refused") == "RegenRefused", refused
    after = _tree_state(root)
    rewritten = sorted(k for k in set(after) | set(before) if after.get(k) != before.get(k))
    assert not rewritten, f"the regen wrote before it refused: {', '.join(rewritten)} changed"


GENERATE_SKELETON_PRE_READ_DROPPED = Mutation(
    name="generate-skeleton-pre-read-dropped",
    target="server",
    old=_PRE_READ,
    new="            pass                             # the fail-open branch: the store is read after the write\n",
    test="test_skeleton_write_refuses_a_corrupt_store_before_it_writes_anything",
    probe=_probe_pre_read_dropped,
    note="the answer is the same ``RegenRefused`` body either way, so the row is measured on the tree",
)


def test_dropping_the_pre_read_reddens_the_corrupt_store_test(tmp_path):
    """Rule 12's replay: with the pre-read gone, the strengthened test above fails on a rewritten spec.

    The row patches this build's ``mcp/server.py``, so the probe drives the regen the tool really serves. What
    it reddens is the tree state -- the same body comes back either way, which is why the content assertions
    alone let the dropped pre-read through."""
    verdict = measure(GENERATE_SKELETON_PRE_READ_DROPPED, tmp_path / "mutation", {})
    assert verdict.bit, verdict.detail
