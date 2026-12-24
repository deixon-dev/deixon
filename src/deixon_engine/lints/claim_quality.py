"""The claim quality floor: what counts as a vague English claim, and the per-session trend.

One home for the rule every reader shares. The TLA and Alloy ``CLAIM-VAGUE`` lints judge a
checked property's claim by it (``lints/tla.py``, ``lints/alloy.py``); the first-look report
measures claims with it (``survey/report.py``); the review sheet reads claim text with it
(``guard/jit.py``). Presence stays with the claim gate (``skeleton/tla.py require_claims``):
an empty claim is missing, not vague, and this module says nothing about one.

A present claim is vague when it is under the length floor, when it states no observable
(boilerplate), or when it restates the formula (token overlap with the property body past
the threshold). All three are synchronous text reads, cheap enough to run on every check.
"""

from __future__ import annotations

import re
from pathlib import Path

#: a claim needs at least this many words: one plain sentence stating what must hold.
MIN_CLAIM_WORDS = 4

#: past this fraction of the claim's content words appearing in the property body, the
#: claim restates the formula instead of stating what must hold in the reader's terms.
RESTATEMENT_THRESHOLD = 0.7

#: per-session aggregates kept for the trend line (``survey/report.py`` cache). A session is a
#: change of inputs: a rerun over unchanged check keys replaces the last session (``trend_inputs``).
MAX_TREND_SESSIONS = 20

_STOPWORDS = frozenset("""
    a an the is are was were be been being of in on at to for with by and or not no as
    it its this that these those every each all any when while once if then than so such
    from into over under whenever there their they them he she we you your our my can
    cannot may must will would should could do does did have has had having up out
    off only also just very more most other another both either neither between through
    during until about against within without along across behind beyond plus via per
    s t ve re ll d m
    """.split())

#: words that state no observable on their own: a claim with nothing outside them is boilerplate.
_BOILERPLATE_WORDS = frozenset("""
    works work working behaves behave behavior behaviour correct correctly correctness
    expected intended proper properly holds hold holding fine ok okay good well bugs bug
    free right true valid
    """.split())

#: boilerplate phrases, wherever they sit in the claim (normalised: lowercased, one space).
_BOILERPLATE_PHRASES = (
    "works correctly", "behaves correctly", "functions correctly",
    "works as expected", "behaves as expected", "works as intended",
    "behaves as intended", "is correct", "are correct", "no bugs", "bug free",
)


def words(text: str) -> list[str]:
    """Lowercased alphanumeric tokens (the ``lints/tla.py`` tokenisation)."""
    return re.findall(r"[a-z0-9]+", text.lower())


def content_words(text: str) -> list[str]:
    """``words`` minus stopwords: the claim's load-bearing vocabulary."""
    return [w for w in words(text) if w not in _STOPWORDS]


def _normalise(text: str) -> str:
    return " ".join(words(text))


def claim_above(lines: list[str], def_index: int, marker: str) -> str:
    """Prose in the comment block directly above ``lines[def_index]`` (tags don't count).

    The contiguous ``marker`` (``\\\\*`` in TLA+, ``--`` in Alloy) block ending on the line
    above the definition; a sentence past a blank line is detached and does not count, as
    the claim gate reads it (``skeleton/tla.py``).
    """
    block = []
    j = def_index - 1
    while j >= 0 and lines[j].strip().startswith(marker):
        text = lines[j].strip()[len(marker):].strip()
        if text and not text.startswith("@"):
            block.append(text)
        j -= 1
    return " ".join(reversed(block))


def restatement_score(claim: str, body: str, name: str = "") -> float:
    """The fraction of the claim's content words that appear in the property body.

    The property's own name tokens are excluded from the claim side: echoing the name is
    labelling, not restatement. 0.0 when the claim has no content outside the name.
    """
    content = set(content_words(claim)) - set(words(name))
    if not content:
        return 0.0
    return len(content & set(words(body))) / len(content)


def _is_boilerplate(claim: str) -> bool:
    content = content_words(claim)
    if content and all(w in _BOILERPLATE_WORDS for w in content):
        return True
    normal = f" {_normalise(claim)} "
    return any(f" {phrase} " in normal for phrase in _BOILERPLATE_PHRASES)


def vague_reasons(claim: str, body: str, name: str = "") -> list[str]:
    """Why ``claim`` (over the property ``name`` with formula ``body``) is vague, or [].

    An empty claim is missing, not vague: presence is the claim gate's refusal, so a blank
    reads clean here and never double-refuses.
    """
    if not claim.strip():
        return []
    reasons = []
    n = len(words(claim))
    if n < MIN_CLAIM_WORDS:
        reasons.append(f"only {n} words (fewer than {MIN_CLAIM_WORDS})")
    if _is_boilerplate(claim):
        reasons.append("states no observable (boilerplate)")
    score = restatement_score(claim, body, name)
    if score >= RESTATEMENT_THRESHOLD:
        reasons.append(f"restates the formula (token overlap {score:.2f} past {RESTATEMENT_THRESHOLD:.2f})")
    return reasons


