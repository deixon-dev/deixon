"""T8: the verify-fix lifecycle — one original finding, one fixed tree, one verdict.

The verify-fix re-check is static-only: it re-runs the static confirmation/check on the
fixed tree and never executes the user's code. The four verdicts are ``fixed-confirmed``,
``still-present``, ``model-changed`` and ``uncertain``; the literal resolution rule is a
computed field (verified = fix merged AND re-checked on main AND fixed-confirmed). An
external observation stays ``external-unverified`` in every outcome, and the tracker
record is local only — nothing is posted or filed.
"""

from __future__ import annotations

import importlib
import importlib.util
import itertools
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from deixon_engine import impact as I
from deixon_engine import provenance as P
from deixon_engine import verify_fix as VF
from deixon_engine.datamodel.model import generate as dm_generate
from deixon_engine.index.python import build_index
from deixon_engine.mcp import server as srv
from deixon_engine.refine.begin import note_stateless
from deixon_engine.skeleton.alloy import generate as sk_generate


def request(root: Path, **overrides) -> VF.FixRequest:
    """One constructed verify-fix request (own names, no third-party text), with a target under ``root``."""
    base = dict(root=str(root), spec="Spec.tla", cfg="Spec.cfg")
    base.update(overrides)
    return VF.FixRequest(**base)


def tree_with_specs(root: Path, spec_text: str = "---- MODULE Spec ----\n====\n",
                    cfg_text: str = "INIT Init\n") -> Path:
    (root / "Spec.tla").write_text(spec_text, encoding="utf-8")
    (root / "Spec.cfg").write_text(cfg_text, encoding="utf-8")
    return root


#: A schedule-carrying confirmation record of the shape ``confirm`` produces, for the reproducer reuse.
CONFIRMATION = {
    "schedule": [("t1", "read"), ("t2", "write")],
    "locations": {"read": {"file": "svc/worker.py", "line": 10, "function": "Worker.run"},
                  "write": {"file": "svc/worker.py", "line": 11, "function": "Worker.run"}},
    "assumptions": ["two threads share one Worker"],
    "minimal_bounds": {"Instances": 2},
    "copies": 2,
    "runs": 1,
    "violated": "NoLostUpdate",
    "failures": ["the counter is overwritten"],
    "runtime": "python",
}


def fixed_check() -> dict:
    """The re-check on the fixed tree: no counterexample, so the original trace no longer reproduces."""
    return {"evidence": P.evidence(level="uncertain"), "verdict": "refuted",
            "confirmation": None, "reasons": ["the model held: no counterexample"]}


def still_check() -> dict:
    """The re-check on the reverted tree: the defect is still statically confirmed."""
    return {"evidence": P.evidence(level="statically-confirmed"), "verdict": "confirmed",
            "confirmation": CONFIRMATION, "reasons": ["each step's writes match the code"]}


# ---------------------------------------------------------------- the fix / no-fix pair

def test_a_fixed_tree_returns_fixed_confirmed_and_verified(tmp_path):
    tree_with_specs(tmp_path)
    v = VF.verify(request(tmp_path, merged=True, on_main=True), check=fixed_check)
    assert v.verdict == "fixed-confirmed"
    assert v.resolution == "verified"
    assert v.evidence["level"] == "uncertain"
    assert any("the fixed tree was read, never executed" in line for line in v.limits)


def test_a_reverted_tree_returns_still_present(tmp_path):
    tree_with_specs(tmp_path)
    v = VF.verify(request(tmp_path, merged=True, on_main=True), check=still_check)
    assert v.verdict == "still-present"
    assert v.resolution == "open"
    assert v.evidence["level"] == "statically-confirmed"
    assert v.reproducer is not None and v.reproducer["entry"] == "Worker.run"


# ---------------------------------------------------------------- model / cfg shape change

def test_a_changed_spec_reports_model_changed_without_re_running_the_check(tmp_path):
    tree_with_specs(tmp_path)
    calls = []

    def check():
        calls.append(1)
        return fixed_check()

    v = VF.verify(request(tmp_path, original_spec_text="---- MODULE Old ----\n====\n"), check=check)
    assert v.verdict == "model-changed"
    assert v.resolution == "open"
    assert calls == []


def test_a_changed_cfg_reports_uncertain_without_re_running_the_check(tmp_path):
    tree_with_specs(tmp_path, cfg_text="INIT Init\n")
    calls = []

    def check():
        calls.append(1)
        return fixed_check()

    v = VF.verify(request(tmp_path, original_cfg_text="INIT Other\n"), check=check)
    assert v.verdict == "uncertain"
    assert calls == []


