"""The leak check (tools/dev/leak_check.py) fires on each kind of private content, and this repository passes it.

Rule 2: the selftest plants a private path, a home path, a scratch path, a private email address and a deny-list
token, and shows each is caught; the repository scan shows the check passes on the real tree.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECK = ROOT / "tools" / "dev" / "leak_check.py"


def test_leak_check_fires_on_each_planted_kind():
    r = subprocess.run([sys.executable, str(CHECK), "selftest"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "DID NOT FIRE" not in r.stdout
    assert "allow ~snippet: accepts the moved line" in r.stdout


def test_repository_has_no_private_content():
    r = subprocess.run([sys.executable, str(CHECK), "--root", str(ROOT),
                        "--allow", str(ROOT / "tools" / "dev" / "leak-allow.txt")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout
