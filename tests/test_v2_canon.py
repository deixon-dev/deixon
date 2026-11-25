"""``canonical()`` converges -- the must-alias map rides in ``derive()``.

The skeleton resolves slice state through ``facts.canonical`` (``skeleton/tla.py``, the coverage check),
which answers the identity without an engine: on the through-raw path aliases stay unmerged. The map
(``e.canon``, raw name -> canonical state key) is plain data the emitter transcribes; the alias package
below (shared with the must-alias tests) keeps it non-empty, so the equality is no vacuity.
"""

import textwrap

from test_concurrency_facts_aliases import LOCKED, MAYBE, SHARED  # noqa: E402 -- repo precedent

from deixon_engine.facts.pyemit import emit  # noqa: E402
from deixon_engine.facts.raw import inputs_from_raw  # noqa: E402
from deixon_engine.index.concurrency import concurrency_facts  # noqa: E402
from deixon_engine.index.python import build_index  # noqa: E402


def _tree(base):
    base.mkdir(parents=True, exist_ok=True)
    pkg = base / "al"
    pkg.mkdir(exist_ok=True)
    (pkg / "__init__.py").write_text("")
    for name, src in (("shared", SHARED), ("maybe", MAYBE), ("locked", LOCKED)):
        (pkg / f"{name}.py").write_text(textwrap.dedent(src))
    return base


def test_canonical_and_aliases_agree_native_vs_through_raw(tmp_path):
    root = _tree(tmp_path / "alias")
    native = concurrency_facts(build_index(str(root)))
    assert native._engine.e.canon, "the alias package must keep a non-empty canon map"
    placed = inputs_from_raw(emit(str(root)), str(root)).facts
    assert getattr(placed, "_engine", None) is None
    probes = sorted(set(native._engine.e.canon) | set(native._engine.e.canon.values()) |
                    {c.state for c in native.candidates})
    assert any(native.canonical(s) != s for s in probes), "no probe exercises a real alias"
    for s in probes:
        assert placed.canonical(s) == native.canonical(s), s
        assert placed.aliases(s) == native.aliases(s), s
