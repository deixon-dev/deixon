"""A recorded finding carries its profile's confirmation state."""

from deixon_engine.deploy.model import DeploymentModel, Value
from deixon_engine.deploy.store import DeploymentStore
from deixon_engine.repro import FindingLog, Reproduction

ELICITED = {"action": "accept", "request_id": "7", "client": "test"}


def _reported(tmp_path, profile):
    log = FindingLog(tmp_path)
    log.record_reproduction(Reproduction("r1", "S", "P", [], 1, 5, ["x"] * 5, None, True))
    return log.report(status="bug", reproduction_id="r1", title="t", subject="S", property="P",
                      catalogue="data-consistency", profile=profile)


def test_an_unconfirmed_stored_model_is_named_on_the_record(tmp_path):
    DeploymentStore(tmp_path).save_proposal(DeploymentModel("s", "server"))
    assert _reported(tmp_path, "server")["profile"] == "server (UNCONFIRMED)"


def test_a_confirmed_stored_model_is_named_on_the_record(tmp_path):
    store = DeploymentStore(tmp_path)
    model = DeploymentModel("s", "server")
    answered = {d: Value("worst case", "test", "answered") for d in model.dimensions()}
    store.save_proposal(DeploymentModel("s", "server", answered))
    m = store.load("s", "server")
    store.confirm("s", "server", shown=m.text_for_confirmation(), via="elicitation", elicitation=ELICITED)
    assert _reported(tmp_path, "server")["profile"] == "server (confirmed)"


def test_no_stored_model_leaves_the_name_as_passed(tmp_path):
    assert _reported(tmp_path, "server")["profile"] == "server"


def test_none_means_no_model_and_is_never_annotated(tmp_path):
    DeploymentStore(tmp_path).save_proposal(DeploymentModel.library("s"))
    assert _reported(tmp_path, "none")["profile"] == "none"
    assert _reported(tmp_path, "library")["profile"] == "library (UNCONFIRMED)"