# ---------------------------------------------------------------- the literal resolution rule

def test_resolution_is_verified_only_when_merged_on_main_and_fixed(tmp_path):
    tree_with_specs(tmp_path)
    assert VF.verify(request(tmp_path, merged=False, on_main=True), check=fixed_check).resolution == "open"
    assert VF.verify(request(tmp_path, merged=True, on_main=False), check=fixed_check).resolution == "open"
    assert VF.verify(request(tmp_path, merged=True, on_main=True), check=still_check).resolution == "open"
    assert VF.verify(request(tmp_path, merged=True, on_main=True), check=fixed_check).resolution == "verified"


# ---------------------------------------------------------------- refusal paths

def test_refuses_a_missing_tree(tmp_path):
    with pytest.raises(VF.VerifyFixRefused, match="fixed tree"):
        VF.verify(VF.FixRequest(root=str(tmp_path / "missing"), spec="Spec.tla", cfg="Spec.cfg"))


def test_refuses_a_missing_spec(tmp_path):
    with pytest.raises(VF.VerifyFixRefused, match="not a file"):
        VF.verify(VF.FixRequest(root=str(tmp_path), spec="Spec.tla", cfg="Spec.cfg"))


def test_refuses_a_half_pair(tmp_path):
    with pytest.raises(VF.VerifyFixRefused, match="spec and cfg together"):
        VF.verify(VF.FixRequest(root=str(tmp_path), spec="Spec.tla"))


def test_refuses_two_check_targets(tmp_path):
    with pytest.raises(VF.VerifyFixRefused, match="not both"):
        VF.verify(VF.FixRequest(root=str(tmp_path), spec="Spec.tla", cfg="Spec.cfg", model="Model.als"))


def test_the_deixon_evidence_gate_is_driven():
    bad = {"evidence": P.evidence(level="external-unverified", source="external observation")}
    with pytest.raises(VF.VerifyFixRefused, match="deixon check evidence"):
        VF._deixon_evidence(bad)
    bad_level = {"evidence": P.evidence(level="uncertain", runtime_executed=True)}
    with pytest.raises(VF.VerifyFixRefused, match="deixon check evidence refused"):
        VF._deixon_evidence(bad_level)


# ---------------------------------------------------------------- provenance separation

def test_an_external_claim_stays_external_unverified(tmp_path):
    tree_with_specs(tmp_path)
    v = VF.verify(request(tmp_path, source="Codex", merged=True, on_main=True), check=fixed_check)
    assert v.verdict == "fixed-confirmed"
    assert v.external["level"] == "external-unverified"
    assert v.evidence["level"] == "uncertain"
    assert v.external != v.evidence


def test_the_renderer_keeps_the_two_provenances_separate(tmp_path):
    tree_with_specs(tmp_path)
    v = VF.verify(request(tmp_path, source="Codex", merged=True, on_main=True), check=fixed_check)
    text = v.render()
    assert "verdict: fixed-confirmed" in text
    assert "resolution: verified" in text
    assert "external provenance: level external-unverified" in text
    assert "deixon provenance: level uncertain" in text
    assert "Reported impact" in text


# ---------------------------------------------------------------- the tracker record

def test_the_result_is_recorded_in_the_local_log(tmp_path):
    tree_with_specs(tmp_path)
    log = VF.FixLog(tmp_path)
    v = VF.verify(request(tmp_path, filing="issue #42", merged=True, on_main=True), check=fixed_check, log=log)
    assert v.recorded["filing"] == "issue #42"
    assert v.recorded["resolution"] == "verified"
    assert v.recorded["verdict"] == "fixed-confirmed"
    assert log.lines() == [v.recorded]


def test_an_unreadable_tracker_line_is_refused(tmp_path):
    log = VF.FixLog(tmp_path)
    log.dir.mkdir(parents=True, exist_ok=True)
    log.path.write_text("not json\n", encoding="utf-8")
    with pytest.raises(VF.VerifyFixRefused, match="not JSON"):
        log.lines()


def test_fix_log_record_survives_a_second_process(tmp_path):
    """A verify-fix record written by one interpreter is re-read by a fresh interpreter from the same root.

    The tracker line is ``.deixon/verify-fix.jsonl`` on disk, so the second process must see the
    exact recorded fields (filing, verdict, resolution) the first process wrote — a per-process
    path would strand the record."""
    _probe_fix_log_across_processes(ROOT / "src", tmp_path)


