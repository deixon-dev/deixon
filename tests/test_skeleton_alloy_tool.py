"""An MCP tool for the Alloy skeleton, with maps as functions and a cited trace.
The Java tree is built in each test from the walkthrough's ``Venue``
(``tools/dev/walkthrough/java/Venue.v1.java``); the Python one is written here."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR
from deixon_engine.mcp.server import build_server

W = Path(__file__).resolve().parents[1] / "tools" / "dev" / "walkthrough"
pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java, Alloy and the Java extractor jar")
POM = "<project><modelVersion>4.0.0</modelVersion><groupId>x</groupId><artifactId>tix</artifactId>" \
      "<version>0</version></project>\n"
PY = '''class Ledger:
    def __init__(self):
        self.owner = {}
        self.tags = set()
        self.count = 0

    def put(self, k, v):
        self.owner[k] = v
'''


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def _venue(tmp_path) -> Path:
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "tix"
    src = root / "src/main/java/com/example/tix"
    src.mkdir(parents=True)
    note_stateless(str(root), "skeleton tests run outside a run")
    (root / "pom.xml").write_text(POM)
    shutil.copy(W / "java" / "Venue.v1.java", src / "Venue.java")
    return root


def _filled(text: str) -> str:
    """The skeleton with its TODO bodies written trivially (frames kept) and the claim stated."""
    text = text.replace("  -- TODO: preconditions and effects on the fields above\n", "")
    text = text.replace("-- TODO claim: <one English sentence stating what must hold, in the reader's terms>",
                        "-- With operations that change nothing, no seat is ever placed.")
    return text.replace("  all s: State | s = s  -- TODO: the structural claim over the fields above",
                        "  all s: State | no s.sectionOf")


def test_the_tool_gives_venue_s_maps_as_functions_and_a_cited_trace(tmp_path):
    out = _tool("generate_alloy_skeleton")(root=str(_venue(tmp_path)), class_ref="com.example.tix.Venue",
                                           pattern="consistency-coherence")
    assert "sectionOf: Elem -> lone Elem" in out["text"] and "seatsIn: Elem -> lone Elem" in out["text"]
    cite = re.search(r"^-- @origin generated  @code (.*)$", out["text"], re.M).group(1).split()
    assert {"com.example.tix.Venue.addSeat", "com.example.tix.Venue.moveSeat"} <= set(cite)
    assert out["operations"][:2] == ["addSeat", "moveSeat"]


def test_once_filled_it_passes_the_code_lint(tmp_path):
    out = _tool("generate_alloy_skeleton")(root=str(_venue(tmp_path)), class_ref="com.example.tix.Venue",
                                           pattern="consistency-coherence")
    m = tmp_path / "VenueStruct.als"
    m.write_text(_filled(out["text"]))
    res = _tool("alloy_check")(model=str(m), mode="code")
    assert "refused" not in res, res
    assert res["outcome"] in ("clean", "violated")


def test_write_puts_it_in_the_bundle_spec_directory(tmp_path):
    root = _venue(tmp_path)
    out = _tool("generate_alloy_skeleton")(root=str(root), class_ref="com.example.tix.Venue",
                                           pattern="hierarchy-containment", write=True)
    assert Path(out["path"]) == root / ".deixon" / "VenueStruct.als" and Path(out["path"]).exists()


def test_a_python_dict_is_a_function_and_a_set_a_relation(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "skeleton tests run outside a run")
    (tmp_path / "led").mkdir()
    (tmp_path / "led" / "__init__.py").write_text("")
    (tmp_path / "led" / "ledger.py").write_text(PY)
    out = _tool("generate_alloy_skeleton")(root=str(tmp_path), class_ref="led.ledger.Ledger",
                                           pattern="relational-properties")
    assert "owner: Elem -> lone Elem" in out["text"] and "tags: set Elem" in out["text"]
    assert "count: Int" in out["text"]


def test_an_unknown_pattern_is_refused_with_the_list(tmp_path):
    out = _tool("generate_alloy_skeleton")(root=str(_venue(tmp_path)), class_ref="com.example.tix.Venue",
                                           pattern="nope")
    assert out["refused"] and "hierarchy-containment" in out["reason"]
