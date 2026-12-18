"""OUT: static test outlines — one shared confirmation record, three renderers."""

from __future__ import annotations

import ast
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from deixon_engine.outline import outline_test
from deixon_engine.repro import FindingLog

CONF = {"id": "abc123", "subject": "Counter", "violated": "NoLostUpdate",
        "schedule": [["t1", "read"], ["t2", "write"], ["t1", "write"]],
        "locations": {"read": {"file": "pkg/c.py", "line": 12, "function": "Counter.get", "source": "x"},
                      "write": {"file": "pkg/c.py", "line": 20, "function": "Counter.inc", "source": "y"}},
        "variables": [{"name": "n", "kind": "python-state", "tags": ["Counter.n"], "checked": []},
                      {"name": "pc", "kind": "program-counter", "tags": [], "checked": []}],
        "assumptions": ["threads share one Counter"], "not_checked": [], "uncertain": [],
        "depends_on": [], "kind": "race", "kind_reason": "needs a switch"}


def test_one_record_renders_three_outlines_with_every_section():
    for lang in ("python", "java", "go"):
        out = outline_test(CONF, lang)
        assert "NOT EXECUTED" in out
        assert "abc123" in out and "NoLostUpdate" in out
        assert "t1" in out and "read" in out and "pkg/c.py:12" in out
        assert "Counter.get" in out and "Counter.inc" in out
        assert "Counter.n" in out and "threads share one Counter" in out
        assert "kind: race" in out


def test_python_outline_parses_and_skips():
    tree = ast.parse(outline_test(CONF, "python"))
    names = [n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]
    assert names == ["test_nolostupdate_counterexample_order"]
    assert "pytest.skip" in outline_test(CONF, "python")


#: The outline compile checks gate on the real toolchain. A missing toolchain is a strict xfail naming the
#: prerequisite, never a skip: a skip in CI would be a lie (the compile never happened), and strict xfail turns
#: a test that passes despite the gate into a failure instead of a fake pass.
GO_PRESENT = shutil.which("go") is not None
JAVAC_PRESENT = shutil.which("javac") is not None


@pytest.mark.xfail(strict=True, condition=not GO_PRESENT,
                   reason="needs the Go toolchain (go is not on PATH)")
def test_go_outline_is_gofmt_clean_and_skips(tmp_path):
    if not GO_PRESENT:
        raise AssertionError("the Go toolchain is missing (go is not on PATH)")
    p = tmp_path / "outline_test.go"
    p.write_text(outline_test(CONF, "go"))
    assert subprocess.run(["gofmt", "-l", str(p)], capture_output=True, text=True).stdout == ""
    assert "t.Skip(" in p.read_text() and "TestCounterNoLostUpdate" in p.read_text()


@pytest.mark.xfail(strict=True, condition=not JAVAC_PRESENT,
                   reason="needs javac (javac is not on PATH)")
def test_java_outline_compiles_and_throws(tmp_path):
    if not JAVAC_PRESENT:
        raise AssertionError("javac is missing (javac is not on PATH)")
    (tmp_path / "CounterOutline.java").write_text(outline_test(CONF, "java"))
    r = subprocess.run(["javac", str(tmp_path / "CounterOutline.java")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert "UnsupportedOperationException" in (tmp_path / "CounterOutline.java").read_text()


def test_thin_records_degrade_to_todos_never_crash():
    for lang in ("python", "java", "go", "cobol"):
        out = outline_test({"id": "x"}, lang)
        assert "NOT EXECUTED" in out and "TODO(schedule)" in out
    assert "TODO(setup)" in outline_test({}, "java")


def test_a_static_bug_carries_its_outline(tmp_path):
    d = tmp_path / ".deixon"
    d.mkdir()
    (tmp_path / "c.py").write_text("x = 1\n")
    with (d / "confirmations.jsonl").open("a") as fh:
        fh.write(json.dumps({**CONF, "verdict": "confirmed", "reasons": [],
                             "runtime": "unknown"}) + "\n")
    f = FindingLog(tmp_path).report(title="t", status="bug", subject="S", property="P",
                                    catalogue="atomicity", confirmation_id="abc123")
    assert "NOT EXECUTED" in f["outline"] and "pytest.skip" in f["outline"]


@pytest.mark.xfail(strict=True, condition=not GO_PRESENT,
                   reason="needs the Go toolchain (go is not on PATH)")
def test_a_go_confirmation_renders_a_go_outline(tmp_path):
    """A real Go confirmation carries a Go outline."""
    if not GO_PRESENT:
        raise AssertionError("the Go toolchain is missing (go is not on PATH)")

    from test_go_confirm import FIX as GOFIX
    from test_go_confirm import LIT, TEMPLATE

    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.confirm_go import confirm_counterexample
    from deixon_engine.queries import GoQueries

    q = GoQueries(GOFIX)
    spec = tmp_path / "G5.tla"
    at = '\\* @at counter.go: "Total++" occurrence 1'
    spec.write_text(TEMPLATE.format(name="G5", xtag="\\* @code Total", atag=f"\\* @code {LIT}\n{at}",
                                    btag="\\* @code Add\n" + at))
    cfg = tmp_path / "G5.cfg"
    cfg.write_text("INIT Init\nNEXT Next\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", run.message
    conf = confirm_counterexample(q, run, spec, cfg)
    assert conf.verdict == "confirmed" and conf.runtime == "go"
    out = outline_test(conf.to_dict(), "go")
    assert "NOT EXECUTED" in out and "t.Skip(" in out
    assert "Total" in out and "Add" in out and "counter.go" in out
    p = tmp_path / "outline_test.go"
    p.write_text(out)
    import subprocess

    assert subprocess.run(["gofmt", "-l", str(p)], capture_output=True, text=True).stdout == ""


def test_tree_language_prefers_java_then_go(tmp_path):
    from deixon_engine.repro import _tree_language
    (tmp_path / "a.py").write_text("x=1\n")
    assert _tree_language(tmp_path) == "python"
    (tmp_path / "go.mod").write_text("module x\n")
    assert _tree_language(tmp_path) == "go"
    (tmp_path / "pom.xml").write_text("<project/>\n")
    assert _tree_language(tmp_path) == "java"
