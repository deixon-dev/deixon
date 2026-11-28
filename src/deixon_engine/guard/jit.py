"""Golden guard: just-in-time before/after analysis + verdict cache + CI.

The structural tier is the default. Curated properties plug into the store: a property spec in the repo's
<pkg>/.deixon/ is recorded at approve time with its verdict, and
re-confirmed at run time against the head tree. A property that did not
confirm a defect at approval and confirms one now is BLOCKING, and
``--gate`` exits 1 on it. Without curated properties nothing can block
and the exit stays advisory. Properties are temporal (TLA+, ``--property
Spec.tla:Spec.cfg``) or structural (Alloy, ``--alloy-property
Model.als:Check``: 'confirmed' when the named check has a counterexample
instance in the model as derived from the head code); both share the
store, the review step and the baseline/flip semantics. What it does:

- ``approve``: snapshot a revision's canonical slices into a golden store
  (state -> canonical code hash + approval). This is the stored depth:
  property store / approval record / verdict cache, in one canonical-JSON record per slice.
- ``run``: regenerate proposals on base and head, canonical-diff them,
  rank + render (``guard/rank.py``). Slices whose head hash matches an approved
  golden hash are cache hits and stay silent across consecutive PRs.
  Exit 1 only with ``--gate`` and a BLOCKING item (impossible without
  curated properties; the flag exists so the gate can be switched on
  when a curated corpus lands, not before).

Usage:
  python3 jit.py approve --repo R --ref HEAD --pkg klippy --store golden.json
  python3 jit.py review --repo R --pkg klippy --store golden.json \
      --property Spec.tla:Spec.cfg [--decision accept|revise|reject]
  python3 jit.py run --repo R --base A --head B --pkg klippy --store golden.json [--gate]

``review`` is the human step between an agent authoring a property and
``approve`` recording it: it presents each candidate's claim in English,
its current verdict and its counterexample, then records accept (baseline
written), revise or reject (nothing written).
"""

import argparse
import functools
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from .canonical import canonical_proposals, function_bodies
from .rank import rank_items, render
from ..driver.identity import resolve_decided_by, sign_line
from ..errors import Refusal, RegistryFormatRefused, VersionImmutable
from ..gitexport import extract_tree
from ..layout import DECISION_STATE, STATE, registry_for, state_dir
from ..registry.folder import Registry, check_storable, locked_file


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
    from ..survey.slices import scored_of
    props = scored_of(d) + (d.get("pattern_proposals") or [])
    return props, _time.time() - t, idx


def _export(repo: str, ref: str, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    arc = subprocess.run(["git", "-C", repo, "archive", ref], capture_output=True)
    if arc.returncode != 0:
        raise RuntimeError(f"git archive {ref}: {arc.stderr.decode()[:200]}")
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


def _engine_digest(files: list[str]) -> str:
    """Digest of the running engine's bytes for ``files`` plus its data files (hashing every
    ``.py``). A cached result is reused only while the engine code it depends on is unchanged; a file
    missing now counts as changed."""
    h = hashlib.sha256()
    for rel in sorted(set(files) | set(_data_files())):
        b = _engine_bytes(rel)
        h.update(rel.encode() + b"\0" + (b"\1" + b if b is not None else b"\2") + b"\0")
    if "index/java.py" in files:            # a Java derivation ran the extractor jar, outside the engine's files
        from ..index.java import JAR
        h.update(b"jar\0" + (JAR.read_bytes() if JAR.is_file() else b"\2"))
    return h.hexdigest()[:16]


def _lookup(directory: Path, stem: str) -> tuple[Path, dict] | None:
    """The entry ``<stem>-<digest>.json`` whose recorded engine files still give its digest."""
    for f in sorted(directory.glob(f"{stem}-*.json"), key=lambda f: f.stat().st_mtime, reverse=True):
        try:
            d = json.loads(f.read_text())
            files = d["engine_files"]
        except (OSError, ValueError, KeyError, TypeError):
            continue                              # damaged, or written before engine digests were recorded
        if isinstance(files, list) and f.name == f"{stem}-{_engine_digest(files)}.json":
            f.touch()
            return f, d
    return None


def _store(directory: Path, stem: str, d: dict, keep: int) -> None:
    files = _loaded_engine_files()
    path = directory / f"{stem}-{_engine_digest(files)}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.{os.getpid()}.part")
    part.write_text(json.dumps({**d, "engine_files": files}))
    part.replace(path)
    for old in sorted(path.parent.glob("*.json"), key=lambda f: f.stat().st_mtime)[:-keep]:
        old.unlink(missing_ok=True)


