"""The census on in-process check-then-act sites and on state values written through a parameter."""
import shutil
from pathlib import Path

from deixon_engine.deploy.model import DeploymentModel, Value
from deixon_engine.index.python import build_index
from deixon_engine.survey.census import census, deployment_mismatches

FIX = Path(__file__).parent / "fixtures" / "defects_skeleton"


def _model(threads: str, isolation: str = "") -> DeploymentModel:
    m = DeploymentModel("courier", "prod")
    m.values["threads"] = Value(threads, "test", "answered")
    m.values["instances"] = Value("1", "test", "answered")
    if isolation:
        m.values["db_isolation"] = Value(isolation, "test", "answered")
    return m


def test_state_values_passed_through_a_parameter_reach_the_census():
    machines = census(build_index(FIX)).state_machines
    assert machines["courier.client.Client.state"]["values"] == ["MISSED", "PAUSED", "UP"]
    assert "partial" not in machines["courier.client.Client.state"]


def test_a_value_the_index_cannot_read_marks_the_set_partial(tmp_path):
    root = tmp_path / "courier_root"
    shutil.copytree(FIX, root)
    client = root / "courier" / "client.py"
    client.write_text(client.read_text() + "\n\ndef reset(c, new):\n    c._make_state_change(new)\n")
    assert census(build_index(root)).state_machines["courier.client.Client.state"].get("partial") is True


def test_an_attribute_check_then_act_is_a_thread_race_not_a_database_mismatch():
    index = build_index(FIX)
    threaded = [m for m in deployment_mismatches(index, _model("8", "serializable"))
                if m.kind.startswith("check-then-act")]
    # serializable isolation does not excuse an in-process race, and the wording is about attributes
    assert [m.kind for m in threaded] == ["check-then-act on in-process state"]
    assert threaded[0].detail.startswith("checks courier.client.Client._state, then changes courier.client.Client._queue")
    assert "db_isolation" not in threaded[0].depends_on
    # one thread: no race
    assert not [m for m in deployment_mismatches(index, _model("1")) if m.kind.startswith("check-then-act")]
