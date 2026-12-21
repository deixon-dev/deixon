"""``guard/node_canonical``: the JS/TS canonical form of a body (deterministic tokens + shape id).

The tokenizer reads keywords, strings and numbers, and turns ASI newlines into ``;``; the canonical
id is deterministic, name-insensitive in shape mode, and identity-sensitive in strict mode.
"""

from __future__ import annotations

from deixon_engine.guard.node_canonical import NodeBody, canon_id, tokens

SNIPPET = "function add(a, b) {\n  const total = a + b;\n  return total;\n}"
SAME_SHAPE = "function add(x, y) {\n  const total = x + y;\n  return total;\n}"
EXTRA_OP = "function add(a, b) {\n  const total = a + b;\n  return total + 1;\n}"


def _body(text: str) -> NodeBody:
    return NodeBody("add", tuple(tokens(text)))


def test_tokens_lex_keywords_and_asi_semicolons():
    toks = tokens(SNIPPET)
    assert toks[0] == ("kw", "function")
    assert ("kw", "const") in toks and ("kw", "return") in toks
    assert ("id", "total") in toks
    assert ("op", ";") in toks           # the newline after ``a + b`` became an ASI semicolon


def test_canon_id_is_deterministic():
    assert canon_id(_body(SNIPPET)) == canon_id(_body(SNIPPET))


def test_canon_id_shape_is_name_insensitive():
    assert canon_id(_body(SNIPPET)) == canon_id(_body(SAME_SHAPE))


def test_canon_id_shape_distinguishes_an_extra_operation():
    assert canon_id(_body(SNIPPET)) != canon_id(_body(EXTRA_OP))


def test_canon_id_strict_keeps_identifier_names():
    assert canon_id(_body(SNIPPET), shape=False) != canon_id(_body(SAME_SHAPE), shape=False)
