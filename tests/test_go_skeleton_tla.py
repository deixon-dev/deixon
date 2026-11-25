"""TLA+ skeletons for Go slices."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.index.go import go_inputs

FIX = Path(__file__).parent / "fixtures" / "go" / "locks"

pytestmark = pytest.mark.skipif(shutil.which("go") is None, reason="needs the Go toolchain")


@pytest.fixture(scope="module")
def inputs():
    return go_inputs(FIX)


def _skeleton(inputs):
    from deixon_engine.skeleton import tla
    return tla.generate(inputs.index, inputs.index.bundles[0], functions=["UnsafeInc", "Run"],
                        module="GoLocks", facts=inputs.facts)


def test_a_go_slice_resolves_its_package_var_with_code(inputs):
    # package vars resolve now (vars rows + _members arm), so the
    # "classify this variable as Go state" degradation note is gone by design.
    sk = _skeleton(inputs)
    assert set(sk.slice["declared"]) >= {"bare"}
    assert "vars == <<bare, pc>>" in sk.text
    assert "\\* @code bare" in sk.text
    assert "classify this variable as Go state" not in sk.text
    assert "Python state" not in sk.text and "Java state" not in sk.text
    assert not sk.slice["ranked_out"]


def test_the_skeleton_is_byte_identical(inputs):
    assert _skeleton(inputs).text == _skeleton(go_inputs(FIX)).text


RACE = """---- MODULE GoRace ----
EXTENDS Integers
CONSTANT Threads
VARIABLES bare, pc
vars == <<bare, pc>>
TypeOK == bare \\in 0..2
Init == bare = 0 /\\ pc = [t \\in Threads |-> "run"]
Inc(t) == /\\ pc[t] = "run"
          /\\ bare' = bare + 1
          /\\ pc' = [pc EXCEPT ![t] = "done"]
Next == \\E t \\in Threads : Inc(t)
Spec == Init /\\ [][Next]_vars
NoOverflow == bare < 2
====
"""

CFG = """CONSTANTS Threads = {t1, t2}
SPECIFICATION Spec
INVARIANT TypeOK
INVARIANT NoOverflow
"""


def test_the_go_memory_model_lives_in_model_slice_only():
    skills = Path(__file__).resolve().parent.parent / "src" / "deixon_engine" / "skills"
    texts = {p.name: p.read_text() for p in skills.glob("*.md")}
    homes = [n for n, t in texts.items() if "## The Go memory model" in t]
    assert homes == ["model-slice.md"]
    section = texts["model-slice.md"].split("## The Go memory model", 1)[1].split("## Classifying", 1)[0]
    for must in ("Rendezvous(t1, t2)", "double-close", "send-on-closed", "once-reentrant",
                 "defer mu.Unlock()", "WaitGroup", "goroutine counts as parked"):
        assert must in section
    for forbidden in ("bolt", "grpc-go", "etcd", "bbolt"):
        assert forbidden not in section


RENDEZVOUS = """---- MODULE GoRendezvous ----
EXTENDS Integers
CONSTANT Threads, T1, T2
ASSUME {T1, T2} = Threads
VARIABLES pc, closed
vars == <<pc, closed>>
TypeOK == pc \\in [Threads -> {"send", "recv", "sent", "done"}]
Init == pc = [t \\in Threads |-> IF t = T1 THEN "send" ELSE "recv"] /\\ closed = FALSE
Rendezvous(t1, t2) == /\\ pc[t1] = "send" /\\ pc[t2] = "recv" /\\ ~closed
                      /\\ pc' = [pc EXCEPT ![t1] = "sent", ![t2] = "done"]
                      /\\ UNCHANGED closed
Done == /\\ \\A t \\in Threads : pc[t] \\in {"sent", "done"}
        /\\ UNCHANGED vars
Next == (\\E t1, t2 \\in Threads : Rendezvous(t1, t2)) \\/ Done
Spec == Init /\\ [][Next]_vars /\\ WF_vars(Next)
BothDone == []<>((pc[T1] = "sent") /\\ (pc[T2] = "done"))
====
"""

RENDEZVOUS_CFG = """CONSTANTS Threads = {t1, t2} T1 = t1 T2 = t2
SPECIFICATION Spec
INVARIANT TypeOK
PROPERTY BothDone
"""


def test_tlc_judges_the_rendezvous_miniature(tmp_path):
    from deixon_engine.mcp.server import build_server
    (tmp_path / "GoRendezvous.tla").write_text(RENDEZVOUS)
    (tmp_path / "GoRendezvous.cfg").write_text(RENDEZVOUS_CFG)
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    out = tools["tla_check"].fn(module=str(tmp_path / "GoRendezvous.tla"),
                                cfg=str(tmp_path / "GoRendezvous.cfg"))
    assert out["outcome"] == "clean", out


def test_tlc_judges_a_go_slice_model(tmp_path):
    from deixon_engine.mcp.server import build_server
    (tmp_path / "GoRace.tla").write_text(RACE)
    (tmp_path / "GoRace.cfg").write_text(CFG)
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    out = tools["tla_check"].fn(module=str(tmp_path / "GoRace.tla"), cfg=str(tmp_path / "GoRace.cfg"))
    assert out["outcome"] == "violated", out
    assert any("bare: 1 -> 2" in line for line in out["trace"]), out["trace"]
