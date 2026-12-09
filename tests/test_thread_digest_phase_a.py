"""§5's named tests whose subject is phase A's three mechanisms: the message set, own text, slices and ids.

Each test names the page's own row. The ``Mutation:`` lines in the docstrings are the page's planted inversions. They
are **gates, not prose**: every one of them is a row of ``thread_mutations.PHASE_A_ROWS``, and
``test_every_row_of_the_table_bites`` applies each row's textual patch to the module, imports the mutant fresh and
runs the row's probe over **these** fixtures — the same objects the tests below use, handed in as
``PHASE_A_FIXTURES``. A row whose probe still passes is a failure of the harness, which is the whole point.

The table below is rendered from those rows by ``thread_mutations.render`` and checked against this docstring, so the
documentation and the gate cannot drift apart: one source, not two.

MUTATIONS — phase A, rendered from ``thread_mutations.PHASE_A_ROWS``

1. content rule removed (own text is every base-depth line)
    thread.py: quoted = _quotation_runs(base, corpus) -> quoted = set()
    breaks test_a_quoted_parent_is_not_the_messages_own_words — probe must fail it
2. clause (c) removed (the detector runs on own_text: 0 too)
    thread.py: if not message.own:  …(2 lines) -> if not message.own and False:  …(2 lines)
    breaks test_a_quoted_parent_is_not_the_messages_own_words — probe must fail it
3. MIN_QUOTE_CHARS = 0
    thread.py: MIN_QUOTE_CHARS = 40 -> MIN_QUOTE_CHARS = 0
    breaks test_a_quoted_parent_is_not_the_messages_own_words — probe must fail it
4. the date tier checked before the id tier
    thread.py: tier = "strong" if strong else "weak" -> tier = "weak" if weak else "strong"
    breaks test_the_strong_tier_holds_a_pasted_date_out — probe must fail it
5. the nesting test reversed
    thread.py: if not _nests(bare): -> if _nests(bare):
    breaks test_a_file_with_no_header_mark_gets_two_different_answers — probe must fail it
    note: the reversal is observable as a named refusal of the nested fixture, so a raised Refusal is the bite
6. markers not stripped before the section rules run
    thread.py: stripped = strip_markers(raw.rstrip("\\r\\n"))[1]  …(2 lines) -> stripped = raw.rstrip("\\r\\n")  …(2 lines)
    breaks test_a_blockquoted_proposal_slices_as_its_unquoted_twin — probe must fail it
7. the row window deleted
    thread.py: return pages[page - 1], len(pages), truncated -> return [row for page_rows in pages for row in page_rows], len(pages), truncated
    breaks test_bound_per_field_and_per_call — probe must fail it
    note: this row stood in both phase tables; it is one row here, and its test is phase A's bound test
8. REJECT_TEXT_MAX removed (the sentence reported whole)
    thread.py: entries.append({"text": sentence[:REJECT_TEXT_MAX], "truncated": len(sentence) > REJECT_TEXT_MAX, -> entries.append({"text": sentence, "truncated": False,
    breaks test_bound_per_field_and_per_call — probe must fail it
9. a fixed 2,000-byte grid instead of sentence ends
    thread.py: body = rest[:_code_points_at_bytes(rest, SLICE_MAX)]  …(12 lines) -> cut, mid_sentence, mid_word = _code_points_at_bytes(rest, SLICE_MAX), True, True
    breaks test_slicing_never_cuts_a_sentence — probe must fail it
10. the file above the region hashed into every slice id
    thread.py: piece["id"] = "S-" + _slice_hash(raw, count) -> piece["id"] = "S-" + _slice_hash(raw + str(region_start).encode(), count)
    breaks test_slice_ids_are_fixed_by_content_only — probe must fail it
    note: the reviewed formula hashed the whole file, which this call never sees: the region's start offset is the stand-in that changes exactly when the bytes above the region do
11. the first own line cut at 120 bytes
    thread.py: text = message.own[0].stripped.strip()  …(2 lines) -> text = message.own[0].stripped.strip()  …(3 lines)
    breaks test_the_first_line_bound_is_counted_in_code_points — probe must fail it
12. slices made over the marker-stripped text
    thread.py: payload = region.encode("utf-8")  …(3 lines) -> region = "\\n".join(strip_markers(line)[1] for line in region.splitlines())  …(4 lines)
    breaks test_slicing_loses_no_bytes — probe must fail it
13. the rejected row's marker offset zeroed (raw bytes compared to stripped)
    thread.py: prefix = _byte_length(line.raw.rstrip("\\r\\n")) - _byte_length(stripped) -> prefix = 0
    breaks test_quoted_rows_are_verbatim_against_stripped_bytes — probe must fail it
14. message_id_collisions reported as a hardcoded zero
    thread.py: "message_id_collisions": sum(1 for message in messages if message.disambiguated), -> "message_id_collisions": 0,
    breaks test_message_id_collisions_counts_the_ids_the_rule_disambiguated — probe must fail it
15. the region's slice index returned uncapped
    thread.py: sliced = _cap(pieces, SLICES_MAX, budget) -> sliced = {"entries": pieces, "count": len(pieces), "omitted": 0}
    breaks test_the_slices_list_is_bounded_with_its_true_count — probe must fail it

Two things about the count. Fleet rule 16 asks for the artifact, so the measured summary is the test run's, not a
hand figure: ``test_every_row_of_the_table_bites`` reports one line per row and the total it measured. The earlier
carried artifact said "1 failed, 32 passed" for each of the two replayed mutations; the review measured **2 failed,
32 passed** for each (the named test and the discrimination gate both fail), and that gate's rows are now rows 2 and
13 here, applied as textual patches instead of monkeypatches. There is no separate gate test any more: the harness is
the gate, and it covers every row rather than those two.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from deixon_engine.errors import Refusal
from deixon_engine.integrations import thread
from thread_mutations import PHASE_A_ROWS, measure_all, render

ALICE = "Alice Example <alice@example.com>"
BOB = "Bob Builder <bob@example.org>"


def _thread(*messages: str) -> str:
    return "\n\n".join(messages) + "\n"


def _blockquote(text: str) -> str:
    """The text with `> ` on every line, blank lines included: a client pasting a proposal back."""
    return "".join("> " + line + "\n" if line.strip() else "> \n" for line in text.splitlines())


def _ids(digest: dict) -> list[str]:
    return [row["id"] for row in digest["rows"]]


# -------------------------------------------------------------------------------------------------------
# §5 test 2 — the tool returns more than its bound (B4's fixtures (i) and (ii), and the call tier).
# -------------------------------------------------------------------------------------------------------

#: §5 test 2's own fixtures, named because the row probes read them too.
LONG_SENTENCE = _thread(f"## [msg1](msg1) {ALICE} 2025-01-01\n\n"
                        + "We reject this proposal because " + ("x" * 250_000) + ".")
MANY_SHORT = _thread(*[f"## [m{n}](m{n}) {ALICE}\n\nshort body {n}." for n in range(300)])


def test_bound_per_field_and_per_call():
    """§5 test 2. A 10 MB thread: ≤200 rows, ≤120 code points per first own line, ≤PAGE_CHARS per page, ≤AUX_CHARS
    across the three list keys, ≤200,000 characters in total, pages × 200 ≥ row_count, ≤2,048 bytes per slice read.

    Fixture (i): 1,500 demoted `##` headings of ~110 code points each returns exactly SUBS_MAX = 60 sub_headings with
    sub_headings_count 1500 and sub_headings_omitted 1440. Fixture (ii): ~3,300 refused messages returns exactly
    UNDEC_MAX = 100 undecidable entries and messages − row_count = undecidable_count.

    Mutation: deleting the row window fails the row bound; deleting REJECT_TEXT_MAX fails the call bound on the
    250,000-code-point sentence alone; deleting AUX_CHARS and the *_MAX caps returns fixture (i) over READ_CAP;
    returning a truncated body instead of the named refusal fails the third clause.
    """
    digest = thread.read_thread_text(LONG_SENTENCE)
    row = digest["rows"][0]
    assert len(row["rejected"]) == 1
    assert len(row["rejected"][0]["text"]) == thread.REJECT_TEXT_MAX
    assert row["rejected"][0]["truncated"] is True
    assert row["rejected"][0]["end"] - row["rejected"][0]["start"] >= 200_000
    assert len(row["first_own_line"]) <= thread.FIRST_LINE_MAX
    assert len(json.dumps(digest)) <= thread.READ_CAP

    digest = thread.read_thread_text(MANY_SHORT)
    assert len(digest["rows"]) <= thread.ROWS_PER_PAGE
    assert digest["pages"] * thread.ROWS_PER_PAGE >= digest["row_count"]

    subs = _thread(f"## [head](head) {ALICE}\n\nOpening.\n",
                    *[f"## Section {n} " + "y" * 100 for n in range(1_500)],
                    f"## [tail](tail) {BOB}\n\nClosing.")
    digest = thread.read_thread_text(subs)
    assert len(digest["sub_headings"]) == thread.SUBS_MAX
    assert digest["sub_headings_count"] == 1_500
    assert digest["sub_headings_omitted"] == 1_440
    assert len(json.dumps(digest)) <= thread.AUX_CHARS + thread.PAGE_CHARS

    refused = _thread(*[f"## [u{n}](u{n}) {ALICE}\n\n> quoted {n} here\n\n>> reply {n} words"
                         for n in range(3_300)])
    digest = thread.read_thread_text(refused)
    assert len(digest["undecidable"]) == thread.UNDEC_MAX
    assert digest["undecidable_count"] >= 3_000
    assert digest["messages"] - digest["row_count"] == digest["undecidable_count"]


# -------------------------------------------------------------------------------------------------------
# §5 test 4 — a retyped word passes as a citation.
# -------------------------------------------------------------------------------------------------------

#: §5 test 4's fixture, used by the test and by the discrimination gate below: a posting whose every line carries a
#: `> ` marker, its **own** lines included (it is the first place those words appear, so the content rule leaves them
#: own). The marker offset its ranges must skip is therefore 2 bytes, which is what makes the stripped-vs-raw basis of
#: the row observable. A fixture whose own lines sit at depth 0 has offset 0 and cannot discriminate.
MARKED_POSTING = ("> We  will   not do this. It is deferred.\n"
                  ">\n"
                  "> Our own  line sits here. We reject the rest.\n")


def _marked_posting() -> str:
    return _thread(f"## [msg9](msg9) {ALICE} 2025-02-02\n\n{MARKED_POSTING}")


def test_quoted_rows_are_verbatim_against_stripped_bytes():
    """§5 test 4. Every quoted row — the first own line, every `rejected` sentence — is verified verbatim against the
    **stripped** bytes of its byte range; a truncated entry is verified as a prefix of exactly the reported length, so
    truncation cannot hide a retyped row.

    ``MARKED_POSTING`` is the fixture and its docstring states why the marker offset is 2 rather than 0.

    Mutation: reporting a normalised sentence as the row's verbatim text fails it; comparing a stripped row against
    raw bytes — dropping the marker offset from the reported range — fails it, because every range then starts two
    bytes early and the raw span no longer equals the sentence.
    """
    text = _marked_posting()
    digest = thread.read_thread_text(text)
    row = digest["rows"][0]
    raw = text.encode("utf-8")
    own = ("We  will   not do this. It is deferred.", "Our own  line sits here. We reject the rest.")
    assert row["own_text"] == sum(len(line) for line in own)
    assert row["first_own_line"] == own[0]
    stripped = thread.strip_markers(row["first_own_line"])[1]
    assert stripped == row["first_own_line"]

    # the fixture's own lines really carry markers, so the offset below is 2 and not 0
    message = thread.message_set(text)[0][0]
    assert message.own and [line.depth for line in message.own] == [1, 1]
    assert raw[message.own[0].start:message.own[0].end].startswith(b"> ")

    assert len(row["rejected"]) == 3
    for entry in row["rejected"]:
        quoted = raw[entry["start"]:entry["end"]].decode("utf-8")
        assert quoted == entry["text"], (quoted, entry)     # the sentence's own bytes: the markers are excluded
        assert thread.strip_markers(quoted)[1] == entry["text"]
        assert thread.strip_markers(quoted)[1][:len(entry["text"])] == entry["text"]
    # the first sentence of the first own line begins immediately after the `> ` the range skips
    assert raw[row["rejected"][0]["start"] - 2:row["rejected"][0]["start"]] == b"> "


# -------------------------------------------------------------------------------------------------------
# §5 test 6 — a quoted parent becomes the message's own words.
# -------------------------------------------------------------------------------------------------------

QUOTED_PROPOSAL = """## [proposal](proposal) Proposal Example <prop@example.org> 2025-01-01

