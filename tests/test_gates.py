"""The gates: the only path from a spec to a verdict, and every way they refuse."""
import sys
import subprocess
import os

import shutil
from pathlib import Path

import pytest

from conftest import write_tla
from deixon_engine.checker import alloy as alloy_checker
from deixon_engine.checker import process
from deixon_engine.errors import BackendUnavailable, LintRejected, SpecError
from deixon_engine.gates import OverconstrainedModel, check_alloy, check_tla
from deixon_engine.verdict import Verdict

NONE = dict(profile="none", neighbours={})

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()


def _have_real_backend() -> bool:
    if shutil.which("java") is None or shutil.which("javac") is None:
        return False
    try:
        from deixon_engine.tools.fetch import resolve_jar
        return all(resolve_jar(name, fetch=False) is not None for name in ("tla2tools.jar", "alloy.jar"))
    except Exception:
        return False


needs_java = pytest.mark.skipif(not _have_real_backend(), reason="needs a JDK and the pinned solver jars")


@needs_java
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


@needs_java
def test_check_tla_refuses_a_spec_a_run_lint_rejects(tmp_path, fix):
    m = (fix / "clean" / "Reservation.tla").read_text().replace(
        "Init == stock = MaxStock", "Init == stock = MaxStock /\\ MaxStock = 99")
    mp, cp = write_tla(tmp_path, "Reservation", m, (fix / "clean" / "Reservation.cfg").read_text())
    with pytest.raises(LintRejected) as e:
        check_tla(mp, cp, **NONE, timeout=120)
    assert "TLA-ONE-STATE" in {f.code for f in e.value.findings}


@needs_java
def test_check_tla_raises_spec_error_when_tlc_cannot_check(tmp_path, fix):
    m = (fix / "clean" / "Reservation.tla").read_text().replace("Conserved == stock + reserved = MaxStock",
                                                                "Conserved == stock + reserved = Undefined")
    mp, cp = write_tla(tmp_path, "Reservation", m, (fix / "clean" / "Reservation.cfg").read_text())
    with pytest.raises(SpecError):
        check_tla(mp, cp, **NONE, timeout=120)


@needs_java
def test_broken_bound_is_reported_as_a_type_invariant_violation(fix):
    v, _ = check_tla(fix / "seeded" / "BrokenBound.tla", fix / "seeded" / "BrokenBound.cfg", **NONE, timeout=120)
    assert (v.outcome, v.violated) == ("violated", "TypeOK")


@needs_java
def test_liveness_counterexample_at_the_bound_is_labelled_an_artefact(fix):
    v, _ = check_tla(fix / "seeded" / "RetryArtefact.tla", fix / "seeded" / "RetryArtefact.cfg", **NONE, timeout=120)
    assert v.violated == "EventuallyOk"
    assert len(v.artefacts) == 1 and v.artefacts[0].startswith("bound artefact") and "Max=3" in v.artefacts[0]


@needs_java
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


@needs_java
def test_alloy_parse_error_is_spec_error(tmp_path):
    bad = tmp_path / "bad.als"
    bad.write_text("module bad\nsig A { f: B }\n")
    with pytest.raises(SpecError):
        alloy_checker.run_alloy(bad, timeout=120)


@needs_java
def test_check_alloy_clean_model_names_its_scopes(fix):
    v, cmds = check_alloy(fix / "clean" / "shipping.als", **NONE, mode="code", timeout=120)
    assert v.outcome == "clean" and v.bounds == {"Witness": "for 3", "UnpaidNeverShips": "for 3"}


@needs_java
def test_check_alloy_refuses_an_overconstrained_model_with_its_core(tmp_path):
    from test_lints_alloy import CONFLICT
    p = tmp_path / "conflict.als"
    p.write_text(CONFLICT)
    with pytest.raises(OverconstrainedModel) as e:
        check_alloy(p, **NONE, timeout=120)
    assert {c.name for c in e.value.core["Witness"]} == {"EveryCustomerOrdered", "SomeCustomerIdle"}
    assert "@req R3" in str(e.value) or "R3" in str(e.value)


