"""Golden guard: just-in-time before/after analysis + verdict cache + CI.

The structural tier is the default. Curated properties plug into the store: a property spec in the repo's
<pkg>/.deixon/ is recorded at approve time with its verdict, and
re-confirmed at run time against the head tree. A property that did not
confirm a defect at approval and confirms one now is BLOCKING, and
``golden_run(gate=True)`` reports it as such. Without curated properties nothing can block
and the verdict stays advisory. Properties are temporal (TLA+, ``Spec.tla:Spec.cfg``)
or structural (Alloy, ``Model.als:Check``: 'confirmed' when the named check has a counterexample
instance in the model as derived from the head code); both share the
store, the review step and the baseline/flip semantics. What it does (through the
``golden_review``, ``golden_approve`` and ``golden_run`` MCP tools):

- ``approve``: snapshot a revision's canonical slices into a golden store
  (state -> canonical code hash + approval). This is the stored depth:
  property store / approval record / verdict cache, in one canonical-JSON record per slice.
- ``run``: regenerate proposals on base and head, canonical-diff them,
  rank + render (``guard/rank.py``). Slices whose head hash matches an approved
  golden hash are cache hits and stay silent across consecutive PRs.
  A BLOCKING item is impossible without curated properties; the gate can be
  switched on when a curated corpus lands, not before.

``review`` is the human step between an agent authoring a property and
``approve`` recording it: it presents each candidate's claim in English,
its current verdict and its counterexample, then records accept (baseline
written), revise or reject (nothing written).
"""

import functools
import hashlib
import importlib.util
import io
import json
import os
import posixpath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections import namedtuple
from datetime import datetime, timezone
from pathlib import Path

from .canonical import canonical_proposals, entry_identity, function_bodies
from .rank import rank_items, render
from ..driver.identity import resolve_decided_by, sign_line
from ..errors import GoldenStoreRefused, Refusal, RegistryFormatRefused, VersionImmutable, shown_path
from ..gitexport import extract_tree
from ..layout import DECISION_STATE, STATE, registry_for, state_dir, state_path
from ..registry.folder import Registry, check_storable, locked_file


def _guard_proposals(d: dict) -> list[dict]:
    """Every proposal track, normalised to the shape ``canonical_proposals`` reads
    (``state``/``functions``/``writers`` lists and a ``track``)."""
    from ..survey.slices import scored_of, sequential_of
    out: list[dict] = []
    tracks = (("scored", scored_of(d)),
              ("pattern", d.get("pattern_proposals") or ()),
              ("sequential", sequential_of(d)),
              ("structural", d.get("structural_proposals") or ()))
    for track, rows in tracks:
        for p in rows or ():
            if not isinstance(p, dict):
                continue
            q = dict(p)
            state = q.get("state")
            if isinstance(state, str):
                state = [state]
            q["state"] = list(state or ())
            functions = q.get("functions")
            if isinstance(functions, str):
                functions = [functions]
            q["functions"] = list(functions or ())
            writers = q.get("writers")
            if not isinstance(writers, dict):
                writers = {}
            q["writers"] = {str(s): [ws] if isinstance(ws, str) else list(ws or ())
                            for s, ws in writers.items()}
            if not q.get("track"):
                q["track"] = track
            out.append(q)
    return out


def _propose(root: Path):
    """Proposals for one exported tree (three lines over the engine's own index and survey)."""
    import time as _time

    from ..index.tree import tree_inputs
    from ..survey.slices import propose_slices
    t = _time.time()
    java = tree_inputs(root)
    if java is not None:        # a Java package's facts come from the extractor, as propose_slices's MCP tool does
        idx = java.index
        d = propose_slices(idx, facts=java.facts, patterns=lambda ix: java.patterns, census_risk=java.census_risk,
                           root=str(root), answers=None).to_dict(limit=None)
    else:
        from ..index.python import build_index
        idx = build_index(root)
        d = propose_slices(idx, root=str(root), answers=None).to_dict(limit=None)
    props = _guard_proposals(d)
    return props, _time.time() - t, idx


def _export(repo: str, ref: str, dst: Path) -> None:
    """One revision's tree at ``dst``, or a refusal: a path that is not a repository (or a ref it does not
    hold) is the caller's input, and ``review_git`` already refuses it by git's own words rather than
    raising a bare ``RuntimeError``. Every tool that shows a caller that refusal maps it to the documented
    body: ``review_commits``, and the three golden tools -- ``golden_review``, ``golden_run`` and
    ``golden_approve`` -- each wrap their call in ``except Refusal`` and answer with ``_refusal``'s
    ``{"refused": ..., "reason": ...}``; no caller of this function leaves one unmapped."""
    dst.mkdir(parents=True, exist_ok=True)
    arc = subprocess.run(["git", "-C", repo, "archive", ref], capture_output=True)
    if arc.returncode != 0:
        from ..review.diff import ReviewRefused
        raise ReviewRefused(f"git archive {ref} in {repo!r}: {arc.stderr.decode()[:200]}")
    extract_tree(arc.stdout, dst)


def _canonical_at(repo: str, ref: str, pkg: str, tmp: Path):
    _export(repo, ref, tmp)
    props, _, idx = _propose(tmp / pkg)
    return props, canonical_proposals(props, function_bodies(tmp / pkg, idx))


CACHE_KEEP = 8  # revision derivations kept in <git dir>/deixon-guard/cache/
ENGINE = Path(__file__).resolve().parents[1]
_NOT_ENGINE = ("__pycache__", "tools", STATE)   # tools: _checker_digest; state folders: input


def _loaded_engine_files() -> list[str]:
    """The engine's ``.py`` files loaded in this process. Engine code that ran was loaded, so a result
    stored now depends on no other engine source; modules loaded for other reasons only make the key stricter."""
    out = set()
    for m in list(sys.modules.values()):
        f = getattr(m, "__file__", None)
        if f and f.endswith(".py"):
            p = Path(f).resolve()
            if ENGINE in p.parents:
                out.add(p.relative_to(ENGINE).as_posix())
    return sorted(out)


@functools.lru_cache(maxsize=1)
def _data_files() -> tuple[str, ...]:
    """The engine's own non-Python files (the platform library, the catalogue), which any run may read."""
    return tuple(sorted(f.relative_to(ENGINE).as_posix() for f in ENGINE.rglob("*")
                        if f.is_file() and f.suffix not in (".py", ".pyc")
                        and not set(f.relative_to(ENGINE).parts) & set(_NOT_ENGINE)))


def _engine_bytes(rel: str) -> bytes | None:
    f = ENGINE / rel
    return f.read_bytes() if f.is_file() else None


def _shim_root() -> Path | None:
    """The directory ``dxshim`` is imported from: ``shims/python`` in a checkout, the installed package's
    directory otherwise -- the path ``index.concurrency._gil`` puts on ``sys.path``.

    A process that has not derived yet has not imported ``dxshim`` (``_gil`` imports it only when a
    derivation first asks for the GIL rules), and a cache lookup must still hash the shim files an entry
    recorded. So when the module is absent the directory is found without importing it: the checkout's
    ``shims/python/dxshim`` or, in an installed wheel, the package's own location. A lookup therefore
    never pays for the import it does not need."""
    got = sys.modules.get("dxshim")
    f = getattr(got, "__file__", None) if got is not None else None
    if f:
        return Path(f).resolve().parent
    source = ENGINE.parents[1] / "shims" / "python" / "dxshim"
    if (source / "__init__.py").is_file():
        return source
    try:
        spec = importlib.util.find_spec("dxshim")
    except (ImportError, ValueError, AttributeError):
        return None
    locs = getattr(spec, "submodule_search_locations", None) if spec is not None else None
    return Path(next(iter(locs))).resolve() if locs else None


def _loaded_shim_files() -> list[str]:
    """Every ``dxshim`` module loaded in this process, named ``dxshim/<rel>``. ``index/concurrency`` imports it
    on every Python derivation and opens no file for it, so it falls outside ``_loaded_engine_files`` and,
    before this, outside the digest: an edited GIL rule could move a slice with an equal engine digest."""
    root = _shim_root()
    out = set()
    for name, m in list(sys.modules.items()):
        if name != "dxshim" and not name.startswith("dxshim."):
            continue
        f = getattr(m, "__file__", None)
        if not f or not f.endswith(".py"):
            continue
        p = Path(f).resolve()
        try:
            rel = p.relative_to(root).as_posix() if root is not None else p.name
        except ValueError:
            rel = p.name
        out.add("dxshim/" + rel)
    return sorted(out)


def _shim_bytes(rel: str) -> bytes | None:
    """The bytes of a ``dxshim`` file as ``index/concurrency._gil`` would import them, or None if gone."""
    root = _shim_root()
    if root is None:
        return None
    f = root / rel[len("dxshim/"):]
    return f.read_bytes() if f.is_file() else None


#: the Go extractor's sources: ``index/go.py`` builds and runs the helper from them, and ``tools/`` is what
#: ``_NOT_ENGINE`` keeps out of ``_data_files``, so no rule hashed them (the jar has one; Go had none).
GO_SOURCES = ("go.mod", "go.sum")
GO_SOURCE_DIR = "tools/go-extract"


def _go_bytes(rel: str) -> bytes | None:
    if rel == "DX_GO_EXTRACT":
        p = os.environ.get("DX_GO_EXTRACT")
        return Path(p).read_bytes() if p and Path(p).is_file() else None
    return _engine_bytes(rel)


def _go_sources() -> list[str]:
    files = [f"{GO_SOURCE_DIR}/{f.name}" for f in (ENGINE / GO_SOURCE_DIR).glob("*.go")]
    files += [f"{GO_SOURCE_DIR}/{n}" for n in GO_SOURCES if (ENGINE / GO_SOURCE_DIR / n).is_file()]
    return ["DX_GO_EXTRACT"] * bool(os.environ.get("DX_GO_EXTRACT")) + sorted(files)


@functools.lru_cache(maxsize=1)
def _yaml_version() -> str:
    """The YAML parser's version: ``catalogue`` parses ``meta_patterns.yaml`` with it on every derivation."""
    from importlib import metadata
    for dist in ("PyYAML", "pyyaml", "yaml"):
        try:
            return metadata.version(dist)
        except metadata.PackageNotFoundError:
            continue
    return "unknown"


def _engine_digest(files: list[str], shims: list[str] | None = None) -> str:
    """Digest of the running engine's bytes for ``files`` plus its data files (hashing every
    ``.py``), the ``dxshim`` modules it ran, the Go extractor's sources when ``index/go.py`` is among
    ``files``, and the YAML parser's version. A cached result is reused only while all of that is
    unchanged; a file missing now counts as changed. ``shims`` is the producer's own list when a cache
    entry records one, so a hit re-hashes the entry's shims and not this process's."""
    h = hashlib.sha256()
    for rel in sorted(set(files) | set(_data_files())):
        b = _engine_bytes(rel)
        h.update(rel.encode() + b"\0" + (b"\1" + b if b is not None else b"\2") + b"\0")
    for rel in (shims if shims is not None else _loaded_shim_files()):
        b = _shim_bytes(rel)
        h.update(rel.encode() + b"\0" + (b"\1" + b if b is not None else b"\2") + b"\0")
    if "index/java.py" in files:            # a Java derivation ran the extractor jar, outside the engine's files
        from ..index.java import JAR
        h.update(b"jar\0" + (JAR.read_bytes() if JAR.is_file() else b"\2"))
    if "index/go.py" in files:              # a Go derivation built and ran a helper from these
        for rel in _go_sources():
            b = _go_bytes(rel)
            h.update(b"go\0" + rel.encode() + b"\0" + (b"\1" + b if b is not None else b"\2") + b"\0")
    h.update(b"yaml\0" + _yaml_version().encode() + b"\0")
    return h.hexdigest()[:16]


#: The installed distribution's name, as ``survey/store.py`` holds it: the wheel hash is read from its own
#: metadata.
_ENGINE_DIST = "deixon-engine"

#: A commit as the release lock holds it: all 40 hex (``tools/release/verify_receipt.py`` refuses anything
#: shorter, since an abbreviation names whichever commit it turns out to be). A wheel digest is sha256's 64.
_FULL_SHA = re.compile(r"^[0-9a-f]{40}$")
_WHEEL_SHA = re.compile(r"^[0-9a-f]{64}$")


def _engine_git_sha() -> str | None:
    """The full commit this engine's checkout stands at, or None when that cannot be known: an installed
    wheel carries no checkout, and a checkout without git cannot name one. Resolved the way the release
    lock resolves ``engine_git`` -- the commit itself, all 40 hex -- so a run record's value compares
    equal with a receipt's."""
    out = _git(str(ENGINE), "rev-parse", "HEAD")
    sha = (out or "").strip().lower()
    return sha if _FULL_SHA.match(sha) else None