R1. The engine shall read one thread file per call and never the whole tree.

R2. The digest shall cite every row against the file's bytes, never against a re-typed copy.
"""

#: §5 test 6(a)'s fixture, named because row 1's probe reads it too: the proposal, then a message quoting its body
#: line by line. The **heading** is deliberately not part of the quotation: a blockquoted `> ## [proposal](proposal)`
#: is a candidate heading at depth 2 with an id of its own, so it opens a third message and the quoting message is
#: left with an empty body — `own_text: 0` would then be true by construction and the content rule could be deleted
#: with nothing failing. That is the inert shape this fixture had when the harness first measured row 1.
QUOTED_PASTE = (QUOTED_PROPOSAL + "\n" + f"## [reply](reply) {BOB} 2025-01-02\n\n"
                + _blockquote(QUOTED_PROPOSAL.split("\n\n", 1)[1]))

#: §5 test 6's control, named because row 3's probe reads it too: a base-depth line under MIN_QUOTE_CHARS that
#: repeats an earlier line stays own text.
REPEAT_CONTROL = _thread(f"## [a](a) {ALICE}\n\nThanks", f"## [b](b) {BOB}\n\nThanks")


def test_a_quoted_parent_is_not_the_messages_own_words():
    """§5 test 6. (a) a message whose body is the proposal quoted with `> ` on every line, below the proposal's
    unquoted posting, reports own_text: 0, first_own_line: null and yields no slice, while its id, date, author and
    byte range stay in the index. (b) the proposal's own first posting, blockquoted line by line with no earlier copy
    of itself, reports own_text equal to the whole proposal and slices normally. (c) a message of `> parent` then
    `>> reply` is refused by name in undecidable. (d) B3's nested-quote variant: an all-quoted message quoting a parent
    whose own text carries a deeper `>> inner words` line, and which nests under that quotation a `>> ` line **genuinely
    new to the file**, is **reported** with own_text: 0 and its id absent from undecidable — the content rule decided
    it is a quotation before the detector was consulted, so clause (c) fails and no refusal is possible.

    The (d) fixture has to carry no depth-0 line **and** a deeper line new to the file, or it cannot reach clause (c)
    at all; it asserts both properties of itself below. A child that also repeats the parent's `>> ` line verbatim
    puts that line in the earlier corpus, so clause (b) fails and the child is neither refused nor reported — the
    shape this fixture had before the review measured it, which passed with clause (c) deleted.

    Mutation: deleting the content rule — rev 2's "own text is the lines at exactly the base depth" — reports (a) as
    the whole proposal and fails it; setting MIN_QUOTE_CHARS = 0 fails a control fixture whose only base-depth line,
    `Thanks`, repeats an earlier line and must stay own text; removing clause (c) — letting the detector run on a
    message with own_text: 0 — refuses (d), lists its id in undecidable and drops its row, and fails it.
    """
    digest = thread.read_thread_text(QUOTED_PASTE)
    reply = digest["rows"][1]
    assert reply["own_text"] == 0
    assert reply["first_own_line"] is None
    assert reply["id"] == "reply"
    assert reply["date"] == "2025-01-02"
    assert reply["author"] == "Bob Builder (bob)"
    assert reply["end"] > reply["start"]
    assert reply["slice_ids"] == []

    first = f"## [proposal](proposal) {ALICE} 2025-01-01\n\n{QUOTED_PROPOSAL.split(chr(10) + chr(10), 1)[1]}"
    digest = thread.read_thread_text("## [nothing](nothing) " + ALICE + "\n\nNothing yet.\n\n" + first)
    assert digest["rows"][1]["own_text"] > 0
    assert digest["rows"][1]["first_own_line"].startswith("R1.")

    refused = _thread(f"## [msg](msg) {ALICE}\n\n> parent words here\n\n>> reply at a deeper depth")
    digest = thread.read_thread_text(refused)
    assert digest["rows"] == []
    assert digest["undecidable"][0]["id"] == "msg"
    assert digest["row_count"] == 0

    nested = _nested_quote()
    messages, _subs, _mark = thread.message_set(nested)
    child_message = messages[1]
    # the discriminating shape: no depth-0 line (clause (a) holds), and a deeper line absent from every earlier
    # message (clause (b) holds), so clause (c) is the only thing standing between this message and a refusal
    child_depths = [line.depth for line in child_message.lines if not line.blank]
    assert child_depths and min(child_depths) >= 1
    assert child_message.base >= 1
    earlier = [
        thread._normalise(line.stripped)
        for other in messages[:1] for line in thread._body_lines(other)[0] if not line.blank
    ]
    assert "brand new words the child nests and no earlier message carries" not in earlier

    digest = thread.read_thread_text(nested)
    assert child_message.undecidable is False
    child = digest["rows"][1]
    assert child["id"] == "child" and "child" in _ids(digest)
    assert child["own_text"] == 0
    assert child["first_own_line"] is None
    assert child["slice_ids"] == []
    assert [entry["id"] for entry in digest["undecidable"]] == []
    assert digest["row_count"] == 2 and digest["messages"] == 2

    control = REPEAT_CONTROL
    digest = thread.read_thread_text(control)
    assert digest["rows"][1]["own_text"] == len("Thanks")


# -------------------------------------------------------------------------------------------------------
# §5 test 9 — slicing cuts a sentence.
# -------------------------------------------------------------------------------------------------------

#: §5 test 9's first fixture, named because row 9's probe reads it too.
SENTENCE_PARAGRAPH = _thread(f"## [p](p) {ALICE} 2025-03-03\n\n"
                             + "R1. " + "The engine reads one thread file per call and never the whole tree. " * 120)


def test_slicing_never_cuts_a_sentence():
    """§5 test 9. One 8 KB paragraph with sentence ends slices at sentence ends only — every slice ends at `.`/`?`/
    `!`/`:` or a heading, and no slice exceeds SLICE_MAX. A 40 KB one-paragraph proposal slices at its sentence ends
    and does **not** report unsliced: 1. A single 3,000-byte token with no space is cut at a code-point boundary at
    SLICE_MAX, counted in cut_mid_sentence, carrying cut_mid_word: true, and no slice exceeds SLICE_MAX.

    Mutation: cutting at a fixed 2,000-byte grid fails the first clause; refusing the 3,000-byte token, or returning
    it as one over-cap slice, fails the second.
    """
    sentence = "The engine reads one thread file per call and never the whole tree. "
    text = SENTENCE_PARAGRAPH
    digest = thread.read_thread_text(text, proposal="p")
    raw = text.encode("utf-8")
    for piece in digest["slices"]:
        assert piece["end"] - piece["start"] <= thread.SLICE_MAX
    for piece in digest["slices"][:-1]:
        span = raw[piece["start"]:piece["end"]]
        assert span.endswith(b"\n\n") or span.rstrip()[-1:] in (b".", b"!", b"?", b":")
    assert digest["unsliced"] == 0

    long_paragraph = "R1. " + sentence * 600
    digest = thread.read_thread_text(_thread(f"## [q](q) {ALICE}\n\n{long_paragraph}"),
                                     proposal="q")
    assert digest["unsliced"] == 0
    assert sum(1 for piece in digest["slices"] if piece["cut_mid_word"]) == 0
    assert digest["cut_mid_sentence"] == 0

    blob = "z" * 3_000
    digest = thread.read_thread_text(_thread(f"## [t](t) {ALICE}\n\nR1. {blob}"),
                                     proposal="t")
    assert all(piece["end"] - piece["start"] <= thread.SLICE_MAX for piece in digest["slices"])
    assert digest["cut_mid_sentence"] >= 1
    assert any(piece["cut_mid_word"] for piece in digest["slices"])


# -------------------------------------------------------------------------------------------------------
# §5 test 11 — the message set does not depend on the argument.
# -------------------------------------------------------------------------------------------------------

PASTED = """## [a](a) Alice Example <alice@example.com> 2025-01-01

