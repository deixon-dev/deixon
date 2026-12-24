"""F17b: ``check_grounding`` records each ``@grounded`` target's content, and the done-gates
list ``stale-context`` when a grounded interface is re-published or a golden re-approved.

Fixture: the feat-grounded feature staged as in ``test_workflow_grounding`` (a published
``CounterI`` interface, a golden store accepting ``Cap``), tagged ``@grounded CounterI:Inc``.
"""

from __future__ import annotations

import importlib
import importlib.util
import itertools
import json
import sys
from pathlib import Path

import pytest

from deixon_engine.workflow import grounding
from deixon_engine.workflow.grounding import GroundingRefused, check_grounding, stale_context

sys.path.insert(0, str(Path(__file__).parent))
from test_workflow_grounding import _stage, _tag  # noqa: E402


def _iface(root):
    return root / ".deixon" / "interfaces" / "counter" / "CounterI.tla"


def _ground(root, home, *, golden=False):
    _tag(home, "\\* @grounded CounterI:Inc\n\\* @grounded golden:Cap" if golden else
         "\\* @grounded CounterI:Inc")
    return check_grounding(root, "counter-feat", home / "FeatureCheck.tla", home / "FeatureCheck.cfg",
                           store=home / "golden.json", requirements=home / "requirements.md")


def _regrounded(root, home):
    return check_grounding(root, "counter-feat", home / "FeatureCheck.tla", home / "FeatureCheck.cfg",
                           store=home / "golden.json", requirements=home / "requirements.md")


def _republish(root):
    p = _iface(root)
    p.write_text(p.read_text().replace("====", "Extra == TRUE\n====", 1))


@pytest.fixture
def grounded(tmp_path):
    root, home = _stage(tmp_path)
    _ground(root, home)
    return root, home


def test_interface_republished_after_grounding_is_stale_context(grounded):
    root, home = grounded
    assert stale_context(root, home / "requirements.md") == []
    _republish(root)
    reasons = stale_context(root, home / "requirements.md")
    assert len(reasons) == 1 and reasons[0].startswith("stale-context: CounterI:Inc changed")
    assert "re-published" in reasons[0] and "re-run check_grounding" in reasons[0]


def test_unedited_interface_gives_no_reason(grounded):
    root, home = grounded
    assert stale_context(root, home / "requirements.md", home / "FeatureCheck.tla") == []


def test_whitespace_only_reformat_gives_no_reason(grounded):
    root, _home = grounded
    p = _iface(root)
    p.write_text(p.read_text().replace("\n", "\n\n").replace(" == ", "   ==   "))
    assert stale_context(root, _home / "requirements.md") == []


def test_regrounding_after_the_edit_clears_it(grounded):
    root, home = grounded
    _republish(root)
    assert stale_context(root, home / "requirements.md")
    _regrounded(root, home)
    assert stale_context(root, home / "requirements.md") == []


def test_spec_side_record_is_found_by_the_feature_spec(grounded):
    root, home = grounded
    other = home / "other.md"
    other.write_text("# Other\n\nR1. Something else.\n")
    _republish(root)
    assert stale_context(root, other) == []
    assert [r.split(" changed")[0] for r in stale_context(root, other, home / "FeatureCheck.tla")] \
        == ["stale-context: CounterI:Inc"]


def test_unpublished_interface_is_stale_as_no_longer_resolving(grounded):
    root, home = grounded
    _iface(root).unlink()
    (r,) = stale_context(root, home / "requirements.md")
    assert "no longer resolves" in r


def test_golden_reapproved_is_stale_and_store_reformat_is_not(tmp_path):
    root, home = _stage(tmp_path)
    _ground(root, home, golden=True)
    store = home / "golden.json"
    data = json.loads(store.read_text())
    store.write_text(json.dumps(data, indent=4))                    # formatting only
    assert stale_context(root, home / "requirements.md") == []
    data["properties"][0]["verdict_at_approve"] = "holds-again"     # re-approved
    store.write_text(json.dumps(data))
    (r,) = stale_context(root, home / "requirements.md")
    assert r.startswith("stale-context: golden:Cap changed") and "re-approved" in r


def test_a_refused_check_grounding_writes_no_record(tmp_path):
    root, home = _stage(tmp_path)
    _tag(home, "\\* @grounded CounterI:Nope")
    with pytest.raises(GroundingRefused):
        check_grounding(root, "counter-feat", home / "FeatureCheck.tla", home / "FeatureCheck.cfg",
                        store=home / "golden.json", requirements=home / "requirements.md")
    assert not grounding._grounded_store(root).exists()


def test_no_record_gives_no_reason(tmp_path):
    root, home = _stage(tmp_path)
    assert stale_context(root, home / "requirements.md", home / "FeatureCheck.tla") == []


# ---------------------------------------------------------------- the gates (F4 parity)

