"""The state manifest (layout.STATE_KINDS), the undeclared-state refusal, the literal lint."""

import ast
import re
from pathlib import Path

import pytest

from deixon_engine.errors import Refusal, UndeclaredState
from deixon_engine.layout import (
    DECISION_STATE,
    STATE_KINDS,
    is_decision,
    match_kind,
    state_inventory,
    state_path,
    tree_state_path,
)

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "deixon_engine"


def test_undeclared_state_refused():
    """Negative (Rule 2): a state path no manifest entry matches is refused at the call."""
    with pytest.raises(UndeclaredState):
        state_path("/tmp", "nope.json")
    with pytest.raises(UndeclaredState):
        state_path("/tmp", "slices", "evil.xyz")
    with pytest.raises(UndeclaredState):
        state_path("/tmp", "deployment", "svc", "prof.json", "deeper")
    with pytest.raises(UndeclaredState):
        state_path("/tmp")
    with pytest.raises(UndeclaredState):
        tree_state_path("/tmp", "nope.json")
    try:
        state_path("/tmp", "nope.json")
    except UndeclaredState as exc:
        assert "nope.json" in str(exc)
        assert isinstance(exc, Refusal)


def test_declared_shapes_pass():
    assert state_path("/tmp", "policy.yaml").name == "policy.yaml"
    assert state_path("/tmp", "interfaces", "shop.orders").name == "shop.orders"
    assert state_path("/tmp", "deployment").name == "deployment"
    assert state_path("/tmp", "slices", "sl-abc123.yaml").name == "sl-abc123.yaml"
    assert state_path("/tmp", "workflow", "waivers.jsonl").name == "waivers.jsonl"
    assert state_path("/tmp", "judge.jsonl").name == "judge.jsonl"


def test_decision_state_derived():
    """DECISION_STATE is the manifest's exact decision entries (the last three were added to the first ten)."""
    assert DECISION_STATE == (
        ("answers.yaml",), ("answers.json",), ("policy.yaml",), ("scenarios.jsonl",),
        ("questions.jsonl",), ("deployment",), ("driver.json",), ("driver.pub",),
        ("driver-envelopes",), ("driver-rounds.jsonl",), ("slices", "choices.jsonl"),
        ("blanket.json",), ("workflow", "recovered.json"), ("workflow", "waivers.jsonl"),
    )
    assert is_decision(("workflow", "waivers.jsonl"))
    assert is_decision(("workflow", "recovered.json"))
    assert is_decision(("blanket.json",))
    assert is_decision(("deployment", "svc", "prof.json"))
    assert is_decision(("slices", "choices.jsonl"))
    assert not is_decision(("slices", "sl-abc123.yaml"))   # wildcard: declared, not in the redirect
    assert not is_decision(("slices", "lazy.jsonl"))


def test_manifest_schema():
    seen = set()
    for entry in STATE_KINDS:
        assert len(entry) == 5, entry
        pattern, cls, scope, fmt, writer = entry
        assert cls in ("contract", "repo", "decision", "cache"), entry
        assert scope in ("tree", "module"), entry
        assert fmt in ("json", "jsonl", "yaml", "dir", "tla", "text"), entry
        assert writer, entry
        assert pattern not in seen, entry
        seen.add(pattern)
    # every tree head is itself declared (bare-dir calls are legal)
    heads = {e[0][0] for e in STATE_KINDS if e[2] == "tree" and "*" not in e[0][0]}
    for head in heads:
        assert match_kind((head,)) is not None, head


def hand_literals(path: Path) -> list[tuple[int, str]]:
    """Non-docstring string constants naming a state folder: hand-built paths that must use layout.STATE."""
    tree = ast.parse(path.read_text())
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docstrings.add(id(first.value))
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            # a folder name stands alone (".deixon/"); "dev.deixon.replay" is a Java package, not a path.
            if re.search(r"(?<![\w])\.deixon(?![\w])", node.value):
                hits.append((node.lineno, node.value.strip()[:90]))
    return hits


def test_no_hand_built_state_paths():
    """The literal lint: outside layout.py, no code names a state folder (docs and comments may)."""
    offenders = {}
    for path in sorted(SRC.rglob("*.py")):
        if path.name == "layout.py":
            continue
        hits = hand_literals(path)
        if hits:
            offenders[path.relative_to(SRC).as_posix()] = hits
    assert offenders == {}, offenders


def test_lint_catches_planted_literal(tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_text('from pathlib import Path\n\n\ndef f(root):\n    return root / ".deixon" / "x"\n')
    assert hand_literals(bad) != []
    good = tmp_path / "good.py"
    good.write_text('"""Lives under ``.deixon/``."""\n\nPKG = "dev.deixon.replay.Main"\n')
    assert hand_literals(good) == []


def test_state_inventory(tmp_path):
    sd = tmp_path / ".deixon"
    (sd / "slices").mkdir(parents=True)
    (sd / "interfaces" / "b").mkdir(parents=True)
    (sd / "cache").mkdir(parents=True)
    (sd / "policy.yaml").write_text("x: 1\n")
    (sd / "slices" / "choices.jsonl").write_text("{}\n")
    (sd / "slices" / "sl-a.yaml").write_text("id: sl-a\n")
    (sd / "interfaces" / "b" / "interface.json").write_text("{}\n")
    (sd / "cache" / "q.json").write_text("{}\n")
    (sd / "rogue.txt").write_text("not declared\n")
    inv = state_inventory(tmp_path)
    assert inv["root"] == str(tmp_path)
    assert inv["state_dir"] == ".deixon"
    by_pattern = {k["pattern"]: k for k in inv["kinds"]}
    assert by_pattern["policy.yaml"]["class"] == "decision"
    assert by_pattern["slices/choices.jsonl"]["class"] == "decision"
    assert by_pattern["slices/*.yaml"]["class"] == "decision"
    assert by_pattern["interfaces/*"]["class"] == "contract"
    assert by_pattern["cache/*"]["class"] == "cache"
    assert by_pattern["policy.yaml"]["files"] == 1
    assert by_pattern["policy.yaml"]["bytes"] > 0
    assert by_pattern["policy.yaml"]["writer"] == "survey/policy.py"
    assert inv["undeclared"] == [".deixon/rogue.txt"]


def test_state_inventory_missing_dir(tmp_path):
    inv = state_inventory(tmp_path / "empty")
    assert inv["kinds"] == [] and inv["undeclared"] == []
