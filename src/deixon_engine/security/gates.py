"""The six admission gates, and the one rule they enforce: 6/6 or temporal-only.

| gate | what it establishes |
|---|---|
| G1 | a frozen vulnerable input and an external fix match (the tree is pinned, the fix is exact) |
| G2 | non-vacuous actual peer reachability (the obligations' facts, not the model's word) |
| G3 | a confirmed null/unready fault at the sink, with its abort semantics, from the tree's own confirmation log |
| G4 | every control holds with its expected polarity, and the negative conditions are distinguished |
| G5 | an independent reviewer accepted the category, its reading fixed before its verdict was shown |
| G6 | exactly the allowed wording and limits, on every statement record, each appended by an owner other than the implementer |

Nothing here is a heuristic score: each gate is binary and its refusal names what is missing. A verdict of
``security`` carries the profile's one sentence; any other result carries ``temporal-only`` and no CWE,
however much evidence the other gates gathered. That is the design's rule, and this module is where it is
applied rather than restated.

**Every gate's evidence comes from somebody other than the run that grades it.** G6 used to read a statement
``security.admission.run`` appended itself, on a condition that had already found five of six gates green: the
wording half of the gate was therefore satisfied by construction on the product's own path, its pass counted
nothing a second party had supplied, and "six of six" counted a gate that could not fail there. The run no
longer writes a statement; G6 reads the one the manifest's owner appended, and refuses a sentence appended by
anybody else — a run's own sentence is not evidence that somebody may make the claim. The claim a 6/6 returns is
composed here from the profile, so the wording cannot drift from it.

Three narrowings of G6, each one the difference between what the gate said and what it read. Its appender check
resolved the record's actor through the manifest's actor table and compared the result against the ``owner`` field
as it was written, so an owner recorded as a role key (``owner: "seat"``, the table naming ``seat``) was refused
whatever statement the manifest carried: both sides go through the same rule now, which is the rule
``owner_problem`` already read the owner by. Its attribution rule is asked of **every** statement record, not only
the newest, so ``manifest.py``'s "appended by the manifest's owner, and by nobody else" and this gate's own name
describe the check rather than a rule one record wide. And its limits check is symmetric — the profile's set, with
nothing missing and nothing added — where it was a subset test that passed a statement carrying the six non-claims
and a hedge of its own.

Both independence checks — G5's reviewer and G6's owner — are checks on an identity, not on a string: a name is
compared with its case, spacing and quoting set aside, the manifest's own actor table says who a role key names,
and the role word the implementer is recorded under names the implementer. What that establishes, and the limit of
it: both parties are named, and the two names are not one name. It does not establish that two different names are
two different people — deixon reads what a manifest says, never who wrote it, so one person recorded under a second
label passes this check, and a person holding the label the implementer's own name spells is refused. The check is
as good as the manifest's honesty about its own labels, and no better. And a manifest that names no
implementer is refused by both, never passed: with nobody on record there is nothing to be independent of.

**G2 refuses a fact the tree cannot decide, which is the G4 defect's class at another gate.** G4 once passed a
control whose outcome string could not differ from the main model's; G2 passed an obligation whose evidence set was
empty because nothing had been recorded, not because nothing was there. The ``async-transport`` obligation asks
whether the publisher waits after registering the listener, and the answer is read from the extractor's blocking
calls — which the Java extractor never records, so on every Java tree that set is empty for the same reason. An
empty set is now read as silence: a publisher that makes any call after the registration, or touches any state
there, on a tree that records no blocking facts is refused by ``security.facts``, with that sentence, and G2 reports
it. The refusal is G2's because the obligations are answered there and G4 grades the controls' polarities; a check
that refused a fact it does not read would be a gate that cannot say why. G2's own rule is unchanged — every
obligation answered and passing — and what changed is that one obligation now passes only where the facts decide it.

``implementer_problem`` (``security.manifest``) is the one reading of that field: a manifest that names nobody, and
a manifest whose ``actors.implementer`` is not a string at all, are the same refusal at both gates and at the
contract check. A malformed actor is refused closed — it is never coerced into a name, because a coerced name is
truthy (so "an implementer is named" passes) and matches no session (so the independence check passes too, having
nobody to compare against). That is how a dict ``implementer`` reached an admission and scored six of six.

**Two gates refuse evidence that only looked like evidence.** G4 reads the outcome of a variant and, for the
four controls that override a constant, whether a transition reads that constant (``controls.write_variants``
records it over the linter's ``TLA-PHANTOM-CAUSALITY`` check): an override nothing executes changes no step, so
its outcome is the main model's and the control establishes nothing — the ``temporal-only`` control passed that
way while its constant occurred only in the invariant it renamed. And G5 says where its own record comes from:
nothing in deixon appends a reviewer's reading or verdict, so the record is hand-written into the manifest, and
the refusal for a manifest with no review on record says so rather than implying a reviewer was asked and did
not answer. G5 also keeps every problem it recorded: a pass is returned only when the list is empty, never for
one accepted verdict beside a recorded self-review.

**G2's pass says what it read.** Its reason was one fixed sentence: the reachability facts, and nothing from the
records that answered them. So it printed the same words for a slice whose peer path was three resolved calls at one set
of lines and for one whose path was two at another — the reason could not move when the evidence did, and a reader had
no way to check a clause of it. The pass is now composed from the obligation records: each fact is named by its clause
(``G2_FACT_CLAUSES``) and then quoted in the record's own words, which for the peer path is the callee names and the
line each call is written on — the first hop is the entry function's declaring line rather than a call — for the
transport is the registration the writer runs on and the publisher's silence after
it, for the guard is the state and the line it is written on, and for the sink is the unguarded use at ``file:line``
(``facts.from_inputs`` writes the location into that answer, since a line number alone cannot be found in a tree). What
the gate refuses changed in one narrow place: a record that passes while quoting no evidence is refused with the fact it
silences, because a pass with nothing behind it is exactly the case the old sentence covered up.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .controls import OVERRIDES
from .manifest import (GATE_NO_IMPLEMENTER, OWNER_GATE_NO_IMPLEMENTER, implementer_of,
                       implementer_problem, owner_problem as owner_field_problem)
from .profile import PROFILE_PEER_KEX_RACE, Profile

ROLE_IMPLEMENTER = "implementer"   # the name the manifest records the implementer under, in either place
GATE_NO_OWNER = "the manifest names no owner"   # G6's wording for a manifest with no usable owner at all

#: G5's provenance, said where the gate finds no review on record. Nothing in deixon appends a ``reading`` or a
#: ``verdict``: the gates read them, the manifest accepts them from any actor, and only this suite's fixtures write
#: them. So a slice's review record is a hand-edited file, and a gate that did not say so let a 6/6 stand on evidence
#: whose only producer was the suite. Say it plainly rather than build the writer here.
NO_EVIDENCE_WRITER = ("no writer exists for this record: no tool in deixon appends a reviewer's reading or a "
                      "reviewer's verdict, so the record G5 reads is written by hand into the manifest")

#: G6's provenance, said where the gate finds no statement. The run used to append the sentence itself, and G6
#: then read it — a gate grading a record the run it was grading had just produced, so its wording half could
#: never fail on the product's own path and its pass counted nothing a second party supplied. The run appends
#: evidence only now; the sentence is appended by the manifest's owner, and nothing in deixon writes one.
NO_STATEMENT_WRITER = ("no writer exists for this record either: no tool in deixon appends a statement, so the "
                       "sentence G6 reads is written by hand into the manifest, by the manifest's owner")

GATE_NAMES = {
    "G1": "frozen vulnerable input and external fix match",
    "G2": "non-vacuous actual peer reachability",
    "G3": "confirmed null/unready fault and abort semantics",
    "G4": "controls and patched fix hold, negative conditions distinguished",
    "G5": "independent blind impact/CWE verdict",
    "G6": "exact wording and limits, appended by a manifest owner who is not the implementer",
}


@dataclass(frozen=True)
class Gate:
    id: str
    name: str
    passed: bool
    reason: str


@dataclass(frozen=True)
class ClaimWithLimits:
    """The one sentence a category claim may print, with the limits that must print beside it — one value.

    The owner's rule is that the narrowness travels with the claim at every restatement, so the claim is not a
    string: there is no way to hold the sentence alone and print it. ``str()`` renders the sentence and every
    limit, which is what a caller printing a claim gets, and the tool's own output renders the same pair in its
    ``claim`` field. Only 6/6 produces one, and it is composed here from the profile rather than read from any
    record, so the wording cannot drift from the profile's.
    """
    sentence: str
    limits: tuple[str, ...]

    def __str__(self) -> str:
        return f"{self.sentence} Not a general claim: " + "; ".join(self.limits) + "."


@dataclass(frozen=True)
class Admission:
    verdict: str                  # "security" | "temporal-only"
    gates: tuple[Gate, ...]
    failed: tuple[str, ...]
    claim: ClaimWithLimits | None  # the sentence and its limits together, only when 6/6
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


#: G2's four facts, as the gate's own pass reason names them.
#:
#: The pass used to be exactly these four clauses and nothing else, in one fixed sentence: it read the same for a slice
#: whose peer path was three resolved calls at one set of lines and for one whose path was two at another, so a reader
#: could not check a word of it and the printed reason could not move when the record did. Each clause is now followed by
#: the evidence the record carries for that fact (``gate_g2``), which is the record's own text rather than a summary of
#: it. The keys are the profile's obligation ids; an id this mapping does not name stands in as its own clause, so a
#: fact added to a profile still reaches a reason rather than dropping out of one.
G2_FACT_CLAUSES = {
    "peer-origin": "the peer reaches the fault site over resolved calls",
    "async-transport": "the writer runs on a completion listener, and nothing the publisher does after the "
                       "registration is recorded as a wait",
    "publish-before-assign": "a state the path to the fault site reads before the use is written on a line before "
                             "the registration, and is not the field the fault line reads",
    "null-sink": "the use is unguarded",
}


def _g2_clause(obligation_id: str) -> str:
    """How G2's reason names one of the facts: the clause for its id, or the id itself when there is none."""
    return G2_FACT_CLAUSES.get(obligation_id, obligation_id)


