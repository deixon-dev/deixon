"""Contract proposals: stated claims become falsifiable candidates, and only survivors are offered.

The fixture is a small constructed package with a lock-guarded counter whose
docstring claims thread safety. Its TLA+ slice carries three candidate
obligations: one that holds and a mutant refutes (offerable), one the checker
violates outright (falsified -- dropped, never offered), one that holds but no
mutant refutes (unrefuted -- not offered). ``MUTATIONS`` is the rule-12 replay:
patching the falsifier call to always-survive, or the offer filter to offer
everything, must fail the named test.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from deixon_engine.errors import Refusal
from deixon_engine.guard import jit
from deixon_engine.judge import JudgeRefused
from deixon_engine.survey.contract_proposals import (
    discover_contract_claims,
    evaluate_candidate,
    propose_contracts,
)
from deixon_engine.survey.judge_contracts import (
    contract_proposal_brief,
    validate_contract_proposal_output,
)

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()

CODE = '''
    import threading


    class Counter:
        """Thread-safe counter."""

        def __init__(self):
            self.val = 0
            self.lock = threading.Lock()

        def incr(self):
            """Thread-safe increment."""
            with self.lock:
                self.val += 1
    '''

SPEC = '''
    ------------------------------ MODULE Pair ------------------------------
    EXTENDS Naturals

    VARIABLES x, y

    TypeOK == /\\ x \\in 0..3
              /\\ y \\in 0..3

    Init == /\\ x = 0
            /\\ y = 0

    Inc == /\\ x' = IF x < 2 THEN x + 1 ELSE x
           /\\ y' = IF y < 2 THEN y + 1 ELSE y

    Next == Inc

    Spec == Init /\\ [][Next]_x

    \\* The x and y increments stay together.
    Same == x = y

    \\* At most one increment happens.
    AtMostOne == x <= 1

    \\* x equals itself.
    Trivial == x = x

    NoClaim == x >= 0
    =========================================================================
    '''

CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT Same\nINVARIANT AtMostOne\nINVARIANT Trivial\nINVARIANT NoClaim\n"


def _repo(tmp_path: Path) -> Path:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "c.py").write_text(textwrap.dedent(CODE))
    sd = tmp_path / "pkg" / ".deixon"
    sd.mkdir()
    (sd / "Pair.tla").write_text(textwrap.dedent(SPEC))
    (sd / "Pair.cfg").write_text(CFG)
    (sd / "PairGolden.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT Same\n")

    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True, text=True)

    git("init", "-q")
    git("add", "-A")
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "one")
    return tmp_path


def _candidates() -> list[dict]:
    return [
        {"spec": "Pair.tla", "cfg": "Pair.cfg", "name": "Same",
         "claim": "The x and y increments stay together.", "contract": "Thread-safe.", "function": "pkg.c.Counter.incr"},
        {"spec": "Pair.tla", "cfg": "Pair.cfg", "name": "AtMostOne",
         "claim": "At most one increment happens.", "contract": "Thread-safe.", "function": "pkg.c.Counter.incr"},
        {"spec": "Pair.tla", "cfg": "Pair.cfg", "name": "Trivial",
         "claim": "x equals itself.", "contract": "Thread-safe.", "function": "pkg.c.Counter.incr"},
        {"spec": "Pair.tla", "cfg": "Pair.cfg", "name": "NoClaim",
         "claim": "", "contract": "Thread-safe.", "function": "pkg.c.Counter.incr"},
    ]


def test_discover_reads_the_docstring_claim(tmp_path):
    repo = _repo(tmp_path)
    claims = discover_contract_claims(repo, "pkg")
    assert any(c["kind"] == "docstring-claim" and "Thread-safe" in c["quote"] for c in claims), claims


def test_only_the_holding_falsifiable_candidate_is_offerable(tmp_path):
    repo = _repo(tmp_path)
    out = propose_contracts(repo, "pkg", _candidates())
    by_name = {c["name"]: c for c in out["candidates"]}
    assert by_name["Same"]["status"] == "offerable", by_name["Same"]
    assert by_name["Same"]["falsified_by"], by_name["Same"]
    assert by_name["AtMostOne"]["status"] == "falsified", by_name["AtMostOne"]
    assert by_name["Trivial"]["status"] == "unrefuted", by_name["Trivial"]
    assert by_name["NoClaim"]["status"] == "missing-claim", by_name["NoClaim"]
    assert out["golden_review_properties"] == ["Pair.tla:Pair.cfg"]
    assert {c["name"] for c in out["offerable"]} == {"Same"}
    # a falsified candidate is dropped here, never filed and never offered
    assert "dropped" in by_name["AtMostOne"]["reason"]


def test_propose_writes_no_store_and_no_state(tmp_path):
    repo = _repo(tmp_path)
    store = tmp_path / "golden.json"
    out = propose_contracts(repo, "pkg", _candidates()[:1])
    assert out["offerable"]
    assert not store.exists(), "propose_contracts must not mint a golden store"
    assert not (repo / "pkg" / ".deixon" / "state").exists()
    assert not list((repo / "pkg" / ".deixon").glob("*.jsonl")), "no state/JSONL record is written"


def test_offerable_needs_the_person_before_it_joins_the_store(tmp_path):
    """The proposal path feeds the existing intake unchanged: approve without a
    golden_review accept still refuses, and a review accept with the person's
    record is what records the baseline."""
    repo = _repo(tmp_path)
    out = propose_contracts(repo, "pkg", _candidates()[:1])
    assert out["golden_review_properties"] == ["Pair.tla:Pair.cfg"]
    store = tmp_path / "golden.json"
    golden = [("Pair.tla", "PairGolden.cfg")]
    with pytest.raises(ValueError, match="not accepted in the store"):
        jit.approve(str(repo), "HEAD", "pkg", store, golden)
    assert not store.exists()
    sheet, records = jit.review(str(repo), "HEAD", "pkg", store, golden, "accept",
                                accept_decided_by={"action": "accept", "request_id": "fixture"})
    assert records[0]["verdict"] == "holds"
    data = jit.approve(str(repo), "HEAD", "pkg", store, golden)
    assert [p["spec"] for p in data["properties"]] == ["Pair.tla"]


def test_missing_candidate_and_no_claims_refuses(tmp_path):
    repo = _repo(tmp_path)
    with pytest.raises(Refusal):
        evaluate_candidate(repo, "pkg", {"spec": "Pair.tla", "cfg": "Pair.cfg", "name": "Nope"})
    with pytest.raises(Refusal):
        evaluate_candidate(repo, "pkg", {"spec": "Gone.tla", "cfg": "Gone.cfg", "name": "Same"})


def test_discover_refuses_a_package_that_is_not_a_directory(tmp_path):
    with pytest.raises(Refusal):
        discover_contract_claims(tmp_path, "pkg")


def test_contract_proposal_validation_refuses_a_hedged_worth_proposing(tmp_path):
    brief = contract_proposal_brief(
        {"function": "pkg.c.Counter.incr", "kind": "docstring-claim", "quote": "Thread-safe."}, {})
    with pytest.raises(JudgeRefused):
        validate_contract_proposal_output(
            {"nonce": brief["nonce"], "function": "pkg.c.Counter.incr",
             "worth_proposing": True, "reason": "probably fine on pkg/c.py:3"}, brief["nonce"],
            "pkg.c.Counter.incr")


def test_propose_with_nothing_to_propose_and_no_claims_refuses(tmp_path):
    empty = tmp_path / "empty"
    (empty / "pkg").mkdir(parents=True)
    with pytest.raises(Refusal):
        propose_contracts(empty, "pkg", [])


# -- rule-12 replay -----------------------------------------------------------------------------------------------

MUTATIONS = {
    "falsifier-always-survives": (
        "survey/contract_proposals.py",
        "    can_fail = bool(refutation and refutation.refuted)\n",
        "    can_fail = True  # mutation: the falsifier call is ignored, every holder survives\n",
        "test_only_the_holding_falsifiable_candidate_is_offerable",
    ),
    "offer-filter-offers-the-falsified": (
        "survey/contract_proposals.py",
        '    offerable = [r for r in evaluated if r["status"] == "offerable"]\n',
        '    offerable = list(evaluated)  # mutation: falsified and unrefuted candidates reach the person\n',
        "test_only_the_holding_falsifiable_candidate_is_offerable",
    ),
}


def test_mutations_are_one_row_with_a_unique_anchor_and_a_named_test():
    assert set(MUTATIONS) == {"falsifier-always-survives", "offer-filter-offers-the-falsified"}
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        source = (ROOT / "src" / "deixon_engine" / rel).read_text(encoding="utf-8")
        assert source.count(old) == 1, f"{name}: anchor matches {source.count(old)} times in {rel}"
        assert new != old
        assert callable(globals().get(test_name)), (name, test_name)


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
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = f"{mutant}:{ROOT / 'shims' / 'python'}"
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(HERE), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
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


def test_mutations_replay(tmp_path):
    """Each row fails its named test; an unpatched copy passes it."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _mutant(tmp_path / "control", {})
    healthy = _pytest("test_only_the_holding_falsifiable_candidate_is_offerable", control)
    print(f"\n[mutation] control: {_summary(healthy.stdout)}")
    assert healthy.returncode == 0, (
        f"the harness fails the control without any mutation: {_summary(healthy.stdout)}\n"
        f"{healthy.stdout[-3000:]}\n{healthy.stderr[-2000:]}")
    assert survived == [], survived