# ---------------------------------------------------------------- the MCP tool

def _tools():
    return srv.build_server(prerequisite_problems=[])._tool_manager._tools


def test_the_tool_is_registered_and_gated_like_other_checkers():
    tools = _tools()
    assert "verify_fix" in tools
    assert "verify_fix" not in srv.ALWAYS_AVAILABLE_TOOLS
    gated = srv.build_server(prerequisite_problems=["Java 17 or later is required"])._tool_manager._tools
    assert "verify_fix" not in gated


def test_the_tool_refuses_without_a_check_target(tmp_path):
    note_stateless(str(tmp_path), "the verify-fix tests file one-shot calls")
    out = _tools()["verify_fix"].fn(root=str(tmp_path))
    assert out["refused"] == "VerifyFixRefused"


def test_the_tool_maps_a_clean_check_to_fixed_confirmed(tmp_path, monkeypatch):
    note_stateless(str(tmp_path), "the verify-fix tests file one-shot calls")
    tree_with_specs(tmp_path)
    monkeypatch.setattr(srv, "_run_external_check",
                        lambda *a, **k: {"evidence": P.evidence(level="uncertain"),
                                         "verdict": "refuted", "confirmation": None})
    out = _tools()["verify_fix"].fn(root=str(tmp_path), spec="Spec.tla", cfg="Spec.cfg",
                                    merged=True, on_main=True)
    assert out["verdict"] == "fixed-confirmed"
    assert out["resolution"] == "verified"
    assert out["recorded"]["resolution"] == "verified"


# ---------------------------------------------------------------- R-04: bundle-route words and the Alloy refusal

BAG = '''class Bag:
    def __init__(self):
        self.items = []
        self.n = 0

    def add(self, x):
        self.items.append(x)
        self.n += 1

    def clear(self):
        self.items.clear()
        self.n = 0
'''

JOBS_ALLOY = '''class Job:
    def __init__(self):
        self.status = "new"
        self.count = 0

    def bump(self):
        self.count += 1

    def reset(self):
        self.count = 0
'''

SCHEMA_SQL = ("CREATE TABLE jobs (id INT PRIMARY KEY, code VARCHAR(8) UNIQUE);\n"
              "CREATE TABLE runs (id INT PRIMARY KEY, job_id INT REFERENCES jobs(id));\n")

#: a pre-tagging structural skeleton: the header line and TODOs, no `@origin` tags
PRETAGGING = """module BagStruct
-- Structural skeleton for pkg.m.Bag (pattern: consistency-coherence -- references resolve).
-- Generated by deixon_engine.skeleton.alloy. Complete the TODOs:
-- operation semantics in each Op_ predicate, and the assert body.

open util/ordering[State]

sig Thread {}
sig Elem {}

sig State {
  items: set Elem,
  n: Int
}

pred init[s: State] {
  no s.items
  s.n = 0
}

-- TODO semantics: Bag.add (frame: name every field this op does NOT change)
pred Op_add[s, s2: State, t: Thread] {
  -- TODO: preconditions and effects on the fields above
  s2.items = s.items and s2.n = s.n
}

pred step[s, s2: State] {
  some t: Thread | Op_add[s, s2, t]
}

-- @code pkg.m.Bag.add
-- the state changes only through Bag's operations, from init
fact Trace {
  init[first]
  all s: State - last | step[s, s.next]
}

run Witness { some s: State | s != first } for 5 State, 2 Thread, 3 Elem

-- TODO claim: <one English sentence stating what must hold, in the reader's terms>
assert NoDangling {
  all s: State | s = s  -- TODO: the structural claim over the fields above
}
check NoDangling for 5 State, 2 Thread, 3 Elem
"""

#: a hand-written model: no generator marking at all
HAND_ALS = """module Hand
open util/ordering[State]

sig State { x: Int }

pred init[s: State] { s.x = 0 }

-- @code pkg.m.Bag.add
fact Bounded { all s: State | s.x >= 0 }

assert NeverNegative { all s: State | s.x >= 0 }
check NeverNegative for 3

run Witness { some s: State } for 3
"""


def _dm_text(root: Path) -> str:
    (root / "pkg").mkdir(parents=True, exist_ok=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "jobs.py").write_text(JOBS_ALLOY)
    (root / "schema.sql").write_text(SCHEMA_SQL)
    return dm_generate(build_index(root)).text


