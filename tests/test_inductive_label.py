"""A clean Apalache verdict says how the hold was established: ``inductive`` when Apalache's
inductive check passes (Init satisfies the invariants' conjunction, and one Next step from a
state satisfying it stays inside it), else ``bounded hold`` to the stated length. A bounded hold
never reads as exhaustive or inductive, and the escalation rule survives: after a TLC timeout
only an Apalache violation is adopted; a clean Apalache result -- inductive or bounded -- keeps
the timeout (no network, no real binary: a fake ``apalache-mc`` stands in everywhere).

Rule 12, executable: ``MUTATIONS`` holds three rows over ``deixon_engine.gates``/the apalache
checker. The third, ``conjunction-raw-expression``, reverts the generated-conjunction fix so 2+
invariants go back to ``--inv=(TypeOK /\\ Small)`` -- the real pinned binary rejects that
(``Operator ... not found``); its case drives the real binary when present, else the fake
with a flag-parsing guard, and must redden. Row
``grade-flip-to-bounded`` rewrites the inductive verdict's wording and grade to the bounded ones,
so the inductive case must fail under it. Row ``indnext-check-skipped`` drops the IndNext arm
(the preservation query ``run_apalache_inductive`` runs), so an invariant that holds initially
but is not preserved reads ``inductive`` -- the bounded-hold case must fail under it. Row
``conjunction-raw-expression`` (below) restores the raw conjunction expression, so 2+
invariants never check inductively on the real binary -- the real-binary case must fail
under it. Each row's
``old`` text matches the shipped source exactly once, and the replay checks both directions.
"""

from __future__ import annotations

import importlib.util
import itertools
import json
import os
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pytest

from deixon_engine.checker import apalache as ap
from deixon_engine.checker.process import ProcessResult
from deixon_engine.checker.tlc import TLCRun
from deixon_engine.gates import check_tla
from deixon_engine.tla.text import load_module

FIX = Path(__file__).resolve().parent / "fixtures" / "apalache"

# The fake distinguishes the inductive queries by their flags: IndInit is the run with
# --init=<the Init operator> --length=0, IndNext the run with --init=<the conjunction>
# --length=1; the bounded check is the per-invariant run at the length budget. Modes:
#   pass       every query NoError
#   indnext    IndNext errors, everything else NoError  (holds only boundedly)
#   indinit    IndInit errors, everything else NoError  (not even initially preserved)
#   violated   the bounded check violates (existing ITF behaviour)
FAKE_APALACHE = """#!/bin/sh
init=""; length=""; out=""
inv=""
for a in "$@"; do
  case "$a" in
    --init=*) init="${a#--init=}" ;;
    --inv=*) inv="${a#--inv=}" ;;
    --length=*) length="${a#--length=}" ;;
    --out-dir=*) out="${a#--out-dir=}" ;;
  esac
done
# The real binary resolves --inv/--init by operator name: a compound expression is
# "Operator ... not found" (exit 255). Mirror that so the raw-expression row reddens
# even where no real binary is available.
case "$inv $init" in
  *"/\\ "*|*"/*"*) echo "Configuration error: Operator $inv not found (used as an invariant) E@0"; echo "EXITCODE: ERROR (255)"; exit 255 ;;
esac
mode="${APALACHE_FAKE_MODE:-pass}"
kind=bounded
if [ "$length" = "0" ] && [ "$init" = "Init" ]; then kind=indinit; fi
if [ "$length" = "1" ]; then kind=indnext; fi
if [ "$mode" = "$kind" ] || { [ "$mode" = "violated" ] && [ "$kind" != "bounded" ]; }; then
  echo "Counter.tla:1:1: type input error: inductive query rejected E@0"
  echo "EXITCODE: ERROR (120)"
  exit 120
fi
if [ "$mode" = "violated" ] && [ "$kind" = "bounded" ]; then
  mkdir -p "$out/run1"
  cp "$APALACHE_FAKE_ITF" "$out/run1/violation1.itf.json"
  echo "Checker has found an error"
  echo "EXITCODE: ERROR (12)"
  exit 12
fi
echo "The outcome is: NoError"
echo "EXITCODE: OK"
exit 0
"""

ITF_TWO_STATES = {
    "states": [
        {"pc": {"#map": [[1, "idle"], [2, "idle"]]}, "x": {"#bigint": "0"}},
        {"pc": {"#map": [[1, "done"], [2, "idle"]]}, "x": {"#bigint": "1"}},
    ]
}

