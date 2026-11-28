"""A precondition flag of its own. The review lists every call
edge a change adds from a function it touched to a method whose doc states a precondition, with the sentence and its
kind, whether or not a proposal covers it."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR
from deixon_engine.mcp.server import build_server
from deixon_engine.review.preconditions import new_precondition_calls

FIX = Path(__file__).parent / "fixtures"
TOOLS = build_server(prerequisite_problems=[])._tool_manager._tools
needs_java = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")
IMPORTER = """package st;

public class Importer {
    private final Tiers tiers;
    private final Layout layout;

    public Importer(Tiers tiers, Layout layout) {
        this.tiers = tiers;
        this.layout = layout;
    }

    public void apply(String tier, String parent) {
%s
    }
}
"""


def trees(tmp: Path, src: Path, base_body: str | None, head_body: str, rel: str = "src/main/java/st/Importer.java"):
    base, head = tmp / "base", tmp / "head"
    shutil.copytree(src, base)
    shutil.copytree(src, head)
    if base_body is not None:
        (base / rel).write_text(IMPORTER % base_body)
    (head / rel).write_text(IMPORTER % head_body)
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(base), "precondition tests run outside a run")
    return base, head


def review(base, head, service="st"):
    return TOOLS["review_diff"].fn(base_root=str(base), head_root=str(head), service=service, profile="library")


@needs_java
def test_a_new_call_into_a_documented_precondition_is_flagged(tmp_path):
    base, head = trees(tmp_path, FIX / "java" / "structural", None, "        tiers.reparent(tier, parent);")
    calls = review(base, head)["precondition_calls"]["calls"]
    assert calls == [{"caller": "st.Importer.apply", "callee": "st.Tiers.reparent",
                      "precondition": "The new parent must not be the tier itself or below it.", "kind": "argument"}]


@needs_java
def test_a_call_already_there_at_base_is_not_flagged(tmp_path):
    base, head = trees(tmp_path, FIX / "java" / "structural", "        tiers.reparent(tier, parent);",
                       "        tiers.reparent(tier, parent);\n        tiers.reparent(parent, tier);")
    assert review(base, head)["precondition_calls"]["calls"] == []


def test_a_function_calling_itself_is_not_flagged():
    pre = {"m.f": {"precondition": "x must be positive.", "kind": "argument"}}
    assert new_precondition_calls(set(), {("m.f", "m.f")}, {"m.f"}, pre) == []
    assert new_precondition_calls(set(), {("m.g", "m.f")}, {"m.g"}, pre)[0]["caller"] == "m.g"


def test_python_lifecycle_precondition(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    src = FIX / "python" / "precond"
    base, head = tmp_path / "base", tmp_path / "head"
    shutil.copytree(src, base)
    shutil.copytree(src, head)
    note_stateless(str(base), "precondition tests run outside a run")
    (head / "svc" / "app.py").write_text("from svc.conn import Conn\n\n\ndef run(c: Conn):\n    c.start()\n"
                                         "    c.send(b'x')\n    c.ping()\n")
    calls = review(base, head, "svc")["precondition_calls"]["calls"]
    assert [(c["caller"], c["callee"], c["kind"]) for c in calls] == [("svc.app.run", "svc.conn.Conn.send", "lifecycle")]
    assert calls[0]["precondition"] == "Must be called after start()."


@needs_java
def test_a_callee_without_a_stated_precondition_gives_nothing(tmp_path):
    base, head = trees(tmp_path, FIX / "java" / "structural", None, "        layout.addSeat(tier, parent);")
    assert review(base, head)["precondition_calls"]["calls"] == []
