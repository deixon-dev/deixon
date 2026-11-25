"""Deployment questions, steps 1-2: every refusal the typed answers and the answers file add has a negative test
(``tests/test_rules.py``: a gate that is never seen to refuse is not a gate)."""

import textwrap

import pytest
from answers_helper import person_froze  # the person's file, frozen when placed

from deixon_engine.errors import Refusal


def test_answers_file_without_client_or_with_bad_values_is_refused(tmp_path):
    from deixon_engine.deploy.answers import AnswersFileError, load_answers_file
    d = tmp_path / ".deixon"
    d.mkdir()
    for text in ("decided_by: {by: x}\n",                                         # no client
                 "decided_by: {client: c}\nwhatever: {}\n",                        # unknown section
                 "decided_by: {client: c}\nstart_method: {f: thread}\n",           # not a start method
                 "decided_by: {client: c}\nusage: {pkg.Pool: sometimes}\n"):       # not a usage
        (d / "answers.yaml").write_text(textwrap.dedent(text))
        with pytest.raises(AnswersFileError):
            load_answers_file(tmp_path)
    (d / "answers.yaml").write_text("decided_by: {client: c}\nusage: {pkg.Pool: threads}\n")
    person_froze(tmp_path)
    assert load_answers_file(tmp_path)["usage"] == {"pkg.Pool": "threads"}          # control


def test_typed_answers_are_validated():
    from deixon_engine.deploy.answers import resolve_typed, subject_kind, validate
    with pytest.raises(Refusal):
        subject_kind("colour:x")
    with pytest.raises(Refusal):
        validate("start_method:f", "thread")
    with pytest.raises(Refusal):
        validate("process_lock:s", "maybe")
    with pytest.raises(Refusal):
        resolve_typed(None, "usage:")
    assert validate("usage:pkg.Pool", "Threads") == "threads"                     # control
    assert resolve_typed(None, "F2:pkg.Pool")[:2] == ("usage:pkg.Pool", "usage")


def test_merged_or_garbled_subjects_are_refused():
    """``option:hardware_pwmusage:extras...`` (two line-merged ids)
    was recorded as open. A subject's object holds no second colon and no whitespace."""
    from deixon_engine.deploy.answers import resolve_typed, subject_kind
    for bad in ("option:hardware_pwmusage:extras.manual_probe.ManualProbeHelper",
                "progress:op1\nprogress:op2",
                "option: hardware_pwm",
                "usage:pkg.Pool\t",
                "loop:pkg.Hub:extra"):
        with pytest.raises(Refusal):
            subject_kind(bad)
    with pytest.raises(Refusal):
        resolve_typed(None, "progress:op1\nprogress:op2")
    assert subject_kind("option:hardware_pwm") == "option"                        # controls
    assert subject_kind("usage:extras.manual_probe.ManualProbeHelper") == "usage"


def test_an_unknown_loop_is_refused():
    from deixon_engine.deploy.answers import loop_question

    class Facts:
        project_loops = {"loop:pkg.Hub": {"question": "Q?"}}
    with pytest.raises(Refusal):
        loop_question(Facts(), "loop:pkg.Other")
    assert loop_question(Facts(), "loop:pkg.Hub")[0] == "loop:pkg.Hub"              # control


def test_load_stored_refuses_a_missing_model(tmp_path):
    from deixon_engine.deploy.store import DeploymentStore
    with pytest.raises(Refusal):
        DeploymentStore(tmp_path).load_stored("svc", "prod")