def _wheel_sha256(dist: str = _ENGINE_DIST) -> str | None:
    """The sha256 of the wheel this engine was installed from, or None when there is no wheel to name.

    The digest is the one the release lock hashes -- the wheel file's own bytes
    (``tools/release/verify_receipt.py``'s ``wheel_digest``) -- read from the install's own record of them:
    pip writes the downloaded archive's hashes into the distribution's PEP 610 ``direct_url.json``, so an
    install from a wheel carries its digest without the file. Only a ``.whl`` archive counts: an sdist
    install's ``archive_info`` names the sdist, not a wheel, and a checkout on the path or an editable
    install has no archive at all. Anything unparseable, or a hash that is not 64 hex, is no wheel rather
    than a half-read one."""
    from importlib import metadata
    try:
        raw = metadata.distribution(dist).read_text("direct_url.json")
    except metadata.PackageNotFoundError:
        return None
    if not raw:
        return None
    try:
        direct = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(direct, dict):
        return None
    url = str(direct.get("url") or "").split("?", 1)[0].split("#", 1)[0]
    if not url.lower().endswith(".whl"):
        return None
    archive = direct.get("archive_info")
    archive = archive if isinstance(archive, dict) else {}
    hashes = archive.get("hashes")
    hashes = hashes if isinstance(hashes, dict) else {}
    digest = str(hashes.get("sha256") or "").strip().lower()
    if not digest and isinstance(archive.get("hash"), str) and archive["hash"].lower().startswith("sha256="):
        digest = archive["hash"].split("=", 1)[1].strip().lower()
    return digest if _WHEEL_SHA.match(digest) else None


def _engine_identity() -> dict:
    """The running engine's stable identity: the release lock's own pair, ``engine_git`` (the checkout's
    full commit) and ``wheel_sha256`` (the installed wheel's digest), resolved the way the lock resolves
    them. Either is None when it cannot be known -- a checkout install names no wheel, a wheel install
    names no commit -- and neither depends on what this process has imported, so two derivations by one
    engine record one identity under two import histories. The loaded-modules digest stays the cache key;
    this pair is what a run record says the engine was."""
    return {"engine_git": _engine_git_sha(), "wheel_sha256": _wheel_sha256()}


def _lookup(directory: Path, stem: str) -> tuple[Path, dict] | None:
    """The entry ``<stem>-<digest>.json`` whose recorded engine files still give its digest."""
    for f in sorted(directory.glob(f"{stem}-*.json"), key=lambda f: f.stat().st_mtime, reverse=True):
        try:
            d = json.loads(f.read_text())
            files = d["engine_files"]
        except (OSError, ValueError, KeyError, TypeError):
            continue                              # damaged, or written before engine digests were recorded
        shims = d.get("shim_files")
        if isinstance(files, list) and f.name == f"{stem}-{_engine_digest(files, shims)}.json":
            f.touch()
            return f, d
    return None


def _store(directory: Path, stem: str, d: dict, keep: int, produced: dict | None = None) -> str:
    """Write ``d`` as this engine's entry for ``stem`` and return the engine digest it was filed under:
    the digest of the files it records, so a caller can name the engine a stored result came from.
    ``produced`` (a derivation's ``{interpreter, language}`` plus its stable ``engine_git``/``wheel_sha256``
    identity) is recorded beside the engine files, so a cache hit can name the producer rather than the
    process that read the entry. The identity rides along; the filename digest stays the key."""
    files = _loaded_engine_files()
    shims = _loaded_shim_files()
    engine = _engine_digest(files, shims)
    path = directory / f"{stem}-{engine}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    part.write_text(json.dumps({**d, "engine_files": files, "shim_files": shims,
                                **({"interpreter": produced.get("interpreter"),
                                    "language": produced.get("language"),
                                    "engine_git": produced.get("engine_git"),
                                    "wheel_sha256": produced.get("wheel_sha256")} if produced else {})}))
    part.replace(path)
    for old in sorted(path.parent.glob("*.json"), key=lambda f: f.stat().st_mtime)[:-keep]:
        old.unlink(missing_ok=True)
    return engine


def _cache_dir(repo: str) -> Path | None:
    gdir = _git(repo, "rev-parse", "--absolute-git-dir")
    return Path(gdir.strip()) / "deixon-guard" / "cache" if gdir else None


#: what a derivation was given and who derived it: the proposals, the canonical map, the producer's
#: ``{engine, engine_git, wheel_sha256, interpreter, language}``, the input's own name, and the cache entry
#: that served or stored it.
Derived = namedtuple("Derived", "proposals canonical produced name entry")


def _producer(entry_name: str, entry: dict) -> dict:
    """The producer's fields, read from the entry that served the set: its ``engine`` is the digest in
    the entry's own name (``_lookup`` re-hashed the entry to match it), and its ``interpreter``,
    ``language`` and stable identity are the ones it recorded. An entry missing the interpreter or the
    language is damaged and is derived again. An entry missing the identity keys was stored before the
    split recorded them, and the reader resolves its own instead: the identity is stable per engine
    install, so that names the producer wherever one install serves the cache; a producer that recorded
    None stays None, since that says the producer itself could not know."""
    engine = entry_name.rsplit("-", 1)[-1][: -len(".json")]
    fresh = _engine_identity() if "engine_git" not in entry or "wheel_sha256" not in entry else {}
    return {"engine": engine, "interpreter": entry["interpreter"], "language": entry["language"],
            "engine_git": entry.get("engine_git", fresh.get("engine_git")),
            "wheel_sha256": entry.get("wheel_sha256", fresh.get("wheel_sha256"))}


def _cache_stem(name: dict, interpreter: str) -> str | None:
    """The derivation cache's stem: the input's name **and** the interpreter. A hit across two interpreters
    would record a producer that did not produce the set (patches compile differently); with the interpreter
    in the stem no entry can serve two, and the entry's old name shape is never matched again (``CACHE_KEEP``
    evicts it)."""
    return f"{name['input']}-{interpreter}" if name.get("input") else None


def _derive_traced(repo: str, ref: str, pkg: str, dst: Path, cache: bool = True) -> Derived:
    """``_derive`` and the values the store's record needs: what produced the set, the input it was given,
    and the cache entry that served it. ``_derive`` stays a wrapper with its old return value, because
    eleven test call sites unpack three values.

    The derivation is stored under the input's name and the interpreter (``<input>-<interpreter>-<engine>``),
    so one entry can never serve two interpreters; and an entry recording no ``interpreter`` or ``language``
    is treated as damaged and derived again, because the record would otherwise have to name this process.
    The engine digest and language on a fresh derivation are taken when the derivation finished -- before the
    property checks import more modules. The stable identity is taken with them, so the stored entry and
    the record name the engine that ran, not whatever a later reader imports."""
    name = _input_name(repo, ref, pkg)
    interpreter = _interpreter_key()
    cdir = _cache_dir(repo) if cache and name["input"] else None
    stem = _cache_stem(name, interpreter) if cdir is not None else None
    if cdir is not None and (hit := _lookup(cdir, stem)) is not None:
        try:
            produced = _producer(hit[0].name, hit[1])
            return Derived(hit[1]["proposals"], {tuple(k): v for k, v in hit[1]["canonical"]}, produced,
                           name, hit[0])
        except (KeyError, TypeError, IndexError):
            pass                                  # damaged (no interpreter or language): derive it again
    _export(repo, ref, dst)
    props, _, idx = _propose(dst / pkg)
    canon = canonical_proposals(props, function_bodies(dst / pkg, idx))
    fresh = {"engine": None, "interpreter": interpreter,
             "language": getattr(idx, "language", None) or "python", **_engine_identity()}
    d = json.loads(json.dumps({"proposals": props, "canonical": [[list(k), v] for k, v in canon.items()]}))
    if cdir is not None:
        fresh["engine"] = _store(cdir, stem, d, CACHE_KEEP, fresh)
        entry = cdir / f"{stem}-{fresh['engine']}.json"
    else:
        fresh["engine"] = _engine_digest(_loaded_engine_files())     # no entry: the digest at this moment
        entry = None
    return Derived(d["proposals"], {tuple(k): v for k, v in d["canonical"]}, fresh, name, entry)


def _derive(repo: str, ref: str, pkg: str, dst: Path, cache: bool = True):
    """Proposals, canonical form and the digest of the engine that produced them, for <pkg> at ``ref``. A
    derivation is stored under the input's name (``_input_name``: the exported archive's members) and the
    interpreter, and reused by later runs. In the hook, a commit's base is the previous commit's head, so
    each commit derives one revision, not two. Fresh and cached results go through the same JSON
    normalisation, so they compare equal. Exports ``ref`` into ``dst`` only when it derives.

    The digest is that of the engine **the slices came from**: this process's loaded set when it derived
    them, the entry's own recorded set when it was reused (which ``_lookup`` has already re-hashed as the
    entry's filename), never the two swapped. A record made from a cache hit says what produced the set.
    ``_derive_traced`` carries the rest of what a record needs; this keeps the three-value return that
    eleven test call sites unpack."""
    d = _derive_traced(repo, ref, pkg, dst, cache)
    return d.proposals, d.canonical, d.produced["engine"]


VERDICT_KEEP = 256  # property verdicts kept in <git dir>/deixon-guard/verdicts/
_DEFINITE = ("holds", "confirmed", "refuted", "mismatch", "uncertain")   # never a timeout or a refusal


@functools.lru_cache(maxsize=1)
def _checker_digest() -> str:
    """The solver jars (TLC, Alloy and its runner): a verdict depends on them, and the engine digest
    covers only Python source."""
    from ..tools.fetch import package_tools, resolve_jar
    h = hashlib.sha256()
    for name in ("tla2tools.jar", "alloy.jar"):
        f = resolve_jar(name, fetch=False)
        h.update(name.encode() + b"\0" + (f.read_bytes() if f else b"") + b"\0")
    f = package_tools() / "AlloyRunner.java"
    h.update(b"AlloyRunner.java\0" + (f.read_bytes() if f.exists() else b"") + b"\0")
    return h.hexdigest()[:16]


def _interpreter_key() -> str:
    """Static confirmation reads this interpreter's bytecode for switch points, so a verdict is its own."""
    return f"{sys.implementation.name}-{sys.version_info[0]}.{sys.version_info[1]}"


def _verdict_path(repo: str, spec: str, cfg: str, lang: str, inputs: str | None) -> Path | None:
    """Where a property's verdict is cached: keyed by the property itself (two properties share one
    inputs digest), its inputs digest, the checker digest and the interpreter. The entries are
    ``<key>-<engine digest>.json`` beside this path, one per engine code the check ran."""
    if inputs is None:
        return None
    gdir = _git(repo, "rev-parse", "--absolute-git-dir")
    if not gdir:
        return None
    key = hashlib.sha256("\0".join([spec, cfg, lang, inputs, _checker_digest(),
                                    _interpreter_key()]).encode()).hexdigest()[:24]
    return Path(gdir.strip()) / "deixon-guard" / "verdicts" / f"{key}.json"


def _verdict_entry(path: Path | None) -> Path | None:
    """The stored entry for ``path`` that the running engine may reuse, if any."""
    if path is None or not path.parent.is_dir():
        return None
    hit = _lookup(path.parent, path.stem)
    return hit[0] if hit else None


def _cached_verdict(path: Path | None) -> str | None:
    if path is None or not path.parent.is_dir() or (hit := _lookup(path.parent, path.stem)) is None:
        return None                               # a damaged entry is checked again
    v = hit[1].get("verdict")
    return v if v in _DEFINITE else None


def _store_verdict(path: Path | None, spec: str, cfg: str, lang: str, verdict: str) -> None:
    """Keep a definite verdict; a timeout (``tlc:...``) or a refusal is never stored, so never replayed."""
    if path is None or verdict not in _DEFINITE:
        return
    _store(path.parent, path.stem, {"spec": spec, "cfg": cfg, "lang": lang, "verdict": verdict}, VERDICT_KEEP)


def code_hash(entry: dict) -> str:
    """A slice entry's content hash: the strict identity is part of the entry, so a
    literal change or attribute rename moves this hash; display-only names do not."""
    return hashlib.sha256(json.dumps(entry_identity(entry), sort_keys=True).encode()).hexdigest()[:16]


def _git(repo: str, *args: str) -> str | None:
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def _pkg_tree(repo: str, ref: str, pkg: str) -> str | None:
    """git's tree id for <pkg> at ``ref``: equal ids mean byte-identical trees."""
    out = _git(repo, "rev-parse", f"{ref}:{pkg.rstrip('/')}")
    return out.strip() if out else None


INPUT_HEX = 32      # the input's name: 128 bits of the view's digest
LINK_ROUNDS = 8     # an outward link chain deeper than this cannot be named ("link depth")


def _archive(repo: str, ref: str, *pathspec: str) -> bytes | None:
    """``git archive ref -- <pathspec>``: the bytes the derivation is given, attributes and all."""
    r = subprocess.run(["git", "-C", repo, "archive", ref, *(["--", *pathspec] if pathspec else [])],
                       capture_output=True)
    return r.stdout if r.returncode == 0 else None


#: the tar typeflags that carry no member: pax global and extended headers, GNU long name and long link
_META_TYPES = b"xgLK"


def _tar_header(block: bytes) -> tuple[bytes, int] | None:
    """``(typeflag, size)`` when ``block`` is a tar header (its checksum checks out), else ``None``."""
    if len(block) < 512:
        return None
    try:
        want = int(block[148:156].strip(b"\0 ") or b"0", 8)
    except ValueError:
        return None
    if want != sum(block[:148]) + 32 * 8 + sum(block[156:]):     # the chksum field counts as spaces
        return None
    try:
        size = int(block[124:136].strip(b"\0 ") or b"0", 8)
    except ValueError:
        return None
    return block[156:157], size