@needs_java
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


def test_a_tlc_timeout_is_a_timeout_verdict_not_a_clean_one(monkeypatch, fix):
    """A timeout stays a timeout: it is never promoted to a clean verdict."""
    import deixon_engine.gates as gates
    from deixon_engine.checker.process import ProcessResult
    from deixon_engine.checker.tlc import TLCRun
    timeout_run = TLCRun("timeout", None, None, None, None, None, (), None, {}, False,
                         "TLC was stopped by the timeout", ProcessResult(None, "", "", True, 60.0))
    monkeypatch.setattr(gates, "run_tlc", lambda *a, **k: timeout_run)
    v, run = check_tla(fix / "clean" / "Reservation.tla", fix / "clean" / "Reservation.cfg",
                       **NONE, timeout=60, backend="tlc", falsify=False)
    assert run is timeout_run and run.outcome == "timeout"
    assert v.outcome == "timeout", f"a timeout was promoted to verdict {v.outcome}"


def test_a_gated_tool_with_no_jar_is_backend_unavailable_never_clean(monkeypatch, fix):
    """A gated tool whose solver jar is missing refuses; it never fabricates a clean verdict."""
    from deixon_engine.checker import tlc

    def _missing(name):
        raise BackendUnavailable(f"{name} is missing")

    monkeypatch.setattr(tlc, "jar", _missing)
    with pytest.raises(BackendUnavailable):
        check_tla(fix / "clean" / "Reservation.tla", fix / "clean" / "Reservation.cfg",
                  **NONE, timeout=120, falsify=False)


REAL_RUN_TESTS = (
    "test_clean_spec_gets_a_verdict_that_names_its_bounds",
    "test_check_tla_refuses_a_spec_a_run_lint_rejects",
    "test_check_tla_raises_spec_error_when_tlc_cannot_check",
    "test_broken_bound_is_reported_as_a_type_invariant_violation",
    "test_liveness_counterexample_at_the_bound_is_labelled_an_artefact",
    "test_real_liveness_bug_ending_at_the_bound_is_not_labelled_an_artefact",
    "test_alloy_parse_error_is_spec_error",
    "test_check_alloy_clean_model_names_its_scopes",
    "test_check_alloy_refuses_an_overconstrained_model_with_its_core",
    "test_check_alloy_refuses_asserts_true_by_declarations",
)
UNAVAILABILITY_TESTS = (
    "test_missing_java_is_backend_unavailable_never_a_pass",
    "test_missing_jar_is_backend_unavailable",
    "test_unstartable_binary_is_backend_unavailable",
    "test_missing_javac_blocks_the_alloy_helper",
    "test_tlc_that_cannot_load_is_backend_unavailable",
)
_NO_JAVA_PYTEST = (
    "import sys, pytest\n"
    "from deixon_engine.checker import process\n"
    "process._install_roots = lambda: []\n"
    "raise SystemExit(pytest.main(sys.argv[1:]))\n"
)