def _sk_text(root: Path) -> str:
    (root / "pkg").mkdir(parents=True, exist_ok=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "m.py").write_text(BAG)
    return sk_generate(build_index(root), "pkg.m.Bag", pattern="consistency-coherence").text


class _Cmd:
    def __init__(self, counterexample):
        self.counterexample = counterexample


def _check_alloy_none(monkeypatch):
    monkeypatch.setattr(srv, "check_alloy", lambda *a, **k: (None, []))


def test_a_bundle_timeout_is_uncertain_and_never_fixed_confirmed(tmp_path):
    tree_with_specs(tmp_path)

    def timeout_confirm(**kw):
        return {"verdict": {"outcome": "timeout"}, "confirmation": {"reasons": ["the run timed out"]}}

    rec = srv._run_external_check(str(tmp_path), "Spec.tla", "Spec.cfg", None, "pkg", [], timeout_confirm,
                                  require_written=True)
    assert rec["verdict"] == "timeout"
    v = VF.verify(request(tmp_path, bundle="pkg"), check=lambda: rec, log=VF.FixLog(tmp_path))
    assert v.verdict == "uncertain"
    assert v.resolution == "open"
    assert "could not confirm or refute" in v.note
    assert [ln for ln in VF.FixLog(tmp_path).lines() if ln.get("verdict") == "fixed-confirmed"] == []


def test_a_generated_datamodel_is_refused(tmp_path, monkeypatch, admitting_pool):
    (tmp_path / "dm").mkdir()
    text = _dm_text(tmp_path / "dm")
    assert "-- @origin generated" in text
    note_stateless(str(tmp_path), "the verify-fix tests file one-shot calls")
    model = tmp_path / "Dm.als"
    model.write_text(text)
    _check_alloy_none(monkeypatch)
    out = _tools()["verify_fix"].fn(root=str(tmp_path), model=str(model))
    assert out.get("refused") == "PlaceholderRefused", out
    assert "fixed-confirmed" not in str(out)
    assert VF.FixLog(tmp_path).lines() == []


def test_a_tagged_structural_skeleton_is_refused(tmp_path, monkeypatch, admitting_pool):
    (tmp_path / "sk").mkdir()
    text = _sk_text(tmp_path / "sk")
    assert "-- @origin generated" in text
    note_stateless(str(tmp_path), "the verify-fix tests file one-shot calls")
    model = tmp_path / "Sk.als"
    model.write_text(text)
    _check_alloy_none(monkeypatch)
    out = _tools()["verify_fix"].fn(root=str(tmp_path), model=str(model))
    assert out.get("refused") == "PlaceholderRefused", out
    assert VF.FixLog(tmp_path).lines() == []


def test_a_pretagging_skeleton_is_refused(tmp_path, monkeypatch, admitting_pool):
    assert "@origin" not in PRETAGGING
    note_stateless(str(tmp_path), "the verify-fix tests file one-shot calls")
    model = tmp_path / "Pre.als"
    model.write_text(PRETAGGING)
    _check_alloy_none(monkeypatch)
    out = _tools()["verify_fix"].fn(root=str(tmp_path), model=str(model))
    assert out.get("refused") == "PlaceholderRefused", out


def test_a_hand_written_model_confirms_the_fix(tmp_path, monkeypatch, admitting_pool):
    assert "@origin" not in HAND_ALS
    note_stateless(str(tmp_path), "the verify-fix tests file one-shot calls")
    model = tmp_path / "Hand.als"
    model.write_text(HAND_ALS)
    _check_alloy_none(monkeypatch)
    out = _tools()["verify_fix"].fn(root=str(tmp_path), model=str(model))
    assert out.get("verdict") == "fixed-confirmed", out
    assert out.get("resolution") == "open", out


def test_a_generated_model_with_a_counterexample_is_still_present(tmp_path, monkeypatch, admitting_pool):
    (tmp_path / "dm").mkdir()
    note_stateless(str(tmp_path), "the verify-fix tests file one-shot calls")
    model = tmp_path / "Dm.als"
    model.write_text(_dm_text(tmp_path / "dm"))
    monkeypatch.setattr(srv, "check_alloy", lambda *a, **k: (None, [_Cmd({"NoDangling": ["an instance"]})]))
    out = _tools()["verify_fix"].fn(root=str(tmp_path), model=str(model))
    assert out["verdict"] == "still-present", out


