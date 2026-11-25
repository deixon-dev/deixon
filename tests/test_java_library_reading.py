"""The library reading for Java trees, from their build files."""

from __future__ import annotations

from pathlib import Path

import pytest

from deixon_engine.deploy.infer import library_reading, no_deployment

POM = """<project xmlns="http://maven.apache.org/POM/4.0.0"><modelVersion>4.0.0</modelVersion>
<groupId>g</groupId><artifactId>{a}</artifactId><version>1</version>{packaging}
<build><plugins>{plugins}</plugins></build></project>
"""
SPRING = "<plugin><groupId>org.springframework.boot</groupId><artifactId>spring-boot-maven-plugin</artifactId></plugin>"
SHADE = ("<plugin><artifactId>maven-shade-plugin</artifactId><configuration><transformers><transformer>"
         "<mainClass>a.Main</mainClass></transformer></transformers></configuration></plugin>")


def _pom(packaging: str = "", plugins: str = "", a: str = "lib") -> str:
    return POM.format(a=a, packaging=f"<packaging>{packaging}</packaging>" if packaging else "", plugins=plugins)


def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    src = tmp_path / "src" / "main" / "java" / "a"
    src.mkdir(parents=True, exist_ok=True)
    (src / "A.java").write_text("package a;\npublic class A { int n; }\n")
    return tmp_path


@pytest.mark.parametrize("files, library", [
    ({"pom.xml": _pom()}, True),
    ({"pom.xml": _pom("pom"), "core/pom.xml": _pom("bundle", a="core"),
      "lib-examples/pom.xml": _pom(plugins=SHADE, a="ex")}, True),           # the examples module does not count
    ({"pom.xml": _pom(plugins=SPRING)}, False),
    ({"pom.xml": _pom(plugins=SHADE)}, False),
    ({"pom.xml": _pom("war")}, False),
    ({"build.gradle": "plugins {\n    id 'java-library'\n}\n"}, True),
    ({"build.gradle": "plugins {\n    id 'application'\n}\napplication { mainClass = 'a.Main' }\n"}, False),
    ({"build.gradle": "plugins {\n    alias(libs.plugins.boot)\n}\n"}, False),   # computed: cannot read
    ({"build.gradle": "apply from: \"${rootDir}/common.gradle\"\n", "common.gradle": "apply plugin: 'java'\n"}, True),
    ({"build.gradle": "apply from: \"${rootDir}/common.gradle\"\n",
      "common.gradle": "apply plugin: 'application'\n"}, False),              # read through the applied script
    ({"build.gradle": "apply from: 'https://example.org/x.gradle'\n"}, False),
    ({"pom.xml": _pom(), "Dockerfile": "FROM gitpod/workspace-full\nRUN echo hi\n"}, True),
    ({"pom.xml": _pom(), "Dockerfile": "FROM eclipse-temurin:21\nCOPY a.jar /a.jar\nCMD [\"java\", \"-jar\", "
                                       "\"/a.jar\"]\n"}, False),
    ({}, False),                                                               # no build file
])
def test_a_java_trees_library_reading(tmp_path, files, library):
    lib = library_reading(_tree(tmp_path, files))
    assert (lib is not None) == library, lib


def test_a_development_dockerfile_is_noted_and_the_note_names_the_build(tmp_path):
    root = _tree(tmp_path, {"pom.xml": _pom(), "Dockerfile": "FROM gitpod/workspace-full\n"})
    lib = library_reading(root)
    assert "pom.xml" in lib["why"] and lib["noted"] == ["Dockerfile (FROM gitpod/workspace-full, no command: a "
                                                        "development or base image)"]
    assert "the repository is a library" in no_deployment(root, "svc")["note"]


def test_a_python_tree_keeps_the_python_reading(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'pkg'\nversion = '1'\n")
    lib = library_reading(tmp_path)
    assert lib is not None and "package metadata" in lib["why"]
