"""Transcription binding (F8a): answers-file scenario acceptances carry quoted words.

A headless run transcribes the person's in-chat approvals into the answers file's
``scenarios.accepted``. Each entry is ``{digest, quote}`` with the person's quoted words;
``refine_done`` lists the quotes under ``accepted_via_answers_file``. A bare digest entry
still accepts (old files keep working) but holds done with a ``transcription-unquoted``
reason until the quote is filed and ``accept_scenarios`` re-run — the reason IS the
migration path. Envelope and elicitation acceptances owe no quote.
"""

import asyncio
import json
from pathlib import Path

import pytest

from deixon_engine.deploy.answers import AnswersFileError, load_answers_file
from deixon_engine.layout import state_path
from deixon_engine.refine.done import tla_reasons
from deixon_engine.refine.scenarios import ScenarioLog, export_scenarios, transcription_reasons

HEAD = 'decided_by: {client: person, by: person, at: "2026-11-15"}\n'

DOOR = """---- MODULE Door ----
VARIABLES state

Init == state = "shut"

\\* @req R1
Open == /\\ state = "shut"
        /\\ state' = "ajar"

\\* @saturation
Rest == /\\ state \\in {"ajar"}
        /\\ UNCHANGED state

\\* @inputs none: the latch is manual
Next == Open \\/ Rest
Spec == Init /\\ [][Next]_state

\\* @req R1
TypeOK == state \\in {"shut", "ajar"}
====
"""


def _tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


def _file(root, body=""):
    p = state_path(root, "answers.yaml")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(HEAD + body)
    return p


def _door(root: Path):
    (root / "Door.tla").write_text(DOOR)
    (root / "Door.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\n")
    (root / "req.md").write_text("R1. The door opens.\n")
    return str(root / "Door.tla"), str(root / "Door.cfg"), str(root / "req.md")


class _NoChannel:
    class session:
        client_capabilities = None
        can_send_request = False


def _begin(tools, root):
    asyncio.run(tools["begin_run"].fn(str(root), ctx=_NoChannel()))


def _accept(tools, root, mod, cfg):
    return asyncio.run(tools["accept_scenarios"].fn(str(root), mod, cfg, ctx=None))


def _done(tools, root, mod, cfg, req):
    return tools["refine_done"].fn(str(root), mod, cfg, req)


def test_quoted_entry_accepts_and_the_quote_is_listed(tmp_path):
    tools = _tools()
    mod, cfg, req = _door(tmp_path)
    _begin(tools, tmp_path)
    (digest,) = [s.digest() for s in export_scenarios(mod, cfg)]
    _file(tmp_path, f"scenarios:\n  accepted:\n    - digest: {digest}\n      quote: \"shut to ajar looks right\"\n")
    out = _accept(tools, tmp_path, mod, cfg)
    assert out["unaccepted"] == []
    done = _done(tools, tmp_path, mod, cfg, req)
    (listed,) = done["accepted_via_answers_file"]
    assert listed["quote"] == "shut to ajar looks right"
    assert not [r for r in done["reasons"] if r.startswith("transcription-unquoted:")]
    json.dumps(done)


def test_bare_digest_accepts_but_holds_done_until_quoted(tmp_path):
    tools = _tools()
    mod, cfg, req = _door(tmp_path)
    _begin(tools, tmp_path)
    (digest,) = [s.digest() for s in export_scenarios(mod, cfg)]
    _file(tmp_path, f"scenarios:\n  accepted: [{digest}]\n")
    out = _accept(tools, tmp_path, mod, cfg)
    assert out["unaccepted"] == []                        # the old shape still accepts
    done = _done(tools, tmp_path, mod, cfg, req)
    (listed,) = done["accepted_via_answers_file"]
    assert listed["quote"] is None
    (owed,) = [r for r in done["reasons"] if r.startswith("transcription-unquoted:")]
    assert "scenarios.accepted" in owed and "accept_scenarios" in owed
    assert done["done"] is False