def _carries_no_member(blob: bytes) -> bool:
    """Whether ``blob`` is a tar that holds **no member**, decided from its blocks: True for a tar whose blocks
    are only metadata (``pax_global_header`` and its record) up to the end-of-archive block, or for no bytes at
    all; it **raises** when the blocks are not a tar, or hold a member it cannot parse.

    This is the difference between a name GONE and a name UNCHECKED. ``git archive`` exits 0 and writes exactly
    that metadata-only archive when a pathspec matches nothing -- a wholly export-ignored package -- and
    ``tarfile`` refuses to open it ("end of file header"), so the open's ``ReadError`` alone cannot tell that
    case from a corrupt or truncated archive. An archive called "empty" that in fact failed turns a missing
    piece of evidence into a name that never moves: that is the hole this decides against."""
    i = 0
    while i + 512 <= len(blob):
        block = blob[i:i + 512]
        if not block.strip(b"\0"):
            return True                                  # the end-of-archive block: nothing above was a member
        head = _tar_header(block)
        if head is None:
            raise tarfile.ReadError(f"not a tar header at byte {i}")
        kind, size = head
        if kind not in _META_TYPES:
            raise tarfile.ReadError(f"an archive holding a member of type {kind!r} that cannot be read")
        i += 512 + 512 * ((size + 511) // 512)            # a metadata header and the record it carries
    return True                                          # no blocks at all, or only metadata


def _members(blob: bytes) -> list[tuple[str, str, str, str]]:
    """(path, kind, digest, link) per member of a ``git archive``: files by the sha256 of their content, a
    symlink by the sha256 of its target (with the target kept for resolution), a directory by nothing. Mode,
    owner, mtime and the pax header are left out on purpose: they carry the commit id and its time, and the
    file mode moves with ``tar.umask``. Two exports of byte-identical trees differ in all of them.

    An archive with **no member** is an empty member list, not an error: ``git archive`` exits 0 with a
    metadata-only tar when a pathspec matches nothing (a wholly export-ignored package), and that is exactly the
    "no name" case the caller must record rather than crash on. Any other archive that will not open **raises**
    (``_carries_no_member`` decides which is which): a truncated or corrupt archive silently read as "no
    members" gives the namer a name that cannot move, which is worse than saying it cannot take the name."""
    out = []
    try:
        tf = tarfile.open(fileobj=io.BytesIO(blob))
    except tarfile.ReadError:
        if _carries_no_member(blob):
            return out
        raise
    with tf:
        for m in tf:
            path = m.name.rstrip("/")
            if not path:
                continue
            if m.issym():
                out.append((path, "symlink", hashlib.sha256(m.linkname.encode()).hexdigest(), m.linkname))
            elif m.isfile():
                f = tf.extractfile(m)
                out.append((path, "file", hashlib.sha256(f.read() if f else b"").hexdigest(), ""))
            elif m.isdir():
                out.append((path, "dir", "", ""))
    return sorted(out)


def _view(members) -> str:
    """A digest of the archive's view: one member's path, kind and content (or link target) per line."""
    h = hashlib.sha256()
    for path, kind, digest, _ in members:
        h.update(path.encode() + b"\0" + kind.encode() + b"\0" + digest.encode() + b"\0")
    return h.hexdigest()[:INPUT_HEX]


def _within(path: str, prefix: str) -> bool:
    return not prefix or path == prefix or path.startswith(prefix + "/")


def _prefix(pathspec: str) -> str:
    """A ``git archive`` pathspec as the member paths it produces: ``./pkg``, ``pkg/`` and ``pkg`` all name
    members under ``pkg/``; ``.`` names the whole tree. Git normalises the pathspec, the members do not carry
    it, so comparing a member with the raw argument (``"./pkg"``) would put every member outside the package."""
    p = posixpath.normpath(pathspec)
    return "" if p == "." else p


def _resolve(link: str, target: str) -> str | None:
    """A symlink's target resolved against the link's own directory, as a path from the export root. ``None``
    when it leaves the export root: ``extract_tree``'s data filter skips such a member, so it contributes
    nothing (and the link itself stays in the view)."""
    if target.startswith("/"):
        return None
    out = posixpath.normpath(posixpath.join(posixpath.dirname(link), target))
    return None if out in (".", "..") or out.startswith("../") else out


def _through_links(path: str, kinds: dict[str, tuple[str, str]]) -> str | None:
    """The archive member ``path`` names, following any symlinked **directory component** on the way: a link
    ``pkg/c.py -> ../dl/c.py`` with ``dl -> common`` reaches ``common/c.py`` when the export is extracted and
    the derivation reads it, although ``dl/c.py`` is not itself a member. ``None`` when the path reaches no
    member: a link that dangles in this archive (``export-ignore``) contributes nothing.

    A **cycle** of directory symlinks (``dl -> dl2 -> dl``) is one more case of ``None``: the loop above turns
    the path and returns nothing within ``LINK_ROUNDS``, so such a target is called dangling silently rather
    than reported as the unnameable "link depth" a long chain gives. Harmless -- nothing can be extracted
    through a cycle, so nothing is read through it -- and stated here because the two differ in the reason a
    store would carry."""
    for _ in range(LINK_ROUNDS):
        if path in kinds:
            return path
        head = path.split("/")
        for i in range(len(head) - 1, 0, -1):
            prefix = "/".join(head[:i])
            if prefix in kinds and kinds[prefix][0] == "symlink":
                up = _resolve(prefix, kinds[prefix][1])
                if up is None:
                    return None
                path = posixpath.normpath(posixpath.join(up, *head[i:]))
                break
        else:
            return None                               # no member, and no symlinked directory above it
    return None


def _input_name(repo: str, ref: str, pkg: str) -> dict:
    """The name of what the derivation is given: a digest of the **exported archive's members**, not a tree id.

    The package's bytes reach the derivation in one place: ``_export`` runs ``git archive ref`` on the whole
    ref and ``_propose`` indexes ``tmp/<pkg>``. A tree id is a name of a state one level up from that: it is
    equal for two commits whose package holds a symlink out of it (the link's target changed, the link did
    not), and equal across ``.gitattributes``, ``info/attributes``, ``export-subst``, ``core.autocrlf`` and
    ``eol`` -- each of which moves the bytes the derivation reads. So the name is taken from the archive:
    per member its path, kind and the sha256 of its content or of its link target, sorted by path. ``pkg="."``
    is a valid pathspec, where ``rev-parse ref:.`` is not.

    Returns ``{"input": <hex>|None, "why_unnamed": <reason>|None, "closure": [...]}``. A ``None`` name is
    never cached and never compared (the check is fail-open); ``closure`` lists the paths outside ``<pkg>``
    whose bytes are in ``input`` -- an outward symlink's target pulled in from the same whole-ref archive
    ``_export`` extracts, because a closure read from separate limited archives disagrees with that view.

    A ``None`` name is also what a failed read gets: an archive that cannot be fetched or cannot be parsed
    leaves the name unnamed **with the reason**, never named from the part that came back. A name taken from
    a partial read is a name that does not move when the bytes it is missing do, and the store would call the
    input unchanged while the derivation reads something else."""
    pathspec = pkg.rstrip("/") or "."
    blob = _archive(repo, ref, pathspec)
    if blob is None:
        return {"input": None, "why_unnamed": f"git archive {ref} -- {pathspec} found nothing", "closure": []}
    try:
        members = _members(blob)
    except tarfile.ReadError as exc:
        return {"input": None, "why_unnamed": f"the archive of {pathspec} at {ref} is not readable: {exc}",
                "closure": []}
    if not members:
        return {"input": None, "why_unnamed": f"{pathspec} is empty at {ref}", "closure": []}
    prefix = _prefix(pathspec)                        # the member paths git actually produced, not the argument
    targets = sorted({t for path, kind, _, link in members if kind == "symlink"
                      for t in (_resolve(path, link),) if t and not _within(t, prefix)})
    if not targets:                                   # nothing outside the package is read: no second archive
        return {"input": _view(members), "why_unnamed": None, "closure": []}
    whole_blob = _archive(repo, ref)                  # the whole ref: an outward target is a member of it
    if whole_blob is None:
        return {"input": None, "why_unnamed": f"git archive {ref} for the links out of {pathspec} found nothing",
                "closure": []}
    try:
        whole = _members(whole_blob)
    except tarfile.ReadError as exc:
        return {"input": None, "why_unnamed": f"the archive of {ref} is not readable: {exc}", "closure": []}
    kinds = {path: (kind, link) for path, kind, _, link in whole}
    closure: set[str] = set()
    queue = list(targets)
    for _ in range(LINK_ROUNDS):
        if not queue:
            break
        nxt = []
        for t in queue:
            t = _through_links(t, kinds)             # a target reached through a symlinked directory is a member
            if t is None or t in closure:
                continue                              # dangling in this archive (export-ignore): nothing read
            closure.add(t)
            kind, link = kinds[t]
            if kind == "symlink" and (u := _resolve(t, link)) and u not in closure:
                nxt.append(u)
        queue = nxt
    if queue:                                         # a chain too deep to resolve: unnameable, said so
        return {"input": None, "why_unnamed": "link depth", "closure": []}
    keep = [m for m in whole if _within(m[0], prefix) or any(_within(m[0], c) for c in closure)]
    return {"input": _view(keep), "why_unnamed": None, "closure": sorted(closure)}


#: the record's four compared fields: two records that agree on all four name the same input (D1, D2).
#: The stable identity (``engine_git``, ``wheel_sha256``) is recorded but not compared: it is provenance --
#: what engine the set came from -- while the moved-set check and the cache key stay on the
#: history-sensitive digest, which is the strictly stronger claim about the bytes that ran.
RECORD_FIELDS = ("input", "engine", "interpreter", "language")

#: the languages whose record is complete for that language's derivation inputs. Python's derivation runs in
#: the interpreter the record names; a Java or Go derivation runs a JDK or a Go toolchain the record does not
#: name, and a Node one is not established yet (T18's Node arm), so those write the store with a loud line
#: instead of refusing. A language not listed here is in the loud class, including one added later.
REFUSES_ON_MOVED = frozenset({"python"})


def moved_class(language: str | None) -> str:
    """Which class a language's derivation is in when its set moves while the record stands: ``refuses`` only
    where the record is complete for that language's inputs, ``loud`` everywhere else -- including a language
    added later, which must be loud by default, since refusing on an incomplete record refuses a
    correctly-behaving user."""
    return "refuses" if (language or "") in REFUSES_ON_MOVED else "loud"


def derivation_record(name: dict, produced: dict) -> dict:
    """The store's ``derivation`` object: the input's name, who produced the set -- the history-sensitive
    digest plus the engine's stable identity (``engine_git``, ``wheel_sha256``) -- and, when the name could
    not be taken, why, and which paths outside the package its bytes came from."""
    rec = {"input": name.get("input"), "engine": produced.get("engine"),
           "engine_git": produced.get("engine_git"), "wheel_sha256": produced.get("wheel_sha256"),
           "interpreter": produced.get("interpreter"), "language": produced.get("language")}
    if name.get("why_unnamed"):
        rec["why_unnamed"] = name["why_unnamed"]
    if name.get("closure"):
        rec["closure"] = list(name["closure"])
    return rec


class MovedSetRefused(ValueError):
    """Approving from the derivation input the store already records came back with a different slice set.
    The store's own record says the input did not move, so writing this set would make every later run
    report changes that did not happen; ``golden_approve`` asks the person to accept it over the engine's
    objection (``moved_set_decided_by``, bound to ``fp``), and only that yes writes it. Carries ``derivation``,
    ``moved`` and ``fp`` so the question can name all three without parsing its own message."""

    def __init__(self, message: str, derivation: dict, moved: list[dict], fp: str):
        super().__init__(message)
        self.derivation = derivation
        self.moved = moved
        self.fp = fp


def moved_fp(derivation: dict, moved: list[dict]) -> str:
    """The person's yes is bound to the record, the ids it was shown for **and each id's code hash**: a yes
    for "C was added" is not a yes for a C that came back with different content, so a yes given for one moved
    set cannot be spent on another. ``approve`` derives again and writes only if this comes back equal."""
    return hashlib.sha256(json.dumps({"derivation": derivation, "moved": moved},
                                     sort_keys=True).encode()).hexdigest()


def moved_ids(moved: list[dict]) -> list[str]:
    return [m["id"] for m in moved]


def _moved_message(pkg: str, ref: str, record: dict, moved: list[dict], gone: bool, changed: bool = False) -> str:
    """The refusal's words: a dilemma rather than a verdict, and only what is true. It names the record, the
    count and the first five ids; it says what was **not** written and that the entry that served the set was
    discarded; and it says the way out -- the person's yes -- and what that yes binds."""
    ids = moved_ids(moved)
    lead = ("the moved set changed since you were asked about it: it is not the set your yes covers, so it is "
            "refused again without asking. " if changed else "")
    return (f"refusing to approve: {lead}the derivation of {pkg} at {ref} has the input this store records "
            f"(input {record.get('input')}, engine {record.get('engine')}, "
            f"interpreter {record.get('interpreter')}), and {len(ids)} slice ids came back different "
            f"(first five: {', '.join(ids[:5])}{' ...' if len(ids) > 5 else ''}). Either the derivation is not "
            "a function of that input, or it reads something the record does not name (a third-party package "
            "other than the ones the record hashes, the interpreter's patch level, a cache or global this "
            "process carried between runs). Nothing was written to the store, its history, the registry, the "
            "verdict cache or the approval receipt, and the cached derivation that served this set was "
            f"{'discarded' if gone else 'not there'}. To accept the moved set, run golden_approve again and "
            f"answer its question; your answer binds these {len(ids)} ids.")


def _moved_slices(old: dict, canon: dict, record: dict | None) -> list[dict]:
    """The slice ids that came back different from the store's, ``{id, kind, code_hash}`` sorted, when the store
    and this run name the same input. Empty when the store records no input (approved before stores did, or
    unnameable: not checked, never "checked and equal"), when the input itself moved (a changed archive view,
    engine, interpreter or language may change a slice), or when nothing moved.

    Three kinds, as the record's own vocabulary: an id **added**, an id **removed**, and an id whose content
    **changed** while its id stood. The last one is a move: the store and this run hold the same slice and it is
    not the same slice, so writing it silently is the phantom baseline this check exists to stop.

    The **interpreter** is what the ids must not be read across: a derivation is interpreter-dependent by design
    (T10), and two runs of one input under two interpreters can give equal ids and unequal hashes. That case is
    handled one guard up -- ``RECORD_FIELDS`` holds ``interpreter`` and the comparison stops at an unequal
    record, so a set produced under another interpreter is never compared with this one's. Below an *equal*
    record, unequal hashes for one id are exactly what "changed" names.

    Each entry carries one hash, the content that entry is about: for ``added`` and ``changed`` the set this
    approval brought, for ``removed`` the hash the store held. The person's yes is bound to that content too
    (``moved_fp``): a yes for an id added or changed with one hash is not spent on another.

    A recorded **empty** slice map is a recorded outcome, not an absent one: a later non-empty set under an
    equal record is a move."""
    was, prev = old.get("slices") or {}, old.get("derivation") or {}
    if not record or not record.get("input") or not prev.get("input"):
        return []
    if any(prev.get(f) != record.get(f) for f in RECORD_FIELDS):
        return []
    now = {"|".join(k): code_hash(v) for k, v in canon.items()}
    out = []
    for k in sorted(set(was) | set(now)):
        if k not in now:
            out.append({"id": k, "kind": "removed", "code_hash": (was.get(k) or {}).get("code_hash")})
        elif k not in was:
            out.append({"id": k, "kind": "added", "code_hash": now[k]})
        elif (was.get(k) or {}).get("code_hash") != now[k]:
            out.append({"id": k, "kind": "changed", "code_hash": now[k]})
    return out


def _forget_entry(entry: Path | None) -> bool:
    """Remove every derivation-cache entry under the stem that **served** the set (``Derived.entry``): on a hit
    the entry that was already there, on a fresh derivation the one this call stored. A refusal leaves no cached
    copy of the set it refused, so a person who fixes the cause is not refused a second time by the same entry.

    Removing only the served file is not enough. One call has either a hit or a fresh entry, never both, but a
    second entry can stand under the same ``<input>-<interpreter>`` stem with another engine digest (another
    loaded set, another producer), and ``_lookup`` accepts any entry whose own recorded files re-hash to its
    name. That entry would serve the retry the same refused set. So every entry under the stem goes; a
    concurrent reader of one of them loses one derivation, which is safe, and the cache is advisory."""
    if entry is None:
        return False
    p = Path(entry)
    if not p.is_file():
        return False
    stem = p.name.rsplit("-", 1)[0]
    gone = False
    for f in p.parent.glob(f"{stem}-*.json"):
        f.unlink(missing_ok=True)
        gone = True
    return gone


def _discard_when_the_set_changed(entry: Path | None) -> bool:
    """The ``MovedSetChanged`` refusal's undo. It is the same discard as every other refusal's -- the set this
    call just derived must not stay cached -- kept as its own name so the second refusal's cleanup is a place a
    reader (and the break replay) can point at."""
    return _forget_entry(entry)


class ClearedItemsRefused(ValueError):
    """Approving would newly confirm a curated property's verdict: the guard reports BLOCKING for it today, and the
    review refuses on it, so writing the failure into the baseline would silence both without the person being
    asked. ``golden_approve`` asks the person to accept each newly failing verdict over the engine's objection
    (``cleared_decided_by``, bound to ``fp``), and only that yes writes it. Carries ``flips`` and ``fp`` so the
    question can quote every cleared claim without parsing its own message."""

    def __init__(self, message: str, flips: list[dict], fp: str):
        super().__init__(message)
        self.flips = flips
        self.fp = fp


def cleared_fp(flips: list[dict]) -> str:
    """The person's yes is bound to each newly failing verdict it was shown for -- spec, cfg, language, the verdict
    the store holds and the confirmed one approval would write, and the cleared claim -- so a yes given for one
    approve-diff cannot be spent on another. ``approve`` re-checks and writes only if this comes back equal."""
    return hashlib.sha256(json.dumps(flips, sort_keys=True).encode()).hexdigest()


def approve_diff(old_properties, new_properties) -> list[dict]:
    """Per-property verdicts the approval would change versus the store: ``{spec, cfg, lang, was, now, claim}`` in
    store order. The claim is the one approval would record (the spec's now), falling back to the store's. The gate
    fires only on the clearing ones (a verdict that newly confirms: see ``approve``); the rest are reported by the
    guard and the review, never refused here."""
    before = {(p.get("spec"), p.get("cfg"), p.get("lang", "tla")): p for p in old_properties or []}
    out = []
    for p in new_properties or []:
        key = (p.get("spec"), p.get("cfg"), p.get("lang", "tla"))
        prev = before.get(key)
        if prev is None or prev.get("verdict_at_approve") == p.get("verdict_at_approve"):
            continue
        out.append({"spec": p.get("spec"), "cfg": p.get("cfg"), "lang": p.get("lang", "tla"),
                    "was": prev.get("verdict_at_approve"), "now": p.get("verdict_at_approve"),
                    "claim": p.get("claim") or prev.get("claim") or ""})
    return out


def _cleared_message(pkg: str, ref: str, flips: list[dict]) -> str:
    """The refusal's words: a dilemma rather than a verdict, and only what is true. It names the count and the first
    five newly failing verdicts with each cleared claim; it says what was **not** written; and it says the way
    out -- the person's yes -- and what that yes binds."""
    n = len(flips)
    shown = "; ".join(f"{f['spec']}:{f['cfg']} ({f['was']} -> {f['now']}): "
                      f"{f['claim'] or '(no claim recorded)'}" for f in flips[:5])
    return (f"refusing to approve: {n} curated propert{'y' if n == 1 else 'ies'} "
            f"{'newly fails' if n == 1 else 'newly fail'} at {ref} versus this store "
            f"({shown}{' ...' if n > 5 else ''}). The guard reports BLOCKING for each today, and the review refuses "
            "on it; approving would write the failure into the baseline and silence both, without the person being "
            "asked. Nothing was written to the store, its history, the registry, the verdict cache or the approval "
            "receipt. To approve over these verdicts, run golden_approve again and answer its question; "
            f"your answer binds these {n} verdict{'s' if n != 1 else ''}.")


def _person_accepted(decided_by: dict | None) -> bool:
    """The person's accepting elicitation record: the shape ``golden_approve`` asks with. An agent's dict --
    a client name, an action with no request behind it -- is not a yes."""
    return (isinstance(decided_by, dict) and decided_by.get("action") == "accept"
            and bool(decided_by.get("request_id")))


def _blobs(repo: str, ref: str) -> list[tuple[str, str]] | None:
    """(path, blob id) of every file at ``ref``, without exporting the tree."""
    out = _git(repo, "ls-tree", "-r", "-z", ref)
    if out is None:
        return None
    entries = []
    for rec in filter(None, out.split("\0")):
        meta, path = rec.split("\t", 1)
        entries.append((path, meta.split()[2]))
    return entries


# read by the census's python_target, which picks the runtime the confirmation's switch analysis models
PROJECT_METADATA = ("pyproject.toml", "setup.cfg", "setup.py")
GO_METADATA = ("go.mod", "go.sum", "go.work", "go.work.sum")      # matched by file name, at any depth


def property_inputs(blobs: list[tuple[str, str]] | None, pkg: str, lang: str) -> str | None:
    """Digest of the files a property's verdict depends on. An Alloy
    verdict runs only the models in <pkg>'s state folder; a TLA verdict also
    confirms against ``build_index`` of the whole exported tree, so every
    Python file in the repository counts, not only the package's, and so does
    the project metadata at the tree's root. A Java file counts as a
    Python one does; a Go file too, with the Go metadata names at any
    depth (nested modules each hold their own)."""
    if blobs is None:
        return None
    # a store approved for the whole tree names its package "" or ".": its state folder is the tree's own
    pre = f"{pkg.strip('/')}/" if pkg.strip("/") not in ("", ".") else ""
    sv = (f"{pre}{STATE}/",)
    picked = sorted(f"{path}\0{blob}" for path, blob in blobs
                    if (path.startswith(sv) and (lang == "tla" or path.endswith(".als")))
                    or (lang == "tla" and (path.endswith((".py", ".pyi", ".java", ".go"))
                                           or path in PROJECT_METADATA or Path(path).name in GO_METADATA)))
    return hashlib.sha256("\n".join(picked).encode()).hexdigest()[:16]


def _confirm(root: Path, pkg: str, run, spec: Path, cfg: Path):
    """Confirm a property's counterexample against the code at ``root``: Java's checks through the query interface
    for a Java package, Go's for a Go package, else the Python confirmation over the whole tree's index."""
    from deixon_engine.index.go import is_go_tree
    from deixon_engine.index.java import is_java_tree
    if is_java_tree(root / pkg):
        from deixon_engine.confirm_java import confirm_counterexample as confirm_java
        from deixon_engine.queries import JavaQueries
        return confirm_java(JavaQueries(str(root)), run, spec, cfg)          # @at paths are relative to the tree
    if is_go_tree(root / pkg):
        from deixon_engine.confirm_go import confirm_counterexample as confirm_go
        from deixon_engine.queries import GoQueries
        return confirm_go(GoQueries(str(root)), run, spec, cfg)              # @at paths are relative to the tree
    from deixon_engine.confirm import confirm_counterexample
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.index.python import build_index
    index = build_index(str(root))
    return confirm_counterexample(index, run, spec, cfg, runtime="unknown", facts=concurrency_facts(index), library=[])


def property_verdict(root: Path, pkg: str, spec_name: str, cfg_name: str) -> str:
    """The verdict of one curated property spec against the code at ``root``:
    'confirmed' when its counterexample confirms against the code, 'holds'
    when TLC finds no counterexample, else confirm's own verdict
    (uncertain/mismatch/refused...). The spec lives in the repo at
    <pkg>/.deixon/, as goldens land as files."""
    return verdict_from_run(root, pkg, spec_name, cfg_name, property_run(root, pkg, spec_name, cfg_name))


def property_run(root: Path, pkg: str, spec_name: str, cfg_name: str):
    """The checker's run of one curated TLA+ property at ``root``: the review reads it for the counterexample, and
    ``verdict_from_run`` turns it into the verdict, so a spec is checked once by whoever asks first."""
    from deixon_engine.checker.tlc import run_tlc
    sd = state_dir(root / pkg)
    return run_tlc(sd / spec_name, sd / cfg_name)


def verdict_from_run(root: Path, pkg: str, spec_name: str, cfg_name: str, run) -> str:
    """``property_verdict``'s rule, for a run already made: one rule for the guard and the review, never two."""
    from deixon_engine.confirm import ConfirmRefused
    sd = state_dir(root / pkg)
    if run.outcome == "clean":
        return "holds"
    if run.outcome not in ("invariant", "property", "deadlock"):
        return f"tlc:{run.outcome}"
    try:
        c = _confirm(root, pkg, run, sd / spec_name, sd / cfg_name)
    except ConfirmRefused as e:
        return f"refused:{str(e)[:80]}"
    return c.verdict


def _export_tree(repo: str, ref: str, dst: Path) -> Path:
    _export(repo, ref, dst)
    return dst


def _claim_names(cfg_text: str) -> list[str]:
    """The properties and invariants the cfg declares, read by the parser the checker reads.

    One cfg parser for both readers: a claim the checker will check and a claim the review asks for
    are the same list, so the plural ``PROPERTY`` keywords, a multi-line block and a trailing
    comment need no second reader -- and a directive the parser cannot read is refused here (in
    ``tla/cfg.py``) instead of becoming a property nobody is asked about."""
    from ..tla.cfg import read_cfg
    return read_cfg(cfg_text).declared()


def property_claims(spec: Path, cfg: Path) -> list[dict]:
    """Each checked property in the cfg, with the English claim written in the
    comment block directly above its definition in the spec (empty when the
    author wrote none -- the review says so rather than inventing one)."""
    import re
    cfg_text = cfg.read_text(errors="replace") if cfg.exists() else ""
    names = list(dict.fromkeys(_claim_names(cfg_text)))
    lines = spec.read_text(errors="replace").splitlines() if spec.exists() else []
    from ..lints.claim_quality import claim_above
    claims = []
    for name in names:
        claim = ""
        for i, line in enumerate(lines):
            if re.match(rf"{re.escape(name)}\s*==", line.strip()):
                claim = claim_above(lines, i, "\\*")
                break
        claims.append({"name": name, "claim": claim})
    return claims


def alloy_claims(model: Path, check_name: str) -> list[dict]:
    """The English claim in the ``--`` comment block above ``assert <check_name>``
    in an Alloy model (empty when the author wrote none)."""
    import re
    from ..lints.claim_quality import claim_above
    lines = model.read_text(errors="replace").splitlines() if model.exists() else []
    for i, line in enumerate(lines):
        if re.match(rf"assert\s+{re.escape(check_name)}\b", line.strip()):
            return [{"name": check_name, "claim": claim_above(lines, i, "--")}]
    return [{"name": check_name, "claim": ""}]


def review_property(root: Path, pkg: str, spec_name: str, cfg_name: str,
                    lang: str = "tla") -> dict:
    """Present one candidate property: its claims in English, its verdict
    against the code at ``root``, and its counterexample in code terms when
    it is violated. Nothing is recorded anywhere by this function."""
    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.confirm import ConfirmRefused
    sd = state_dir(root / pkg)
    out: dict = {"spec": spec_name, "cfg": cfg_name, "lang": lang,
                 "claims": [], "verdict": None, "counterexample": None}
    if lang == "alloy":
        out["claims"] = alloy_claims(sd / spec_name, cfg_name)
        out["verdict"] = alloy_property_verdict(root, pkg, spec_name, cfg_name)
        if out["verdict"] == "confirmed":
            out["counterexample"] = (
                f"assert {cfg_name} in {spec_name} has a counterexample instance: "
                "the structural claim is violated in the model as derived from this code")
        return out
    out["claims"] = property_claims(sd / spec_name, sd / cfg_name)
    run = run_tlc(sd / spec_name, sd / cfg_name)
    if run.outcome == "clean":
        out["verdict"] = "holds"
        return out
    if run.outcome not in ("invariant", "property", "deadlock"):
        out["verdict"] = f"tlc:{run.outcome}"
        return out
    try:
        c = _confirm(root, pkg, run, sd / spec_name, sd / cfg_name)
    except ConfirmRefused as e:
        out["verdict"] = f"refused:{str(e)[:80]}"
        return out
    out["verdict"] = c.verdict
    out["counterexample"] = (
        f"violated {getattr(run, 'violated', None) or 'property'}; verdict "
        f"{c.verdict} (kind {c.kind}); trace {len(run.trace)} states; "
        f"{len(c.assumptions)} recorded assumptions, {len(c.diagnostics)} diagnostics")
    return out


def claim_at(root: Path, pkg: str, spec_name: str, cfg_name: str, lang: str = "tla") -> str:
    """The English claim a curated property carries at ``root``, recorded in the store at approval so a review can
    quote what the person approved even after the spec's text moves.

    A store entry is one spec:cfg pair, so a TLA+ entry's claim is every claim its cfg declares (``TypeOK`` is not
    one: it is the encoding, not the promise); an Alloy entry names one assertion, whose claim is the one above it.
    Empty when the author wrote none."""
    sd = state_dir(root / pkg)
    try:
        pairs = alloy_claims(sd / spec_name, cfg_name) if lang == "alloy" \
            else property_claims(sd / spec_name, sd / cfg_name)
    except OSError:
        return ""
    return " ".join(c["claim"] for c in pairs if c["claim"] and c["name"] != "TypeOK")


def missing_claims(records: list[dict]) -> list[str]:
    """Claim comments an accept would refuse for: ``spec:name`` entries whose English claim
    comment is missing (TypeOK excluded). Shared by ``review`` and the tool's pre-check, so the
    person is never asked about an unclaimable property."""
    return [f"{r['spec']}:{cl['name']}" for r in records for cl in r["claims"]
            if not cl["claim"] and cl["name"] != "TypeOK"]


def review(repo: str, ref: str, pkg: str, store: Path,
           properties: list[tuple[str, str]], decision: str | None = None,
           alloy_properties: list[tuple[str, str]] | None = None,
           accept_decided_by: dict | None = None) -> tuple[str, list[dict]]:
    """The review step between authoring a property and approving it: present
    each candidate (claim, verdict, counterexample), then record the human's
    decision. accept writes the property into the store with its current
    verdict as the baseline, and needs ``accept_decided_by``: the person's
    accepting elicitation record (``golden_review`` asks them), or ``{"via":
    "driver"}`` for a verified driver envelope. revise/reject record nothing."""
    with tempfile.TemporaryDirectory(prefix="golden-review-") as tmp:
        root = _export_tree(repo, ref, Path(tmp) / "tree")
        records = [review_property(root, pkg, s, c) for s, c in properties]
        records += [review_property(root, pkg, s, c, "alloy")
                    for s, c in (alloy_properties or [])]
    lines: list[str] = []
    for r in records:
        lines.append(f"PROPERTY REVIEW {r['spec']}:{r['cfg']} ({r['lang']})")
        if r["claims"]:
            for cl in r["claims"]:
                lines.append(f"  claim ({cl['name']}): {cl['claim'] or '(no English claim comment above the definition -- ask the author to add one)'}")
        else:
            lines.append("  claim: (no INVARIANT/PROPERTY named in the cfg)")
        lines.append(f"  verdict now: {r['verdict']}")
        lines.append(f"  counterexample: {r['counterexample'] or 'none'}")
        lines.append("  if accepted: a future change flipping this verdict to confirmed blocks under --gate; "
                     "the recorded verdict becomes the baseline it is judged against.")
        if decision == "accept":
            lines.append("  decision: ACCEPTED -- recorded in the store as the baseline.")
        elif decision == "revise":
            lines.append(f"  decision: REVISE -- nothing recorded. Edit {state_dir(Path(pkg)).as_posix()}/{r['spec']}, then re-run review.")
        elif decision == "reject":
            lines.append("  decision: REJECTED -- nothing recorded.")
        else:
            lines.append("  decision: (none recorded -- re-run with --decision accept|revise|reject)")
    if decision == "accept":
        missing = missing_claims(records)
        if missing:
            raise ValueError(
                "refusing to accept without an English claim comment above the "
                f"definition of: {', '.join(missing)}. The claim is what the "
                "reviewer approves; add the comment to the spec and re-run review.")
        data = read_store(store) or {
            "version": 1, "ref": ref, "slices": {}, "properties": []}
        kept = [p for p in data.get("properties", [])
                if (p["spec"], p["cfg"], p.get("lang", "tla"))
                not in {(r["spec"], r["cfg"], r["lang"]) for r in records}]
        new_entries = [{"id": f"{r['spec']}", "spec": r["spec"], "cfg": r["cfg"],
                        "lang": r["lang"],
                        "verdict_at_approve": r["verdict"]} for r in records]
        check_limits({**data, "properties": kept}, new_entries)
        if not (isinstance(accept_decided_by, dict)
                and ((accept_decided_by.get("action") == "accept"
                      and accept_decided_by.get("request_id"))
                     or accept_decided_by.get("via") == "driver")):
            raise ValueError("refusing to accept properties without the person's yes: pass "
                             "decision='accept' through golden_review, which asks them "
                             "(or a verified driver envelope)")
        data["properties"] = kept + new_entries
        store.write_text(json.dumps(data, indent=1) + "\n")
        for r in records:
            _sim_append_if_absent(repo, sim_entry_from_intake(r, ref=ref, store_name=Path(store).name))
        lists = property_lists(data)
        limits = data.get("limits") or {}
        lines.extend(dropped_lines(data))
        lines.append("  store now: " + "; ".join(
            f"{d} {len(lists[d])}" + (f" (limit {limits[d]})" if limits.get(d) is not None else "")
            for d in DOMAINS))
    if decision != "accept" and store.exists():
        lines.extend(dropped_lines(read_store(store)))
    if decision in ("accept", "revise", "reject"):
        lines.append("")
        lines.extend(sim_selector_lines(repo, "golden intake"))
    return "\n".join(lines), records


def dropped_lines(data: dict) -> list[str]:
    """Every property dropped from the store, and who approved the drop."""
    return [f"DROPPED {d['spec']}:{d['cfg']} ({d.get('lang', 'tla')}) at {d.get('at_ref')}, approved by "
            f"{(d.get('decided_by') or {}).get('client') or 'unknown'}: it no longer guards"
            for d in data.get("dropped") or []]


def accepted_lines(data: dict) -> list[str]:
    """Every slice set a person accepted although its derivation input had not moved, and who accepted it.
    Said on every run, so the exception stays visible instead of becoming the baseline nobody remembers
    choosing."""
    out = []
    for a in data.get("accepted_moved") or []:
        ids = moved_ids(a.get("moved") or []) if a.get("moved") and isinstance(a["moved"][0], dict) \
            else list(a.get("moved") or [])
        out.append(f"ACCEPTED OVER A MOVED SET at {a.get('at')}, approved by "
                   f"{(a.get('decided_by') or {}).get('client') or 'unknown'}: {len(ids)} slice "
                   f"id(s) moved with the input unchanged ({', '.join(ids[:5])}"
                   f"{' ...' if len(ids) > 5 else ''})")
    return out


def noted_lines(data: dict) -> list[str]:
    """Every moved set written for a language whose record is not complete for that derivation's inputs (Java,
    Go, Node, and any language added later): nothing is refused there, so the line is what stops a phantom set
    being adopted silently. Said on every later run, beside ``dropped``."""
    out = []
    for n in data.get("moved_noted") or []:
        ids = moved_ids(n.get("moved") or [])
        out.append(f"NOTED A MOVED SET at {n.get('at')} ({n.get('language') or 'unknown'}): {len(ids)} slice "
                   f"id(s) came back different with the input unchanged ({', '.join(ids[:5])}"
                   f"{' ...' if len(ids) > 5 else ''}). The record does not name every runtime that derivation "
                   "runs, so this is noted, not refused.")
    return out


#: the store keys ``approve`` carries from the store it replaces. ``dropped``, ``cleared``, ``accepted_moved``
#: and ``moved_noted`` accumulate (old entries kept, new ones appended); ``kept_by_person`` replaces. One home,
#: so a key added later cannot be forgotten by the rebuild (v1 carried two and erased the acceptance log).
_CARRIED = ("dropped", "cleared", "kept_by_person", "accepted_moved", "moved_noted")
_ACCUMULATING = ("dropped", "cleared", "accepted_moved", "moved_noted")


DOMAINS = ("temporal", "structural")


def property_domain(entry: dict) -> str:
    """A property's domain: Alloy properties are structural; TLA properties
    are temporal (the one structural-domain TLA pattern, sequential-invariant,
    is recorded temporal here -- its language is what the store can see)."""
    return entry.get("domain") or ("structural" if entry.get("lang") == "alloy" else "temporal")


def property_lists(data: dict) -> dict[str, list[dict]]:
    """The store's curated properties as separate per-domain lists, so a
    structural backlog can never crowd temporal properties out of review
    attention (or vice versa)."""
    out: dict[str, list[dict]] = {d: [] for d in DOMAINS}
    for p in data.get("properties", []):
        out[property_domain(p)].append(p)
    return out


def check_limits(data: dict, adding: list[dict]) -> None:
    """Refuse (ValueError) when accepting ``adding`` would exceed a per-domain
    limit set in the store ('limits': {domain: int|None}; None = no cap)."""
    limits = data.get("limits") or {}
    lists = property_lists(data)
    for domain in DOMAINS:
        cap = limits.get(domain)
        if cap is None:
            continue
        new = [p for p in adding if property_domain(p) == domain]
        if new and len(lists[domain]) + len(new) > cap:
            raise ValueError(
                f"{domain} property limit is {cap} and {len(lists[domain])} are "
                f"already accepted; accepting {len(new)} more would crowd out "
                f"review attention. Raise the {domain} limit in the store or "
                "retire a property first.")


def alloy_property_verdict(root: Path, pkg: str, model_name: str, check_name: str) -> str:
    """The verdict of one curated Alloy structural property: 'confirmed' when
    the named check has a counterexample instance (the structural claim is
    violated in the model as derived from this code), 'holds' when it does
    not. The model lives in <pkg>/.deixon/ like the TLA specs."""
    from deixon_engine.checker.alloy import run_alloy
    sd = state_dir(root / pkg)
    try:
        run = run_alloy(sd / model_name)
    except Exception as e:  # parse/backend failures are a verdict, not a crash
        return f"refused:{str(e)[:80]}"
    for c in run.commands:
        if c.label == check_name and c.check:
            if c.error:                               # Alloy could not analyse it, so no verdict
                return f"refused:{c.error[:80]}"
            return "confirmed" if c.counterexample else "holds"
    return f"refused:no check named {check_name} in {model_name}"


def read_store(store: Path | str) -> dict:
    """The golden store's record ({} when the file does not exist), or the store's own refusal.

    One reader for every call that opens it: ``review``, ``approve`` and ``run`` then refuse an unreadable
    store the same way, with ``GoldenStoreRefused`` naming the file, instead of one of them reaching the
    tool boundary as a ``JSONDecodeError`` whose text carries a line and column and no store."""
    store = Path(store)
    if not store.exists():
        return {}
    try:
        data = json.loads(store.read_text())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GoldenStoreRefused(
            f"the golden store {shown_path(store)} is not readable JSON ({type(exc).__name__}: {exc}): "
            "it is written by golden_approve") from exc
    if not isinstance(data, dict):
        raise GoldenStoreRefused(
            f"the golden store {shown_path(store)} is not a store: its top level is "
            f"{type(data).__name__}, not an object")
    return data


def approve(repo: str, ref: str, pkg: str, store: Path,
            properties: list[tuple[str, str]] | None = None,
            alloy_properties: list[tuple[str, str]] | None = None,
            temporal_limit: int | None = None,
            structural_limit: int | None = None,
            drop_properties: list[tuple[str, str]] | None = None,
            drop_alloy_properties: list[tuple[str, str]] | None = None, cache: bool = True,
            drop_decided_by: dict | None = None, signer: dict | None = None,
            moved_set_decided_by: dict | None = None, cleared_decided_by: dict | None = None) -> dict:
    """A drop needs ``drop_decided_by``, the person's
    accepting elicitation record (``golden_approve`` asks them); each drop is logged in the store's ``dropped``.
    An approval over a property that newly fails versus the store needs ``cleared_decided_by`` the same way
    (``ClearedItemsRefused``, bound to the clearing flips' ``cleared_fp``): the guard reports BLOCKING for it
    today, so writing the failure into the baseline would silence the guard without the person being asked.
    Each cleared verdict is logged in the store's ``cleared``.

    Every read that can refuse happens before the first write: the registry (``registry_for``), its pointer
    (``read_registry_store``: a LATEST that names no snapshot), the store's own bytes (``read_store``) and the
    history's pointer the approval is appended to (``_history_pointer``: a LATEST that is not a number). A
    malformed registry, store or pointer therefore refuses with nothing half-approved — no store file
    rewritten, no ``<store>.history`` entry and no registry snapshot for a call that never happened.

    The store records the derivation input too -- ``derivation: {input, engine, engine_git, wheel_sha256,
    interpreter, language}``, where ``input`` is a digest of the exported archive's members -- so a set says
    what produced it, by digest and by stable identity.
    Re-approving one input with a different set is refused (``MovedSetRefused``) **for a language whose
    record is complete for that derivation's inputs** (Python; ``REFUSES_ON_MOVED``), because the set becomes
    the baseline every later run is measured against. Nothing is written then: not the store, its history,
    the registry, the verdict cache or the workflow approval receipt (which is written last), and the
    derivation-cache entry that served the set is removed, so a fixed cause is not refused twice.
    ``moved_set_decided_by`` -- the person's accepting elicitation record, the shape a drop uses plus the
    ``moved_fp`` the refusal printed -- writes the set anyway, deriving once more and writing only if the
    ids come back with that same fingerprint; it is logged in the store's ``accepted_moved``. A language
    outside ``REFUSES_ON_MOVED`` is written with ``moved_noted`` instead. A store with no ``derivation``, or
    one whose input cannot be named, is not checked: absence never matches."""
    # the history's own pointer, read here before anything is written: it used to be found only by
    # ``snapshot_file_history`` at the end, after the store had been rewritten and its limits with it, so a
    # refusal that should have left the tree alone left it changed
    _history_pointer(store.parent / (store.name + ".history"))
    reg = registry_for(repo)
    old = read_store(store)
    if reg is not None:
        # read for its refusal and nothing else: approve baselines the store file the caller named, but a
        # LATEST pointing at a missing snapshot must refuse here rather than after the store is rewritten
        read_registry_store(reg, pkg, store)
    # only a property ``review`` accepted may become a baseline; the
    # human read its claim there, so approve never mints one on its own.
    accepted = [(p["spec"], p["cfg"], p.get("lang", "tla")) for p in old.get("properties", [])]
    passed = [(s, c, lang) for lang, pairs in (("tla", properties), ("alloy", alloy_properties))
              for s, c in (pairs or [])]
    unreviewed = [f"{s}:{c}" for s, c, lang in passed if (s, c, lang) not in accepted]
    if unreviewed:
        raise ValueError(
            f"refusing to approve properties not accepted in the store: {', '.join(unreviewed)}. "
            "Present them with golden_review and accept them there first.")
    # every accepted property is re-baselined, passed or not; one leaves
    # the store only when dropped by name, so none stops guarding unnoticed.
    drop = [(s, c, lang) for lang, pairs in (("tla", drop_properties), ("alloy", drop_alloy_properties))
            for s, c in (pairs or [])]
    unknown = [f"{s}:{c}" for s, c, lang in drop if (s, c, lang) not in accepted]
    if unknown:
        raise ValueError(f"refusing to drop properties the store does not hold: {', '.join(unknown)}")
    both = [f"{s}:{c}" for s, c, lang in drop if (s, c, lang) in passed]
    if both:
        raise ValueError(f"refusing to both approve and drop: {', '.join(both)}")
    if drop and not _person_accepted(drop_decided_by):
        raise ValueError(f"refusing to drop {', '.join(f'{s}:{c}' for s, c, _ in drop)} without the person's yes: "
                         "the property was accepted in golden_review, so only the person may stop it guarding "
                         "(golden_approve asks them by elicitation)")
    from ..workflow.carry import carry_check
    from ..workflow.active import write_approved
    kept = [k for k in accepted if k not in drop]
    # S5's check without its write: the approval receipt is written last, so no refusal below leaves one
    # behind for archive_specs_r to read as "golden approval recorded".
    receipt = carry_check(Path(repo) / pkg, Path(repo), kept)
    with tempfile.TemporaryDirectory(prefix="golden-p5-") as tmp:
        root = Path(tmp) / "tree"
        derived = _derive_traced(repo, ref, pkg, root, cache)
        canon, record = derived.canonical, derivation_record(derived.name, derived.produced)
        language = record.get("language")
        refuses = moved_class(language) == "refuses"
        # directly after the derivation, before any solver runs and before any write: a refusal here must not
        # pay for TLC or Alloy, nor leave a verdict, a store, a history entry or a receipt behind.
        moved = _moved_slices(old, canon, record)
        if moved and refuses:
            fp = moved_fp(record, moved)
            if not (_person_accepted(moved_set_decided_by) and (moved_set_decided_by or {}).get("moved_fp")):
                gone = _forget_entry(derived.entry)
                raise MovedSetRefused(_moved_message(pkg, ref, record, moved, gone), record, moved, fp)
            if moved_set_decided_by.get("moved_fp") != fp:   # a yes for other ids is not this set's yes
                gone = _discard_when_the_set_changed(derived.entry)
                raise MovedSetRefused(_moved_message(pkg, ref, record, moved, gone, changed=True),
                                      record, moved, fp)
        if kept and not root.exists():
            _export(repo, ref, root)          # the properties are checked on the tree itself
        sd = state_dir(root / pkg)
        gone = [f"{s}:{c}" for s, c, lang in kept
                if not all((sd / f).is_file() for f in ((s, c) if lang == "tla" else (s,)))]
        if gone:
            raise ValueError(
                f"refusing to approve: accepted properties whose files are missing at {ref}: "
                f"{', '.join(gone)}. Drop them explicitly (drop_properties / drop_alloy_properties).")
        blobs = _blobs(repo, ref) if kept else None
        props = [{"id": f"{s}", "spec": s, "cfg": c, "lang": lang,
                  "verdict_at_approve": (property_verdict(root, pkg, s, c) if lang == "tla"
                                         else alloy_property_verdict(root, pkg, s, c)),
                  "claim": claim_at(root, pkg, s, c, lang),
                  "inputs": property_inputs(blobs, pkg, lang)}
                 for s, c, lang in kept]
    flips = approve_diff(old.get("properties"), props)
    # only a newly confirming verdict clears a guard item: the guard reports BLOCKING exactly when the approval
    # did not confirm and the run does (``parent``/``fix`` in ``run``), so any other flip silences nothing
    clearing = [f for f in flips if f["was"] != "confirmed" and f["now"] == "confirmed"]
    if clearing and not (_person_accepted(cleared_decided_by)
                         and (cleared_decided_by or {}).get("cleared_fp") == cleared_fp(clearing)):
        raise ClearedItemsRefused(_cleared_message(pkg, ref, clearing), clearing, cleared_fp(clearing))
    if cache:                                     # what approval checked, later runs need not
        for p in props:
            _store_verdict(_verdict_path(repo, p["spec"], p["cfg"], p["lang"], p["inputs"]),
                           p["spec"], p["cfg"], p["lang"], p["verdict_at_approve"])
    now = datetime.now(timezone.utc).isoformat()
    accepted_moved = list(old.get("accepted_moved") or [])
    noted = list(old.get("moved_noted") or [])
    accepted_fp = None
    if moved and refuses:                         # the person's yes: written, and said on every later run
        accepted_fp = moved_fp(record, moved)
        accepted_moved.append({"at": now, "derivation": record, "moved": moved,
                               "moved_fp": accepted_fp, "decided_by": moved_set_decided_by})
    elif moved:                                   # a language the record does not fully name: said, not refused
        noted.append({"at": now, "derivation": record, "moved": moved,
                      "moved_fp": moved_fp(record, moved), "language": language})
    limits = dict(old.get("limits") or {})
    if temporal_limit is not None:
        limits["temporal"] = temporal_limit
    if structural_limit is not None:
        limits["structural"] = structural_limit
    check_limits({"properties": [], "limits": limits}, props)
    data = {"version": 1, "ref": ref, "derivation": record, "pkg": pkg, "tree": _pkg_tree(repo, ref, pkg), "limits": limits,
            "slices": {"|".join(k): {"code_hash": code_hash(v), "approved": True,
                                     "verdict": None}
                       for k, v in canon.items()},
            "properties": props}
    accrued = {"dropped": list(old.get("dropped") or []) + [
                   {"spec": s, "cfg": c, "lang": lang, "at_ref": ref, "decided_by": drop_decided_by}
                   for s, c, lang in drop],
               "cleared": list(old.get("cleared") or []) + [
                   {"spec": f["spec"], "cfg": f["cfg"], "lang": f["lang"], "was": f["was"],
                    "now": f["now"], "claim": f["claim"], "at_ref": ref, "decided_by": cleared_decided_by}
                   for f in clearing],
               "accepted_moved": accepted_moved, "moved_noted": noted}
    for key in _CARRIED:                          # one home: a carried key cannot be forgotten by the rebuild
        value = accrued.get(key, old.get(key))
        if value:
            data[key] = value
    store.write_text(json.dumps(data, indent=1) + "\n")
    snapshot_file_history(store, data)
    if reg is not None:
        snapshot_registry(reg, repo, pkg, store, data, ref, drop, signer=signer, moved_accepted=accepted_fp)
    if receipt is not None:                       # last: archive_specs_r reads it as the approval
        write_approved(Path(repo) / pkg, receipt)
    return data


def store_name(pkg: str, store: Path) -> str:
    """This store's registry name: pkg-qualified, so two packages sharing a
    registry never share approval history."""
    base = re.sub(r"[^A-Za-z0-9_.-]+", ".", pkg).strip(".") or "pkg"
    return f"{base}__{Path(store).stem or 'golden'}"


def _history_pointer(hdir: Path) -> int:
    """The approval history's ``LATEST`` as a number: 0 only when no pointer stands there yet.

    A pointer that is there and is not a number is refused, never read as zero: zero would let this
    approval overwrite the record of one already written, and nothing downstream could tell a history
    whose pointer is unreadable from one that has none."""
    latest = hdir / "LATEST"
    try:
        return int(latest.read_text().strip())
    except FileNotFoundError:
        return 0
    except ValueError:
        raise RegistryFormatRefused(f"{hdir.name}/LATEST is not a number: repair it, or remove it and the "
                                    "history it points at, before this approval is appended -- an approval "
                                    "written over a pointer it cannot read loses the record it named") from None


def snapshot_file_history(store: Path, data: dict) -> int:
    """Append this approval to ``<store>.history/`` (``<n>.json`` + LATEST). The tree file
    itself is untouched here (``approve`` rewrites it as always). Returns n."""
    hdir = store.parent / (store.name + ".history")
    hdir.mkdir(parents=True, exist_ok=True)
    with locked_file(hdir / ".lock"):
        current = _history_pointer(hdir)   # read before anything is written: a refusal writes nothing
        best = 0
        for p in hdir.iterdir():
            if p.suffix == ".json" and p.stem.isdigit():
                best = max(best, int(p.stem))
        n = best + 1
        payload = dict(data)
        payload["n"] = n
        (hdir / f"{n}.json").write_text(json.dumps(payload, indent=1) + "\n")
        if n > current:
            (hdir / "LATEST").write_text(str(n) + "\n")
        return n


def snapshot_registry(reg: Registry, repo: str, pkg: str, store: Path, data: dict,
                      ref: str, drop: list[tuple], tries: int = 100,
                      signer: dict | None = None, moved_accepted: str | None = None) -> int:
    """Snapshot this approval into the registry: ``golden/<name>/<n>.json``,
    the decision-state copies, an ``approvals.jsonl`` line, and LATEST (advanced last, so it
    always points at a complete snapshot). The line names who decided (refused when
    nobody is resolvable), and ``signer`` (``{"key_id", "private_key"}``) signs it."""
    check_storable("contract")
    decided = resolve_decided_by(repo, signer)
    if decided is None:
        raise ValueError("cannot record who decided this approval: no driver key is configured "
                         "and git has no user.email here")
    name = store_name(pkg, store)
    for _ in range(tries):
        n = reg.next_sequence(("golden", name))
        payload = dict(data)
        payload["n"] = n
        try:
            reg.put_immutable(("golden", name, f"{n}.json"),
                              (json.dumps(payload, indent=1) + "\n").encode("utf-8"))
            break
        except VersionImmutable:
            continue
    else:
        raise VersionImmutable(("golden", name, "<n>.json"))
    decisions = ("decisions", name, str(n))
    for parts in DECISION_STATE:
        src = state_dir(Path(repo)).joinpath(*parts)
        if src.is_file():
            dest = reg.root.joinpath(*decisions, *parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
        elif src.is_dir():
            dest = reg.root.joinpath(*decisions, *parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src, dest, dirs_exist_ok=True)
    reg.root.joinpath(*decisions).mkdir(parents=True, exist_ok=True)
    line = {"store": name, "n": n, "ref": ref, "properties": data.get("properties", []),
            "drops": [{"spec": s, "cfg": c, "lang": lang} for s, c, lang in drop],
            "decided_by": decided, "at": datetime.now(timezone.utc).isoformat()}
    if moved_accepted:                       # the ids the person's yes bound, in the registry's own log
        line["moved_accepted"] = moved_accepted
    if signer is not None:
        line["signature"] = sign_line(signer["private_key"], line)
    reg.append_jsonl(("approvals.jsonl",), line)
    reg.advance_latest(("golden", name, "LATEST"), n)
    return n


def read_registry_store(reg: Registry, pkg: str, store: Path) -> dict:
    """The approved store: LATEST's ``<n>.json`` ({} when nothing approved yet)."""
    name = store_name(pkg, store)
    latest = reg.root / "golden" / name / "LATEST"
    if not latest.is_file():
        return {}
    try:
        n = int(latest.read_text().strip())
    except ValueError:
        raise RegistryFormatRefused(f"golden/{name}/LATEST is not a number")
    p = reg.root / "golden" / name / f"{n}.json"
    if not p.is_file():
        raise RegistryFormatRefused(f"golden/{name}/LATEST points at missing {n}.json")
    try:
        return json.loads(p.read_text())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RegistryFormatRefused(
            f"golden/{name}/{n}.json is not readable JSON ({type(exc).__name__}: {exc})") from exc


def run(repo: str, base: str, head: str, pkg: str, store: Path | None = None,
        gate: bool = False, prop_results: list[dict] | None = None, cache: bool = True,
        registry: bool = True) -> tuple[int, str, dict]:
    """``registry=False`` judges the given store file even when one is configured (the
    post-commit hook's: the store its parent committed)."""
    if registry and store is not None:
        reg = registry_for(repo)
        golden = read_registry_store(reg, pkg, store) if reg is not None else read_store(store)
    else:
        golden = read_store(store) if store is not None else {}
    # an unchanged archive view of <pkg> cannot change a slice, so neither revision is exported or
    # re-derived. The tree id is only the cheap prefilter here: equal trees are not equal views (a link's
    # target, an attribute, a line-ending rule), so the name decides.
    tree = _pkg_tree(repo, base, pkg)
    same = tree is not None and tree == _pkg_tree(repo, head, pkg)
    if same:
        na, nh = _input_name(repo, base, pkg), _input_name(repo, head, pkg)
        same = na["input"] is not None and na["input"] == nh["input"]
    head_blobs = _blobs(repo, head) if golden.get("properties") else None
    reused = checked = cached = 0
    with tempfile.TemporaryDirectory(prefix="golden-p5-") as tmp:
        head_root = Path(tmp) / "head"
        if same:
            pa = pb = []
            ca = cb = {}
        else:
            pa, ca, _ = _derive(repo, base, pkg, Path(tmp) / "base", cache)
            pb, cb, _ = _derive(repo, head, pkg, head_root, cache)
        # curated properties in the store are re-confirmed against the head
        # tree: a property that did not confirm a defect at approval and
        # confirms one now is a blocking regression. One whose inputs are those
        # it was approved on cannot flip, so its approval verdict is reused.
        prop_results = list(prop_results or [])
        for p in golden.get("properties", []):
            lang = p.get("lang", "tla")
            hin = property_inputs(head_blobs, pkg, lang)
            vpath = _verdict_path(repo, p["spec"], p["cfg"], lang, hin) if cache else None
            if p.get("inputs") is not None and p["inputs"] == hin:
                verdict = p["verdict_at_approve"]
                reused += 1
            elif (verdict := _cached_verdict(vpath)) is not None:
                cached += 1                       # these inputs were checked by this engine before
            else:
                if not head_root.exists():
                    _export(repo, head, head_root)
                if lang == "alloy":
                    verdict = alloy_property_verdict(head_root, pkg, p["spec"], p["cfg"])
                else:
                    verdict = property_verdict(head_root, pkg, p["spec"], p["cfg"])
                checked += 1
                _store_verdict(vpath, p["spec"], p["cfg"], lang, verdict)
            prop_results.append({
                "state": p["id"], "kind": f"{p['spec']} (curated)",
                "parent": p["verdict_at_approve"] != "confirmed",
                "fix": verdict != "confirmed",
                "head_verdict": verdict})
    from .canonical import canonical_diff
    cd = canonical_diff(ca, cb)
    cd["vanished_keys"] = [list(k) for k in sorted(set(ca) - set(cb))]
    items = rank_items(cd, pa, pb, prop_results)
    hits = None if same else 0
    if golden and not same:
        slices = golden.get("slices", {})
        hits = sum(1 for k, v in cb.items()
                   if slices.get("|".join(k), {}).get("code_hash") == code_hash(v)
                   and slices["|".join(k)].get("approved"))
    blocking = sum(1 for i in items if i["tier"] == "blocking")
    report = render(f"{base}..{head}", items)
    if same:
        report += f"\n  (nothing under {pkg} changed in {base}..{head}: slices not re-derived)"
    if golden and not golden.get("derivation"):   # absence is "not checked", and a reader must be told
        report += ("\n  the store records no derivation input (approved before this engine recorded one): "
                   "a set that moved with the tree unchanged cannot be told from a moved tree here.")
    if golden.get("accepted_moved"):              # what the person accepted over the engine's objection
        report += "\n" + "\n".join("  " + ln for ln in accepted_lines(golden))
    if golden.get("moved_noted"):                 # moved sets written for a language the record cannot vouch for
        report += "\n" + "\n".join("  " + ln for ln in noted_lines(golden))
    if golden.get("dropped"):                    # what no longer guards, said every run
        report += "\n" + "\n".join("  " + ln for ln in dropped_lines(golden))
    stats = {"items": len(items), "blocking": blocking, "cache_hits": hits,
             "slices": None if same else len(cb), "rederived": not same,
             "properties_reused": reused, "properties_checked": checked, "properties_cached": cached,
             "derivation": golden.get("derivation"),
             "accepted_moved": len(golden.get("accepted_moved") or []),
             "moved_noted": len(golden.get("moved_noted") or []),
             "dropped": [f"{d['spec']}:{d['cfg']}" for d in golden.get("dropped") or []]}
    return (1 if (gate and blocking) else 0), report, stats


# --- product-SIM single-project log (slice 1) ---------------------------------------------------------------
#
# One append-only ``sim-log.jsonl`` per target project, written from existing artefacts only -- a person's
# disposition rulings (``findings/dispositions.jsonl``) and golden intake (the person's ``golden_review``
# accept) -- and read at two points: the proposer side (the first-look and change-guard skills surface it)
# and the selector side (``review`` shows the same-problem entries beside the candidate). The log records;
# it never decides and never approves. Corrections supersede: changing one's mind is a new line, not an edit.
# Compaction (``sim_compact``) is the one rewrite, run deliberately: folded lines move verbatim to
# ``sim-log.archive.jsonl`` and a digest line records the move. Every writer -- the append, the readers'
# materialising append and the compaction -- holds the one exclusive lock ``sim-log.lock`` from its read to
# its write, so an append cannot land inside a compaction's read-to-replace window and be erased by it.

#: the closed problem-class start set (the Q2 table classes). A new class is a deliberate choice.
SIM_PROBLEMS = frozenset({
    "detector precision tuning",
    "ranking priors",
    "templates",
    "deployment defaults",
    "wording",
    "golden intake",
})


class SimLogRefused(Refusal):
    """A read or write of the SIM log the log's own discipline refuses."""


#: the surfaced same-problem ids cap: the most recent ``SIM_SURFACE_K`` by entry date, plus a spillover count.
SIM_SURFACE_K = 10

#: a compaction digest line's keys (``sim_compact`` writes them all; a digest without one is a record
#: that cannot be read, and refuses like any other).
_DIGEST_KEYS = frozenset({"kind", "folded", "folded_sha256", "archive", "live", "at"})


def sim_path(root):
    """The tree's SIM log: ``.deixon/sim-log.jsonl`` (declared in layout.STATE_KINDS)."""
    return state_path(root, "sim-log.jsonl")


def sim_archive_path(root):
    """The tree's SIM archive: ``.deixon/sim-log.archive.jsonl`` (declared in layout.STATE_KINDS).

    Folded lines rest here verbatim, oldest compaction first; the live file's digest lines say what moved when."""
    return state_path(root, "sim-log.archive.jsonl")


def sim_lock_path(root):
    """The SIM log's lock file: ``.deixon/sim-log.lock`` (declared in layout.STATE_KINDS), left in place."""
    return state_path(root, "sim-log.lock")


def _sim_locked(root):
    """The one exclusive advisory lock every SIM-log writer holds from its read to its write.

    Not re-entrant: a writer takes it once, at its entry point, and calls only unlocked helpers inside it."""
    return locked_file(sim_lock_path(root))


def _sim_unobserved() -> dict:
    """The not-yet-observed slot: no later round has recorded verdicts or counts yet.

    ``counts`` carries the denominators (confirmed, refuted, n) a later promotion gate reads; slice 1
    encodes no floor constant, and these stay ``None`` until a superseding entry observes a round.
    """
    return {"verdict": "not-recorded", "evidence": "not-recorded",
            "counts": {"confirmed": None, "refuted": None, "n": None}}


def _sim_subject(entry_id: str) -> str:
    """The stable subject an entry's id belongs to: everything up to the last ``:`` segment."""
    return str(entry_id).rsplit(":", 1)[0]


def sim_entry_from_ruling(ruling, *, edit=None, context=None, date=None) -> dict:
    """Build a SIM entry from a disposition ruling (the existing artefact, read only).

    ``predicted`` is record-copied from the ruling's disposition; the edit/context pointers are the
    caller's when known and the literal ``not-recorded`` otherwise -- never invented.
    """
    fp = str(ruling.get("fingerprint") or "").strip()
    rid = str(ruling.get("id") or "").strip()
    if not fp or not rid:
        raise SimLogRefused("a sim entry from a ruling carries the ruling's fingerprint and id")
    entry = {
        "id": f"sim:disp:{fp}:{rid}",
        "problem": "detector precision tuning",
        "edit": dict(edit or {"commit": "not-recorded", "branch": "not-recorded"}),
        "rationale": f"findings/dispositions.jsonl:{rid}",
        "predicted": str(ruling.get("disposition") or "not-recorded"),
        "observed": _sim_unobserved(),
        "context": dict(context or {"model_family": "not-recorded",
                                    "candidate_commit": "not-recorded",
                                    "product_commit": "not-recorded"}),
        "date": date or datetime.now(timezone.utc).isoformat(),
    }
    if ruling.get("supersedes"):
        entry["supersedes"] = f"sim:disp:{fp}:{ruling['supersedes']}"
    return entry


def sim_entry_from_intake(prop, *, ref=None, store_name="golden.json", edit=None, context=None,
                          date=None) -> dict:
    """Build a SIM entry from a golden-intake record (a property accepted through ``golden_review``).

    ``predicted`` is record-copied from the property's approval verdict; again, nothing is invented.
    """
    spec = str(prop.get("spec") or "").strip()
    cfg = str(prop.get("cfg") or "").strip()
    lang = str(prop.get("lang") or "tla")
    if not spec or not cfg:
        raise SimLogRefused("a sim entry from golden intake carries the property's spec and cfg")
    return {
        "id": f"sim:golden:{spec}:{cfg}:{lang}",
        "problem": "golden intake",
        "edit": dict(edit or {"commit": ref or "not-recorded", "branch": "not-recorded"}),
        "rationale": f"{store_name}:{spec}:{cfg}",
        "predicted": str(prop.get("verdict_at_approve") or prop.get("verdict") or "not-recorded"),
        "observed": _sim_unobserved(),
        "context": dict(context or {"model_family": "not-recorded",
                                    "candidate_commit": ref or "not-recorded",
                                    "product_commit": ref or "not-recorded"}),
        "date": date or datetime.now(timezone.utc).isoformat(),
    }


def _sim_digest_refused(n: int, missing) -> SimLogRefused:
    """A compaction digest line that cannot be read: refused, never dropped."""
    return SimLogRefused(f"sim-log.jsonl line {n} is a compaction digest without {sorted(missing)}: a record "
                         "that cannot be read is refused, never dropped")


def _sim_check_digest(n: int, obj: dict) -> None:
    """A digest line carries every digest key and no entry id: a line that only claims to be a digest
    would otherwise hide an entry from every read point."""
    if not _DIGEST_KEYS <= set(obj):
        raise _sim_digest_refused(n, _DIGEST_KEYS - set(obj))
    if "id" in obj:
        raise SimLogRefused(f"sim-log.jsonl line {n} is a compaction digest carrying an entry id: a digest is "
                            "not an entry, and an entry is never hidden as one")


def _sim_digest_folded(root) -> int:
    """The number of lines the live file's digests say were folded into the archive."""
    p = sim_path(root)
    if not p.exists():
        return 0
    total = 0
    for ln in p.read_text().splitlines():
        if '"compaction"' not in ln:
            continue
        try:
            obj = json.loads(ln)
        except ValueError:
            continue            # _sim_lines refuses it by line number
        if isinstance(obj, dict) and obj.get("kind") == "compaction" and isinstance(obj.get("folded"), int):
            total += obj["folded"]
    return total


def _sim_lines(root) -> list[dict]:
    """Every entry line in the SIM log, in write order. Compaction digests are validated and skipped
    (they are not entries); a non-JSON line refuses rather than dropping."""
    p = sim_path(root)
    if not p.exists():
        return []
    out = []
    for n, ln in enumerate(p.read_text().splitlines(), 1):
        if not ln.strip():
            continue
        try:
            obj = json.loads(ln)
        except ValueError as exc:
            raise SimLogRefused(f"sim-log.jsonl line {n} is not JSON ({exc}): a record that cannot "
                                "be read is refused, never dropped") from exc
        if isinstance(obj, dict) and obj.get("kind") == "compaction":
            _sim_check_digest(n, obj)
            continue
        out.append(obj)
    return out


def _sim_live(lines) -> list[dict]:
    """The entries no later entry supersedes."""
    superseded = {e.get("supersedes") for e in lines if e.get("supersedes")}
    return [e for e in lines if e["id"] not in superseded]


def _sim_validate(entry: dict) -> dict:
    for key in ("id", "problem", "edit", "rationale", "predicted", "observed", "context", "date"):
        if key not in entry:
            raise SimLogRefused(f"a sim entry carries {key}")
    if not isinstance(entry["id"], str) or not entry["id"].strip():
        raise SimLogRefused("a sim entry carries a non-empty id")
    if entry["problem"] not in SIM_PROBLEMS:
        raise SimLogRefused(f"not a problem class: {entry['problem']!r}")
    if not isinstance(entry["edit"], dict) or not {"commit", "branch"} <= set(entry["edit"]):
        raise SimLogRefused("a sim entry's edit names a commit and a branch")
    if not isinstance(entry["context"], dict) or \
            not {"model_family", "candidate_commit", "product_commit"} <= set(entry["context"]):
        raise SimLogRefused("a sim entry's context names model_family, candidate_commit and product_commit")
    if not isinstance(entry["observed"], dict):
        raise SimLogRefused("a sim entry's observed is a record pointer")
    if not isinstance(entry["rationale"], str) or not entry["rationale"].strip():
        raise SimLogRefused("a sim entry carries a rationale pointer")
    if not isinstance(entry["predicted"], str) or not entry["predicted"].strip():
        raise SimLogRefused("a sim entry's predicted is record-copied or the literal not-recorded")
    if not isinstance(entry["date"], str) or not entry["date"].strip():
        raise SimLogRefused("a sim entry carries a date")
    if entry.get("supersedes") is not None and \
            (not isinstance(entry["supersedes"], str) or not entry["supersedes"].strip()):
        raise SimLogRefused("a sim entry's supersedes names an existing entry id")
    return entry


def append_sim_entry(root, entry) -> dict:
    """Append one SIM entry. The log is append-only and supersede-only: a duplicate id is refused,
    a second line for the same subject needs ``supersedes``, and ``supersedes`` must name the live entry."""
    entry = _sim_validate(dict(entry))
    with _sim_locked(root):
        return _sim_append_unlocked(root, entry)


def _sim_append_unlocked(root, entry: dict) -> dict:
    """``append_sim_entry``'s checks and write, for a caller already holding ``_sim_locked``."""
    lines = _sim_lines(root)
    ids = {e["id"] for e in lines}
    if entry["id"] in ids:
        raise SimLogRefused(f"a sim entry is written once: {entry['id']}")
    live = _sim_live(lines)
    subject = _sim_subject(entry["id"])
    current = next((e for e in live if _sim_subject(e["id"]) == subject), None)
    supersedes = entry.get("supersedes")
    if supersedes is not None:
        if supersedes not in ids:
            raise SimLogRefused(f"supersedes names no sim entry: {supersedes}")
        if current is None or current["id"] != supersedes:
            raise SimLogRefused("supersedes must name the live entry for this subject")
    elif current is not None:
        raise SimLogRefused("a second sim entry for this subject without supersedes; changing one's "
                            "mind is a new line, not an edit")
    sim_path(root).parent.mkdir(parents=True, exist_ok=True)
    with sim_path(root).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, sort_keys=True) + "\n")
    return entry