A says the engine reads one thread file per call.

## [b](b) Bob Builder <bob@example.org> 2025-01-02

B pastes a proposal:

## Section 1

The engine shall read one thread file per call.

## Section 2

Nothing else follows from that.

## [c](c) Carol Example <carol@example.com> 2025-01-03

C replies that it reads one file.
"""


def test_the_message_set_does_not_depend_on_the_argument():
    """§5 test 11. The fixture of message A, message B pasting `## Section 1` … `## Section 2`, and message C is read
    twice — proposal=B and proposal=None. The same ids, in the same order, with the same byte ranges, in both calls:
    messages 3, sub_headings naming both pasted sections, C present with its own row in both. With proposal=B the
    pasted sections are slice boundaries inside B's region and C's slice_ids []; with proposal=None region is null, no
    slice objects, every slice_ids []. A third call naming an id not in the file is refused by name with the ids listed.

    Mutation: letting the region decide message boundaries — rev 2's circular rule — merges C into B's row or invents
    two message rows from the pasted sections, and fails the id set.
    """
    without = thread.read_thread_text(PASTED)
    with_b = thread.read_thread_text(PASTED, proposal="b")
    assert (without["messages"], with_b["messages"]) == (3, 3)
    assert _ids(without) == _ids(with_b) == ["a", "b", "c"]
    assert [(row["start"], row["end"]) for row in without["rows"]] == \
           [(row["start"], row["end"]) for row in with_b["rows"]]
    assert [entry["text"] for entry in without["sub_headings"]] == ["Section 1", "Section 2"]
    assert [entry["text"] for entry in with_b["sub_headings"]] == ["Section 1", "Section 2"]
    assert without["sub_headings_count"] == 2
    assert without["region"] is None and without["slices"] == []
    assert all(row["slice_ids"] == [] for row in without["rows"])
    assert with_b["region"]["message_id"] == "b"
    assert with_b["rows"][2]["slice_ids"] == []
    assert len(with_b["slices"]) >= 3

    with pytest.raises(Refusal) as refused:
        thread.read_thread_text(PASTED, proposal="nope")
    assert "proposal: no message" in str(refused.value)
    assert "a, b, c" in str(refused.value)


# -------------------------------------------------------------------------------------------------------
# §5 test 15 — the proposal is not refused because it is quoted, and its ids differ from the twin's.
# -------------------------------------------------------------------------------------------------------

UNQUOTED = """## [proposal](proposal) Proposal Example <prop@example.org> 2025-01-01

