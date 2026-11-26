"""The gates: the only path from a spec to a verdict, and every way they refuse."""

import shutil

import pytest

from conftest import write_tla
from deixon_engine.checker import alloy as alloy_checker
from deixon_engine.checker import process
from deixon_engine.errors import BackendUnavailable, LintRejected, SpecError
from deixon_engine.gates import OverconstrainedModel, check_alloy, check_tla
from deixon_engine.verdict import Verdict

NONE = dict(profile="none", neighbours={})


def test_clean_spec_gets_a_verdict_that_names_its_bounds(fix):
    v, _ = check_tla(fix / "clean" / "Reservation.tla", fix / "clean" / "Reservation.cfg", **NONE, timeout=120)
    assert v.outcome == "clean"
    assert v.bounds == {"MaxStock": "3"}
    assert "MaxStock=3" in v.strength() and "profile: none" in v.strength()


def test_check_tla_refuses_a_spec_a_static_lint_rejects(fix):
    d = fix / "corpus" / "TLA-CONSTRAINT"
    with pytest.raises(LintRejected) as e:
        check_tla(d / "spec.tla", d / "spec.cfg", **NONE)
    assert "TLA-CONSTRAINT" in {f.code for f in e.value.findings}


def test_check_tla_refuses_a_spec_a_run_lint_rejects(tmp_path, fix):
    m = (fix / "clean" / "Reservation.tla").read_text().replace(
        "Init == stock = MaxStock", "Init == stock = MaxStock /\\ MaxStock = 99")
    mp, cp = write_tla(tmp_path, "Reservation", m, (fix / "clean" / "Reservation.cfg").read_text())
    with pytest.raises(LintRejected) as e:
        check_tla(mp, cp, **NONE, timeout=120)
    assert "TLA-ONE-STATE" in {f.code for f in e.value.findings}


def test_check_tla_raises_spec_error_when_tlc_cannot_check(tmp_path, fix):
    m = (fix / "clean" / "Reservation.tla").read_text().replace("Conserved == stock + reserved = MaxStock",
                                                                "Conserved == stock + reserved = Undefined")
    mp, cp = write_tla(tmp_path, "Reservation", m, (fix / "clean" / "Reservation.cfg").read_text())
    with pytest.raises(SpecError):
        check_tla(mp, cp, **NONE, timeout=120)


def test_broken_bound_is_reported_as_a_type_invariant_violation(fix):
    v, _ = check_tla(fix / "seeded" / "BrokenBound.tla", fix / "seeded" / "BrokenBound.cfg", **NONE, timeout=120)
    assert (v.outcome, v.violated) == ("violated", "TypeOK")


def test_liveness_counterexample_at_the_bound_is_labelled_an_artefact(fix):
    v, _ = check_tla(fix / "seeded" / "RetryArtefact.tla", fix / "seeded" / "RetryArtefact.cfg", **NONE, timeout=120)
    assert v.violated == "EventuallyOk"
    assert len(v.artefacts) == 1 and v.artefacts[0].startswith("bound artefact") and "Max=3" in v.artefacts[0]


def test_real_liveness_bug_ending_at_the_bound_is_not_labelled_an_artefact(fix):
    v, _ = check_tla(fix / "seeded" / "RetryNeverOk.tla", fix / "seeded" / "RetryNeverOk.cfg", **NONE, timeout=120)
    assert v.violated == "EventuallyOk" and v.artefacts == ()


def test_missing_java_is_backend_unavailable_never_a_pass(monkeypatch, fix):
    monkeypatch.delenv("JAVA_HOME", raising=False)
    monkeypatch.delenv("DEIXON_JAVA", raising=False)
    monkeypatch.setattr(process, "_install_roots", lambda: [])
    monkeypatch.setenv("PATH", "")
    with pytest.raises(BackendUnavailable):
        process.java()
    with pytest.raises(BackendUnavailable):
        check_tla(fix / "clean" / "Reservation.tla", fix / "clean" / "Reservation.cfg", **NONE)


