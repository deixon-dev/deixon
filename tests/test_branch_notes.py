"""Branch notes in static confirmation, with no verdict change."""

from __future__ import annotations

import textwrap
from dataclasses import dataclass
from pathlib import Path

import pytest

from deixon_engine.branches import branch_notes
from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm_java import confirm_counterexample
from deixon_engine.queries import JavaQueries
from deixon_engine.tla.text import read_module

ROOT = Path(__file__).parent / "fixtures" / "java" / "branches"
FILE = "src/main/java/bn/Gate.java"


def _spec(put_in: str, closed_guard: bool = True) -> str:
    guard = 'closed = FALSE /\\ ' if closed_guard else ""
    return f"""---- MODULE Gate ----
EXTENDS Integers
VARIABLES
    \\* @code bn.Gate.closed
    closed,
    \\* @code bn.Gate.n
    n,
    pc
vars == <<closed, n, pc>>
Init == closed = FALSE /\\ n = 0 /\\ pc = [t \\in {{"p", "c"}} |-> "start"]
\\* @code bn.Gate.{put_in}
\\* @at {FILE}: "n = n + 1;" within Gate.{put_in}
Put == pc["p"] = "start" /\\ {guard}n' = n + 1 /\\ pc' = [pc EXCEPT !["p"] = "done"] /\\ UNCHANGED closed
\\* @code bn.Gate.check
\\* @at {FILE}: "closed = true;" within Gate.check
Check == pc["c"] = "start" /\\ pc["p"] = "done" /\\ closed' = TRUE /\\ pc' = [pc EXCEPT !["c"] = "done"] /\\ UNCHANGED n
Done == pc["p"] = "done" /\\ pc["c"] = "done" /\\ UNCHANGED vars
Next == Put \\/ Check \\/ Done
TypeOK == n \\in 0..1 /\\ closed \\in BOOLEAN
NotBoth == ~(closed /\\ n = 1)
====
"""


@pytest.fixture(scope="module")
def q():
    return JavaQueries(ROOT)


def _confirm(q, tmp_path, text):
    spec, cfg = tmp_path / "Gate.tla", tmp_path / "Gate.cfg"
    spec.write_text(text)
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT NotBoth\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", run.outcome
    return confirm_counterexample(q, run, spec, cfg)


def _status(c):
    return sorted((n["action"], n["status"], n.get("variable") or ",".join(n["fields"])) for n in c.branch_notes["notes"])


def test_a_model_guard_the_code_also_reads_gives_no_model_only_note(q, tmp_path):
    c = _confirm(q, tmp_path, _spec("put"))
    assert ("Put", "model-only", "closed") not in _status(c)
    assert c.branch_notes["located"] == 2


def test_the_same_model_guard_over_bare_code_is_noted(q, tmp_path):
    c = _confirm(q, tmp_path, _spec("bare"))
    assert ("Put", "model-only", "closed") in _status(c)


def test_a_code_guard_on_modelled_state_the_action_leaves_out_is_noted(q, tmp_path):
    c = _confirm(q, tmp_path, _spec("put"))
    assert ("Check", "code-only", "n") in _status(c)
    note = next(n for n in c.branch_notes["notes"] if n["status"] == "code-only")
    assert note["guard"] == "n > 3" and note["kind"] == "if"


def test_the_notes_move_no_id_verdict_or_reason(q, tmp_path, monkeypatch):
    import deixon_engine.confirm_java as cj
    a = _confirm(q, tmp_path, _spec("bare"))
    monkeypatch.setattr(cj, "branch_notes", lambda *args, **kw: {"notes": [{"status": "other"}], "located": 9})
    b = _confirm(q, tmp_path, _spec("bare"))
    assert b.branch_notes["located"] == 9
    assert (a.id, a.verdict, a.reasons, a.uncertain) == (b.id, b.verdict, b.reasons, b.uncertain)


@dataclass
class _St:
    k: int
    thread: str
    step: str
    action: str


def test_the_python_answers_give_the_same_notes(tmp_path):
    from deixon_engine.confirm import _Code
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.index.python import build_index
    from deixon_engine.queries import PythonQueries
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "gate.py").write_text(textwrap.dedent('''
        class Gate:
            def __init__(self):
                self.closed = False
                self.n = 0

            def put(self):
                if not self.closed:
                    self.n = self.n + 1

            def bare(self):
                self.n = self.n + 1
    '''))
    index = build_index(str(tmp_path))
    q = PythonQueries(_Code(index, concurrency_facts(index)))
    mod = read_module(_spec("put").replace("bn.Gate.", "pkg.gate.Gate."))
    lines = (tmp_path / "pkg" / "gate.py").read_text().splitlines()
    under = next(i for i, t in enumerate(lines, 1) if "self.n = self.n + 1" in t)
    bare = max(i for i, t in enumerate(lines, 1) if "self.n = self.n + 1" in t)
    steps = [_St(1, "p", "put", "Put")]
    got = branch_notes(q, mod, steps, lambda s: ("pkg/gate.py", under, "pkg.gate.Gate.put"))
    assert not any(n["status"] == "model-only" for n in got["notes"])
    got = branch_notes(q, mod, steps, lambda s: ("pkg/gate.py", bare, "pkg.gate.Gate.bare"))
    assert [(n["status"], n["variable"]) for n in got["notes"]] == [("model-only", "closed")]


def test_pc_and_ghost_conjuncts_give_no_note(q):
    text = _spec("bare").replace("    pc\n", "    pc,\n    \\* @ghost\n    g\n").replace(
        "Put == pc[\"p\"] = \"start\" /\\ ", "Put == pc[\"p\"] = \"start\" /\\ g = 0 /\\ ")
    mod = read_module(text)
    line = next(i for i, t in enumerate((ROOT / FILE).read_text().splitlines(), 1) if "n = n + 1;" in t and i > 13)
    got = branch_notes(q, mod, [_St(1, "p", "put", "Put")], lambda s: (FILE, line, "bn.Gate.bare"))
    assert [n["variable"] for n in got["notes"] if n["status"] == "model-only"] == ["closed"]


def test_a_conjunct_mixing_pc_with_state_is_not_read_as_a_guard(q):
    # the rule: a conjunct naming pc is the schedule's, even when it also names modelled state
    text = _spec("bare").replace('Put == pc["p"] = "start" /\\ closed = FALSE /\\ ',
                                 'Put == (pc["p"] = "start" /\\ closed = FALSE) /\\ ')
    mod = read_module(text)
    line = next(i for i, t in enumerate((ROOT / FILE).read_text().splitlines(), 1) if "n = n + 1;" in t and i > 13)
    got = branch_notes(q, mod, [_St(1, "p", "put", "Put")], lambda s: (FILE, line, "bn.Gate.bare"))
    assert not [n for n in got["notes"] if n["status"] == "model-only"]