def gate_g2(m, profile: Profile) -> Gate:
    latest: dict[str, dict] = {}
    for r in m.of("obligation"):
        latest[r.get("id")] = r
    missing = [o.id for o in profile.obligations if o.id not in latest]
    failed = [o.id for o in profile.obligations if o.id in latest and not latest[o.id].get("passed")]
    # A pass is read for the fact behind it as well as for itself: a record that says "passed" and quotes nothing is
    # the one shape this gate cannot report, because its whole job here is to say what it read.
    quoted = {o.id: str(latest[o.id].get("evidence") or "").strip()
              for o in profile.obligations if o.id in latest}
    silent = [o.id for o in profile.obligations
              if o.id in latest and latest[o.id].get("passed") and not quoted[o.id]]
    if missing or failed or silent:
        parts = []
        if missing:
            parts.append(f"not answered: {', '.join(missing)}")
        for oid in failed:
            parts.append(f"{oid}: {latest[oid].get('missing') or 'failed'}")
        for oid in silent:
            parts.append(f"{_g2_clause(oid)}: the record passes and quotes no evidence for it, so this gate cannot "
                         f"say what it checked")
        return Gate("G2", GATE_NAMES["G2"], False, "; ".join(parts))
    return Gate("G2", GATE_NAMES["G2"], True,
                "; ".join(f"{_g2_clause(o.id)}: {quoted[o.id]}" for o in profile.obligations))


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