def test_a_rerun_files_a_late_quote_and_clears_the_reason(tmp_path):
    tools = _tools()
    mod, cfg, req = _door(tmp_path)
    _begin(tools, tmp_path)
    (s,) = export_scenarios(mod, cfg)
    _file(tmp_path, f"scenarios:\n  accepted: [{s.digest()}]\n")
    assert _accept(tools, tmp_path, mod, cfg)["unaccepted"] == []
    assert any(r.startswith("transcription-unquoted:") for r in
               _done(tools, tmp_path, mod, cfg, req)["reasons"])
    _file(tmp_path, f"scenarios:\n  accepted:\n    - digest: {s.digest()}\n      quote: \"yes, open it\"\n")
    out = _accept(tools, tmp_path, mod, cfg)
    assert out["quoted_via_file"] == [s.id]
    done = _done(tools, tmp_path, mod, cfg, req)
    assert not [r for r in done["reasons"] if r.startswith("transcription-unquoted:")]
    (listed,) = done["accepted_via_answers_file"]         # one row per digest, the quoted one
    assert listed["quote"] == "yes, open it"


def test_tla_reasons_reports_the_same_transcription_reason(tmp_path):
    tools = _tools()
    mod, cfg, req = _door(tmp_path)
    _begin(tools, tmp_path)
    (digest,) = [s.digest() for s in export_scenarios(mod, cfg)]
    _file(tmp_path, f"scenarios:\n  accepted: [{digest}]\n")
    _accept(tools, tmp_path, mod, cfg)
    tool_reasons = [r for r in _done(tools, tmp_path, mod, cfg, req)["reasons"]
                    if r.startswith("transcription-unquoted:")]
    lib_reasons = [r for r in tla_reasons(str(tmp_path), mod, cfg, req)
                   if r.startswith("transcription-unquoted:")]
    assert tool_reasons and tool_reasons == lib_reasons


def test_envelope_and_elicitation_acceptances_owe_no_quote(tmp_path):
    mod, cfg, _ = _door(tmp_path)
    (s,) = export_scenarios(mod, cfg)
    log = ScenarioLog(tmp_path)
    log.accept(s, via="driver-envelope",
               elicitation={"action": "accept", "file": "driver.json", "key_id": "k"})
    log.accept(s, via="elicitation", elicitation={"action": "accept"}, shown=s.plain())
    assert transcription_reasons(tmp_path, [s]) == []


def test_a_stale_acceptance_never_holds_done(tmp_path):
    tools = _tools()
    mod, cfg, _ = _door(tmp_path)
    _begin(tools, tmp_path)
    (digest,) = [s.digest() for s in export_scenarios(mod, cfg)]
    _file(tmp_path, f"scenarios:\n  accepted: [{digest}]\n")
    _accept(tools, tmp_path, mod, cfg)
    (tmp_path / "Door.tla").write_text(DOOR.replace("Open ==", "Unseal ==").replace("Open \\/ Rest", "Unseal \\/ Rest"))
    changed = export_scenarios(mod, cfg)
    assert [s.digest() for s in changed] != [digest]
    assert transcription_reasons(tmp_path, changed) == []
    assert ScenarioLog(tmp_path).unaccepted(changed) != []      # the new text still needs accepting


@pytest.mark.parametrize("entry", [
    "not-a-digest",
    "{digest: 0123456789ab}",                                    # no quote
    "{digest: 0123456789ab, quote: \"  \"}",                     # a blank quote quotes nothing
    "{digest: xyz, quote: \"yes\"}",                             # no digest
    "{quote: \"yes\"}",
    "42",
])
def test_malformed_accepted_entries_are_refused(tmp_path, entry):
    _file(tmp_path, f"scenarios:\n  accepted: [{entry}]\n")
    with pytest.raises(AnswersFileError, match="scenarios.accepted must be"):
        load_answers_file(tmp_path, frozen=False)


def test_quoted_entries_load(tmp_path):
    _file(tmp_path, "scenarios:\n  accepted:\n    - digest: 0123456789ab\n      quote: \"yes\"\n    - 0123456789ab\n")
    af = load_answers_file(tmp_path, frozen=False)
    assert af["scenarios"]["accepted"] == [{"digest": "0123456789ab", "quote": "yes"}, "0123456789ab"]
