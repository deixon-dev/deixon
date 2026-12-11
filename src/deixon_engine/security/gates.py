"""The six admission gates, and the one rule they enforce: 6/6 or temporal-only.

| gate | what it establishes |
|---|---|
| G1 | a frozen vulnerable input and an external fix match (the tree is pinned, the fix is exact) |
| G2 | non-vacuous actual peer reachability (the obligations' facts, not the model's word) |
| G3 | a confirmed null/unready fault at the sink, with its abort semantics, from the tree's own confirmation log |
| G4 | every control holds with its expected polarity, and the negative conditions are distinguished |
| G5 | an independent reviewer accepted the category, its reading fixed before its verdict was shown |
| G6 | exactly the allowed wording and limits, under an owner other than the implementer |

Nothing here is a heuristic score: each gate is binary and its refusal names what is missing. A verdict of
``security`` carries the profile's one sentence; any other result carries ``temporal-only`` and no CWE,
however much evidence the other gates gathered. That is the design's rule, and this module is where it is
applied rather than restated.

Both independence checks — G5's reviewer and G6's owner — are checks on an identity, not on a string: a name is
compared with its case, spacing and quoting set aside, the manifest's own actor table says who a role key names,
and the role word the implementer is recorded under names the implementer. What that establishes, and the limit of
it: both parties are named, and the two names are not one name. It does not establish that two different names are
two different people — deixon reads what a manifest says, never who wrote it, so one person recorded under a second
label passes this check, and a person holding the label the implementer's own name spells is refused. The check is
as good as the manifest's honesty about its own labels, and no better. And a manifest that names no
implementer is refused by both, never passed: with nobody on record there is nothing to be independent of.

``implementer_problem`` (``security.manifest``) is the one reading of that field: a manifest that names nobody, and
a manifest whose ``actors.implementer`` is not a string at all, are the same refusal at both gates and at the
contract check. A malformed actor is refused closed — it is never coerced into a name, because a coerced name is
truthy (so "an implementer is named" passes) and matches no session (so the independence check passes too, having
nobody to compare against). That is how a dict ``implementer`` reached an admission and scored six of six.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .manifest import (GATE_NO_IMPLEMENTER, OWNER_GATE_NO_IMPLEMENTER, implementer_of,
                       implementer_problem, owner_problem as owner_field_problem)
from .profile import PROFILE_PEER_KEX_RACE, Profile

ROLE_IMPLEMENTER = "implementer"   # the name the manifest records the implementer under, in either place
GATE_NO_OWNER = "the manifest names no owner"   # G6's wording for a manifest with no usable owner at all

GATE_NAMES = {
    "G1": "frozen vulnerable input and external fix match",
    "G2": "non-vacuous actual peer reachability",
    "G3": "confirmed null/unready fault and abort semantics",
    "G4": "controls and patched fix hold, negative conditions distinguished",
    "G5": "independent blind impact/CWE verdict",
    "G6": "exact wording, limits and manifest owner",
}


@dataclass(frozen=True)
class Gate:
    id: str
    name: str
    passed: bool
    reason: str


@dataclass(frozen=True)
class Admission:
    verdict: str                  # "security" | "temporal-only"
    gates: tuple[Gate, ...]
    failed: tuple[str, ...]
    claim: str | None             # the sentence, only when 6/6
    statement: str

    @property
    def passed(self) -> int:
        return sum(1 for g in self.gates if g.passed)


def _hex(value, n: int) -> bool:
    return isinstance(value, str) and len(value) == n and all(c in "0123456789abcdef" for c in value)


def _identity(value) -> str:
    """A name as it is compared: a string, with its case, its surrounding space and its quotes taken away and its
    inner runs of space collapsed. Two spellings of one name are one name, because a manifest is written by hand
    and a check that reads a string comparison is a check on how somebody typed."""
    if not isinstance(value, str):
        return ""
    return " ".join(value.split()).strip("\"'`").casefold()


def is_implementer(value, who: str) -> bool:
    """Whether a name denotes the implementer ``who``: the same identity written any way, or the role word the
    manifest records the implementer under. A role is the name of the implementer, not somebody beside it — so an
    owner recorded as "implementer" is the implementer, whatever the implementer's own name is.

    The identity half compares two labels as the manifest spells them, with case, spacing and quoting set aside,
    and it attributes nothing beyond that: ``who`` is the name the manifest records, not a person deixon has met.
    So a match refuses a second label for the implementer's name, and a mismatch is only ever as strong as the
    manifest's own claim that the two labels are two parties — a limit no string comparison can close, stated here
    so the gate is not read as an identity check on people.
    """
    if not value or not who:
        return False
    name = _identity(value)
    return bool(name) and (name == _identity(who) or name == ROLE_IMPLEMENTER)


def named_by_actors(value, m) -> str:
    """The name the manifest's own actor table gives for ``value``, or ``value`` when it is not one of its keys.

    The manifest is the vocabulary: a record whose actor is one of the table's keys means the session the table
    names for it, so a check that reads the key as a person is a check on which word was written.
    """
    if not isinstance(value, str):
        return ""
    for key, holder in (m.data.get("actors") or {}).items():
        if _identity(key) == _identity(value) and isinstance(holder, str) and holder.strip():
            return holder
    return value


def gate_g1(m) -> Gate:
    tree, fix = m.data.get("tree") or {}, m.data.get("fix") or {}
    problems = []
    if not _hex(tree.get("sha"), 40):
        problems.append("tree.sha is not a 40-hex commit id")
    if not _hex(tree.get("source_sha256"), 64):
        problems.append("tree.source_sha256 is not the frozen snapshot's 64-hex digest")
    if not (tree.get("snapshot") or tree.get("url")):
        problems.append("tree names no frozen snapshot (snapshot path or url)")
    if not _hex(fix.get("sha"), 40):
        problems.append("fix.sha is not a 40-hex commit id")
    if fix.get("match") != "exact":
        problems.append(f"the external fix match is {fix.get('match')!r}, not exact")
    return Gate("G1", GATE_NAMES["G1"], not problems,
                "; ".join(problems) if problems
                else f"tree {tree.get('sha')[:12]} frozen (snapshot digest {tree.get('source_sha256')[:12]}), "
                     f"fix {fix.get('sha')[:12]} matches exactly")


def gate_g2(m, profile: Profile) -> Gate:
    latest: dict[str, dict] = {}
    for r in m.of("obligation"):
        latest[r.get("id")] = r
    missing = [o.id for o in profile.obligations if o.id not in latest]
    failed = [o.id for o in profile.obligations if o.id in latest and not latest[o.id].get("passed")]
    if missing or failed:
        parts = []
        if missing:
            parts.append(f"not answered: {', '.join(missing)}")
        for oid in failed:
            parts.append(f"{oid}: {latest[oid].get('missing') or 'failed'}")
        return Gate("G2", GATE_NAMES["G2"], False, "; ".join(parts))
    return Gate("G2", GATE_NAMES["G2"], True,
                "the peer reaches the fault site over resolved calls; the writer runs on a completion listener the "
                "publisher does not wait for; the guard's state is published first; the use is unguarded")


def gate_g3(m, profile: Profile, *, root: str | Path | None, confirmation: dict | None = None) -> Gate:
    sink = m.data.get("sink") or {}
    recs = m.of("confirmation")
    conf = confirmation or (sorted(recs, key=lambda r: r["seq"])[-1] if recs else None)
    if conf is None:
        return Gate("G3", GATE_NAMES["G3"], False, "the manifest records no confirmation")
    problems = []
    abort_rec = next((r for r in reversed(m.of("obligation")) if r.get("id") == profile.abort.id), None)
    if abort_rec is None:
        problems.append("the abort path is not answered (the fault must leave the handler and close the session)")
    elif not abort_rec.get("passed"):
        problems.append(f"the abort path failed: {abort_rec.get('missing') or abort_rec.get('evidence')}")
    if conf.get("verdict") != "confirmed":
        problems.append(f"the confirmation's verdict is {conf.get('verdict')!r}, not confirmed")
    at = conf.get("at") or ""
    want = f"{sink.get('file')}:{sink.get('line')}"
    if at != want:
        problems.append(f"the confirmation is located at {at!r}, not at the manifest's sink {want!r}")
    abort = conf.get("abort") or (abort_rec or {}).get("evidence")
    if not abort:
        problems.append("the manifest does not say how the fault ends the session (abort semantics)")
    if root is not None and conf.get("id"):
        from ..repro import FindingLog
        if FindingLog(root).confirmation(conf["id"]) is None:
            problems.append(f"confirmation {conf['id']!r} is not in this tree's confirmation log")
    return Gate("G3", GATE_NAMES["G3"], not problems,
                "; ".join(problems) if problems
                else f"confirmation {conf.get('id')} is confirmed at {want}; {abort}")


def gate_g4(m, profile: Profile) -> Gate:
    latest: dict[str, dict] = {}
    for r in m.of("control"):
        latest[r.get("id")] = r
    problems = []
    for c in profile.controls:
        r = latest.get(c.id)
        if r is None:
            problems.append(f"{c.id}: no result recorded")
            continue
        if r.get("outcome") != c.expect:
            problems.append(f"{c.id}: outcome {r.get('outcome')!r}, expected {c.expect!r}")
        if c.expect == "clean" and r.get("violated"):
            problems.append(f"{c.id}: expected clean, TLC violated {r.get('violated')!r}")
    temporal = latest.get("temporal-only") or {}
    if temporal and temporal.get("violated") == profile.property:
        problems.append("temporal-only: the security predicate was violated by the local-actor variant, so the "
                        "category does not rest on the actor")
    return Gate("G4", GATE_NAMES["G4"], not problems,
                "; ".join(problems) if problems
                else f"all {len(profile.controls)} controls hold their polarity; the local-actor variant violates "
                     f"only the temporal property")


def gate_g5(m, profile: Profile) -> Gate:
    implementer = implementer_of(m.data)
    problem = implementer_problem(m.data, missing=GATE_NO_IMPLEMENTER)
    if problem:
        return Gate("G5", GATE_NAMES["G5"], False,
                    f"{problem}, so independence cannot be checked: no reading can be shown to be somebody else's")
    readings = m.of("reading")
    verdicts = m.of("verdict")
    if not readings:
        return Gate("G5", GATE_NAMES["G5"], False,
                    "no reviewer's reading is recorded: the reading must be fixed before the verdict is shown")
    if not verdicts:
        return Gate("G5", GATE_NAMES["G5"], False, "a reviewer's reading is recorded but no verdict follows it")
    problems = []
    model = (m.data.get("model") or {}).get("spec_sha256")
    accepted = None
    for v in sorted(verdicts, key=lambda r: r["seq"]):
        reading = next((r for r in sorted(readings, key=lambda r: r["seq"])
                        if r.get("actor") == v.get("actor") and r["seq"] < v["seq"]), None)
        if reading is None:
            problems.append(f"{v.get('actor')}: a verdict with no reading written before it")
            continue
        if is_implementer(named_by_actors(v.get("actor"), m), implementer):
            problems.append(f"{v.get('actor')}: the implementer reviewed its own change")
            continue
        if reading.get("model_sha256") != model or v.get("model_sha256") != model:
            problems.append(f"{v.get('actor')}: the reading or verdict names a different model than the manifest")
            continue
        if v.get("blind") is not True:
            problems.append(f"{v.get('actor')}: the verdict is not recorded as blind")
            continue
        if v.get("verdict") != "real":
            problems.append(f"{v.get('actor')}: verdict {v.get('verdict')!r}, not real")
            continue
        if v.get("cwe") != profile.cwe:
            problems.append(f"{v.get('actor')}: accepted {v.get('cwe')!r}, not {profile.cwe}")
            continue
        accepted = v
    if accepted is not None:
        return Gate("G5", GATE_NAMES["G5"], True,
                    f"{accepted.get('actor')} (not the implementer) recorded its reading of model {model[:12]} "
                    f"before its verdict, blind, and accepted {profile.cwe}")
    return Gate("G5", GATE_NAMES["G5"], False, "; ".join(dict.fromkeys(problems)))


def owner_problem(m) -> str:
    """What keeps the manifest's owner from being the one who may make the claim, or ``""`` when it may.

    One rule, in one place: G6 refuses the claim on it, and the run that writes the statement asks it before
    writing, so the wording gate and the writer cannot disagree about who the owner is.

    The owner is read as a name before it is compared as one: a non-empty string, from the same
    ``manifest.owner_problem`` that refuses it where the manifest is written. Truthiness was the whole check
    once, and every non-string shape is truthy — a dict, a list, a number, ``True``, a run of spaces — so a
    malformed owner reached this gate, compared as nobody, and passed it: nobody is somebody other than the
    implementer. A shape that is not a name cannot be the somebody-else this gate exists to establish.
    """
    problem = owner_field_problem(m.data, missing=GATE_NO_OWNER)
    if problem:
        return problem
    owner = m.data.get("owner")
    who = implementer_of(m.data)
    problem = implementer_problem(m.data, missing=OWNER_GATE_NO_IMPLEMENTER)
    if problem:
        return f"{problem}, so its owner cannot be shown to be somebody else"
    if is_implementer(named_by_actors(owner, m), who):
        return f"the manifest owner is the implementer ({owner!r})"
    return ""


def gate_g6(m, profile: Profile) -> Gate:
    tree, sink = m.data.get("tree") or {}, m.data.get("sink") or {}
    problems = []
    problem = owner_problem(m)
    if problem:
        problems.append(problem)
    stmt = m.of("statement")
    if not stmt:
        problems.append("no statement is recorded: the wording gate has nothing to check until a claim is made")
    else:
        last = sorted(stmt, key=lambda r: r["seq"])[-1]
        want = profile.sentence(tree=tree.get("repo") or "repository", sha=tree.get("sha") or "",
                                sink=f"{sink.get('file')}:{sink.get('line')}")
        if last.get("text") != want:
            problems.append(f"the statement is not the allowed sentence: {last.get('text')!r}")
        limits = last.get("limits") or []
        absent = [x for x in profile.limits if x not in limits]
        if absent:
            problems.append(f"limits not carried: {', '.join(absent)}")
    return Gate("G6", GATE_NAMES["G6"], not problems,
                "; ".join(problems) if problems
                else f"the exact allowed sentence, all {len(profile.limits)} limits, owner {m.data.get('owner')!r} "
                     f"(not the implementer)")


def admit(m, profile: Profile = PROFILE_PEER_KEX_RACE, *, root: str | Path | None = None,
          confirmation: dict | None = None) -> Admission:
    """Evaluate the six gates. ``security`` only at 6/6; otherwise ``temporal-only``, with no category."""
    gates = (gate_g1(m), gate_g2(m, profile), gate_g3(m, profile, root=root, confirmation=confirmation),
             gate_g4(m, profile), gate_g5(m, profile), gate_g6(m, profile))
    failed = tuple(g.id for g in gates if not g.passed)
    if not failed:
        sentence = profile.sentence(tree=(m.data.get("tree") or {}).get("repo") or "repository",
                                    sha=(m.data.get("tree") or {}).get("sha") or "",
                                    sink=f"{(m.data.get('sink') or {}).get('file')}:"
                                         f"{(m.data.get('sink') or {}).get('line')}")
        return Admission("security", gates, (), sentence,
                         f"{sentence} Not a general claim: " + "; ".join(profile.limits) + ".")
    names = ", ".join(f"{g.id} ({g.name})" for g in gates if not g.passed)
    return Admission("temporal-only", gates, failed, None,
                     f"Temporal-only: the slice's temporal defect stands on its own evidence, and no security "
                     f"category is claimed, because {len(failed)} of 6 admission gates failed: {names}. "
                     f"No CWE is attributed.")
