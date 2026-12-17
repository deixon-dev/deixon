"""Audited assumptions: an ``@assume`` tag's callee checked in-tree, and the review flag.

The fixture is self-authored: a package ``ledger`` with a ``post`` method, a module spec
modelling it (``@code ledger.Ledger.post``), an assumed interface beside the spec stating
an order is posted at most once, and a spec action carrying the ``@assume`` tag anchored
to ``post``'s line. The callee model is the Billing-like pair from
``tests/fixtures/composition`` narrowed to one counter: the published side allows a second
posting, the assumed side forbids it, so the wrapper check must report ``violated``; with
the loose interface substituted as the assumption's own module the same check holds.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from deixon_engine.compose.assumptions import assumed_callees, check_in_tree_assumptions
from deixon_engine.index.python import build_index
from deixon_engine.review.diff import review

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()

CODE = '''
"""Ledger: an order is posted once."""


class Ledger:
    def post(self, order):
        self.posted = getattr(self, "posted", 0) + 1
        return self.posted
'''

# the callee's model: an order may be posted twice (the loose side)
MODEL = """
------------------------------ MODULE LedgerMod ------------------------------
EXTENDS Naturals
CONSTANTS Orders
VARIABLES posted
LVars == <<posted>>
LInit == posted = [o \\in Orders |-> 0]
\\* @code ledger.core.Ledger.post
LPost(o) == /\\ posted[o] < 2
             /\\ posted' = [posted EXCEPT ![o] = @ + 1]
LSpec == LInit /\\ [][\\E o \\in Orders : LPost(o)]_LVars
=============================================================================
"""

# the assumed interface: an order is posted at most once (the strict side)
ASSUMED = """
------------------------------ MODULE Ledger_Iface ------------------------------
EXTENDS Naturals
CONSTANTS Orders
VARIABLES posted
LIVars == <<posted>>
LIInit == posted = [o \\in Orders |-> 0]
LIPost(o) == /\\ posted[o] = 0
             /\\ posted' = [posted EXCEPT ![o] = 1]
