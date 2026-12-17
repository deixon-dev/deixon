"""@code and @bound read as tags only, for every reader of spec comments (TLA+, Alloy, coverage)."""
from deixon_engine.trace.tags import parse_tags


def test_alloy_comment_tag_stops_at_prose():
    t = parse_tags("-- @origin generated  @code shop.payments.refund_order  (reads one row per order)")
    assert t.code == ["shop.payments.refund_order"] and t.origin == "generated"


def test_a_tag_mentioned_mid_sentence_is_not_a_tag():
    assert parse_tags("// the old @code tag was removed").code == []
    assert parse_tags("\\* declares it with @bound.").bound == []


def test_tags_that_lead_their_line_still_parse():
    t = parse_tags("\\* @bound MaxQ q r\n\\* @code a.b.C.f sql:orders.status")
    assert t.bound == [("MaxQ", ["q", "r"])] and t.code == ["a.b.C.f", "sql:orders.status"]
    assert parse_tags("(* @code kazoo.client.KazooClient._call *)").code == ["kazoo.client.KazooClient._call"]


def test_actor_tag_parses_who_per_word():
    t = parse_tags("\\* @actor client")
    assert t.actor == ["client"]
    assert parse_tags("see the old @actor client here").actor == []


def test_merged_keeps_every_field_in_its_place():
    from deixon_engine.trace.tags import Tags
    a = Tags(req=["R1"], actor=["client"], carried_from=["x"], grounded=["I:op"])
    b = Tags(req=["R2"], actor=["timer"], unclassifiable=["why"])
    m = a.merged(b)
    assert m.req == ["R1", "R2"] and m.actor == ["client", "timer"]
    assert m.carried_from == ["x"] and m.grounded == ["I:op"] and m.unclassifiable == ["why"]


def test_assume_tag_parses_callee_spec_and_anchor():
    t = parse_tags("\\* @assume pkg.Mod.f: Billing_Iface @ pkg/mod.py: def f within pkg.Mod.f")
    [a] = t.assume
    assert a.callee == "pkg.Mod.f" and a.spec == "Billing_Iface" and a.error is None
    assert a.at.file == "pkg/mod.py" and a.at.fragment == "def f" and a.at.within == "pkg.Mod.f"
    assert not t.empty()
    # prose mentioning the tag names nothing, and a tag with no anchor separator is an error the lint reports
    assert parse_tags("the old @assume tag").assume == []
    [bad] = parse_tags("\\* @assume pkg.Mod.f: Billing_Iface").assume
    assert bad.error and "expected '@assume" in bad.error
    from deixon_engine.trace.tags import Tags
    m = Tags(assume=[a]).merged(Tags())
    assert m.assume == [a]
