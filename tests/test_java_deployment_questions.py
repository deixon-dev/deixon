"""Java trees stop getting the Python deployment questions."""

from __future__ import annotations

from pathlib import Path

import pytest

from deixon_engine.deploy.infer import no_deployment
from deixon_engine.deploy.model import DeploymentModel, tree_language
from deixon_engine.deploy.store import DeploymentStore
from deixon_engine.errors import Refusal

JAVA = Path(__file__).parent / "fixtures" / "java" / "windows"


def _py_tree(tmp_path: Path) -> Path:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("x = 1\n")
    return tmp_path


def _java_tree(tmp_path: Path) -> Path:
    d = tmp_path / "src" / "main" / "java" / "a"
    d.mkdir(parents=True)
    (d / "A.java").write_text("package a;\npublic class A { int n; }\n")
    return tmp_path


def test_a_java_tree_is_asked_the_jvm_and_its_usage_never_python():
    qs = [q["dimension"] for q in no_deployment(JAVA, "svc")["questions"]]
    assert qs == ["java_runtime", "library_usage"]


def test_a_python_tree_is_asked_the_three_python_questions_as_before(tmp_path):
    qs = [q["dimension"] for q in no_deployment(_py_tree(tmp_path), "svc")["questions"]]
    assert qs == ["python_runtime", "gil_specialisation", "library_usage"]


def test_a_java_library_model_has_no_python_runtime_and_is_complete_after_its_two_answers():
    m = DeploymentModel.library("svc", JAVA)
    assert m.language == "java" and m.unknown() == ["java_runtime", "library_usage"]
    assert m.values["python_runtime"].status == "not-applicable" and "JVM" in m.values["python_runtime"].source
    assert m.values["gil_specialisation"].status == "not-applicable"


def test_a_java_model_round_trips_and_a_python_models_json_is_unchanged():
    j = DeploymentModel.library("svc", JAVA)
    assert DeploymentModel.from_json(j.to_json()).language == "java"
    p = DeploymentModel.library("svc")
    assert '"language"' not in p.to_json() and DeploymentModel.from_json(p.to_json()).language == "python"
    assert "java_runtime" not in p.dimensions()


def test_answers_on_a_java_trees_library_profile_store_a_java_model(tmp_path):
    root = _java_tree(tmp_path)
    assert tree_language(root) == "java"
    store = DeploymentStore(root)
    ev = {"action": "accept", "client": "test", "request_id": "r1", "typed": True}
    m = store.record_answer("svc", "library", "java_runtime", "21", via="elicitation", elicitation=ev)
    assert m.language == "java" and store.load_stored("svc", "library").language == "java"
    with pytest.raises(Refusal):
        store.record_answer("svc", "library", "python_runtime", "cpython-gil", via="elicitation", elicitation=ev)
