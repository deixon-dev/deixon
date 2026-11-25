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
