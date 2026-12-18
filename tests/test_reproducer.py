"""T5: the reproducer outline — a human-runnable recipe from a model trace, never a runtime claim."""

from __future__ import annotations

import importlib
import importlib.util
import itertools
import json
import sys
from pathlib import Path

import pytest

from deixon_engine import reproducer as RP
from deixon_engine.diagnostics import IssueRefused, bundle as B, github as G, redact as R
from deixon_engine.repro import FindingLog

CONF = {
    "id": "abc123", "subject": "Counter", "violated": "NoLostUpdate", "runtime": "python",
    "schedule": [["t1", "read"], ["t2", "write"], ["t1", "write"]],
    "locations": {"read": {"file": "pkg/c.py", "line": 12, "function": "Counter.get", "source": "x"},
                  "write": {"file": "pkg/c.py", "line": 20, "function": "Counter.inc", "source": "y"}},
    "variables": [{"name": "n", "kind": "python-state", "tags": ["Counter.n"], "checked": []},
                  {"name": "pc", "kind": "program-counter", "tags": [], "checked": []}],
    "assumptions": ["threads share one Counter"], "not_checked": [], "uncertain": [],
    "depends_on": [], "kind": "race", "kind_reason": "needs a switch",
    "copies": 1, "runs": 5, "minimal_bounds": {"Limit": 2},
}


def test_fixture_trace_names_exact_entry_schedule_and_observable():
    o = RP.build(CONF)
    assert o.entry == "Counter.get, Counter.inc"
    assert [st["thread"] for st in o.schedule] == ["t1", "t2", "t1"]
    assert [st["step"] for st in o.schedule] == ["read", "write", "write"]
    assert o.schedule[0]["location"] == "pkg/c.py:12 (Counter.get)"
    assert o.schedule[1]["location"] == "pkg/c.py:20 (Counter.inc)"
    assert o.observable == "NoLostUpdate"
    assert o.inputs["threads"] == ["t1", "t2"]
    assert o.inputs["copies"] == 1 and o.inputs["runs"] == 5 and o.inputs["bounds"] == {"Limit": 2}
    assert o.preconditions == ["threads share one Counter"]


def test_no_fabricated_runtime_claim():
    o = RP.build(CONF)
    assert o.not_run is True
    text = o.render()
    assert RP.NOT_RUN in text
    assert "runtime_executed" not in text
    assert "executed" not in text.lower().replace("not executed", "")
    # the skeleton is a NOT EXECUTED sketch, never a test that can go red
    assert o.test_skeleton_language == "python"
    assert "NOT EXECUTED" in o.test_skeleton and "skip(" in o.test_skeleton


def test_renderer_emits_sections_in_order():
    text = RP.build(CONF).render()
    assert text.startswith("Reproducer outline")
    order = [
        "entry: Counter.get, Counter.inc",
        "preconditions:",
        "schedule (exact interleaving from the model trace):",
        "1. t1: read  @ pkg/c.py:12 (Counter.get)",
        "inputs/configuration:",
        "expected observable: NoLostUpdate",
        RP.NOT_RUN,
        "minimal test skeleton (NOT EXECUTED):",
    ]
    positions = [text.index(marker) for marker in order]
    assert positions == sorted(positions), f"render order is not the plan's: {text}"


def test_entry_none_honest_path_with_no_schedule_or_no_locations():
    # no schedule recorded: honest none, never an invented entry
    o = RP.build({})
    assert o.entry == "none" and o.entry_none_reason
    assert "entry: none" in o.render() and o.entry_none_reason in o.render()
    # a schedule whose steps were never bound to code locations is also entry: none
    o2 = RP.build({"schedule": [["t1", "read"], ["t2", "write"]]})
    assert o2.entry == "none" and "no code entry point" in o2.entry_none_reason


def test_entry_none_requires_a_reason():
    assert RP.validate(RP.entry_none("")) == ["entry 'none' needs a reason "
                                              "(the honest no-isolated-repro path)"]
    assert RP.validate(RP.entry_none("crash in unrelated code")) == []
    assert RP.validate(RP.build(CONF)) == []