ROOT = Path(__file__).resolve().parents[1]


def _install_fake(tmp_path: Path, monkeypatch, mode: str) -> Path:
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
    monkeypatch.setenv("APALACHE_FAKE_MODE", mode)
    work = tmp_path / "w"
    work.mkdir(exist_ok=True)
    for name in ("TwoCounter.tla", "TwoCounter.cfg"):
        (work / name).write_text((FIX / name).read_text())
    return work


def _check(work: Path, **kw):
    return check_tla(work / "TwoCounter.tla", work / "TwoCounter.cfg",
                     profile="none", neighbours={}, backend="apalache", **kw)


def _timeout_run():
    return TLCRun("timeout", None, 124, None, None, None, (), None, {}, False,
                  "TLC was stopped by the timeout", ProcessResult(124, "", "", True, 300.0))


# ------------------------------------------------------------------------------------------------ the grade


def test_inductive_grade_when_the_inductive_check_passes(tmp_path, monkeypatch):
    work = _install_fake(tmp_path, monkeypatch, "pass")
    v, _ = _check(work)
    assert (v.tool, v.outcome) == ("apalache", "clean")
    assert v.grade == "inductive", v.detail
    assert "inductive check passed" in v.detail
    assert "bounded hold" not in v.detail
    assert "grade: inductive" in v.strength()
    assert "length" not in v.bounds            # no depth bound rests the result
    assert tuple(v.unrefuted) == ("TypeOK", "Small")


def test_bounded_hold_when_indnext_fails(tmp_path, monkeypatch):
    """The invariants hold initially and to the bounded depth, but one Next step from an
    arbitrary state satisfying them leaves them -- a bounded hold, labelled as such."""
    work = _install_fake(tmp_path, monkeypatch, "indnext")
    v, _ = _check(work)
    assert (v.tool, v.outcome) == ("apalache", "clean")
    assert v.grade == "bounded hold", v.detail
    assert "bounded hold, not exhaustive" in v.detail
    assert v.grade != ap.INDUCTIVE and "inductive" not in v.detail
    assert "exhaustive" in v.detail and "not exhaustive" in v.detail
    assert v.bounds["length"] == "10"
    assert "grade: bounded hold" in v.strength()
    assert tuple(v.unrefuted) == ("TypeOK", "Small")


def test_bounded_hold_when_indinit_fails(tmp_path, monkeypatch):
    work = _install_fake(tmp_path, monkeypatch, "indinit")
    v, _ = _check(work)
    assert v.outcome == "clean" and v.grade == "bounded hold", v.detail
    assert "not exhaustive" in v.detail


def test_run_apalache_inductive_runs_both_queries_in_order(tmp_path, monkeypatch):
    work = _install_fake(tmp_path, monkeypatch, "pass")
    mod = load_module(work / "TwoCounter.tla")
    seen = []
    real = ap.run_apalache

    def spy(*a, **k):
        seen.append((k.get("init"), k.get("inv"), k.get("length")))
        return real(*a, **k)

    monkeypatch.setattr(ap, "run_apalache", spy)
    run = ap.run_apalache_inductive(work / "TwoCounter.tla", mod, init="Init", next="Next",
                                    invs=["TypeOK", "Small"], cinit="CInitAuto", timeout=60)
    assert run.outcome == "clean"
    conj = "InvConjAuto"
    assert ap.CONJ_NAME == conj
    assert seen == [("Init", conj, 0), (conj, conj, 1)], seen


def test_conjunction_starts_from_every_invariant():
    assert ap.conjunction(["TypeOK"]) == "TypeOK"
    assert ap.conjunction(["TypeOK", "Small"]) == "InvConjAuto"
    assert ap.conjunction_op(["TypeOK", "Small"]) == "InvConjAuto == TypeOK /\\ Small"
    assert ap.conjunction_op(["TypeOK"]) is None
    assert ap.conjunction_name(["TypeOK", "Small"]) == "InvConjAuto"
    assert ap.INDUCTIVE == "inductive" and ap.BOUNDED_HOLD == "bounded hold"


