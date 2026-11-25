"""Review flags Alloy -- @code cites that no longer resolve."""

import shutil
import textwrap
from pathlib import Path

import pytest

from deixon_engine.index.python import build_index
from deixon_engine.review.diff import stale_cites

MODEL = """\
module BagStruct
open util/ordering[State]
sig Elem {}
sig State { items: set Elem }
pred init[s: State] { no s.items }
-- @code pkg.m.Bag.add pkg.m.Bag.gone
pred Op_add[s, s2: State] {
  some e: Elem - s.items | s2.items = s.items + e
}
-- @code pkg.m.Bag.add
fact Trace {
  init[first]
  all s: State - last | Op_add[s, s.next]
}
run Witness { some s: State | some s.items } for 3 State, 3 Elem
assert NonEmpty { some s: State | some s.items }
check NonEmpty for 3 State, 3 Elem
"""


def _tree(root: Path, methods: str):
    (root / "pkg").mkdir(parents=True, exist_ok=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "m.py").write_text("class Bag:\n    def __init__(self):\n        self.items = []\n\n" + methods)
    d = root / "pkg" / ".deixon"
    d.mkdir(exist_ok=True)
    als = d / "Bag.als"
    als.write_text(textwrap.dedent(MODEL))
    return als


def test_renamed_method_is_stale_and_resolving_is_not(tmp_path):
    als = _tree(tmp_path, "    def add(self, x):\n        self.items.append(x)\n")
    assert stale_cites(als, build_index(str(tmp_path))) == ["pkg.m.Bag.gone"]
    als = _tree(tmp_path / "b", "    def add(self, x):\n        self.items.append(x)\n"
                "    def gone(self):\n        pass\n")
    assert stale_cites(als, build_index(str(tmp_path / "b"))) == []


def test_no_index_means_no_flags(tmp_path):
    als = _tree(tmp_path, "    def add(self, x):\n        self.items.append(x)\n")
    assert stale_cites(als, None) == []


needs_java = pytest.mark.skipif(shutil.which("java") is None, reason="review needs Java")


@needs_java
def test_review_records_stale_cites(tmp_path):
    import textwrap as tw

    from deixon_engine.review.diff import review
    base, head = tmp_path / "b", tmp_path / "h"
    for root, methods in ((base, "    def add(self, x):\n        self.items.append(x)\n"
                                  "    def gone(self):\n        pass\n"),
                          (head, "    def add(self, x):\n        self.items.append(x)\n")):
        _tree(root, methods)
    res = review(base, head, service="shop")
    mods = [m for m in res["modules"] if any("Bag.als" in k for k in m["checks"])]
    assert mods and mods[0]["checks"]["pkg/.deixon/Bag.als"]["stale_cites"] == ["pkg.m.Bag.gone"]
