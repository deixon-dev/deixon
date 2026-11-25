"""F2 usage outputs converge -- native and Python-through-raw agree.

``public_families`` / ``user_reach`` / ``usage_questions`` read ``facts._engine`` and
return nothing without one, so the through-raw path (and the dxfacts contract) loses
every usage object -- the backstop's F2 gap.
The goldens freeze today's native outputs (hand-reviewed: the ``__init__`` skip rule, the greedy
cover, the residual question, the ``loop_thread`` positive on the scope tree); the through-raw
twins prove ``derive()`` carries the same tables (they xfailed until it did).
"""

import json
from pathlib import Path

from test_scope_contexts import _root  # noqa: E402 -- cross-test import, repo precedent

from deixon_engine.deploy import usage  # noqa: E402
from deixon_engine.facts.pyemit import emit  # noqa: E402
from deixon_engine.facts.raw import inputs_from_raw  # noqa: E402
from deixon_engine.index.concurrency import concurrency_facts  # noqa: E402
from deixon_engine.index.python import build_index  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
GOLD = ROOT / "tests/fixtures/v2usage"


def _native(root) -> object:
    return concurrency_facts(build_index(str(root)))


def _through_raw(root) -> object:
    return inputs_from_raw(emit(str(root)), str(root)).facts


def _snapshot(facts) -> dict:
    fams = usage.public_families(facts)
    return {
        "families": {o: {**f, "classes": sorted(f["classes"]), "modules": sorted(f["modules"])}
                     for o, f in sorted(fams.items())},
        "reach": {o: usage.user_reach(facts, f, o) for o, f in sorted(fams.items())},
        "questions": usage.usage_questions(facts),
    }


def _want(name: str) -> dict:
    return json.loads((GOLD / f"{name}.json").read_text())


def _got(facts) -> dict:
    return json.loads(json.dumps(_snapshot(facts), sort_keys=True, default=str))


def test_native_usage_tables_scope_tree(tmp_path):
    assert _got(_native(_root(tmp_path / "scope", None))) == _want("scope")


def test_native_usage_tables_shop():
    assert _got(_native(ROOT / "tests/fixtures/shop/shop")) == _want("shop")


def test_through_raw_usage_tables_scope_tree(tmp_path):
    assert _got(_through_raw(_root(tmp_path / "scope", None))) == _want("scope")


def test_through_raw_usage_tables_shop():
    assert _got(_through_raw(ROOT / "tests/fixtures/shop/shop")) == _want("shop")
