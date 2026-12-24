"""The answers file as it stood when the run began. NFR is frozen; scenarios are audited.

Mechanism:
1. begin_run records the file's hash once; a later begin_run keeps the first record (fresh re-freezes only with
   the person's elicited yes, and freeze itself never replaces);
2. NFR: the file the run began with answers; a file written or changed later answers nothing, and an answer the
   store recorded from such a file is owed again; with no run start, the file answers nothing;
3. scenarios: acceptance through the file still works, and refine_done lists it, flagged when the file changed;
4. provenance carries the file's hash.
"""

import asyncio
import json

from deixon_engine.deploy.answers import load_answers_file, provenance
from deixon_engine.deploy.model import DeploymentModel
from deixon_engine.deploy.store import DeploymentStore
from deixon_engine.refine import frozen as F
from deixon_engine.refine.nfr import done_reasons
from deixon_engine.refine.requirements import load_requirements  # noqa: F401  (the gates read it)
from deixon_engine.layout import state_path

HEAD = 'decided_by: {client: person, by: person, at: "2026-11-15"}\n'


def _file(root, body=""):
    p = state_path(root, "answers.yaml")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(HEAD + body)
    return p


def _dims_body(dims, value="none"):
    return ("deployment:\n  profile: default\n  service: system\n  dimensions: {"
            + ", ".join(f'{d}: "{value}"' for d in dims) + "}\n")


def _greenfield(root):
    DeploymentStore(root).save_proposal(DeploymentModel.greenfield())
    return DeploymentModel.greenfield().dimensions()


def test_freeze_records_once_and_a_later_freeze_keeps_it(tmp_path):
    _file(tmp_path, "")
    first = F.freeze(tmp_path)
    assert first["sha256"] == F.file_sha(tmp_path)
    _file(tmp_path, "scenarios:\n  accepted: [abc]\n")
    assert F.freeze(tmp_path) == first and F.record(tmp_path) == first
    assert not F.file_counts(tmp_path)


def test_no_file_at_the_start_is_recorded_as_none(tmp_path):
    rec = F.freeze(tmp_path)
    assert rec["sha256"] is None
    _file(tmp_path, "")
    assert not F.file_counts(tmp_path)


def test_nfr_counts_the_file_the_run_began_with(tmp_path):
    dims = _greenfield(tmp_path)
    _file(tmp_path, _dims_body(dims))
    F.freeze(tmp_path)
    assert done_reasons(tmp_path) == []


def test_nfr_ignores_a_file_written_after_the_run_began(tmp_path):
    dims = _greenfield(tmp_path)
    F.freeze(tmp_path)                                     # the run begins with no file
    _file(tmp_path, _dims_body(dims, "deferred: not decided"))
    assert len(done_reasons(tmp_path)) == len(dims)


def test_nfr_ignores_a_file_changed_after_the_run_began(tmp_path):
    dims = _greenfield(tmp_path)
    _file(tmp_path, _dims_body(dims[:1]))
    F.freeze(tmp_path)
    assert len(done_reasons(tmp_path)) == len(dims) - 1
    _file(tmp_path, _dims_body(dims, "deferred: not decided"))
    assert len(done_reasons(tmp_path)) == len(dims)        # the changed file answers nothing, the first one too


def test_nfr_with_no_run_start_takes_nothing_from_the_file(tmp_path):
    dims = _greenfield(tmp_path)
    _file(tmp_path, _dims_body(dims))
    assert len(done_reasons(tmp_path)) == len(dims)


def test_an_answer_stored_from_a_later_file_is_owed_again(tmp_path):
    dims = _greenfield(tmp_path)
    F.freeze(tmp_path)
    _file(tmp_path, _dims_body(dims[:1]))
    prov = provenance(load_answers_file(tmp_path, frozen=False))           # stored earlier from this later file
    DeploymentStore(tmp_path).record_answer("system", "default", dims[0], "none", via="answers-file",
                                            elicitation=prov)
    owed = done_reasons(tmp_path)
    assert any(dims[0] in r and "did not begin with" in r for r in owed)