def _derive(repo: str, ref: str, pkg: str, dst: Path, cache: bool = True):
    """Proposals and canonical form of <pkg> at ``ref``. A derivation is stored under the
    package's git tree id and the digest of the engine code it ran, which together fix its result,
    and reused by later runs. In the hook, a commit's base is the previous commit's head, so each commit
    derives one revision, not two. Fresh and cached results go through the same JSON normalisation, so
    they compare equal. Exports ``ref`` into ``dst`` only when it derives."""
    tree = _pkg_tree(repo, ref, pkg) if cache else None
    gdir = _git(repo, "rev-parse", "--absolute-git-dir") if tree else None
    cdir = Path(gdir.strip()) / "deixon-guard" / "cache" if gdir else None
    if cdir is not None and (hit := _lookup(cdir, tree)) is not None:
        try:
            return hit[1]["proposals"], {tuple(k): v for k, v in hit[1]["canonical"]}
        except (KeyError, TypeError):
            pass                                  # a damaged entry is derived again
    props, canon = _canonical_at(repo, ref, pkg, dst)
    d = json.loads(json.dumps({"proposals": props, "canonical": [[list(k), v] for k, v in canon.items()]}))
    if cdir is not None:
        _store(cdir, tree, d, CACHE_KEEP)
    return d["proposals"], {tuple(k): v for k, v in d["canonical"]}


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
    return hashlib.sha256(json.dumps(entry, sort_keys=True).encode()).hexdigest()[:16]


def _git(repo: str, *args: str) -> str | None:
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def _pkg_tree(repo: str, ref: str, pkg: str) -> str | None:
    """git's tree id for <pkg> at ``ref``: equal ids mean byte-identical trees."""
    out = _git(repo, "rev-parse", f"{ref}:{pkg.rstrip('/')}")
    return out.strip() if out else None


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
    sv = (f"{pkg.rstrip('/')}/{STATE}/",)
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
    from deixon_engine.checker.tlc import run_tlc
    from deixon_engine.confirm import ConfirmRefused
    sd = state_dir(root / pkg)
    run = run_tlc(sd / spec_name, sd / cfg_name)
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


def property_claims(spec: Path, cfg: Path) -> list[dict]:
    """Each checked property in the cfg, with the English claim written in the
    comment block directly above its definition in the spec (empty when the
    author wrote none -- the review says so rather than inventing one)."""
    import re
    cfg_text = cfg.read_text(errors="replace") if cfg.exists() else ""
    names: list[str] = []
    for line in cfg_text.splitlines():
        parts = line.replace("\\", " ").split()
        if parts and parts[0] in ("INVARIANT", "INVARIANTS", "PROPERTY"):
            names.extend(p for p in parts[1:] if p not in names)
    lines = spec.read_text(errors="replace").splitlines() if spec.exists() else []
    claims = []
    for name in names:
        claim = ""
        for i, line in enumerate(lines):
            if re.match(rf"{re.escape(name)}\s*==", line.strip()):
                block = []
                j = i - 1
                while j >= 0 and lines[j].strip().startswith("\\*"):
                    text = lines[j].strip()[2:].strip()
                    if text and not text.startswith("@"):
                        block.append(text)
                    j -= 1
                claim = " ".join(reversed(block))
                break
        claims.append({"name": name, "claim": claim})
    return claims