def test_missing_jar_is_backend_unavailable(monkeypatch, tmp_path):
    from deixon_engine.tools import fetch
    monkeypatch.setattr(process, "TOOLS", tmp_path)
    monkeypatch.setattr(fetch, "package_tools", lambda: tmp_path)
    monkeypatch.setattr(fetch, "cache_dir", lambda: tmp_path / "cache")

    def _offline(url, dest, sha256, *, auth=False):
        raise BackendUnavailable("offline")
    monkeypatch.setattr(fetch, "download", _offline)
    with pytest.raises(BackendUnavailable):
        process.jar("tla2tools.jar")


def test_unstartable_binary_is_backend_unavailable():
    with pytest.raises(BackendUnavailable):
        process.run(["/nonexistent/checker-binary"], timeout=5)


def test_missing_javac_blocks_the_alloy_helper(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    jre = tmp_path / "jre" / "bin"
    jre.mkdir(parents=True)
    (jre / "java").touch()  # a resolved java with no javac sibling: a JRE, not a JDK
    monkeypatch.setattr(process, "_resolve_binary", lambda: jre / "java")
    with pytest.raises(BackendUnavailable):
        alloy_checker._helper_classpath()


def test_alloy_parse_error_is_spec_error(tmp_path):
    bad = tmp_path / "bad.als"
    bad.write_text("module bad\nsig A { f: B }\n")
    with pytest.raises(SpecError):
        alloy_checker.run_alloy(bad, timeout=120)


def test_check_alloy_clean_model_names_its_scopes(fix):
    v, cmds = check_alloy(fix / "clean" / "shipping.als", **NONE, mode="code", timeout=120)
    assert v.outcome == "clean" and v.bounds == {"Witness": "for 3", "UnpaidNeverShips": "for 3"}


def test_check_alloy_refuses_an_overconstrained_model_with_its_core(tmp_path):
    from test_lints_alloy import CONFLICT
    p = tmp_path / "conflict.als"
    p.write_text(CONFLICT)
    with pytest.raises(OverconstrainedModel) as e:
        check_alloy(p, **NONE, timeout=120)
    assert {c.name for c in e.value.core["Witness"]} == {"EveryCustomerOrdered", "SomeCustomerIdle"}
    assert "@req R3" in str(e.value) or "R3" in str(e.value)


def test_check_alloy_refuses_asserts_true_by_declarations(tmp_path):
    from test_lints_alloy import TYPING
    p = tmp_path / "typing.als"
    p.write_text(TYPING)
    with pytest.raises(LintRejected) as e:
        check_alloy(p, **NONE, timeout=120)
    assert {f.code for f in e.value.findings} == {"ALS-DECLARATIONS-ONLY"}


def test_check_alloy_refuses_a_statically_rejected_model(fix):
    with pytest.raises(LintRejected):
        check_alloy(fix / "corpus" / "ALS-NO-WITNESS" / "spec.als", **NONE)


def test_verdict_cannot_be_built_without_its_qualifiers():
    with pytest.raises(TypeError):
        Verdict(tool="tlc", outcome="clean", subject="X", bounds={})  # no profile, no neighbours
    with pytest.raises(ValueError):
        Verdict(tool="tlc", outcome="clean", subject="X", bounds={}, profile="", neighbours={})
    with pytest.raises(ValueError):
        Verdict(tool="tlc", outcome="clean", subject="X", bounds={}, profile="none", neighbours={"Pay": "guessed"})


def test_tlc_that_cannot_load_is_backend_unavailable(monkeypatch, tmp_path, fix):
    from deixon_engine.checker import tlc
    broken = tmp_path / "tla2tools.jar"
    broken.write_bytes(b"not a jar")
    monkeypatch.setattr(tlc, "jar", lambda name: broken)
    with pytest.raises(BackendUnavailable):
        tlc.run_tlc(fix / "clean" / "Reservation.tla", fix / "clean" / "Reservation.cfg", timeout=60)


def test_sany_timeout_is_spec_error(monkeypatch, fix):
    from deixon_engine.checker import tlc
    from deixon_engine.checker.process import ProcessResult
    monkeypatch.setattr(tlc, "run", lambda *a, **k: ProcessResult(None, "", "", True, 60.0))
    with pytest.raises(SpecError):
        tlc.run_sany(fix / "clean" / "Reservation.tla")
