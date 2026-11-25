"""A finding whose reproduction trace is GIL-unreachable but whose failure has another schedule is
"uncertain (GIL)" with the replay's note, never "free-threaded only"."""

from deixon_engine.survey.report import bug_entry


def test_an_uncertain_gil_finding_carries_the_replay_note():
    note = "this counterexample's interleaving needs a switch GIL CPython cannot make; uncertain (GIL) for the finding"
    e = bug_entry({"status": "bug", "gil_reachable": None, "gil_note": note})
    assert e["label"].startswith("uncertain (GIL): ") and note in e["label"]
    assert "free-threaded only" not in e["label"]


def test_without_a_note_the_old_uncertain_label_stays_and_false_is_still_free_threaded_only():
    assert bug_entry({"status": "bug", "gil_reachable": None})["label"].startswith("GIL reachability uncertain")
    assert bug_entry({"status": "bug", "gil_reachable": False})["label"].startswith("free-threaded only")
