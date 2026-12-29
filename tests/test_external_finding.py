"""T7: the external-finding verifier — one external claim, one deixon check, two provenances never merged.

An external finding is a claim from another tool or a runtime run (a Codex-style observation, a pasted
trace, an issue reference). Its provenance record is ``external-unverified`` by construction; the only
thing that can raise the *outcome* to ``confirmed`` is a separate deixon static check, whose own evidence
is validated here. Every row guards that boundary: an external observation can never serialize as a
deixon-confirmed result, and the tool posts or files nothing.
"""

from __future__ import annotations

import importlib
import importlib.util
import itertools
import sys
from pathlib import Path

import pytest

from deixon_engine import external as X
from deixon_engine import impact as I
from deixon_engine import provenance as P
from deixon_engine.datamodel.model import generate as dm_generate
from deixon_engine.index.python import build_index
from deixon_engine.mcp import server as srv
from deixon_engine.refine.begin import note_stateless
from deixon_engine.skeleton.alloy import generate as sk_generate


def finding(root: Path, **overrides) -> X.ExternalFinding:
    """One constructed external finding (no third-party text), with the target under ``root``."""
    base = dict(text="two threads can lose an update to the shared counter",
                source="external observation: Codex", root=str(root))
    base.update(overrides)
    return X.ExternalFinding(**base)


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


def confirmed_check() -> dict:
    return {"evidence": P.evidence(level="statically-confirmed"), "verdict": "confirmed",
            "confirmation": CONFIRMATION, "reasons": ["each step's writes match the code"]}


def model_check() -> dict:
    return {"evidence": P.evidence(level="model-level"), "verdict": "violated",
            "confirmation": CONFIRMATION, "reasons": ["TLC found a counterexample"]}


def refuted_check() -> dict:
    return {"evidence": P.evidence(level="uncertain"), "verdict": "refuted",
            "confirmation": None, "reasons": ["the model held: no counterexample"]}


# ---------------------------------------------------------------- the external finding shape

def test_an_external_finding_is_always_external_unverified(tmp_path):
    f = finding(tmp_path)
    ev = f.external_evidence()
    assert ev["level"] == "external-unverified"
    assert ev["runtime_executed"] is False
    assert P.validate(ev) == []
    # a source that does not say "external" is normalised, never silently read as deixon's
    renamed = finding(tmp_path, source="Codex").external_evidence()
    assert renamed["source"].lower().startswith("external")
    assert P.validate(renamed) == []


def test_a_deixon_origin_cannot_be_claimed_for_the_external_record(tmp_path):
    ev = finding(tmp_path).external_evidence()
    assert ev["level"] != "statically-confirmed"
    assert ev["level"] != "model-level"


# ---------------------------------------------------------------- the three outcomes

def test_uncertain_when_no_check_is_given(tmp_path):
    v = X.verify(finding(tmp_path))
    assert v.outcome == "uncertain"
    assert v.deixon is None
    assert v.external["level"] == "external-unverified"


def test_confirmed_outcome_requires_a_statically_confirmed_check(tmp_path):
    v = X.verify(finding(tmp_path), deixon_check=confirmed_check)
    assert v.outcome == "confirmed"
    assert v.deixon["level"] == "statically-confirmed"
    assert v.external["level"] == "external-unverified"


def test_model_level_outcome_keeps_the_claim_out_of_deixon_evidence(tmp_path):
    v = X.verify(finding(tmp_path), deixon_check=model_check)
    assert v.outcome == "model-level"
    assert v.deixon["level"] == "model-level"
    assert v.external["level"] == "external-unverified"


def test_a_refuted_check_is_uncertain_not_confirmed(tmp_path):
    v = X.verify(finding(tmp_path), deixon_check=refuted_check)
    assert v.outcome == "uncertain"
    assert v.verdict == "refuted"
    assert v.deixon["level"] == "uncertain"
    assert v.external["level"] == "external-unverified"


# ---------------------------------------------------------------- provenance separation

