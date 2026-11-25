"""Falsification, bound probes and the process runner."""

import time

import pytest

from deixon_engine.alloy.text import load_model
from deixon_engine.checker.process import run
from deixon_engine.falsify import alloy_falsified_reqs, falsify_alloy, falsify_tla, probe_bounds
from deixon_engine.tla.cfg import load_cfg
from deixon_engine.tla.text import load_module


def test_every_clean_control_obligation_can_fail(fix):
    mod, cfg = load_module(fix / "clean" / "Reservation.tla"), load_cfg(fix / "clean" / "Reservation.cfg")
    results = {r.obligation: r for r in falsify_tla(mod, cfg, timeout=120)}
    assert set(results) == {"TypeOK", "Conserved", "EventuallyClosed"}
    assert all(r.refuted and r.by for r in results.values())


def test_alloy_assert_is_refuted_by_dropping_its_enforcing_fact(fix):
    [r] = falsify_alloy(load_model(fix / "clean" / "shipping.als"), timeout=120)
    assert r.refuted and r.by == "drop fact OnlyPaidShips"


def test_alloy_falsified_reqs_maps_refuted_asserts(fix):
    assert alloy_falsified_reqs(fix / "clean" / "shipping.als", timeout=120) == {"R2"}


def test_bound_probes_catch_a_bug_hidden_just_above_the_bound(fix):
    mod, cfg = load_module(fix / "seeded" / "HiddenAbove.tla"), load_cfg(fix / "seeded" / "HiddenAbove.cfg")
    [p] = probe_bounds(mod, cfg, timeout=120)
    assert p.constant == "Max" and p.reached is True
    assert p.verdict_changes_when_raised is True


def test_bound_probe_reports_a_bound_that_is_never_reached(tmp_path, fix):
    text = (fix / "seeded" / "HiddenAbove.tla").read_text().replace("Step == x < Max", "Step == x < Max - 1") \
        .replace("Close == x = Max", "Close == x = Max - 1")
    (tmp_path / "HiddenAbove.tla").write_text(text)
    (tmp_path / "HiddenAbove.cfg").write_text((fix / "seeded" / "HiddenAbove.cfg").read_text())
    [p] = probe_bounds(load_module(tmp_path / "HiddenAbove.tla"), load_cfg(tmp_path / "HiddenAbove.cfg"), timeout=120)
    assert p.reached is False and "NEVER reached" in p.detail


def test_timeout_kills_the_process_group():
    start = time.monotonic()
    r = run(["/bin/sh", "-c", "sleep 30 & sleep 30"], timeout=1)
    assert r.timed_out and r.exit_code is None
    assert time.monotonic() - start < 10


def test_timeout_outside_the_cap_is_refused():
    with pytest.raises(ValueError):
        run(["true"], timeout=0)
    with pytest.raises(ValueError):
        run(["true"], timeout=10_000)