def test_bundle_export_includes_the_reproducer_outline(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    out = B.collect_bundle(str(root), "tla_check", "boom", reproducer_outline=RP.build(CONF).to_dict())
    mf = B.load_manifest(out["bundle"])
    assert mf["reproducer_outline"]["entry"] == "Counter.get, Counter.inc"
    assert mf["reproducer_outline"]["not_run"] is True
    sheet = B.review_sheet(out["bundle"])
    assert sheet["reproducer_outline"]["entry"] == "Counter.get, Counter.inc"


def test_bundle_export_refuses_an_invalid_outline(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    invalid = {"entry": "none", "entry_none_reason": "", "not_run": False}
    with pytest.raises(IssueRefused, match="reproducer outline refused"):
        B.collect_bundle(str(root), "tla_check", "boom", reproducer_outline=invalid)
    assert not (root / ".deixon").exists()


def test_github_body_renders_the_reproducer_outline_redacted(tmp_path):
    root = tmp_path / "proj"
    (root / "src").mkdir(parents=True)
    (root / "src" / "Counter.tla").write_text("---- MODULE Counter ----\n====\n")
    out = B.collect_bundle(str(root), "tla_check", "boom", [str(root / "src" / "Counter.tla")],
                           reproducer_outline=RP.build(CONF).to_dict())
    b = Path(out["bundle"])
    R.redact_bundle(b)
    body = G.render_body(b, None)
    assert "Reproducer outline" in body
    assert RP.NOT_RUN in body
    # project tokens in the outline are redacted like any other manifest text
    assert "Counter.get" not in body and "Counter.inc" not in body


def test_finding_report_attaches_the_outline_and_the_entry_none_path(tmp_path):
    d = tmp_path / ".deixon"
    d.mkdir()
    (tmp_path / "c.py").write_text("x = 1\n")
    with (d / "confirmations.jsonl").open("a") as fh:
        fh.write(json.dumps({**CONF, "verdict": "confirmed", "reasons": [], "runtime": "python"}) + "\n")
    f = FindingLog(tmp_path).report(title="t", status="bug", subject="S", property="P",
                                    catalogue="atomicity", confirmation_id="abc123")
    assert f["reproducer_outline"]["entry"] == "Counter.get, Counter.inc"
    # a schedule-less model-level finding is the honest entry:none path, not an invented entry
    m = FindingLog(tmp_path).report(title="t", status="model-level finding", subject="S", property="P",
                                    catalogue="deadlock")
    assert m["reproducer_outline"]["entry"] == "none" and m["reproducer_outline"]["entry_none_reason"]


# ---------------------------------------------------------------- the mutation row (rule 12)

ROOT = Path(__file__).resolve().parents[1]


def _assert_entry_none_without_reason_refused(module, tmp_path):
    """An ``entry: none`` outline with no reason is refused by the gate; the honest path needs a reason."""
    causes = module.validate(module.entry_none(""))
    assert causes and any("entry 'none' needs a reason" in c for c in causes), (
        "an entry:none outline with no reason was accepted")


def _assert_invalid_outline_refused(bundle_module, tmp_path):
    """An outline with ``not_run`` False and a reasonless ``entry: none`` is refused at collect, not serialized."""
    root = tmp_path / "proj"
    root.mkdir(parents=True)
    invalid = {"entry": "none", "entry_none_reason": "", "not_run": False}
    try:
        bundle_module.collect_bundle(str(root), "tla_check", "boom", reproducer_outline=invalid)
    except IssueRefused as exc:
        assert "reproducer outline refused" in str(exc), f"refused for another reason: {exc}"
        assert not (root / ".deixon").exists()
        return
    raise AssertionError("an invalid reproducer outline was collected and serialized")


MUTATIONS = {
    "reproducer-entry-none-reason-gate": {
        "module": "deixon_engine.reproducer",
        "old": '    if d.get("entry") == "none":\n'
               '        if not str(d.get("entry_none_reason") or "").strip():\n'
               '            causes.append("entry \'none\' needs a reason (the honest no-isolated-repro path)")\n',
        "new": '    if False:   # mutation: an entry:none outline with no reason is accepted\n'
               '        if not str(d.get("entry_none_reason") or "").strip():\n'
               '            causes.append("entry \'none\' needs a reason (the honest no-isolated-repro path)")\n',
        "probe": _assert_entry_none_without_reason_refused,
    },
    "reproducer-outline-collect-gate": {
        "module": "deixon_engine.diagnostics.bundle",
        "old": '    if outline is not None:\n'
               '        causes = RP.validate(outline)\n'
               '        if causes:\n'
               '            raise IssueRefused("reproducer outline refused: " + "; ".join(causes))\n',
        "new": '    if False:   # mutation: an invalid reproducer outline is collected and serialized\n'
               '        causes = RP.validate(outline)\n'
               '        if causes:\n'
               '            raise IssueRefused("reproducer outline refused: " + "; ".join(causes))\n',
        "probe": _assert_invalid_outline_refused,
    },
}

_SERIAL = itertools.count()


def _mutant_module(qualname: str, needle: str, replacement: str, workspace: Path):
    real = Path(importlib.import_module(qualname).__file__)
    source = real.read_text(encoding="utf-8")
    assert source.count(needle) == 1, f"the row patches {qualname} {source.count(needle)} times, not once"
    package, _, leaf = qualname.rpartition(".")
    unique = f"{package}._mutant_{leaf}_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source.replace(needle, replacement, 1), encoding="utf-8")
    spec = importlib.util.spec_from_file_location(unique, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[unique] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(unique, None)
        raise
    finally:
        path.unlink(missing_ok=True)
    return module


def test_every_mutation_row_bites(tmp_path):
    expected = {"reproducer-entry-none-reason-gate", "reproducer-outline-collect-gate"}
    assert set(MUTATIONS) == expected
    for name, row in sorted(MUTATIONS.items()):
        healthy = importlib.import_module(row["module"])
        row["probe"](healthy, tmp_path / name / "healthy")
        mutant = _mutant_module(row["module"], row["old"], row["new"], tmp_path / name)
        try:
            with pytest.raises(AssertionError):
                row["probe"](mutant, tmp_path / name / "mutant")
        finally:
            sys.modules.pop(mutant.__name__, None)
