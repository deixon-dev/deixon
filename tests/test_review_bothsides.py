"""Both-sides differential checks for drifted slices (real TLC on both sides).

The tripwire flags a previously unmodeled slice; the agent completes the spec for head code
and authors the same slice for base code (copy + adapt the drifted parts). ``diff_check_slice``
checks each side against its own tree and compares: breaks/restores/same/pre-existing, or
unknown when a side cannot be checked. Each side is checked against its own tree only; a base
verdict is meaningless unless its spec was authored for base code, so property text is never
transplanted or mapped across sides.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from deixon_engine.errors import Refusal
from deixon_engine.review.bothsides import diff_check_slice

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()

BASE_LEDGER = '''\
package t2;

class Ledger {
    private final Object lock = new Object();
    int balance = 100;

    boolean withdraw(int amount) {
        synchronized (lock) {
            if (balance < amount) {
                return false;
            }
            balance = balance - amount;
            return true;
        }
    }
}
'''

HEAD_LEDGER = '''\
package t2;

class Ledger {
    private final Object lock = new Object();
    int balance = 100;

    boolean withdraw(int amount) {
        int seen;
        synchronized (lock) {
            seen = balance;
        }
        if (seen < amount) {
            return false;
        }
        synchronized (lock) {
            balance = seen - amount;
        }
        return true;
    }
}
'''

POM = ('<project><modelVersion>4.0.0</modelVersion><groupId>scenario</groupId>'
       '<artifactId>t2</artifactId><version>0</version></project>\n')

CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoLostWithdrawal\n"

RACY_SPEC = """---- MODULE LedgerWithdraw ----
\\* @origin agent
\\* The narrowed lock splits the check from the act: two threads can both pass the check.
EXTENDS Integers

VARIABLES
    \\* @origin agent
    \\* @code t2.Ledger.balance
    balance,
    \\* @origin agent
    \\* @ghost
    \\* what each thread read
    seen,
    \\* @origin agent
    \\* @ghost
    \\* the withdrawals that returned true
    paid,
    pc

\\* @origin agent
Threads == {1, 2}

vars == <<balance, seen, paid, pc>>

\\* @origin agent
TypeOK == balance \\in -20..100 /\\ seen \\in [Threads -> 0..100] /\\ paid \\in 0..2
          /\\ pc \\in [Threads -> {"read", "write", "done"}]

\\* @origin agent
Init == balance = 100 /\\ seen = [t \\in Threads |-> 0] /\\ paid = 0 /\\ pc = [t \\in Threads |-> "read"]

\\* @origin agent
\\* @code t2.Ledger.withdraw
Read(t) == pc[t] = "read" /\\ seen' = [seen EXCEPT ![t] = balance]
           /\\ pc' = [pc EXCEPT ![t] = IF balance < 60 THEN "done" ELSE "write"] /\\ UNCHANGED <<balance, paid>>

\\* @origin agent
\\* @code t2.Ledger.withdraw
Write(t) == pc[t] = "write" /\\ balance' = seen[t] - 60 /\\ paid' = paid + 1 /\\ pc' = [pc EXCEPT ![t] = "done"]
            /\\ UNCHANGED seen

\\* @origin agent
Done == (\\A t \\in Threads : pc[t] = "done") /\\ UNCHANGED vars

\\* @origin agent
Next == (\\E t \\in Threads : Read(t) \\/ Write(t)) \\/ Done

\\* @origin agent
Spec == Init /\\ [][Next]_vars

\\* @origin agent
\\* Every successful withdrawal is taken from the balance.
NoLostWithdrawal == balance = 100 - 60 * paid
====
"""

ATOMIC_SPEC = """---- MODULE LedgerWithdrawBase ----
\\* @origin agent
\\* Base code holds one lock around the whole withdrawal: the check and the act are atomic.
EXTENDS Integers

VARIABLES
    \\* @origin agent
    \\* @code t2.Ledger.balance
    balance,
    \\* @origin agent
    \\* @ghost
    \\* the withdrawals that returned true
    paid,
    pc

\\* @origin agent
Threads == {1, 2}

vars == <<balance, paid, pc>>

\\* @origin agent
TypeOK == balance \\in -20..100 /\\ paid \\in 0..2
          /\\ pc \\in [Threads -> {"run", "done"}]

