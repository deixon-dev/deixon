"""Service facts from Spring configuration, for Java trees."""

from __future__ import annotations

from pathlib import Path

from deixon_engine.deploy.infer import library_reading, propose

LIB = "package a;\npublic class A {\n    int n;\n}\n"


def _tree(tmp_path: Path, files: dict[str, str], python: bool = False) -> Path:
    if python:
        (tmp_path / "pkg").mkdir()
        (tmp_path / "pkg" / "__init__.py").write_text("")
    else:
        (tmp_path / "pom.xml").write_text("<project><artifactId>a</artifactId></project>\n")
        (tmp_path / "src/main/java/a").mkdir(parents=True)
        (tmp_path / "src/main/java/a/A.java").write_text(LIB)
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return tmp_path


R = "src/main/resources/"


def test_properties_give_threads_and_the_database_with_its_default_isolation(tmp_path):
    m = propose(_tree(tmp_path, {R + "application.properties": "# web\nserver.tomcat.max-threads=200\n"
                                 "spring.datasource.url=jdbc:postgresql://db/app\n"}), "svc")["default"]
    assert m.get("threads") == "200" and m.get("db_engine") == "postgresql"
    assert m.get("db_isolation") == "read_committed" and "default" in m.values["db_isolation"].source
    assert m.language == "java"


def test_nested_yaml_gives_virtual_threads_and_kafka(tmp_path):
    m = propose(_tree(tmp_path, {R + "application.yml": "spring:\n  threads:\n    virtual:\n      enabled: true\n"
                                 "  kafka:\n    bootstrap-servers: k:9092\n"}), "svc")["default"]
    assert m.get("threads") == "virtual threads (many, unpooled)" and m.get("messaging") == "kafka"


def test_a_profile_file_gives_its_profiles_isolation(tmp_path):
    models = propose(_tree(tmp_path, {R + "application-prod.yml":
                                      "spring:\n  datasource:\n    hikari:\n      transaction-isolation: "
                                      "TRANSACTION_SERIALIZABLE\n"}), "svc")
    assert models["prod"].get("db_isolation") == "serializable"


def test_a_placeholder_states_nothing(tmp_path):
    # a key that takes any value: the placeholder must not become one (added after mutant 2 survived)
    assert propose(_tree(tmp_path, {R + "application.properties": "spring.datasource.url=${DB_URL}\n"
                                    "spring.cache.type=${CACHE_TYPE}\n"}), "svc") == {}


def test_test_resources_do_not_count_and_the_tree_stays_a_library(tmp_path):
    root = _tree(tmp_path, {"src/test/resources/application.yaml": "server:\n  tomcat:\n    threads:\n      max: 9\n"})
    assert propose(root, "svc") == {} and library_reading(root) is not None


def test_a_python_trees_application_yml_is_read_by_the_generic_walker_only(tmp_path):
    root = _tree(tmp_path, {"application.yml": "spring:\n  kafka:\n    bootstrap-servers: k:9092\n"}, python=True)
    assert all(m.get("messaging") != "kafka" for m in propose(root, "svc").values())
