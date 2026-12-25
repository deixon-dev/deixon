"""Where code mode's files live in the repository under examination.

The state folder is ``.deixon/``, beside the code it describes (state folders under any
other name, including those of earlier versions, are ignored, never read).

- A module's specs, mapping and coverage live **with the module's code**:
  ``<module dir>/.deixon/`` (for a bundle, the directory of its first member), so a
  clone that brings the module brings its spec.
- Published interfaces live in one well-known directory, small enough for every clone to
  carry: ``<root>/.deixon/interfaces/<bundle>/``.
- A client's assumptions about a missing neighbour live on the client's side:
  ``<module dir>/.deixon/assumed/<neighbour bundle>/`` — never published.
- Deployment models: ``<root>/.deixon/deployment/<service>/<profile>.json``.
- A shared census, when one exists: ``<root>/.deixon/shared-census.json``.
"""

from __future__ import annotations

import os
import re
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

import yaml

from .errors import Refusal, StateTreeRefused, UndeclaredState
from .index.python import CodeIndex, bundle_name
from .registry.folder import Registry, open_registry


JAVA_BUILD_FILES = ("pom.xml", "build.gradle", "build.gradle.kts")
STATE = ".deixon"                                      # the one state folder

#: every kind of state the engine writes.
#: Each entry is (path pattern, class, scope, format, writer). A pattern segment is a literal name, "*" (any one
#: segment: bundle names, slice ids, hand-off names) or "*.ext" (any one segment with that suffix). Classes:
#: contract (read across modules or teams), repo (versioned with the code), decision (person-decided), cache
#: (rebuildable). No secret-class kind lives under a state folder (driver.key stays in the working directory).
#: Module-scope entries never route through state_path (module_spec_dir + join); they are declaration only.
STATE_KINDS = (
    # decision, exact: DECISION_STATE derives from these, in this order.
    (("answers.yaml",), "decision", "tree", "yaml", "deploy/answers.py"),
    (("answers.json",), "decision", "tree", "json", "deploy/answers.py"),
    (("policy.yaml",), "decision", "tree", "yaml", "survey/policy.py"),
    (("scenarios.jsonl",), "decision", "tree", "jsonl", "refine/scenarios.py"),
    (("questions.jsonl",), "decision", "tree", "jsonl", "refine/questions.py"),
    (("deployment",), "decision", "tree", "dir", "deploy/store.py"),
    (("driver.json",), "decision", "tree", "json", "driver/envelope.py"),
    (("driver.pub",), "decision", "tree", "text", "driver/__main__.py"),
    (("driver-envelopes",), "decision", "tree", "dir", "driver/backing.py"),
    (("slices", "choices.jsonl"), "decision", "tree", "jsonl", "survey/slices.py"),
    (("blanket.json",), "decision", "tree", "json", "deploy/blanket.py"),
    (("workflow", "recovered.json"), "decision", "tree", "json", "workflow/recover.py"),
    (("workflow", "waivers.jsonl"), "decision", "tree", "jsonl", "workflow/active.py"),
    # decision, patterns (declared; the redirect below is exact-path, so these do not join it).
    (("deployment", "*", "*.json"), "decision", "tree", "json", "deploy/store.py"),
    (("driver-envelopes", "*.json"), "decision", "tree", "json", "driver/backing.py"),
    (("slices", "*.yaml"), "decision", "tree", "yaml", "survey/slices.py"),
    # contract.
    (("interfaces",), "contract", "tree", "dir", "compose/interfaces.py"),
    (("interfaces", "*"), "contract", "tree", "dir", "compose/interfaces.py"),
    (("greenfield_pins.json",), "contract", "tree", "json", "refine/compose.py"),
    # the finding contract: one entry per fingerprint with its shape history and sightings, the round
    # records the next round's denominator is read from, and the append-only disposition log (§2.5).
    (("findings",), "contract", "tree", "dir", "findings/store.py"),
    # repo.
    (("answers-frozen.json",), "repo", "tree", "json", "refine/frozen.py"),
    (("asked.jsonl",), "repo", "tree", "jsonl", "elicitations.py"),
    (("judge.jsonl",), "repo", "tree", "jsonl", "judge/__init__.py"),
    (("stateless.json",), "repo", "tree", "json", "refine/begin.py"),
    # where this repository's golden store lives ({"store", "pkg"}). Repository state, never a decision: a machine
    # path must not be copied into an approval snapshot or the registry's decision state.
    (("golden.json",), "repo", "tree", "json", "guard/hook.py"),
    (("entry.json",), "repo", "tree", "json", "refine/begin.py"),
    (("skeleton",), "repo", "tree", "dir", "skeleton/regen.py"),
    (("skeleton", "*"), "repo", "tree", "text", "skeleton/regen.py"),
    (("regen-waivers.jsonl",), "repo", "tree", "jsonl", "skeleton/regen.py"),
    (("blocks.jsonl",), "repo", "tree", "jsonl", "workflow/blocks.py"),
    (("intent-refined.jsonl",), "repo", "tree", "jsonl", "refine/intent.py"),
    (("reviews.jsonl",), "repo", "tree", "jsonl", "review/report.py"),
    (("drafts.jsonl",), "repo", "tree", "jsonl", "review/prose.py"),
    (("slices",), "repo", "tree", "dir", "survey/slices.py"),
    (("slices", "lazy.jsonl"), "repo", "tree", "jsonl", "review/lazy.py"),
    (("slices", "drift.jsonl"), "repo", "tree", "jsonl", "review/drift_queue.py"),
    (("slices", "handoffs.jsonl"), "repo", "tree", "jsonl", "review/handoffs.py"),
    (("slices", "client_rechecks.jsonl"), "repo", "tree", "jsonl", "review/handoffs.py"),
    (("slices", "proposals.json"), "repo", "tree", "json", "survey/slices.py"),
    (("lazy",), "repo", "tree", "dir", "mcp/server.py"),
    (("lazy", "*"), "repo", "tree", "dir", "mcp/server.py"),
    (("workflow",), "repo", "tree", "dir", "workflow/active.py"),
    (("workflow", "active.json"), "repo", "tree", "json", "workflow/active.py"),
    (("workflow", "approved.json"), "repo", "tree", "json", "workflow/active.py"),
    (("workflow", "splits.jsonl"), "repo", "tree", "jsonl", "workflow/split.py"),
    (("sweep.json",), "repo", "tree", "json", "survey/report.py"),
    (("first_look_checks.json",), "repo", "tree", "json", "survey/report.py"),
    (("firstlook.json",), "repo", "tree", "json", "survey/firstlook.py"),
    (("shared-census.json",), "repo", "tree", "json", "survey/census.py"),
    (("requirements-seen.json",), "repo", "tree", "json", "refine/ledger.py"),
    (("readings",), "repo", "tree", "dir", "refine/readings.py"),
    (("readings", "*.jsonl"), "repo", "tree", "jsonl", "refine/readings.py"),
    (("readings", "engine"), "repo", "tree", "dir", "refine/readings.py"),
    (("handoff",), "repo", "tree", "dir", "workflow/handoff.py"),
    (("handoff", "*"), "repo", "tree", "dir", "workflow/handoff.py"),
    (("archive",), "repo", "tree", "dir", "workflow/archive.py"),
    (("archive", "*"), "repo", "tree", "dir", "workflow/archive.py"),
    (("features",), "repo", "tree", "dir", "refine/features.py"),
    (("features", "*"), "repo", "tree", "dir", "refine/features.py"),
    (("issues",), "repo", "tree", "dir", "diagnostics/bundle.py"),
    (("issues", "*"), "repo", "tree", "dir", "diagnostics/bundle.py"),
    (("datamodel",), "repo", "tree", "dir", "datamodel/model.py"),
    (("datamodel", "*"), "repo", "tree", "text", "datamodel/model.py"),
    (("integrations.yaml",), "repo", "tree", "yaml", "integrations/record.py"),
    (("reproductions.jsonl",), "repo", "tree", "jsonl", "repro.py"),
    (("findings.jsonl",), "repo", "tree", "jsonl", "repro.py"),
    (("confirmations.jsonl",), "repo", "tree", "jsonl", "confirm_java.py"),
    (("verify-fix.jsonl",), "repo", "tree", "jsonl", "verify_fix.py"),
    # the product-SIM single-project log: append-only, written from existing artefacts
    # (disposition rulings and golden intake), read at the proposer and selector points;
    # the archive holds lines compaction folded, verbatim, with the digest in the live file.
    (("sim-log.jsonl",), "repo", "tree", "jsonl", "guard/jit.py"),
    (("sim-log.archive.jsonl",), "repo", "tree", "jsonl", "guard/jit.py"),
    # the one exclusive lock every SIM-log writer holds; left in place, never committed.
    (("sim-log.lock",), "cache", "tree", "text", "guard/jit.py"),
    (("security",), "repo", "tree", "dir", "security/manifest.py"),
    (("security", "*.json"), "repo", "tree", "json", "security/manifest.py"),
    # the tree's stable identity for registry entries. Generated, not decided; never
    # committed knowingly (two clones sharing one would read as one tree: delete and regenerate).
    (("root_id",), "repo", "tree", "text", "layout.py"),
    # cache.
    (("cache",), "cache", "tree", "dir", "mcp/server.py, index/rawcache.py"),
    (("cache", "*"), "cache", "tree", "text", "mcp/server.py, index/rawcache.py"),
    # module scope: beside the module's code (declaration only; never routed via state_path).
    (("*.tla",), "repo", "module", "tla", "mcp/server.py"),
    (("*.cfg",), "repo", "module", "text", "mcp/server.py"),
    (("mapping.json",), "repo", "module", "json", "mcp/server.py"),
    (("revisits.json",), "repo", "module", "json", "skeleton/regen.py"),
    (("assumed",), "repo", "module", "dir", "compose/interfaces.py"),
    (("assumed", "*"), "repo", "module", "dir", "compose/interfaces.py"),
)


