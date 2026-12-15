"""Static confirmation of Go counterexamples through the query interface.

Small specs written here, checked by TLC (``checker.tlc.run_tlc``), confirmed by ``confirm_go`` against the Go
fixture ``tests/fixtures/go/confirm`` (extracted, never compiled or run). The lost-update template mirrors Java's:
threads ``a`` and ``b`` read ``x`` into a ghost, then write it back plus one; which code each step runs is the
actions' ``@code`` tags, so one template gives every verdict. The ABBA template deadlocks two lock orders.
"""

import importlib
import importlib.util
import itertools
import shutil
import sys
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures" / "go" / "confirm"
pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")

TEMPLATE = r"""---- MODULE {name} ----
EXTENDS Integers

VARIABLES
    \* @origin agent
    {xtag}
    x,
    \* @origin agent
    \* @ghost
    tmp,
    \* @origin agent
    \* @ghost
    pc

\* @origin agent
vars == <<x, tmp, pc>>

\* @origin agent
Init == x = 0 /\ tmp = [t \in {{"a", "b"}} |-> 0] /\ pc = [t \in {{"a", "b"}} |-> "r"]

\* @origin agent
{atag}
ReadA == pc["a"] = "r" /\ tmp' = [tmp EXCEPT !["a"] = x] /\ pc' = [pc EXCEPT !["a"] = "w"] /\ UNCHANGED x

\* @origin agent
{atag}
WriteA == pc["a"] = "w" /\ x' = tmp["a"] + 1 /\ pc' = [pc EXCEPT !["a"] = "done"] /\ UNCHANGED tmp

\* @origin agent
{btag}
ReadB == pc["b"] = "r" /\ tmp' = [tmp EXCEPT !["b"] = x] /\ pc' = [pc EXCEPT !["b"] = "w"] /\ UNCHANGED x

\* @origin agent
{btag}
WriteB == pc["b"] = "w" /\ x' = tmp["b"] + 1 /\ pc' = [pc EXCEPT !["b"] = "done"] /\ UNCHANGED tmp

\* @origin agent
TypeOK == x \in 0..2 /\ tmp \in [{{"a", "b"}} -> 0..2] /\ pc \in [{{"a", "b"}} -> {{"r", "w", "done"}}]

\* @origin agent
Next == ReadA \/ WriteA \/ ReadB \/ WriteB

\* @origin agent
\* No lost update: once both threads are done, both increments are counted.
NoLostUpdate == (pc["a"] = "done" /\ pc["b"] = "done") => x = 2

====
"""

ABBA = r"""---- MODULE {name} ----
EXTENDS Integers

VARIABLES
    \* @origin agent
    \* @code mutex:muA
    heldA,
    \* @origin agent
    \* @code mutex:muB
    heldB,
    \* @origin agent
    \* @ghost
    pc

\* @origin agent
vars == <<heldA, heldB, pc>>

\* @origin agent
Init == heldA = "free" /\ heldB = "free"
    /\ pc = [t \in {{"a", "b"}} |-> IF t = "a" THEN "graba1" ELSE "grabb2"]

\* @origin agent
\* @code {afirst}
\* @at counter.go: "{afrag}" occurrence {aocc}
GrabA1 == pc["a"] = "graba1" /\ heldA = "free" /\ heldA' = "a" /\ pc' = [pc EXCEPT !["a"] = "grabb1"] /\ UNCHANGED heldB

\* @origin agent
\* @code {afirst}
\* @at counter.go: "{asecond}" occurrence {aocc2}
GrabB1 == pc["a"] = "grabb1" /\ heldB = "free" /\ heldB' = "a" /\ pc' = [pc EXCEPT !["a"] = "rela"] /\ UNCHANGED heldA

\* @origin agent
\* @code {afirst}
\* @at counter.go: "{arel}" occurrence {aocc3}
RelA == pc["a"] = "rela" /\ heldA' = "free" /\ heldB' = "free" /\ pc' = [pc EXCEPT !["a"] = "done"]

\* @origin agent
\* @code {bfirst}
\* @at counter.go: "{bfrag}" occurrence {bocc}
GrabB2 == pc["b"] = "grabb2" /\ heldB = "free" /\ heldB' = "b" /\ pc' = [pc EXCEPT !["b"] = "graba2"] /\ UNCHANGED heldA

\* @origin agent
\* @code {bfirst}
\* @at counter.go: "{bsecond}" occurrence {bocc2}
GrabA2 == pc["b"] = "graba2" /\ heldA = "free" /\ heldA' = "b" /\ pc' = [pc EXCEPT !["b"] = "relb"] /\ UNCHANGED heldB

\* @origin agent
\* @code {bfirst}
\* @at counter.go: "{brel}" occurrence {bocc3}
RelB == pc["b"] = "relb" /\ heldA' = "free" /\ heldB' = "free" /\ pc' = [pc EXCEPT !["b"] = "done"]

\* @origin agent
TypeOK == heldA \in {{"free", "a", "b"}} /\ heldB \in {{"free", "a", "b"}}
    /\ pc \in [{{"a", "b"}} -> {{"graba1", "grabb1", "rela", "grabb2", "graba2", "relb", "done"}}]

\* @origin agent
Done == pc["a"] = "done" /\ pc["b"] = "done" /\ UNCHANGED <<heldA, heldB, pc>>

\* @origin agent
Next == GrabA1 \/ GrabB1 \/ RelA \/ GrabB2 \/ GrabA2 \/ RelB \/ Done

\* No deadlock freedom check: TLC must report deadlock.
====
"""


