"""GOVERNANCE.md Rule 2, as tests: every function that raises a refusal has a test that calls it inside
``pytest.raises``.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "deixon_engine"
TESTS = ROOT / "tests"


def refusal_classes(sources: list[str]) -> set[str]:
    """``Refusal`` and every class defined in the sources that subclasses it, transitively.

    Computed rather than listed: a hand-kept list missed AnswerRefused and would miss
    every refusal added later, which is the gap Rule 2 exists to close.
    """
    bases: dict[str, set[str]] = {}
    for s in sources:
        for node in ast.walk(ast.parse(s)):
            if isinstance(node, ast.ClassDef):
                bases[node.name] = {b.id if isinstance(b, ast.Name) else getattr(b, "attr", "") for b in node.bases}
    found = {"Refusal"}
    changed = True
    while changed:
        changed = False
        for cls, bs in bases.items():
            if cls not in found and bs & found:
                found.add(cls)
                changed = True
    return found


REFUSALS = refusal_classes([p.read_text(errors="replace") for p in SRC.rglob("*.py")])


def refusing_functions(source: str) -> set[str]:
    """Names of functions whose own body raises a refusal."""
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for sub in ast.walk(node):
                if isinstance(sub, ast.Raise) and sub.exc is not None:
                    call = sub.exc.func if isinstance(sub.exc, ast.Call) else sub.exc
                    name = call.id if isinstance(call, ast.Name) else getattr(call, "attr", "")
                    if name in REFUSALS:
                        found.add(node.name)
    return found


def names_tested_under_raises(test_source: str) -> set[str]:
    """Names called inside any ``with pytest.raises(...)`` block."""
    names = set()
    for node in ast.walk(ast.parse(test_source)):
        if isinstance(node, ast.With) and any(
                isinstance(i.context_expr, ast.Call) and getattr(i.context_expr.func, "attr", "") == "raises"
                for i in node.items):
            for sub in ast.walk(ast.Module(body=node.body, type_ignores=[])):
                if isinstance(sub, ast.Call):
                    f = sub.func
                    names.add(f.id if isinstance(f, ast.Name) else getattr(f, "attr", ""))
    return names


def untested_refusals(src_sources: list[str], test_sources: list[str]) -> set[str]:
    raising = set().union(*(refusing_functions(s) for s in src_sources)) if src_sources else set()
    tested = set().union(*(names_tested_under_raises(s) for s in test_sources)) if test_sources else set()
    # a refusal raised by a helper counts as tested when a test drives it through any caller
    # that the helper's module exposes; keep the rule strict: the function itself is named.
    return raising - tested


def test_every_refusal_has_a_negative_test():
    src = [p.read_text(errors="replace") for p in SRC.rglob("*.py")]
    tests = [p.read_text(errors="replace") for p in TESTS.rglob("test_*.py")]
    missing = untested_refusals(src, tests)
    assert not missing, f"functions that refuse but have no test inside pytest.raises: {sorted(missing)}"


def test_refusal_classes_are_found_transitively():
    src = "class Refusal(Exception): pass\nclass A(Refusal): pass\nclass B(A): pass\nclass C(Exception): pass\n"
    assert refusal_classes([src]) == {"Refusal", "A", "B"}
    assert {"AnswerRefused", "LintRejected", "OverconstrainedModel"} <= REFUSALS


def test_the_refusal_check_fires_on_an_untested_gate():
    src = "from x import Refusal\ndef gate(a):\n    if a:\n        raise Refusal('no')\n"
    assert untested_refusals([src], ["def test_other():\n    pass\n"]) == {"gate"}
    tested = "import pytest\ndef test_gate():\n    with pytest.raises(Refusal):\n        gate(1)\n"
    assert untested_refusals([src], [tested]) == set()


def test_no_third_party_jars_in_the_tree():
    for jar in ("tla2tools.jar", "alloy.jar"):
        assert not (SRC / "tools" / jar).exists(), f"{jar} must be fetched, not committed"


def test_tool_manifest_pins_url_hash_and_license():
    import yaml
    man = yaml.safe_load((SRC / "tools" / "jars.yaml").read_text())
    assert set(man) == {"tla2tools.jar", "alloy.jar", "apalache.tgz"}
    for tool, e in man.items():
        assert e["url"].startswith("https://github.com/"), tool
        if "mirror" in e:               # the mirror is this project's own release, never a third party
            assert e["mirror"].startswith("https://github.com/deixon-dev/deixon/releases/download/"), tool
        assert len(e["sha256"]) == 64 and all(c in "0123456789abcdef" for c in e["sha256"]), tool
        assert e["license"] and e["version"], tool


def sh_syntax_ok(path: Path) -> bool:
    """``sh -n`` accepts the file: the MCP launcher must stay POSIX sh (``.mcp.json`` runs it directly)."""
    import subprocess
    return subprocess.run(["sh", "-n", str(path)], capture_output=True).returncode == 0


def test_the_mcp_launcher_is_posix_clean_executable_and_crlf_free():
    shim = ROOT / "tools" / "deixon-mcp.sh"
    assert sh_syntax_ok(shim)
    assert shim.stat().st_mode & 0o111, "the launcher must stay executable"
    assert b"\r" not in shim.read_bytes(), "CRLF breaks the shebang line"


def test_the_shell_syntax_check_fires(tmp_path):
    bad = tmp_path / "bad.sh"
    bad.write_text("#!/bin/sh\nif [ ; then\n")
    assert not sh_syntax_ok(bad)
    good = tmp_path / "good.sh"
    good.write_text("#!/bin/sh\necho hi\n")
    assert sh_syntax_ok(good)


def test_registered_tools_include_the_workflow_gates():
    """A dropped @server.tool() decorator silently unregisters a tool (staging
    corruption left workflow_done unregistered: e60134a): the entries and
    gates must be registered."""
    from deixon_engine.mcp.server import build_server
    tools = build_server()._tool_manager._tools
    for name in ("begin_run", "check_binding", "export_handoff", "drift_check",
                 "workflow_done", "carry_properties", "accept_recovered", "drop_recovered",
                 "recover_requirements", "review_diff", "review_commits", "golden_review",
                 "golden_approve", "golden_run", "forge_done", "done_check"):
        assert name in tools