# ---------------------------------------------------------------- the mutation rows (rule 12)

ROOT = Path(__file__).resolve().parents[1]

#: A second interpreter writes a verify-fix record to ``.deixon/verify-fix.jsonl`` (process 1),
#: using the source tree it is pointed at; a third prints the record it re-reads (process 2).
_WRITE_FIX_LOG_IN_A_PROCESS = '''\
import json, sys
from pathlib import Path
from deixon_engine import provenance as P
from deixon_engine import verify_fix as VF

root = Path(sys.argv[1])
(root / "Spec.tla").write_text("x", encoding="utf-8")
(root / "Spec.cfg").write_text("y", encoding="utf-8")
log = VF.FixLog(root)
v = VF.verify(VF.FixRequest(root=str(root), spec="Spec.tla", cfg="Spec.cfg",
                            filing="issue #42", merged=True, on_main=True),
              check=lambda: {"evidence": P.evidence(level="uncertain"), "verdict": "refuted",
                             "confirmation": None},
              log=log)
print(json.dumps({"recorded": v.recorded, "module": VF.__file__}, sort_keys=True))
'''

_READ_FIX_LOG_IN_A_PROCESS = '''\
import json, sys
from pathlib import Path
from deixon_engine import verify_fix as VF

root = Path(sys.argv[1])
print(json.dumps({"lines": VF.FixLog(root).lines(), "module": VF.__file__}, sort_keys=True))
'''


def _run_child(src_root: Path, code: str, root: Path) -> dict:
    """Run ``code`` in a fresh interpreter importing ``deixon_engine`` from ``src_root``."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = os.pathsep.join([str(src_root), str(ROOT / "shims" / "python")])
    proc = subprocess.run([sys.executable, "-B", "-c", code, str(root)],
                          capture_output=True, text=True, env=env, timeout=120)
    assert proc.returncode == 0, f"child failed ({proc.returncode}):\n{proc.stderr[-2000:]}"
    return json.loads(proc.stdout)


def _probe_fix_log_across_processes(src_root: Path, tmp_path: Path):
    """One interpreter writes the verify-fix record; a fresh interpreter re-reads it from the same root.

    The second read must return the exact recorded fields the first wrote — a per-process tracker
    path (or a record held only in memory) strands the record."""
    tree = tmp_path / "tree"
    tree.mkdir(parents=True, exist_ok=True)
    written = _run_child(src_root, _WRITE_FIX_LOG_IN_A_PROCESS, tree)
    assert Path(written["module"]).resolve().is_relative_to(src_root.resolve()), (
        f"the child imported {written['module']}, not the source under test {src_root}")
    assert written["recorded"]["resolution"] == "verified"
    assert written["recorded"]["verdict"] == "fixed-confirmed"
    assert written["recorded"]["filing"] == "issue #42"
    read = _run_child(src_root, _READ_FIX_LOG_IN_A_PROCESS, tree)
    assert Path(read["module"]).resolve().is_relative_to(src_root.resolve()), (
        f"the child imported {read['module']}, not the source under test {src_root}")
    assert read["lines"] == [written["recorded"]]


def _src_overlay(workspace: Path, row: dict) -> Path:
    """A copy of ``src`` of symlinks with the row's file rewritten: the real package, one patched module."""
    source = ROOT / "src"
    dst = workspace / "src"
    for path in sorted(source.rglob("*")):
        rel = path.relative_to(source)
        if "__pycache__" in rel.parts:
            continue
        target = dst / rel
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(path)
    path = dst / row["file"]
    text = (source / row["file"]).read_text(encoding="utf-8")
    assert text.count(row["old"]) == 1, f"the row patches {row['file']} {text.count(row['old'])} times, not once"
    path.unlink()
    path.write_text(text.replace(row["old"], row["new"], 1), encoding="utf-8")
    return dst


def _assert_uncertain_stays_uncertain(module, tmp_path):
    """A check at level uncertain with an unknown verdict maps to uncertain, never fixed-confirmed."""
    tree_with_specs(tmp_path)
    v = module.verify(module.FixRequest(root=str(tmp_path), spec="Spec.tla", cfg="Spec.cfg"),
                      check=lambda: {"evidence": module.P.evidence(level="uncertain"), "verdict": "unknown"})
    assert v.verdict == "uncertain"


