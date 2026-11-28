"""An action's guards are checked whether or not the action carries ``@req``.

Otherwise removing ``@req`` from an action would clear its ``unstated-guard`` finding, if guards were checked
only on tagged actions. Mechanism:
1. an untagged action that writes a variable a ``@req`` definition reads is checked, its finding naming those ids;
2. an action that was never tagged is checked the same way;
3. a tagged action keeps its own ids;
4. controls: an action writing only what no tagged definition reads, and a ``@saturation`` step, are not checked.
"""

from deixon_engine.refine.behaviour import analyse_tla, guarded_actions
from deixon_engine.refine.requirements import load_requirements
from deixon_engine.tla.text import load_module

SPEC = r"""---- MODULE Two ----
EXTENDS Naturals
VARIABLES n, log

Init == n = 0 /\ log = 0

{inc}Inc == /\ n < 2
       /\ n # 1
       /\ n' = n + 1
       /\ UNCHANGED log

Note == /\ log < 1
        /\ log' = log + 1
        /\ UNCHANGED n

\* @saturation
Stay == /\ n \in {{1, 2}}
        /\ UNCHANGED <<n, log>>

\* @inputs none: everything is held here
Next == Inc \/ Note \/ Stay
Spec == Init /\ [][Next]_<<n, log>>

\* @req R1
TypeOK == n \in 0..2

LogOK == log \in 0..1
====
"""


def _write(tmp_path, inc=""):
    (tmp_path / "Two.tla").write_text(SPEC.format(inc=inc))
    (tmp_path / "Two.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT LogOK\n")
    (tmp_path / "requirements.md").write_text("R1. The counter counts to two.\n")
    return tmp_path / "Two.tla", tmp_path / "Two.cfg", load_requirements(tmp_path / "requirements.md")


def test_which_actions_are_checked_and_with_which_ids(tmp_path):
    m, _, _ = _write(tmp_path)
    assert guarded_actions(load_module(m)) == {"Inc": ["R1"], "TypeOK": ["R1"]}
    m, _, _ = _write(tmp_path, inc="\\* @req R7\n")
    got = guarded_actions(load_module(m))
    assert got["Inc"] == ["R7"] and "Note" not in got and "Stay" not in got


def test_a_never_tagged_action_has_its_guard_asked_about(tmp_path):
    m, c, reqs = _write(tmp_path)
    r = analyse_tla(m, c, reqs, root=tmp_path, falsify=False)
    found = [f for f in r.findings if f.kind == "unstated-guard"]
    assert [f.requirement_ids for f in found] == [["R1"]] and "Inc" in found[0].detail


def test_controls_an_action_no_tagged_definition_reads_is_not_asked_about(tmp_path):
    m, c, reqs = _write(tmp_path)
    r = analyse_tla(m, c, reqs, root=tmp_path, falsify=False)
    assert not any("Note" in f.detail for f in r.findings if f.kind == "unstated-guard")