def _causality_problem(c, record: dict) -> str:
    """Why this variant's record does not show that the proof is causal, or ``""`` when it does.

    G4 used to read only ``outcome``/``violated``, and an outcome is a string: the ``temporal-only`` variant
    overrode a constant that occurred only as a ``CONSTANT`` and in the invariant that mentions it, so no step
    read it, the invariant turned to a tautology at the other value, and the variant "violated" the same property
    as a model it had not changed. The reading is recorded with the run (``controls.write_variants``, over the
    linter's own ``TLA-PHANTOM-CAUSALITY`` check) and the gate refuses on it: an override no transition reads is
    not a control, however clean its outcome string.

    A record that does not carry the reading at all is refused rather than passed: a hand-written manifest could
    otherwise omit the one field that tells a control from an override nobody read, which is where this gate was.
    """
    constant = next(iter(OVERRIDES[c.id]))
    unread = record.get("unread")
    if unread is None:
        return (f"{c.id}: the record does not say whether the overridden constant {constant} is read by a "
                f"transition, so the variant's outcome cannot be told from the main model's")
    return f"{c.id}: {unread}" if unread else ""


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
        if c.id in OVERRIDES:
            unread = _causality_problem(c, r)
            if unread:
                problems.append(unread)
        if r.get("outcome") != c.expect:
            problems.append(f"{c.id}: outcome {r.get('outcome')!r}, expected {c.expect!r}")
        if c.expect == "clean" and r.get("violated"):
            problems.append(f"{c.id}: expected clean, TLC violated {r.get('violated')!r}")
    temporal = latest.get("temporal-only") or {}
    if temporal and temporal.get("violated") == profile.property:
        problems.append("temporal-only: the security predicate was violated by the local-actor variant, so the "
                        "predicate does not distinguish a remote peer from a local caller")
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
                    "no reviewer's reading is recorded: the reading must be fixed before the verdict is shown. "
                    + NO_EVIDENCE_WRITER)
    if not verdicts:
        return Gate("G5", GATE_NAMES["G5"], False,
                    "a reviewer's reading is recorded but no verdict follows it. " + NO_EVIDENCE_WRITER)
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
    if accepted is not None and not problems:
        return Gate("G5", GATE_NAMES["G5"], True,
                    f"{accepted.get('actor')} (not the implementer) recorded its reading of model {model[:12]} "
                    f"before its verdict, blind, and accepted {profile.cwe}")
    # Every problem the manifest earned is the refusal, whether or not one verdict got through: an accepted
    # verdict beside a recorded self-review is not an independent review, and returning the pass here dropped the
    # list — the self-review was appended to ``problems`` and then thrown away with it.
    return Gate("G5", GATE_NAMES["G5"], False,
                "; ".join(dict.fromkeys(problems)) or "no reviewer's verdict accepted the category")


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