def _is_exact(pattern: tuple[str, ...]) -> bool:
    return all("*" not in seg for seg in pattern)


def match_kind(parts: tuple[str, ...] | list[str]) -> tuple | None:
    """The STATE_KINDS entry for tree-scope ``parts`` (most specific wins), else None.

    Module-scope entries never match: module files do not route through state_path.
    """
    parts = tuple(parts)
    best, best_spec = None, -1
    for entry in STATE_KINDS:
        pattern, _cls, scope = entry[0], entry[1], entry[2]
        if scope != "tree" or len(pattern) != len(parts):
            continue
        for pat, seg in zip(pattern, parts):
            if pat == "*":
                continue
            if pat.startswith("*."):
                if not (seg.endswith(pat[1:]) and len(seg) > len(pat) - 1):
                    break
                continue
            if pat != seg:
                break
        else:
            spec = sum(1 for s in pattern if "*" not in s)
            if spec > best_spec:
                best, best_spec = entry, spec
    return best


def state_dir(base: str | Path, root: str | Path | None = None) -> Path:
    """``base``'s state folder: ``.deixon/``. ``root`` is accepted and ignored (it once
    picked the old folder for module trees)."""
    return Path(base) / STATE


def require_state_dir(base: str | Path) -> Path:
    """``base``'s state folder, refused when it exists but is not a directory.

    A ``.deixon`` that is a file, a symlink to anything that is not a directory, or a dangling
    symlink refuses by name (``StateTreeRefused``) rather than being read as "no state" — that
    absence is an answer a gate downstream would accept — or left as a bare ``NotADirectoryError``
    at the tool boundary. A symlink to a directory is fine: it is the portable way to share one
    state folder."""
    sd = state_dir(base)
    if os.path.lexists(sd) and not sd.is_dir():
        raise StateTreeRefused(
            f"{sd.name} is not a directory here, so the engine cannot read or write the state "
            f"it records under it; repair or remove it")
    return sd