def spec_indicators(spec: str | Path, cfg: str | Path) -> dict:
    """Per-spec claim indicators: each checked claim's length and restatement score, plus the
    spec's narrow-scope count. Unreadable or unparseable specs read empty, never raise."""
    from ..skeleton.tla import narrow_scope_count
    from ..tla.cfg import load_cfg
    from ..tla.text import read_module
    try:
        spec_text = Path(spec).read_text()
    except (OSError, UnicodeDecodeError):
        return {"claims": [], "narrow_scope": 0}
    narrow = narrow_scope_count(spec_text)
    try:
        names = [n for n in load_cfg(cfg).declared() if n != "TypeOK"]
        mod = read_module(spec_text)
    except Exception:  # noqa: BLE001 - unparseable specs are the lint's error
        return {"claims": [], "narrow_scope": narrow}
    lines = spec_text.splitlines()
    claims = []
    for name in names:
        d = mod.definition(name)
        if d is None:
            continue
        claim = claim_above(lines, d.line - 1, "\\*")
        if not claim:
            continue
        claims.append({"name": name, "words": len(words(claim)),
                       "restatement": round(restatement_score(claim, d.body, name), 3)})
    return {"claims": claims, "narrow_scope": narrow}


def session_aggregate(pairs: list[dict]) -> dict:
    """One session's claim indicators over per-spec ``pairs`` (each ``spec_indicators`` plus
    ``unrefuted``: the pair's unrefuted-obligation count, or None when its verdict is older
    than falsification counts or never ran)."""
    claims = [c for p in pairs for c in p.get("claims", [])]
    unrefuted = [p["unrefuted"] for p in pairs if p.get("unrefuted") is not None]
    return {
        "specs": len(pairs),
        "claims": len(claims),
        "mean_words": round(sum(c["words"] for c in claims) / len(claims), 1) if claims else None,
        "mean_restatement": round(sum(c["restatement"] for c in claims) / len(claims), 2) if claims else None,
        "unrefuted": sum(unrefuted),
        "unrefuted_known": len(unrefuted),
        "narrow_scope": sum(p.get("narrow_scope", 0) for p in pairs),
    }


def trend_inputs(keys: list[str | None]) -> str | None:
    """The input fingerprint a trend session is recorded under: a digest of the check keys
    (``survey/report.py check_key``) of the pairs it read. A run whose fingerprint equals the
    last session's changed no input, so it is a rerun, not a new session. None when any pair
    has no key (unreadable inputs): an unkeyed run is never taken for a rerun."""
    if not keys or any(k is None for k in keys):
        return None
    import hashlib
    return hashlib.sha256("\n".join(sorted(keys)).encode()).hexdigest()


def _unrefuted_of(session: dict):
    return session["unrefuted"] if session.get("unrefuted_known") else None


def trend_line(sessions: list[dict]) -> str:
    """One per-session trend line over ``sessions`` (oldest first).

    Each indicator reads first -> last with its direction; the verdict is declining when
    more indicators moved the bad way (shorter claims, higher restatement, more unrefuted,
    more narrow-scope) than the good way. An indicator unknown at either end reads n/a
    rather than zero: an unmeasured past is not a clean past.
    """
    if not sessions:
        return "claim quality: no sessions recorded"
    if len(sessions) == 1:
        s = sessions[0]
        fmt = lambda v: "n/a" if v is None else str(v)  # noqa: E731 - one display rule
        return ("claim quality (1 session): words/claim "
                f"{fmt(s.get('mean_words'))}, restatement {fmt(s.get('mean_restatement'))}, "
                f"unrefuted {fmt(_unrefuted_of(s))}, narrow-scope {s.get('narrow_scope', 0)} - baseline")
    first, last = sessions[0], sessions[-1]
    bad = good = 0

    def leg(label: str, a, b, bad_when: str) -> str:
        nonlocal bad, good
        if a is None or b is None:
            return f"{label} n/a"
        direction = "up" if b > a else "down" if b < a else "flat"
        if direction != "flat":
            if direction == bad_when:
                bad += 1
            else:
                good += 1
        return f"{label} {a} -> {b} {direction}"

    legs = [
        leg("words/claim", first.get("mean_words"), last.get("mean_words"), "down"),
        leg("restatement", first.get("mean_restatement"), last.get("mean_restatement"), "up"),
        leg("unrefuted", _unrefuted_of(first), _unrefuted_of(last), "up"),
        leg("narrow-scope", first.get("narrow_scope"), last.get("narrow_scope"), "up"),
    ]
    verdict = "declining" if bad > good else "improving" if good > bad else "steady"
    return f"claim quality over {len(sessions)} sessions: {', '.join(legs)} - {verdict}"
