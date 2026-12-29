#!/usr/bin/env python3
"""R-05 build 1a, mutations and controls (§11.3-A, §11.4-A, §11.6-A).

§6.1 rows: M1 forces the suspect default True on the unreadable shapes (each
must flip to refuse); M2 re-runs each shape readable (each must equal the
twin's refusal); M3 removes the spin (the twin must pass too, proving the
refusal was on the spin). §11.4 re-traces the three A controls twice,
byte-identical.

Usage: ``python3 probes/r05/probe_a_mut.py`` from the checkout. Prints JSON
rows; exit status is 0 iff every row's ``verdict_ok`` holds.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from a_shapes import (direct, fresh_root, lay_out, make_table,  # noqa: E402
                      plain_source, short_source, twin_source, verdict)
from deixon_engine.security import facts as facts_mod  # noqa: E402

_REAL_SHADOWED = facts_mod._shadowed_receiver
_REAL_LINES = facts_mod._lines

M_SHAPES = (
    ("missing", None, {}),
    ("empty-file-attr", twin_source(), {"publish_file": ""}),
    ("empty-on-disk", "", {}),
    ("shortened", short_source(), {}),
)


def forced_true(root, publisher_fn, receiver, registration,
                registration_text=""):
    """The suspect default forced True; every other path delegates."""
    lines = _REAL_LINES(root, publisher_fn.get("file") or "")
    if not lines or not 0 < registration <= len(lines):
        return True
    return _REAL_SHADOWED(root, publisher_fn, receiver, registration,
                          registration_text)


def blob(got) -> str:
    return json.dumps([got.passed, got.evidence, got.missing])


def main() -> int:
    bad = 0

    def emit(row: dict):
        print(json.dumps(row))
        sys.stdout.flush()

    # The twin's refusal, taken on this run: M2 must equal it exactly.
    root = fresh_root("am-twin")
    lay_out(root, twin_source())
    twin = verdict(root, make_table())
    twin_blob = blob(twin)
    ok = twin.passed is False
    emit({"gate": "11.6-A", "row": "M2-baseline/twin", "blob": twin_blob,
          "verdict_ok": ok})
    bad += 0 if ok else 1

    # M1: the default forced True on the unreadable shapes.
    facts_mod._shadowed_receiver = forced_true
    try:
        for name, source, kw in M_SHAPES:
            root = fresh_root("am-m1-" + name)
            lay_out(root, source)
            fns = make_table(**kw)
            got = verdict(root, fns)
            shadowed, own, after = direct(root, fns)
            ok = (got.passed is False and blob(got) == twin_blob
                  and shadowed is True and own == -1)
            emit({"gate": "11.6-A", "row": "M1-forced-true/" + name,
                  "passed": got.passed, "evidence": got.evidence,
                  "shadowed": shadowed, "own_read": own,
                  "after_accesses": after, "matches_twin": blob(got) == twin_blob,
                  "expect": False, "verdict_ok": ok})
            bad += 0 if ok else 1
        # M1 control: the wrapper must not move the readable twin.
        root = fresh_root("am-m1-twin")
        lay_out(root, twin_source())
        got = verdict(root, make_table())
        ok = blob(got) == twin_blob
        emit({"gate": "11.6-A", "row": "M1-control/twin-unchanged",
              "matches_twin": blob(got) == twin_blob, "verdict_ok": ok})
        bad += 0 if ok else 1
    finally:
        facts_mod._shadowed_receiver = _REAL_SHADOWED

    # M2: each shape re-run readable.
    for name, _source, _kw in M_SHAPES:
        root = fresh_root("am-m2-" + name)
        lay_out(root, twin_source())
        got = verdict(root, make_table())
        ok = blob(got) == twin_blob
        emit({"gate": "11.6-A", "row": "M2-restored/" + name,
              "passed": got.passed, "matches_twin": blob(got) == twin_blob,
              "verdict_ok": ok})
        bad += 0 if ok else 1

    # M3: the spin row removed — the twin passes too.
    root = fresh_root("am-m3-twin")
    lay_out(root, twin_source())
    got = verdict(root, make_table(reads=0))
    shadowed, own, after = direct(root, make_table(reads=0))
    ok = (got.passed is True and shadowed is True and own == -1
          and after == [])
    emit({"gate": "11.6-A", "row": "M3-spin-removed/twin-passes",
          "passed": got.passed, "evidence": got.evidence,
          "shadowed": shadowed, "own_read": own, "after_accesses": after,
          "expect": True, "verdict_ok": ok})
    bad += 0 if ok else 1

    # §11.4-A: the three controls, twice each, byte-identical.
    controls = (
        ("twin", twin_source(), make_table(), False),
        ("control-this", twin_source(),
         make_table(reg_text="this.future.addListener(f -> { assign(); })"), True),
        ("control-two-reads", plain_source(), make_table(reads=2), False),
    )
    for name, source, fns, expect in controls:
        blobs = []
        for rep in (1, 2):
            root = fresh_root("am-det-%s-%d" % (name, rep))
            lay_out(root, source)
            blobs.append(blob(verdict(root, fns)))
        got_passed = json.loads(blobs[0])[0]
        ok = blobs[0] == blobs[1] and got_passed is expect
        emit({"gate": "11.4-A", "row": "determinism/" + name,
              "byte_identical": blobs[0] == blobs[1], "expect": expect,
              "blob": blobs[0], "verdict_ok": ok})
        bad += 0 if ok else 1
    return bad


if __name__ == "__main__":
    sys.exit(main())
