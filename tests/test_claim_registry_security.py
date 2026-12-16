"""The C-SEC-1 row in docs/claims.md stays pinned to the profile that mints its wording.

Advisory from the C-SEC-1 review: no product test pinned the row, so its wording, its
six limits, its grade or its evidence citation could be altered — or the row deleted —
without any test failing. The expected wording is rendered from
``PROFILE_PEER_KEX_RACE`` through ``ClaimWithLimits`` rather than copied here, so a
profile-wording change fails this test until docs/claims.md is updated with it.

What makes each assertion red:
- deleting the row or renaming its id fails the row lookup;
- changing any word in the sentence or in one of the six limits fails the wording
  comparison;
- changing the grade fails the grade comparison;
- dropping ``tests/test_security_admission.py`` from the evidence cell fails the
  citation check.
"""
from __future__ import annotations

from pathlib import Path

from deixon_engine.security.gates import ClaimWithLimits
from deixon_engine.security.profile import PROFILE_PEER_KEX_RACE

ROOT = Path(__file__).resolve().parents[1]
CLAIMS = ROOT / "docs" / "claims.md"
COLUMNS = ("id", "wording", "kind", "grade", "scope", "area", "public evidence", "certified")

TREE = "apache/mina-sshd"
SHA = "4f92e0d3bcba1614b227cf93bed3178213641b56"
SINK = "sshd-core/src/main/java/org/apache/sshd/common/session/helpers/AbstractSession.java:771"


def _rows() -> dict[str, dict[str, str]]:
    """Parse the registry table into ``id -> {column: cell}``."""
    rows: dict[str, dict[str, str]] = {}
    for line in CLAIMS.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != len(COLUMNS):
            continue
        if cells[0] in ("id", "") or set(cells[0]) <= set("-: "):
            continue
        rows[cells[0]] = dict(zip(COLUMNS, cells))
    return rows


def _row() -> dict[str, str]:
    rows = _rows()
    assert "C-SEC-1" in rows, "docs/claims.md has no C-SEC-1 row"
    return rows["C-SEC-1"]


def _expected_wording() -> str:
    profile = PROFILE_PEER_KEX_RACE
    claim = ClaimWithLimits(
        profile.sentence(tree=TREE, sha=SHA, sink=SINK),
        tuple(profile.limits),
    )
    return str(claim)


def test_c_sec_1_row_exists():
    assert "C-SEC-1" in _rows(), "docs/claims.md has no C-SEC-1 row"


def test_c_sec_1_wording_is_the_profile_claim_with_six_limits():
    row = _row()
    assert len(PROFILE_PEER_KEX_RACE.limits) == 6, PROFILE_PEER_KEX_RACE.limits
    assert row["wording"] == _expected_wording(), (
        "docs/claims.md C-SEC-1 wording does not match the rendered ClaimWithLimits "
        "from PROFILE_PEER_KEX_RACE"
    )


def test_c_sec_1_grade_and_evidence():
    row = _row()
    assert row["grade"] == "Demonstrated (thin)", row["grade"]
    assert "tests/test_security_admission.py" in row["public evidence"], row["public evidence"]
