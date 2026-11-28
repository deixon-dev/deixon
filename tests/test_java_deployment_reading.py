"""A Java library's deployment reading (test sources, samples and
perf modules are development artefacts; ``.java-version`` 1.8 is Java 8) and its first-look questions, read from the
Java inputs."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.deploy.infer import library_reading, propose
from deixon_engine.index.java import JAR
from deixon_engine.mcp.server import build_server

POM = "<project><modelVersion>4.0.0</modelVersion><artifactId>{a}</artifactId><build><plugins>{p}</plugins></build>" \
      "</project>\n"
SHADE = ("<plugin><artifactId>maven-shade-plugin</artifactId><configuration><transformers><transformer>"
         "<mainClass>a.Main</mainClass></transformer></transformers></configuration></plugin>")
K8S = ("apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: svc\nspec:\n  replicas: 2\n  template:\n"
       "    spec:\n      containers:\n        - name: svc\n          image: rabbitmq:3\n")


def _tree(root: Path, files: dict[str, str]) -> Path:
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "reading tests run outside a run")
    files = {"pom.xml": POM.format(a="lib", p=""), "src/main/java/a/A.java": "package a;\npublic class A { int n; }\n",
             **files}
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return root


@pytest.mark.parametrize("module, library", [("lib-perf", True), ("lib-perf-test", True), ("lib-perf-tests", True),
                                             ("lib-jmh", True), ("lib-perfect", False), ("lib-tools", False)])
def test_a_perf_modules_main_class_does_not_refuse_the_library(tmp_path, module, library):
    root = _tree(tmp_path, {f"{module}/pom.xml": POM.format(a=module, p=SHADE)})
    assert (library_reading(root) is not None) == library


def test_test_resources_under_src_make_no_test_profile(tmp_path):
    root = _tree(tmp_path, {"core/src/test/resources/log4j-test.yaml": K8S, "src/test/resources/app.yaml": K8S})
    assert propose(root, "svc") == {}


def test_a_top_level_test_environment_still_decides_its_profile(tmp_path):
    root = _tree(tmp_path, {"test/k8s/deployment.yaml": K8S})        # not under src, holds no Python: an environment
    assert list(propose(root, "svc")) == ["test"]


@pytest.mark.parametrize("folder", ["lib-samples", "lib_examples", "lib-config-samples/app", "lib-benchmarks"])
def test_a_named_samples_folder_is_an_example(tmp_path, folder):
    root = _tree(tmp_path, {f"{folder}/k8s/deployment.yaml": K8S})
    assert propose(root, "svc") == {} and library_reading(root) is not None


def test_a_folder_whose_last_word_is_not_an_example_word_still_decides(tmp_path):
    root = _tree(tmp_path, {"samples-deploy/k8s/deployment.yaml": K8S})
    assert list(propose(root, "svc")) == ["default"]


@pytest.mark.parametrize("text, release", [("1.8\n", "8"), ("1.8.0_292\n", "8"), ("17\n", "17"), ("11.0.2\n", "11"),
                                           ("21", "21")])
def test_java_version_file(tmp_path, text, release):
    root = _tree(tmp_path, {"deploy/k8s/deployment.yaml": K8S.replace("rabbitmq:3", "svc"), ".java-version": text})
    assert propose(root, "svc")["default"].get("java_runtime") == release


JAVA = """package u;

public class Pool {
    static final boolean FAST = Boolean.getBoolean("u.fast");
    private final Store store = new Store();

    public void put(int v) {
        if (FAST) {
            store.add(v);
        }
        store.add(v);
    }

    public void close() {
        store.clear();
    }
}

class Store {
    int n;

    void add(int v) {
        n += v;
    }

    void clear() {
        n = 0;
    }
}
"""


@pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(), reason="needs java and the Java extractor jar")
def test_the_first_look_on_a_java_library_reads_the_java_inputs(tmp_path):
    root = _tree(tmp_path, {"src/main/java/u/Pool.java": JAVA})
    out = build_server(prerequisite_problems=[])._tool_manager._tools["propose_deployment_model"].fn(
        root=str(root), service="u")
    assert "library" in out["note"] and not any(q.get("profile") not in (None, "library") for q in out["questions"])
    flq = out["first_look_questions"]
    assert flq["F1"]["options"] == ["u.fast"]
    assert [o["object"] for o in flq["F2"]["objects"]] == ["u.Pool"]
    assert [o["op"] for o in flq["F4"]["operations"]] == ["u.Pool.close"]