#: the person-decided state
#: under a tree's state folder. A review of base -> head reads these from the base (``decisions_from``): the head's
#: code is under review, its decisions are not yet accepted. One home: ``review/decisions.py`` diffs these same paths.
#: Judgement (screen verdicts in ``choices.jsonl``) counts as decided; checker verdicts on this change do not:
#: ``slices/lazy.jsonl`` holds what ``confirm_on_both``/``alloy_on_both`` found on the head, the review's own evidence.
#: derived from STATE_KINDS (class == "decision", exact paths only, manifest order). Pattern decision entries
#: (deployment files, envelope files, slice briefs) do not join the redirect, which stays exact-path.
DECISION_STATE = tuple(e[0] for e in STATE_KINDS if e[1] == "decision" and _is_exact(e[0]))

_DECISIONS_FROM: ContextVar[tuple] = ContextVar("deixon_decisions_from", default=())


def is_decision(parts: tuple[str, ...]) -> bool:
    return any(tuple(parts[:len(d)]) == d for d in DECISION_STATE)


@contextmanager
def decisions_from(tree: str | Path, base: str | Path):
    """While open, every read of person-decided state under ``tree`` (``state_path(tree, ...)`` for a path in
    ``DECISION_STATE``) resolves under ``base`` instead. Open it around reads only: a write inside it lands in the
    base's state folder."""
    pair = (Path(tree).resolve(), Path(base).resolve())
    token = _DECISIONS_FROM.set(_DECISIONS_FROM.get() + (pair,))
    try:
        yield
    finally:
        _DECISIONS_FROM.reset(token)


