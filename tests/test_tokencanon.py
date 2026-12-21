"""The shared token canonical machine (``guard/tokencanon``): shape vs strict normalization.

With ``shape`` identifiers are renamed ``v0``, ``v1``, ... in first-use order and literals become
``LIT``; ``strict`` keeps identifiers and literals verbatim. The two modes are what make a canonical
id name-insensitive by default, and identity-sensitive when a caller asks for it.
"""

from __future__ import annotations

from deixon_engine.guard.tokencanon import TokenBody, canon_id, normalize, split_statements


def test_normalize_shape_renames_identifiers_and_abstracts_literals():
    toks = [("id", "x"), ("op", "="), ("lit", "5"), ("id", "x")]
    assert normalize(toks, shape=True, keep=None) == ["v0", "=", "LIT", "v0"]


def test_normalize_strict_keeps_identifiers_and_literals_verbatim():
    toks = [("id", "x"), ("op", "="), ("lit", "5"), ("id", "y")]
    assert normalize(toks, shape=False, keep=None, strict=True) == ["x", "=", "5", "y"]


def test_normalize_keeps_named_state_identifiers_even_in_shape_mode():
    toks = [("id", "count"), ("op", "="), ("id", "count"), ("op", "+"), ("lit", "1")]
    assert normalize(toks, shape=True, keep={"count"}) == ["count", "=", "count", "+", "LIT"]


def test_canon_id_shape_is_name_and_literal_insensitive():
    a = TokenBody("f", tuple([("id", "x"), ("op", "="), ("lit", "5")]))
    b = TokenBody("g", tuple([("id", "y"), ("op", "="), ("lit", "9")]))
    assert canon_id(a, shape=True) == canon_id(b, shape=True)


def test_canon_id_strict_distinguishes_names_and_literals():
    a = TokenBody("f", tuple([("id", "x"), ("op", "="), ("lit", "5")]))
    b = TokenBody("g", tuple([("id", "y"), ("op", "="), ("lit", "9")]))
    assert canon_id(a, shape=False) != canon_id(b, shape=False)
    assert canon_id(a, shape=False) == canon_id(
        TokenBody("f", tuple([("id", "x"), ("op", "="), ("lit", "5")])), shape=False)


def test_split_statements_splits_on_the_terminator_at_depth_zero():
    toks = [("id", "a"), ("op", "="), ("lit", "1"), ("op", ";"),
            ("id", "b"), ("op", "="), ("lit", "2")]
    assert split_statements(toks, terminator=";") == [
        [("id", "a"), ("op", "="), ("lit", "1"), ("op", ";")],
        [("id", "b"), ("op", "="), ("lit", "2")],
    ]