@pytest.fixture(scope="module")
def q():
    from deixon_engine.queries import GoQueries
    return GoQueries(FIX)


def _confirm(q, tmp_path, name, a, b, x="Total"):
    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.confirm_go import confirm_counterexample
    xtag = f"\\* @code {x}"
    tag = lambda f: f"\\* @code {f}" if f else "\\* an environment step: no project function"   # noqa: E731
    spec = tmp_path / f"{name}.tla"
    spec.write_text(TEMPLATE.format(name=name, xtag=xtag, atag=tag(a), btag=tag(b)))
    cfg = tmp_path / f"{name}.cfg"
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", run.message
    return confirm_counterexample(q, run, spec, cfg)


LIT = "Run$func#16:5"          # the `go func() { Add() }()` literal, cited with # (an @ ends a tag)


def test_a_goroutine_against_a_direct_call_is_confirmed(q, tmp_path):
    c = _confirm(q, tmp_path, "LostUpdate", LIT, "Add")
    assert c.verdict == "confirmed" and c.evidence == "statically confirmed" and c.runtime == "go"
    assert any("Go memory model" in a for a in c.assumptions)
    assert c.depends_on and all("by class, not by instance" in d for d in c.depends_on)


def test_two_caller_funcs_depend_on_sharing(q, tmp_path):
    c = _confirm(q, tmp_path, "Callers", "Bump", "Bump")
    assert c.verdict == "confirmed" and c.depends_on and "sharing" in c.depends_on[0]


def test_a_lock_both_steps_enter_with_refutes(q, tmp_path):
    c = _confirm(q, tmp_path, "Held", "Counter.addLocked", "Counter.addLocked", x="Counter.n")
    assert c.verdict == "refuted" and any("Counter.mu" in r for r in c.reasons)


def test_a_step_whose_code_never_writes_the_variable_mismatches(q, tmp_path):
    from deixon_engine.index.go import extract
    raw = extract(FIX)
    assert "Total" not in {a["state"] for f in raw["functions"] if f["q"] == "TakeAB"
                           for a in f["accesses"] if a["rw"] == "write"}
    c = _confirm(q, tmp_path, "Mismatch", LIT, "TakeAB")
    assert c.verdict == "mismatch" and any("abstraction mismatch" in r for r in c.uncertain)


def test_an_environment_step_leaves_it_uncertain(q, tmp_path):
    c = _confirm(q, tmp_path, "Env", LIT, None)
    assert c.verdict == "uncertain" and any("environment step" in r for r in c.uncertain)


