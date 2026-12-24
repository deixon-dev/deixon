"""Detect optional integrations and record the person's choices.

Detection runs on every session start (a later manual install lights up
next time); offers happen once per integration (``offered`` is never
re-asked). Choices live in ``<root>/.deixon/integrations.yaml``.

``egm`` is the Elephant-Goldfish Model plugin, offered when its files or skills are seen; its choice carries
``options`` (``upstream``: start requirements from its design docs; ``downstream``: write deixon's constraints
for its reviewers). ``fresh-readers`` (after EGM's Goldfish) is never detected: it defaults on for longer documents (past
``DEFAULT_ON_OVER`` requirements in ``refine/readings.py``; record a no with ``set_integration``), smaller
documents opt in through the skill's once-asked
question, and when it is on the done-gates hold until the current document's readings are engine-run or waived
for the round. ``thread`` is
never detected either — no marker file says "this repo has a thread" — so its offer is made where the yes is
needed (``THREAD_OFFER``, and ``read_thread_source`` refuses until the choice is recorded).

**One record, five writers, one lock, and the lock's scope is the seam.** The file has five writers — the
thread read's hash record, ``set_choice``, ``note_egm_sources``, ``note_sdd_sources`` and ``note_lean_sources``
— and every one of them is the same shape, ``lock → _load → set its own key(s) → _save → replace → unlock``
(``_seam``): a lock that covered only the ``_save`` would still let two writers compute from the same stale copy
and lose one another's entry. The write touches exactly the entries it owns and never rewrites the file's other
keys with a freshly computed dict of its own; the ``_save`` publishes a same-directory temp file by
``os.replace``, so a reader sees the old file or the new one and never a half-written one. Where ``fcntl`` is
absent the flow refuses rather than writing unguarded (POSIX only: a Windows port is out of scope).
"""

from __future__ import annotations

import contextlib
import hashlib
import itertools
import os
from pathlib import Path

import yaml

from ..errors import Refusal
from ..layout import state_dir
from . import PETRA_TOOL_PREFIX
from .sdd import find_sdd_sources

try:
    import fcntl
except ImportError:  # pragma: no cover - a Windows port is out of scope; the refusal below is the behaviour
    fcntl = None  # type: ignore[assignment]

KNOWN = ("sdd", "petra", "egm", "fresh-readers", "thread", "lean")
OPTIONS = {"egm": ("upstream", "downstream")}

#: The offer ``thread`` gets. It is not detected, so the offer is made where the yes is needed: the reader
#: refuses with this sentence, and ``set_integration`` records the answer.
THREAD_OFFER = ("reading one markdown thread as a ledger of citations is the person's choice to make: ask them, then "
                "record it with set_integration(name='thread', enabled=true). Nothing is read before that.")

#: The offer ``lean`` gets. Like ``thread`` it is never auto-offered with a yes already; the reader refuses
#: with this sentence until ``set_integration(name='lean', enabled=true)`` records the person's answer.
LEAN_OFFER = ("reading a Lean package as requirements input is the person's choice to make: ask them, then "
              "record it with set_integration(name='lean', enabled=true). Nothing is read before that.")


class RecordLockRefused(Refusal):
    """The record's exclusive lock is unavailable, so a write would be unguarded (POSIX only)."""


def sha_text(text: str) -> str:
    """Short content hash for drift records (sha256, first 16 hex)."""
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def record_path(root: str | Path) -> Path:
    return state_dir(Path(root)) / "integrations.yaml"


def load_record(root: str | Path) -> dict:
    p = record_path(root)
    if not p.exists():
        return {"offered": [], "choices": {}, "options": {}, "egm_sources": {}, "sdd_sources": {},
                "thread_sources": {}, "lean_sources": {}}
    try:
        data = yaml.safe_load(p.read_text()) or {}
    except yaml.YAMLError as exc:
        raise Refusal(f"cannot parse {p}: {exc}")
    return {"offered": list(data.get("offered") or []), "choices": dict(data.get("choices") or {}),
            "options": dict(data.get("options") or {}), "egm_sources": dict(data.get("egm_sources") or {}),
            "sdd_sources": dict(data.get("sdd_sources") or {}),
            "thread_sources": dict(data.get("thread_sources") or {}),
            "lean_sources": dict(data.get("lean_sources") or {})}