def state_rel(base: str | Path, *parts: str) -> str:
    """``state_path(base, *parts)`` for display: relative to the tree it resolves in, and marked when that is the
    base of a review."""
    base = Path(base)
    other = _decisions_root(base) if parts and is_decision(parts) else None
    p = state_path(base, *parts)
    return p.relative_to(other or base).as_posix() + (" (the base's)" if other is not None else "")


def decisions_redirected(base: str | Path) -> bool:
    """Whether ``base``'s person-decided state is being read from another tree (a write would land there)."""
    return _decisions_root(Path(base)) is not None


def _decisions_root(base: Path) -> Path | None:
    pairs = _DECISIONS_FROM.get()
    if not pairs:
        return None
    rb = base.resolve()
    return next((b for t, b in pairs if t == rb), None)


def _state_path_inner(base: str | Path, parts: tuple[str, ...], *, route: bool) -> Path:
    base = Path(base)
    entry = match_kind(parts)
    assert entry is not None  # the public gates refuse undeclared parts before delegating
    if parts and is_decision(parts):
        other = _decisions_root(base)
        if other is not None:
            base = other
    if route and entry[1] == "contract" and entry[0] and entry[0][0] == "interfaces":
        routed = _registry_route(base, parts)
        if routed is not None:
            return routed
    return state_dir(base).joinpath(*parts)


def tree_state_path(base: str | Path, *parts: str) -> Path:
    """``state_path`` without registry routing: always the tree's own state folder.

    The tree-copy writers (publish, the library fallback) use this; readers that should
    see shared contracts use ``state_path``."""
    parts = tuple(parts)
    if match_kind(parts) is None:
        raise UndeclaredState(parts)
    return _state_path_inner(base, parts, route=False)


def state_path(base: str | Path, *parts: str) -> Path:
    """``base/.deixon/<parts>``. Inside ``decisions_from``, a person-decided path under the
    reviewed tree resolves under the base. Refuses
    ``UndeclaredState`` when ``parts`` matches no STATE_KINDS entry: an engine bug, or a new kind to declare.
    With a registry configured, the ``interfaces`` contract kinds resolve into it instead of the tree
    (``greenfield_pins.json`` stays tree-local: its registry slot is not designed yet)."""
    parts = tuple(parts)
    if match_kind(parts) is None:
        raise UndeclaredState(parts)
    return _state_path_inner(base, parts, route=True)


#: (root, env value) -> (policy mtime or None, registry path or None, Registry or None).
#: The policy file is parsed only when its stamp changes. A configured-but-unopenable
#: registry raises instead of caching, so creating it later just works.
_REGISTRY_CACHE: dict[tuple[str, str | None], tuple] = {}

REGISTRY_ENV = "DEIXON_REGISTRY"

_PIN_OVERRIDES: ContextVar[tuple] = ContextVar("deixon_pin_overrides", default=())


@contextmanager
def pin_overrides(mapping: dict[str, str]):
    """While open, version resolution uses ``mapping`` (provider -> version) ahead of pins
    and LATEST: re-checks run against the candidate version, not the pinned one.
    Shaped like ``decisions_from``; nested windows merge, the inner winning."""
    token = _PIN_OVERRIDES.set(_PIN_OVERRIDES.get() + (dict(mapping),))
    try:
        yield
    finally:
        _PIN_OVERRIDES.reset(token)


