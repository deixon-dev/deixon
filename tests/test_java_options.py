"""The F1 options checklist on Java. A small tree is written here."""

from __future__ import annotations

import shutil

import pytest

from deixon_engine.deploy.java_options import java_option_checklist
from deixon_engine.facts.raw import inputs_from_raw
from deixon_engine.index.java import JAR, extract
from deixon_engine.mcp.server import build_server

pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")

SRC = """package o;

import java.util.Properties;

public class Sched {
    static final boolean FLAG = Boolean.getBoolean("o.flag");
    static final String PROP_X = "o.x";
    private final Properties cfg = new Properties();
    private int mode;

    public void start() {
        if (FLAG) {
            mode = 1;
        }
        String t = System.getProperty("o.t", "30");
        if (t.isEmpty()) {
            mode = 2;
        }
        String x = cfg.getProperty(PROP_X);
        if (x != null) {
            mode = 3;
        }
        String quiet = System.getProperty("o.quiet");
        long w = Long.getLong("o.w", Math.max(1L, 2L));
        if (w > 0) {
            mode = 4;
        }
        if (cfg.getProperty(Other.PROP_X) != null) {
            mode = 5;
        }
        new Thread(this::start).start();
    }
}

class Other {
    static final String PROP_X = "o.other.x";
}
"""


@pytest.fixture(scope="module")
def tree(tmp_path_factory):
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path_factory.mktemp("jo1") / "tree"
    (root / "src" / "main" / "java" / "o").mkdir(parents=True)
    note_stateless(str(root), "options tests run outside a run")
    (root / "src" / "main" / "java" / "o" / "Sched.java").write_text(SRC)
    # added after the comparison with the count: a default with parentheses, and a constant name two classes share
    return root


@pytest.fixture(scope="module")
def rows(tree):
    raw = extract(tree)
    return {r["name"]: r for r in java_option_checklist(raw, inputs_from_raw(raw, tree).facts)["options"]}


def test_a_boolean_property_tested_in_an_if_is_listed_with_its_reach(rows):
    r = rows["o.flag"]
    assert r["kind"] == "property" and r["guards"][0]["test"] == "FLAG"
    assert r["reach"]["functions"] == ["o.Sched.start"] and "o.Sched.mode" in r["reach"]["items"]


def test_a_property_with_a_default_gives_it(rows):
    assert rows["o.t"]["default"] == '"30"'


def test_a_key_read_through_a_constant_is_listed_by_its_value(rows):
    assert rows["o.x"]["kind"] == "key"


def test_a_default_with_parentheses_is_read_whole(rows):
    assert rows["o.w"]["default"] == "Math.max(1L, 2L)"


def test_a_constant_name_two_classes_share_resolves_by_its_class(rows):
    assert "o.other.x" in rows                     # Other.PROP_X, qualified
    assert rows["o.x"]["guard_count"] == 1          # the unqualified PROP_X is Sched's own


def test_a_read_no_branch_tests_is_not_listed(rows):
    assert "o.quiet" not in rows


def test_the_server_returns_the_java_options_and_the_question(tree):
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    out = tools["option_checklist"].fn(str(tree))
    assert "not_available" not in out and {r["name"] for r in out["options"]} == {"o.flag", "o.t", "o.x", "o.w", "o.other.x"}
    assert out["question"]["id"] == "F1" and "o.flag" in out["question"]["question"]