def test_a_holding_spec_refuses_with_no_counterexample(q, tmp_path):
    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.confirm import ConfirmRefused
    from deixon_engine.confirm_go import confirm_counterexample
    spec = tmp_path / "Holds.tla"
    text = TEMPLATE.format(name="Holds", xtag="\\* @code Total", atag="\\* @code Add",
                           btag="\\* @code Add").replace("=> x = 2", "=> x <= 2")
    text = text.replace("Next == ReadA \\/ WriteA \\/ ReadB \\/ WriteB",
                        "Done == /\\ pc[\"a\"] = \"done\" /\\ pc[\"b\"] = \"done\" /\\ UNCHANGED vars\n\n"
                        "Next == ReadA \\/ WriteA \\/ ReadB \\/ WriteB \\/ Done")
    spec.write_text(text)
    cfg = tmp_path / "Holds.cfg"
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "clean", run.message
    with pytest.raises(ConfirmRefused):
        confirm_counterexample(q, run, spec, cfg)


def test_the_shared_core_refuses_directly(q, tmp_path):
    """Rule 2: ``confirm_through_queries`` raises (also covered through the entries above)."""
    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.confirm import ConfirmRefused
    from deixon_engine.confirm_java import confirm_through_queries
    from deixon_engine.queries import GMM
    spec = tmp_path / "Core.tla"
    text = TEMPLATE.format(name="Core", xtag="\\* @code Total", atag="\\* @code Add",
                           btag="\\* @code Add")
    text = text.replace("Next == ReadA \\/ WriteA \\/ ReadB \\/ WriteB",
                        "Done == /\\ pc[\"a\"] = \"done\" /\\ pc[\"b\"] = \"done\" /\\ UNCHANGED vars\n\n"
                        "Next == ReadA \\/ WriteA \\/ ReadB \\/ WriteB \\/ Done")
    spec.write_text(text)
    cfg = tmp_path / "Core.cfg"
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\n")
    run = run_tlc(spec, cfg)
    with pytest.raises(ConfirmRefused):
        confirm_through_queries(q, run, spec, cfg, lang="go", memmodel=GMM, kind_note="k")


def test_module_check_and_confirm_run_through_mcp(tmp_path):
    import shutil

    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.index.go import go_inputs
    from deixon_engine.layout import module_spec_dir
    from deixon_engine.mcp.server import build_server
    root = tmp_path / "tree"
    shutil.copytree(FIX, root)
    note_stateless(str(root), "go confirm tests run outside a run")
    idx = go_inputs(str(root)).index
    b = idx.bundles[0]
    d = module_spec_dir(idx, b)
    d.mkdir(parents=True, exist_ok=True)
    (d / "LostUpdate.tla").write_text(TEMPLATE.format(name="LostUpdate", xtag="\\* @code Counter.n",
                                                      atag="\\* @code Counter.Set", btag="\\* @code Counter.Set"))
    (d / "LostUpdate.cfg").write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    bundle = "+".join(b)
    mc = tools["module_check"].fn(root=str(root), bundle=bundle, module="LostUpdate", cfg="LostUpdate.cfg")
    assert "refused" not in mc and mc["outcome"] == "violated"
    out = tools["confirm_counterexample"].fn(root=str(root), bundle=bundle, module="LostUpdate",
                                             cfg="LostUpdate.cfg")
    assert out["confirmation"]["verdict"] == "confirmed"
    assert out["confirmation"]["runtime"] == "go"


def test_abba_deadlock_confirms(q, tmp_path):
    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.confirm_go import confirm_counterexample
    spec = tmp_path / "ABBA.tla"
    spec.write_text(ABBA.format(name="ABBA", afirst="TakeAB", bfirst="TakeBA", afrag="muA.Lock()", aocc=1,
                                asecond="muB.Lock()", aocc2=1, arel="muB.Unlock()", aocc3=1, bfrag="muB.Lock()",
                                bocc=2, bsecond="muA.Lock()", bocc2=2, brel="muA.Unlock()", bocc3=2))
    cfg = tmp_path / "ABBA.cfg"
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "deadlock", run.message
    c = confirm_counterexample(q, run, spec, cfg)
    assert c.verdict == "confirmed" and c.evidence == "statically confirmed"
    assert any("Go memory model" in a for a in c.assumptions)

