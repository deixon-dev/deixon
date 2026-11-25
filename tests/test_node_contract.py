"""The contract admits Node.js; detection and deployment fourth arms."""

from __future__ import annotations

from pathlib import Path

import pytest

from deixon_engine.deploy import model as m
from deixon_engine.deploy.model import DeploymentModel, library_dimensions
from deixon_engine.facts import contract
from deixon_engine.facts.contract import Inputs, dumps, loads
from deixon_engine.index.node import is_node_tree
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
    # (files, is_node, language) — precedence java > go > node > python
    ({"package.json": '{"name": "x"}\n'}, True, "node"),
    ({"package.json": '{"name": "x"}\n', "pkg/__init__.py": "x = 1\n"}, False, "python"),
    ({"index.js": "console.log(1)\n"}, True, "node"),
    ({"src/a.ts": "export const x = 1\n"}, True, "node"),
    ({"mod.mjs": "export const x = 1\n", "typ.mts": "export const y = 2\n"}, True, "node"),
    ({"index.js": "console.log(1)\n", "pkg/__init__.py": "x = 1\n"}, False, "python"),
    ({"pom.xml": "<project/>\n", "package.json": '{"name": "x"}\n'}, True, "java"),
    ({"go.mod": "module x\n", "package.json": '{"name": "x"}\n'}, True, "go"),
    ({"m.go": "package m\n", "a.js": "console.log(1)\n"}, True, "go"),
    ({"node_modules/dep/index.js": "module.exports = 1\n", "pkg/__init__.py": "x = 1\n"},
     False, "python"),
    ({"pom.xml": "<project/>\n"}, False, "java"),
    ({"pkg/__init__.py": "x = 1\n"}, False, "python"),
    ({}, False, "python"),
    # stray guards: a packaged Node tree keeps its language despite stray sources
    ({"package.json": '{"name": "x"}\n', "a.js": "console.log(1)\n",
      "res/Test.java": "class Test {}\n"}, True, "node"),
    ({"package.json": '{"name": "x"}\n', "a.js": "console.log(1)\n", "m.go": "package m\n"},
     True, "node"),
    # Python only in a packaged tree's test, fixture or vendor directories is incidental (e.g. a test/wpt folder)
    ({"package.json": '{"name": "x"}\n', "lib/a.js": "module.exports = 1\n",
      "test/wpt/tests/echo.py": "x = 1\n"}, True, "node"),
    ({"package.json": '{"name": "x"}\n', "a.js": "console.log(1)\n", "vendor/gyp/tool.py": "x = 1\n"},
     True, "node"),
    # control: Python outside those directories still decides; without package.json,
    # Python decides ties and majorities, but a strict Node majority wins (#11 mirror)
    ({"package.json": '{"name": "x"}\n', "a.js": "console.log(1)\n", "scripts/build.py": "x = 1\n"},
     False, "python"),
    ({"index.js": "console.log(1)\n", "test/helper.py": "x = 1\n"}, False, "python"),
    # #11 mirror: without package.json, a strict Node majority beats stray Python
    ({"a.js": "console.log(1)\n", "b.js": "console.log(2)\n", "tool.py": "x = 1\n"},
     True, "node"),
    # ...while an even Node/Python split still falls through to Python
    ({"a.js": "console.log(1)\n", "b.js": "console.log(2)\n", "x.py": "x = 1\n",
      "y.py": "y = 2\n"}, False, "python"),
]


@pytest.mark.parametrize("files,want_node,want_lang", MATRIX)
def test_detection_matrix_and_precedence(tmp_path, files, want_node, want_lang):
    root = _tree(tmp_path, files)
    assert is_node_tree(root) is want_node
    assert m.tree_language(root) == want_lang


def test_languages_admit_node_in_both_places():
    assert "node" in contract.LANGUAGES and "node" in m.LANGUAGES


def test_a_node_library_model_asks_the_runtime_never_python(tmp_path):
    root = _tree(tmp_path, {"package.json": '{"name": "x"}\n'})
    assert library_dimensions(root) == ("node_runtime", "library_usage")
    lib = DeploymentModel.library("svc", root)
    assert lib.language == "node" and lib.unknown() == ["node_runtime", "library_usage"]
    assert lib.values["python_runtime"].status == "not-applicable" and "Node" in lib.values["python_runtime"].source
    assert lib.values["gil_specialisation"].status == "not-applicable"
    assert "node_runtime" in lib.dimensions() and "go_runtime" not in lib.dimensions()
    assert "java_runtime" not in lib.dimensions()
    assert DeploymentModel.from_json(lib.to_json()).language == "node"


def test_a_go_model_is_byte_identical_to_before(tmp_path):
    before_source = "Go: the Go toolchain builds no Python and goroutines share no interpreter lock"
    lib = DeploymentModel.library("svc", _tree(tmp_path, {"go.mod": "module x\n"}))
    assert lib.values["python_runtime"].source == before_source
    assert lib.library_dimensions() == ("go_runtime", "library_usage")
    assert "node_runtime" not in lib.dimensions()


def test_fingerprint_covers_node_sources_on_a_node_tree(tmp_path):
    root = _tree(tmp_path, {"package.json": '{"name": "x"}\n', "a.js": "console.log(1)\n",
                               "b.ts": "export const x = 1\n"})
    before = tree_fingerprint(root)
    (root / "a.js").write_text("console.log(2)\n")
    edited = tree_fingerprint(root)
    assert edited != before
    (root / "node_modules" / "dep").mkdir(parents=True)
    (root / "node_modules" / "dep" / "index.js").write_text("module.exports = 9\n")
    (root / ".deixon").mkdir()
    (root / ".deixon" / "s.js").write_text("console.log(3)\n")
    assert tree_fingerprint(root) == edited  # deps and tool state ignored, and stable


def test_contract_round_trips_a_node_inputs_with_stable_bytes():
    base = loads(dumps(contract.from_python(build_index(str(FIX / "concurrency" / "basic")))))
    node = Inputs("node", base.index, base.facts, [], [])
    assert loads(dumps(node)).language == "node"
    assert dumps(loads(dumps(node))) == dumps(node)


def test_load_still_refuses_an_unknown_language():
    import json
    base = loads(dumps(contract.from_python(build_index(str(FIX / "concurrency" / "basic")))))
    d = json.loads(dumps(Inputs("node", base.index, base.facts, [], [])))
    d["language"] = "rust"
    with pytest.raises(contract.ContractError):
        loads(json.dumps(d))
