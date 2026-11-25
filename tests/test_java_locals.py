"""A Java method's local is a spec variable's ``@code`` target. The
index resolves it, and the queries read its assignments as its writes. A small tree is written here."""

from __future__ import annotations

import shutil

import pytest

from deixon_engine.facts.raw import inputs_from_raw
from deixon_engine.index.java import JAR, extract
from deixon_engine.lints.tla import lint_tags
from deixon_engine.queries import JavaQueries
from deixon_engine.tla.cfg import TlcConfig
from deixon_engine.tla.text import read_module

pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")

SRC = """package p;

import java.util.HashMap;
import java.util.Map;

public class C {
    private final Map<String, String> cache = new HashMap<>();
    private int count;

    public String m(String key) {
        String cal = cache.get(key);
        if (cal == null) {
            cal = key.trim();
            cache.put(key, cal);
        }
        count = count + 1;
        Runnable r = () -> {
            String inner = key;
            cache.put(inner, inner);
        };
        r.run();
        return cal;
    }
}
"""

SPEC = """---- MODULE Loc ----
VARIABLES
    \\* @code p.C.m.cal
    cal,
    pc
Init == cal = "none" /\\ pc = "a"
Next == pc = "a" /\\ cal' = "k" /\\ pc' = "b"
====
"""


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    root = tmp_path_factory.mktemp("jl1") / "tree"
    src = root / "src" / "main" / "java" / "p"
    src.mkdir(parents=True)
    (src / "C.java").write_text(SRC)
    return root


@pytest.fixture(scope="module")
def raw(tree):
    return extract(tree)


@pytest.fixture(scope="module")
def index(raw, tree):
    return inputs_from_raw(raw, tree).index


def test_a_local_resolves_and_a_field_is_not_a_local(index):
    s = index.resolve("p.C.m.cal")
    assert s is not None and s.kind == "local" and s.start == 11
    assert index.resolve("p.C.m.count") is None
    assert index.resolve("p.C.count").kind == "attribute"


def test_a_locals_assignments_are_its_writes(tree, raw):
    q = JavaQueries(tree, raw)
    assert sorted(s.line for s in q.writes("p.C.m", "p.C.m.cal")) == [11, 13]
    w = q.window([("p.C.m", 13, 14)])
    assert [s.line for s in w["writes"].get("p.C.m.cal", [])] == [13]


def test_a_lambdas_local_is_the_lambdas(index, raw):
    lam = next(f["q"] for f in raw["functions"] if "$lambda@" in f["q"])
    assert index.resolve(f"{lam}.inner") is not None
    assert index.resolve("p.C.m.inner") is None


def test_the_lint_accepts_a_tag_naming_a_local(index, tmp_path):
    spec = tmp_path / "Loc.tla"
    spec.write_text(SPEC)
    mod = read_module(SPEC, spec)
    found = lint_tags(mod, TlcConfig(init="Init", next="Next"),
                      code_symbols={r for r in ["p.C.m.cal"] if index.resolve(r) is not None})
    assert not [f for f in found if f.code == "TAG-CODE-UNKNOWN"], found
