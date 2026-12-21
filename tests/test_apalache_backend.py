"""Apalache second backend: CInit generation, ITF parsing and attribution,
fetch/availability, escalation and reconciliation (no network: a fake
``apalache-mc`` script stands in for the binary everywhere)."""

import json
import os
import stat
import subprocess
import sys
import tarfile
import types
from pathlib import Path

import pytest

from deixon_engine.checker import apalache as ap
from deixon_engine.checker.process import ProcessResult
from deixon_engine.checker.tlc import TLCRun
from deixon_engine.errors import BackendUnavailable, SpecError
from deixon_engine.tla.cfg import TlcConfig, load_cfg
from deixon_engine.tla.text import load_module

FIX = Path(__file__).resolve().parent / "fixtures" / "apalache"

ITF_TWO_STATES = {
    "states": [
        {"pc": {"#map": [[1, "idle"], [2, "idle"]]}, "x": {"#bigint": "0"}},
        {"pc": {"#map": [[1, "done"], [2, "idle"]]}, "x": {"#bigint": "1"}},
    ]
}

FAKE_APALACHE = """#!/bin/sh
# Canned Apalache: $APALACHE_FAKE_MODE selects clean|violated|error.
out=""
for a in "$@"; do case "$a" in --out-dir=*) out="${a#--out-dir=}";; esac; done
mode="${APALACHE_FAKE_MODE:-clean}"
if [ "$mode" = "violated" ]; then
  mkdir -p "$out/run1"
  cp "$APALACHE_FAKE_ITF" "$out/run1/violation1.itf.json"
  echo "State 1: state invariant 0 violated."
  echo "Checker has found an error"
  echo "EXITCODE: ERROR (12)"
  exit 12
fi
if [ "$mode" = "error" ]; then
  echo "Counter.tla:1:1: type input error: Expected a type annotation E@0"
  echo "EXITCODE: ERROR (120)"
  exit 120
fi
echo "The outcome is: NoError"
echo "Checker reports no error up to computation length 10"
echo "EXITCODE: OK"
exit 0
"""


