"""The security manifest: one append-only record per slice, and the contract it holds.

**Location.** ``<root>/.deixon/security/<slice>.json`` — beside the spec it witnesses, in the tree's own
state folder, so a verdict is read with the tree it is about and a copy of the tree carries its evidence.

**Contract** (every field is required for the gate it feeds):

``schema``      ``deixon-security-manifest/1``
``profile``     the profile name (``security.profile``); ``slice`` the manifest's own name
``owner``       who may change the pinned input: ``tree``, ``fix``, ``sink``, ``actors``, ``profile``,
                ``owner``. Anyone may append evidence; only the owner may move the pins.
``tree``        ``repo``, ``sha`` (40 hex), ``source_sha256`` (the frozen snapshot's digest), ``snapshot``
                (where the frozen bytes are), ``url``
``fix``         ``sha`` (40 hex), ``match`` (``exact`` | ``partial`` | ``none``), ``source``
``sink``        ``file``, ``line``, ``symbol`` — the fault site the confirmation must name
``actors``      the four functions the profile's obligations relate: ``entry``, ``publisher``, ``writer``,
                ``sink`` (dotted, as the index names them)
``model``       ``module``, ``spec_sha256``, ``cfg``, ``property``
``obligations`` the fact results, appended one ``kind="obligation"`` record per obligation id
``confirmation`` ``id``, ``verdict``, ``at`` (file:line), ``abort`` (how the fault ends the session)
``controls``    one ``kind="control"`` record per control id with ``outcome`` and ``cfg``
``reviewers``   the review: one ``kind="reading"`` record (what the reviewer says the model does,
                written before any verdict) and one ``kind="verdict"`` record (``verdict``: ``real`` |
                ``not-real``, ``cwe``, ``blind``)
``statement``   the exact sentence printed, and ``limits`` the non-claims restated

**Order and actors.** Records are appended with a strictly increasing ``seq``. The reviewer's reading
must be appended by an actor **other than** ``actors.implementer``, and its ``verdict`` record must come
after it (a lower ``seq``), name the same ``model_sha256`` the reading named, and be written by the same
reviewer. That is how "the reading is fixed before the verdict is shown" is enforced rather than
promised: a verdict that precedes its own reading, or reads a different model, is refused at admission.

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
        verdicts, statements) may be appended by anyone."""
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
        if not d.get("owner"):
            problems.append("no owner: a manifest nobody may change its pins is not admissible")
        for name, value, pat in (("tree.sha", tree.get("sha"), _HEX40), ("fix.sha", fix.get("sha"), _HEX40),
                                 ("tree.source_sha256", tree.get("source_sha256"), _HEX64),
                                 ("model.spec_sha256", model.get("spec_sha256"), _HEX64)):
            if not isinstance(value, str) or not pat.match(value):
                problems.append(f"{name} is not a {'40-' if pat is _HEX40 else '64-'}hex digest: {value!r}")
        if fix.get("match") not in ("exact", "partial", "none"):
            problems.append(f"fix.match must be exact, partial or none: {fix.get('match')!r}")
        if not isinstance(sink.get("line"), int) or not sink.get("file"):
            problems.append("sink needs a file and an integer line")
        for role in ("entry", "publisher", "writer", "sink"):
            if not (d.get("actors") or {}).get(role):
                problems.append(f"actors.{role} is missing")
        if problems:
            raise ManifestError("; ".join(problems))