def test_the_two_provenances_never_merge(tmp_path):
    v = X.verify(finding(tmp_path), deixon_check=confirmed_check)
    assert v.external != v.deixon
    assert v.external["level"] == "external-unverified"
    assert v.deixon["level"] == "statically-confirmed"
    # the external record stays external-unverified even in a confirmed outcome
    assert v.external["level"] != "statically-confirmed"


def test_a_deixon_check_cannot_claim_external_unverified(tmp_path):
    bad = lambda: {"evidence": P.evidence(level="external-unverified", source="external observation")}  # noqa: E731
    with pytest.raises(X.ExternalRefused, match="deixon check evidence"):
        X.verify(finding(tmp_path), deixon_check=bad)


def test_a_deixon_check_with_invalid_evidence_is_refused(tmp_path):
    bad = lambda: {"evidence": {"level": "statically-confirmed", "tool": "someone-else"}}  # noqa: E731
    with pytest.raises(X.ExternalRefused, match="deixon check evidence refused"):
        X.verify(finding(tmp_path), deixon_check=bad)


# ---------------------------------------------------------------- T5/T6 reuse and the renderer

def test_the_reproducer_and_impact_blocks_are_reused(tmp_path):
    v = X.verify(finding(tmp_path), deixon_check=confirmed_check)
    assert v.reproducer is not None
    assert v.reproducer["entry"] == "Worker.run"
    assert v.reproducer["not_run"] is True
    assert I.is_not_established(v.impact) and I.validate(v.impact) == []
    text = v.render()
    assert "Reproducer outline" in text
    assert "Not run by deixon" in text
    assert "Reported impact" in text


def test_the_renderer_keeps_the_two_provenances_in_separate_lines(tmp_path):
    text = X.verify(finding(tmp_path), deixon_check=confirmed_check).render()
    assert "external provenance: level external-unverified" in text
    assert "deixon provenance: level statically-confirmed" in text
    assert "is NOT deixon's" in text
    assert text.index("external provenance") < text.index("deixon provenance")


# ---------------------------------------------------------------- refusal paths

def test_refuses_a_missing_target():
    with pytest.raises(X.ExternalRefused, match="target root"):
        X.verify(X.ExternalFinding(text="claim", root=""))


def test_refuses_an_empty_claim(tmp_path):
    with pytest.raises(X.ExternalRefused, match="claim text"):
        X.verify(X.ExternalFinding(text="", root=str(tmp_path)))


def test_refuses_a_half_pair(tmp_path):
    with pytest.raises(X.ExternalRefused, match="spec and cfg together"):
        X.verify(X.ExternalFinding(text="claim", root=str(tmp_path), spec="Spec.tla"))


def test_refuses_two_check_targets(tmp_path):
    with pytest.raises(X.ExternalRefused, match="not both"):
        X.verify(X.ExternalFinding(text="claim", root=str(tmp_path), spec="Spec.tla",
                                   cfg="Spec.cfg", model="Model.als"))


def test_the_deixon_evidence_gate_is_driven(tmp_path):
    """A deixon check whose evidence is not a deixon level is refused, not read as one (Rule 2)."""
    bad = {"evidence": P.evidence(level="external-unverified", source="external observation")}
    with pytest.raises(X.ExternalRefused, match="deixon check evidence"):
        X._deixon_evidence(bad)
    bad_level = {"evidence": P.evidence(level="uncertain", runtime_executed=True)}
    with pytest.raises(X.ExternalRefused, match="deixon check evidence refused"):
        X._deixon_evidence(bad_level)


def test_the_external_check_refusals_are_driven(tmp_path):
    """The real check's three refusal arms: no checkers, no target, and a spec that is not a file."""
    from deixon_engine.errors import Refusal
    with pytest.raises(Refusal, match="checkers unavailable"):
        srv._run_external_check(str(tmp_path), None, None, None, None, ["no java"], None)
    with pytest.raises(Refusal, match="one check target"):
        srv._run_external_check(str(tmp_path), None, None, None, None, [], None)
    with pytest.raises(Refusal, match="spec is not a file"):
        srv._run_external_check(str(tmp_path), "Spec.tla", "Spec.cfg", None, None, [], None)