def pin_override(provider: str) -> str | None:
    """The overridden version for ``provider`` under the innermost open window, else None."""
    for mapping in reversed(_PIN_OVERRIDES.get()):
        if provider in mapping:
            return mapping[provider]
    return None


def _policy_registry(root: Path) -> str | None:
    """The tree's ``registry:`` policy value, if the file holds a usable one.

    Deliberately lenient (this runs on the state_path hot path): a missing or malformed
    file means no file config, and ``survey/policy.py`` owns strict validation.
    """
    try:
        data = yaml.safe_load((state_dir(root) / "policy.yaml").read_text())
    except (OSError, yaml.YAMLError):
        return None
    if not isinstance(data, dict):
        return None
    v = data.get("registry")
    return v if isinstance(v, str) and v.strip() else None


def registry_for(root: str | Path) -> Registry | None:
    """The registry configured for ``root`` (``registry:`` in policy.yaml wins,
    ``DEIXON_REGISTRY`` is the fallback), else None. A configured-but-unopenable registry
    refuses loudly: silently falling back to the tree would lie about where contracts live.
    A relative policy value resolves against the tree; a relative env value against the cwd."""
    r = Path(root)
    env = os.environ.get(REGISTRY_ENV)
    key = (str(r), env)
    policy_path = state_dir(r) / "policy.yaml"
    try:
        stamp = policy_path.stat().st_mtime_ns
    except OSError:
        stamp = None
    hit = _REGISTRY_CACHE.get(key)
    if hit is not None and hit[0] == stamp:
        return hit[2]
    file_val = _policy_registry(r) if stamp is not None else None
    if file_val is not None:
        reg_path = (r / file_val).resolve() if not Path(file_val).is_absolute() else Path(file_val)
    elif env:
        reg_path = Path(env)
    else:
        _REGISTRY_CACHE[key] = (stamp, None, None)
        return None
    reg = open_registry(reg_path)
    _REGISTRY_CACHE[key] = (stamp, reg_path, reg)
    return reg


def _registry_route(base: Path, parts: tuple[str, ...]) -> Path | None:
    reg = registry_for(base)
    if reg is None:
        return None
    if parts == ("interfaces",):
        return reg.root / "interfaces"
    if len(parts) == 2 and parts[0] == "interfaces":
        bundle_dir = reg.root / "interfaces" / parts[1]
        try:
            version = (bundle_dir / "LATEST").read_text().strip()
        except OSError:
            return bundle_dir
        if version and (bundle_dir / version).is_dir():
            return bundle_dir / version
        return bundle_dir
    return None


_REF = re.compile(r"reg:([^/]+)/([^@]+)@([^@]+)$")


def resolve_ref(ref: str, root: str | Path) -> Path:
    """Resolve ``reg:<kind>/<name>@<version>`` against ``root``'s configured registry.

    ``reg:interfaces/<bundle>@<digest>`` is the version directory;
    ``reg:golden/<store>@<n>`` is the approval file. Refuses a malformed reference, a missing
    registry, and an unpublished version.
    """
    m = _REF.match(ref or "")
    if not m:
        raise Refusal(f"bad registry reference {ref!r}: want reg:<kind>/<name>@<version>")
    kind, name, version = m.groups()
    reg = registry_for(root)
    if reg is None:
        raise Refusal(f"no registry configured for {root}: cannot resolve {ref!r}")
    if kind == "interfaces":
        p = reg.root / "interfaces" / name / version
        if not p.is_dir():
            raise Refusal(f"{ref!r} is not published in the registry at {reg.root}")
        return p
    if kind == "golden":
        p = reg.root / "golden" / name / f"{version}.json"
        if not p.is_file():
            raise Refusal(f"{ref!r} is not approved in the registry at {reg.root}")
        return p
    raise Refusal(f"unknown registry reference kind {kind!r} in {ref!r}")


