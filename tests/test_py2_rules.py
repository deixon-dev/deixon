"""A way to ask for Python 2 switch rules (engine half).

The shim half (``switch_model`` on ``analyse``/``switch_points``) is tested in test_py2_and_prologue.py;
the end-to-end static confirmation (TightCounter refuted on 3.x, confirmed on py2) extends test_confirm.py.
"""

from deixon_engine.confirm import _switch_check
from deixon_engine.deploy.model import Value, DeploymentModel, python_runtime
from deixon_engine.repro import reproduce
from test_repro_kinds import LOST_UPDATE, MARKED, _harness, _trace


def _model(answer):
    return DeploymentModel("s", "p", {"python_runtime": Value(answer, "a person", "answered")})


def test_python_2_answers_map_to_the_py2_runtime():
    assert python_runtime(_model("cpython2-gil")) == "cpython2-gil"
    assert python_runtime(_model("python2")) == "cpython2-gil"
    assert python_runtime(_model("Python 2.7")) == "cpython2-gil"
    assert python_runtime(_model("2.x")) == "cpython2-gil"
    # control: the old answers still map where they did
    assert python_runtime(_model("cpython-gil")) == "cpython-gil"
    assert python_runtime(_model("pypy")) == "pypy"
    assert python_runtime(_model("cpython-free-threaded")) == "cpython-free-threaded"
    assert python_runtime(_model("we run 3.12")) == "unknown"


def test_the_py2_switch_check_passes_and_quotes_the_3x_analysis_as_inapplicable():
    c = _switch_check((False, "no switch point between the two loads"), "threads", "cpython2-gil", "")
    assert c.status == "pass" and "Python 2 with the GIL" in c.reason
    assert "does not apply" in c.reason and "no switch point between the two loads" in c.reason
    assert c.detail == {"model": "threads", "switch": True}


def test_a_replay_judged_with_py2_rules_names_the_model(tmp_path):
    root = tmp_path / "proj"
    (root / ".deixon").mkdir(parents=True)
    h = _harness(root, MARKED)
    rep = reproduce(_trace(LOST_UPDATE, ["a", "b"]), h, root=root, copies=1, subject="Counter", runs=2,
                    switch_model="py2")
    assert rep.reproduced and rep.kind == "race"
    assert rep.gil["switch_model"] == "py2"
    assert rep.gil_reachable is True
    assert rep.gil.get("pauses") and all(p["verdict"] == "reachable" for p in rep.gil["pauses"])
    # control: the default still judges with CPython 3 rules and names them
    rep3 = reproduce(_trace(LOST_UPDATE, ["a", "b"]), h, root=root, copies=1, subject="Counter", runs=2)
    assert rep3.gil["switch_model"] == "cpython3"