def _owner_identity(m) -> str:
    """The manifest's owner as this gate compares it: resolved through the manifest's own actor table.

    One side of a comparison is no comparison. The appender check below resolved the record's actor through
    ``named_by_actors`` and left the ``owner`` field as it was written, so a manifest whose owner is a role key —
    ``owner: "seat"``, the table naming ``seat`` → ``release-owner`` — compared the appender's resolved name
    against the key and refused every statement the manifest could carry, including the one the owner appended.
    Both sides go through the same rule now, which is also the rule ``owner_problem`` already read the owner by.
    """
    return _identity(named_by_actors(m.data.get("owner"), m))


def _appender_problem(record: dict, owner, owner_name: str, m) -> str:
    """Why this statement record was not appended by the manifest's owner, or ``""`` when it was.

    The rule is the owner's, applied to **every** statement record and not only the newest: the contract says the
    sentence is appended by the manifest's owner and by nobody else, so a record any other actor appended is a
    problem whether or not a later, properly appended one stands above it. The check read the newest record alone,
    which left the prose — ``manifest.py``'s "and by nobody else", this gate's own name — describing a rule one
    record wide: a run's sentence appended and then superseded was never looked at, and nothing said so.

    Both sides are resolved through the manifest's actor table (:func:`_owner_identity`), never one of them.
    """
    appended_by = record.get("actor")
    if _identity(named_by_actors(appended_by, m)) != owner_name:
        return (f"the statement at seq {record.get('seq')} was appended by {appended_by!r}, not by the manifest's "
                f"owner ({owner!r}): a sentence a run wrote to itself is not evidence that somebody else may make "
                f"the claim")
    return ""


