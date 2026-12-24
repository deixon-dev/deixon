"""F17a: a corrupt ``workflow/active.json`` is named by the done-gate, never passed silently.

The marker is corrupt when the file exists but ``load_active`` cannot read a specs-R from it
(bad JSON, or a JSON value without ``module``/``cfg``). The check-in hook keeps its quiet
skip (exit 0); ``workflow_done`` refuses naming the file, on every entry including E3. The
other ``load_active`` callers (binding, elicitations, waivers, archive, drift, carry) keep the
quiet None.
"""

from __future__ import annotations

import importlib
import importlib.util
import itertools
import json
import sys
from pathlib import Path

import pytest

from deixon_engine.refine.begin import record_entry
from deixon_engine.workflow import active
from deixon_engine.workflow.resolution import WorkflowRefused, workflow_done

ENGINE = Path(__file__).resolve().parents[1] / "src" / "deixon_engine"


def _corrupt(root, text="{not json"):
    p = active.path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def _e3(root):
    record_entry(root, "check in a change", "E3", "review-diff")
    return root


def _e1(root):
    record_entry(root, "build a feature", "E1", "refine-requirements")
    return root


# ---------------------------------------------------------------- the probe

def test_active_state_names_absent_active_and_corrupt(tmp_path):
    assert active.active_state(tmp_path) == "absent"
    _corrupt(tmp_path)
    assert active.active_state(tmp_path) == "corrupt"
    _corrupt(tmp_path, json.dumps({"cfg": "x.cfg"}))
    assert active.active_state(tmp_path) == "corrupt"
    _corrupt(tmp_path, json.dumps(["module", "cfg"]))
    assert active.active_state(tmp_path) == "corrupt"
    _corrupt(tmp_path, json.dumps({"module": "m.tla", "cfg": "m.cfg", "requirements": "r.md"}))
    assert active.active_state(tmp_path) == "active"


# ---------------------------------------------------------------- the done-gate refuses (Rule 2)

def test_corrupt_marker_bad_json_refuses_naming_the_file(tmp_path):
    _e1(tmp_path)
    p = _corrupt(tmp_path)
    with pytest.raises(WorkflowRefused, match="repair or remove it") as exc:
        workflow_done(tmp_path)
    assert str(p) in str(exc.value)
    assert "hand off (S2)" not in str(exc.value)


def test_corrupt_marker_without_module_refuses_naming_the_file(tmp_path):
    _e1(tmp_path)
    p = _corrupt(tmp_path, json.dumps({"cfg": "m.cfg", "requirements": "r.md"}))
    with pytest.raises(WorkflowRefused, match="active.json") as exc:
        workflow_done(tmp_path)
    assert str(p) in str(exc.value) and "corrupt" in str(exc.value)


def test_e3_entry_with_corrupt_marker_is_refused_not_done(tmp_path):
    """Finding 1: before F17a this returned done: True (see this branch's first commit)."""
    _e3(tmp_path)
    _corrupt(tmp_path)
    with pytest.raises(WorkflowRefused, match="active.json"):
        workflow_done(tmp_path)


def test_e3_entry_with_corrupt_marker_without_cfg_is_refused(tmp_path):
    _e3(tmp_path)
    _corrupt(tmp_path, json.dumps({"module": "m.tla"}))
    with pytest.raises(WorkflowRefused, match="repair or remove it"):
        workflow_done(tmp_path)


# ---------------------------------------------------------------- absent marker: unchanged

def test_absent_marker_e3_still_completes(tmp_path):
    _e3(tmp_path)
    assert active.active_state(tmp_path) == "absent"
    assert workflow_done(tmp_path)["done"] is True


def test_absent_marker_other_entry_still_asks_for_the_hand_off(tmp_path):
    _e1(tmp_path)
    with pytest.raises(WorkflowRefused, match=r"no active specs-R: hand off \(S2\)"):
        workflow_done(tmp_path)


def test_after_removing_the_corrupt_marker_e3_completes(tmp_path):
    _e3(tmp_path)
    p = _corrupt(tmp_path)
    with pytest.raises(WorkflowRefused):
        workflow_done(tmp_path)
    p.unlink()
    assert workflow_done(tmp_path)["done"] is True


# ---------------------------------------------------------------- the hook: quiet skip kept

def test_hook_drift_with_corrupt_marker_skips_quietly(tmp_path, capsys):
    from deixon_engine.workflow import hook
    _corrupt(tmp_path)
    assert hook._run_drift(str(tmp_path), None, None) is None
    corrupt_out = capsys.readouterr().out
    other = tmp_path / "absent"
    other.mkdir()
    hook._run_drift(str(other), None, None)
    absent_out = capsys.readouterr().out
    assert corrupt_out == absent_out == "deixon drift: no active specs-R; skipped\n"
    assert active.load_active(tmp_path) is None


# ---------------------------------------------------------------- mutation replay

MUTATIONS = {
    "corrupt-refusal-removed": {
        "module": "deixon_engine.workflow.resolution",
        "old": '    if active_state(root) == "corrupt":\n',
        "new": '    if False and active_state(root) == "corrupt":  # mutation: refusal removed\n',
        "test": "test_e3_entry_with_corrupt_marker_is_refused_not_done",
    },
    "probe-reads-corrupt-as-absent": {
        "module": "deixon_engine.workflow.active",
        "old": '    return "active" if load_active(root) is not None else "corrupt"\n',
        "new": '    return "active" if load_active(root) is not None else "absent"  # mutation\n',
        "test": "test_active_state_names_absent_active_and_corrupt",
    },
}

_SERIAL = itertools.count()


def _source(module):
    return Path(importlib.import_module(module).__file__).read_text(encoding="utf-8")


def _load_sibling(module, source, workspace):
    package, _, leaf = module.rpartition(".")
    unique = f"{package}._f17a_mutant_{leaf}_{next(_SERIAL)}"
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


def _probe(name, mod, root):
    """The named test's assertion, driven against ``mod`` (a live or mutant copy)."""
    if name == "corrupt-refusal-removed":
        _e3(root)
        _corrupt(root)
        with pytest.raises(mod.WorkflowRefused, match="active.json"):
            mod.workflow_done(root)
    else:
        _corrupt(root)
        assert mod.active_state(root) == "corrupt"


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"corrupt-refusal-removed", "probe-reads-corrupt-as-absent"}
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
        (tmp_path / "healthy").mkdir()
        _probe(name, healthy, tmp_path / "healthy")
        (tmp_path / "mutant").mkdir()
        with pytest.raises((AssertionError, pytest.fail.Exception)):
            _probe(name, mutant, tmp_path / "mutant")
    finally:
        sys.modules.pop(healthy.__name__, None)
        sys.modules.pop(mutant.__name__, None)