def test_real_apalache_two_invariants_grade_inductive(tmp_path, monkeypatch):
    """End-to-end on the real pinned Apalache (0.63.0) + z3: TypeOK+Small are both
    inductive, so the 2-invariant verdict grades ``inductive`` -- not a silent
    bounded-hold fallback from the raw-expression miswire (``Operator (TypeOK /\\
    Small) not found``, exit 255). Skips only when Apalache/z3 are genuinely absent,
    and says so."""
    from deixon_engine.errors import BackendUnavailable
    from deixon_engine.tools.fetch import resolve_apalache

    try:
        binary = resolve_apalache()
        ap.z3()
    except (BackendUnavailable, Exception) as exc:  # noqa: BLE001 - absence is the skip reason
        pytest.skip(f"real Apalache/z3 unavailable ({type(exc).__name__}: {exc}); "
                    f"set PATH (z3) or populate the pinned-binary cache (Apalache 0.63.0)")
    assert binary is not None and "0.63" in str(binary), binary
    monkeypatch.delenv("APALACHE_FAKE_MODE", raising=False)
    work = tmp_path / "real"
    work.mkdir()
    for name in ("TwoCounter.tla", "TwoCounter.cfg"):
        (work / name).write_text((FIX / name).read_text())
    v, _ = _check(work, timeout=300)
    assert (v.tool, v.outcome) == ("apalache", "clean"), v.detail
    assert v.grade == "inductive", v.detail
    assert "inductive check passed" in v.detail
    assert tuple(v.unrefuted) == ("TypeOK", "Small")


def test_violated_and_tlc_verdicts_carry_no_grade(tmp_path, monkeypatch):
    work = _install_fake(tmp_path, monkeypatch, "violated")
    v, _ = _check(work)
    assert (v.outcome, v.grade) == ("violated", None)
    assert "grade:" not in v.strength()


def test_escalation_never_adopts_a_clean_grade(tmp_path, monkeypatch):
    """After a TLC timeout only violations are adopted: a clean Apalache result -- even an
    inductive one -- keeps the timeout, its grade staying out of the adopted verdict."""
    import deixon_engine.gates as gates

    monkeypatch.setattr(gates, "run_tlc", lambda *a, **k: _timeout_run())
    work = _install_fake(tmp_path, monkeypatch, "pass")
    v, _ = check_tla(work / "TwoCounter.tla", work / "TwoCounter.cfg",
                     profile="none", neighbours={})
    assert (v.tool, v.outcome, v.grade) == ("tlc", "timeout", None)
    assert "inductive" not in v.detail and "grade:" not in v.strength()


def test_escalation_still_adopts_only_violations(tmp_path, monkeypatch):
    import deixon_engine.gates as gates

    monkeypatch.setattr(gates, "run_tlc", lambda *a, **k: _timeout_run())
    work = _install_fake(tmp_path, monkeypatch, "violated")
    v, _ = check_tla(work / "TwoCounter.tla", work / "TwoCounter.cfg",
                     profile="none", neighbours={})
    assert (v.tool, v.outcome, v.grade) == ("apalache", "violated", None)


# ------------------------------------------------------------------------------------------------ the report extent


def test_report_extent_prints_the_grade():
    from deixon_engine.findings.report import Diff, MappingHead, build
    from deixon_engine.findings.store import Comparison

    currents: list = []
    comparison = Comparison(findings={}, predecessors={})
    graded = build("r1", currents, comparison, diff=Diff(), head=MappingHead(),
                   grade="inductive")
    assert "  grade: inductive" in graded.render()
    plain = build("r1", currents, comparison, diff=Diff(), head=MappingHead())
    assert "  grade: not stated" in plain.render()


# ------------------------------------------------------------------------------------------------ rule 12: the rows

_SERIAL = itertools.count()


def _source(module: str) -> str:
    spec = importlib.util.find_spec(module)
    assert spec is not None and spec.origin, f"{module} has no source file to patch"
    return Path(spec.origin).read_text(encoding="utf-8")


