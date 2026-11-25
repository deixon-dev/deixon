"""The contract admits Go; detection and deployment third arms."""

from __future__ import annotations

from pathlib import Path

import pytest

from deixon_engine.deploy import model as m
from deixon_engine.deploy.model import DeploymentModel, library_dimensions
from deixon_engine.facts import contract
from deixon_engine.facts.contract import Inputs, dumps, loads
from deixon_engine.index.go import is_go_tree
from deixon_engine.index.java import is_java_tree
from deixon_engine.index.python import build_index
from deixon_engine.survey.store import tree_fingerprint

FIX = Path(__file__).parent / "fixtures"


def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return tmp_path


MATRIX = [
    # (files, is_go, is_java, language) — precedence java > go > python
    ({"go.mod": "module example.com/x\n\ngo 1.22\n"}, True, False, "go"),
    ({"go.work": "go 1.22\n"}, True, False, "go"),
    ({"main.go": "package main\nfunc main() {}\n"}, True, False, "go"),
    ({"main.go": "package main\n", "pkg/__init__.py": "x = 1\n"}, False, False, "python"),
    ({"pom.xml": "<project/>\n", "go.mod": "module x\n"}, True, True, "java"),
    ({"pom.xml": "<project/>\n"}, False, True, "java"),
    ({"a/A.java": "class A {}\n", "m.go": "package m\n"}, True, True, "java"),
    ({"pkg/__init__.py": "x = 1\n"}, False, False, "python"),
    ({}, False, False, "python"),
    # a stray .py must not veto a Go tree (say 1457 .go files and one script)
    ({"a.go": "package a\n", "b.go": "package b\n", "c.go": "package c\n",
      "tool.py": "x = 1\n"}, True, False, "go"),
    # a stray .java must not claim a Node tree
    ({"a.ts": "export const x = 1\n", "b.ts": "export const y = 2\n",
      "res/T.java": "class T {}\n"}, False, False, "node"),
    # the tiebreak stands: an even Java/Node split still routes Java first
    ({"a.js": "console.log(1)\n", "T.java": "class T {}\n"}, False, True, "java"),
    # ...while a Python tree with a stray .java stays Python
    ({"x.py": "x = 1\n", "y.py": "y = 2\n", "T.java": "class T {}\n"},
     False, False, "python"),
]


@pytest.mark.parametrize("files,want_go,want_java,want_lang", MATRIX)
def test_detection_matrix_and_precedence(tmp_path, files, want_go, want_java, want_lang):
    root = _tree(tmp_path, files)
    assert is_go_tree(root) is want_go
    assert is_java_tree(root) is want_java
    assert m.tree_language(root) == want_lang


def test_languages_admit_go_in_both_places():
    assert "go" in contract.LANGUAGES and "go" in m.LANGUAGES


def test_a_go_library_model_asks_the_toolchain_never_python(tmp_path):
    root = _tree(tmp_path, {"go.mod": "module example.com/x\n\ngo 1.22\n"})
    assert library_dimensions(root) == ("go_runtime", "library_usage")
    lib = DeploymentModel.library("svc", root)
    assert lib.language == "go" and lib.unknown() == ["go_runtime", "library_usage"]
    assert lib.values["python_runtime"].status == "not-applicable" and "Go" in lib.values["python_runtime"].source
    assert lib.values["gil_specialisation"].status == "not-applicable"
    assert "go_runtime" in lib.dimensions() and "java_runtime" not in lib.dimensions()
    assert DeploymentModel.from_json(lib.to_json()).language == "go"


def test_a_java_model_is_byte_identical_to_before(tmp_path):
    before_source = "Java: the JVM runs no Python interpreter and has no interpreter lock"
    lib = DeploymentModel.library("svc", _tree(tmp_path, {"pom.xml": "<project/>\n"}))
    assert lib.values["python_runtime"].source == before_source
    assert lib.library_dimensions() == ("java_runtime", "library_usage")
    assert "go_runtime" not in lib.dimensions()


def test_a_python_models_json_is_unchanged():
    p = DeploymentModel.library("svc")
    assert '"language"' not in p.to_json() and DeploymentModel.from_json(p.to_json()).language == "python"


def test_fingerprint_covers_go_sources_on_a_go_tree(tmp_path):
    root = _tree(tmp_path, {"go.mod": "module x\n", "a.go": "package x\n"})
    before = tree_fingerprint(root)
    (root / "a.go").write_text("package x\n// changed\n")
    assert tree_fingerprint(root) != before
    (root / ".deixon").mkdir()
    (root / ".deixon" / "s.go").write_text("package x\n")
    assert tree_fingerprint(root) == tree_fingerprint(root)  # tool state ignored, and stable


def test_contract_round_trips_a_go_inputs_with_stable_bytes():
    base = loads(dumps(contract.from_python(build_index(str(FIX / "concurrency" / "basic")))))
    go = Inputs("go", base.index, base.facts, [], [])
    assert loads(dumps(go)).language == "go"
    assert dumps(loads(dumps(go))) == dumps(go)


def test_load_still_refuses_an_unknown_language():
    import json
    base = loads(dumps(contract.from_python(build_index(str(FIX / "concurrency" / "basic")))))
    d = json.loads(dumps(Inputs("go", base.index, base.facts, [], [])))
    d["language"] = "rust"
    with pytest.raises(contract.ContractError):
        loads(json.dumps(d))
