"""A write through an element a container field hands back
(``m.get(k).add(v)``) is a write of the field. A small tree is written here; S5 is the change-at-a-distance scenario
(tools/dev/scenarios/s5-cache-invalidation)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR, extract

pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")

S5 = Path(__file__).resolve().parents[1] / "tools" / "dev" / "scenarios" / "s5-cache-invalidation"

SRC = """package w;

import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;

public class Grants {
    private final Map<String, Set<String>> m = new HashMap<>();

    void grant(String k, String v) {
        m.get(k).add(v);
    }

    void revoke(String k, String v) {
        m.getOrDefault(k, new HashSet<>()).remove(v);
    }

    boolean has(String k, String v) {
        return m.get(k).contains(v);
    }

    void local(String k, String v) {
        Map<String, Set<String>> mine = new HashMap<>();
        mine.get(k).add(v);
    }
}
"""


@pytest.fixture(scope="module")
def fns(tmp_path_factory):
    root = tmp_path_factory.mktemp("wt1") / "tree"
    (root / "src" / "main" / "java" / "w").mkdir(parents=True)
    (root / "src" / "main" / "java" / "w" / "Grants.java").write_text(SRC)
    return {f["q"]: f for f in extract(root)["functions"]}


def _writes(f, state):
    return [(a["via"], a["line"]) for a in f["accesses"] if a["state"] == state and a["rw"] == "write"]


def test_a_write_through_a_fetched_element_writes_the_field(fns):
    assert _writes(fns["w.Grants.grant"], "w.Grants.m") == [("item", 12)]
    assert _writes(fns["w.Grants.revoke"], "w.Grants.m") == [("item", 16)]


def test_a_read_through_a_fetched_element_writes_nothing(fns):
    assert _writes(fns["w.Grants.has"], "w.Grants.m") == []


def test_a_locals_element_is_no_fields_write(fns):
    assert not [a for a in fns["w.Grants.local"]["accesses"] if a["rw"] == "write" and a["state"].startswith("w.Grants.")]


def test_s5s_revoke_writes_granted(tmp_path):
    root = tmp_path / "s5"
    shutil.copytree(S5 / "base", root)
    shutil.copytree(S5 / "head", root, dirs_exist_ok=True)
    revoke = next(f for f in extract(root)["functions"] if f["q"] == "s5.Perms.revoke")
    assert ("item", 19) in _writes(revoke, "s5.Perms.granted")