def _limits_problems(record: dict, profile: Profile) -> list[str]:
    """Why this statement's limits are not exactly the profile's, or ``[]`` when they are.

    The check is symmetric — ``sorted(record['limits']) == sorted(profile.limits)`` — and was a subset test:
    every one of the profile's six non-claims had to be present and nothing looked at what else was. A statement
    carrying the six and a hedge of its own passed a gate whose pass said "all 6 limits", so the record could
    narrow the claim further than the profile allows and still be admitted. Now the set is the profile's: nothing
    missing, nothing added, nothing repeated.
    """
    limits = record.get("limits")
    if not isinstance(limits, list) or not all(isinstance(x, str) for x in limits):
        return [f"the statement's limits are not a list of the profile's non-claims: {limits!r}"]
    if sorted(limits) == sorted(profile.limits):
        return []
    absent = [x for x in profile.limits if x not in limits]
    extra = [x for x in limits if x not in profile.limits]
    problems = []
    if absent:
        problems.append(f"limits not carried: {', '.join(absent)}")
    if extra:
        problems.append(f"limits not in the profile: {', '.join(extra)}")
    if not problems:
        problems.append(f"the limits are not the profile's set: {len(limits)} entries for "
                        f"{len(profile.limits)} non-claims, with a repeat")
    return problems


def gate_g6(m, profile: Profile) -> Gate:
    tree, sink = m.data.get("tree") or {}, m.data.get("sink") or {}
    problems = []
    problem = owner_problem(m)
    if problem:
        problems.append(problem)
    stmt = m.of("statement")
    if not stmt:
        problems.append("no statement is recorded: the wording gate has nothing to check until a claim is made. "
                        + NO_STATEMENT_WRITER)
    else:
        owner, owner_name = m.data.get("owner"), _owner_identity(m)
        ordered = sorted(stmt, key=lambda r: r["seq"])
        # Who appended it is asked of every statement record, not of the newest alone: see _appender_problem.
        problems += [p for p in (_appender_problem(r, owner, owner_name, m) for r in ordered) if p]
        last = ordered[-1]
        want = profile.sentence(tree=tree.get("repo") or "repository", sha=tree.get("sha") or "",
                                sink=f"{sink.get('file')}:{sink.get('line')}")
        if last.get("text") != want:
            problems.append(f"the statement is not the allowed sentence: {last.get('text')!r}")
        problems.extend(_limits_problems(last, profile))
    return Gate("G6", GATE_NAMES["G6"], not problems,
                "; ".join(problems) if problems
                else f"the exact allowed sentence, exactly the {len(profile.limits)} limits, appended by the "
                     f"manifest's owner {m.data.get('owner')!r} (not the implementer)")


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
        claim = ClaimWithLimits(sentence, tuple(profile.limits))
        return Admission("security", gates, (), claim, str(claim))
    names = ", ".join(f"{g.id} ({g.name})" for g in gates if not g.passed)
    return Admission("temporal-only", gates, failed, None,
                     f"Temporal-only: the slice's temporal defect stands on its own evidence, and no security "
                     f"category is claimed, because {len(failed)} of 6 admission gates failed: {names}. "
                     f"No CWE is attributed.")