class _Body:
    """A done-gate tool's body without its run-pool wrapper (``_needs_run`` opens a pooled run
    dir, which a full host refuses with PoolBusy/VolumeTooFull; the reasons are the body's)."""

    def __init__(self, tool):
        import inspect
        self.fn = inspect.unwrap(tool.fn)


def _tools():
    from deixon_engine.mcp.server import build_server
    return {k: _Body(t) for k, t in build_server(prerequisite_problems=[])._tool_manager._tools.items()
            if k in ("refine_done", "done_check")}


def test_parity_tla_reasons_equals_refine_done_on_the_stale_fixture(grounded):
    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.refine.done import tla_reasons
    root, home = grounded
    note_stateless(str(root), "done-gate tests run outside a run")
    _republish(root)
    args = (str(root), str(home / "FeatureCheck.tla"), str(home / "FeatureCheck.cfg"),
            str(home / "requirements.md"))
    out = _tools()["refine_done"].fn(*args)
    stale = [r for r in out["reasons"] if r.startswith("stale-context:")]
    assert len(stale) == 1 and out["done"] is False
    assert tla_reasons(*args) == out["reasons"]


def test_done_check_lists_stale_context(grounded):
    from deixon_engine.refine.begin import note_stateless
    root, home = grounded
    note_stateless(str(root), "done-gate tests run outside a run")
    _republish(root)
    out = _tools()["done_check"].fn(str(home / "model.als"), str(home / "requirements.md"), str(root))
    assert any(r.startswith("stale-context: CounterI:Inc") for r in out["reasons"]), out


# ---------------------------------------------------------------- mutation replay

MUTATIONS = {
    "stale-compare-removed": {
        "module": "deixon_engine.workflow.grounding",
        "old": '        elif path != e.get("path") or digest != e.get("sha"):\n',
        "new": '        elif False:  # mutation: the digest is never compared\n',
        "test": "test_interface_republished_after_grounding_is_stale_context",
    },
    "record-never-written": {
        "module": "deixon_engine.workflow.grounding",
        "old": "    _record_grounded(root, keys, targets, Path(store) if store is not None else None)\n",
        "new": "    pass  # mutation: check_grounding records nothing\n",
        "test": "test_interface_republished_after_grounding_is_stale_context",
    },
    "tla-reasons-drops-stale": {
        "module": "deixon_engine.refine.done",
        "old": "        stale_context(root, requirements, module)\n",
        "new": "        []  # mutation: the hand-off gate drops stale context\n",
        "test": "test_parity_tla_reasons_equals_refine_done_on_the_stale_fixture",
    },
}

_SERIAL = itertools.count()


def _source(module):
    return Path(importlib.import_module(module).__file__).read_text(encoding="utf-8")


def _load_sibling(module, source, workspace):
    package, _, leaf = module.rpartition(".")
    unique = f"{package}._f17b_mutant_{leaf}_{next(_SERIAL)}"
    workspace.mkdir(parents=True, exist_ok=True)
    path = workspace / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(unique, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[unique] = mod
    try:
        spec.loader.exec_module(mod)
    finally:
        path.unlink(missing_ok=True)
    return mod


def _probe(name, mod, tmp):
    """The named test's assertion, driven against ``mod`` (a live or mutant copy)."""
    root, home = _stage(tmp)
    _tag(home)
    req = home / "requirements.md"
    if name == "tla-reasons-drops-stale":
        check_grounding(root, "counter-feat", home / "FeatureCheck.tla", home / "FeatureCheck.cfg",
                        store=home / "golden.json", requirements=req)
        _republish(root)
        got = mod.tla_reasons(root, home / "FeatureCheck.tla", home / "FeatureCheck.cfg", req)
        assert any(r.startswith("stale-context:") for r in got), got
        return
    mod.check_grounding(root, "counter-feat", home / "FeatureCheck.tla", home / "FeatureCheck.cfg",
                        store=home / "golden.json", requirements=req)
    _republish(root)
    assert len(mod.stale_context(root, req)) == 1


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"stale-compare-removed", "record-never-written", "tla-reasons-drops-stale"}
    for name, row in MUTATIONS.items():
        assert _source(row["module"]).count(row["old"]) == 1, name
        assert row["new"] != row["old"], name
        assert callable(globals().get(row["test"])), (name, row["test"])


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_mutation_row_bites(name, tmp_path):
    row = MUTATIONS[name]
    source = _source(row["module"])
    healthy = _load_sibling(row["module"], source, tmp_path / "mods")
    mutant = _load_sibling(row["module"], source.replace(row["old"], row["new"], 1), tmp_path / "mods")
    try:
        _probe(name, healthy, tmp_path / "healthy")
        with pytest.raises(AssertionError):
            _probe(name, mutant, tmp_path / "mutant")
    finally:
        sys.modules.pop(healthy.__name__, None)
        sys.modules.pop(mutant.__name__, None)