def alloy_claims(model: Path, check_name: str) -> list[dict]:
    """The English claim in the ``--`` comment block above ``assert <check_name>``
    in an Alloy model (empty when the author wrote none)."""
    import re
    lines = model.read_text(errors="replace").splitlines() if model.exists() else []
    for i, line in enumerate(lines):
        if re.match(rf"assert\s+{re.escape(check_name)}\b", line.strip()):
            block = []
            j = i - 1
            while j >= 0 and lines[j].strip().startswith("--"):
                text = lines[j].strip()[2:].strip()
                if text and not text.startswith("@"):
                    block.append(text)
                j -= 1
            return [{"name": check_name, "claim": " ".join(reversed(block))}]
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
        data = json.loads(store.read_text()) if store.exists() else {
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
        lists = property_lists(data)
        limits = data.get("limits") or {}
        lines.extend(dropped_lines(data))
        lines.append("  store now: " + "; ".join(
            f"{d} {len(lists[d])}" + (f" (limit {limits[d]})" if limits.get(d) is not None else "")
            for d in DOMAINS))
    if decision != "accept" and store.exists():
        lines.extend(dropped_lines(json.loads(store.read_text())))
    return "\n".join(lines), records


def dropped_lines(data: dict) -> list[str]:
    """Every property dropped from the store, and who approved the drop."""
    return [f"DROPPED {d['spec']}:{d['cfg']} ({d.get('lang', 'tla')}) at {d.get('at_ref')}, approved by "
            f"{(d.get('decided_by') or {}).get('client') or 'unknown'}: it no longer guards"
            for d in data.get("dropped") or []]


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


def approve(repo: str, ref: str, pkg: str, store: Path,
            properties: list[tuple[str, str]] | None = None,
            alloy_properties: list[tuple[str, str]] | None = None,
            temporal_limit: int | None = None,
            structural_limit: int | None = None,
            drop_properties: list[tuple[str, str]] | None = None,
            drop_alloy_properties: list[tuple[str, str]] | None = None, cache: bool = True,
            drop_decided_by: dict | None = None, signer: dict | None = None) -> dict:
    """A drop needs ``drop_decided_by``, the person's
    accepting elicitation record (``golden_approve`` asks them); each drop is logged in the store's ``dropped``."""
    old = json.loads(store.read_text()) if store.exists() else {}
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
    if drop and not (isinstance(drop_decided_by, dict) and drop_decided_by.get("action") == "accept"
                     and drop_decided_by.get("request_id")):
        raise ValueError(f"refusing to drop {', '.join(f'{s}:{c}' for s, c, _ in drop)} without the person's yes: "
                         "the property was accepted in golden_review, so only the person may stop it guarding "
                         "(golden_approve asks them by elicitation)")
    from ..workflow.carry import carry_gate
    kept = [k for k in accepted if k not in drop]
    carry_gate(Path(repo) / pkg, Path(repo), kept)  # S5: specs-R carried/waived, or E0 stubs disposed/guarded
    with tempfile.TemporaryDirectory(prefix="golden-p5-") as tmp:
        root = Path(tmp) / "tree"
        _, canon = _derive(repo, ref, pkg, root, cache)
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
                  "inputs": property_inputs(blobs, pkg, lang)}
                 for s, c, lang in kept]
    if cache:                                     # what approval checked, later runs need not
        for p in props:
            _store_verdict(_verdict_path(repo, p["spec"], p["cfg"], p["lang"], p["inputs"]),
                           p["spec"], p["cfg"], p["lang"], p["verdict_at_approve"])
    limits = dict(old.get("limits") or {})
    if temporal_limit is not None:
        limits["temporal"] = temporal_limit
    if structural_limit is not None:
        limits["structural"] = structural_limit
    check_limits({"properties": [], "limits": limits}, props)
    dropped = list(old.get("dropped") or []) + [
        {"spec": s, "cfg": c, "lang": lang, "at_ref": ref, "decided_by": drop_decided_by} for s, c, lang in drop]
    data = {"version": 1, "ref": ref, "limits": limits,
            "slices": {"|".join(k): {"code_hash": code_hash(v), "approved": True,
                                     "verdict": None}
                       for k, v in canon.items()},
            "properties": props,
            **({"dropped": dropped} if dropped else {}),
            **({"kept_by_person": old["kept_by_person"]} if old.get("kept_by_person") else {})}
    store.write_text(json.dumps(data, indent=1) + "\n")
    snapshot_file_history(store, data)
    reg = registry_for(repo)
    if reg is not None:
        snapshot_registry(reg, repo, pkg, store, data, ref, drop, signer=signer)
    return data