def get_or_create_root_id(root: str | Path) -> str:
    """This tree's stable registry identity (a generated UUID in ``root_id``).

    Created once with O_EXCL (a create race yields one id); a malformed file is regenerated.
    Never commit it knowingly: two clones sharing one id read as one tree."""
    p = tree_state_path(root, "root_id")
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open(p, "x") as f:
            rid = uuid.uuid4().hex
            f.write(rid + "\n")
        return rid
    except FileExistsError:
        pass
    try:
        content = p.read_text().strip()
    except OSError:
        content = ""
    if len(content) == 32 and all(c in "0123456789abcdef" for c in content):
        return content
    rid = uuid.uuid4().hex
    p.write_text(rid + "\n")
    return rid


def module_spec_dir(index: CodeIndex, bundle: tuple[str, ...]) -> Path:
    first = index.modules[bundle[0]]
    base = index.root / first.path
    if base.suffix == ".py":
        base = base.parent
    if getattr(index, "language", "python") == "java":
        return state_dir(_java_module_root(index.root, base, bundle[0]), index.root)
    return state_dir(base, index.root)


def _java_module_root(root: Path, base: Path, package: str) -> Path:
    """Where a Java package's specs go: the nearest directory above it (within ``root``) holding a build file
    (``pom.xml``, ``build.gradle``); else the directory above a standard ``src/main/java``; else the source root's
    parent (the directory above the package's own path). Never inside the source tree's package directories, and
    never outside ``root``: on a flat layout (package deeper than the tree) the root itself is the source root."""
    root = Path(root).resolve()
    base = Path(base).resolve()
    src = base
    if base.is_relative_to(root):
        for _ in package.split(".") if package and package != "(default)" else []:
            if src == root:
                break                           # flat layout: stop at the root instead of escaping it
            src = src.parent                    # the source root: base minus the package's directories
    else:
        src = root
    for d in [src, *src.parents]:
        if any((d / f).is_file() for f in JAVA_BUILD_FILES):
            return d
        if d == root:
            break
    if src.parts[-3:] == ("src", "main", "java") and src.parent.parent.parent.is_relative_to(root):
        return src.parent.parent.parent
    return src.parent if src != root else root


def interface_dir(root: Path, bundle: tuple[str, ...] | str) -> Path:
    name = bundle if isinstance(bundle, str) else bundle_name(bundle)
    return state_path(root, "interfaces", name)


def tree_interface_dir(root: Path, bundle: tuple[str, ...] | str) -> Path:
    """``interface_dir`` without registry routing: the tree's own copy."""
    name = bundle if isinstance(bundle, str) else bundle_name(bundle)
    return tree_state_path(root, "interfaces", name)


def assumed_dir(index: CodeIndex, client: tuple[str, ...], neighbour: str) -> Path:
    return module_spec_dir(index, client) / "assumed" / neighbour


def platform_dir() -> Path:
    return Path(__file__).resolve().parent / "platform"


def state_inventory(root: str | Path) -> dict:
    """What deixon has stored under ``root``'s tree state folder: one row per STATE_KINDS entry present,
    with class, file count, bytes and writer, plus the paths no entry covers (``undeclared``). Read-only. A file
    deeper than any entry still inherits its head directory's row (``head/*``); only an unknown head is undeclared.
    Module-scope spec folders are not walked yet (their entries are declaration only)."""
    root = Path(root)
    sd = state_dir(root)
    kinds: dict[str, dict] = {}
    undeclared: list[str] = []
    if sd.is_dir():
        for p in sorted(sd.rglob("*")):
            if p.is_symlink() or not p.is_file():
                continue
            rel = p.relative_to(sd).parts
            entry = match_kind(rel)
            if entry is not None:
                label = "/".join(entry[0])
            elif rel and match_kind((rel[0],)) is not None:
                head = match_kind((rel[0],))
                assert head is not None
                entry, label = head, rel[0] + "/*"
            else:
                undeclared.append(p.relative_to(root).as_posix())
                continue
            row = kinds.setdefault(label, {"pattern": label, "class": entry[1], "scope": entry[2],
                                           "format": entry[3], "writer": entry[4], "files": 0, "bytes": 0})
            row["files"] += 1
            try:
                row["bytes"] += p.stat().st_size
            except OSError:
                pass
    return {"root": str(root), "state_dir": sd.name,
            "kinds": [kinds[k] for k in sorted(kinds)], "undeclared": sorted(undeclared)}
