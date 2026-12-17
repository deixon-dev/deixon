"""Caller-owned screening judgments: contracts without moves.

Four narrow judgments the first-look flow needs — screening one proposal,
second-reading a falsified verdict, triaging one dud-marker, and deciding
whether a stated contract claim is worth a candidate property — each as a fixed
prompt version, a JSON output schema, and validation versioned as one (the
judge plan's versioning rule: a change that could flip a verdict MUST bump the
contract; new contracts start unknown to the calibration table and answer
flagged until measurement rows land).

Code-side only: these define, build and check the calls. No caller is migrated
— the agent still screens, re-reads and triages through the skills. Moving a
step onto the judge needs the stage-3 measurement first (judge-backends-plan
§10/§11); denim measures from these contracts. Reading comparison and finding
triage live in ``review_contracts.py`` (model-called agreement where Alloy is
silent, and post-evidence disposition of finding records).
"""

from __future__ import annotations

import secrets

from ..judge import JudgeCall, JudgeRefused
from .slices import RATINGS, RATING_SCALES, UNGROUNDED

#: Screening one proposal (brief + shape + validation, versioned as one).
SCREEN_CONTRACT = "screening-v1"
#: Second-reading one falsified screen verdict (same versioning rule).
#: v2: survivors must carry ratings, as choose_slices requires (v1 let them omit).
SECOND_READ_CONTRACT = "screening-second-read-v2"
#: Triaging one dud-marker's claim against the code (same versioning rule).
MARKER_TRIAGE_CONTRACT = "screening-marker-triage-v1"
#: Deciding whether a contract claim is worth proposing as a property (same rule).
CONTRACT_PROPOSAL_CONTRACT = "contract-proposal-v1"

#: screen verdicts: the nonce echoes the brief; ratings ride survivors the way
#: choose_slices takes them (all three or none; falsified verdicts may omit them).
SCREEN_SCHEMA = {"type": "object", "required": ["nonce", "verdict", "reason"],
                 "properties": {"nonce": {"type": "string"},
                                "verdict": {"type": "string", "enum": ["survivor", "falsified"]},
                                "reason": {"type": "string", "minLength": 1},
                                "plausibility": {"type": "integer"},
                                "consequence": {"type": "integer"},
                                "exposure": {"type": "integer"}}}

#: second reads share the screen shape: a second read IS a screen verdict, except a
#: surviving second read must carry all three ratings (choose_slices refuses it otherwise).
SECOND_READ_SCHEMA = {"type": "object", "required": ["nonce", "verdict", "reason"],
                      "properties": {"nonce": {"type": "string"},
                                     "verdict": {"type": "string", "enum": ["survivor", "falsified"]},
                                     "reason": {"type": "string", "minLength": 1},
                                     "plausibility": {"type": "integer"},
                                     "consequence": {"type": "integer"},
                                     "exposure": {"type": "integer"}}}

#: marker triage: whether the named marker's claim holds, with cited evidence.
MARKER_SCHEMA = {"type": "object", "required": ["nonce", "marker", "holds", "reason"],
                 "properties": {"nonce": {"type": "string"},
                                "marker": {"type": "string", "minLength": 1},
                                "holds": {"type": "boolean"},
                                "reason": {"type": "string", "minLength": 1}}}

#: contract-proposal answers: whether the claim is worth proposing, with cited evidence.
CONTRACT_PROPOSAL_SCHEMA = {"type": "object", "required": ["nonce", "function", "worth_proposing", "reason"],
                            "properties": {"nonce": {"type": "string"},
                                           "function": {"type": "string", "minLength": 1},
                                           "worth_proposing": {"type": "boolean"},
                                           "reason": {"type": "string", "minLength": 1}}}