def test_an_elicited_answer_is_not_touched(tmp_path):
    dims = _greenfield(tmp_path)
    F.freeze(tmp_path)
    DeploymentStore(tmp_path).record_answer("system", "default", dims[0], "none", via="elicitation",
                                            elicitation={"action": "accept", "request_id": "r", "client": "c"})
    assert not any(dims[0] in r for r in done_reasons(tmp_path))


def test_provenance_carries_the_files_hash(tmp_path):
    _file(tmp_path, "")
    assert provenance(load_answers_file(tmp_path, frozen=False))["sha256"] == F.file_sha(tmp_path)


def test_late_is_none_without_a_run_start_and_true_for_other_bytes(tmp_path):
    _file(tmp_path, "")
    prov = provenance(load_answers_file(tmp_path, frozen=False))
    assert F.late(tmp_path, prov) is None
    F.freeze(tmp_path)
    assert F.late(tmp_path, prov) is False
    assert F.late(tmp_path, {**prov, "sha256": "other"}) is True


# --- through the tools -------------------------------------------------------------------------------------------

COUNTER = r"""---- MODULE Counter ----
EXTENDS Naturals
VARIABLES n

Init == n = 0

\* @req R1
Inc == /\ n < 2
       /\ n' = n + 1

\* @saturation
Stay == /\ n = 2
        /\ UNCHANGED n

\* @inputs none: the count is held here
Next == Inc \/ Stay
Spec == Init /\ [][Next]_n

\* @req R1
TypeOK == n \in 0..2
====
"""


def _tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


def test_begin_run_freezes_and_refine_done_lists_file_acceptances(tmp_path):
    from deixon_engine.refine.scenarios import export_scenarios
    tools = _tools()

    class Ctx:                                             # a client with no elicitation channel
        class session:
            client_capabilities = None
            can_send_request = False
    asyncio.run(tools["begin_run"].fn(str(tmp_path), ctx=Ctx()))
    assert F.record(tmp_path) == {"sha256": None, "at": F.record(tmp_path)["at"], "source": "begin_run"}
    (tmp_path / "Counter.tla").write_text(COUNTER)
    (tmp_path / "Counter.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\n")
    (tmp_path / "req.md").write_text("R1. The counter counts to two.\n")
    digests = [s.digest() for s in export_scenarios(tmp_path / "Counter.tla", tmp_path / "Counter.cfg")]
    _file(tmp_path, "scenarios:\n  accepted: [" + ", ".join(digests) + "]\n")     # transcribed mid-run
    out = asyncio.run(tools["accept_scenarios"].fn(str(tmp_path), str(tmp_path / "Counter.tla"),
                                                   str(tmp_path / "Counter.cfg"), ctx=None))
    assert out["unaccepted"] == []                         # the 2026-11-09 channel still works
    done = tools["refine_done"].fn(str(tmp_path), str(tmp_path / "Counter.tla"), str(tmp_path / "Counter.cfg"),
                                  str(tmp_path / "req.md"))
    listed = done["accepted_via_answers_file"]
    assert [x["scenario"] for x in listed] == [s for s in out["accepted_via_file"]]
    assert all(x["after_run_began"] is True and x["client"] == "person" for x in listed)
    json.dumps(done)


def test_a_signed_envelope_still_answers_nfr_with_no_run_start(tmp_path, monkeypatch):
    # The freeze is about the answers file only: a pinned driver envelope at the same profile still answers (the
    # first build of the freeze dropped it with the file; tests/test_done_gate_profile.py caught it under a corrected profile).
    from deixon_engine.driver.envelope import canonical, envelope_path, validate_payload
    from deixon_engine.driver.keys import keygen, sign_bytes
    dims = _greenfield(tmp_path)
    priv, pub = keygen()
    monkeypatch.setenv("DEIXON_DRIVER_PUBKEY", f"k:{pub}")
    payload = validate_payload({"driver": {"id": "requirements-bot"}, "answers": {"deployment": {
        "profile": "default", "service": "system", "dimensions": {d: "none" for d in dims}}}})
    p = envelope_path(tmp_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"payload": payload, "signature": sign_bytes(priv, canonical(payload)), "key_id": "k"}))
    assert F.record(tmp_path) is None and done_reasons(tmp_path) == []