def _have_real_backend() -> bool:
    import shutil
    if shutil.which("java") is None:
        return False
    try:
        from deixon_engine.tools.fetch import resolve_jar
        return all(resolve_jar(name, fetch=False) is not None for name in ("tla2tools.jar", "alloy.jar"))
    except Exception:
        return False


needs_java = pytest.mark.skipif(not _have_real_backend(), reason="needs a JDK and the pinned solver jars")


@needs_java
def test_the_real_external_check_maps_tla_and_alloy_outcomes(fix, tmp_path):
    """The real check's four arms map to the documented evidence levels, not a faked record.

    TLA+ violated -> model-level/violated; TLA+ clean -> uncertain/refuted; an Alloy model with a
    counterexample -> model-level/violated; a clean Alloy model -> uncertain/refuted.
    """
    broken = srv._run_external_check(str(fix), str(fix / "seeded" / "BrokenBound.tla"),
                                     str(fix / "seeded" / "BrokenBound.cfg"), None, None, [], None)
    assert broken["evidence"]["level"] == "model-level"
    assert broken["verdict"] == "violated"
    assert broken["confirmation"] is None

    clean = srv._run_external_check(str(fix), str(fix / "clean" / "Reservation.tla"),
                                    str(fix / "clean" / "Reservation.cfg"), None, None, [], None)
    assert clean["evidence"]["level"] == "uncertain"
    assert clean["verdict"] == "refuted"
    assert clean["confirmation"] is None

    failing = tmp_path / "Counterexample.als"
    failing.write_text("module Counterexample\nsig A {}\nrun Witness { some A } for 3\n"
                       "check AlwaysEmpty { no A } for 3\n", encoding="utf-8")
    alloy_bad = srv._run_external_check(str(tmp_path), None, None, str(failing), None, [], None)
    assert alloy_bad["evidence"]["level"] == "model-level"
    assert alloy_bad["verdict"] == "violated"
    assert alloy_bad["confirmation"] is None

    alloy_clean = srv._run_external_check(str(fix), None, None, str(fix / "clean" / "shipping.als"), None, [], None)
    assert alloy_clean["evidence"]["level"] == "uncertain"
    assert alloy_clean["verdict"] == "refuted"
    assert alloy_clean["confirmation"] is None


# ---------------------------------------------------------------- the MCP tool

def _tools():
    return srv.build_server(prerequisite_problems=[])._tool_manager._tools


def test_the_tool_is_registered_and_gated_like_other_checkers():
    tools = _tools()
    assert "verify_external_finding" in tools
    assert "verify_external_finding" not in srv.ALWAYS_AVAILABLE_TOOLS
    gated = srv.build_server(prerequisite_problems=["Java 17 or later is required"])._tool_manager._tools
    assert "verify_external_finding" not in gated


def test_the_tool_text_only_is_uncertain(tmp_path):
    note_stateless(str(tmp_path), "the external-finding tests file one-shot calls")
    out = _tools()["verify_external_finding"].fn(root=str(tmp_path), text="a pasted claim")
    assert out["outcome"] == "uncertain"
    assert out["deixon"] is None
    assert out["external"]["level"] == "external-unverified"


def test_the_tool_refuses_an_empty_claim(tmp_path):
    note_stateless(str(tmp_path), "the external-finding tests file one-shot calls")
    out = _tools()["verify_external_finding"].fn(root=str(tmp_path), text="")
    assert out["refused"] == "ExternalRefused"


def test_the_tool_refuses_a_missing_target(tmp_path):
    out = _tools()["verify_external_finding"].fn(root=str(tmp_path / "missing"), text="a claim")
    assert out["refused"] == "ExternalRefused"


def test_the_tool_maps_a_check_to_confirmed(tmp_path, monkeypatch):
    note_stateless(str(tmp_path), "the external-finding tests file one-shot calls")
    (tmp_path / "Spec.tla").write_text("---- MODULE Spec ----\n====\n")
    (tmp_path / "Spec.cfg").write_text("INIT Init\n")
    monkeypatch.setattr(srv, "_run_external_check",
                        lambda *a, **k: {"evidence": P.evidence(level="statically-confirmed"),
                                         "verdict": "confirmed", "confirmation": None})
    out = _tools()["verify_external_finding"].fn(root=str(tmp_path), text="a claim",
                                                 spec="Spec.tla", cfg="Spec.cfg")
    assert out["outcome"] == "confirmed"
    assert out["external"]["level"] == "external-unverified"
    assert out["deixon"]["level"] == "statically-confirmed"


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


