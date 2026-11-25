"""Sibling promotion: a race-worded fix commit upweights
race-track candidates in related code (same module, or same package for packaged
modules) that do NOT involve the fixed function. Recall-direction only: absence
of sibling fixes never downweights (B just stays at its claims value).

History is required: without .git there is no heat and the ranking does not
move; these tests carry the mechanism.

Measured on trees with history, the +0.2 pushed known races down and
gained nothing, so SIBLING_EACH is 0. Heat is still computed and recorded as a
hint that adds nothing to B.
"""

import shutil
import subprocess
from pathlib import Path

from deixon_engine.index.python import build_index
from deixon_engine.survey.slices import (History, function_history, propose_slices,
                                            sibling_heat)

FIX = Path(__file__).resolve().parent / "fixtures" / "slices"


def test_race_message_matches_race_words_only():
    from deixon_engine.survey.slices import RACE_MESSAGE
    for msg in ("Fix race in bump", "deadlock on shutdown", "take the lock",
                "hang in reader", "thread the needle", "concurrent map write"):
        assert RACE_MESSAGE.search(msg), msg
    for msg in ("initial import", "fix typo in docs", "fix the leak in drain",
                "change wording", "prefix handling", "trace the call"):
        assert not RACE_MESSAGE.search(msg), msg


def test_sibling_heat_unit_cases():
    h = History("history from 4 commits",
                commits={"pkg.a.A.m1": 2}, fixes={"pkg.a.A.m1": 1},
                race_fixes={"pkg.a": 1, "pkg": 1}, race_fixes_fn={"pkg.a.A.m1": 1},
                scopes={"pkg.a.A.m1": ["pkg.a", "pkg"], "pkg.b.B.m2": ["pkg.b", "pkg"],
                        "top.t1": ["top"]})
    assert sibling_heat(h, ["pkg.b.B.m2"])[0] == 1    # same package, unfixed
    assert sibling_heat(h, ["pkg.a.A.m1"])[0] == 0    # the fixed function: H owns it
    assert sibling_heat(h, ["pkg.a.A.m1", "pkg.b.B.m2"])[0] == 0  # touches a fixed function
    assert sibling_heat(h, ["top.t1"])[0] == 0         # unrelated scope
    assert sibling_heat(h, ["pkg.b.B.unknown"])[0] == 0  # unknown function: no scope
    assert sibling_heat(History("no history: x"), ["pkg.b.B.m2"])[0] == 0
    plain = History("history from 1 commit", fixes={"pkg.a.A.m1": 1},
                    scopes={"pkg.b.B.m2": ["pkg.b", "pkg"]})
    assert sibling_heat(plain, ["pkg.b.B.m2"])[0] == 0  # fix-like but not race-worded


def _git(root, *args):
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false", *args], check=True, capture_output=True)


def _packaged_repo(tmp_path):
    root = tmp_path / "pkgrepo"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "a.py").write_text("class A:\n    def m1(self):\n        return 1\n")
    (root / "pkg" / "b.py").write_text("class B:\n    def m2(self):\n        return 2\n")
    (root / "top.py").write_text("def t1():\n    return 3\n")
    _git(root, "init", "-q")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "initial import")
    (root / "pkg" / "a.py").write_text("class A:\n    def m1(self):\n        return 1  # locked\n")
    _git(root, "commit", "-q", "-am", "Fix race in A.m1")
    (root / "top.py").write_text("def t1():\n    return 3  # typo fix\n")
    _git(root, "commit", "-q", "-am", "fix typo in t1")
    return root


def test_function_history_records_race_fix_scopes(tmp_path):
    h = function_history(build_index(_packaged_repo(tmp_path)))
    assert h.available and h.scanned == 3
    assert h.race_fixes_fn.get("pkg.a.A.m1") == 1
    assert h.race_fixes.get("pkg") == 1       # module granularity: pkg/a.py lives in module "pkg"
    assert "top" not in h.race_fixes          # "fix typo" is fix-like but not race-worded
    assert h.fixes.get("top.t1") == 1         # ...and still counts for H
    assert h.scopes["pkg.b.B.m2"] == ["pkg"]
    assert h.scopes["top.t1"] == ["top"]      # top-level modules have no package scope
    assert sibling_heat(h, ["pkg.b.B.m2"])[0] == 1
    assert sibling_heat(h, ["top.t1"])[0] == 0


def _single_repo(tmp_path):
    dst = tmp_path / "single"
    shutil.copytree(FIX / "single", dst)
    _git(dst, "init", "-q")
    _git(dst, "add", ".")
    _git(dst, "commit", "-q", "-m", "initial import")
    box = dst / "svc" / "box.py"
    box.write_text(box.read_text().replace(
        "        v = self.count\n        time.sleep(0)\n        self.count = v + 1\n\n    def drain",
        "        v = self.count\n        time.sleep(0)  # yield\n        self.count = v + 1\n\n    def drain"))
    _git(dst, "commit", "-q", "-am", "Fix race in bump")
    return dst


def test_propose_records_sibling_heat_on_unfixed_race_proposals_as_a_hint(tmp_path):
    root = _single_repo(tmp_path)
    res = propose_slices(build_index(root), root=root, patterns=None)
    sib = lambda p: [s for s in p.signals if s.kind == "sibling"]  # noqa: E731
    count = next(p for p in res if "svc.box.Box.count" in p.state)
    assert "svc.box.Box.bump" in count.functions
    assert sib(count) == []                       # involves the fixed function
    assert "H=1.200" in count.score_breakdown     # ...but keeps its own H
    tally = next(p for p in res if "svc.box.Tally.flag" in p.state)
    assert sib(tally) and sib(tally)[0].effect == "hint"             # SIBLING_EACH 0
    assert "B=0.00" in tally.score_breakdown
    drain = next(p for p in res if p.functions == ["svc.box.Box._work", "svc.box.Box.drain"])
    assert sib(drain) and "sibling scope svc" in sib(drain)[0].detail
