"""One state folder: ``.deixon/`` everywhere; a stray folder of another name is ignored, never read."""

import textwrap
from pathlib import Path

import pytest

from deixon_engine.index.tree import tree_index
from deixon_engine.layout import module_spec_dir, state_dir, state_path
from deixon_engine.mcp.server import build_server
from deixon_engine.review.diff import changed_files
from deixon_engine.survey.policy import RunNotAllowed, load_policy, require_running_allowed

TOOLS = build_server(prerequisite_problems=[])._tool_manager._tools
CODE = textwrap.dedent('''
    import threading

    COUNT = 0

    def bump():
        global COUNT
        COUNT = COUNT + 1

    def start():
        for _ in range(2):
            threading.Thread(target=bump).start()
''')


def tree(tmp: Path) -> Path:
    from deixon_engine.refine.begin import note_stateless
    (tmp / "pkg").mkdir(parents=True)
    (tmp / "pkg" / "__init__.py").write_text("")
    (tmp / "pkg" / "work.py").write_text(CODE)
    note_stateless(str(tmp), "state-folder tests run outside a run")
    return tmp


def test_a_new_tree_gets_the_deixon_folder(tmp_path):
    root = tree(tmp_path)
    assert state_dir(root) == root / ".deixon"
    TOOLS["propose_slices"].fn(root=str(root))
    assert (root / ".deixon" / "slices" / "proposals.json").is_file()


def test_a_stray_old_folder_is_ignored(tmp_path):
    root = tree(tmp_path)
    (root / ".oldstate").mkdir()
    (root / ".oldstate" / "policy.yaml").write_text("first_look:\n  depth_slices: 7\n")
    assert state_dir(root) == root / ".deixon"
    assert state_path(root, "policy.yaml") == root / ".deixon" / "policy.yaml"
    assert load_policy(root).depth_slices == 3  # the default: the stray file is not read


def test_a_file_is_read_from_the_state_folder(tmp_path):
    (tmp_path / ".deixon").mkdir()
    (tmp_path / ".deixon" / "policy.yaml").write_text("first_look:\n  depth_slices: 7\n")
    assert state_path(tmp_path, "policy.yaml") == tmp_path / ".deixon" / "policy.yaml"
    assert load_policy(tmp_path).depth_slices == 7


def test_module_spec_folders_follow_the_root(tmp_path):
    root = tree(tmp_path)
    assert module_spec_dir(tree_index(root), ("pkg",)).name == ".deixon"
    (root / "pkg" / ".deixon").mkdir()
    (root / "pkg" / ".deixon" / "Work.tla").write_text("---- MODULE Work ----\n====\n")
    assert (module_spec_dir(tree_index(root), ("pkg",)) / "Work.tla").is_file()


def _java_tree(root: Path, *rel: str) -> Path:
    for r in rel:
        p = root / r
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("package org.x;\npublic class A { int f; }\n" if r.endswith(".java") else "")
    return root


def test_java_spec_folder_stays_inside_the_root_on_flat_layouts(tmp_path):
    # files directly under root with a dotted package used to walk
    # above the root (PermissionError writing outside it).
    root = _java_tree(tmp_path / "flat", "A.java")
    index = tree_index(root)
    bundle = (next(iter(index.modules)),)
    got = module_spec_dir(index, bundle)
    assert got.is_relative_to(root.resolve())
    assert got == root / ".deixon"


def test_java_spec_folder_prefers_the_module_dir(tmp_path):
    root = _java_tree(tmp_path / "mod", "mod-a/src/main/java/org/x/A.java", "mod-a/pom.xml")
    index = tree_index(root)
    (name,) = [m for m in index.modules if "org.x" in m] or [next(iter(index.modules))]
    got = module_spec_dir(index, (name,))
    assert got.is_relative_to(root.resolve())
    assert got == root / "mod-a" / ".deixon"


def test_the_review_does_not_read_spec_files_as_code(tmp_path):
    base, head = tmp_path / "base", tmp_path / "head"
    for r in (base, head):
        (r / ".deixon").mkdir(parents=True)
        (r / "m.py").write_text("x = 1\n")
    (head / ".deixon" / "Spec.py").write_text("y = 2\n")
    assert changed_files(base, head, (".py",)) == []


def test_the_replay_variable_turns_the_replay_on(tmp_path, monkeypatch):
    monkeypatch.delenv("DEIXON_REPLAY", raising=False)
    with pytest.raises(RunNotAllowed, match="static-only"):
        require_running_allowed(tmp_path)
    monkeypatch.setenv("DEIXON_REPLAY", "1")
    with pytest.raises(RunNotAllowed, match="evidence policy"):      # past the static-only gate, at the policy
        require_running_allowed(tmp_path)
