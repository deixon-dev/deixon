"""The leak check (tools/dev/leak_check.py) fires on each kind of private content, and this repository passes it.

Rule 2: the selftest plants a private path, a home path, a scratch path, a private email address and a deny-list
token, and shows each is caught; the repository scan shows the check passes on the real tree.

The push's scan reads the evals original of the allow list while branches edit this repository's copy, so a copy
that drifts is a commit that passes and a push that refuses (triage #1122). The copy check below pins the two
together: the entry lines must match exactly, comments aside.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CHECK = ROOT / "tools" / "dev" / "leak_check.py"
ORIGINAL = Path("tools") / "dev" / "pub1" / "leak-allow.txt"   # under the evals checkout
#: The sentence the evals original's header documents the copy with. The copy check asserts it first, so a header
#: that stops promising the copy fails loudly instead of comparing against an unknown contract.
COPY_SENTENCE = "Original of the tool copy tools/dev/leak-allow.txt"


def test_leak_check_fires_on_each_planted_kind():
    r = subprocess.run([sys.executable, str(CHECK), "selftest"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "DID NOT FIRE" not in r.stdout
    assert "allow ~snippet: accepts the moved line" in r.stdout


def test_repository_has_no_private_content():
    r = subprocess.run([sys.executable, str(CHECK), "--root", str(ROOT),
                        "--allow", str(ROOT / "tools" / "dev" / "leak-allow.txt")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout


def _evals_checkout() -> Path | None:
    """The sibling evals checkout the push's scan reads, or None when this clone stands alone (public CI)."""
    cands = []
    if os.environ.get("DEIXON_EVALS"):
        cands.append(Path(os.environ["DEIXON_EVALS"]))
    cands.append(Path.home() / "projects" / "deixon-evals")
    for c in cands:
        if (c / ORIGINAL).is_file():
            return c
    return None


def _entry_lines(text: str) -> list[str]:
    """The allow list's entry lines: everything but the comments and the blank lines, byte for byte."""
    return [ln for ln in text.splitlines() if ln and not ln.startswith("#")]


def test_tool_allow_copy_matches_evals_original():
    evals = _evals_checkout()
    if evals is None:
        pytest.skip("no evals checkout beside this clone; the copy check needs the original")
    orig_text = (evals / ORIGINAL).read_text()
    assert COPY_SENTENCE in orig_text, \
        "the evals original no longer documents the tool copy; the entries below compare against an unknown contract"
    mine = _entry_lines((ROOT / "tools" / "dev" / "leak-allow.txt").read_text())
    theirs = _entry_lines(orig_text)
    drifted = [f"  copy-only: {ln}" for ln in mine if ln not in theirs]
    drifted += [f"  original-only: {ln}" for ln in theirs if ln not in mine]
    assert mine == theirs, (
        "tools/dev/leak-allow.txt drifted from the evals original (entry lines must match exactly):\n"
        + "\n".join(drifted))
