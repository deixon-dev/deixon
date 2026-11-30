"""The code-tag gate: no check with an untagged action.

Every action except a terminally named one (Done and confirm.py's
TERMINAL_PCS) needs the @code function it models, so the review can
attribute it and confirmation can locate it. Refusals land before any
checker starts.
"""

from pathlib import Path

import pytest

from deixon_engine.skeleton.tla import CodeTagRefused, require_code_tags

SPEC = """---- MODULE M ----
EXTENDS Integers
VARIABLES x
Init == x = 0
\\* @code pkg.Mod.bump
Bump == x' = x + 1
Done == x = 1 /\\ UNCHANGED x
====
"""

NOTAG = """---- MODULE M ----
EXTENDS Integers
VARIABLES x
Init == x = 0
Bump == x' = x + 1
Done == x = 1 /\\ UNCHANGED x
====
"""


def _write(tmp_path, spec=SPEC):
    mod = tmp_path / "M.tla"
    mod.write_text(spec)
    return mod


def test_tagged_actions_and_done_pass(tmp_path):
    require_code_tags(_write(tmp_path))
    require_code_tags(tmp_path / "Missing.tla")      # unreadable: caller's error


def test_untagged_action_names_it(tmp_path):
    with pytest.raises(CodeTagRefused, match="no @code tag.*Bump"):
        require_code_tags(_write(tmp_path, NOTAG))


def test_module_check_refuses_untagged_actions_before_any_checker_runs(tmp_path):
    import shutil

    from deixon_engine.mcp.server import build_server
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "confapp"
    shutil.copytree(Path(__file__).resolve().parent / "fixtures" / "confirm" / "confapp", root)
    note_stateless(str(root), "code-tag tests run outside a run")
    d = root / "confapp" / ".deixon"
    stripped = (d / "Counter.tla").read_text().replace("\\* @code Counter.incr\n", "", 1)
    assert stripped != (d / "Counter.tla").read_text()
    (d / "Counter.tla").write_text(stripped)
    fn = build_server(prerequisite_problems=[])._tool_manager._tools["module_check"].fn
    out = fn(root=str(root), bundle="confapp", module=str(d / "Counter.tla"), cfg=str(d / "Counter.cfg"))
    assert out["refused"] == "CodeTagRefused"