def _sim_archive_ids(root) -> set[str]:
    """The ids already folded into the archive: re-materialising one would resurrect a superseded line.

    The archive travels with the log. When the live file's digests say lines were folded and the archive is
    gone, or holds fewer lines than the digests count, the folded set cannot be known (a digest holds counts and
    a checksum, not ids), so this refuses by name rather than letting a folded line come back."""
    p = sim_archive_path(root)
    owed = _sim_digest_folded(root)
    if not p.exists():
        if owed:
            raise SimLogRefused(f"sim-log.jsonl's digests say {owed} lines were folded into "
                                "sim-log.archive.jsonl and that file is missing: restore it beside the log "
                                "(it travels with sim-log.jsonl); without it a folded line would come back")
        return set()
    ids = set()
    raw = p.read_text().splitlines()
    lines = [ln for ln in raw if ln.strip()]
    if len(lines) < owed:
        raise SimLogRefused(f"sim-log.jsonl's digests say {owed} lines were folded into sim-log.archive.jsonl "
                            f"and it holds {len(lines)}: restore the archive beside the log; without its lines "
                            "a folded line would come back")
    for n, ln in enumerate(raw, 1):
        if not ln.strip():
            continue
        try:
            obj = json.loads(ln)
        except ValueError as exc:
            raise SimLogRefused(f"sim-log.archive.jsonl line {n} is not JSON ({exc}): a record that cannot "
                                "be read is refused, never dropped") from exc
        if isinstance(obj, dict) and obj.get("id"):
            ids.add(obj["id"])
    return ids


