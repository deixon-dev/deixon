"""The shared Lean type s-expression predicates (``index/lean_types``), one behaviour per test.

Each public function is pinned with a positive and a negative case, so a family
table or a matching rule that drifts fails here instead of silently misreading a
structure's field types.
"""

from __future__ import annotations


def test_head_reads_the_head_constant_and_is_empty_otherwise():
    from deixon_engine.index.lean_types import head
    assert head("CONST(Nat)") == "Nat"
    assert head("APP(CONST(List) CONST(Nat))") == "List"
    assert head("APP(APP(CONST(Option) CONST(Confirm.Chain)))") == "Option"
    assert head("") == ""
    assert head(None) == ""
    assert head("plain") == ""


def test_mentions_is_an_exact_const_node():
    from deixon_engine.index.lean_types import mentions
    assert mentions("APP(CONST(List) CONST(Nat))", "List") is True
    assert mentions("APP(CONST(List) CONST(Nat))", "Nat") is True
    assert mentions("CONST(Nat)", "Nat") is True
    assert mentions("APP(CONST(List) CONST(Nat))", "Option") is False
    assert mentions("CONST(Nat)", "N") is False
    assert mentions(None, "Nat") is False


def test_is_self_link_is_bare_or_option_wrapped_only():
    from deixon_engine.index.lean_types import is_self_link
    assert is_self_link("CONST(Chain)", "Chain") is True
    assert is_self_link("APP(CONST(Option) CONST(Chain))", "Chain") is True
    assert is_self_link("APP(CONST(List) CONST(Chain))", "Chain") is False
    assert is_self_link("CONST(Chain)", "Other") is False


def test_is_map_reads_the_head_constant():
    from deixon_engine.index.lean_types import is_map
    assert is_map("CONST(HashMap)") is True
    assert is_map("APP(CONST(RBMap) CONST(Nat) CONST(Nat))") is True
    assert is_map("CONST(List)") is False
    assert is_map("") is False


def test_is_rel_reads_the_head_constant():
    from deixon_engine.index.lean_types import is_rel
    assert is_rel("CONST(List)") is True
    assert is_rel("CONST(Array)") is True
    assert is_rel("APP(CONST(HashSet) CONST(Nat))") is True
    assert is_rel("CONST(Nat)") is False


def test_is_int_reads_the_head_constant():
    from deixon_engine.index.lean_types import is_int
    assert is_int("CONST(Nat)") is True
    assert is_int("CONST(UInt64)") is True
    assert is_int("CONST(Bool)") is True
    assert is_int("CONST(String)") is False
    assert is_int("") is False


def test_is_sync_reads_the_head_constant():
    from deixon_engine.index.lean_types import is_sync
    assert is_sync("CONST(Task)") is True
    assert is_sync("APP(CONST(Ref) CONST(Nat))") is True
    assert is_sync("CONST(Mutex)") is True
    assert is_sync("CONST(Nat)") is False
