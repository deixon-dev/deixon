"""The JVM runtime of a Java tree."""

from __future__ import annotations

from pathlib import Path

from deixon_engine.deploy.infer import propose

RUNS = 'COPY app.jar /app.jar\nCMD ["java", "-jar", "/app.jar"]\n'
K8S = ("apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: svc\nspec:\n  replicas: 2\n  template:\n"
       "    spec:\n      containers:\n        - name: svc\n          image: svc\n")


def _tree(tmp_path: Path, files: dict[str, str], pom: str = "<project><artifactId>a</artifactId></project>\n") -> Path:
    (tmp_path / "pom.xml").write_text(pom)
    (tmp_path / "src/main/java/a").mkdir(parents=True)
    (tmp_path / "src/main/java/a/A.java").write_text("package a;\npublic class A {\n    int n;\n}\n")
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return tmp_path


def test_a_jvm_image_states_the_runtime(tmp_path):
    m = propose(_tree(tmp_path, {"Dockerfile": "FROM eclipse-temurin:21-jre\n" + RUNS}), "svc")["default"]
    assert m.get("java_runtime") == "21 (temurin)" and m.values["java_runtime"].status == "inferred"
    assert "FROM eclipse-temurin:21-jre" in m.values["java_runtime"].source


def test_a_profile_dockerfile_states_its_profiles_runtime(tmp_path):
    models = propose(_tree(tmp_path, {"deploy/prod/Dockerfile": "FROM amazoncorretto:17\n" + RUNS}), "svc")
    assert models["prod"].get("java_runtime") == "17 (corretto)"


def test_the_image_and_a_version_file_both_state_it_and_the_profiles_own_wins(tmp_path):
    root = _tree(tmp_path, {"deploy/prod/Dockerfile": "FROM eclipse-temurin:21\n" + RUNS,
                            ".sdkmanrc": "java=17.0.9-tem\n"})
    m = propose(root, "svc")["prod"]
    assert m.get("java_runtime") == "21 (temurin)"                 # profile-less facts first, the profile's win


def test_an_image_with_no_version_states_nothing(tmp_path):
    m = propose(_tree(tmp_path, {"Dockerfile": "FROM openjdk:latest\n" + RUNS, "k8s.yaml": K8S}), "svc")["default"]
    assert m.values["java_runtime"].status == "unknown"


def test_the_compiler_release_is_never_the_runtime(tmp_path):
    pom = ("<project><artifactId>a</artifactId><properties><maven.compiler.release>17</maven.compiler.release>"
           "</properties></project>\n")
    m = propose(_tree(tmp_path, {"k8s.yaml": K8S}, pom=pom), "svc")["default"]
    v = m.values["java_runtime"]
    assert v.status == "unknown" and v.value == "" and "compiled for Java 17 (pom.xml)" in v.source


def test_a_test_directory_dockerfile_does_not_count(tmp_path):
    m = propose(_tree(tmp_path, {"src/test/docker/Dockerfile": "FROM eclipse-temurin:11\n" + RUNS,
                                 "test/it/Dockerfile": "FROM eclipse-temurin:17\n" + RUNS,     # added: mutant 3
                                 "k8s.yaml": K8S}), "svc")["default"]
    assert m.values["java_runtime"].status == "unknown"


def test_a_python_image_keeps_the_python_reading(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "Dockerfile").write_text("FROM python:3.12\nCMD [\"gunicorn\", \"app\"]\n")
    m = propose(tmp_path, "svc")["default"]
    assert m.language == "python" and m.get("python_runtime") == "cpython-gil"