def _sim_append_if_absent(root, entry) -> bool:
    """Append ``entry`` only when its id is neither live nor folded-away; the idempotent form the readers use.
    The check and the append happen under one hold of ``_sim_locked``."""
    entry = _sim_validate(dict(entry))
    with _sim_locked(root):
        if any(e["id"] == entry["id"] for e in _sim_lines(root)):
            return False
        if entry["id"] in _sim_archive_ids(root):
            return False
        _sim_append_unlocked(root, entry)
        return True


def sim_compact(root) -> dict:
    """Fold the log's superseded lines into the archive, keeping the live set plus a digest line.

    Folded lines move verbatim to ``sim-log.archive.jsonl`` (oldest compaction first) and the live file is
    rewritten, atomically (a temp file plus rename), as the live lines in their original order plus one digest
    line ``{"kind": "compaction", "folded", "folded_sha256", "archive", "live", "at"}`` beside the older ones.
    ``folded_sha256`` is the sha256 of the exact bytes appended to the archive, so an audit proves what moved
    by hashing the archive's last ``folded`` lines. The archive is appended before the live file is replaced:
    a crash between the two duplicates lines, never loses them (the archive then holds more lines than the
    digests count, and the latest digest's tail hash still checks). The whole read-to-replace runs under
    ``_sim_locked``, the lock every SIM-log writer holds, so an append waits for the compaction and lands after
    the replace rather than inside the window where the rewrite would erase it. Idempotent: a second run folds
    nothing and leaves the bytes untouched. Returns ``{before_bytes, after_bytes, folded, live}``.
    """
    p = sim_path(root)
    if not p.exists():
        return {"before_bytes": 0, "after_bytes": 0, "folded": 0, "live": 0}
    with _sim_locked(root):
        return _sim_compact_unlocked(root)