R1. The engine shall read one thread file per call and never the whole tree.

R2. The digest shall cite every row against the file's bytes, never against a re-typed copy.

R3. This should be optional, and the tool should say so in one sentence of its own.
"""

#: §5 test 15's pair, named because row 6's probe reads them too: the proposal, and the same proposal blockquoted.
QUOTED_TWIN = _blockquote(UNQUOTED)


def test_a_blockquoted_proposal_slices_as_its_unquoted_twin():
    """§5 test 15. A fixture whose proposal is blockquoted line by line, with no earlier copy of that text in its
    file, slices exactly as its unquoted twin — same count, same sentences, same boundaries — and **different ids**,
    because a slice id hashes the slice's raw bytes and the blockquoted twin's carry `> ` markers. Second clause: for
    each slice, sha256(raw range bytes + b"\\n" + n) reproduces the reported id, and the two id sets are disjoint.

    Mutation: slicing the raw text without stripping markers yields one slice and fails it; reporting the same ids for
    both fixtures fails the second clause; placing a copy of the text above the quoted proposal — making it a quotation
    under §2.9 — must make this fixture's own_text 0 and is the negative control for the pair with test 6(b).
    """
    quoted = QUOTED_TWIN
    left = thread.read_thread_text(UNQUOTED, proposal="proposal")
    right = thread.read_thread_text(quoted, proposal="proposal")
    assert left["rows"][0]["own_text"] > 0
    assert right["rows"][0]["own_text"] > 0
    assert len(left["slices"]) == len(right["slices"])
    def lines_of(text: str, piece: dict) -> list[str]:
        span = text.encode("utf-8")[piece["start"]:piece["end"]].decode("utf-8")
        return [thread.strip_markers(raw)[1].strip() for raw in span.splitlines()]

    assert [lines_of(UNQUOTED, piece) for piece in left["slices"]] == \
           [lines_of(quoted, piece) for piece in right["slices"]]
    assert {piece["id"] for piece in left["slices"]}.isdisjoint({piece["id"] for piece in right["slices"]})

    raw = quoted.encode("utf-8")
    for piece in right["slices"]:
        body = raw[piece["start"]:piece["end"]]
        assert piece["id"] == "S-" + hashlib.sha256(body + b"\n0").hexdigest()[:8]

    copied = UNQUOTED + "\n" + _blockquote(UNQUOTED)
    digest = thread.read_thread_text(copied)
    assert digest["messages"] == 2
    assert digest["rows"][1]["own_text"] == 0


# -------------------------------------------------------------------------------------------------------
# §5 test 14 — slicing loses bytes.
# -------------------------------------------------------------------------------------------------------

#: §5 test 14's blockquoted fixture, named because row 12's probe reads it too.
QUOTED_REGION = _blockquote(QUOTED_PROPOSAL)


def test_slicing_loses_no_bytes():
    """§5 test 14. For every fixture, concatenating the region's slices' byte ranges in file order reproduces the
    region byte-for-byte, quote markers included.

    Mutation: slicing the marker-stripped text and reporting its ranges fails it.
    """
    for text in (PASTED, UNQUOTED, QUOTED_PROPOSAL, QUOTED_REGION):
        digest = thread.read_thread_text(text, proposal=digest_id(text))
        raw = text.encode("utf-8")
        region = digest["region"]
        pieces = digest["slices"]
        assert pieces[0]["start"] == region["start"]
        assert pieces[-1]["end"] == region["end"]
        for left, right in zip(pieces, pieces[1:]):
            assert left["end"] == right["start"]
        joined = b"".join(raw[piece["start"]:piece["end"]] for piece in pieces)
        assert joined == raw[region["start"]:region["end"]]


def digest_id(text: str) -> str:
    return thread.message_set(text)[0][0].ident


# -------------------------------------------------------------------------------------------------------
# §5 test 17 — the bound is counted in the wrong unit.
# -------------------------------------------------------------------------------------------------------

#: §5 test 17's fixture, named because row 11's probe reads it too.
WIDE_FIRST_LINE = _thread(f"## [u](u) {ALICE}\n\n{'𝔞' * 200}")


def test_the_first_line_bound_is_counted_in_code_points():
    """§5 test 17. A first own line of 200 four-byte code points is cut at 120 **code points** (480 bytes) on a
    code-point boundary, and the cut is valid UTF-8.

    Mutation: cutting at 120 bytes fails it.
    """
    digest = thread.read_thread_text(WIDE_FIRST_LINE)
    row = digest["rows"][0]
    assert row["truncated"] is True
    assert len(row["first_own_line"]) == thread.FIRST_LINE_MAX
    assert len(row["first_own_line"].encode("utf-8")) == thread.FIRST_LINE_MAX * 4
    assert row["first_own_line"].encode("utf-8").decode("utf-8") == row["first_own_line"]


# -------------------------------------------------------------------------------------------------------
# §5 test 18 — a file with no header mark gets two different answers, one call per side.
# -------------------------------------------------------------------------------------------------------

#: §5 test 18's pair, named because row 5's probe reads them too: the same four bare headings, nested and flat.
BARE_NESTED = ("# Notes\n\n## Setup\n\nInstall it.\n\n### Install\n\nRun it.\n\n### Verify\n\nCheck it.\n\n"
               "## Notes\n\nDone.\n")
BARE_FLAT = ("## Setup\n\nInstall it.\n\n## Install\n\nRun it.\n\n## Verify\n\nCheck it.\n\n## Notes\n\nDone.\n")


def test_a_file_with_no_header_mark_gets_two_different_answers():
    """§5 test 18. (i) Nested: a hand-written file whose only candidates are bare (`## Setup`, `### Install`,
    `### Verify`, `## Notes`) reads **once** — messages: 1, heading_mark: null, sub_headings naming all four with
    sub_headings_count: 4 and sub_headings_omitted: 0, and one row with synthetic: true, id `#1`, date null, author
    null and the whole file's byte range. (ii) Flat: the same content with the nesting removed is **refused by name**,
    `"no message heading carries an id, address or date"`, with the four candidate lines listed.

    Mutation: returning messages: 1 for fixture (ii) fails it; refusing fixture (i) fails it; reversing the nesting
    test — nested ⇒ refused, flat ⇒ read — fails both, which is why the pair is one test.
    """
    nested = BARE_NESTED
    digest = thread.read_thread_text(nested)
    assert digest["messages"] == 1
    assert digest["heading_mark"] is None
    assert digest["sub_headings_count"] == 4
    assert digest["sub_headings_omitted"] == 0
    assert [entry["text"] for entry in digest["sub_headings"]] == ["Setup", "Install", "Verify", "Notes"]
    assert [entry["depth"] for entry in digest["sub_headings"]] == [2, 3, 3, 2]
    row = digest["rows"][0]
    assert row["synthetic"] is True and row["id"] == "#1"
    assert row["date"] is None and row["author"] is None
    assert (row["start"], row["end"]) == (0, len(nested.encode("utf-8")))

    flat = BARE_FLAT
    with pytest.raises(Refusal) as refused:
        thread.read_thread_text(flat)
    assert "no message heading carries an id, address or date" in str(refused.value)
    assert "1, 5, 9, 13" in str(refused.value)


# -------------------------------------------------------------------------------------------------------
# §2.5's three refusals, in the order they are checked, and §2.2's undecidable-proposal refusal.
# -------------------------------------------------------------------------------------------------------

def test_the_three_refusals_by_name_in_order():
    """§2.5. `no message headings` when no candidate matches; `no message heading carries an id, address or date` for
    the flat side; `mixed message levels` when header-shaped starts occur at both depths. §2.2: a proposal= naming a
    message the content rule refused is refused too, `proposal: message <id> is undecidable`.

    Mutation: counting bare candidates in the mixed-level check makes the pasted-section fixture refused; checking the
    date tier before the id tier invents a message from `## Timeline 2025-01-01`.
    """
    with pytest.raises(Refusal) as none:
        thread.read_thread_text("# only a title\n\nNo depth-2 heading here at all.\n")
    assert str(none.value) == "no message headings"

    mixed = _thread(f"## [a](a) {ALICE}\n\none.\n", f"### [b](b) {BOB}\n\ntwo.")
    with pytest.raises(Refusal) as levels:
        thread.read_thread_text(mixed)
    assert "mixed message levels" in str(levels.value)
    assert "1 at the depth-2 level" in str(levels.value) and "1 at the depth-3 level" in str(levels.value)

    deeper = _thread(f"## [a](a) {ALICE}\n\n> parent words\n\n>> reply that is new to the file")
    with pytest.raises(Refusal) as undecided:
        thread.read_thread_text(deeper, proposal="a")
    assert str(undecided.value) == "proposal: message a is undecidable"


# -------------------------------------------------------------------------------------------------------
# §2.5's tier rule, worked: a pasted date-only heading is a sub-heading, not a message.
# -------------------------------------------------------------------------------------------------------

#: §2.5's tier fixture, named because row 4's probe reads it too: pasted `## Timeline 2025-01-01` in an id-marked file.
PASTED_DATE_OUT = _thread(
    f"## [first](first) {ALICE}\n\nThe engine reads one thread file per call and never a tree.\n\n"
    "## Timeline 2025-01-01\n\nA pasted section, not a voice.\n\n"
    f"## [second](second) {BOB}\n\nIt cites every row against the file's bytes.")


def test_the_strong_tier_holds_a_pasted_date_out():
    """§2.5, the tier rule (test 12's twin clause). A thread whose message headings carry ids and whose pasted
    proposal contains `## Timeline 2025-01-01` reads as the messages before and after the paste, with the timeline
    heading in sub_headings and heading_mark: "id". The twin file, whose headings carry only dates, reads with
    heading_mark: "date" and its date headings as messages.

    Mutation: checking the date tier before the id tier makes the first fixture invent a message; checking both tiers
    at once makes the second read as one message.
    """
    text = PASTED_DATE_OUT
    digest = thread.read_thread_text(text)
    assert digest["messages"] == 2
    assert digest["heading_mark"] == "id"
    assert [entry["text"] for entry in digest["sub_headings"]] == ["Timeline 2025-01-01"]
    assert _ids(digest) == ["first", "second"]

    dated = _thread("## 2025-01-01 first note\n\none.\n", "## 2025-01-02 second note\n\ntwo.")
    digest = thread.read_thread_text(dated)
    assert digest["heading_mark"] == "date"
    assert digest["messages"] == 2
    assert [row["date"] for row in digest["rows"]] == ["2025-01-01", "2025-01-02"]
    assert [row["author"] for row in digest["rows"]] == [None, None]


# -------------------------------------------------------------------------------------------------------
# §2.9's quote depth, marker strip, fence rule and author rule, which the three mechanisms rest on.
# -------------------------------------------------------------------------------------------------------

def test_quote_depth_edges_and_the_address_never_leaks():
    """§2.9's depth edges. `> > > x`, `>  >  > x` and `>>>x` are all depth 3; four leading spaces is not a quote run;
    a leading tab is depth 0; a fence is opened and closed on the marker-stripped line, at the opening depth, and a
    backtick fence is never closed by a tilde one. An unclosed fence ends at the message and sets unclosed_fence.
    An address reads as `Name (local)` and the domain appears nowhere in the output.
    """
    assert thread.strip_markers("> > > x") == (3, "x")
    assert thread.strip_markers(">  >  > x") == (3, "x")
    assert thread.strip_markers(">>>x") == (3, "x")
    assert thread.strip_markers("    > x") == (0, "    > x")
    assert thread.strip_markers("\t> x") == (0, "\t> x")

    fenced = _thread(f"## [f](f) {ALICE}\n\n```\n> error inside a fence\n```\n\nAfter it.")
    digest = thread.read_thread_text(fenced)
    assert digest["rows"][0]["first_own_line"] == "```"
    assert "unclosed_fence" not in digest["rows"][0]

    unclosed = _thread(f"## [g](g) {ALICE}\n\n~~~~\n> error inside a fence\n",
                       f"## [h](h) {BOB}\n\nNext message.")
    digest = thread.read_thread_text(unclosed)
    assert digest["rows"][0]["unclosed_fence"] is True
    assert digest["rows"][0]["end"] < digest["rows"][1]["start"] + 1

    digest = thread.read_thread_text(_thread(f"## [n](n) {ALICE}\n\nhello there, friend."))
    assert digest["rows"][0]["author"] == "Alice Example (alice)"
    assert "example.com" not in __import__("json").dumps(digest)


# -------------------------------------------------------------------------------------------------------
# §2.6 — ids from content only: an edit inside a slice renames that slice and no other.
# -------------------------------------------------------------------------------------------------------

#: §2.6's fixture and its "earlier message above it" twin, named because row 10's probe reads them too.
SLICE_IDS_BASE = _thread(f"## [p](p) {ALICE} 2025-01-01\n\nR1. First clause of the proposal.\n\n"
                         "R2. Second clause of the proposal.\n\nR3. Third clause of the proposal.")
SLICE_IDS_ABOVE = ("## [earlier](earlier) " + ALICE + " 2024-12-31\n\nAn earlier message in the same thread.\n\n"
                   + SLICE_IDS_BASE)


def test_slice_ids_are_fixed_by_content_only():
    """§2.6. An edit inside one slice changes that slice's id and no other; an edit above the proposal changes no id
    at all; the insertion of an identical slice shifts only the later copy's `n`. Three slices sharing one 8-hex value
    are numbered `-c<1>`, `-c<2>`, … in file order and id_collisions counts slices involved, not pairs.

    Mutation: hashing the whole file into the id — the reviewed formula — renames every id on the title edit.
    """
    text = SLICE_IDS_BASE
    base = thread.read_thread_text(text, proposal="p")
    assert len(base["slices"]) >= 3
    edited = text.replace("Second clause", "Second, edited clause")
    moved = thread.read_thread_text(edited, proposal="p")
    assert len(moved["slices"]) == len(base["slices"])
    same = [left["id"] == right["id"] for left, right in zip(base["slices"], moved["slices"])]
    assert same.count(False) == 1

    above = SLICE_IDS_ABOVE
    digest = thread.read_thread_text(above, proposal="p")
    assert [piece["id"] for piece in digest["slices"]] == [piece["id"] for piece in base["slices"]]

    duplicate = text.replace("R3. Third clause of the proposal.",
                             "R1. First clause of the proposal.\n\nR3. Third clause of the proposal.")
    digest = thread.read_thread_text(duplicate, proposal="p")
    assert [piece["id"] for piece in digest["slices"][:2]] == [piece["id"] for piece in base["slices"][:2]]
    copied = digest["slices"][3]
    assert copied["id"] == "S-" + hashlib.sha256(
        duplicate.encode("utf-8")[copied["start"]:copied["end"]] + b"\n1").hexdigest()[:8]
    assert copied["id"] != base["slices"][1]["id"]
    assert digest["slices"][4]["id"] == base["slices"][3]["id"]

    payload = b"aaaa\nbbbb\ncccc\ndddd\n"
    pieces = [{"start": at * 5, "end": at * 5 + 5} for at in range(4)]
    collide = {"aaaa\n": "deadbeef", "bbbb\n": "deadbeef", "cccc\n": "deadbeef", "dddd\n": "cafebabe"}
    original, thread._slice_hash = thread._slice_hash, lambda raw, _ordinal: collide[raw.decode("utf-8")]
    try:
        assert thread._slice_ids(pieces, payload, 0) == 3
    finally:
        thread._slice_hash = original
    assert [piece["id"] for piece in pieces] == \
           ["S-deadbeef-c<1>", "S-deadbeef-c<2>", "S-deadbeef-c<3>", "S-cafebabe"]
    assert len({piece["id"] for piece in pieces}) == 4


# -------------------------------------------------------------------------------------------------------
# §2.4's tier rule over the response's fourth list — the region's slice index.
# -------------------------------------------------------------------------------------------------------

#: §2.4/A1's fixture: one 3 MB proposal, ~1,500 slices, whose index alone would be ~275 KB of JSON.
HUGE_PROPOSAL = _thread(f"## [huge](huge) {ALICE} 2025-04-04\n\n" + "R1. " + "The engine reads one thread file "
                        "per call and never the whole tree. " * 64_000)


def test_the_slices_list_is_bounded_with_its_true_count():
    """§2.4's tier rule, applied to the one list an argument can make long. A 3 MB proposal is ~1,500 slices of
    ≤SLICE_MAX bytes each; returned whole, the index alone is over READ_CAP and the **whole digest** is refused — no
    rows, no page, nothing. So ``slices`` is capped like every other list: at most SLICES_MAX entries, whatever fits
    the shared AUX_CHARS budget, with ``slices_count`` carrying the true total and ``slices_omitted`` the difference.

    The region is still readable: the cap drops the index's tail, not the file, and the second bounded call reads any
    span the caller names (`slice={"start": n, "end": m}`).

    Mutation: returning the region's slices uncapped makes this call refuse with
    ``response exceeds READ_CAP: <n> characters`` and fails the first clause.
    """
    digest = thread.read_thread_text(HUGE_PROPOSAL, proposal="huge")
    assert digest["row_count"] == 1
    assert digest["slices_count"] > thread.SLICES_MAX
    assert len(digest["slices"]) <= thread.SLICES_MAX
    assert digest["slices_omitted"] == digest["slices_count"] - len(digest["slices"])
    assert digest["slices_count"] > 1_000
    assert len(json.dumps(digest)) <= thread.READ_CAP
    # the entries that are reported are the region's first, in file order, and the region still names every byte
    assert digest["slices"][0]["start"] == digest["region"]["start"]
    starts = [piece["start"] for piece in digest["slices"]]
    assert starts == sorted(starts)
    omitted = digest["slices_omitted"]
    assert thread.read_thread_slice(HUGE_PROPOSAL, "huge",
                                    {"start": digest["region"]["end"] - 60, "end": digest["region"]["end"]})["text"]


# -------------------------------------------------------------------------------------------------------
# §2.9/A4 — message_id_collisions counts the ids the rule had to disambiguate.
# -------------------------------------------------------------------------------------------------------

DUPLICATE_IDS = _thread(f"## [same](same) {ALICE}\n\nFirst words here.", f"## [same](same) {BOB}\n\nSecond words.")
STEPPED_IDS = _thread(f"## #3 pasted section {ALICE}\n\none.", f"## [b](b) {BOB}\n\ntwo.",
                      "## Carol Example <carol@example.com>\n\nthree.")
UNIQUE_IDS = _thread(f"## [a](a) {ALICE}\n\none.", f"## [b](b) {BOB}\n\ntwo.")


def test_message_id_collisions_counts_the_ids_the_rule_disambiguated():
    """§2.9/A4. Two messages carrying one literal id are both renamed and **both counted**; a synthetic ordinal that
    has to step past a literal id is counted; a file of unique ids reports 0.

    The page's sentence names the count for a collision that could not be resolved. The two-pass rule resolves every
    one — that is what the rule is for — so a count of *remaining* collisions can only ever be zero, and a field that
    is always zero is a claim that something is counted. This test pins the number that is real: the ids the rule had
    to step, which is the shape §2.9's F-B bullet describes ("the literal keeps its id and the synthetic one steps").

    Mutation: reporting a hardcoded 0 fails the first clause.
    """
    digest = thread.read_thread_text(DUPLICATE_IDS)
    assert [row["id"] for row in digest["rows"]] == ["same-1", "same-2"]
    assert digest["message_id_collisions"] == 2

    digest = thread.read_thread_text(STEPPED_IDS)
    assert [row["id"] for row in digest["rows"]] == ["#3", "b", "#4"]
    assert digest["message_id_collisions"] == 1

    digest = thread.read_thread_text(UNIQUE_IDS)
    assert [row["id"] for row in digest["rows"]] == ["a", "b"]
    assert digest["message_id_collisions"] == 0


# -------------------------------------------------------------------------------------------------------
# The break-verification table: every row is a textual patch over a module and a probe that must fail under it.
# The table in this module's docstring is ``render`` of the same rows, checked here, so the prose and the gate are
# one source.
# -------------------------------------------------------------------------------------------------------

#: §5 test 6(d)'s fixture, used by the test and by row 2's probe: the all-quoted child carries **no** depth-0 line
#: (clause (a) holds) and nests a `>> ` line no earlier message carries (clause (b) holds), so clause (c) is the only
#: thing between it and a refusal. A child that repeats the parent's own deeper line puts that line in the earlier
#: corpus, fails clause (b), and is neither refused nor reported — a fixture that cannot discriminate.
NESTED_QUOTE = (
    "## [parent](parent) {alice}\n\nparent body words, long enough to be repeated below\n\n"
    ">> inner words that appear nowhere else in this file at all\n\n"
    "## [child](child) {bob}\n\n"
    "> parent body words, long enough to be repeated below\n\n"
    ">> brand new words the child nests and no earlier message carries\n"
)


def _nested_quote() -> str:
    return NESTED_QUOTE.format(alice=ALICE, bob=BOB)


#: The fixtures the row probes read, keyed by the name each row declares. They are the **same objects** the tests
#: above use, which is the point: a fixture that goes inert fails the row's probe as well as the test's assertion.
PHASE_A_FIXTURES = {
    "quoted_proposal_paste": QUOTED_PASTE,
    "nested_quote": _nested_quote(),
    "repeat_control": REPEAT_CONTROL,
    "pasted_date_out": PASTED_DATE_OUT,
    "bare_nested": BARE_NESTED,
    "bare_flat": BARE_FLAT,
    "unquoted_twin": UNQUOTED,
    "quoted_twin": QUOTED_TWIN,
    "many_short": MANY_SHORT,
    "long_sentence": LONG_SENTENCE,
    "sentence_paragraph": SENTENCE_PARAGRAPH,
    "slice_ids_base": SLICE_IDS_BASE,
    "slice_ids_above": SLICE_IDS_ABOVE,
    "wide_first_line": WIDE_FIRST_LINE,
    "quoted_region": QUOTED_REGION,
    "marked_posting": _marked_posting(),
    "huge_proposal": HUGE_PROPOSAL,
    "duplicate_ids": DUPLICATE_IDS,
    "stepped_ids": STEPPED_IDS,
    "unique_ids": UNIQUE_IDS,
}

#: The table's rows: one source for the prose above and for the gate below.
MUTATIONS = PHASE_A_ROWS


def test_every_row_of_the_table_bites(tmp_path):
    """Fleet rule 16. Every row is applied as a textual patch, imported fresh and probed; the row must bite.

    A row "bites" when its probe **passes** on the module's own source and **fails** under the patch, with the
    exception the row claims. Anything else is a failed row, reported by name: a patch that no longer matches the
    source, a probe that does not pass on the healthy build (a fixture that has gone inert), a mutant that will not
    import, or a probe that still passes under the mutation.
    """
    verdicts = measure_all(MUTATIONS, tmp_path, PHASE_A_FIXTURES)
    missed = [f"{verdict.row.name}: {verdict.detail}" for verdict in verdicts if not verdict.bit]
    assert not missed, f"{len(missed)} of {len(verdicts)} rows do not bite:\n" + "\n".join(missed)


def test_the_table_in_the_docstring_is_the_rendered_rows():
    """The documentation is not a second copy: this module's table must be exactly ``render(MUTATIONS)``."""
    table = render(MUTATIONS)
    assert table.strip() in (__doc__ or ""), "the docstring table has drifted from the rows; paste:\n" + table
    assert len(MUTATIONS) == len({row.name for row in MUTATIONS}), "two rows share a name"