# ---------------------------------------------------------------- the replay row


def _probe_real_defect_confirmed(confirm_module, q, tmp_path):
    """A real Go defect (the two-lock ABBA deadlock) is confirmed end to end and quotes its file:line."""
    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.confirm import ConfirmRefused
    tmp_path.mkdir(parents=True, exist_ok=True)
    spec = tmp_path / "ABBA.tla"
    spec.write_text(ABBA.format(name="ABBA", afirst="TakeAB", bfirst="TakeBA", afrag="muA.Lock()", aocc=1,
                                asecond="muB.Lock()", aocc2=1, arel="muB.Unlock()", aocc3=1, bfrag="muB.Lock()",
                                bocc=2, bsecond="muA.Lock()", bocc2=2, brel="muA.Unlock()", bocc3=2))
    cfg = tmp_path / "ABBA.cfg"
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "deadlock", run.message
    try:
        c = confirm_module.confirm_counterexample(q, run, spec, cfg)
    except ConfirmRefused as exc:
        raise AssertionError(f"a real Go defect was refused instead of confirmed: {exc}")
    assert c.verdict == "confirmed" and c.evidence == "statically confirmed" and c.runtime == "go", \
        (c.verdict, c.evidence, c.reasons)
    loc = c.locations.get("GrabA1") or {}
    assert loc.get("file") == "counter.go" and loc.get("line") == 56, loc
    lines = (FIX / "counter.go").read_text().splitlines()
    assert "muA.Lock()" in lines[55], lines[55]
    reasons = [e.reason for e in c.effects] + [ch.reason for p in c.preemptions for ch in p.checks]
    assert any("counter.go:57" in r and "counter.go:63" in r for r in reasons), reasons


def test_a_real_go_defect_confirms_with_its_file_and_line_quote(q, tmp_path):
    from deixon_engine import confirm_go
    _probe_real_defect_confirmed(confirm_go, q, tmp_path)


#: Rule 12's replay: the row makes a real Go defect a refusal only, so confirmation no longer answers the
#: real defect. The anchor occurs exactly once in the shipped module.
MUTATIONS = {
    "a-real-defect-confirmed-by-a-refusal-only": {
        "module": "deixon_engine.confirm_go",
        "old": ('    return confirm_through_queries(q, run, spec, cfg, subject=subject, pc_var=pc_var, lang="go", '
                'memmodel=GMM,\n'
                "                                   kind_note=\"not decided for Go: the whole-call re-check is Python's\")\n"),
        "new": ('    from .confirm import ConfirmRefused\n'
                '    raise ConfirmRefused("mutation: a real Go defect is refused instead of confirmed")\n'),
        "test": "test_a_real_go_defect_confirms_with_its_file_and_line_quote",
        "probe": _probe_real_defect_confirmed,
    },
}

_SERIAL = itertools.count()


def _mutant_module(qualname: str, needle: str, replacement: str, workspace: Path):
    """``qualname``'s module with one textual patch, loaded under a unique in-package name."""
    source = Path(importlib.import_module(qualname).__file__).read_text(encoding="utf-8")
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


def test_every_mutation_row_bites(q, tmp_path):
    """The probe passes on the shipped module and fails with AssertionError on the patched copy."""
    assert set(MUTATIONS) == {"a-real-defect-confirmed-by-a-refusal-only"}
    from deixon_engine import confirm_go as shipped
    for name, row in sorted(MUTATIONS.items()):
        assert row["test"] in globals(), f"{name} names no test in this file: {row['test']}"
        row["probe"](shipped, q, tmp_path / name / "healthy")
        mutant = _mutant_module(row["module"], row["old"], row["new"], tmp_path / name)
        try:
            with pytest.raises(AssertionError):
                row["probe"](mutant, q, tmp_path / name / "mutant")
        finally:
            sys.modules.pop(mutant.__name__, None)
