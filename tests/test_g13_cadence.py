"""G1-3 check-cadence delivery test (build paper v2 §8 item 2).

The cadence clause is advisory and routing-independent: ``generate_skeleton`` builds it in
``server.py`` (never from a skill file), so every language's reply carries it, and
``model-slice.md`` §1 holds the full rule beside the ``PlaceholderRefused`` bullet. This file
asserts the delivery surface; ``tests/test_placeholders_ceiling.py`` asserts the unchanged
refusal surfaces (``tla_check`` reports-only census, ``module_check`` still refuses clean via
``require_agent_action``).
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from deixon_engine.mcp.server import _CADENCE_NEXT, build_server

JOBS = '''import threading


class Job:
    def __init__(self):
        self.status = "new"
        self.count = 0
        self._lock = threading.Lock()

    def start(self):
        if self.status == "new":
            self.status = "running"

    def bump(self):
        with self._lock:
            self.count += 1
'''

#: §7: the added cadence text names when to check, never a predicate — it must carry no
#: TLA+ definition or transition-guard content (no Init body, no implication, no guard
#: conjunction/disjunction, no primed assignment).
FORBIDDEN = ("Init ==", "=>", "\\/", "/\\", "' =", "'=")

#: Markers that keep the no-content assertion from being vacuous.
CADENCE_MARKERS = (
    "call `tla_check` right after the first complete draft",
    "one whose `Init` is written",
    "at least one action of yours is reached by `Next`",
    "whose `.cfg` is present",
    "at most 3 consecutive write/edit turns to `.tla`/`.cfg`",
    "re-check before further polish",
)


def _tools():
    return build_server(prerequisite_problems=[])._tool_manager._tools


def _note(root: Path):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "g13 cadence test")


def _python_tree(root: Path) -> None:
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "jobs.py").write_text(JOBS)


def _assert_no_init_or_guard(text: str) -> None:
    flat = " ".join(text.split())   # the skill bullet wraps across lines; markers are single-line
    for marker in CADENCE_MARKERS:
        assert marker in flat, marker
    for bad in FORBIDDEN:
        assert bad not in flat, bad


def test_python_generate_skeleton_next_carries_cadence(tmp_path):
    _python_tree(tmp_path)
    _note(tmp_path)
    out = _tools()["generate_skeleton"].fn(root=str(tmp_path), bundle="pkg")
    assert "next" in out
    assert out["next"].endswith(_CADENCE_NEXT)
    assert "read_skill(\"model-slice-python\")" in out["next"]
    _assert_no_init_or_guard(_CADENCE_NEXT)


@pytest.mark.skipif(shutil.which("java") is None, reason="needs java for the Java extractor")
def test_java_generate_skeleton_next_carries_cadence(tmp_path):
    from deixon_engine.index.java import JAR, java_inputs
    if not JAR.exists():
        pytest.skip("needs the Java extractor jar")
    root = tmp_path / "v0"
    shutil.copytree(Path(__file__).parent / "fixtures" / "java" / "v0", root)
    _note(root)
    bundle = "+".join(java_inputs(root).index.bundles[0])
    out = _tools()["generate_skeleton"].fn(root=str(root), bundle=bundle,
                                           functions=["fx.Volatiles.Counter.inc"], module="Counter")
    assert "next" in out
    assert out["next"].endswith(_CADENCE_NEXT)
    assert "Check cadence: call `tla_check` right after the first complete draft" in out["next"]


def test_read_skill_model_slice_contains_the_full_cadence_rule():
    from deixon_engine.mcp.skills import skill_text
    text = skill_text("model-slice")
    start = text.index("**Check cadence")
    end = text.find("\n- ", start)
    bullet = text[start:end if end != -1 else len(text)]
    _assert_no_init_or_guard(bullet)
    assert "the skeleton reply's `next` step carries it" in bullet


def test_generate_skeleton_refusal_replies_are_unchanged(tmp_path):
    _python_tree(tmp_path)
    _note(tmp_path)
    out = _tools()["generate_skeleton"].fn(root=str(tmp_path), bundle="no-such-bundle")
    assert out.get("refused") == "Refusal"
    assert "next" not in out
    assert "Check cadence" not in str(out)


def test_added_cadence_text_has_no_init_or_guard_content():
    from deixon_engine.mcp.skills import skill_text
    _assert_no_init_or_guard(_CADENCE_NEXT)
    text = skill_text("model-slice")
    start = text.index("**Check cadence")
    end = text.find("\n- ", start)
    _assert_no_init_or_guard(text[start:end if end != -1 else len(text)])
