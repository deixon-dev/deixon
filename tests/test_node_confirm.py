"""Static confirmation of Node counterexamples through the query interface.

Small specs written here, checked by TLC (``checker.tlc.run_tlc``), confirmed by ``confirm_node`` against the
Node fixture ``tests/fixtures/node/confirm`` (extracted, never run). The lost-update template mirrors Go's:
threads ``a`` and ``b`` read ``total`` into a ghost, then write it back plus one; which code each step runs is
the actions' ``@code`` tags, so one template gives every verdict. Also the ``trace/points`` node arm (``within``
through ``index/node_ranges``).
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()
FIX = Path(__file__).parent / "fixtures" / "node" / "confirm"


@pytest.fixture(autouse=True)
def _cache_off(monkeypatch):
    monkeypatch.setenv("DX_NODE_CACHE", "0")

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
NoLostUpdate == (pc["a"] = "done" /\ pc["b"] = "done") => (x = 2)

====
"""


@pytest.fixture(scope="module")
def q():
    from deixon_engine.queries import NodeQueries
    return NodeQueries(FIX)


def _confirm(q, tmp_path, name, a, b, x="counter.total"):
    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.confirm_node import confirm_counterexample
    xtag = f"\\* @code {x}"
    tag = lambda f: f"\\* @code {f}" if f else "\\* an environment step: no project function"   # noqa: E731
    spec = tmp_path / f"{name}.tla"
    spec.write_text(TEMPLATE.format(name=name, xtag=xtag, atag=tag(a), btag=tag(b)))
    cfg = tmp_path / f"{name}.cfg"
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", run.message
    return confirm_counterexample(q, run, spec, cfg)


def test_two_loop_callers_confirm_with_the_node_model(q, tmp_path):
    c = _confirm(q, tmp_path, "LostUpdate", "counter.bump", "counter.bump")
    assert c.verdict == "confirmed" and c.evidence == "statically confirmed" and c.runtime == "node"
    assert any("Node memory model" in a for a in c.assumptions)
    assert c.depends_on == []


def test_located_steps_confirm_through_points(q, tmp_path):
    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.confirm_node import confirm_counterexample
    atag = "\\* @code counter.bump\n\\* @at counter.js: const t = total within counter.bump"
    btag = "\\* @code counter.bump\n\\* @at counter.js: total = t + 1 within counter.bump"
    spec = tmp_path / "Located.tla"
    spec.write_text(TEMPLATE.format(name="Located", xtag="\\* @code counter.total", atag=atag, btag=btag))
    cfg = tmp_path / "Located.cfg"
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", run.message
    c = confirm_counterexample(q, run, spec, cfg)
    assert c.verdict == "confirmed", c.reasons
    assert c.locations["ReadA"]["line"] == 4 and c.locations["WriteB"]["line"] == 6


def test_a_step_whose_code_never_writes_the_variable_mismatches(q, tmp_path):
    c = _confirm(q, tmp_path, "NeverWrites", "counter.bump", "counter.read", x="counter.total")
    assert c.verdict == "mismatch" and any("never does" in r for r in c.reasons)


def test_a_pause_with_no_await_on_the_loop_is_uncertain_not_confirmed(tmp_path):
    from deixon_engine.queries import NodeQueries
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "package.json").write_text('{"name": "fx-sync", "version": "1.0.0"}')
    (tree / "sync.js").write_text("let total = 0;\n\nfunction bumpSync() {\n  const t = total;\n"
                                  "  total = t + 1;\n}\n\nmodule.exports = { bumpSync };\n")
    q2 = NodeQueries(tree)
    assert q2.contexts("sync.bumpSync") == {"caller"} and q2.awaits("sync.bumpSync") == []
    c = _confirm(q2, tmp_path, "SyncPause", "sync.bumpSync", "sync.bumpSync", x="sync.total")
    assert c.verdict == "uncertain", (c.verdict, c.reasons)
    assert any("no await" in r for r in c.reasons), c.reasons

def test_node_queries_answer_from_facts(q):
    assert q.language == "node"
    assert q.contexts("counter.bump") == {"caller"}
    assert q.one_thread("caller") is False
    assert q.entry_locks("counter.bump", "caller") == frozenset()
    assert q.writes("counter.bump", "counter.total") != []
    assert q.writes("counter.read", "counter.total") == []
    assert q.is_lock("counter.total") is False
    assert q.unresolved_calls("counter.bump") == []
    assert q.function_at("counter.js", 6) == "counter.bump"
    assert q.span("counter.bump") == (3, 7)


def test_points_within_resolves_through_node_ranges():
    from deixon_engine.trace.points import resolve_point
    access = Path(__file__).parent / "fixtures" / "node" / "access"
    assert resolve_point(access, "loads.js", "this.slots[k] = v", within="loads.Slots.put") == 21
    assert resolve_point(access, "loads.js", "m[i][0]", within="readAll") == 8
    classes = Path(__file__).parent / "fixtures" / "node" / "classes"
    assert resolve_point(classes, "counter.ts", "this.n += by", within="counter.Counter.bump") == 14