def store_name(pkg: str, store: Path) -> str:
    """This store's registry name: pkg-qualified, so two packages sharing a
    registry never share approval history."""
    base = re.sub(r"[^A-Za-z0-9_.-]+", ".", pkg).strip(".") or "pkg"
    return f"{base}__{Path(store).stem or 'golden'}"


def snapshot_file_history(store: Path, data: dict) -> int:
    """Append this approval to ``<store>.history/`` (``<n>.json`` + LATEST). The tree file
    itself is untouched here (``approve`` rewrites it as always). Returns n."""
    hdir = store.parent / (store.name + ".history")
    hdir.mkdir(parents=True, exist_ok=True)
    with locked_file(hdir / ".lock"):
        best = 0
        for p in hdir.iterdir():
            if p.suffix == ".json" and p.stem.isdigit():
                best = max(best, int(p.stem))
        n = best + 1
        payload = dict(data)
        payload["n"] = n
        (hdir / f"{n}.json").write_text(json.dumps(payload, indent=1) + "\n")
        latest = hdir / "LATEST"
        try:
            current = int(latest.read_text().strip())
        except (OSError, ValueError):
            current = 0
        if n > current:
            latest.write_text(str(n) + "\n")
        return n


def snapshot_registry(reg: Registry, repo: str, pkg: str, store: Path, data: dict,
                      ref: str, drop: list[tuple], tries: int = 100,
                      signer: dict | None = None) -> int:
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
    return json.loads(p.read_text())


