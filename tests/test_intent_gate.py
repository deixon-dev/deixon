"""The intent declaration gate (dilution F9).

``gate_change`` refuses an intent with no ``refine_intent`` run on record for its current content.
An edit re-opens the gate until re-refined; recording the person's yes (``accept_intent_item``) or
reformatting whitespace does not, because the content key covers the kind, the prose and each item's
id and text only. The pre-push hook sees the refusal as a warning line, never a hard stop.
"""

import json
from pathlib import Path

import pytest

from deixon_engine.refine.intent import IntentUnrefined, intent_key, require_refined
from test_mcp_triage import _gate_files


@pytest.fixture(scope="module")
def tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


def _refine(tools, root, intent):
    return tools["refine_intent"].fn(root=str(root), intent_path=str(intent))


def _gate(tools, args):
    return tools["gate_change"].fn(**args)


def _rewrite(intent: Path, mutate) -> dict:
    rec = json.loads(intent.read_text())
    mutate(rec)
    intent.write_text(json.dumps(rec))
    return rec


def test_gate_change_refuses_an_intent_with_no_refine_run_on_record(tmp_path, tools, admitting_pool):
    args = _gate_files(tmp_path)
    out = _gate(tools, args)
    assert out["refused"] == "IntentUnrefined", out
    assert "refine_intent" in out["reason"], out


def test_gate_change_proceeds_after_refine_intent_even_when_not_done(tmp_path, tools, admitting_pool):
    args = _gate_files(tmp_path)
    refined = _refine(tools, args["root"], args["intent_path"])
    assert refined["done"] is False      # no model: the checker kinds never ran, yet the run counts
    out = _gate(tools, args)
    assert out["verdict"] == "PASS", out


def test_an_edit_to_an_items_text_reopens_the_gate(tmp_path, tools, admitting_pool):
    args = _gate_files(tmp_path)
    _refine(tools, args["root"], args["intent_path"])
    assert _gate(tools, args)["verdict"] == "PASS"
    _rewrite(Path(args["intent_path"]), lambda rec: rec["items"][0].update(text="two holders"))
    out = _gate(tools, args)
    assert out["refused"] == "IntentUnrefined", out


def test_a_kind_flip_reopens_the_gate(tmp_path, tools, admitting_pool):
    args = _gate_files(tmp_path)
    _refine(tools, args["root"], args["intent_path"])
    assert _gate(tools, args)["verdict"] == "PASS"
    _rewrite(Path(args["intent_path"]), lambda rec: rec.update(kind="bugfix"))
    out = _gate(tools, args)
    assert out["refused"] == "IntentUnrefined", out


def test_recording_an_acceptance_does_not_reopen_the_gate(tmp_path, tools, admitting_pool):
    args = _gate_files(tmp_path)
    _refine(tools, args["root"], args["intent_path"])
    assert _gate(tools, args)["verdict"] == "PASS"
    # what accept_intent_item writes: status plus the acceptance record (an agent-marked one, as in
    # the G2 hatch: the gate then BLOCKs on the missing person's yes, but it is not unrefined).
    _rewrite(Path(args["intent_path"]),
             lambda rec: rec["items"][0].update(status="accepted-ungrounded",
                                               acceptance={"by": "agent", "date": "2026-11-15"}))
    out = _gate(tools, args)
    assert "refused" not in out, out


def test_a_whitespace_only_reformat_does_not_reopen_the_gate(tmp_path, tools, admitting_pool):
    args = _gate_files(tmp_path)
    _refine(tools, args["root"], args["intent_path"])
    assert _gate(tools, args)["verdict"] == "PASS"
    rec = json.loads(Path(args["intent_path"]).read_text())
    rec["prose"] = "  add   worker\n"
    rec["items"][0]["text"] = "\tone\tholder  "
    Path(args["intent_path"]).write_text(json.dumps(rec, indent=4, sort_keys=True) + "\n")
    out = _gate(tools, args)
    assert out["verdict"] == "PASS", out


def test_the_content_key_ignores_bindings_but_not_wording(tmp_path):
    args = _gate_files(tmp_path)
    before = intent_key(json.loads(Path(args["intent_path"]).read_text()))
    rec = _rewrite(Path(args["intent_path"]),
                   lambda r: (r["items"][0].update(status="accepted-ungrounded", reason="x",
                                                  acceptance={"by": "p", "date": "2026-01-01"},
                                                  properties=[], grounding={"slices": []},
                                                  property={"id": "q"}, requirements="d.md"),
                                r.update(extra_tool_field=1)))
    assert intent_key(rec) == before
    rec["items"][0]["text"] += "!"
    assert intent_key(rec) != before


def test_require_refined_raises_on_an_unrefined_intent(tmp_path):
    """Negative (Rule 2): the checker refuses what the gate converts with _refusal."""
    args = _gate_files(tmp_path)
    with pytest.raises(IntentUnrefined, match="no refine_intent run on record"):
        require_refined(args["root"], args["intent_path"])


def test_require_refined_passes_an_intent_that_will_not_load(tmp_path):
    """An unreadable or invalid intent is the gate's own error (GateError / BLOCK reasons), not
    this gate's: the checker passes it through instead of masking it as unrefined."""
    assert require_refined(tmp_path, tmp_path / "missing.json") == ""
    bad = tmp_path / "bad.json"
    bad.write_text("{nope")
    assert require_refined(tmp_path, bad) == ""


def test_the_hook_warns_on_an_unrefined_intent_in_warn_mode(tmp_path, monkeypatch, capsys):
    from deixon_engine.mcp import headless
    from deixon_engine.survey.gate import main
    monkeypatch.setattr(headless, "call_tool",
                        lambda *a, **k: {"refused": "IntentUnrefined", "reason": "no run on record"})
    base = ["--store", "s", "--baseline", "b", "--root", str(tmp_path), "--diff", "d"]
    assert main([*base, "--mode", "warn"]) == 0
    assert "deixon gate: WARN: no run on record" in capsys.readouterr().err
    assert main([*base, "--mode", "block"]) == 2
    assert "deixon gate: refused: no run on record" in capsys.readouterr().err
