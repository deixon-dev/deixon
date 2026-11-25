"""Falsification is part of every clean verdict; traces and instances render for people."""

from conftest import write_tla
from deixon_engine.checker.tlc import run_tlc
from deixon_engine.gates import check_alloy, check_tla
from deixon_engine.render import render_instance, render_trace
from deixon_engine.tla.text import load_module

NONE = dict(profile="none", neighbours={})


def test_clean_verdict_records_the_mutant_that_broke_each_obligation(fix):
    v, _ = check_tla(fix / "clean" / "Reservation.tla", fix / "clean" / "Reservation.cfg", **NONE, timeout=120)
    assert set(v.falsified) == {"TypeOK", "Conserved", "EventuallyClosed"}
    assert v.unrefuted == ()


def test_an_obligation_no_mutant_can_break_is_reported(tmp_path, fix):
    m = (fix / "clean" / "Reservation.tla").read_text().replace(
        "====", "\\* @req R1\nTautology == stock + reserved = reserved + stock\n====")
    c = (fix / "clean" / "Reservation.cfg").read_text() + "INVARIANT Tautology\n"
    mp, cp = write_tla(tmp_path, "Reservation", m, c)
    v, _ = check_tla(mp, cp, **NONE, timeout=120)
    assert v.outcome == "clean" and v.unrefuted == ("Tautology",)
    assert "NOT shown able to fail: Tautology" in v.strength()


def test_alloy_clean_verdict_records_its_falsification(fix):
    v, _ = check_alloy(fix / "clean" / "shipping.als", **NONE, mode="code", timeout=120)
    assert v.falsified == {"UnpaidNeverShips": "drop fact OnlyPaidShips"} and v.unrefuted == ()


def test_trace_renders_each_step_with_its_code_symbol_and_changes(fix):
    run = run_tlc(fix / "seeded" / "BrokenBound.tla", fix / "seeded" / "BrokenBound.cfg", timeout=120)
    lines = render_trace(run, load_module(fix / "seeded" / "BrokenBound.tla"))
    assert lines[0] == "1. start: done = FALSE, x = 0"  # TLC prints variables alphabetically
    assert lines[1] == "2. Step: x: 0 -> 1"
    assert lines[-1] == "5. Step: x: 3 -> 4"


def test_trace_rendering_names_code_symbols(tmp_path, fix):
    m = (fix / "clean" / "Reservation.tla").read_text().replace("Conserved == stock + reserved = MaxStock",
                                                                "Conserved == stock + reserved = MaxStock /\\ reserved < 2")
    mp, cp = write_tla(tmp_path, "Reservation", m, (fix / "clean" / "Reservation.cfg").read_text())
    run = run_tlc(mp, cp, timeout=120)
    lines = render_trace(run, load_module(mp))
    assert any("Reserve [code: InventoryService.reserve]" in l for l in lines)


def test_instance_renders_sigs_and_fields():
    inst = {"sigs": {"this/Order": [["Order$0"]], "this/Shipment": [["Shipment$0"], ["Shipment$1"]]},
            "fields": {"this/Shipment.order": [["Shipment$0", "Order$0"], ["Shipment$1", "Order$0"]]}}
    assert render_instance(inst) == ["Order: Order$0", "Shipment: Shipment$0, Shipment$1",
                                     "Shipment.order: Shipment$0 -> Order$0; Shipment$1 -> Order$0"]