def test_a_bundle_timeout_is_uncertain_with_the_true_note(tmp_path):
    (tmp_path / "Spec.tla").write_text("---- MODULE Spec ----\n====\n")
    (tmp_path / "Spec.cfg").write_text("INIT Init\n")

    def timeout_confirm(**kw):
        return {"verdict": {"outcome": "timeout"}, "confirmation": {"reasons": ["the run timed out"]}}

    rec = srv._run_external_check(str(tmp_path), "Spec.tla", "Spec.cfg", None, "pkg", [], timeout_confirm,
                                  require_written=True)
    assert rec["verdict"] == "timeout"
    v = X.verify(finding(tmp_path), deixon_check=lambda: rec)
    assert v.outcome == "uncertain"
    assert v.verdict == "timeout"
    assert "could not confirm or refute" in v.note
    assert "found no counterexample" not in v.note


def test_a_generated_datamodel_is_refused(tmp_path, monkeypatch, admitting_pool):
    (tmp_path / "dm").mkdir()
    text = _dm_text(tmp_path / "dm")
    assert "-- @origin generated" in text
    note_stateless(str(tmp_path), "the external-finding tests file one-shot calls")
    model = tmp_path / "Dm.als"
    model.write_text(text)
    _check_alloy_none(monkeypatch)
    out = _tools()["verify_external_finding"].fn(root=str(tmp_path), text="a constructed claim",
                                                 model=str(model))
    assert out.get("refused") == "PlaceholderRefused", out
    assert "Dm.als" in out.get("reason", "")


def test_a_tagged_structural_skeleton_is_refused(tmp_path, monkeypatch, admitting_pool):
    (tmp_path / "sk").mkdir()
    text = _sk_text(tmp_path / "sk")
    assert "-- @origin generated" in text
    note_stateless(str(tmp_path), "the external-finding tests file one-shot calls")
    model = tmp_path / "Sk.als"
    model.write_text(text)
    _check_alloy_none(monkeypatch)
    out = _tools()["verify_external_finding"].fn(root=str(tmp_path), text="a constructed claim",
                                                 model=str(model))
    assert out.get("refused") == "PlaceholderRefused", out


def test_a_pretagging_skeleton_is_refused(tmp_path, monkeypatch, admitting_pool):
    assert "@origin" not in PRETAGGING
    note_stateless(str(tmp_path), "the external-finding tests file one-shot calls")
    model = tmp_path / "Pre.als"
    model.write_text(PRETAGGING)
    _check_alloy_none(monkeypatch)
    out = _tools()["verify_external_finding"].fn(root=str(tmp_path), text="a constructed claim",
                                                 model=str(model))
    assert out.get("refused") == "PlaceholderRefused", out


def test_a_retagged_element_lifts_the_refusal(tmp_path, monkeypatch, admitting_pool):
    (tmp_path / "dm").mkdir()
    text = _dm_text(tmp_path / "dm").replace("-- @origin generated", "-- @origin agent", 1)
    note_stateless(str(tmp_path), "the external-finding tests file one-shot calls")
    model = tmp_path / "Dm.als"
    model.write_text(text)
    _check_alloy_none(monkeypatch)
    out = _tools()["verify_external_finding"].fn(root=str(tmp_path), text="a constructed claim",
                                                 model=str(model))
    assert out.get("refused") is None, out
    assert out["verdict"] == "refuted" and out["outcome"] == "uncertain", out