def _probe_real_node_defect_confirmed(confirm_module, q, tmp_path):
    """A real Node defect (the lost update across an await) is confirmed end to end and quotes its file:line."""
    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.confirm import ConfirmRefused
    tmp_path.mkdir(parents=True, exist_ok=True)
    atag = "\\* @code counter.bump\n\\* @at counter.js: const t = total within counter.bump"
    btag = "\\* @code counter.bump\n\\* @at counter.js: total = t + 1 within counter.bump"
    spec = tmp_path / "RealDefect.tla"
    spec.write_text(TEMPLATE.format(name="RealDefect", xtag="\\* @code counter.total", atag=atag, btag=btag))
    cfg = tmp_path / "RealDefect.cfg"
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", run.message
    try:
        c = confirm_module.confirm_counterexample(q, run, spec, cfg)
    except ConfirmRefused as exc:
        raise AssertionError(f"a real Node defect was refused instead of confirmed: {exc}")
    assert c.verdict == "confirmed" and c.evidence == "statically confirmed" and c.runtime == "node", \
        (c.verdict, c.evidence, c.reasons)
    assert c.violated == "NoLostUpdate", c.violated
    read = c.locations.get("ReadA") or {}
    write = c.locations.get("WriteB") or {}
    assert read.get("file") == "counter.js" and read.get("line") == 4, read
    assert write.get("file") == "counter.js" and write.get("line") == 6, write
    lines = (FIX / "counter.js").read_text().splitlines()
    assert "const t = total;" in lines[read["line"] - 1], lines[read["line"] - 1]
    assert "total = t + 1;" in lines[write["line"] - 1], lines[write["line"] - 1]
    reasons = [e.reason for e in c.effects] + [ch.reason for p in c.preemptions for ch in p.checks]
    assert any("counter.js" in r for r in reasons), reasons


def test_a_real_node_defect_confirms_with_its_file_and_line_quote(q, tmp_path):
    from deixon_engine import confirm_node
    _probe_real_node_defect_confirmed(confirm_node, q, tmp_path)


def test_a_clean_run_refuses_as_no_counterexample(q, tmp_path):
    """The Node degradation contract: a run with no counterexample is refused, not turned into an answer."""
    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.confirm import ConfirmRefused
    from deixon_engine.confirm_node import confirm_counterexample
    atag = "\\* @code counter.bump\n\\* @at counter.js: const t = total within counter.bump"
    btag = "\\* @code counter.bump\n\\* @at counter.js: total = t + 1 within counter.bump"
    text = TEMPLATE.format(name="Clean", xtag="\\* @code counter.total", atag=atag, btag=btag)
    text = text.replace("=> (x = 2)", "=> (x <= 2)")
    text = text.replace("Next == ReadA \\/ WriteA \\/ ReadB \\/ WriteB",
                        'Done == /\\ pc["a"] = "done" /\\ pc["b"] = "done" /\\ UNCHANGED vars\n\n'
                        "Next == ReadA \\/ WriteA \\/ ReadB \\/ WriteB \\/ Done")
    spec = tmp_path / "Clean.tla"
    spec.write_text(text)
    cfg = tmp_path / "Clean.cfg"
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "clean", run.message
    with pytest.raises(ConfirmRefused, match="no counterexample"):
        confirm_counterexample(q, run, spec, cfg)


# ------------------------------------------------------------------- rule 12: mutation rows and replay

MUTATIONS = {
    "node-refusal-turned-into-an-answer": (
        "confirm_node.py",
        '    out = confirm_through_queries(q, run, spec, cfg, subject=subject, pc_var=pc_var, lang="node", memmodel=NMM,\n                                  kind_note="not decided for Node: the whole-call re-check is Python\'s")\n',
        '    from .confirm import ConfirmRefused, Confirmation  # mutation: the node refusal is turned into an answer\n    try:\n        out = confirm_through_queries(q, run, spec, cfg, subject=subject, pc_var=pc_var, lang="node", memmodel=NMM,\n                                      kind_note="not decided for Node: the whole-call re-check is Python\'s")\n    except ConfirmRefused as exc:\n        out = Confirmation(id="node-refusal-answer", subject=subject or "node", violated=None, outcome="clean",\n                           runtime="node", verdict="uncertain", reasons=[str(exc)], schedule=[], locations={},\n                           preemptions=[], effects=[], variables=[], assumptions=[], uncertain=[str(exc)],\n                           depends_on=[], by_runtime={"node": "uncertain"}, not_checked=[], evidence="model-level")\n',
        "test_a_clean_run_refuses_as_no_counterexample",
    ),
    "a-real-defect-confirmed-by-a-refusal-only": (
        "confirm_node.py",
        'def confirm_counterexample(q: CodeQueries, run, spec: str | Path, cfg: str | Path, *, subject: str | None = None,\n'
        '                           pc_var: str = "pc") -> Confirmation:\n'
        '    """The Node entry: the shared query-driven confirmation with Node\'s tag, memory model and kind note."""\n'
        '    out = confirm_through_queries(q, run, spec, cfg, subject=subject, pc_var=pc_var, lang="node", memmodel=NMM,\n'
        '                                  kind_note="not decided for Node: the whole-call re-check is Python\'s")\n',
        'def confirm_counterexample(q: CodeQueries, run, spec: str | Path, cfg: str | Path, *, subject: str | None = None,\n'
        '                           pc_var: str = "pc") -> Confirmation:\n'
        '    """The Node entry: the shared query-driven confirmation with Node\'s tag, memory model and kind note."""\n'
        '    from .confirm import ConfirmRefused  # mutation: a real Node defect is refused instead of confirmed\n'
        '    raise ConfirmRefused("mutation: a real Node defect is refused instead of confirmed")\n',
        "test_a_real_node_defect_confirms_with_its_file_and_line_quote",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"node-refusal-turned-into-an-answer", "a-real-defect-confirmed-by-a-refusal-only"}
    assert len(MUTATIONS) == 2
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (ROOT / "src" / "deixon_engine" / rel).read_text()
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


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    """One test of ``path``, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)

    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)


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