def _sim_compact_unlocked(root) -> dict:
    """``sim_compact``'s body, for a caller holding ``_sim_locked``."""
    p = sim_path(root)
    if not p.exists():
        return {"before_bytes": 0, "after_bytes": 0, "folded": 0, "live": 0}
    # the archive check the read points run: compacting over a missing or short archive would write a new
    # archive that a restore of the old one then overwrites, losing the lines this run folds
    _sim_archive_ids(root)
    before = p.stat().st_size
    parsed: list[tuple[str, dict | None]] = []      # (line bytes, the entry, or None for a digest line)
    for n, ch in enumerate(p.read_text().splitlines(keepends=True), 1):
        if not ch.strip():
            continue
        try:
            obj = json.loads(ch)
        except ValueError as exc:
            raise SimLogRefused(f"sim-log.jsonl line {n} is not JSON ({exc}): a record that cannot "
                                "be read is refused, never dropped") from exc
        if isinstance(obj, dict) and obj.get("kind") == "compaction":
            _sim_check_digest(n, obj)
            parsed.append((ch, None))
        elif not isinstance(obj, dict) or not obj.get("id"):
            raise SimLogRefused(f"sim-log.jsonl line {n} is not a sim entry (a JSON object with an id): a "
                                "record that cannot be read is refused, never dropped")
        else:
            parsed.append((ch, obj))
    live_ids = {e["id"] for e in _sim_live([o for _, o in parsed if o is not None])}
    live = [ch for ch, o in parsed if o is not None and o["id"] in live_ids]
    folded = [ch for ch, o in parsed if o is not None and o["id"] not in live_ids]
    digests = [ch for ch, o in parsed if o is None]
    if not folded:
        return {"before_bytes": before, "after_bytes": before, "folded": 0, "live": len(live)}
    folded_bytes = "".join(ch if ch.endswith("\n") else ch + "\n" for ch in folded)
    digest = {"kind": "compaction", "folded": len(folded),
              "folded_sha256": hashlib.sha256(folded_bytes.encode("utf-8")).hexdigest(),
              "archive": "sim-log.archive.jsonl", "live": len(live),
              "at": datetime.now(timezone.utc).isoformat()}
    ap = sim_archive_path(root)
    ap.parent.mkdir(parents=True, exist_ok=True)
    with ap.open("a", encoding="utf-8") as fh:
        fh.write(folded_bytes)
    new_text = ("".join(ch if ch.endswith("\n") else ch + "\n" for ch in live + digests)
                + json.dumps(digest, sort_keys=True) + "\n")
    fd, tmppath = tempfile.mkstemp(dir=str(p.parent), prefix="sim-log.", suffix=".compacting")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(new_text)
        os.replace(tmppath, p)
    except BaseException:
        try:
            os.unlink(tmppath)
        except OSError:
            pass
        raise
    return {"before_bytes": before, "after_bytes": p.stat().st_size,
            "folded": len(folded), "live": len(live)}