def _assert_merged_is_required(module, tmp_path):
    """fixed-confirmed without ``merged`` is resolution open, never verified."""
    tree_with_specs(tmp_path)
    v = module.verify(module.FixRequest(root=str(tmp_path), spec="Spec.tla", cfg="Spec.cfg",
                                        merged=False, on_main=True),
                      check=lambda: {"evidence": module.P.evidence(level="uncertain"), "verdict": "refuted"})
    assert v.verdict == "fixed-confirmed"
    assert v.resolution == "open"


def _assert_external_unverified(module, tmp_path):
    """An external origin is external-unverified and valid deixon provenance."""
    req = module.FixRequest(root=str(tmp_path), spec="Spec.tla", cfg="Spec.cfg", source="Codex")
    ev = req.external_evidence()
    assert ev["level"] == "external-unverified"
    assert module.P.validate(ev) == []


def _assert_record_written(module, tmp_path):
    """A verify-fix result handed a log is recorded in it."""
    tree_with_specs(tmp_path)
    log = module.FixLog(tmp_path)
    v = module.verify(module.FixRequest(root=str(tmp_path), spec="Spec.tla", cfg="Spec.cfg", filing="i42"),
                      check=lambda: {"evidence": module.P.evidence(level="uncertain"), "verdict": "refuted"},
                      log=log)
    assert v.recorded is not None
    assert log.lines() == [v.recorded]


MUTATIONS = {
    "any-clean-check-counts-as-fixed": {
        "module": "deixon_engine.verify_fix",
        "old": '    if verdict == "refuted":\n        return "fixed-confirmed"\n',
        "new": '    if True:   # mutation: any clean or inconclusive check is fixed-confirmed\n        return "fixed-confirmed"\n',
        "probe": _assert_uncertain_stays_uncertain,
    },
    "merged-ignored-in-the-resolution": {
        "module": "deixon_engine.verify_fix",
        "old": '    resolution = "verified" if (request.merged and request.on_main and verdict == "fixed-confirmed") else "open"\n',
        "new": '    resolution = "verified" if (request.on_main and verdict == "fixed-confirmed") else "open"   # mutation: merged ignored\n',
        "probe": _assert_merged_is_required,
    },
    "external-claim-labelled-confirmed": {
        "module": "deixon_engine.verify_fix",
        "old": '        return P.evidence(level="external-unverified", source=origin, limits={\n',
        "new": '        return P.evidence(level="statically-confirmed", source=origin, limits={\n',
        "probe": _assert_external_unverified,
    },
    "tracker-record-dropped": {
        "module": "deixon_engine.verify_fix",
        "old": '    if log is None:\n        return result\n',
        "new": '    return result   # mutation: the tracker record is dropped\n',
        "probe": _assert_record_written,
    },
    "tracker-path-is-per-process": {
        "file": "deixon_engine/verify_fix.py",
        "old": '        self.path = self.dir / "verify-fix.jsonl"\n',
        "new": ("        self.path = self.dir / f\"verify-fix-{__import__('os').getpid()}.jsonl\"   "
                "# mutation: the tracker path is per-process\n"),
        "test": "test_fix_log_record_survives_a_second_process",
        "probe": _probe_fix_log_across_processes,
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
    expected = {"any-clean-check-counts-as-fixed", "merged-ignored-in-the-resolution",
                "external-claim-labelled-confirmed", "tracker-record-dropped",
                "tracker-path-is-per-process"}
    assert set(MUTATIONS) == expected
    for name, row in sorted(MUTATIONS.items()):
        if "file" in row:
            assert row["test"] in globals(), f"{name} names no test in this file: {row['test']}"
            row["probe"](ROOT / "src", tmp_path / name / "healthy")
            overlay = _src_overlay(tmp_path / name / "mutant", row)
            with pytest.raises(AssertionError):
                row["probe"](overlay, tmp_path / name / "mutant-run")
            continue
        healthy_dir = tmp_path / name / "healthy"
        healthy_dir.mkdir(parents=True)
        healthy = importlib.import_module(row["module"])
        row["probe"](healthy, healthy_dir)
        mutant = _mutant_module(row["module"], row["old"], row["new"], tmp_path / name)
        mutant_dir = tmp_path / name / "mutant"
        mutant_dir.mkdir(parents=True)
        try:
            with pytest.raises(AssertionError):
                row["probe"](mutant, mutant_dir)
        finally:
            sys.modules.pop(mutant.__name__, None)