def run(repo: str, base: str, head: str, pkg: str, store: Path | None = None,
        gate: bool = False, prop_results: list[dict] | None = None, cache: bool = True,
        registry: bool = True) -> tuple[int, str, dict]:
    """``registry=False`` judges the given store file even when one is configured (the
    post-commit hook's: the store its parent committed)."""
    if registry and store is not None:
        reg = registry_for(repo)
        golden = read_registry_store(reg, pkg, store) if reg is not None else (
            json.loads(store.read_text()) if store.exists() else {})
    else:
        golden = json.loads(store.read_text()) if store is not None and store.exists() else {}
    # an unchanged <pkg> tree cannot change a slice, so neither revision
    # is exported or re-derived.
    tree = _pkg_tree(repo, base, pkg)
    same = tree is not None and tree == _pkg_tree(repo, head, pkg)
    head_blobs = _blobs(repo, head) if golden.get("properties") else None
    reused = checked = cached = 0
    with tempfile.TemporaryDirectory(prefix="golden-p5-") as tmp:
        head_root = Path(tmp) / "head"
        if same:
            pa = pb = []
            ca = cb = {}
        else:
            pa, ca = _derive(repo, base, pkg, Path(tmp) / "base", cache)
            pb, cb = _derive(repo, head, pkg, head_root, cache)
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
    if golden.get("dropped"):                    # what no longer guards, said every run
        report += "\n" + "\n".join("  " + ln for ln in dropped_lines(golden))
    stats = {"items": len(items), "blocking": blocking, "cache_hits": hits,
             "slices": None if same else len(cb), "rederived": not same,
             "properties_reused": reused, "properties_checked": checked, "properties_cached": cached,
             "dropped": [f"{d['spec']}:{d['cfg']}" for d in golden.get("dropped") or []]}
    return (1 if (gate and blocking) else 0), report, stats


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("approve", "run"):
        p = sub.add_parser(name)
        p.add_argument("--repo", required=True)
        p.add_argument("--pkg", default="klippy")
        p.add_argument("--store", type=Path, required=True)
        if name == "approve":
            p.add_argument("--ref", default="HEAD")
            p.add_argument("--property", action="append", default=[],
                           metavar="SPEC:CFG",
                           help=f"curated property spec in <pkg>/{STATE}/ (repeatable)")
            p.add_argument("--alloy-property", action="append", default=[],
                           metavar="MODEL:CHECK",
                           help=f"curated Alloy structural property in <pkg>/{STATE}/ (repeatable)")
            p.add_argument("--drop-property", action="append", default=[],
                           metavar="SPEC:CFG",
                           help="remove this accepted TLA property from the store (repeatable)")
            p.add_argument("--drop-alloy-property", action="append", default=[],
                           metavar="MODEL:CHECK",
                           help="remove this accepted Alloy property from the store (repeatable)")
            p.add_argument("--temporal-limit", type=int, default=None,
                           help="cap on accepted temporal properties in the store")
            p.add_argument("--structural-limit", type=int, default=None,
                           help="cap on accepted structural properties in the store")
        else:
            p.add_argument("--base", required=True)
            p.add_argument("--head", default="HEAD")
            p.add_argument("--gate", action="store_true")
    p = sub.add_parser("review")
    p.add_argument("--repo", required=True)
    p.add_argument("--pkg", default="klippy")
    p.add_argument("--store", type=Path, required=True)
    p.add_argument("--ref", default="HEAD")
    p.add_argument("--property", action="append", default=[],
                   metavar="SPEC:CFG",
                   help=f"candidate TLA property spec in <pkg>/{STATE}/ (repeatable)")
    p.add_argument("--alloy-property", action="append", default=[],
                   metavar="MODEL:CHECK",
                   help=f"candidate Alloy structural property in <pkg>/{STATE}/ (repeatable)")
    p.add_argument("--decision", choices=("accept", "revise", "reject"), default=None,
                   help="omit to present only; accept records the baseline")
    a = ap.parse_args(argv)
    if a.cmd == "review":
        if not a.property and not a.alloy_property:
            ap.error("review needs at least one --property or --alloy-property")
        props = [tuple(x.split(":", 1)) for x in a.property]
        alloy_props = [tuple(x.split(":", 1)) for x in a.alloy_property]
        try:
            sheet, _ = review(a.repo, a.ref, a.pkg, a.store, props, a.decision, alloy_props)
        except ValueError as e:
            print(f"review refused: {e}")
            return 2
        print(sheet)
        return 0
    if a.cmd == "approve":
        props = [tuple(x.split(":", 1)) for x in a.property]
        alloy_props = [tuple(x.split(":", 1)) for x in a.alloy_property]
        try:
            d = approve(a.repo, a.ref, a.pkg, a.store, props, alloy_props,
                        a.temporal_limit, a.structural_limit,
                        [tuple(x.split(":", 1)) for x in a.drop_property],
                        [tuple(x.split(":", 1)) for x in a.drop_alloy_property])
        except ValueError as e:
            print(f"approve refused: {e}")
            return 2
        print(f"approved {len(d['slices'])} slices at {a.ref} -> {a.store}")
        for p in d["properties"]:
            print(f"  property {p['spec']}: verdict at approve = {p['verdict_at_approve']}")
        return 0
    code, report, stats = run(a.repo, a.base, a.head, a.pkg, a.store, gate=a.gate)
    print(report)
    slices = (f"cache hits: {stats['cache_hits']}/{stats['slices']} slices" if stats["rederived"]
              else "slices: not re-derived (package unchanged)")
    print(f"{slices}; properties: {stats['properties_reused']} reused, {stats['properties_cached']} cached, "
          f"{stats['properties_checked']} checked; "
          f"items: {stats['items']} (blocking {stats['blocking']}); "
          f"exit {'gate' if a.gate else 'advisory'}")
    return code


if __name__ == "__main__":
    sys.exit(main())
