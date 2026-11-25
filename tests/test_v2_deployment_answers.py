"""Answers-driven deployment is identical native vs Python-through-raw.

``deployment_record`` / ``_scope_dead`` read ``facts._engine`` directly, but they run only inside the
native ``run()`` (the engine is attached two lines above the ``apply_deployment`` call) or over native
facts (the F1 tool builds its own); the through-raw path places the emitter's ``deployment`` verbatim.
So there is no engine-less consumer to converge here -- but the differential never exercised answers
files at all (every corpus tree has empty deployment on both sides). These tests close that gap: scope
answers (unused/used, with ``scope.dead`` positives), usage+loop answers (``loop_threads``), and the
deployment readers (``dead_reason``) agree on both paths.
"""

import json
from answers_helper import person_froze  # the person's file, frozen when placed
from pathlib import Path

from test_scope_contexts import (  # noqa: E402 -- cross-test import, repo precedent
    ALL_SPAWNERS_UNUSED,
    THREADED_USED,
    _root,
    _yaml,
)

from deixon_engine.deploy import usage  # noqa: E402
from deixon_engine.deploy.effects import dead_reason  # noqa: E402
from deixon_engine.facts.pyemit import emit  # noqa: E402
from deixon_engine.facts.raw import inputs_from_raw  # noqa: E402
from deixon_engine.index.concurrency import concurrency_facts  # noqa: E402
from deixon_engine.index.python import build_index  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

LOOP_OWN = _yaml("usage:\n  sx.client.Client: {use: threads, loop: own_thread}\n")
SHOP_UNUSED = _yaml("scope:\n  unused: [orders.service.Order]\n")
SHOP_MIXED = _yaml("scope:\n  used: [inventory.service.InventoryService]\n  unused: [orders.service.Order]\n")


def _native(root):
    return concurrency_facts(build_index(str(root)))


def _through_raw(root):
    return inputs_from_raw(emit(str(root)), str(root)).facts


def _j(x) -> str:
    return json.dumps(x, sort_keys=True, default=str)


def _fams(facts) -> dict:
    return {o: {**f, "classes": sorted(f["classes"]), "modules": sorted(f["modules"])}
            for o, f in sorted(usage.public_families(facts).items())}


def _check(root) -> None:
    n, r = _native(root), _through_raw(root)
    assert _j(r.deployment) == _j(n.deployment), f"deployment differs on {root}"
    assert _j(_fams(r)) == _j(_fams(n)), f"families differ on {root}"
    assert _j(usage.usage_questions(r)) == _j(usage.usage_questions(n)), f"questions differ on {root}"


def _deadcheck(root, function: str) -> None:
    n, r = _native(root), _through_raw(root)
    assert bool(dead_reason(r.deployment, function, None, None)) == \
        bool(dead_reason(n.deployment, function, None, None))
    assert dead_reason(n.deployment, function, None, None), f"no dead record for {function}"


def test_plain_scope_tree(tmp_path):
    _check(_root(tmp_path / "plain", None))


def test_scope_unused_all(tmp_path):
    root = _root(tmp_path / "unused", ALL_SPAWNERS_UNUSED)
    _check(root)
    _deadcheck(root, "sx.servers._SpawnerBase.handle")


def test_scope_threaded_used(tmp_path):
    _check(_root(tmp_path / "threaded", THREADED_USED))


def test_usage_loop_own_thread(tmp_path):
    _check(_root(tmp_path / "loop", LOOP_OWN))


def test_plain_shop():
    _check(ROOT / "tests/fixtures/shop/shop")


def test_shop_unused(tmp_path):
    import shutil

    dst = tmp_path / "shop-u"
    shutil.copytree(ROOT / "tests/fixtures/shop/shop", dst)
    (dst / ".deixon").mkdir(exist_ok=True)
    (dst / ".deixon" / "answers.yaml").write_text(SHOP_UNUSED)
    person_froze(dst)
    _check(dst)


def test_shop_mixed(tmp_path):
    import shutil

    dst = tmp_path / "shop-m"
    shutil.copytree(ROOT / "tests/fixtures/shop/shop", dst)
    (dst / ".deixon").mkdir(exist_ok=True)
    (dst / ".deixon" / "answers.yaml").write_text(SHOP_MIXED)
    person_froze(dst)
    _check(dst)
