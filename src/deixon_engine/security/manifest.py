"""The security manifest: one append-only record per slice, and the contract it holds.

**Location.** ``<root>/.deixon/security/<slice>.json`` — beside the spec it witnesses, in the tree's own
state folder, so a verdict is read with the tree it is about and a copy of the tree carries its evidence.

**Contract** (every field is required for the gate it feeds):

``schema``      ``deixon-security-manifest/1``
``profile``     the profile name (``security.profile``); ``slice`` the manifest's own name
``owner``       who may change the pinned input: ``tree``, ``fix``, ``sink``, ``actors``, ``profile``,
                ``owner``. Anyone may append evidence; only the owner may move the pins. Like the actors it
                is a **non-empty string**, refused by ``owner_problem`` where it is written and where it is
                read, and never coerced into a name: a truthy owner of another type is the same defect as a
                truthy implementer of another type, and the gate that asks whether the owner is somebody
                else would read it as "nobody" and pass.
``tree``        ``repo``, ``sha`` (40 hex), ``source_sha256`` (the frozen snapshot's digest), ``snapshot``
                (where the frozen bytes are), ``url``
``fix``         ``sha`` (40 hex), ``match`` (``exact`` | ``partial`` | ``none``), ``source``
``sink``        ``file``, ``line``, ``symbol`` — the fault site the confirmation must name
``actors``      the four functions the profile's obligations relate: ``entry``, ``publisher``, ``writer``,
                ``sink`` (dotted, as the index names them), and ``implementer``: the session that wrote the
                slice. The implementer is required, pinned by the owner with the other actors, and it is the
                name the reviewer's reading is checked against. Every one of them is a **non-empty string**;
                a value of any other type is a malformed manifest, refused where it is checked and never
                coerced into a name. A coerced name is the worst of both: it is truthy, so a "the implementer
                is named" check passes, and it names nobody, so the independence checks it feeds compare
                against a string no session ever held. ``dispatch`` is the optional fifth: the framework-dispatch
                target for the abort fact's pinned shapes, an in-tree ``exceptionCaught`` beside ``actors.entry``.
                When it is absent the pinned shapes are unavailable and the abort check behaves as without it;
                when it is present it is a non-empty string like the rest, refused malformed here rather than
                read as a pin.
``model``       ``module``, ``spec_sha256``, ``cfg``, ``property``
``obligations`` the fact results, appended one ``kind="obligation"`` record per obligation id
``confirmation`` ``id``, ``verdict``, ``at`` (file:line), ``abort`` (how the fault ends the session)
``controls``    one ``kind="control"`` record per control id with ``outcome`` and ``cfg``
``reviewers``   the review: one ``kind="reading"`` record (what the reviewer says the model does,
                written before any verdict) and one ``kind="verdict"`` record (``verdict``: ``real`` |
                ``not-real``, ``cwe``, ``blind``)
``statement``   the exact sentence printed, and ``limits`` the non-claims restated — exactly the profile's set,
                nothing missing and nothing added — appended by the manifest's **owner**. G6 asks who appended it
                of every statement record the manifest holds, not of the newest alone, so a record any other
                actor appended is refused even when a later one is the owner's: a run's own sentence cannot be
                the evidence its own gate reads

**Order and actors.** Records are appended with a strictly increasing ``seq``. The reviewer's reading
must be appended by an actor **other than** the implementer — ``actors.implementer``, or the top-level
``implementer`` key an exported slice carries — and its ``verdict`` record must come after it (a lower
``seq``), name the same ``model_sha256`` the reading named, and be written by the same reviewer. That is
how "the reading is fixed before the verdict is shown" is enforced rather than promised: a verdict that
precedes its own reading, or reads a different model, is refused at admission. Names are compared as
identities: a spelling of the implementer's name is the implementer, and so is the role word.

**The statement.** The sentence is appended by the manifest's **owner**, and by nobody else: G6 checks the
wording and the limits of the newest statement, and checks who appended it on **every** statement record the
manifest holds — the rule the words above state is the rule the gate applies, so a record a run appended and a
later, owner-appended one superseded is refused rather than overlooked. ``security.admission.run`` appends
evidence only — it used to write this record on a condition that had already found the other five gates green, so
the gate that read it was checking the run's own output and could not fail on the product's path. Nothing in
deixon appends a statement, so a slice's statement is a hand-written record like its reviewer's reading, and G6's
refusal for a missing one says so.

Nothing here is a security verdict on its own. The manifest records evidence; ``security.gates`` decides
what the evidence admits.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

SCHEMA = "deixon-security-manifest/1"
FENCES = ("tree", "fix", "sink", "actors", "profile", "owner")
KINDS = ("obligation", "control", "confirmation", "reading", "verdict", "statement", "pin")
ACTOR_ROLES = ("entry", "publisher", "writer", "sink")
NO_IMPLEMENTER = ("no implementer: a manifest that does not name who wrote the slice cannot show that its "
                  "reviewer was somebody else, so actors.implementer is required")
GATE_NO_IMPLEMENTER = "the manifest names no implementer (actors.implementer)"
OWNER_GATE_NO_IMPLEMENTER = "the manifest names no implementer"
OWNER_ABSENT = "no owner: a manifest nobody may change its pins is not admissible"
_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


class ManifestError(ValueError):
    """A manifest that breaks the contract: refused, never silently repaired."""


def path_for(root: str | Path, slice_name: str) -> Path:
    """The manifest's file: a declared state path (``layout.STATE_KINDS``), never a hand-built folder."""
    from ..layout import state_path
    return state_path(root, "security", f"{slice_name}.json")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _actor_problem(where: str, value, *, missing: str | None = None) -> str:
    """Why ``value`` is not a usable actor name, or ``""`` when it is one.

    An actor is a name, and a name is a non-empty string — no other type is read, and none is coerced into
    one. Anything else (a dict, a list, a number, ``True``) is a malformed manifest: refused here, with the
    type it actually was, so a caller reading the refusal knows the shape it must fix.
    """
    if value is None:
        return missing or f"{where} is missing"
    if isinstance(value, str) and not value.strip():
        return f"{where} is an empty string: an actor must be a non-empty string"
    if isinstance(value, str):
        return ""
    # A name is a string. Anything else reaches here and is refused with the type it actually was; the branch is
    # the refusal itself, so a manifest carrying a dict cannot fall through to "an actor is named".
    return (f"{where} is not a name but a {type(value).__name__} ({value!r}): an actor must be a non-empty string")