#: the shared screening rules, quoted into every brief below. Changing this text
#: MUST bump all three contract versions (brief text versions with the contract).
_SCREEN_RULES = (
    "Verdict survivor when a quick reading could not kill it; falsified when one look rules it out "
    "(a claimed race with no second writer, a pattern whose shape the code does not show).\n"
    "Reason: what you checked — a function, file, or line. Never hedge: \"library code\", "
    "\"single-threaded\", \"probably\", \"likely\", \"presumably\", \"assumed/assuming\" in a falsified "
    "reason refuses the verdict.\n"
    f"Ratings (survivors carry all three, integers 1-3): {RATING_SCALES}.\n"
    "Worst case by default: never falsify for being library code, and never for needing users to "
    "share one object (an unanswered sharing question counts as yes). Falsify single-threaded only "
    "by construction with cited proof.\n"
    "A marker's assist note is a claim to check against callers, locks and threads — never a verdict "
    "by itself."
)

#: proposal fields a screening brief may carry. Rank, score and signals are NEVER shown:
#: the verdict must come from the code, not from how the engine scored it.
_BRIEF_FIELDS = ("id", "why", "state", "functions", "writers", "contexts", "track", "kind",
                 "markers", "screen_assist")


def _render_proposal(proposal: dict) -> str:
    lines = []
    for k in _BRIEF_FIELDS:
        if proposal.get(k) in (None, "", [], {}):
            continue
        v = proposal[k]
        lines.append(f"{k}: {', '.join(str(x) for x in v) if isinstance(v, list) else v}")
    return "\n".join(lines)


def _render_files(excerpts: dict) -> str:
    return "\n".join(f"--- {p} ---\n{t}" for p, t in excerpts.items())


def screening_brief(proposal: dict, excerpts: dict) -> dict:
    """The fixed screening prompt for one proposal plus bounded code excerpts.

    Returns ``{"brief", "nonce", "version"}``. ``proposal`` may carry rank, score or
    signals; they are never rendered (blindness is load-bearing for measurement).
    """
    nonce = secrets.token_hex(6)
    brief = ("You are screening one bug-hypothesis proposal against the code it names: give a cheap "
             "falsification verdict.\n\n" + _SCREEN_RULES + "\n\nAnswer with JSON only:\n"
             f'{{"nonce": "{nonce}", "verdict": "survivor|falsified", "reason": "...", '
             '"plausibility": 1-3, "consequence": 1-3, "exposure": 1-3}}\n\n'
             f"Proposal:\n{_render_proposal(proposal)}\n\nCode excerpts:\n{_render_files(excerpts)}\n")
    return {"brief": brief, "nonce": nonce, "version": SCREEN_CONTRACT}


def second_read_brief(proposal: dict, first: dict, excerpts: dict) -> dict:
    """The fixed second-read prompt: the proposal, the first falsified verdict, excerpts."""
    nonce = secrets.token_hex(6)
    brief = ("You are second-reading a falsified screen verdict: judge independently from the code, and "
             f"agree with the first read only if the code supports it (first verdict: {first.get('verdict')}; "
             f"first reason: {first.get('reason')}). A second survivor keeps the proposal.\n\n" + _SCREEN_RULES
             + "\n\nAnswer with JSON only:\n"
             f'{{"nonce": "{nonce}", "verdict": "survivor|falsified", "reason": "...", '
             '"plausibility": 1-3, "consequence": 1-3, "exposure": 1-3}}\n\n'
             f"Proposal:\n{_render_proposal(proposal)}\n\nCode excerpts:\n{_render_files(excerpts)}\n")
    return {"brief": brief, "nonce": nonce, "version": SECOND_READ_CONTRACT}


def marker_triage_brief(proposal: dict, marker: str, assist: str, excerpts: dict) -> dict:
    """The fixed marker-triage prompt: does this marker's claim hold against the code?"""
    nonce = secrets.token_hex(6)
    brief = ("You are triaging one dud-marker on a bug-hypothesis proposal: decide whether the marker's "
             "claim holds against the code.\n\n"
             f"Marker: {marker}\nAssist note: {assist}\n\n"
             "Check the claim against callers, locks and threads; cite what you checked (a function, file, "
             "or line) in reason. holds=true only with cited evidence; the falsified-reason hedge rule "
             "applies to a holds=true reason the same way.\n\nAnswer with JSON only:\n"
             f'{{"nonce": "{nonce}", "marker": "{marker}", "holds": true|false, "reason": "..."}}\n\n'
             f"Proposal:\n{_render_proposal(proposal)}\n\nCode excerpts:\n{_render_files(excerpts)}\n")
    return {"brief": brief, "nonce": nonce, "version": MARKER_TRIAGE_CONTRACT}