def test_a_hand_added_assert_lifts_the_refusal(tmp_path, monkeypatch, admitting_pool):
    (tmp_path / "dm").mkdir()
    text = _dm_text(tmp_path / "dm").rstrip("\n") + "\n\nassert HandAdded { all x: Jobs | some x }\ncheck HandAdded for 3\n"
    note_stateless(str(tmp_path), "the external-finding tests file one-shot calls")
    model = tmp_path / "Dm.als"
    model.write_text(text)
    _check_alloy_none(monkeypatch)
    out = _tools()["verify_external_finding"].fn(root=str(tmp_path), text="a constructed claim",
                                                 model=str(model))
    assert out.get("refused") is None, out
    assert out["verdict"] == "refuted", out


def test_a_hand_written_model_is_exempt(tmp_path, monkeypatch, admitting_pool):
    assert "@origin" not in HAND_ALS
    note_stateless(str(tmp_path), "the external-finding tests file one-shot calls")
    model = tmp_path / "Hand.als"
    model.write_text(HAND_ALS)
    _check_alloy_none(monkeypatch)
    out = _tools()["verify_external_finding"].fn(root=str(tmp_path), text="a constructed claim",
                                                 model=str(model))
    assert out.get("refused") is None, out
    assert out["verdict"] == "refuted" and out["outcome"] == "uncertain", out
    assert "found no counterexample" in out["note"], out


def test_a_generated_model_with_a_counterexample_is_model_level(tmp_path, monkeypatch, admitting_pool):
    (tmp_path / "dm").mkdir()
    note_stateless(str(tmp_path), "the external-finding tests file one-shot calls")
    model = tmp_path / "Dm.als"
    model.write_text(_dm_text(tmp_path / "dm"))
    monkeypatch.setattr(srv, "check_alloy", lambda *a, **k: (None, [_Cmd({"NoDangling": ["an instance"]})]))
    out = _tools()["verify_external_finding"].fn(root=str(tmp_path), text="a constructed claim",
                                                 model=str(model))
    assert out["outcome"] == "model-level", out


# ---------------------------------------------------------------- the mutation rows (rule 12)

ROOT = Path(__file__).resolve().parents[1]


def _assert_external_unverified(module, tmp_path):
    """The external record is external-unverified and valid deixon provenance."""
    f = module.ExternalFinding(text="claim", root=str(tmp_path))
    ev = f.external_evidence()
    assert ev["level"] == "external-unverified"
    assert module.P.validate(ev) == []


def _assert_uncertain_stays_uncertain(module, tmp_path):
    """A deixon check at level uncertain maps to outcome uncertain, never confirmed."""
    f = module.ExternalFinding(text="claim", root=str(tmp_path))
    v = module.verify(f, deixon_check=lambda: {"evidence": module.P.evidence(level="uncertain"),
                                               "verdict": "unknown"})
    assert v.outcome == "uncertain"


def _assert_no_check_is_uncertain(module, tmp_path):
    """With no static check the outcome is uncertain and deixon evidence is absent."""
    f = module.ExternalFinding(text="claim", root=str(tmp_path))
    v = module.verify(f)
    assert v.outcome == "uncertain" and v.deixon is None


MUTATIONS = {
    "external-claim-labelled-confirmed": {
        "module": "deixon_engine.external",
        "old": '        return P.evidence(level="external-unverified", source=origin, limits={\n',
        "new": '        return P.evidence(level="statically-confirmed", source=origin, limits={\n',
        "probe": _assert_external_unverified,
    },
    "any-level-counts-as-confirmed": {
        "module": "deixon_engine.external",
        "old": '    if level == "statically-confirmed":\n        return "confirmed"\n',
        "new": '    if True:   # mutation: any deixon level is confirmed\n        return "confirmed"\n',
        "probe": _assert_uncertain_stays_uncertain,
    },
    "no-check-upgrades-to-confirmed": {
        "module": "deixon_engine.external",
        "old": '            outcome="uncertain", external=external, deixon=None, claim=str(finding.text).strip(),\n',
        "new": '            outcome="confirmed", external=external, deixon=None, claim=str(finding.text).strip(),\n',
        "probe": _assert_no_check_is_uncertain,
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
    expected = {"external-claim-labelled-confirmed", "any-level-counts-as-confirmed",
                "no-check-upgrades-to-confirmed"}
    assert set(MUTATIONS) == expected
    for name, row in sorted(MUTATIONS.items()):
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
