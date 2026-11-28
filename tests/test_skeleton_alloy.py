"""The curated-only Alloy skeleton generator (skeleton/alloy.py)."""

import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from deixon_engine.errors import Refusal  # noqa: E402
from deixon_engine.index.python import build_index  # noqa: E402
from deixon_engine.skeleton.alloy import generate  # noqa: E402

CODE = """\
    import threading

    class Bag:
        def __init__(self):
            self.items = set()
            self.count: int = 0
            self._lock = threading.Lock()
            self.name = "bag"

        def add(self, x):
            # extracted (real) op semantics replaced the no-op stubs, so the
            # baseline holds only when the code maintains the count (as here: guarded add)
            if x in self.items:
                return
            self.items.add(x)
            self.count += 1

        def take(self):
            self.items.pop()
            self.count -= 1

    class Empty:
        def __init__(self):
            self.fn = lambda: None
    """


def _index(tmp_path: Path) -> object:
    (tmp_path / "pkg").mkdir(exist_ok=True)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "bag.py").write_text(textwrap.dedent(CODE))
    return build_index(str(tmp_path))


def test_derives_fields_ops_and_claim_slot(tmp_path):
    sk = generate(_index(tmp_path), "pkg.bag.Bag", pattern="consistency-coherence")
    assert sk.elements["fields"] == ["items", "count"]
    assert "add" in sk.elements["operations"] and "take" in sk.elements["operations"]
    assert "items: set Elem" in sk.text and "count: Int" in sk.text
    assert "_lock" not in sk.text.split("pred init")[0].split("sig State")[1]  # not a field
    assert any("_lock" in n for n in sk.skipped)
    assert "-- TODO claim:" in sk.text
    assert "assert NoDangling" in sk.text and "check NoDangling" in sk.text
    assert ", 4 Int" in sk.text  # Int scope present because an Int field exists


def test_refusals(tmp_path):
    idx = _index(tmp_path)
    with pytest.raises(Refusal):
        generate(idx, "pkg.bag.Bag", pattern="no-such-pattern")
    with pytest.raises(Refusal):
        generate(idx, "pkg.bag.Missing", pattern="consistency-coherence")
    with pytest.raises(Refusal):
        generate(idx, "pkg.bag.Empty", pattern="consistency-coherence")


def test_alloy_reserved_field_names_are_omitted_with_a_note(tmp_path):
    idx = _attrs_index(tmp_path, """\
        class Bag:
            def __init__(self):
                self.ok = []
                self.set = set()
        """)
    sk = generate(idx, "pkg.m.Bag", pattern="consistency-coherence")
    assert sk.elements["fields"] == ["ok"]
    assert "set: set Elem" not in sk.text
    assert any(re.match(r"set: .*omitted", n) for n in sk.skipped)


def test_generated_skeleton_flows_through_review_accept_and_gate(tmp_path):
    """The whole flow: generate -> complete the assert -> jit review ->
    accept -> a re-derived model that admits the bad state blocks."""
    from deixon_engine.guard import jit
    from test_golden_jit import _commit  # noqa: E402
    repo = tmp_path
    sk = generate(_index(repo), "pkg.bag.Bag", pattern="consistency-coherence")
    model = sk.text.replace(
        "-- TODO claim: <one English sentence stating what must hold, in the reader's terms>",
        "-- The item count always equals the number of items in the bag.")
    model = model.replace(
        "  all s: State | s = s  -- TODO: the structural claim over the fields above",
        "  all s: State | s.count = #s.items")
    d = repo / "pkg" / ".deixon"
    d.mkdir()
    (d / "BagStruct.als").write_text(model)
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True,
                   capture_output=True, text=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True,
                   capture_output=True, text=True)
    _commit(repo, "code")
    store = repo / "golden.json"
    sheet, records = jit.review(str(repo), "HEAD", "pkg", store, [],
                                "accept", [("BagStruct.als", "NoDangling")], accept_decided_by={"action": "accept", "request_id": "t"})
    assert records[0]["verdict"] == "holds", sheet
    # re-derived model from changed code: the count starts wrong and is
    # never maintained, so the structural claim now has a counterexample
    (d / "BagStruct.als").write_text(model.replace("  s.count = 0", "  s.count = 7"))
    _commit(repo, "re-derived")
    code, report, stats = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store, gate=True)
    assert stats["blocking"] == 1 and code == 1, report


def _attrs_index(tmp_path: Path, src: str):
    (tmp_path / "pkg").mkdir(exist_ok=True)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "m.py").write_text(textwrap.dedent(src))
    return build_index(str(tmp_path))


def test_attrs_define_annotations_derive_fields(tmp_path):
    idx = _attrs_index(tmp_path, """\
        import attrs

        @attrs.define
        class Store:
            items: list = attrs.field(factory=list)
            by_id: dict = attrs.field(factory=dict)
            n: int = 0
            name: str = "s"

            def add(self, x):
                self.items.append(x)
        """)
    sk = generate(idx, "pkg.m.Store", pattern="consistency-coherence")
    assert sk.elements["fields"] == ["items", "by_id", "n"]
    assert "items: set Elem" in sk.text and "n: Int" in sk.text


def test_attr_s_dataclass_and_optional_union_spellings(tmp_path):
    idx = _attrs_index(tmp_path, """\
        import attr
        from dataclasses import dataclass, field
        from typing import Dict, List, Optional

        @attr.s
        class Old:
            xs: List[int] = attr.ib(factory=list)

        @dataclass
        class New:
            ys: set[int] = field(default_factory=set)
            maybe: Optional[List[int]] = None
            either: list[int] | None = None
            count: ClassVar[int] = 0
        """)
    assert generate(idx, "pkg.m.Old", pattern="consistency-coherence").elements["fields"] == ["xs"]
    assert generate(idx, "pkg.m.New", pattern="consistency-coherence").elements["fields"] == [
        "ys", "maybe", "either"]


def test_assigns_win_and_plain_annotated_classes_stay_refused(tmp_path):
    idx = _attrs_index(tmp_path, """\
        import attrs

        @attrs.define
        class Mixed:
            a: list = attrs.field(factory=list)

            def __init__(self):
                self.b = []

        class Plain:
            xs: list = []
        """)
    assert generate(idx, "pkg.m.Mixed", pattern="consistency-coherence").elements["fields"] == ["b"]
    with pytest.raises(Refusal):
        generate(idx, "pkg.m.Plain", pattern="consistency-coherence")
