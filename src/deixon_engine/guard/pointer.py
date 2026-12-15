"""The registered golden store: one pointer per repository, and the one resolver that reads it.

A repository registers its store once, in ``<pkg>/.deixon/golden.json``::

    {"store": "<path to the store file>", "pkg": "<pkg>"}

``guard.hook install --store S --pkg P`` writes it, so the person's install is the registration. Every consumer
(``review_diff``'s golden block, the post-commit hook's review section, the pre-push gate, and later the
``golden_*`` tools) reads this pointer; an explicit ``store`` argument still wins, and says so (``source``).

The pointer's path is also the store's documented home, so registration refuses rather than write over one
(``register_store``): a whole-tree registration lands exactly on ``.deixon/golden.json``, where the manual tells a
person to keep the store.

The pointer is repository state, not a person's decision: it says where the baseline lives, never what was approved.
It is declared in ``layout.STATE_KINDS`` as class ``repo`` for that reason, so it is never copied into an approval
snapshot or the registry's decision state.

A store path is stored as given and resolved against the repository root when read, so a repository can register a
path relative to itself. Nothing here reads the store's contents: that is the consumer's job.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..errors import Refusal
from ..layout import STATE, state_path

POINTER = "golden.json"
#: how deep under the root a package folder is looked for (a package is a directory holding the state folder)
DEPTH = 2


class PointerRefused(Refusal):
    """The registration would write over a golden store, or record the pointer as its own store.

    ``install`` is the registration (a person following the manual runs it), so it is the one place that can stop
    this before the store is gone: a store written at ``<pkg>/.deixon/golden.json`` is the store's documented home
    *and* the pointer's, and a silent overwrite destroys a baseline of any size.
    """


def holds_a_store(path: str | Path) -> bool:
    """Whether ``path`` already holds a golden store: it parses as a JSON object and has ``slices`` or ``properties``.

    The same test the review's ``load`` refuses on, and the same pair of keys ``approve`` always writes. A file that
    does not parse is not a store (a pointer does not parse as one either: it holds ``store``/``pkg``), so an install
    over a truncated file is left alone here and reported by the review when it reads that file.
    """
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and bool({"slices", "properties"} & set(data))


def pointer_path(root: str | Path, pkg: str = "") -> Path:
    """Where this repository's pointer lives: ``<root>/<pkg>/.deixon/golden.json`` (``pkg=""``: the whole tree)."""
    return state_path(Path(root) / pkg, POINTER) if pkg else state_path(root, POINTER)


def pointer_files(root: str | Path) -> list[Path]:
    """The pointers that exist under ``root``, shallowest first. A repository registers one; several mean a
    mis-registration, and the resolver names the one it used rather than giving up silently."""
    root = Path(root)
    out = []
    for depth in range(DEPTH + 1):
        found = [root / STATE / POINTER] if depth == 0 else \
            sorted(root.glob("/".join(["*"] * depth) + f"/{STATE}/{POINTER}"))
        out += [p for p in found if p.is_file()]
    return out


def register_store(repo: str | Path, pkg: str, store: str | Path) -> Path:
    """Record ``store`` as this repository's golden store for ``pkg``. Returns the pointer's path.

    Refuses (``PointerRefused``) rather than write over a golden store, and refuses to record the pointer as its own
    store. Both are the same failure seen twice: a whole-tree registration (``pkg=""``) puts the pointer exactly where
    the manual tells a person to keep the store, ``.deixon/golden.json``, and writing it there destroys the baseline
    and leaves a pointer that resolves to itself, so every later review refuses "approves nothing".
    """
    p = pointer_path(repo, pkg)
    if holds_a_store(p):
        raise PointerRefused(
            f"refusing to register the golden pointer at {p}: it already holds a golden store (it parses and has "
            f'"slices" or "properties"), and the pointer would overwrite the store it names. Keep the store where it '
            f"is and register the package it belongs to (--pkg <pkg>, whose pointer is "
            f"{pointer_path(repo, '<pkg>')}), or move the store to another path and install again with that --store")
    target = Path(store) if Path(store).is_absolute() else Path(repo) / store
    if target.resolve() == p.resolve():
        raise PointerRefused(
            f"refusing to register {target} as the golden store: that is the pointer's own path, so the pointer "
            f"would name itself and every review would refuse \"approves nothing\". Pass the store's path, not the "
            f"pointer's (the pointer is {p})")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"store": str(store), "pkg": pkg}, indent=1) + "\n")
    return p


def read_pointer(path: Path, root: str | Path) -> tuple[Path, str] | None:
    """``(store path, pkg)`` from one pointer file, or None when it does not parse or names no store. A relative
    store path resolves against ``root``."""
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not data.get("store"):
        return None
    store = Path(str(data["store"]))
    return (store if store.is_absolute() else Path(root) / store), str(data.get("pkg") or "")


def golden_of(root: str | Path) -> tuple[Path, str, str] | None:
    """This repository's registered golden store: ``(store path, pkg, source)``, or None when nothing is registered.

    ``source`` is ``"pointer <rel>"``, the pointer read, so a review can say which registration it used. The
    shallowest pointer wins (a whole-tree registration over a package's), which is the order they are looked for in.
    """
    root = Path(root)
    for p in pointer_files(root):
        hit = read_pointer(p, root)
        if hit is not None:
            return hit[0], hit[1], f"pointer {p.relative_to(root).as_posix()}"
    return None