@pytest.fixture
def fake_bin(tmp_path, monkeypatch):
    b = tmp_path / "bin" / "apalache-mc"
    b.parent.mkdir(parents=True)
    b.write_text(FAKE_APALACHE)
    b.chmod(b.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    monkeypatch.setenv("APALACHE_MC", str(b))
    z = tmp_path / "zbin" / "z3"
    z.parent.mkdir(parents=True)
    z.write_text("#!/bin/sh\nexit 0\n")
    z.chmod(z.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    monkeypatch.setenv("PATH", str(z.parent) + os.pathsep + os.environ.get("PATH", ""))
    itf = tmp_path / "viol.itf.json"
    itf.write_text(json.dumps(ITF_TWO_STATES))
    monkeypatch.setenv("APALACHE_FAKE_ITF", str(itf))
    monkeypatch.setenv("APALACHE_FAKE_MODE", "clean")
    return b


@pytest.fixture
def mod():
    return load_module(FIX / "TwoCounter.tla")


def _timeout_run():
    return TLCRun("timeout", None, 124, None, None, None, (), None, {}, False,
                  "TLC was stopped by the timeout",
                  ProcessResult(124, "", "", True, 300.0))


def test_cinit_from_cfg_assigns_bound_constants():
    conf = TlcConfig(constants={"Max": "3", "N": "1..2"})
    assert ap.cinit_from_cfg(conf) == "CInitAuto == Max = 3 /\\ N = 1..2"
    assert ap.cinit_from_cfg(conf, name="C") == "C == Max = 3 /\\ N = 1..2"
    assert ap.cinit_from_cfg(TlcConfig()) is None


def test_annotation_tripwire():
    assert ap.has_apalache_annotations((FIX / "TwoCounter.tla").read_text())
    assert not ap.has_apalache_annotations((FIX / "TwoCounterPlain.tla").read_text())


def test_init_next_of_prefers_cfg_lines(mod):
    assert ap.init_next_of(mod, TlcConfig(init="I", next="N")) == ("I", "N")
    assert ap.init_next_of(mod, load_cfg(FIX / "TwoCounter.cfg")) == ("Init", "Next")
    assert ap.init_next_of(mod, TlcConfig(specification="Nope")) is None


def test_render_itf_value_shapes():
    assert ap.render_itf_value({"#bigint": "3"}) == "3"
    assert ap.render_itf_value("idle") == '"idle"'
    assert ap.render_itf_value(True) == "TRUE"
    assert ap.render_itf_value({"#map": [[{"#bigint": "1"}, "a"], [{"#bigint": "2"}, "b"]]}) == '<<"a", "b">>'
    assert ap.render_itf_value({"#map": [["k", {"#bigint": "1"}]]}) == '["k" |-> 1]'
    with pytest.raises(SpecError, match="unknown shape"):
        ap.render_itf_value({"#set": [1]})


def test_itf_to_trace_attributes_thread_and_action(mod, tmp_path):
    p = tmp_path / "v.itf.json"
    p.write_text(json.dumps(ITF_TWO_STATES))
    trace = ap.itf_to_trace(p, mod)
    assert [(s.action, s.args) for s in trace] == [("Init", ()), ("Inc", ("1",))]
    assert trace[1].values["x"] == "1"


def test_itf_to_trace_refuses_specs_without_pc(mod, tmp_path):
    p = tmp_path / "v.itf.json"
    p.write_text(json.dumps(ITF_TWO_STATES))
    with pytest.raises(SpecError, match="needs a per-thread"):
        ap.itf_to_trace(p, mod, pc_var="nosuch")


def test_itf_to_trace_refuses_multi_movers(mod, tmp_path):
    both = {"states": [
        {"pc": {"#map": [[1, "idle"], [2, "idle"]]}, "x": {"#bigint": "0"}},
        {"pc": {"#map": [[1, "done"], [2, "done"]]}, "x": {"#bigint": "2"}},
    ]}
    p = tmp_path / "v.itf.json"
    p.write_text(json.dumps(both))
    with pytest.raises(SpecError, match="changed the pc of"):
        ap.itf_to_trace(p, mod)


def _generated_db_pod_instance_lines(tmp_path):
    """The Db/Pod INSTANCE lines the generator emits today (WITH renames)."""
    from test_platform_prefix_db_pod import DBIZ

    from deixon_engine.deploy.model import DeploymentModel, Value
    from deixon_engine.index.python import build_index  # noqa: PLC0415 (fixture-local, like siblings)
    from deixon_engine.skeleton.tla import generate
    root = tmp_path / "ap"
    (root / "apkg").mkdir(parents=True)
    (root / "apkg" / "__init__.py").write_text("")
    (root / "apkg" / "biz.py").write_text(DBIZ)
    m = DeploymentModel("apkg", "default")
    m.values["db_isolation"] = Value("read_committed", "a test", "answered")
    m.values["failure"] = Value("pod-kill during deploy", "a test", "answered")
    sk = generate(build_index(str(root)), ("apkg",), m, module="Shop",
                  functions=["apkg.biz.Ledger.record"]).text
    db = next(l for l in sk.splitlines() if l.startswith("Db == INSTANCE"))
    pod = next(l for l in sk.splitlines() if l.startswith("Pod == INSTANCE"))
    assert "db <- Db_db" in db and "up <- Pod_up" in pod
    return db, pod


def test_itf_to_trace_attributes_renamed_platform_writes(tmp_path):
    # No Apalache binary is installed here: this feeds itf_to_trace the ITF
    # trace shape directly (states with pc + variables); the binary only writes it.
    from deixon_engine.layout import platform_dir
    db_line, pod_line = _generated_db_pod_instance_lines(tmp_path)
    spec = tmp_path / "ShopDbPod.tla"
    spec.write_text(
        "---------------- MODULE ShopDbPod ----------------\n"
        "EXTENDS Naturals\n\n"
        "CONSTANTS DbKeys, DbVals, Threads, Instances, MaxCrashes\n\n"
        "VARIABLES Db_db, Db_valid, Db_rowlock, Pod_up, Pod_crashes, pc\n\n"
        f"{db_line}\n{pod_line}\n\n"
        'Put(t) == Db!DbWrite(t, "k", 1) /\\ pc\' = [pc EXCEPT ![t] = "wrote"]\n'
        'Crash(i) == Pod!PodCrash(i) /\\ pc\' = [pc EXCEPT ![i] = "crashed"]\n'
        "====\n")

    def st(pc1, dbv, up):
        return {"pc": {"#map": [[1, pc1]]},
                "Db_db": {"#map": [["k", {"#bigint": str(dbv)}]]},
                "Db_valid": {"#bigint": "0"},
                "Db_rowlock": {"#bigint": "0"},
                "Pod_up": {"#map": [[{"#bigint": "1"}, up]]},
                "Pod_crashes": {"#bigint": "0"}}
    itf = {"states": [st("idle", 0, True), st("wrote", 1, True), st("crashed", 1, False)]}
    p = tmp_path / "v.itf.json"
    p.write_text(json.dumps(itf))
    trace = ap.itf_to_trace(p, load_module(spec), libdirs=[platform_dir()])
    assert [(s.action, s.args) for s in trace] == [("Init", ()), ("Put", ("1",)), ("Crash", ("1",))]


class _FakeDef:
    def __init__(self, body):
        self.body = body


class _FakeMod:
    def __init__(self, bodies):
        self.definitions = {n: _FakeDef(b) for n, b in bodies.items()}


def test_attribute_matches_unique_frame():
    mod = _FakeMod({"Inc": "x' = x + 1 /\\ pc' = 1", "Done": "UNCHANGED vars"})
    assert ap._attribute(mod, "1", {"x"}, "pc") == "Inc"


def test_attribute_refuses_ambiguity_and_no_match():
    mod = _FakeMod({"A": "x' = 1", "B": "x' = 2"})
    with pytest.raises(SpecError, match="matches .*A.*B"):
        ap._attribute(mod, "1", {"x"}, "pc")
    with pytest.raises(SpecError, match="matches no action frame"):
        ap._attribute(mod, "1", {"zzz"}, "pc")


def test_stage_for_apalache_copies_neighbours_and_appends_cinit(mod, tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / "Ngb.tla").write_text("---- MODULE Ngb ----\n====\n")
    (lib / "notes.txt").write_text("not a spec")
    stage = tmp_path / "stage"
    stage.mkdir()
    (stage / "TwoCounter.tla").write_text("---- MODULE TwoCounter ----\n====\n")
    assert ap.stage_for_apalache(stage, mod, load_cfg(FIX / "TwoCounter.cfg"), [lib],
                                 invs=["TypeOK", "Small"]) == "CInitAuto"
    assert (stage / "Ngb.tla").is_file() and not (stage / "notes.txt").exists()
    staged_text = (stage / "TwoCounter.tla").read_text()
    assert "CInitAuto == Max = 3" in staged_text
    assert "InvConjAuto == TypeOK /\\ Small" in staged_text, staged_text
    assert ap.conjunction(["TypeOK", "Small"]) == "InvConjAuto"


def test_stage_for_apalache_defines_conjunction_without_constants(tmp_path):
    """2+ invariants stage ``InvConjAuto`` even when the cfg declares no constants
    (no CInitAuto to add) -- the inductive queries reference it by name."""
    m = types.SimpleNamespace(definitions={}, text="---- MODULE M ----\n====\n",
                              path=tmp_path / "M.tla", name="M")
    conf = TlcConfig(invariants=["TypeOK", "Small"])
    assert ap.stage_for_apalache(tmp_path, m, conf, [], invs=conf.invariants) is None
    assert "InvConjAuto == TypeOK /\\ Small" in (tmp_path / "M.tla").read_text()
    assert "CInitAuto" not in (tmp_path / "M.tla").read_text()


def test_stage_for_apalache_refuses_collisions_and_missing_terminator(tmp_path):
    import types
    m = types.SimpleNamespace(definitions={"CInitAuto": _FakeDef("TRUE")}, text="---- MODULE M ----\n====\n",
                              path=tmp_path / "M.tla", name="M")
    with pytest.raises(SpecError, match="already defines CInitAuto"):
        ap.stage_for_apalache(tmp_path, m, TlcConfig(constants={"N": "1"}), [])
    m3 = types.SimpleNamespace(definitions={"InvConjAuto": _FakeDef("TRUE")}, text="---- MODULE M ----\n====\n",
                               path=tmp_path / "M.tla", name="M")
    with pytest.raises(SpecError, match="already defines InvConjAuto"):
        ap.stage_for_apalache(tmp_path, m3, TlcConfig(constants={"N": "1"}), [], invs=["A", "B"])
    m2 = types.SimpleNamespace(definitions={}, text="no terminator here", path=tmp_path / "M.tla", name="M")
    with pytest.raises(SpecError, match="no module terminator"):
        ap.stage_for_apalache(tmp_path, m2, TlcConfig(constants={"N": "1"}), [])


def test_z3_probe_prefers_override_then_path(monkeypatch, tmp_path, fake_bin):
    assert ap.z3().endswith("z3")
    monkeypatch.setenv("DEIXON_Z3", str(tmp_path / "zbin" / "z3"))
    assert ap.z3() == str(tmp_path / "zbin" / "z3")
    monkeypatch.setenv("DEIXON_Z3", str(tmp_path / "missing"))
    with pytest.raises(BackendUnavailable, match="DEIXON_Z3"):
        ap.z3()


def test_z3_missing_is_backend_unavailable(monkeypatch, tmp_path):
    monkeypatch.delenv("DEIXON_Z3", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(BackendUnavailable, match="needs the z3"):
        ap.z3()


def _fake_tgz(path: Path, with_binary: bool = True):
    import io
    with tarfile.open(path, "w:gz") as tf:
        if with_binary:
            data = b"#!/bin/sh\necho fake\n"
            info = tarfile.TarInfo("apalache-9.9/bin/apalache-mc")
            info.size, info.mode = len(data), 0o755
            tf.addfile(info, io.BytesIO(data))


def test_resolve_apalache_prefers_override(monkeypatch, tmp_path, fake_bin):
    from deixon_engine.tools import fetch
    assert fetch.resolve_apalache() == tmp_path / "bin" / "apalache-mc"
    monkeypatch.setenv("APALACHE_MC", str(tmp_path / "missing"))
    with pytest.raises(BackendUnavailable, match="APALACHE_MC"):
        fetch.resolve_apalache()


def test_resolve_apalache_extracts_verified_archive(monkeypatch, tmp_path):
    import hashlib
    from deixon_engine.tools import fetch
    tgz = tmp_path / "up" / "apalache.tgz"
    tgz.parent.mkdir(parents=True)
    _fake_tgz(tgz)
    sha = hashlib.sha256(tgz.read_bytes()).hexdigest()
    monkeypatch.setattr(fetch, "manifest",
                        lambda: {"apalache.tgz": {"url": tgz.as_uri(), "sha256": sha, "version": "t"}})
    monkeypatch.delenv("APALACHE_MC", raising=False)
    cache = tmp_path / "cache"
    monkeypatch.setattr(fetch, "cache_dir", lambda: cache)
    binary = fetch.resolve_apalache()
    assert binary == cache / "apalache" / "apalache-9.9" / "bin" / "apalache-mc"
    assert binary.is_file()
    assert fetch.resolve_apalache() == binary  # cached extraction reused


def test_resolve_apalache_refuses_archive_without_binary(monkeypatch, tmp_path):
    import hashlib
    from deixon_engine.tools import fetch
    tgz = tmp_path / "up" / "apalache.tgz"
    tgz.parent.mkdir(parents=True)
    _fake_tgz(tgz, with_binary=False)
    sha = hashlib.sha256(tgz.read_bytes()).hexdigest()
    monkeypatch.setattr(fetch, "manifest",
                        lambda: {"apalache.tgz": {"url": tgz.as_uri(), "sha256": sha, "version": "t"}})
    monkeypatch.delenv("APALACHE_MC", raising=False)
    monkeypatch.setattr(fetch, "cache_dir", lambda: tmp_path / "cache")
    with pytest.raises(BackendUnavailable, match="without an executable"):
        fetch.resolve_apalache()


def test_run_apalache_clean_and_violated(mod, tmp_path, fake_bin, monkeypatch):
    import shutil
    work = tmp_path / "w"
    work.mkdir()
    shutil.copyfile(FIX / "TwoCounter.tla", work / "TwoCounter.tla")
    monkeypatch.setenv("APALACHE_FAKE_MODE", "clean")
    clean = ap.run_apalache(work / "TwoCounter.tla", mod, init="Init", next="Next", inv="Small",
                            cinit="CInitAuto", length=10, timeout=60)
    assert (clean.outcome, clean.violated, clean.trace) == ("clean", None, ())
    monkeypatch.setenv("APALACHE_FAKE_MODE", "violated")
    bad = ap.run_apalache(work / "TwoCounter.tla", mod, init="Init", next="Next", inv="Small",
                          cinit="CInitAuto", length=10, timeout=60)
    assert (bad.outcome, bad.violated) == ("violated", "Small")
    assert [(s.action, s.args) for s in bad.trace] == [("Init", ()), ("Inc", ("1",))]


def test_run_apalache_maps_tool_errors(monkeypatch, tmp_path, fake_bin, mod):
    import shutil
    work = tmp_path / "w"
    work.mkdir()
    shutil.copyfile(FIX / "TwoCounter.tla", work / "TwoCounter.tla")
    monkeypatch.setenv("APALACHE_FAKE_MODE", "error")
    run = ap.run_apalache(work / "TwoCounter.tla", mod, init="Init", next="Next", inv="Small",
                          cinit="CInitAuto", length=10, timeout=60)
    assert run.outcome == "error" and "type input error" in run.message


def test_run_apalache_missing_backend_is_backend_unavailable(mod, tmp_path, monkeypatch):
    monkeypatch.setenv("APALACHE_MC", str(tmp_path / "missing"))
    with pytest.raises(BackendUnavailable):
        ap.run_apalache(tmp_path / "M.tla", mod, init="I", next="N", inv="V",
                        cinit=None, length=10, timeout=60)


def _patch_tlc_timeout(monkeypatch):
    import deixon_engine.gates as gates
    monkeypatch.setattr(gates, "run_tlc", lambda *a, **k: _timeout_run())


def test_escalation_adopts_apalache_violation(monkeypatch, tmp_path, fake_bin):
    import shutil
    from deixon_engine.gates import check_tla
    _patch_tlc_timeout(monkeypatch)
    monkeypatch.setenv("APALACHE_FAKE_MODE", "violated")
    work = tmp_path / "w"
    work.mkdir()
    shutil.copyfile(FIX / "TwoCounter.tla", work / "TwoCounter.tla")
    shutil.copyfile(FIX / "TwoCounter.cfg", work / "TwoCounter.cfg")
    v, run = check_tla(work / "TwoCounter.tla", work / "TwoCounter.cfg",
                       profile="none", neighbours={})
    assert (v.tool, v.outcome, v.violated) == ("apalache", "violated", "TypeOK")
    assert v.bounds["length"] == "10"
    assert [(s.action, s.args) for s in run.trace] == [("Init", ()), ("Inc", ("1",))]


def test_escalation_keeps_timeout_on_apalache_clean(monkeypatch, tmp_path, fake_bin):
    import shutil
    from deixon_engine.gates import check_tla
    _patch_tlc_timeout(monkeypatch)
    monkeypatch.setenv("APALACHE_FAKE_MODE", "clean")
    work = tmp_path / "w"
    work.mkdir()
    shutil.copyfile(FIX / "TwoCounter.tla", work / "TwoCounter.tla")
    shutil.copyfile(FIX / "TwoCounter.cfg", work / "TwoCounter.cfg")
    v, _ = check_tla(work / "TwoCounter.tla", work / "TwoCounter.cfg",
                     profile="none", neighbours={})
    assert v.tool == "tlc" and v.outcome == "timeout"
    assert "no error to depth 10" in v.detail
    assert any("no error to depth 10" in a for a in v.artefacts)


def test_escalation_stays_silent_without_annotations(monkeypatch, tmp_path):
    import shutil
    import deixon_engine.checker.apalache as apmod
    from deixon_engine.gates import check_tla

    def _boom(*a, **k):
        raise AssertionError("apalache invoked without annotations")
    _patch_tlc_timeout(monkeypatch)
    monkeypatch.setattr(apmod, "run_apalache", _boom)
    work = tmp_path / "w"
    work.mkdir()
    shutil.copyfile(FIX / "TwoCounterPlain.tla", work / "TwoCounterPlain.tla")
    shutil.copyfile(FIX / "TwoCounterPlain.cfg", work / "TwoCounterPlain.cfg")
    v, _ = check_tla(work / "TwoCounterPlain.tla", work / "TwoCounterPlain.cfg",
                     profile="none", neighbours={})
    assert (v.tool, v.outcome) == ("tlc", "timeout")
    assert "apalache" not in v.detail


def test_escalation_notes_missing_backend(monkeypatch, tmp_path):
    import shutil
    from deixon_engine.gates import check_tla
    _patch_tlc_timeout(monkeypatch)
    monkeypatch.setenv("APALACHE_MC", str(tmp_path / "missing"))
    monkeypatch.delenv("DEIXON_Z3", raising=False)
    work = tmp_path / "w"
    work.mkdir()
    shutil.copyfile(FIX / "TwoCounter.tla", work / "TwoCounter.tla")
    shutil.copyfile(FIX / "TwoCounter.cfg", work / "TwoCounter.cfg")
    v, _ = check_tla(work / "TwoCounter.tla", work / "TwoCounter.cfg",
                     profile="none", neighbours={})
    assert v.outcome == "timeout" and "apalache unavailable" in v.detail


def test_explicit_backend_refuses_unannotated_specs(tmp_path):
    import shutil
    from deixon_engine.gates import check_tla
    work = tmp_path / "w"
    work.mkdir()
    shutil.copyfile(FIX / "TwoCounterPlain.tla", work / "TwoCounterPlain.tla")
    shutil.copyfile(FIX / "TwoCounterPlain.cfg", work / "TwoCounterPlain.cfg")
    with pytest.raises(SpecError, match="no Snowcat type annotations"):
        check_tla(work / "TwoCounterPlain.tla", work / "TwoCounterPlain.cfg",
                  profile="none", neighbours={}, backend="apalache")


def test_explicit_backend_marks_bounded_holds_unrefuted(monkeypatch, tmp_path, fake_bin):
    import shutil
    from deixon_engine.gates import check_tla
    # The fake answers NoError to every query, inductive ones included, so the clean
    # verdict is graded inductive and carries no length bound; the bounded wording and
    # the `length` bound are pinned where the inductive check does not pass
    # (tests/test_inductive_label.py).
    monkeypatch.setenv("APALACHE_FAKE_MODE", "clean")
    work = tmp_path / "w"
    work.mkdir()
    shutil.copyfile(FIX / "TwoCounter.tla", work / "TwoCounter.tla")
    shutil.copyfile(FIX / "TwoCounter.cfg", work / "TwoCounter.cfg")
    v, _ = check_tla(work / "TwoCounter.tla", work / "TwoCounter.cfg",
                     profile="none", neighbours={}, backend="apalache")
    assert (v.tool, v.outcome) == ("apalache", "clean")
    assert v.grade == "inductive" and "inductive check passed" in v.detail
    assert "length" not in v.bounds
    assert tuple(v.unrefuted) == ("TypeOK", "Small")


def test_check_tla_rejects_unknown_backend():
    from deixon_engine.gates import check_tla
    with pytest.raises(ValueError, match="backend must be"):
        check_tla("M.tla", "M.cfg", profile="none", neighbours={}, backend="bogus")


def test_itf_to_trace_expands_instance_frames(tmp_path):
    (tmp_path / "MiniDb.tla").write_text(
        "---- MODULE MiniDb ----\nEXTENDS Naturals\nVARIABLES v\nPut(n) == v' = n\n====\n")
    (tmp_path / "Main.tla").write_text(
        "---- MODULE Main ----\nEXTENDS Naturals\nVARIABLES pc, v\n"
        "D == INSTANCE MiniDb\n"
        "Step(t) == /\\ pc[t] = \"a\"\n /\\ D!Put(1)\n /\\ pc' = [pc EXCEPT ![t] = \"b\"]\n====\n")
    itf = {"states": [
        {"pc": {"#map": [[1, "a"]]}, "v": {"#bigint": "0"}},
        {"pc": {"#map": [[1, "b"]]}, "v": {"#bigint": "1"}},
    ]}
    p = tmp_path / "v.itf.json"
    p.write_text(json.dumps(itf))
    trace = ap.itf_to_trace(p, load_module(tmp_path / "Main.tla"), libdirs=[tmp_path])
    assert [(s.action, s.args) for s in trace] == [("Init", ()), ("Step", ("1",))]


def test_module_check_refuses_unknown_backend(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.mcp.server import build_server
    note_stateless(str(tmp_path), "backend tests run outside a run")
    fn = build_server(prerequisite_problems=[])._tool_manager._tools["module_check"].fn
    out = fn(root=str(tmp_path), bundle="b", module="M", cfg="C", backend="bogus")
    assert out["refused"] == "Refusal" and "backend must be" in out["reason"]


# ---------------------------------------------------------------- rule 12: mutation replay

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()

MUTATIONS = {
    "escalation-adopts-a-clean-grade": (
        "gates.py",
        '    if averdict.outcome == "violated":\n'
        '        return averdict, arun\n',
        '    if averdict.outcome in ("violated", "clean"):  # mutation: a clean Apalache grade is adopted too\n'
        '        return averdict, arun\n',
        "test_escalation_keeps_timeout_on_apalache_clean",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"escalation-adopts-a-clean-grade"}
    assert len(MUTATIONS) == 1
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        source = (ROOT / "src" / "deixon_engine" / rel).read_text(encoding="utf-8")
        assert source.count(old) == 1, f"{name}: anchor matches {source.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times: {old!r}"
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir()
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = f"{mutant}:{ROOT / 'shims' / 'python'}"
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """Each row fails its named test; an unpatched copy passes it."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _mutant(tmp_path / "control", {})
    for control_name in sorted({row[3] for row in MUTATIONS.values()}):
        healthy = _pytest(control_name, control)
        print(f"\n[mutation] control -> {control_name}: {_summary(healthy.stdout)}")
        assert healthy.returncode == 0, (
            f"the harness fails the control without any mutation: {_summary(healthy.stdout)}\n"
            f"{healthy.stdout[-3000:]}\n{healthy.stderr[-2000:]}")
    assert survived == [], survived