def test_the_real_run_pair_skips_without_java_while_the_refusals_still_pass():
    """With no Java or jars, every real-run test skips and every unavailability test still passes.

    Deleting a real-run test's skipif leaves it running without a backend, where it fails instead of
    skipping; the pair is only a pair while both directions hold."""
    targets = [f"{HERE}::{name}" for name in (*REAL_RUN_TESTS, *UNAVAILABILITY_TESTS)]
    env = {k: v for k, v in os.environ.items() if k not in ("JAVA_HOME", "DEIXON_JAVA")}
    env["PATH"] = ""
    env["PYTHONPATH"] = str(ROOT / "src") + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    result = subprocess.run(
        [sys.executable, "-c", _NO_JAVA_PYTEST, *targets, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header", "-rs"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
    out = result.stdout + result.stderr
    assert result.returncode == 0, out[-3000:]
    assert f"{len(REAL_RUN_TESTS)} skipped" in out, out[-2000:]
    assert f"{len(UNAVAILABILITY_TESTS)} passed" in out, out[-2000:]


# ---------------------------------------------------------------- rule 12: mutation rows and replay

MUTATIONS = {
    "timeout-promoted-to-a-verdict": (
        "gates.py",
        '    outcome = {"clean": "clean", "invariant": "violated", "property": "violated",\n               "deadlock": "deadlock", "timeout": "timeout"}[run.outcome]\n',
        '    outcome = {"clean": "clean", "invariant": "violated", "property": "violated",\n               "deadlock": "deadlock", "timeout": "clean"}[run.outcome]  # mutation: a timeout promoted to a verdict\n',
        "test_a_tlc_timeout_is_a_timeout_verdict_not_a_clean_one",
    ),
    "missing-backend-reported-clean": (
        "gates.py",
        "    run = run_tlc(module, cfg, timeout=timeout, library=library)\n",
        "    try:\n"
        "        run = run_tlc(module, cfg, timeout=timeout, library=library)\n"
        "    except Exception as exc:   # mutation: a missing backend is reported clean\n"
        "        if type(exc).__name__ == \"BackendUnavailable\":\n"
        "            return Verdict(tool=\"tlc\", outcome=\"clean\", subject=mod.name, bounds=dict(conf.constants),\n"
        "                           profile=profile, neighbours=dict(neighbours)), TLCRun(\n"
        "                \"clean\", None, 0, None, None, None, (), None, {}, False,\n"
        "                \"mutation: missing backend reported clean\", None)\n"
        "        raise\n",
        "test_a_gated_tool_with_no_jar_is_backend_unavailable_never_clean",
    ),
    "skipif-deleted-from-the-real-run-pair": (
        "tests/test_gates.py",
        "@needs_java\ndef test_clean_spec_gets_a_verdict_that_names_its_bounds(fix):\n",
        "def test_clean_spec_gets_a_verdict_that_names_its_bounds(fix):\n",
        "test_the_real_run_pair_skips_without_java_while_the_refusals_still_pass",
    ),
}


def _mutation_source(rel: str) -> Path:
    return ROOT / rel if rel.startswith("tests/") else ROOT / "src" / "deixon_engine" / rel


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {
        "timeout-promoted-to-a-verdict",
        "missing-backend-reported-clean",
        "skipif-deleted-from-the-real-run-pair",
    }
    assert len(MUTATIONS) == 3
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = _mutation_source(rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file(s), which are real patched copies."""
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
    """A whole engine under ``dest``, symlinked to the worktree's with only ``patches`` differing."""
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _mutant_with_test(dest: Path, rel: str, patched_test: str) -> Path:
    """A tree for a row that patches a test file: the engine and tests symlinked, the test file copied patched."""
    dest.mkdir(parents=True, exist_ok=True)
    engine = ROOT / "src" / "deixon_engine"
    (dest / "deixon_engine").symlink_to(engine)
    (dest / "src").mkdir()
    (dest / "src" / "deixon_engine").symlink_to(engine)
    tests = dest / "tests"
    tests.mkdir()
    for child in sorted((ROOT / "tests").iterdir()):
        if child.name == "__pycache__":
            continue
        if child.name == Path(rel).name:
            (tests / child.name).write_text(patched_test, encoding="utf-8")
        else:
            (tests / child.name).symlink_to(child)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE, cwd: Path = ROOT) -> subprocess.CompletedProcess:
    """One test of ``path``, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=cwd, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=cwd, env=env, capture_output=True, text=True, timeout=900)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """Every row makes its named test fail; an unpatched copy passes the control first."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        if rel.startswith("tests/"):
            source = (ROOT / rel).read_text()
            patched = source.replace(old, new, 1)
            dest = _mutant_with_test(tmp_path / name, rel, patched)
            result = _pytest(test_name, dest, path=dest / rel, cwd=dest)
        else:
            result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest(" or ".join(row[3] for row in MUTATIONS.values()), _mutant(tmp_path / "control", {}))
    print(f"\n[mutation] control -> {' or '.join(row[3] for row in MUTATIONS.values())}: "
          f"{_summary(control.stdout)}")
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived
