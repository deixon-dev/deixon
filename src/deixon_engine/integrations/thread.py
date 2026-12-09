"""Messages, own text and slices of one markdown thread file (0.7.0 E7).

Phase A's three mechanisms: what a message *is* (the heading-shape rule and the quotation rule), what its own
words are, and the slices and ids. Phase B on top of them: the one record write with ``changed:``, the range read
(``slice=`` as an id or ``{start, end}``), and the ``repeats``/``later_same_words`` ranking. Every bound below is
stated with the field it holds.

The Unicode data version this build was verified against is ``PY_UNICODE_VERSION``: NFKC and ``casefold`` are
deterministic per Unicode version and have changed between versions, so ``next`` reports a mismatch rather than
letting two toolchains tokenise one file differently in silence.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from ..errors import Refusal
from .record import chosen, note_thread_sources, sha_text

#: Per-field bounds. Each is a limit on the response, never a promise about the input.
FIRST_LINE_MAX = 120
REJECT_TEXT_MAX = 280
REJECTS_MAX = 8
IDS_MAX = 16
SLICE_MAX = 2_000
SLICE_READ_MAX = 2_048
RUN_TOKENS = 8
THREAD_MAX = 16 * 1024 * 1024
ROWS_PER_PAGE = 200
PAGE_CHARS = 180_000
AUX_CHARS = 15_000
READ_CAP = 200_000
FIXED_MAX = 5_000
SUBS_MAX = 60
UNDEC_MAX = 100
#: The region's slice index. A slice is ≤SLICE_MAX bytes and THREAD_MAX admits 16 MB, so the index is the one list
#: whose input is unbounded by construction: a 3 MB region is 1,620 slices and ~382,000 characters of JSON, nearly
#: twice READ_CAP, and *whole-digest* refusal is what that costs without a cap. It joins the shared ``AUX_CHARS``
#: budget with its own count cap, and ``slices_count``/``slices_omitted`` say so.
SLICES_MAX = 100
OMITTED_MAX = 20
HEADING_MAX = 1_024
MIN_QUOTE_CHARS = 40

#: The Unicode data version this build was verified against; a different one is reported in ``next``.
PY_UNICODE_VERSION = "16.0.0"

#: The `rejected` vocabulary as token sequences; matched as a contiguous subsequence of one sentence.
REJECT_TERMS = (("reject",), ("will", "not"), ("won", "t"), ("not", "doing"),
                ("out", "of", "scope"), ("deferred",), ("dropped",))

_ID_SHAPED = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_CANDIDATE = re.compile(r"^(#{2,3})[ \t]+(\S.*)$")
_LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]*)\)")
_ID_TOKEN = re.compile(r"\bid:\s*([A-Za-z0-9][A-Za-z0-9._-]{0,63})")
_HASH_DIGITS = re.compile(r"(?<![\w#])#(\d+)\b")
_ADDRESS = re.compile(r"([A-Za-z][A-Za-z0-9 ._'\-]*?)\s*<([A-Za-z0-9._%+\-]+)@([A-Za-z0-9.\-]+\.[A-Za-z]{2,})>")
_ISO_DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_RFC_DATE = re.compile(r"\b((?:Mon|Tue|Wed|Thu|Fri|Sat|Sun),?\s+\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|"
                       r"Sep|Oct|Nov|Dec)\s+\d{4}(?:\s+\d{2}:\d{2}(?::\d{2})?\s*(?:[+-]\d{4}|UTC|GMT)?)?)")
_SENTENCE_END = re.compile(r"[.!?:](?=\s|$)\s*")
_REQ = re.compile(r"^\s*(?:[-*]\s+)?(?:\*\*)?((?:R|FR-?|NFR-?|C)\d+)(?:\*\*)?\s*[.:)]?\s+(\S.*)$")
_ATX = re.compile(r"^(#{1,4})\s+(.*)$")


def tokens(text: str) -> list[str]:
    """A token is a maximal run of alphanumeric code points after casefold; everything else separates."""
    out: list[str] = []
    current: list[str] = []
    for ch in unicodedata.normalize("NFKC", text).casefold():
        if ch.isalnum():
            current.append(ch)
        elif current:
            out.append("".join(current))
            current = []
    if current:
        out.append("".join(current))
    return out


def sentences(text: str) -> list[tuple[int, int]]:
    """Sentence spans in code points: at `.` `?` `!` `:` before whitespace or EOL, and at a blank line.

    A span carries no leading or trailing whitespace, so a reported `rejected` range holds its sentence verbatim.
    """
    breaks = [found.end() for found in _SENTENCE_END.finditer(text)]
    breaks += [found.start() for found in re.finditer(r"\n[ \t]*\n", text)]
    edges = sorted({0, *breaks, len(text)})
    spans = []
    for start, end in zip(edges, edges[1:]):
        while start < end and text[start] in " \t\r\n":
            start += 1
        while end > start and text[end - 1] in " \t\r\n":
            end -= 1
        if end > start:
            spans.append((start, end))
    return spans


def strip_markers(line: str) -> tuple[int, str]:
    """(depth, marker-stripped line). A tab in the leading whitespace ends the allowance, so depth 0."""
    index, depth, length = 0, 0, len(line)
    while index < length:
        spaces = 0
        while index < length and line[index] in " \t":
            if line[index] == "\t":
                return 0, line
            spaces += 1
            index += 1
            if spaces > 3:
                return 0, line
        if index < length and line[index] == ">":
            depth += 1
            index += 1
        else:
            break
    if depth:
        if index < length and line[index] == " ":
            index += 1
        return depth, line[index:]
    return 0, line


def _fence_open(stripped: str) -> tuple[str, int] | None:
    for ch in ("`", "~"):
        run = len(stripped) - len(stripped.lstrip(ch))
        if run >= 3:
            return ch, run
    return None


def _fence_closes(stripped: str, ch: str, run: int) -> bool:
    return len(stripped) - len(stripped.lstrip(ch)) >= run


@dataclass
class Mark:
    ident: str | None = None
    address: str | None = None
    date: str | None = None

    @property
    def strong(self) -> bool:
        return self.ident is not None or self.address is not None


def heading_marks(line: str) -> Mark:
    """Every mark one heading line carries: id-shaped link target, `id:` token, `#<digits>`, address, date."""
    mark = Mark()
    for target in _LINK.findall(line):
        if _ID_SHAPED.match(target[1]):
            mark.ident = target[1]
            break
    if mark.ident is None:
        found = _ID_TOKEN.search(line)
        mark.ident = found.group(1) if found else None
    if mark.ident is None:
        found = _HASH_DIGITS.search(line)
        mark.ident = "#" + found.group(1) if found else None
    found = _ADDRESS.search(line)
    if found:
        mark.address = found.group(1).strip()
    for pattern in (_ISO_DATE, _RFC_DATE):
        found = pattern.search(line)
        if found:
            mark.date = found.group(1)
            break
    return mark


def author_of(line: str) -> str | None:
    """The last `Name <local@domain>` as `Name (local)`: the domain is dropped and never printed."""
    found = _ADDRESS.findall(line)
    if not found:
        return None
    name, local, _domain = found[-1]
    return f"{name.strip()} ({local})"


def _date_in(lines: list["Line"]) -> str | None:
    for candidate in lines[:5]:
        for pattern in (_ISO_DATE, _RFC_DATE):
            found = pattern.search(candidate.stripped)
            if found:
                return found.group(1)
    return None


@dataclass
class Line:
    raw: str
    start: int
    end: int
    depth: int
    stripped: str

    @property
    def blank(self) -> bool:
        return not self.stripped.strip()


@dataclass
class Message:
    ordinal: int
    start: int
    end: int
    heading: "Line | None"
    depth: int
    mark: Mark
    ident: str = ""
    synthetic: bool = False
    author: str | None = None
    date: str | None = None
    lines: list[Line] = field(default_factory=list)
    own: list[Line] = field(default_factory=list)
    base: int = 0
    unclosed_fence: bool = False
    undecidable: bool = False
    disambiguated: bool = False


def _lines(text: str) -> list[Line]:
    out, position = [], 0
    for raw in text.splitlines(keepends=True):
        start = position
        position += len(raw.encode("utf-8"))
        depth, stripped = strip_markers(raw.rstrip("\r\n"))
        out.append(Line(raw=raw, start=start, end=position, depth=depth, stripped=stripped))
    return out


def _candidates(lines: list[Line]) -> list[tuple[Line, int, str]]:
    out = []
    for index, line in enumerate(lines):
        found = _CANDIDATE.match(line.stripped)
        if found:
            out.append((line, len(found.group(1)), found.group(2).strip(), index + 1))
    return out


def _nests(bare: list[tuple[Line, int, str, int]]) -> bool:
    """True when a bare candidate is followed by a deeper bare candidate before the next at its own depth."""
    for position, (_line, depth, _text, _number) in enumerate(bare):
        for _other, other_depth, _other_text, _other_number in bare[position + 1:]:
            if other_depth <= depth:
                break
            return True
    return False


class Budget:
    """One shared char budget for the response's list keys (``sub_headings``, ``undecidable``, ``slices``, ``omitted``).

    ``AUX_CHARS`` is counted as each entry is appended, across the lists together, so no list can starve the
    others unnoticed; the entry that would pass it stops its own list there. ``slices`` is in the same budget
    because the tier arithmetic ``PAGE_CHARS + AUX_CHARS + FIXED_MAX = READ_CAP`` has no room for a fourth tier:
    a separate slice budget would put the call cap back within reach, which is the shape §2.4 forbids.
    """

    __slots__ = ("left",)

    def __init__(self, total: int = AUX_CHARS):
        self.left = total

    def take(self, size: int) -> bool:
        """Reserve ``size`` characters for one entry: False (and nothing reserved) when they do not fit."""
        if size > self.left:
            return False
        self.left -= size
        return True


def _cap(entries: list[dict], maximum: int, budget: Budget | None = None) -> dict:
    """A capped list with its true count and its omitted figure; stops at ``maximum`` or at ``AUX_CHARS``.

    Entries are appended in the order handed in — file order for ``sub_headings`` and ``undecidable``, the order
    the inputs were offered for ``omitted`` — so the cap drops the tail and never reorders.
    """
    budget = Budget() if budget is None else budget
    kept: list[dict] = []
    for entry in entries:
        if len(kept) >= maximum:
            break
        if not budget.take(len(json.dumps(entry, separators=(",", ":"), ensure_ascii=False))):
            break
        kept.append(entry)
    return {"entries": kept, "count": len(entries), "omitted": len(entries) - len(kept)}


def omitted_entries(offered: list[tuple[str, str]], budget: Budget | None = None) -> dict:
    """``omitted`` in the order the inputs were offered: ``{path, reason}``, capped at ``OMITTED_MAX`` and ``AUX_CHARS``.

    The reader takes one path and one slice request, so a thread read offers at most two inputs and this cap cannot
    bind; it is applied anyway because the response key is the same one the sibling readers fill.
    """
    return _cap([{"path": path, "reason": reason} for path, reason in offered], OMITTED_MAX, budget)



def message_set(text: str, budget: Budget | None = None) -> tuple[list[Message], dict, str | None]:
    """The set the bytes fix, before any argument is read. Returns messages, capped sub_headings, heading_mark.

    ``budget`` is the response's shared list budget when one call builds several lists; alone, this takes a fresh one.
    """
    lines = _lines(text)
    candidates = _candidates(lines)
    if not candidates:
        raise Refusal("no message headings")
    marks = [heading_marks(heading) if len(line.raw.strip().encode("utf-8")) <= HEADING_MAX else Mark()
             for line, _depth, heading, _number in candidates]
    strong = any(mark.strong for mark in marks)
    weak = any(mark.date is not None for mark in marks)
    if not strong and not weak:
        bare = [item for item, mark in zip(candidates, marks) if not mark.strong]
        if not _nests(bare):
            listed = ", ".join(str(item[3]) for item in bare)
            raise Refusal(f"no message heading carries an id, address or date (candidates at lines {listed})")
        whole = Message(ordinal=1, start=0, end=len(text.encode("utf-8")), heading=None, depth=0, mark=Mark())
        whole.lines = lines
        whole.synthetic = True
        whole.ident = "#1"
        _own_text(whole, [])
        subs = _cap([{"line": number, "depth": depth, "text": heading[:FIRST_LINE_MAX]}
                     for _line, depth, heading, number in candidates], SUBS_MAX, budget)
        return [whole], subs, None
    tier = "strong" if strong else "weak"
    starts, bare = [], []
    for item, mark in zip(candidates, marks):
        header_shaped = mark.strong if tier == "strong" else mark.date is not None
        if header_shaped:
            starts.append((*item, mark))
        elif not mark.strong:
            bare.append(item)
    if not starts:
        raise Refusal("no message headings")
    levels = {depth: sum(1 for start in starts if start[1] == depth) for depth in (2, 3)}
    if levels[2] and levels[3]:
        raise Refusal(f"mixed message levels: {levels[2]} at the depth-2 level, {levels[3]} at the depth-3 level")
    messages: list[Message] = []
    for ordinal, (line, depth, _heading, _number, mark) in enumerate(starts, start=1):
        messages.append(Message(ordinal=ordinal, start=line.start, end=0, heading=line, depth=depth, mark=mark,
                                author=author_of(line.stripped), date=mark.date))
    for position, message in enumerate(messages):
        message.end = messages[position + 1].start if position + 1 < len(messages) \
            else len(text.encode("utf-8"))
        message.lines = [line for line in lines if message.heading.end <= line.start < message.end]
        message.date = message.date or _date_in(message.lines)
    subs = _cap([{"line": number, "depth": depth, "text": heading[:FIRST_LINE_MAX]}
                 for _line, depth, heading, number in bare], SUBS_MAX, budget)
    _assign_ids(messages)
    for position, message in enumerate(messages):
        _own_text(message, messages[:position])
    return messages, subs, ("date" if tier == "weak" else
                             ("id" if any(message.mark.ident for message in messages) else "address"))


def _assign_ids(messages: list[Message]) -> None:
    """Two passes over the whole file's literal ids, then the synthetic ordinals from the same set.

    Every id the rule has to step is flagged ``disambiguated``, and that flag is what ``message_id_collisions``
    counts (§2.9, A4). The two passes guarantee no collision survives, so a count of a *remaining* collision could
    never be anything but zero; the field reports the ones the rule resolved instead — the literal ids that were
    equal, and the synthetic ordinals that had to skip past a literal (§2.9's ``#3`` case).
    """
    literals = [message.mark.ident for message in messages if message.mark.ident]
    taken, assigned = set(literals), set()
    for message in messages:
        base = message.mark.ident
        if base is None:
            message.synthetic = True
            continue
        if literals.count(base) == 1 and base not in assigned:
            message.ident = base
            assigned.add(base)
            continue
        step = 1
        while f"{base}-{step}" in taken or f"{base}-{step}" in assigned:
            step += 1
        message.ident = f"{base}-{step}"
        message.disambiguated = True
        assigned.add(message.ident)
    highest = len(messages)
    for message in messages:
        if not message.synthetic:
            continue
        ordinal = message.ordinal
        if f"#{ordinal}" in taken or f"#{ordinal}" in assigned:
            message.disambiguated = True
        while f"#{ordinal}" in taken or f"#{ordinal}" in assigned:
            ordinal = highest + 1
            highest = ordinal
        message.ident = f"#{ordinal}"
        assigned.add(message.ident)


def _normalise(line: str) -> str:
    return re.sub(r"[ \t]+", " ", line).rstrip(" ").rstrip("\r\n")


def _body_lines(message: Message) -> tuple[list[Line], bool]:
    """Body lines, every fenced line at the opening depth, and whether a fence never closed inside the message."""
    out: list[Line] = []
    fence: tuple[str, int, int] | None = None
    for line in message.lines:
        _depth, stripped = strip_markers(line.raw.rstrip("\r\n"))
        if fence is not None:
            out.append(Line(raw=line.raw, start=line.start, end=line.end, depth=fence[2], stripped=stripped))
            if _fence_closes(stripped, fence[0], fence[1]):
                fence = None
            continue
        opened = _fence_open(stripped)
        if opened:
            fence = (opened[0], opened[1], line.depth)
        out.append(line)
    return out, fence is not None


def _own_text(message: Message, earlier: list[Message]) -> None:
    """Depth nominates the base-depth lines; a quotation test on content decides which of them are not own text."""
    body, message.unclosed_fence = _body_lines(message)
    nonblank = [line for line in body if not line.blank]
    message.base = min((line.depth for line in nonblank), default=0)
    base = [line for line in nonblank if line.depth == message.base]
    corpus: list[str] = []
    for other in earlier:
        other_body, _fence = _body_lines(other)
        corpus.extend(_normalise(line.stripped) for line in other_body if not line.blank)
    quoted = _quotation_runs(base, corpus)
    message.own = [line for index, line in enumerate(base) if index not in quoted]
    _mark_undecidable(message, corpus)


def _quotation_runs(base: list[Line], corpus: list[str]) -> set[int]:
    """Indices of the maximal whole-line runs whose joined text reaches MIN_QUOTE_CHARS."""
    if not base or not corpus:
        return set()
    keys = [_normalise(line.stripped) for line in base]
    starts: dict[str, list[int]] = {}
    for position, text in enumerate(corpus):
        starts.setdefault(text, []).append(position)
    memo: dict[tuple[int, int], int] = {}

    def run_length(here: int, there: int) -> int:
        if (here, there) in memo:
            return memo[(here, there)]
        length = 0
        while here + length < len(keys) and there + length < len(corpus) \
                and keys[here + length] == corpus[there + length]:
            length += 1
        for step in range(length + 1):
            memo[(here + step, there + step)] = length - step
        return length

    quoted: set[int] = set()
    index = 0
    while index < len(keys):
        best = max((run_length(index, there) for there in starts.get(keys[index], ())), default=0)
        if best and len(" ".join(keys[index:index + best])) >= MIN_QUOTE_CHARS:
            quoted.update(range(index, index + best))
            index += best
        else:
            index += 1
    return quoted


def _mark_undecidable(message: Message, corpus: list[str]) -> None:
    """Clauses (a) and (b), evaluated only for a message the content rule left with own text, i.e. clause (c)."""
    if not message.own:
        return
    nonblank = [line for line in message.lines if not line.blank]
    if any(line.depth == 0 for line in nonblank):
        return
    known = set(corpus)
    deeper = [line for line in nonblank if line.depth > message.base]
    message.undecidable = any(_normalise(line.stripped) not in known for line in deeper)


# ---------------------------------------------------------------------------------------------------------
# The ranking: repeats and later_same_words, 8-token containment over own text on both sides.
# ---------------------------------------------------------------------------------------------------------

def _own_tokens(message: Message) -> list[str]:
    """One message's own tokens, in file order: own text only, so a quoted parent is never the quote's words."""
    flat: list[str] = []
    for line in message.own:
        flat.extend(tokens(line.stripped))
    return flat


def repeat_ranking(messages: list[Message]) -> dict[str, tuple[list[str], list[str]]]:
    """Per message id: (``repeats``, ``later_same_words``), each list in file order.

    A run is ``RUN_TOKENS`` consecutive tokens of a message's own text; a match is that tuple at consecutive
    positions in another message's own text — **own text on both sides**, so a rejection a commenter quotes is
    never the commenter's position. ``repeats`` names the messages at a **lower** byte offset whose own text
    contains a run of this message's, ``later_same_words`` the ones at a higher offset. File position is the only
    order; a date orders nothing.
    """
    runs: list[set[tuple[str, ...]]] = []
    for message in messages:
        flat = _own_tokens(message)
        runs.append({tuple(flat[at:at + RUN_TOKENS]) for at in range(len(flat) - RUN_TOKENS + 1)})
    holders: dict[tuple[str, ...], set[int]] = {}
    for index, own in enumerate(runs):
        for run in own:
            holders.setdefault(run, set()).add(index)
    out: dict[str, tuple[list[str], list[str]]] = {}
    for index, message in enumerate(messages):
        earlier: set[int] = set()
        later: set[int] = set()
        for run in runs[index]:
            for other in holders[run]:
                if other != index:
                    (earlier if messages[other].start < message.start else later).add(other)
        out[message.ident] = ([messages[at].ident for at in sorted(earlier)],
                              [messages[at].ident for at in sorted(later)])
    return out


# ---------------------------------------------------------------------------------------------------------
# Slices: tile the region byte-for-byte, cut by headings, numbered clauses, then paragraph/sentence ends.
# ---------------------------------------------------------------------------------------------------------

def _byte_length(text: str) -> int:
    return len(text.encode("utf-8"))


def _code_points_at_bytes(text: str, limit: int) -> int:
    total = 0
    for index, ch in enumerate(text):
        total += len(ch.encode("utf-8"))
        if total > limit:
            return index
    return len(text)


def _cut(section: str) -> list[tuple[int, int, bool, bool]]:
    """Pieces of ≤SLICE_MAX bytes: at a paragraph end, then a sentence end, then a word, then a code point."""
    out: list[tuple[int, int, bool, bool]] = []
    position = 0
    while position < len(section):
        rest = section[position:]
        if _byte_length(rest) <= SLICE_MAX:
            out.append((position, len(section), False, False))
            break
        body = rest[:_code_points_at_bytes(rest, SLICE_MAX)]
        cut, mid_sentence, mid_word = len(body), True, True
        paragraph = body.rfind("\n\n")
        ends = list(_SENTENCE_END.finditer(body))
        if paragraph > 0:
            cut, mid_sentence, mid_word = paragraph + 2, False, False
        elif ends:
            cut, mid_sentence, mid_word = ends[-1].end(), False, False
        else:
            word = max(body.rfind(" "), body.rfind("\n"), body.rfind("\t"))
            if word > 0:
                cut, mid_word = word + 1, False
        out.append((position, position + cut, mid_sentence, mid_word))
        position += cut
    return out


def _sections(region: str, root_path: list[str]) -> list[tuple[int, int, list[str]]]:
    boundaries: list[int] = []
    paths: dict[int, list[str]] = {}
    stack: list[tuple[int, str]] = []
    position = 0
    for raw in region.splitlines(keepends=True):
        stripped = strip_markers(raw.rstrip("\r\n"))[1]
        found = _ATX.match(stripped)
        if found:
            depth = len(found.group(1))
            stack = [(level, text) for level, text in stack if level < depth] + [(depth, found.group(2).strip())]
            paths[position] = [text for _level, text in stack]
            boundaries.append(position)
        elif _REQ.match(stripped):
            paths.setdefault(position, [text for _level, text in stack] or root_path)
            boundaries.append(position)
        position += len(raw.encode("utf-8"))
    edges = [0] + [edge for edge in boundaries if edge > 0] + [len(region.encode("utf-8"))]
    out = []
    for start, end in zip(edges, edges[1:]):
        if end > start:
            out.append((start, end, paths.get(start) or root_path))
    return out


def slice_region(region: str, region_start: int, root_path: list[str]) -> list[dict]:
    """The region's slices, each keeping its byte range and its heading path; they tile the region exactly."""
    payload = region.encode("utf-8")
    pieces: list[dict] = []
    for start, end, heading_path in _sections(region, root_path):
        section = payload[start:end].decode("utf-8", "replace")
        for offset, stop, mid_sentence, mid_word in _cut(section):
            head = _byte_length(section[:offset])
            tail = _byte_length(section[:stop])
            pieces.append({"start": region_start + start + head, "end": region_start + start + tail,
                           "heading_path": heading_path, "cut_mid_sentence": mid_sentence,
                           "cut_mid_word": mid_word})
    _slice_ids(pieces, payload, region_start)
    return pieces


def _slice_hash(raw: bytes, ordinal: int) -> str:
    return hashlib.sha256(raw + b"\n" + str(ordinal).encode()).hexdigest()[:8]


def _slice_ids(pieces: list[dict], payload: bytes, region_start: int) -> int:
    """§2.6: `S-` + first 8 hex of sha256(raw bytes + b"\\n" + n); colliding ids get `-c<ordinal>`.

    ``n`` counts earlier slices of the region whose bytes are identical, so an inserted duplicate shifts the later
    copy and no other id. A collision group numbers its slices in file order and ``id_collisions`` counts slices
    involved, not pairs.
    """
    seen: dict[bytes, int] = {}
    for piece in pieces:
        raw = payload[piece["start"] - region_start:piece["end"] - region_start]
        count = seen.get(raw, 0)
        seen[raw] = count + 1
        piece["id"] = "S-" + _slice_hash(raw, count)
    groups: dict[str, list[dict]] = {}
    for piece in pieces:
        groups.setdefault(piece["id"], []).append(piece)
    involved = 0
    for group in groups.values():
        if len(group) < 2:
            continue
        for ordinal, piece in enumerate(group, start=1):
            piece["id"] = f"{piece['id']}-c<{ordinal}>"
        involved += len(group)
    return involved


# ---------------------------------------------------------------------------------------------------------
# Rows and the bounded response.
# ---------------------------------------------------------------------------------------------------------

def _first_own_line(message: Message) -> tuple[str | None, bool]:
    """The first own line verbatim, cut at a code-point boundary with no ellipsis, so it stays a verbatim prefix."""
    if not message.own:
        return None, False
    text = message.own[0].stripped.strip()
    return text[:FIRST_LINE_MAX], len(text) > FIRST_LINE_MAX


def _contains(flat: list[str], term: tuple[str, ...]) -> bool:
    width = len(term)
    return any(tuple(flat[at:at + width]) == term for at in range(len(flat) - width + 1))


def _rejected(message: Message) -> tuple[list[dict], int]:
    """Sentences of own text matching the one fixed vocabulary, each verbatim with its own byte range."""
    entries: list[dict] = []
    for line in message.own:
        stripped = line.stripped
        prefix = _byte_length(line.raw.rstrip("\r\n")) - _byte_length(stripped)
        for start, end in sentences(stripped):
            sentence = stripped[start:end].strip()
            if not sentence or not any(_contains(tokens(sentence), term) for term in REJECT_TERMS):
                continue
            entries.append({"text": sentence[:REJECT_TEXT_MAX], "truncated": len(sentence) > REJECT_TEXT_MAX,
                            "start": line.start + prefix + _byte_length(stripped[:start]),
                            "end": line.start + prefix + _byte_length(stripped[:end])})
    return entries[:REJECTS_MAX], max(0, len(entries) - REJECTS_MAX)


def row_of(message: Message, slice_ids: dict[str, list[str]],
           ranking: dict[str, tuple[list[str], list[str]]] | None = None) -> dict:
    first, cut = _first_own_line(message)
    rejected, omitted = _rejected(message)
    ids = slice_ids.get(message.ident, [])
    repeats, later = (ranking or {}).get(message.ident, ([], []))
    row = {"id": message.ident, "synthetic": message.synthetic, "date": message.date, "author": message.author,
           "start": message.start, "end": message.end,
           "own_text": sum(len(line.stripped) for line in message.own),
           "first_own_line": first, "truncated": cut,
           "slice_ids": ids[:IDS_MAX], "slice_ids_count": len(ids),
           "repeats": repeats[:IDS_MAX], "repeats_count": len(repeats),
           "later_same_words": later[:IDS_MAX], "later_same_words_count": len(later),
           "rejected": rejected, "rejected_count": len(rejected) + omitted, "rejected_omitted": omitted}
    if message.unclosed_fence:
        row["unclosed_fence"] = True
    return row


def _paginate(rows: list[dict], page: int) -> tuple[list[dict], int, bool]:
    """Rows appended in file order until the next row would take the page past PAGE_CHARS or past ROWS_PER_PAGE."""
    pages: list[list[dict]] = [[]]
    used = 0
    truncated = False
    for row in rows:
        size = len(json.dumps(row, separators=(",", ":"), ensure_ascii=False))
        if pages[-1] and (len(pages[-1]) >= ROWS_PER_PAGE or used + size > PAGE_CHARS):
            truncated = truncated or used + size > PAGE_CHARS
            pages.append([])
            used = 0
        pages[-1].append(row)
        used += size
    if page < 1 or page > len(pages):
        raise Refusal(f"page: {page} outside the file's {len(pages)} page(s)")
    return pages[page - 1], len(pages), truncated


def guard(response: dict) -> None:
    """The call tier: PAGE_CHARS + AUX_CHARS + FIXED_MAX ≤ READ_CAP, and a body over it is refused by name.

    The five list keys are excluded from ``fixed`` because each is capped by its own ``*_MAX`` and by the shared
    ``AUX_CHARS`` budget; everything else — the scalars, the region, the refusal text — is what ``FIXED_MAX`` holds.
    """
    fixed = {key: value for key, value in response.items()
             if key not in ("rows", "slices", "sub_headings", "undecidable", "omitted")}
    fixed_size = len(json.dumps(fixed, separators=(",", ":"), ensure_ascii=False))
    if fixed_size > FIXED_MAX:
        raise Refusal(f"response exceeds FIXED_MAX: {fixed_size} characters")
    size = len(json.dumps(response, separators=(",", ":"), ensure_ascii=False))
    if size > READ_CAP:
        raise Refusal(f"response exceeds READ_CAP: {size} characters")


def thread_index(text: str, proposal: str | None = None, page: int = 1) -> dict:
    """The digest: the message set, own text, the ranking, the slices, and every bound it holds.

    Every key here is a function of the bytes and the arguments and nothing else — no clock, no mtime, no record, so
    the **body** of two calls on an unchanged file is byte-identical. The caller that writes the record adds
    ``changed`` and ``path``, and those two are where a response can differ between two otherwise equal calls.

    No list in the response is unbounded, ``slices`` included: the region's slice index is the one list an argument
    can make long (a 3 MB proposal is 1,620 slices), so it is capped at ``SLICES_MAX`` and by the shared
    ``AUX_CHARS`` budget like the other three, with ``slices_count`` and ``slices_omitted`` carrying the arithmetic.
    A capped index loses no bytes: the region's range and the second bounded call still read every slice it does not
    name.
    """
    payload = text.encode("utf-8")
    budget = Budget()
    if len(payload) > THREAD_MAX:
        omitted = omitted_entries([("thread", f"{len(payload)} bytes is over THREAD_MAX")], budget)
        response = {"rows": [], "messages": 0, "row_count": 0, "page": 1, "pages": 1, "page_truncated": False,
                    "heading_mark": None, "region": None, "slices": [],
                    "slices_count": 0, "slices_omitted": 0,
                    "sub_headings": [], "sub_headings_count": 0, "sub_headings_omitted": 0,
                    "undecidable": [], "undecidable_count": 0, "undecidable_omitted": 0,
                    "no_own_text": 0, "unsliced": 0, "cut_mid_sentence": 0, "cut_mid_word": 0,
                    "id_collisions": 0, "message_id_collisions": 0,
                    "omitted": omitted["entries"], "omitted_count": omitted["count"],
                    "omitted_dropped": omitted["omitted"], "next": _next_sentence()}
        guard(response)
        return response
    messages, subs, heading_mark = message_set(text, budget)
    pieces: list[dict] = []
    region = None
    by_message: dict[str, list[str]] = {}
    id_collisions = 0
    if proposal is not None:
        region, pieces = region_slices(payload, messages, proposal)[::2]
        id_collisions = sum(1 for piece in pieces if "-c<" in piece["id"])
        for piece in pieces:
            for message in messages:
                if message.start <= piece["start"] < message.end:
                    by_message.setdefault(message.ident, []).append(piece["id"])
                    break
    # the region's index is capped before ``undecidable`` because it is the answer the caller named: the counts
    # beside both lists are what keeps either cap from being silent
    sliced = _cap(pieces, SLICES_MAX, budget)
    ranking = repeat_ranking(messages)
    rows = [row_of(message, by_message, ranking) for message in messages if not message.undecidable]
    page_rows, pages, page_truncated = _paginate(rows, page)
    undecidable = _cap([{"id": message.ident, "start": message.start, "end": message.end}
                        for message in messages if message.undecidable], UNDEC_MAX, budget)
    omitted = {"entries": [], "count": 0, "omitted": 0}
    response = {"rows": page_rows, "messages": len(messages), "row_count": len(rows), "page": page,
                "pages": pages, "page_truncated": page_truncated, "region": region,
                "heading_mark": heading_mark,
                "sub_headings": subs["entries"], "sub_headings_count": subs["count"],
                "sub_headings_omitted": subs["omitted"],
                "undecidable": undecidable["entries"], "undecidable_count": undecidable["count"],
                "undecidable_omitted": undecidable["omitted"],
                "no_own_text": sum(1 for message in messages if not message.own),
                "unsliced": sum(1 for message in messages if not by_message.get(message.ident)),
                "cut_mid_sentence": sum(1 for piece in pieces if piece["cut_mid_sentence"]),
                "cut_mid_word": sum(1 for piece in pieces if piece["cut_mid_word"]),
                "id_collisions": id_collisions,
                "message_id_collisions": sum(1 for message in messages if message.disambiguated),
                "slices": sliced["entries"], "slices_count": sliced["count"],
                "slices_omitted": sliced["omitted"],
                "omitted": omitted["entries"], "omitted_count": omitted["count"],
                "omitted_dropped": omitted["omitted"], "next": _next_sentence()}
    guard(response)
    return response


def region_slices(payload: bytes, messages: list[Message], proposal: str) -> tuple[dict, Message, list[dict]]:
    """The proposal's region and its slices: the id selects one message out of the set the bytes fixed (§2.2).

    Refused for an id in no message, with the file's ids listed, and for an id the content rule refused — a region
    whose own text is undecided has no decided boundary rules to run.
    """
    chosen = next((message for message in messages if message.ident == proposal), None)
    if chosen is None:
        raise Refusal(f"proposal: no message {proposal} (ids: {', '.join(message.ident for message in messages)})")
    if chosen.undecidable:
        raise Refusal(f"proposal: message {chosen.ident} is undecidable")
    region = {"message_id": chosen.ident, "start": chosen.start, "end": chosen.end}
    region_text = payload[chosen.start:chosen.end].decode("utf-8", "replace")
    return region, chosen, slice_region(region_text, chosen.start, [chosen.ident])


def _next_sentence(slice_read: bool = False) -> str:
    if slice_read:
        sentence = ("Put this text in the requirements document under 'Source: thread <file>#<message-id> <slice-id>' "
                    "and never copy a requirement sentence back into the thread.")
    else:
        sentence = ("Read one slice with slice=<id> before numbering; cite 'Source: thread <file>#<message-id> "
                    "<slice-id>' and never copy a requirement sentence back into the thread.")
    running = unicodedata.unidata_version
    if running != PY_UNICODE_VERSION:
        sentence += f" (Unicode data version {running} differs from this build's {PY_UNICODE_VERSION}: tokens may differ.)"
    return sentence


# ---------------------------------------------------------------------------------------------------------
# The read: one file's bytes decoded once, the record written under its seam, and the second bounded call.
# ---------------------------------------------------------------------------------------------------------

class ThreadRefused(Refusal):
    """The person has not chosen thread reading, so the reader refuses before reading anything."""


def require_choice(root: str | Path) -> None:
    """Refuse before any thread is read: the person's yes comes first (``set_integration(name='thread')``)."""
    from .record import THREAD_OFFER
    if not chosen(root, "thread"):
        raise ThreadRefused(THREAD_OFFER)


def decode_thread(raw: bytes, path: str) -> str:
    """The file's text, decoded **once** with ``errors="strict"``: a range window is then a slice of its code points.

    The sibling readers replace an undecodable byte (``egm.py:170``), which would put U+FFFD at every range
    boundary and let two implementations recover different text from one file. A thread that is not UTF-8 is
    refused by name instead, because no window of it could be quoted verbatim.
    """
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Refusal(f"thread {path} is not valid UTF-8 ({exc.reason} at byte {exc.start}): no window of it can be "
                       f"quoted verbatim") from exc


def read_thread_bytes(root: str | Path, path: str) -> tuple[str, bytes, str]:
    """(relative path, the file's raw bytes, its text): the file is read **once**, for the digest and the record."""
    target = thread_path(root, path)
    rel = str(target.relative_to(Path(root).resolve()))
    try:
        raw = target.read_bytes()
    except OSError as exc:
        raise Refusal(f"cannot read thread {path}: {exc}")
    return rel, raw, decode_thread(raw, path)


def _lead(at: int, raw: bytes) -> int:
    """The next UTF-8 lead byte at or after ``at``: a window never begins inside a character."""
    while at < len(raw) and raw[at] & 0xC0 == 0x80:
        at += 1
    return at


def _boundary(at: int, raw: bytes) -> int:
    """The last UTF-8 lead byte at or before ``at``: a window never ends inside a character."""
    while 0 < at < len(raw) and raw[at] & 0xC0 == 0x80:
        at -= 1
    return at


def range_request(request) -> tuple[int, int]:
    """``{"start": n, "end": m}`` as a pair, refused by name when it is not one."""
    if isinstance(request, dict):
        start, end = request.get("start"), request.get("end")
    elif isinstance(request, (list, tuple)) and len(request) == 2:
        start, end = request
    else:
        raise Refusal(f"range: {request!r} is not {{'start': n, 'end': m}}")
    if not isinstance(start, int) or not isinstance(end, int) or isinstance(start, bool) or isinstance(end, bool):
        raise Refusal(f"range: {request!r} does not carry two integer byte offsets")
    if start < 0 or end < 0:
        raise Refusal(f"range: outside the file ({start}..{end})")
    if end < start:
        raise Refusal(f"range: start {start} is after end {end}")
    return start, end


def read_range(raw: bytes, request) -> dict:
    """One ≤SLICE_READ_MAX-byte window of the file's bytes as text, cut on the file's code-point boundaries.

    One boundary refuses and the other clamps: a window that does not begin inside the file is **refused**
    (``range: outside the file``), and a window whose ``end`` runs past the file is **clamped** to its length with
    ``truncated: true``. A window longer than SLICE_READ_MAX returns its first SLICE_READ_MAX bytes with
    ``next_range``, so a caller concatenates the pieces in order and never guesses a stride.
    """
    start, end = request if isinstance(request, tuple) else range_request(request)
    length = len(raw)
    if start > length:
        raise Refusal(f"range: outside the file ({start}..{end} of {length} bytes)")
    clamped = end > length
    end = min(end, length)
    start = _lead(start, raw)                    # a window never begins inside a character ...
    end = _lead(end, raw)                        # ... and the character it ends inside comes with it
    truncated = clamped
    window_end = end
    if end - start > SLICE_READ_MAX:
        window_end = _boundary(start + SLICE_READ_MAX, raw)   # ≤ SLICE_READ_MAX bytes, cut on a code-point boundary
        window_end = window_end if window_end > start else end
        truncated = True
    out = {"start": start, "end": window_end, "bytes": window_end - start,
           "text": raw[start:window_end].decode("utf-8", "strict"), "truncated": truncated,
           "next_range": ({"start": window_end, "end": end} if window_end < end else None)}
    return out


def read_thread_slice(text: str, proposal: str | None, request) -> dict:
    """The second bounded call: one already-computed slice by id, or a byte range of the file.

    An id names a slice of the ``proposal``'s region, so an id without ``proposal=`` has nothing to name and is
    refused by name. Both forms return the file's text on the span, never a re-decoded copy.
    """
    payload = text.encode("utf-8")
    if isinstance(request, str):
        if proposal is None:
            raise Refusal(f"slice: {request!r} is a slice id, which needs proposal= (a slice is a span of that "
                           f"message's region)")
        messages, _subs, _mark = message_set(text)
        _region, pieces = region_slices(payload, messages, proposal)[::2]
        piece = next((candidate for candidate in pieces if candidate["id"] == request), None)
        if piece is None:
            raise Refusal(f"slice: no slice {request} in message {proposal} "
                           f"(ids: {', '.join(candidate['id'] for candidate in pieces)})")
        out = {"id": piece["id"], "start": piece["start"], "end": piece["end"],
               "bytes": piece["end"] - piece["start"], "heading_path": piece["heading_path"],
               "cut_mid_sentence": piece["cut_mid_sentence"], "cut_mid_word": piece["cut_mid_word"],
               "text": payload[piece["start"]:piece["end"]].decode("utf-8", "replace"), "truncated": False,
               "next_range": None}
    else:
        start, end = range_request(request)
        out = read_range(payload, (start, end))
    return out


def read_thread_source(root: str | Path, path: str, proposal: str | None = None, slice=None,
                        page: int = 1) -> dict:
    """One markdown thread file as a ledger of citations, or one slice or byte range of it.

    The file is read once, decoded once, and its hash is recorded under ``thread_sources`` in the same locked
    read-modify-write every writer of ``.deixon/integrations.yaml`` uses. ``changed`` reports the entry as the flow
    found it — ``null`` with no entry, ``false`` when the hash equals the file's, ``true`` when it differs — and
    the response body is byte-identical between two calls on an unchanged file.

    **A read that refuses records nothing** (the review's A2): the digest is built, and its body is put through the
    call tier, *before* the hash is written; only a response that is returned reaches the record. The sibling
    readers have always recorded only what they returned, and ``changed: false`` on a file whose digest was refused
    would describe a read the caller never received.
    """
    require_choice(root)
    rel, _raw, text = read_thread_bytes(root, path)
    if slice is not None:
        body = read_thread_slice(text, proposal, slice)
        body["next"] = _next_sentence(slice_read=True)
    else:
        body = thread_index(text, proposal=proposal, page=page)
    out = {"path": rel, "changed": None, **body}
    guard(out)                       # a refused response writes nothing: the record is written below, not above
    found = note_thread_sources(root, {rel: sha_text(text)})
    out["changed"] = found.get(rel)
    guard(out)                       # ``changed`` is one boolean, so this cannot be the call that refuses
    return out


def read_thread_text(text: str, proposal: str | None = None, page: int = 1) -> dict:
    """The digest of one thread's decoded text, with no file and no record: ``changed`` reads ``null``.

    Used where a caller already holds the text (a fixture, a test) and where nothing may be written. The file form
    with its record write is ``read_thread_source``.
    """
    return {"changed": None, **thread_index(text, proposal=proposal, page=page)}


def thread_path(root: str | Path, path: str) -> Path:
    """The one file a call reads, refused when it is outside the root or absent."""
    base = Path(root).resolve()
    target = (base / path).resolve()
    if base not in target.parents or not target.is_file():
        raise Refusal(f"no thread file at {path} inside {root}")
    return target