@contextlib.contextmanager
def _locked(root: str | Path):
    """The one exclusive lock over ``integrations.yaml``, held from the ``_load`` to the ``os.replace``.

    The lock file ``integrations.yaml.lock`` is opened, locked with ``LOCK_EX`` and released in a ``finally``, and
    it is **left in place**: a lock file created and deleted per write races its own inode, so two flows can hold
    "the" lock on two different files. It is advisory, so it serialises the engine's own writers and nothing else.
    Refused where ``fcntl`` is absent rather than writing unguarded.
    """
    if fcntl is None:
        raise RecordLockRefused("the integrations record needs an exclusive lock and fcntl is not available: "
                                 "refusing to write it unguarded (POSIX only)")
    path = record_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(f"{path}.lock", os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


#: The temp file's suffix counter, so two writes in one process never pick the same name.
_TEMPS = itertools.count()


def _save(root: str | Path, rec: dict) -> None:
    """Publish the record: a temp file in the record's own directory, renamed on by ``os.replace``.

    The temp file is beside the record because ``os.replace`` is atomic only within a filesystem — a temp file in
    the system temp directory would cross a device and be a copy. It is unlinked in a ``finally``, so a raised
    exception leaves the record as it was rather than half rewritten.
    """
    path = record_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{next(_TEMPS)}.tmp")
    try:
        tmp.write_text(yaml.safe_dump(rec, sort_keys=True))
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def _seam(root: str | Path, edit) -> dict:
    """One writer's whole read-modify-write: ``lock → _load → edit its own entries → _save → unlock``.

    ``edit`` mutates the record it is handed; it sets exactly the entries its writer owns, so no writer can revert
    another's — and because the load happens inside the lock, no writer computes from a copy another writer is
    about to invalidate.
    """
    with _locked(root):
        rec = load_record(root)
        edit(rec)
        _save(root, rec)
        return rec


def note_sources(root: str | Path, key: str, hashes: dict[str, str]) -> dict[str, bool | None]:
    """Record one reader's files under ``key``, and say what the record held before the write.

    The answer is ``changed:`` in its three states — ``None`` with no entry for that path, ``False`` when the
    entry's hash equals the file's, ``True`` when it differs — read from the same locked load that writes the new
    hash, so a re-read of an edited file reports ``True`` and the next call reports ``False``.
    """
    found: dict[str, bool | None] = {}

    def edit(rec: dict) -> None:
        for rel, digest in hashes.items():
            before = rec[key].get(rel)
            found[rel] = None if before is None else before != digest
            rec[key][rel] = digest

    _seam(root, edit)
    return found


def chosen(root: str | Path, name: str) -> bool:
    """Whether the person said yes to ``name``. Read without the lock: a choice is set by ``set_choice``, which
    merges its own entry, so a stale copy of it can never be written back by a reader."""
    return bool(load_record(root)["choices"].get(name))


def detect(root: str | Path, peer_tools: list[str] | None = None) -> dict:
    """What is available, what is already chosen, and what is owed an offer.

    ``peer_tools`` are the calling agent's visible MCP tool names; a
    ``petra_*`` tool means Petra's solvers are loaded. The engine cannot
    see the peer list itself, so the agent passes it.
    """
    root = Path(root)
    rec = load_record(root)
    found = []
    sdd = find_sdd_sources(root)
    if sdd:
        kinds = sorted({s.kind for s in sdd})
        found.append({"name": "sdd", "detail": f"{', '.join(kinds)} specs in the repo"})
    peers = [t.casefold() for t in (peer_tools or [])]
    if any(t == "petra" or t.startswith(PETRA_TOOL_PREFIX) for t in peers):
        found.append({"name": "petra", "detail": "petra tools in the agent's tool list"})
    from .egm import drift, find_egm
    egm = find_egm(root, peer_tools)
    if egm.present:
        found.append({"name": "egm", "detail": "Elephant-Goldfish Model: " + "; ".join(
            egm.markers + (["egm skills in the agent's list"] if egm.peer else [])),
            "ask": "two questions: start the requirements from its design docs (upstream)? write deixon's "
                   "checked constraints for its reviewers (downstream)?"})
    from ..index.lean import lean_modules
    lean_mods = lean_modules(root)
    if lean_mods:
        found.append({"name": "lean", "detail": f"Lean package: {len(lean_mods)} module(s)"})
    names = [f["name"] for f in found]
    out = {"found": found, "choices": {n: rec["choices"].get(n) for n in names},
           "offers": [n for n in names if n not in rec["offered"]]}
    if rec["options"]:
        out["options"] = rec["options"]
    if rec["egm_sources"]:
        out["egm_drift"] = drift(root, rec["egm_sources"])
    if rec["sdd_sources"]:
        out["sdd_drift"] = drift(root, rec["sdd_sources"])
    if rec["thread_sources"]:
        out["thread_drift"] = drift(root, rec["thread_sources"])
    if rec["lean_sources"]:
        from .lean import drift as lean_drift
        out["lean_drift"] = lean_drift(root, rec["lean_sources"])
    return out


def set_choice(root: str | Path, name: str, enabled: bool, options: dict | None = None) -> dict:
    """Record the person's choice (and that the offer was made), with its options (``egm``: upstream, downstream).
    Refused for an unknown integration or option."""
    if name not in KNOWN:
        raise Refusal(f"unknown integration {name!r}; known: {', '.join(KNOWN)}")
    allowed = OPTIONS.get(name, ())
    bad = sorted(set(options or {}) - set(allowed))
    if bad:
        raise Refusal(f"unknown option(s) {', '.join(bad)} for {name}; known: {', '.join(allowed) or 'none'}")

    def edit(rec: dict) -> None:
        if name not in rec["offered"]:
            rec["offered"].append(name)
        rec["choices"][name] = bool(enabled)
        if allowed:
            rec["options"][name] = {o: bool(enabled) and bool((options or {}).get(o)) for o in allowed}

    return _seam(root, edit)


def note_egm_sources(root: str | Path, hashes: dict[str, str]) -> None:
    """The EGM docs a requirements run read, by hash: ``detect`` reports any that changed since (drift)."""
    note_sources(root, "egm_sources", hashes)


def note_sdd_sources(root: str | Path, hashes: dict[str, str]) -> None:
    """The SDD files an explicit read returned, by hash: ``detect`` reports drift since (same shape)."""
    note_sources(root, "sdd_sources", hashes)


def note_thread_sources(root: str | Path, hashes: dict[str, str]) -> dict[str, bool | None]:
    """The thread files a read returned, by hash, and what the record held before: ``changed:``'s three states.

    Same merge and same lock as the two notes above; the answer is why this one returns a value.
    """
    return note_sources(root, "thread_sources", hashes)


def note_lean_sources(root: str | Path, hashes: dict[str, str]) -> dict[str, bool | None]:
    """The Lean files a requirements read hashed, merged under the one lock without losing sibling keys."""
    return note_sources(root, "lean_sources", hashes)
