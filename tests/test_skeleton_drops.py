"""generate_skeleton silently dropped writers and modules.

A slice writer outside the slice's function list got no placeholder and no
note; the user added it by hand after writer coverage failed. A ``main``
function was dropped as a main entry point, which took its module out of the
skeleton's scope and mooted the slice's needs_composition; the user passed
``touched=[...]`` at module_check by hand. Both now read in the skeleton notes (and the tool
result): an "unlisted writer" line per dropped writer, and a composition hint
on a dropped example that is the slice's only function in its module.
"""

from __future__ import annotations

from pathlib import Path

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.skeleton.tla import generate, merge


def _write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return root


CLOCK = '''class ClockSync:
    def __init__(self):
        self.queries_pending = 0

    def _get_clock_event(self, eventtime):
        self.queries_pending += 1

    def _handle_clock(self):
        self.queries_pending = 0

    def is_active(self):
        return self.queries_pending <= 4
'''

BOX = '''class Box:
    def __init__(self):
        self.items = []

    def put(self, x):
        self.items.append(x)

    def take(self):
        return self.items.pop()
'''

RUNNER = '''from spkg.box import Box


def main():
    b = Box()
    b.put(1)
'''


def _gen(root: Path, bundle: str, functions: list[str], state: list[str] | None = None,
         module: str = "Sl"):
    index = build_index(root)
    return generate(index, (bundle,), functions=functions, module=module, state=state,
                    facts=concurrency_facts(index))


def test_a_writer_outside_the_slice_functions_is_named(tmp_path):
    root = _write(tmp_path / "c", {"cpkg/__init__.py": "", "cpkg/clock.py": CLOCK})
    sk = _gen(root, "cpkg", ["cpkg.clock.ClockSync._handle_clock", "cpkg.clock.ClockSync.is_active"],
              state=["cpkg.clock.ClockSync.queries_pending"], module="ClockQ")
    assert ("\\* unlisted writer: cpkg.clock.ClockSync.queries_pending is also written by "
            "ClockSync._get_clock_event, outside the slice's functions: add a placeholder if the "
            "property needs it") in sk.text
    assert sk.slice["unlisted_writers"] == {
        "cpkg.clock.ClockSync.queries_pending": ["cpkg.clock.ClockSync._get_clock_event"]}


def test_the_unlisted_writer_note_merges_whole(tmp_path):
    # the note is a generated header line: a merge keeps one copy, not one per regeneration
    root = _write(tmp_path / "c", {"cpkg/__init__.py": "", "cpkg/clock.py": CLOCK})
    index = build_index(root)
    sk = generate(index, ("cpkg",),
                  functions=["cpkg.clock.ClockSync._handle_clock", "cpkg.clock.ClockSync.is_active"],
                  module="ClockQ", state=["cpkg.clock.ClockSync.queries_pending"],
                  facts=concurrency_facts(index))
    assert merge(sk.text, sk.text, index).text == sk.text


def test_no_unlisted_writer_note_when_every_writer_is_listed(tmp_path):
    root = _write(tmp_path / "c", {"cpkg/__init__.py": "", "cpkg/clock.py": CLOCK})
    sk = _gen(root, "cpkg", ["cpkg.clock.ClockSync._handle_clock", "cpkg.clock.ClockSync.is_active",
                             "cpkg.clock.ClockSync._get_clock_event"],
              state=["cpkg.clock.ClockSync.queries_pending"], module="ClockQ")
    assert "unlisted writer" not in sk.text
    assert sk.slice["unlisted_writers"] == {}


def test_a_reader_outside_the_slice_functions_is_named(tmp_path):
    root = _write(tmp_path / "r", {"cpkg/__init__.py": "", "cpkg/clock.py": CLOCK})
    sk = _gen(root, "cpkg", ["cpkg.clock.ClockSync._handle_clock", "cpkg.clock.ClockSync.is_active"],
              state=["cpkg.clock.ClockSync.queries_pending"], module="ClockQ")
    assert ("\\* unlisted reader: cpkg.clock.ClockSync.queries_pending is also read by "
            "ClockSync._get_clock_event, outside the slice's functions: add a placeholder if the "
            "property needs it") in sk.text
    assert sk.slice["unlisted_readers"] == {
        "cpkg.clock.ClockSync.queries_pending": ["cpkg.clock.ClockSync._get_clock_event"]}


def test_the_unlisted_reader_note_merges_whole(tmp_path):
    # the note is a generated header line: a merge keeps one copy, not one per regeneration
    root = _write(tmp_path / "r", {"cpkg/__init__.py": "", "cpkg/clock.py": CLOCK})
    index = build_index(root)
    sk = generate(index, ("cpkg",),
                  functions=["cpkg.clock.ClockSync._handle_clock", "cpkg.clock.ClockSync.is_active"],
                  module="ClockQ", state=["cpkg.clock.ClockSync.queries_pending"],
                  facts=concurrency_facts(index))
    assert merge(sk.text, sk.text, index).text == sk.text


def test_no_unlisted_reader_note_when_every_reader_is_listed(tmp_path):
    root = _write(tmp_path / "r", {"cpkg/__init__.py": "", "cpkg/clock.py": CLOCK})
    sk = _gen(root, "cpkg", ["cpkg.clock.ClockSync._handle_clock", "cpkg.clock.ClockSync.is_active",
                             "cpkg.clock.ClockSync._get_clock_event"],
              state=["cpkg.clock.ClockSync.queries_pending"], module="ClockQ")
    assert "unlisted reader" not in sk.text
    assert sk.slice["unlisted_readers"] == {}


def test_a_dropped_main_alone_in_its_module_keeps_the_composition_hint(tmp_path):
    root = _write(tmp_path / "e", {"spkg/__init__.py": "", "spkg/box.py": BOX, "spkg/runner.py": RUNNER})
    sk = _gen(root, "spkg", ["spkg.box.Box.put", "spkg.box.Box.take", "spkg.runner.main"],
              module="BoxRun")
    assert ("\\* not modelled: spkg.runner.main (an example, demo, test or main entry point, not the "
            "library's code: no placeholder; it is the slice's only function in spkg/runner.py: "
            "the slice still spans module spkg.runner (pass touched=[\"spkg.runner\"] at module_check if the "
            "property needs it))") in sk.text


def test_a_dropped_main_sharing_a_kept_module_gets_no_hint(tmp_path):
    root = _write(tmp_path / "e", {"spkg/__init__.py": "",
                                   "spkg/box.py": BOX + "\n\ndef main():\n    Box()\n"})
    sk = _gen(root, "spkg", ["spkg.box.Box.put", "spkg.box.Box.take", "spkg.box.main"],
              module="BoxMain")
    assert ("\\* not modelled: spkg.box.main (an example, demo, test or main entry point, not the "
            "library's code: no placeholder)") in sk.text
    assert "only function in module" not in sk.text