def contract_proposal_brief(claim: dict, excerpts: dict) -> dict:
    """The fixed contract-proposal prompt: is this stated claim worth a candidate property?"""
    nonce = secrets.token_hex(6)
    brief = ("You are deciding whether one stated contract claim is worth proposing as a candidate "
             "pre/post- or guard-contract property for the golden store.\n\n"
             f"Claim: {claim.get('function', '')} ({claim.get('kind', '')}): \"{claim.get('quote', '')}\"\n\n"
             "Worth proposing only when the code shows the claim could be stated as a falsifiable "
             "property over a modelled slice; cite what you checked (a function, file, or line) in "
             "reason. Never hedge: \"library code\", \"single-threaded\", \"probably\", \"likely\", "
             "\"presumably\", \"assumed/assuming\" in a worth-proposing reason refuses the answer.\n\n"
             f'Answer with JSON only:\n{{"nonce": "{nonce}", "function": "...", '
             '"worth_proposing": true|false, "reason": "..."}\n\n'
             f"Code excerpts:\n{_render_files(excerpts)}\n")
    return {"brief": brief, "nonce": nonce, "version": CONTRACT_PROPOSAL_CONTRACT}

def _ratings_error(output: dict, what: str, require: bool = False) -> str | None:
    """Why a verdict's ratings fail (integers 1-3; all three when require, else all-or-none), or None."""
    present = [k for k in RATINGS if k in output]
    if not present and not require:
        return None
    vals = tuple(output.get(k) for k in RATINGS)
    if len(present) != len(RATINGS) or \
            any(not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= 3 for v in vals):
        return f"the ratings of {what} are {', '.join(RATINGS)}, each an integer 1-3 " \
               f"({RATING_SCALES}); got {dict(zip(RATINGS, vals))}"
    return None


def _grounded_error(verdict: str, reason: str, what: str) -> str | None:
    """Why a falsified verdict's reason fails (hedges instead of citing evidence), or None."""
    if verdict != "falsified":
        return None
    for pat in UNGROUNDED:
        hit = pat.search(reason)
        if hit:
            return f"falsified {what}: {hit.group(0)!r} is an unchecked assumption, not " \
                   f"examined evidence: say what was checked (a function, file, or line) " \
                   f"or drop the claim"
    return None


def _verdict_error(output, nonce: str, what: str, survivor_ratings: bool = False) -> str | None:
    """Why a screen-shaped judge answer fails (shape, nonce, grounding, ratings), or None.

    ``judge()`` already schema-checks on receipt; this checks semantics, defensively
    enough for direct calls too. With survivor_ratings, a 'survivor' must carry all
    three ratings ('falsified' may still omit them).
    """
    if not isinstance(output, dict):
        return f"the {what} answer must be a mapping, got {output!r}"
    if output.get("nonce") != nonce:
        return f"the {what} answer echoes nonce {output.get('nonce')!r}, want {nonce!r}"
    verdict = output.get("verdict")
    if verdict not in ("survivor", "falsified"):
        return f"the {what} verdict is 'survivor' or 'falsified'; got {verdict!r}"
    reason = output.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        return f"the {what} reason must be non-empty text"
    return _grounded_error(verdict, reason, what) or \
        _ratings_error(output, what, require=survivor_ratings and verdict == "survivor")


