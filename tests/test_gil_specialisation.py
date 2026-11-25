from answers_helper import person_froze
"""gil_specialisation as a deployment dimension.

The person's answer to "does this code run warmed?" reaches
confirm_counterexample as the gil_profile: answered on the
deployment model (or through the headless answers file), read by
deploy.model.gil_specialisation, passed by the MCP confirm tools.
Unanswered or not understood: None, and confirm keeps its maybe.
"""

import textwrap
from pathlib import Path

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.deploy.model import (DIMENSIONS, LIBRARY_DIMENSIONS, QUESTIONS, DeploymentModel,
                                           Value, gil_specialisation)
from deixon_engine.deploy.store import apply_answers_file
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index


def _model(value=None, kind="service"):
    m = DeploymentModel("svc", "prod", kind=kind)
    if value is not None:
        m.values["gil_specialisation"] = Value(value, "answered by a person (test)", "answered")
    return m


def test_dimension_registered_for_services_and_libraries():
    assert "gil_specialisation" in DIMENSIONS
    assert "gil_specialisation" in LIBRARY_DIMENSIONS
    assert "gil_specialisation" in QUESTIONS
    assert "gil_specialisation" in DeploymentModel("svc", "prod").unknown()
    assert "gil_specialisation" in DeploymentModel.library("svc").unknown()


def test_gil_specialisation_mapping():
    assert gil_specialisation(None) is None
    assert gil_specialisation(_model()) is None            # unanswered
    assert gil_specialisation(_model("warmed")) == "warmed"
    assert gil_specialisation(_model("unwarmed")) == "unwarmed"
    assert gil_specialisation(_model("long-running service, quickened")) == "warmed"
    assert gil_specialisation(_model("cold, short-lived CLI")) == "unwarmed"
    assert gil_specialisation(_model("sometimes")) is None


def test_answers_file_dimension_reaches_the_model(tmp_path):
    (tmp_path / ".deixon").mkdir()
    (tmp_path / ".deixon" / "answers.yaml").write_text(
        "decided_by: {client: client-v1, by: maintainer}\n"
        "deployment:\n"
        "  profile: prod\n"
        "  dimensions: {gil_specialisation: warmed}\n")
    person_froze(tmp_path)                                 # the person's file, frozen when placed
    m = apply_answers_file(DeploymentModel("svc", "prod"), tmp_path)
    assert m.values["gil_specialisation"].status == "answered"
    assert gil_specialisation(m) == "warmed"


CODE = """\
    import threading


    class Bag:
        def __init__(self):
            self._items = [1]
            self.last = 0
            self._t = threading.Thread(target=self.clear)

        def start(self):
            self._t.start()

        def clear(self):
            self._items = []

        def take(self):
            if len(self._items) > 0:
                self.last = self._items[-1]
    """

SPEC = """\
    ---------------------------- MODULE LenRace ----------------------------
    EXTENDS Naturals

    VARIABLES
        \\* @code Bag._items
        nitems,
        \\* @code Bag.last
        last,
        \\* @ghost
        err,
        \\* per-thread program counter
        pc

    Threads == {1, 2}
    vars == <<nitems, last, err, pc>>

    TypeOK == /\\ nitems \\in 0..1
              /\\ last \\in 0..1
              /\\ err \\in BOOLEAN
              /\\ pc \\in [Threads -> {"check", "use", "clear", "done"}]

    Init == /\\ nitems = 1
            /\\ last = 0
            /\\ err = FALSE
            /\\ pc = [t \\in Threads |-> IF t = 1 THEN "check" ELSE "clear"]

    \\* @code Bag.take
    \\* @at pkg/m.py: if len(self._items) > 0: within Bag.take
    Check(t) == /\\ pc[t] = "check"
                /\\ t = 1
                /\\ pc' = [pc EXCEPT ![t] = IF nitems = 0 THEN "done" ELSE "use"]
                /\\ UNCHANGED <<nitems, last, err>>

    \\* @code Bag.take
    \\* @at pkg/m.py: self.last = self._items[-1] within Bag.take
    Use(t) == /\\ pc[t] = "use"
              /\\ t = 1
              /\\ err' = (nitems = 0)
              /\\ last' = 1
              /\\ pc' = [pc EXCEPT ![t] = "done"]
              /\\ UNCHANGED nitems

    \\* @code Bag.clear
    \\* @at pkg/m.py: self._items = [] within Bag.clear
    Clear(t) == /\\ pc[t] = "clear"
                /\\ t = 2
                /\\ nitems' = 0
                /\\ pc' = [pc EXCEPT ![t] = "done"]
                /\\ UNCHANGED <<last, err>>

    \\* @saturation
    Done == /\\ \\A t \\in Threads : pc[t] = "done"
            /\\ UNCHANGED vars

    Next == \\/ \\E t \\in Threads : Check(t) \\/ Use(t) \\/ Clear(t)
            \\/ Done

    Spec == Init /\\ [][Next]_vars

    NoStaleUse == ~err
    =========================================================================
    """


def test_answered_model_decides_the_len_race(tmp_path):
    # the MCP confirm path, one level down: the profile the answered
    # model yields is the profile confirm judges by
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "m.py").write_text(textwrap.dedent(CODE))
    d = tmp_path / "pkg" / ".deixon"
    d.mkdir()
    (d / "LenRace.tla").write_text(textwrap.dedent(SPEC))
    (d / "LenRace.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoStaleUse\n")
    index = build_index(str(tmp_path))
    run = run_tlc(d / "LenRace.tla", d / "LenRace.cfg")
    assert run.outcome in ("invariant", "property", "deadlock"), run.outcome

    def judge(model):
        return confirm_counterexample(index, run, d / "LenRace.tla", d / "LenRace.cfg",
                                      runtime="unknown", facts=concurrency_facts(index), library=[],
                                      gil_profile=gil_specialisation(model)).by_runtime["cpython-gil"]

    assert judge(_model("warmed")) == "refuted"
    assert judge(_model("unwarmed")) == "confirmed"
    assert judge(_model()) == "uncertain"
    assert judge(None) == "uncertain"