def _implementer_slot(data: dict) -> tuple[str, object]:
    """Where this manifest records the implementer, and the value as written: its actors table or the top level.

    One place, so the accessor, the contract check and the gates cannot disagree about which field they read —
    ``actors.implementer`` when the table carries that key, the top-level ``implementer`` an older exported
    slice carries otherwise.
    """
    d = data or {}
    actors = d.get("actors")
    if isinstance(actors, dict) and "implementer" in actors:
        return "actors.implementer", actors["implementer"]
    return "implementer", d.get("implementer")


def implementer_of(data: dict) -> str:
    """Who implemented the slice, as the manifest records it, or ``""`` when it names nobody.

    The contract puts it with the actors (``actors.implementer``): it is an input about who wrote the code, so it
    is pinned by the owner beside the functions the obligations relate. A slice exported before that key existed
    carries the same name at the top level. One accessor reads either, so the gate that refuses a reviewer who is
    the implementer and the contract check that refuses a manifest naming nobody cannot disagree about where the
    field lives — which is how a gate came to read a field no writer ever set.

    **No coercion.** The value is returned only when it is a string, with its surrounding space set aside; a value
    of any other type is ``""``, exactly as a missing one is. ``str()`` here turned a dict into a truthy bogus name
    that satisfied "an implementer is named" and compared equal to nobody, so a malformed manifest reached an
    admission and scored six of six. A shape that cannot be read as a name is not a name.
    """
    _where, value = _implementer_slot(data)
    return value.strip() if isinstance(value, str) else ""


def implementer_problem(data: dict, *, missing: str = NO_IMPLEMENTER) -> str:
    """Why this manifest names no usable implementer, or ``""`` when it names one.

    One rule in one place: :meth:`Manifest.validate_pins` refuses the manifest on it, and both independence gates
    (G5's reviewer, G6's owner) refuse on it, so a manifest that names nobody and a manifest that names a dict are
    the same refusal at every site rather than three different readings of one field.
    """
    d = data or {}
    actors = d.get("actors")
    if actors is not None and not isinstance(actors, dict):
        return f"actors is not an object but a {type(actors).__name__} ({actors!r}): no implementer can be read"
    where, value = _implementer_slot(d)
    return _actor_problem(where, value, missing=missing)


def owner_problem(data: dict, *, missing: str = OWNER_ABSENT) -> str:
    """Why this manifest names no usable owner, or ``""`` when it names one.

    The owner is who may move the pins and who may make the claim, so it is a name like the actors and is read
    like one: a non-empty string, and nothing else. The check used to be truthiness — ``if not owner`` — which
    passes every non-string shape there is: a dict, a list, a number, ``True`` and a run of spaces are all
    truthy, so a manifest whose ``owner`` was any of them passed the contract and then passed G6, because the
    independence test read the coerced shape as nobody and nobody is trivially somebody other than the
    implementer. The type is the check, and the refusal names the field and the type it actually was.

    One rule in one place: :meth:`Manifest.validate_pins` refuses the manifest on it, and G6 refuses the claim
    on it, so the contract check that writes a manifest and the gate that reads one cannot disagree about who
    the owner is.
    """
    value = (data or {}).get("owner")
    if value is None:
        return missing
    if isinstance(value, str):
        return "" if value.strip() else missing
    return (f"owner is not a name but a {type(value).__name__} ({value!r}): the owner must be a non-empty string")


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


