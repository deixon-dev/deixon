"""A depth slice stays owed until a check of its spec gives a real verdict.

Any spec with a cfg used to clear the owed slice, even one the lint refused or one whose every property was
"NOT shown able to fail". Now:
1. a refused check or a vacuous clean check keeps the slice owed, with the reason;
2. a clean check with a property shown able to fail clears it, and so does a violation;
3. a clean verdict cached before falsification counts were kept is checked again.
"""

from __future__ import annotations

import json
import shutil
import textwrap
from pathlib import Path

import pytest

from deixon_engine.survey.policy import Policy
from deixon_engine.survey.report import first_look, real_verdict

FIX = Path(__file__).resolve().parent / "fixtures"
needs_java = pytest.mark.skipif(shutil.which("java") is None, reason="TLC needs Java")

REAL = """\
    ---- MODULE Payments ----
    EXTENDS Naturals
    VARIABLES paid, charged
    TypeOK == paid \\in 0..1 /\\ charged \\in 0..1
    Init == paid = 0 /\\ charged = 0
    Charge == charged = 0 /\\ charged' = 1 /\\ UNCHANGED paid
    Pay == charged = 1 /\\ paid = 0 /\\ paid' = 1 /\\ UNCHANGED charged
    Done == paid = 1 /\\ UNCHANGED <<paid, charged>>
    Next == Charge \\/ Pay \\/ Done
    Spec == Init /\\ [][Next]_<<paid, charged>>
    PaidOnlyIfCharged == paid = 1 => charged = 1
    ====
    """
VACUOUS = """\
    ---- MODULE Payments ----
    VARIABLES x
    TypeOK == x \\in {0, 1}
    Init == x = 0
    Done == x = 1 /\\ UNCHANGED x
    Step == x = 0 /\\ x' = 1
    Next == Step \\/ Done
    Spec == Init /\\ [][Next]_x
    Safe == x \\in {0, 1}
    ====
    """
REFUSED = """\
    ---- MODULE Payments ----
    VARIABLES x
    Init == x = 0
    Next == UNCHANGED x
    Spec == Init /\\ [][Next]_x
    Safe == TRUE
    ====
    """


@pytest.fixture
def shop(tmp_path) -> Path:
    dest = tmp_path / "shop"
    shutil.copytree(FIX / "shop", dest)
    return dest


def _payments(shop: Path, tla: str, cfg: str) -> None:
    d = shop / "shop" / "payments" / ".deixon"
    d.mkdir(parents=True, exist_ok=True)
    (d / "Payments.tla").write_text(textwrap.dedent(tla))
    (d / "Payments.cfg").write_text(cfg)


def _look(shop: Path) -> dict:
    return first_look(shop, "shop", policy=Policy(depth_slices=1, checker_seconds=600))


def _owed(r: dict) -> dict:
    return {o["module"]: o for o in r["depth"]["owed"]}


@needs_java
def test_a_refused_spec_keeps_the_slice_owed_with_the_reason(shop):
    _payments(shop, REFUSED, "SPECIFICATION Spec\nINVARIANT Safe\n")
    o = _owed(_look(shop))["shop.payments"]
    assert o["beyond_budget"] is False and "Payments.cfg: refused (spec rejected by 2 lint finding(s)" in o["reason"]


@needs_java
def test_a_vacuous_spec_keeps_the_slice_owed(shop):
    _payments(shop, VACUOUS, "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT Safe\n")
    o = _owed(_look(shop))["shop.payments"]
    assert "Payments.cfg: clean, but no property was shown able to fail" in o["reason"]


@needs_java
def test_a_clean_check_with_a_property_shown_able_to_fail_clears_it(shop):
    _payments(shop, REAL, "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT PaidOnlyIfCharged\n")
    r = _look(shop)
    assert "shop.payments" not in _owed(r)
    [c] = [c for c in r["depth"]["checked"] if c["cfg"].endswith("Payments.cfg")]
    assert c["shown_able_to_fail"] == ["PaidOnlyIfCharged"]


@needs_java
def test_a_violation_is_a_real_verdict(shop):
    r = _look(shop)                                        # Inventory's NoOversell is violated in the fixture
    assert "shop.inventory" not in _owed(r)


@needs_java
def test_a_clean_verdict_cached_without_its_falsification_count_is_checked_again(shop):
    _payments(shop, REAL, "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT PaidOnlyIfCharged\n")
    _look(shop)
    cache = shop / ".deixon" / "first_look_checks.json"
    data = json.loads(cache.read_text())
    for rec in data["checks"].values():
        rec["result"].pop("shown_able_to_fail", None)      # as recorded before the owed-slice rule
    cache.write_text(json.dumps(data))
    r = _look(shop)
    [c] = [c for c in r["depth"]["checked"] if c["cfg"].endswith("Payments.cfg")]
    assert not c.get("cached") and c["shown_able_to_fail"] == ["PaidOnlyIfCharged"]


def test_real_verdict():
    assert real_verdict({"cfg": "a/S.cfg", "outcome": "violated"}) == (True, "")
    assert real_verdict({"cfg": "a/S.cfg", "outcome": "deadlock"}) == (True, "")
    assert real_verdict({"cfg": "a/S.cfg", "outcome": "clean", "shown_able_to_fail": ["P"]}) == (True, "")
    assert real_verdict({"cfg": "a/S.cfg", "outcome": "clean", "shown_able_to_fail": []})[0] is False
    assert real_verdict({"cfg": "a/S.cfg", "outcome": "timeout"}) == (False, "S.cfg: timeout")
    assert real_verdict({"cfg": "a/S.cfg", "refused": "no\nmore"}) == (False, "S.cfg: refused (no)")