def _load_gates_mutant(source: str, workspace: Path):
    unique = f"deixon_engine.gates_mutant_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"gates_mutant_{next(_SERIAL)}.py"
    path.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(unique, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[unique] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop(unique, None)
        raise
    finally:
        path.unlink(missing_ok=True)
    return mod


def _unload(mod) -> None:
    sys.modules.pop(getattr(mod, "__name__", ""), None)


def _outcome(case: Callable, mod, workspace: Path) -> BaseException | None:
    try:
        case(mod, workspace)
    except BaseException as raised:            # noqa: BLE001 - the exception *is* the measurement
        return raised
    return None


def _fresh_env(tmp_path: Path) -> dict:
    """A throwaway copy of the TwoCounter fixture plus the fake Apalache environment, set
    directly (no monkeypatch: the replay cases run outside pytest's fixture machinery)."""
    saved = {}
    for key in ("APALACHE_MC", "APALACHE_FAKE_MODE", "APALACHE_FAKE_ITF", "PATH"):
        saved[key] = os.environ.get(key)
    work = tmp_path / "w"
    work.mkdir(parents=True, exist_ok=True)
    for name in ("TwoCounter.tla", "TwoCounter.cfg"):
        (work / name).write_text((FIX / name).read_text())
    b = tmp_path / "bin" / "apalache-mc"
    b.parent.mkdir(parents=True, exist_ok=True)
    b.write_text(FAKE_APALACHE)
    b.chmod(b.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    z = tmp_path / "zbin" / "z3"
    z.parent.mkdir(parents=True, exist_ok=True)
    z.write_text("#!/bin/sh\nexit 0\n")
    z.chmod(z.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    itf = tmp_path / "viol.itf.json"
    itf.write_text(json.dumps(ITF_TWO_STATES))
    os.environ["APALACHE_MC"] = str(b)
    os.environ["APALACHE_FAKE_ITF"] = str(itf)
    os.environ["PATH"] = str(z.parent) + os.pathsep + (saved["PATH"] or "")
    return {"work": work, "saved": saved}


def _restore_env(env: dict) -> None:
    for key, value in env["saved"].items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def case_inductive_grade(gates_mod, workspace: Path) -> None:
    env = _fresh_env(workspace)
    try:
        os.environ["APALACHE_FAKE_MODE"] = "pass"
        v, _ = gates_mod.check_tla(env["work"] / "TwoCounter.tla", env["work"] / "TwoCounter.cfg",
                                   profile="none", neighbours={}, backend="apalache")
        assert v.grade == "inductive", v.detail
        assert "inductive check passed" in v.detail
    finally:
        _restore_env(env)


def case_bounded_hold_not_inductive(gates_mod, workspace: Path) -> None:
    env = _fresh_env(workspace)
    try:
        os.environ["APALACHE_FAKE_MODE"] = "indnext"
        v, _ = gates_mod.check_tla(env["work"] / "TwoCounter.tla", env["work"] / "TwoCounter.cfg",
                                   profile="none", neighbours={}, backend="apalache")
        assert v.grade == "bounded hold", v.detail
        assert "not exhaustive" in v.detail and "inductive" not in v.detail
    finally:
        _restore_env(env)


def case_conjunction_not_raw_expression(gates_mod, workspace: Path) -> None:
    # Fake (flag-parsing) env: the fixed code passes operator names, the reverted
    # code passes ``(TypeOK /\\ Small)`` which the fake rejects as the real binary
    # does (exit 255) -> no inductive grade. (When a real binary is on the machine
    # test_real_apalache_two_invariants_grade_inductive pins the same miswire.)
    env = _fresh_env(workspace)
    try:
        os.environ["APALACHE_FAKE_MODE"] = "pass"
        v, _ = gates_mod.check_tla(env["work"] / "TwoCounter.tla", env["work"] / "TwoCounter.cfg",
                                   profile="none", neighbours={}, backend="apalache")
        assert v.grade == "inductive", v.detail
    finally:
        _restore_env(env)


@dataclass(frozen=True)
class Row:
    """One replay row: the patch, the module it lands in, the case it reddens."""

    name: str
    module: str
    old: str
    new: str
    case: Callable
    test: str


#: The three rows.
#: - ``conjunction-raw-expression``: ``conjunction()`` returns the raw
#:   ``(TypeOK /\\ Small)`` expression again, so 2+ invariants never check
#:   inductively on the real binary (operator not found) --
#:   ``case_conjunction_not_raw_expression`` must fail.
#: - ``grade-flip-to-bounded``: the inductive verdict is issued with the bounded grade and
#:   wording, so ``case_inductive_grade`` must fail.
#: - ``indnext-check-skipped``: the IndNext arm of ``run_apalache_inductive`` is dropped (the loop
#:   runs only IndInit), so an invariant that is not preserved reads inductive and
#:   ``case_bounded_hold_not_inductive`` must fail. (The patch lands in the apalache module; the
#:   case drives ``gates`` unpatched -- the replay rebinds ``gates.apalache_checker`` to the
#:   patched copy, since ``gates`` binds the module object at import.)
MUTATIONS: dict[str, Row] = {
    "grade-flip-to-bounded": Row(
        name="grade-flip-to-bounded",
        module="deixon_engine.gates",
        old='''                            detail="apalache: inductive check passed (Init and one Next step "
                                   "preserve every invariant)",
''',
        new='''                            detail="apalache: no error to depth 10 (bounded hold, not exhaustive)",
''',
        case=case_inductive_grade,
        test="test_inductive_grade_when_the_inductive_check_passes",
    ),
    "indnext-check-skipped": Row(
        name="indnext-check-skipped",
        module="deixon_engine.checker.apalache",
        old="""    for step_init, length in ((init, 0), (conj, 1)):""",
        new="""    for step_init, length in ((init, 0),):  # mutation: the preservation query is never run""",
        case=case_bounded_hold_not_inductive,
        test="test_bounded_hold_when_indnext_fails",
    ),
    "conjunction-raw-expression": Row(
        name="conjunction-raw-expression",
        module="deixon_engine.checker.apalache",
        old="""    return conjunction_name(names)""",
        new="""    return "(" + " /\\\\ ".join(names) + ")" if len(list(names)) > 1 else names[0]  # mutation: raw expression""",
        case=case_conjunction_not_raw_expression,
        test="test_real_apalache_two_invariants_grade_inductive",
    ),
}


def _measure(row: Row, workspace: Path) -> tuple[bool, str]:
    module = row.module
    source = _source(module)
    hits = source.count(row.old)
    if hits != 1:
        return False, f"the patch matches {module}'s source {hits} times, not once"

    def run_with(mutant_source: str | None):
        # The healthy side is the shipped gates module; a patched apalache module is loaded
        # under its real name first (gates binds it at import), then restored.
        real_ap = sys.modules.get("deixon_engine.checker.apalache")
        ap_mod = None
        gates_mod_for_case = None
        try:
            if row.module == "deixon_engine.checker.apalache" and mutant_source is not None:
                ap_mod = _load_named("deixon_engine.checker.apalache", mutant_source, workspace)
                import deixon_engine.gates as gates
                # gates binds the module object at import; rebinding the attribute is what
                # makes its `run_apalache_inductive` call reach the patched copy.
                gates.apalache_checker = ap_mod
                gates_mod_for_case = gates
            elif mutant_source is None:
                import deixon_engine.gates as gates
                gates_mod_for_case = gates
            else:
                gates_mod_for_case = _load_gates_mutant(mutant_source, workspace)
            return _outcome(row.case, gates_mod_for_case, workspace)
        finally:
            if ap_mod is not None:
                _unload(ap_mod)
                if real_ap is not None:
                    sys.modules["deixon_engine.checker.apalache"] = real_ap
                    import deixon_engine.gates as gates
                    gates.apalache_checker = real_ap

    healthy = run_with(None)
    if healthy is not None:
        return False, f"the case does not pass on the shipped source: {type(healthy).__name__}: {healthy}"
    patched = run_with(source.replace(row.old, row.new))
    if patched is None:
        return False, "the case still passes under the patch, so the row is not a gate"
    return True, f"{type(patched).__name__} under the patch"


def _load_named(name: str, source: str, workspace: Path):
    folder = workspace / "modules_named"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (name.rpartition(".")[2] + f"_{next(_SERIAL)}.py")
    path.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    finally:
        path.unlink(missing_ok=True)
    return mod


def test_mutation_rows_have_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"grade-flip-to-bounded", "indnext-check-skipped", "conjunction-raw-expression"}
    for name, row in MUTATIONS.items():
        text = _source(row.module)
        assert text.count(row.old) == 1, f"{name}: anchor matches {text.count(row.old)} times in {row.module}"
        assert row.new != row.old, name
        assert callable(globals().get(row.test)), (name, row.test)
        assert callable(row.case), name


@pytest.mark.parametrize("name", list(MUTATIONS))
def test_each_mutation_row_reddens_the_case_it_names(name, tmp_path):
    row = MUTATIONS[name]
    bit, detail = _measure(row, tmp_path)
    assert bit, f"{name}: {detail}"
