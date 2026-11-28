"""ND: deployment questions on Node trees speak Node (no Python runtime, GIL or event loops)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "node" / "deploy"


@pytest.fixture(scope="module")
def tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


@pytest.fixture(autouse=True)
def _cache_off(monkeypatch):
    monkeypatch.setenv("DX_NODE_CACHE", "0")


def _work(tmp_path, *parts):
    """A bypassed tmp copy of a committed fixture (tools need a writable run/bypass)."""
    import shutil

    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "work" / "_".join(parts)
    shutil.copytree(Path(__file__).parent / "fixtures" / "node" / "deploy" / Path(*parts), root)
    note_stateless(str(root), "node deploy tests run outside a run")
    return root

def test_node_library_is_asked_node_runtime_and_worker_usage(tools, tmp_path):
    out = tools["propose_deployment_model"].fn(root=str(_work(tmp_path, "lib")), service="dlib")
    assert [(q["dimension"], q["question"]) for q in out["questions"]] == [
        ("node_runtime", out["questions"][0]["question"]),
        ("library_usage", out["questions"][1]["question"])]
    assert "worker threads" in out["questions"][1]["question"]
    text = json.dumps(out).lower()
    assert "python_runtime" not in text and "gil" not in text
    # F4's best guess names the Node loop ("the main thread's event loop"); the asked questions never do.
    assert "event loop" not in json.dumps(out["questions"]).lower()


def test_node_library_reading_names_packages_and_runtime_floor():
    from deixon_engine.deploy import infer
    from deixon_engine.deploy import node_build as nb
    lib = nb.node_library_reading(FIX / "lib", skip=infer._SKIP, example_dir=infer._example_dir,
                                  deployment_fact=False, procfile=None, noted_extra=[])
    assert lib is not None and "package.json" in lib["why"]
    assert nb.node_library_reading(FIX / "srv", skip=infer._SKIP, example_dir=infer._example_dir,
                                   deployment_fact=False, procfile=None, noted_extra=[]) is None
    assert nb.engines_for(FIX / "lib", skip=infer._SKIP, example_dir=infer._example_dir) == \
        (">=20", "package.json")


def test_node_server_model_reads_entry_and_loop(tools, tmp_path):
    out = tools["propose_deployment_model"].fn(root=str(_work(tmp_path, "srv")), service="dsrv")
    model = out["server"]["model"]
    assert "starts one server process" in model and "server.listen(" in model
    assert "one Node process" in model and "the event loop is one thread" in model


def test_f1_is_skipped_on_node_with_a_verdict(tools, tmp_path):
    out = tools["option_checklist"].fn(root=str(_work(tmp_path, "lib")))
    from deixon_engine.deploy.options import NODE_F1_VERDICT
    assert out["options"] == [] and out["verdict"] == NODE_F1_VERDICT


def test_node_families_group_public_objects():
    from deixon_engine.deploy.node_usage import node_families
    fams = node_families(FIX / "lib")
    assert list(fams) == ["src.index.Pool"]
    fam = fams["src.index.Pool"]
    assert fam["entries"] == ["src.index.Pool.close", "src.index.createPool"]
    assert fam["close_methods"] == ["src.index.Pool.close"]
    assert fam["exported"] is True and fam["file"] == "src/index.js"
    assert "src.index.Pool.close" in fam["user_reach"]()
    assert "src.index.createPool" not in fam["user_reach"]()


def test_usage_questions_runs_empty_on_node(tools, tmp_path):
    out = tools["usage_questions"].fn(root=str(_work(tmp_path, "lib")))
    assert out["objects"] == [] and out["residual"] == []


def test_node_runtime_records_recorded_only():
    from deixon_engine.deploy import model as m
    assert m.question("node_runtime", lang="node").startswith("Which Node.js runtime")
    assert m.question("library_usage", lang="node") == m.NODE_QUESTIONS["library_usage"]
    assert m.question("library_usage", lang="go") == m.GO_QUESTIONS["library_usage"]
    assert "event loop" in m.question("library_usage", lang="python")


def _temporal_tree(tmp_path, monkeypatch, name="temporal"):
    import shutil
    monkeypatch.setenv("DX_NODE_CACHE", "0")
    root = tmp_path / name
    shutil.copytree(FIX / name, root)
    return str(root)


def test_node_progress_candidates_are_exported_waits_and_enders(tmp_path, monkeypatch):
    from deixon_engine.deploy.temporal import progress_candidates
    from deixon_engine.index.node import node_inputs
    got = node_inputs(_temporal_tree(tmp_path, monkeypatch))
    assert got.index.modules["src"].exported == ["Pool", "createPool"]
    cands = progress_candidates(got.index)
    assert [(c["op"], c["why"]) for c in cands] == [
        ("src.index.Pool.close", "close: a call that waits for, or ends, work"),
        ("src.index.Pool.destroy", "destroy: a call that waits for, or ends, work")]
    assert all("event loop" in c["best_guess"] for c in cands)
    assert all(c["subject"] == f"progress:{c['op']}" for c in cands)


def test_node_failure_guesses_read_node_signals(tmp_path, monkeypatch):
    import shutil
    from deixon_engine.deploy.temporal import failure_guesses
    from deixon_engine.index.node import node_inputs
    root = _temporal_tree(tmp_path, monkeypatch)
    guesses = failure_guesses(node_inputs(root).index)
    assert guesses["hostile_peer"] == {"best_guess": "yes", "because": "the code listens for connections",
                                       "at": "src/index.js:12"}
    assert guesses["sigterm"] == {"best_guess": "drain", "because": "the code handles signals",
                                  "at": "src/index.js:14"}
    for kind in ("worker_kill", "conn_drop", "partition", "peer_restart", "process_restart"):
        assert guesses[kind]["best_guess"] == "no"
    wroot = tmp_path / "workers"
    shutil.copytree(FIX.parent / "workers", wroot)
    wguesses = failure_guesses(node_inputs(str(wroot)).index)
    assert wguesses["worker_kill"]["best_guess"] == "yes"
    assert wguesses["worker_kill"]["at"].endswith("main.js:1")


def test_node_tla_consumes_progress_and_failure_answers(tmp_path, monkeypatch):
    from deixon_engine.index.node import node_inputs
    from deixon_engine.skeleton.tla import generate
    got = node_inputs(_temporal_tree(tmp_path, monkeypatch))
    kw = dict(facts=got.facts, functions=["src.index.Pool.close"], module="TmpClose")
    base = generate(got.index, ("src",), **kw)
    assert "Fairness" not in base.text and "WorkerCrash" not in base.text
    ans = generate(got.index, ("src",), temporal={
        "progress:src.index.Pool.close": {"answer": {"expects_return": True, "within_s": None}},
        "failure:worker_kill": {"answer": True}}, **kw)
    assert "Fairness == " in ans.text and "WF_vars" in ans.text
    assert "WorkerCrash(w) == FALSE" in ans.text


def test_temporal_questions_runs_on_node_trees(tools, tmp_path, monkeypatch):
    from deixon_engine.refine.begin import note_stateless
    root = _temporal_tree(tmp_path, monkeypatch)
    note_stateless(root, "node deploy tests run outside a run")
    out = tools["temporal_questions"].fn(root=root)
    assert [c["op"] for c in out["F4"]["operations"]] == ["src.index.Pool.close", "src.index.Pool.destroy"]
    by_kind = {f["kind"]: f for f in out["F5"]["failures"]}
    assert by_kind["hostile_peer"]["best_guess"] == "yes"
    assert by_kind["worker_kill"]["best_guess"] == "no"