def sync_sim(root) -> int:
    """Materialise SIM entries from the append-only disposition log (the existing artefact, read only).

    Golden intake is written at accept time in ``review``; disposition rulings have no other writer
    surface in slice 1, so the read points materialise them here, in ruling order.
    """
    appended = 0
    disp_path = state_dir(root) / "findings" / "dispositions.jsonl"
    if disp_path.is_file():
        from ..findings.store import DispositionLog
        for ruling in DispositionLog(disp_path).lines():
            entry = sim_entry_from_ruling(ruling)
            if _sim_append_if_absent(root, entry):
                appended += 1
    return appended


def sim_entries(root, problem) -> list[dict]:
    """The live same-problem entries, materialising disposition rulings first."""
    sync_sim(root)
    return [e for e in _sim_live(_sim_lines(root)) if e.get("problem") == problem]


def _sim_date_key(entry: dict):
    """The entry's recency key: its parsed ``date``, naive read as UTC, unparseable oldest of all."""
    try:
        moment = datetime.fromisoformat(str(entry.get("date") or ""))
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=timezone.utc)


def _sim_shown(entries: list[dict], k: int | None) -> tuple[list[dict], int]:
    """(The entries to surface, in write order, the spillover count). The most recent ``k`` by entry date
    (ties: the later line), defaulting to ``SIM_SURFACE_K``."""
    if k is None:
        k = SIM_SURFACE_K
    if k < 1:
        raise SimLogRefused("the surfaced top-k keeps at least one entry")
    if len(entries) <= k:
        return list(entries), 0
    ranked = sorted(range(len(entries)), key=lambda i: (_sim_date_key(entries[i]), i))
    keep = set(ranked[-k:])
    shown = [e for i, e in enumerate(entries) if i in keep]
    return shown, len(entries) - len(shown)


def sim_surface(root, problem, k=None) -> str:
    """The shared read point: the most recent ``k`` live same-problem entry ids (default
    ``SIM_SURFACE_K``), plus ``, and N more`` when entries spill, or the literal ``none`` when silent."""
    entries = sim_entries(root, problem)
    shown, spill = _sim_shown(entries, k)
    if not entries:
        return "none"
    line = "same-problem tuning memory: " + ", ".join(e["id"] for e in shown)
    return line if not spill else f"{line}, and {spill} more"


def sim_selector_lines(root, problem, k=None) -> list[str]:
    """The selector's review-sheet block: the surface line plus one line per surfaced same-problem entry."""
    surface = sim_surface(root, problem, k)
    if surface == "none":
        return [surface]
    shown, _ = _sim_shown(sim_entries(root, problem), k)
    lines = [surface]
    for e in shown:
        observed = e.get("observed") or {}
        note = observed.get("verdict") if isinstance(observed, dict) else str(observed)
        lines.append(f"  {e['id']} — predicted {e.get('predicted')}, observed {note}")
    return lines