def _marker_error(output, nonce: str, marker: str) -> str | None:
    """Why a marker-triage judge answer fails, or None (see :func:`_verdict_error`)."""
    if not isinstance(output, dict):
        return f"the marker answer must be a mapping, got {output!r}"
    if output.get("nonce") != nonce:
        return f"the marker answer echoes nonce {output.get('nonce')!r}, want {nonce!r}"
    if output.get("marker") != marker:
        return f"the marker answer names {output.get('marker')!r}, want {marker!r}"
    holds = output.get("holds")
    if not isinstance(holds, bool):
        return f"the marker answer's holds must be a boolean, got {holds!r}"
    reason = output.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        return f"the marker answer's reason must be non-empty text"
    if holds:
        for pat in UNGROUNDED:
            hit = pat.search(reason)
            if hit:
                return f"marker {marker!r} held on {hit.group(0)!r}: an unchecked assumption, " \
                       f"not examined evidence: cite a function, file, or line or drop the claim"
    return None


def validate_screen_output(output, nonce: str) -> dict:
    """Validate a ``screening-v1`` answer, returning the cleaned record."""
    err = _verdict_error(output, nonce, "screen verdict")
    if err is not None:
        raise JudgeRefused(err)
    return {"verdict": output["verdict"], "reason": output["reason"].strip(),
            "ratings": ({k: output[k] for k in RATINGS} if any(k in output for k in RATINGS) else None)}


def validate_second_read_output(output, nonce: str) -> dict:
    """Validate a ``screening-second-read-v2`` answer, returning the cleaned record."""
    err = _verdict_error(output, nonce, "second read", survivor_ratings=True)
    if err is not None:
        raise JudgeRefused(err)
    return {"verdict": output["verdict"], "reason": output["reason"].strip(),
            "ratings": ({k: output[k] for k in RATINGS} if any(k in output for k in RATINGS) else None)}


def validate_marker_output(output, nonce: str, marker: str) -> dict:
    """Validate a ``screening-marker-triage-v1`` answer, returning the cleaned record."""
    err = _marker_error(output, nonce, marker)
    if err is not None:
        raise JudgeRefused(err)
    return {"marker": marker, "holds": output["holds"], "reason": output["reason"].strip()}



def _contract_proposal_error(output, nonce: str, function: str) -> str | None:
    """Why a contract-proposal judge answer fails (shape, nonce, grounding), or None."""
    if not isinstance(output, dict):
        return f"the contract-proposal answer must be a mapping, got {output!r}"
    if output.get("nonce") != nonce:
        return f"the contract-proposal answer echoes nonce {output.get('nonce')!r}, want {nonce!r}"
    if output.get("function") != function:
        return f"the contract-proposal answer names {output.get('function')!r}, want {function!r}"
    worth = output.get("worth_proposing")
    if not isinstance(worth, bool):
        return f"the contract-proposal answer's worth_proposing must be a boolean, got {worth!r}"
    reason = output.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        return f"the contract-proposal reason must be non-empty text"
    if worth:
        for pat in UNGROUNDED:
            hit = pat.search(reason)
            if hit:
                return f"contract claim {function!r} worth proposing on {hit.group(0)!r}: an unchecked " \
                       f"assumption, not examined evidence: cite a function, file, or line or drop the claim"
    return None


def validate_contract_proposal_output(output, nonce: str, function: str) -> dict:
    """Validate a ``contract-proposal-v1`` answer, returning the cleaned record."""
    err = _contract_proposal_error(output, nonce, function)
    if err is not None:
        raise JudgeRefused(err)
    return {"function": function, "worth_proposing": output["worth_proposing"],
            "reason": output["reason"].strip()}


def contract_proposal_agrees(a: dict, b: dict) -> bool:
    """Agreement for ``contract-proposal-v1`` consensus (nonce, function, verdict)."""
    return a.get("nonce") == b.get("nonce") and a.get("function") == b.get("function") \
        and isinstance(a.get("worth_proposing"), bool) and a.get("worth_proposing") == b.get("worth_proposing")

