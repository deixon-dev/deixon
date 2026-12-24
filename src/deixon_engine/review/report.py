"""The review-report gate (item 5): the agent's plain-words sentences, checked.

``review_diff`` asks for one sentence per broken or restored property, in the person's
domain words, citing its scenario — and until now nothing checked that it exists. A
review report is the record the gate checks::

    {"review": {"base": ..., "head": ..., "service": ..., "profile": ...},
     "entries": [{"spec": ..., "property": ..., "effect": "breaks"|"restores",
                  "sentence": ..., "scenario": ...}]}

``check_review_report`` re-runs the review from the roots (hermetic: the agent's copy of
the output is never trusted) and ``check_report`` verifies, per entry: the property broke
or restored there (a confirmed head-trace divergence carries origin ``introduced`` and
owes the same sentence; an unconfirmed divergence or an omitted comparison is named in
the review's ``equivalence`` lines only and owes no sentence); the scenario quotes the
implication's counterexample scenario exactly;
a present claim is quoted in the sentence, and a missing one is said to be missing. An
empty scenario quotes empty (Alloy entries carry State/Result scenarios like the rest);
the gate cannot demand what the review does not produce.

Out-of-clone clients are owed the same way: ``check_report`` also verifies that every
client the review lists under ``out_of_clone_clients`` is named in the report's
``clients`` with a non-empty sentence. ``record_review``/``record_pass`` persist the
review and its passing report in ``reviews.jsonl`` under the base root; ``unpassed``
lists the reviews no passing report covers, which ``workflow_done`` refuses.
``record_pass`` also marks the hook's ``<sha12>-review.json`` reported when the JSON
carries the passed review id.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from ..layout import state_path
from . import ReviewRefused


def _key(e: dict) -> tuple:
    return (e.get("spec"), e.get("property"), e.get("effect"))


def _client_name(entry: str) -> str:
    """The client an out-of-clone line names: the text before " (pins ". The review
    writes these lines (diff.py), so the shape is ours; an unshaped line names itself."""
    name, sep, _ = str(entry).partition(" (pins ")
    return name.strip() if sep else str(entry).strip()


def check_report(review_output: dict, report: dict) -> dict:
    """Check a review report against a review's implications, touched proposals, and clients.
    Pure: no trees touched."""
    reasons = []
    want = {_key(e): e for e in review_output.get("implications", [])}
    got = {}
    for e in report.get("entries", []):
        k = _key(e)
        if k in got:
            reasons.append(f"{k}: reported twice")
        got[k] = e
    for k in sorted(want, key=str):
        if k not in got:
            reasons.append(f"{k}: broken or restored with no sentence")
    for k in sorted(got, key=str):
        if k not in want:
            reasons.append(f"{k}: sentence for a property the review neither breaks nor restores")
    for k in sorted(set(want) & set(got), key=str):
        impl, entry = want[k], got[k]
        scenario = ((impl.get("counterexample") or {}).get("scenario") or "")
        if entry.get("scenario") != scenario:
            if scenario:
                reasons.append(f"{k}: scenario does not quote the implication's {scenario!r}")
            else:
                reasons.append(f"{k}: the implication carries no scenario; cite empty, never invent one")
        sentence = entry.get("sentence") or ""
        if not sentence.strip():
            reasons.append(f"{k}: empty sentence")
            continue
        if impl.get("claim_missing"):
            if "claim" not in sentence.lower():
                reasons.append(f"{k}: no claim was written; say so")
        elif (impl.get("claim") or "") not in sentence:
            reasons.append(f"{k}: sentence does not quote the claim")
    want_clients = {_client_name(c) for c in review_output.get("out_of_clone_clients", [])}
    got_clients = {}
    for c in report.get("clients", []):
        name = str(c.get("client", "")).strip()
        if name in got_clients:
            reasons.append(f"client {name}: reported twice")
        got_clients[name] = c
    for name in sorted(want_clients):
        if name not in got_clients:
            reasons.append(f"client {name}: out of this clone with no sentence")
        elif not str(got_clients[name].get("sentence", "")).strip():
            reasons.append(f"client {name}: empty sentence")
    for name in sorted(got_clients):
        if name not in want_clients:
            reasons.append(f"client {name}: sentence for a client the review does not list")
    props = (review_output.get("touched_proposals") or {}).get("proposals") or []
    origins = {p["id"]: p.get("origin") for p in props if "id" in p}
    if "touched" not in report:
        reasons.append("the report names no touched proposals: list every introduced or touched "
                       "one by id, introduced first")
    elif not isinstance(report["touched"], list) or \
            any(not isinstance(e, dict) or "id" not in e for e in report["touched"]):
        reasons.append("touched lists {id} entries")
    else:
        got_ids = [e["id"] for e in report["touched"]]
        if len(set(got_ids)) != len(got_ids):
            reasons.append("touched lists an id twice")
        for o in sorted(origins):
            if origins[o] != "pre-existing" and o not in got_ids:
                reasons.append(f"{o}: touched with no entry")
        for e in got_ids:
            if e in origins and origins[e] == "pre-existing":
                reasons.append(f"{e}: pre-existing proposals go in the origins summary, "
                               "not the touched list")
            elif e not in origins:
                reasons.append(f"{e}: touched entry the review does not list")
        known = [e for e in got_ids if origins.get(e) in ("introduced", "touched")]
        if [origins[e] for e in known] != sorted([origins[e] for e in known],
                                                 key=lambda o: o != "introduced"):
            reasons.append("touched lists a touched proposal before an introduced one: "
                           "introduced first")
    reasons += _golden_reasons(review_output, report)
    return {"pass": not reasons, "reasons": reasons}


def _golden_reasons(review_output: dict, report: dict) -> list[str]:
    """The golden block's one obligation: every item names a sentence, and a sentence quoting the approval's claim
    quotes it. The block's own note is the review's opening line, so an agent cannot report a withheld claim as a
    clean change without saying what it withheld."""
    block = review_output.get("golden") or {}
    want = {i["id"]: i for i in block.get("items") or [] if i.get("id")}
    got, reasons = {}, []
    for e in report.get("golden") or []:
        if not isinstance(e, dict) or not e.get("id"):
            reasons.append("a golden entry names no item id")
            continue
        if e["id"] in got:
            reasons.append(f"{e['id']}: golden item reported twice")
        got[e["id"]] = e
    for k in sorted(want):
        if k not in got:
            reasons.append(f"{k}: golden item with no sentence")
    for k in sorted(got):
        if k not in want:
            reasons.append(f"{k}: sentence for a golden item the review does not list")
    for k in sorted(set(want) & set(got)):
        sentence = str(got[k].get("sentence") or "")
        if not sentence.strip():
            reasons.append(f"{k}: empty sentence")
        elif want[k].get("claim") and want[k]["claim"] not in sentence:
            reasons.append(f"{k}: sentence does not quote the approved claim")
    return reasons


def report_template(review_output: dict) -> dict:
    """The entry skeleton for a review: one entry per implication, sentences blank, and the
    touched ids in the order the check wants them (introduced, touched, unknown origins last)."""
    props = (review_output.get("touched_proposals") or {}).get("proposals") or []
    known = sorted([p for p in props
                    if p.get("origin") in ("introduced", "touched") and "id" in p],
                   key=lambda p: (p.get("origin") != "introduced", p["id"]))
    unknown = [p for p in props
               if p.get("origin") not in ("introduced", "touched", "pre-existing") and "id" in p]
    return {"entries": [{"spec": e.get("spec"), "property": e.get("property"),
                        "effect": e.get("effect"), "sentence": "",
                        "scenario": ((e.get("counterexample") or {}).get("scenario") or "")}
                       for e in review_output.get("implications", [])],
            "touched": [{"id": p.get("id")} for p in known + unknown],
            "golden": [{"id": i.get("id"), "sentence": ""}
                       for i in (review_output.get("golden") or {}).get("items") or []],
            "golden_note": (review_output.get("golden") or {}).get("note") or ""}


def check_review_report(base_root: str | Path, head_root: str | Path, service: str,
                        report: dict, profile: str | None = None,
                        store: str | Path | None = None) -> dict:
    """The gate: re-run the review from the roots and check the report against it. A
    passing report is recorded against the review, which ``unpassed`` then covers. Refuses when the re-run judged
    a different golden store than the recorded review was made with (the store swapped under the review).

    ``store``: the golden store the recorded review was made with. Without it the re-run resolves what the tree
    registers, so a review made with another store would be re-checked against a different one — and disagree."""
    from .diff import review
    out = review(base_root, head_root, service=service, profile=profile, store=store)
    _refuse_when_store_swapped(base_root, out)
    checked = check_report(out, report)
    checked["reviewed"] = {"breaks": out.get("breaks", []), "restores": out.get("restores", [])}
    if checked["pass"]:
        record_pass(base_root, review_id(out))
    return checked


def _refuse_when_store_swapped(base_root: str | Path, review_output: dict) -> None:
    """Refuse when the re-run judged a different golden store than the recorded review was made with.

    The review's id covers what the report owes, not which store bytes the golden block read, so a swapped store
    re-reviews to the same id: the recorded digest is what catches it. No record, or a recorded review that judged
    no store, has no baseline to have swapped, and a record from before digests were stored carries none."""
    rec = next((r for r in _read(base_root)
                if r.get("record") == "review" and r.get("id") == review_id(review_output)), None)
    if rec is None or rec.get("golden_digest") is None:
        return
    now = (review_output.get("golden") or {}).get("digest")
    if now != rec["golden_digest"]:
        raise ReviewRefused(
            "store swapped under the review: the recorded review's golden digest is "
            f"{rec['golden_digest']}, but the re-run's is "
            f"{now if now is not None else 'none (no store judged)'}; re-run the review against the store it was "
            "made with, or record a new one")


def review_id(review_output: dict) -> str:
    """The review's identity: a hash of what the report owes (implications, breaks,
    restores, out-of-clone clients). A changed tree re-reviews to a new id."""
    owed = {"implications": [(_key(e), (e.get("counterexample") or {}).get("scenario") or "",
                              e.get("claim") or "", bool(e.get("claim_missing")))
                             for e in review_output.get("implications", [])],
            "breaks": review_output.get("breaks", []), "restores": review_output.get("restores", []),
            "out_of_clone_clients": review_output.get("out_of_clone_clients", []),
            "equivalence": [(s, eq.get("status"), eq.get("bounds") or {})
                            for m in review_output.get("modules", [])
                            for s, eq in sorted((m.get("equivalence") or {}).items())]}
    return hashlib.sha256(json.dumps(owed, sort_keys=True, default=str).encode()).hexdigest()


def _read(root: str | Path) -> list[dict]:
    try:
        text = state_path(root, "reviews.jsonl").read_text()
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        if line.strip():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict):
                out.append(rec)
    return out


def record_review(root: str | Path, review_output: dict) -> dict:
    """Record that a review ran here: its id, what it owes, and the golden digest the review was made with
    (None when it judged no store). One record per review id."""
    rid = review_id(review_output)
    if any(r.get("record") == "review" and r.get("id") == rid for r in _read(root)):
        return {"id": rid, "recorded": False}
    path = state_path(root, "reviews.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps({"record": "review", "id": rid,
                            "breaks": review_output.get("breaks", []),
                            "restores": review_output.get("restores", []),
                            "owed": len(review_output.get("implications", [])),
                            "clients": len(review_output.get("out_of_clone_clients", [])),
                            "golden_digest": (review_output.get("golden") or {}).get("digest"),
                            "at": time.time()}, sort_keys=True) + "\n")
    return {"id": rid, "recorded": True}


def record_pass(root: str | Path, rid: str) -> dict:
    """Record that a report passed the gate for review ``rid``. Also marks the hook's
    ``<sha12>-review.json`` reported when it carries this review id (never raises: the
    flip is bookkeeping on the pass, not part of it)."""
    path = state_path(root, "reviews.jsonl")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps({"record": "pass", "id": rid, "at": time.time()},
                           sort_keys=True) + "\n")
    from ..guard.hook import mark_hook_reported
    mark_hook_reported(root, rid)
    return {"id": rid, "passed": True}


def unpassed(root: str | Path) -> list[dict]:
    """The recorded reviews no passing report covers, oldest first."""
    reviews, passes = {}, set()
    for rec in _read(root):
        if rec.get("record") == "review":
            reviews.setdefault(rec.get("id", ""), rec)
        elif rec.get("record") == "pass":
            passes.add(rec.get("id", ""))
    return [reviews[k] for k in sorted(reviews) if k not in passes]