\\* @origin agent
Init == balance = 100 /\\ paid = 0 /\\ pc = [t \\in Threads |-> "run"]

\\* @origin agent
\\* @code t2.Ledger.withdraw
Withdraw(t) == pc[t] = "run"
               /\\ (IF balance >= 60 THEN balance' = balance - 60 /\\ paid' = paid + 1
                   ELSE UNCHANGED <<balance, paid>>)
               /\\ pc' = [pc EXCEPT ![t] = "done"]

\\* @origin agent
Done == (\\A t \\in Threads : pc[t] = "done") /\\ UNCHANGED vars

\\* @origin agent
Next == (\\E t \\in Threads : Withdraw(t)) \\/ Done

\\* @origin agent
Spec == Init /\\ [][Next]_vars

\\* @origin agent
\\* Every successful withdrawal is taken from the balance.
NoLostWithdrawal == balance = 100 - 60 * paid
====
"""


@pytest.fixture()
def pair(tmp_path):
    """A git repo at the narrowed-lock change: committed atomic base, racy working tree."""
    repo = tmp_path / "repo"
    src = repo / "src" / "main" / "java" / "t2"
    src.mkdir(parents=True)
    (src / "Ledger.java").write_text(BASE_LEDGER)
    (repo / "pom.xml").write_text(POM)
    subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "-qm", "base"], check=True)
    (src / "Ledger.java").write_text(HEAD_LEDGER)
    dx = repo / ".deixon"
    dx.mkdir()
    head, base = dx / "LedgerWithdraw.tla", dx / "LedgerWithdrawBase.tla"
    head.write_text(RACY_SPEC)
    (dx / "LedgerWithdraw.cfg").write_text(CFG)
    base.write_text(ATOMIC_SPEC)
    (dx / "LedgerWithdrawBase.cfg").write_text(CFG)
    return repo, head, base


def _check(repo, spec, base_spec):
    return diff_check_slice(repo, "HEAD", spec, base_spec,
                            service="t2-lock-narrowed", profile="library")


def test_narrowed_lock_breaks(pair):
    repo, head, base = pair
    out = _check(repo, head, base)
    assert out["head"]["outcome"] == "violated"
    assert out["head"]["violated"] == "NoLostWithdrawal"
    assert out["base"]["outcome"] == "clean"
    assert out["direction"] == "breaks"

    # The two specs do not share an identity mapping (the head adds `seen`), so the
    # version-to-version comparison is omitted and named, never passed or failed.
    assert out["equivalence"]["status"] == "omitted"
    assert "identity mapping" in out["equivalence"]["reason"]


def test_atomic_head_against_racy_base_restores(pair):
    repo, head, base = pair
    out = _check(repo, base, head)
    assert out["head"]["outcome"] == "clean"
    assert out["base"]["outcome"] == "violated"
    assert out["direction"] == "restores"


def test_unchanged_spec_is_same(pair):
    repo, head, base = pair
    out = _check(repo, base, base)
    assert out["direction"] == "same"


def test_identical_pair_is_behaviour_preserving_within_bounds(pair):
    repo, head, base = pair
    out = _check(repo, base, base)
    assert out["direction"] == "same"
    assert out["equivalence"]["status"] == "equivalent"
    assert "behaviour-preserving within bounds" in out["equivalence"]["line"]


def test_racy_both_sides_is_pre_existing(pair):
    repo, head, base = pair
    out = _check(repo, head, head)
    assert out["direction"] == "pre-existing"


def test_typeok_only_cfg_refuses_naming_the_side(pair):
    repo, head, base = pair
    thin = "SPECIFICATION Spec\nINVARIANT TypeOK\n"
    (repo / ".deixon" / "LedgerWithdraw.cfg").write_text(thin)
    with pytest.raises(Refusal, match="head cfg"):
        diff_check_slice(repo, "HEAD", head, base, service="t2-lock-narrowed", profile="library")
    (repo / ".deixon" / "LedgerWithdraw.cfg").write_text(CFG)
    (repo / ".deixon" / "LedgerWithdrawBase.cfg").write_text(thin)
    with pytest.raises(Refusal, match="base cfg"):
        diff_check_slice(repo, "HEAD", head, base, service="t2-lock-narrowed", profile="library")


def test_missing_spec_refuses(pair):
    repo, head, base = pair
    with pytest.raises(Refusal, match="must exist"):
        diff_check_slice(repo, "HEAD", head, repo / ".deixon" / "Missing.tla",
                         service="t2-lock-narrowed", profile="library")


def test_spec_outside_the_repo_refuses(pair, tmp_path):
    repo, head, base = pair
    elsewhere = tmp_path / "Elsewhere.tla"
    elsewhere.write_text(ATOMIC_SPEC)
    (tmp_path / "Elsewhere.cfg").write_text(CFG)
    with pytest.raises(Refusal, match="outside the repo"):
        diff_check_slice(repo, "HEAD", head, elsewhere,
                         service="t2-lock-narrowed", profile="library")


def test_spec_of_no_known_bundle_refuses(pair, tmp_path):
    from deixon_engine.index.tree import tree_index
    from deixon_engine.review.bothsides import _bundle_for
    repo, head, base = pair
    with pytest.raises(Refusal, match="not a module spec"):
        _bundle_for(tree_index(repo), tmp_path / "stray.tla")


def test_unresolvable_base_ref_refuses(pair, tmp_path):
    from deixon_engine.review.bothsides import _export
    repo, head, base = pair
    with pytest.raises(Refusal, match="git archive"):
        _export(repo, "no-such-ref", tmp_path / "dst")


def test_uncheckable_base_yields_unknown_not_a_verdict(pair):
    repo, head, base = pair
    broken = repo / ".deixon" / "Broken.tla"
    broken.write_text("---- MODULE Broken ----\nthis is not tla\n====\n")
    (repo / ".deixon" / "Broken.cfg").write_text(CFG)
    out = _check(repo, head, broken)
    assert "refused" in out["base"]
    assert out["head"]["outcome"] == "violated"
    assert out["direction"] == "unknown"


def test_tool_is_registered():
    from deixon_engine.mcp.server import build_server
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    assert "diff_check_slice" in tools


def test_sides_need_no_shared_names(pair):
    """Verdicts are compared, not names: a renamed base property still differentiates."""
    repo, head, base = pair
    renamed = base.read_text().replace("NoLostWithdrawal", "NoLost")
    base.write_text(renamed)
    (repo / ".deixon" / "LedgerWithdrawBase.cfg").write_text(
        CFG.replace("NoLostWithdrawal", "NoLost"))
    out = _check(repo, head, base)
    assert out["base"]["outcome"] == "clean"
    assert out["direction"] == "breaks"


def test_new_specs_pass_the_edit_gate(pair):
    """Graduation adds specs the base lacks; the edit gate only polices edits to existing ones."""
    from deixon_engine.index.tree import tree_index
    from deixon_engine.review.diff import gate_spec_edits
    repo, head, base = pair
    index = tree_index(repo)
    assert gate_spec_edits(None, RACY_SPEC, set(), index, index.bundles[0]) == []


# ------------------------------------------------------------------- rule 12: mutation rows and replay

MUTATIONS = {
    "head-verdict-used-for-both-sides": (
        "review/bothsides.py",
        '    out = {"head": head_outcome, "base": base_outcome,\n           "direction": _direction(head_outcome, base_outcome)}\n',
        '    base_outcome = head_outcome  # mutation: the head verdict is used for both sides\n    out = {"head": head_outcome, "base": base_outcome,\n           "direction": _direction(head_outcome, base_outcome)}\n',
        "test_narrowed_lock_breaks",
    ),
    "equivalence-line-dropped": (
        "review/bothsides.py",
        '    if eq is not None:\n        out["equivalence"] = {kk: vv for kk, vv in eq.items() if kk not in ("run", "entry")}\n',
        '    if False:  # mutation: the equivalence line is dropped\n        out["equivalence"] = {kk: vv for kk, vv in eq.items() if kk not in ("run", "entry")}\n',
        "test_identical_pair_is_behaviour_preserving_within_bounds",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"head-verdict-used-for-both-sides", "equivalence-line-dropped"}
    assert len(MUTATIONS) == 2
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (ROOT / "src" / "deixon_engine" / rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file(s), which are real patched copies."""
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
    """A whole engine under ``dest``, symlinked to the worktree's with only ``patches`` differing."""
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    """One test of ``path``, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)

    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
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


def test_mutations_replay(tmp_path):
    """Every row makes its named test fail; an unpatched copy passes the control first."""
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