def _verdicts_agree(a: dict, b: dict) -> bool:
    """Whether two screen-shaped answers agree on what matters: the nonce, the verdict,
    and the ratings (present on both sides and equal, or absent on both). Reasons are
    prose and may differ, but empty reasons never agree with anything."""
    if a.get("nonce") != b.get("nonce") or a.get("verdict") != b.get("verdict"):
        return False
    for o in (a, b):
        if not str(o.get("reason", "")).strip():
            return False
    ra = {k: a[k] for k in RATINGS if k in a}
    rb = {k: b[k] for k in RATINGS if k in b}
    return ra == rb


def screen_agrees(a: dict, b: dict) -> bool:
    """Agreement for ``screening-v1`` consensus (see :func:`_verdicts_agree`)."""
    return _verdicts_agree(a, b)


def second_read_agrees(a: dict, b: dict) -> bool:
    """Agreement for ``screening-second-read-v2`` consensus (see :func:`_verdicts_agree`)."""
    return _verdicts_agree(a, b)


def marker_agrees(a: dict, b: dict) -> bool:
    """Whether two marker answers agree: the nonce, the marker, and holds. Reasons may differ."""
    return a.get("nonce") == b.get("nonce") and a.get("marker") == b.get("marker") \
        and isinstance(a.get("holds"), bool) and a.get("holds") == b.get("holds")


def screen_call(call_id: str, brief: dict, proposal: dict, excerpts: dict, *,
                timeout_s: float = 120.0) -> JudgeCall:
    """A single-run ``screening-v1`` call (the harness may set agree/max_runs for consensus)."""
    return JudgeCall(call_id=call_id, prompt_version=SCREEN_CONTRACT, prompt=brief["brief"],
                     schema=SCREEN_SCHEMA,
                     input={"proposal": {k: proposal.get(k) for k in _BRIEF_FIELDS
                                         if proposal.get(k) not in (None, "", [], {})},
                            "files": dict(excerpts)},
                     timeout_s=timeout_s, compare=screen_agrees)


def second_read_call(call_id: str, brief: dict, proposal: dict, first: dict, excerpts: dict, *,
                     timeout_s: float = 120.0) -> JudgeCall:
    """A single-run ``screening-second-read-v2`` call."""
    return JudgeCall(call_id=call_id, prompt_version=SECOND_READ_CONTRACT, prompt=brief["brief"],
                     schema=SECOND_READ_SCHEMA,
                     input={"proposal": {k: proposal.get(k) for k in _BRIEF_FIELDS
                                         if proposal.get(k) not in (None, "", [], {})},
                            "first": {"verdict": first.get("verdict"), "reason": first.get("reason")},
                            "files": dict(excerpts)},
                     timeout_s=timeout_s, compare=second_read_agrees)


def marker_call(call_id: str, brief: dict, proposal: dict, marker: str, assist: str,
                excerpts: dict, *, timeout_s: float = 120.0) -> JudgeCall:
    """A single-run ``screening-marker-triage-v1`` call."""
    return JudgeCall(call_id=call_id, prompt_version=MARKER_TRIAGE_CONTRACT, prompt=brief["brief"],
                     schema=MARKER_SCHEMA,
                     input={"proposal": {k: proposal.get(k) for k in _BRIEF_FIELDS
                                         if proposal.get(k) not in (None, "", [], {})},
                            "marker": marker, "assist": assist, "files": dict(excerpts)},
                     timeout_s=timeout_s, compare=marker_agrees)


def contract_proposal_call(call_id: str, brief: dict, claim: dict, excerpts: dict, *,
                           timeout_s: float = 120.0) -> JudgeCall:
    """A single-run ``contract-proposal-v1`` call."""
    return JudgeCall(call_id=call_id, prompt_version=CONTRACT_PROPOSAL_CONTRACT, prompt=brief["brief"],
                     schema=CONTRACT_PROPOSAL_SCHEMA,
                     input={"claim": {k: claim.get(k) for k in ("function", "kind", "quote")
                                      if claim.get(k) not in (None, "", [], {})},
                            "files": dict(excerpts)},
                     timeout_s=timeout_s, compare=contract_proposal_agrees)
