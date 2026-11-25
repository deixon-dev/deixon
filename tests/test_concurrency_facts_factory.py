"""Attribute writes through a generic factory resolve to one owner.

``self.middleware.cb = ...`` where ``middleware`` comes from a generic
``build(cls, ...)`` factory used for many classes must attribute to the one
class that defines the attribute — not to every class ever passed to the
factory (one callback was once attributed to 11 classes, Protocols included).
"""

from pathlib import Path

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

FIX = Path(__file__).resolve().parent / "fixtures" / "concurrency" / "factory"


def _cb_states(root=FIX):
    facts = concurrency_facts(build_index(root))
    out = {}
    for q in ("fact.shop.Downloader.close", "fact.shop.Downloader.fetch"):
        d = facts.functions.get(q, {})
        out[q] = sorted({a["state"] for a in d.get("accesses", []) if a["state"].endswith(".cb")})
    return out


def test_factory_union_attributes_to_the_defining_class_only():
    states = _cb_states()
    assert states["fact.shop.Downloader.close"] == ["fact.shop.DLMgr.cb"]
    assert states["fact.shop.Downloader.fetch"] == ["fact.shop.DLMgr.cb"]


def test_decoy_classes_and_protocols_are_not_owners():
    states = _cb_states()
    for q, ss in states.items():
        assert not [s for s in ss if "MailSender" in s or "Parser" in s or "QP" in s], q