LISpec == LIInit /\\ [][\\E o \\in Orders : LIPost(o)]_LIVars
=============================================================================
"""

# a callee model that does imply the assumption (the fixing edit)
MODEL_FIXED = MODEL.replace("@ + 1]", "IF @ < 1 THEN 1 ELSE @]")

SPEC = """
------------------------------ MODULE Caller ------------------------------
EXTENDS Naturals
CONSTANTS Orders
VARIABLES posted
CVars == <<posted>>
CInit == posted = [o \\in Orders |-> 0]
\\* @code ledger.core.Ledger.post
\\* @assume ledger.core.Ledger.post: Ledger_Iface @ ledger/core.py: def post within Ledger.post
\\* The caller assumes post never posts an order twice.
DoPost(o) == /\\ posted' = [posted EXCEPT ![o] = @ + 1]
CSpec == CInit /\\ [][\\E o \\in Orders : DoPost(o)]_CVars
=============================================================================
"""

CFG = "SPECIFICATION CSpec\nCONSTANT Orders = {\"o1\"}\nINVARIANT TypeOK\n"
TYPEOK = "TypeOK == TRUE\n"


def _tree(base: Path) -> Path:
    pkg = base / "ledger"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "core.py").write_text(textwrap.dedent(CODE))
    d = pkg / ".deixon"
    d.mkdir()
    (d / "LedgerMod.tla").write_text(textwrap.dedent(MODEL))
    (d / "Ledger_Iface.tla").write_text(textwrap.dedent(ASSUMED))
    (d / "Caller.tla").write_text(textwrap.dedent(SPEC))
    (d / "Caller.cfg").write_text(CFG)
    return base


@pytest.fixture()
def tree(tmp_path):
    return _tree(tmp_path / "proj")


def test_a_violating_in_tree_callee_is_flagged(tree):
    ix = build_index(tree)
    rows = check_in_tree_assumptions(tree / "ledger/.deixon/Caller.tla", root=tree, index=ix,
                                     constants={"Orders": '{"o1"}'})
    [row] = rows
    assert row["definition"] == "DoPost" and row["callee"] == "ledger.core.Ledger.post"
    assert row["status"] == "violated", row


def test_a_honouring_in_tree_callee_holds(tree):
    # the fixing edit to the callee's model: post never posts twice, so the assumption holds
    (tree / "ledger/.deixon/LedgerMod.tla").write_text(textwrap.dedent(MODEL_FIXED))
    ix = build_index(tree)
    rows = check_in_tree_assumptions(tree / "ledger/.deixon/Caller.tla", root=tree, index=ix,
                                     constants={"Orders": '{"o1"}'})
    [row] = rows
    assert row["status"] == "holds", row


def test_an_unmodelled_callee_is_unchecked_never_checked(tree):
    # point the tag at a callee no in-tree spec models: person-declared, reported unchecked
    spec = tree / "ledger/.deixon/Caller.tla"
    spec.write_text(spec.read_text().replace(
        "@assume ledger.core.Ledger.post: Ledger_Iface @ ledger/core.py: def post within Ledger.post",
        "@assume ledger.core.Ledger.other: Ledger_Iface @ ledger/core.py: def post within Ledger.post"))
    ix = build_index(tree)
    rows = check_in_tree_assumptions(spec, root=tree, index=ix, constants={"Orders": '{"o1"}'})
    [row] = rows
    assert row["status"] == "unchecked" and "person-declared" in row["detail"], row


def test_assumed_callees_lists_the_tag(tree):
    rows = assumed_callees(tree, build_index(tree))
    assert rows == [{"spec": "ledger/.deixon/Caller.tla", "definition": "DoPost",
                     "callee": "ledger.core.Ledger.post", "interface": "Ledger_Iface",
                     "anchor_file": "ledger/core.py"}], rows


def test_a_touched_assumed_callee_flags_the_review_and_does_not_refuse_it(tree, tmp_path):
    # head touches the anchored callee only (a comment in its body changes its digest)
    head = tmp_path / "head"
    shutil.copytree(tree, head)
    core = head / "ledger/core.py"
    core.write_text(core.read_text().replace("self.posted = getattr(self, \"posted\", 0) + 1",
                                             "self.posted = getattr(self, \"posted\", 0) + 2"))
    r = review(tree, head, service="ledger", profile="dev")
    assert r["assumed_callee_touched"], r.keys()
    assert all("ledger.core.Ledger.post" in line for line in r["assumed_callee_touched"]), r["assumed_callee_touched"]
    assert all("re-check the @assume" in line for line in r["assumed_callee_touched"])


def test_an_untouched_assumed_callee_does_not_flag(tree, tmp_path):
    head = tmp_path / "head"
    shutil.copytree(tree, head)
    other = head / "ledger/other.txt"
    other.write_text("unrelated\n")
    r = review(tree, head, service="ledger", profile="dev")
    assert r["assumed_callee_touched"] == [], r["assumed_callee_touched"]


# ---------------------------------------------------------------- rule-12 mutation rows

MUTATIONS = {
    "assumption-flag-dropped": (
        "src/deixon_engine/compose/assumptions.py",
        '            row.update(status="violated",\n',
        '            row.update(status="holds",\n',
        "test_a_violating_in_tree_callee_is_flagged",
    ),
    "review-flag-dropped": (
        "src/deixon_engine/review/diff.py",
        '                assumed_callee_touched.append(\n                    f"{callee} changed, but {row[\'spec\']} ({row[\'definition\']}) assumes its "\n                    f"behaviour ({row[\'interface\']}); re-check the @assume")\n',
        '                pass  # mutation: the flag emission is dropped\n',
        "test_a_touched_assumed_callee_flags_the_review_and_does_not_refuse_it",
    ),
}


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"{rel}: anchor matches {text.count(old)} times"
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir()
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    # _link walks below src/deixon_engine with keys relative to it; MUTATIONS rows key by the
    # repository-relative path, so strip the prefix here or no patch would ever land.
    rel = {k[len("src/deixon_engine/"):]: v for k, v in patches.items()}
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", rel)
    return dest


def _pytest(test_name: str, mutant: Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    # the mutant first; pyproject's pythonpath=["src"] is disabled (-o pythonpath=) so the
    # worktree engine cannot shadow the patched copy this subprocess runs
    env["PYTHONPATH"] = f"{mutant}:{ROOT / 'shims' / 'python'}"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(HERE), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=1800)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """Every row breaks its gate and fails its named test; an unpatched copy passes the control."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest("test_an_unmodelled_callee_is_unchecked_never_checked",
                      _mutant(tmp_path / "control", {}))
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout + control.stderr)}")
    assert survived == [], survived