@dataclass
class Manifest:
    """A slice's manifest. Load with :meth:`load` or start one with :meth:`create`; append with
    :meth:`record`; the gates read it, nothing repairs it."""
    root: Path
    name: str
    data: dict = field(default_factory=dict)

    # -- lifecycle ---------------------------------------------------------------------------------
    @classmethod
    def create(cls, root: str | Path, name: str, *, profile: str, owner: str, tree: dict, fix: dict,
               sink: dict, actors: dict, model: dict) -> "Manifest":
        m = cls(Path(root), name, {"schema": SCHEMA, "slice": name, "profile": profile, "owner": owner,
                                   "seq": 0, "records": []})
        m.data.update(tree=tree, fix=fix, sink=sink, actors=actors, model=model)
        m.validate_pins()
        m.save()
        return m

    @classmethod
    def load(cls, root: str | Path, name: str) -> "Manifest":
        p = path_for(root, name)
        if not p.exists():
            raise ManifestError(f"no security manifest at {p}")
        return cls(Path(root), name, json.loads(p.read_text()))

    def save(self) -> Path:
        p = path_for(self.root, self.name)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.data, indent=1, sort_keys=True) + "\n")
        return p

    # -- records -----------------------------------------------------------------------------------
    def pin(self, actor: str, **fields) -> dict:
        """Move one or more pins (``tree``, ``fix``, ``sink``, ``actors``, ``profile``, ``owner``).

        Owner-only, and recorded: a pin nobody else may move is the point of naming an owner, and the record
        is how a reader sees who moved it. Evidence (obligations, controls, confirmations, readings,
        verdicts) may be appended by anyone; a ``statement`` is the one record G6 attributes, so it is
        appended by the owner."""
        bad = sorted(set(fields) - set(FENCES))
        if bad:
            raise ManifestError(f"{', '.join(bad)} is not a pin; pins are {', '.join(FENCES)}")
        if actor != self.data.get("owner"):
            raise ManifestError(f"only the manifest owner ({self.data.get('owner')!r}) may move a pin; "
                                f"{actor!r} may append evidence")
        self.data.update(fields)
        return self.record("pin", actor, fields=sorted(fields))

    def record(self, kind: str, actor: str, **fields) -> dict:
        """Append one record with the next ``seq``. A ``pin`` record is owner-only; evidence is not."""
        if kind not in KINDS:
            raise ManifestError(f"unknown record kind {kind!r}; known: {', '.join(KINDS)}")
        if not actor or not isinstance(actor, str):
            raise ManifestError("every record names its actor")
        if kind == "pin" and actor != self.data.get("owner"):
            raise ManifestError(f"only the manifest owner ({self.data.get('owner')!r}) may record a pin change; "
                                f"{actor!r} may append evidence")
        seq = int(self.data.get("seq", 0)) + 1
        rec = {"seq": seq, "kind": kind, "actor": actor, **fields}
        self.data["seq"] = seq
        self.data.setdefault("records", []).append(rec)
        return rec

    def of(self, kind: str) -> list[dict]:
        return [r for r in self.data.get("records", []) if r.get("kind") == kind]

    def last(self, kind: str, key: str, value) -> dict | None:
        """The newest record of ``kind`` whose ``key`` equals ``value``."""
        hit = None
        for r in sorted(self.of(kind), key=lambda r: r["seq"]):
            if r.get(key) == value:
                hit = r
        return hit

    # -- contract checks ---------------------------------------------------------------------------
    def validate_pins(self) -> None:
        d = self.data
        tree, fix, sink, model = d.get("tree") or {}, d.get("fix") or {}, d.get("sink") or {}, d.get("model") or {}
        problems = []
        if d.get("schema") != SCHEMA:
            problems.append(f"schema must be {SCHEMA!r}")
        if d.get("profile") not in ("peer-kex-race",):
            problems.append(f"unknown profile {d.get('profile')!r}")
        problem = owner_problem(d)
        if problem:
            problems.append(problem)
        for name, value, pat in (("tree.sha", tree.get("sha"), _HEX40), ("fix.sha", fix.get("sha"), _HEX40),
                                 ("tree.source_sha256", tree.get("source_sha256"), _HEX64),
                                 ("model.spec_sha256", model.get("spec_sha256"), _HEX64)):
            if not isinstance(value, str) or not pat.match(value):
                problems.append(f"{name} is not a {'40-' if pat is _HEX40 else '64-'}hex digest: {value!r}")
        if fix.get("match") not in ("exact", "partial", "none"):
            problems.append(f"fix.match must be exact, partial or none: {fix.get('match')!r}")
        if not isinstance(sink.get("line"), int) or not sink.get("file"):
            problems.append("sink needs a file and an integer line")
        actors = d.get("actors")
        if not isinstance(actors, dict):
            problems.append(f"actors must be an object naming entry, publisher, writer, sink and implementer: "
                            f"{type(actors).__name__} ({actors!r})")
            actors = {}
        for role in ACTOR_ROLES:
            problem = _actor_problem(f"actors.{role}", actors.get(role))
            if problem:
                problems.append(problem)
        problem = implementer_problem(d, missing=NO_IMPLEMENTER)
        if problem:
            problems.append(problem)
        if isinstance(actors, dict) and "dispatch" in actors:
            problem = _actor_problem("actors.dispatch", actors.get("dispatch"))
            if problem:
                problems.append(problem)
        if problems:
            raise ManifestError("; ".join(problems))
