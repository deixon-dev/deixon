"""Deployment questions on Go trees speak Go (no Python runtime, GIL or event loops)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "go" / "deploy"

pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")


@pytest.fixture(scope="module")
def tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


def _work(tmp_path, *parts):
    """A bypassed tmp copy of a committed fixture (tools need a writable run/bypass)."""
    from deixon_engine.refine.begin import note_stateless
    src = Path(__file__).parent / "fixtures" / "go" / "deploy"
    root = tmp_path / "work" / "_".join(parts)
    shutil.copytree(src.joinpath(*parts), root)
    note_stateless(str(root), "go deploy tests run outside a run")
    return root

def test_go_library_is_asked_go_runtime_and_goroutine_usage(tools, tmp_path):
    out = tools["propose_deployment_model"].fn(root=str(_work(tmp_path, "lib")), service="dlib")
    assert [(q["dimension"], q["question"]) for q in out["questions"]] == [
        ("go_runtime", out["questions"][0]["question"]),
        ("library_usage", out["questions"][1]["question"])]
    assert "goroutines" in out["questions"][1]["question"]
    text = json.dumps(out).lower()
    assert "python_runtime" not in text and "gil" not in text and "event loop" not in text


def test_go_library_reading_names_go_mod_and_no_main():
    from deixon_engine.deploy import infer

    lib = infer.library_reading(FIX / "lib")
    assert lib is not None and "go.mod" in lib["why"] and "no main package" in lib["why"]
    assert infer.library_reading(FIX / "srv") is None


def test_go_server_proposes_with_evidence(tools, tmp_path):
    out = tools["propose_deployment_model"].fn(root=str(_work(tmp_path, "srv")), service="dsrv")
    assert "server" in out
    assert "ListenAndServe" in out["server"]["model"]
    assert "goroutine" in out["server"]["model"]
    assert "exported API" in out["server"].get("note", "")


def test_go_runtime_facts_and_compiled_for(tmp_path):
    import shutil as _shutil

    from deixon_engine.deploy import go_build as gb
    from deixon_engine.deploy import infer as _infer

    root = tmp_path / "srv"
    _shutil.copytree(FIX / "srv", root)
    (root / "Dockerfile").write_text("FROM golang:1.23\nCOPY . .\nRUN go build ./...\n")
    facts = gb.go_runtime_facts(root, skip=_infer._SKIP, example_dir=_infer._example_dir,
                                profile=lambda rel: None)
    assert ("go_runtime", "1.23", "Dockerfile#FROM golang:1.23") in [f[1] for f in facts]
    assert gb.compiled_for(root, skip=_infer._SKIP, example_dir=_infer._example_dir) == ("1.22", "go.mod")


def test_f1_on_go_is_the_skip_verdict(tools, tmp_path):
    lib = _work(tmp_path, "lib")
    out = tools["option_checklist"].fn(root=str(lib))
    assert out["options"] == [] and "F1 is not asked on Go trees" in out["verdict"]
    assert "F1 is not asked on Go trees" in out["question"]["question"]
    prop = tools["propose_deployment_model"].fn(root=str(lib), service="dlib")
    assert "F1 is not asked on Go trees" in prop["first_look_questions"]["F1"]["question"]


def test_f2_groups_go_sharing_by_exported_struct(tools, tmp_path):
    from deixon_engine.refine.begin import note_stateless
    confirm = tmp_path / "confirm"
    shutil.copytree(Path(__file__).parent / "fixtures" / "go" / "confirm", confirm)
    note_stateless(str(confirm), "go deploy tests run outside a run")
    out = tools["usage_questions"].fn(root=str(confirm))
    objs = {o["object"]: o for o in out["objects"]}
    assert "Counter" in objs and objs["Counter"]["covers"] == ["Q1"]
    subs = [q["subject"] for q in objs["Counter"]["questions"]]
    assert subs == ["usage:Counter", "lifecycle:Counter"]
    assert "goroutines" in objs["Counter"]["questions"][0]["text"]
    assert "event loop" not in __import__("json").dumps(out)


def test_f4_lists_exported_wait_ops_with_go_guesses(tools, tmp_path):
    out = tools["temporal_questions"].fn(root=str(_work(tmp_path, "lib")))
    ops = {o["op"]: o for o in out["F4"]["operations"]}
    assert "Pool.Close" in ops and ops["Pool.Close"]["subject"] == "progress:Pool.Close"
    assert "goroutines" in ops["Pool.Close"]["best_guess"]
    assert "Take" not in "".join(ops) and "NewPool" not in "".join(ops)


def test_f5_guesses_hostile_peer_on_a_listener(tools, tmp_path):
    out = tools["temporal_questions"].fn(root=str(_work(tmp_path, "srv")))
    fails = {f["kind"]: f for f in out["F5"]["failures"]}
    assert fails["hostile_peer"]["best_guess"] == "yes"
    assert "main.go" in fails["hostile_peer"].get("at", "")
    assert fails["process_restart"]["best_guess"] == "no"


def test_go_skeleton_consumes_progress_answers():
    from deixon_engine.index.go import go_inputs
    from deixon_engine.skeleton.tla import generate

    idx = go_inputs(str(FIX / "lib")).index
    temporal = {"progress:Pool.Close": {"answer": {"expects_return": True, "within_s": None},
                                        "elicitation": {"action": "accept", "client": "test"}}}
    sk = generate(idx, idx.bundles[0], functions=["Pool.Close", "Pool.Take"], module="CloseSlice",
                  temporal=temporal)
    assert "Fairness" in sk.text and "F4: callers expect Close to return" in sk.text


def test_go_runtime_answer_is_recorded(tmp_path):
    import shutil as _shutil

    from deixon_engine.deploy.model import DeploymentModel
    from deixon_engine.deploy.store import DeploymentStore

    root = tmp_path / "lib"
    _shutil.copytree(FIX / "lib", root)
    store = DeploymentStore(root)
    store.save_proposal(DeploymentModel.library("dlib", root))
    store.record_answer("dlib", "library", "go_runtime", "1.22", via="elicitation",
                        elicitation={"action": "accept", "request_id": "t1", "client": "test"})
    assert store.load("dlib", "library").get("go_runtime") == "1.22"
