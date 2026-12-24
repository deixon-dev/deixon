"""refine/compose.py: merge edited per-feature docs, cross-feature tags, regression pins."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from deixon_engine.errors import Refusal
from deixon_engine.refine.compose import check_pins, cross_tags, merge_edited, pin_feature
from deixon_engine.refine.requirements import read_requirements

BASE = "## Feature loans\n\nR1. Members borrow books.\n\n## Feature fines\n\nR2. Fines accrue daily.\n"

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
SRC = ROOT / "src" / "deixon_engine"


def test_merge_edited_rewrites_sentences_under_their_headings():
    out = merge_edited(BASE, {"loans": "R1. Members borrow books for two weeks.\n"})
    assert read_requirements(out).items["R1"].sentence == "Members borrow books for two weeks."
    assert read_requirements(out).items["R2"].sentence == "Fines accrue daily."
    assert read_requirements(out).items["R1"].feature == "loans"


def test_merge_edited_refuses_shared_and_unknown_ids():
    with pytest.raises(Refusal, match="two features"):
        merge_edited(BASE, {"loans": "R1. A.\n", "fines": "R1. B.\n"})
    with pytest.raises(Refusal, match="not in the composed document"):
        merge_edited(BASE, {"loans": "R9. Invented.\n"})


def test_cross_tags_finds_requirements_two_models_carry():
    a = "module a\n-- @req R1\nfact A { some univ }\n-- @req R2\nfact B { some univ }\n"
    b = "module b\n-- @req R2\nfact C { some univ }\n"
    assert cross_tags({"loans": a, "fines": b}) == {"R2": ["fines", "loans"]}
    assert cross_tags({"loans": a}) == {}


def test_cross_tags_refuses_unparseable_model():
    with pytest.raises(Refusal, match="no paragraphs"):
        cross_tags({"bad": "this is not alloy at all {{{{"})


@pytest.fixture
def pair(tmp_path, fix):
    shutil.copy(fix / "refine" / "library.md", tmp_path / "library.md")
    shutil.copy(fix / "refine" / "library.als", tmp_path / "library.als")
    return tmp_path


def test_pin_and_check_round_trip(pair):
    out = pin_feature(pair, "loans", pair / "library.als", pair / "library.md")
    assert out["feature"] == "loans"
    assert check_pins(pair) == {"ok": True, "checked": ["loans"], "broken": [], "moved": []}


def test_pin_refuses_a_pair_that_is_not_done(pair):
    (pair / "library.md").write_text((pair / "library.md").read_text() + "R9. Uncarried rule.\n")
    with pytest.raises(Refusal, match="not done"):
        pin_feature(pair, "loans", pair / "library.als", pair / "library.md")


def test_check_pins_reports_a_later_breakage(pair):
    pin_feature(pair, "loans", pair / "library.als", pair / "library.md")
    (pair / "library.als").write_text((pair / "library.als").read_text() + "fact Broken { no univ }\n")
    res = check_pins(pair)
    assert res["ok"] is False and [b["feature"] for b in res["broken"]] == ["loans"]


def test_check_pins_reports_moved_but_passing_bytes(pair):
    pin_feature(pair, "loans", pair / "library.als", pair / "library.md")
    (pair / "library.als").write_text((pair / "library.als").read_text() + "// a comment\n")
    res = check_pins(pair)
    assert res["ok"] is True and res["moved"] == ["loans"]


def test_pin_tools_round_trip_through_the_server(pair):
    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.mcp.server import build_server
    note_stateless(str(pair), "compose tests run outside a run")
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    out = tools["pin_feature"].fn(root=str(pair), feature="loans", model=str(pair / "library.als"),
                                  requirements=str(pair / "library.md"))
    assert out["feature"] == "loans"
    assert tools["check_pins"].fn(root=str(pair))["ok"] is True


# ------------------------------------------------------------------ a live consequence finding blocks the pin gate

#: A constructed fixture: one fact carrying ``@req R1`` and one assert the fact implies. Weakening the fact's
#: quantifier from ``all`` to ``some`` keeps the model consistent but gives the assert a counterexample — a live
#: ``consequence`` finding — while the byte hash still changes (``moved`` alone would miss it).
WEAKENABLE_MODEL = """module pinned

sig Node {}

one sig Graph {
  reachable: set Node
}

-- @req R1
fact AllNodesReachable {
  all n: Node | n in Graph.reachable
}

-- @req R1
assert EveryNodeReachable {
  no n: Node | n not in Graph.reachable
}

run Witness { some Node } for 4
check EveryNodeReachable for 4
"""

WEAKENABLE_REQUIREMENTS = "R1. Every node is reachable.\n"


def test_a_semantically_weakened_fact_is_broken_not_merely_moved(tmp_path):
    """check_pins marks a still-consistent-but-wrong weakening broken, and pin_feature refuses to re-pin it."""
    model = tmp_path / "model.als"
    reqs = tmp_path / "requirements.md"
    model.write_text(WEAKENABLE_MODEL)
    reqs.write_text(WEAKENABLE_REQUIREMENTS)
    pin_feature(tmp_path, "pinned", model, reqs)
    model.write_text(WEAKENABLE_MODEL.replace("all n: Node", "some n: Node"))
    res = check_pins(tmp_path)
    assert res["ok"] is False
    assert [b["feature"] for b in res["broken"]] == ["pinned"]
    assert any("consequence" in b["reason"] for b in res["broken"]), res
    with pytest.raises(Refusal, match="not done"):
        pin_feature(tmp_path, "pinned", model, reqs)


# ------------------------------------------------------------------ rule 12: mutation rows and replay

#: The one row re-opens the bug: dropping ``consequence`` from ``done()``'s blocking kinds lets a semantically
#: weakened model pass the pin gate again, so the focused test above must go red.
MUTATIONS = {
    "consequence-findings-do-not-block-done": (
        "refine/analysis.py",
        '    reasons = [f.key_text() for f in report.findings\n'
        '               if f.kind in ("lint", "contradiction", "consequence", "uncovered", "vacuous",\n'
        '                             "choices-unconfirmed")]\n',
        '    reasons = [f.key_text() for f in report.findings\n'
        '               if f.kind in ("lint", "contradiction", "uncovered", "vacuous",\n'
        '                             "choices-unconfirmed")]\n',
        "test_a_semantically_weakened_fact_is_broken_not_merely_moved",
    ),
}


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times: {old!r}"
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
    _link(SRC, dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_are_one_row_with_a_unique_anchor():
    assert set(MUTATIONS) == {"consequence-findings-do-not-block-done"}
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (SRC / rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def test_mutations_replay(tmp_path):
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest(" or ".join(row[3] for row in MUTATIONS.values()), _mutant(tmp_path / "control", {}))
    print(f"\n[mutation] control -> {' or '.join(row[3] for row in MUTATIONS.values())}: "
          f"{_summary(control.stdout)}")
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived
