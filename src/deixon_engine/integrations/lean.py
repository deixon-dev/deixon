"""Lean packages as requirements input: static, anchored, and explicit about trust.

The reader calls the existing Lean facts path (``index.lean.extract``: the weak text reader when
``DX_LEAN_EXTRACT`` is unset, or a verified person-exported ``lean-extract`` file when it is set)
and adds a strict source pass over the same module bytes for doc comments, header excerpts and
anchors. Nothing here starts ``lean``, ``lake`` or ``elan``, no second Lean parser is added, and
Lean sources are never written.

Public ``theorem``/``lemma`` declarations become anchored requirement candidates (with their
attached ``/-- ... -/`` doc comment, source header, formal statement and proof/trust status);
definitions and module docs are context/vocabulary; trust markers surface as explicit rows in the
existing ``lean_trust`` inventory. Each anchor is one token::

    lean:<percent-encoded-relative-path>:<keyword-line>:<qualified-name>#<sha16>

where ``sha16`` is the first 16 hex of SHA-256 over the declaration's source lines including its
attached doc block. Both done gates resolve ``@lean`` markers against a fresh source pass.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from urllib.parse import quote, unquote

from ..errors import Refusal
from ..index.lean import LeanError, extract, lean_module_files, lean_modules
from ..index.lean_text import _scan_file, is_weak_raw, lean_doc_blocks
from .record import LEAN_OFFER, chosen, note_lean_sources, sha_text

READ_CAP = 200_000
ROWS_MAX = 500

_ANCHOR = re.compile(r"^lean:(?P<path>[^:]+):(?P<line>\d+):(?P<name>[^#]+)#(?P<sha>[0-9a-f]{16})$")
_MODULE_DOC = re.compile(r"/-!(.*?)-/", re.S)
_FIELD = re.compile(r"^([^\W\d][\w'?!]*)\s*:\s*(.+)$", re.UNICODE)
_THEOREM_KINDS = ("theorem", "lemma")
_CONTEXT_KINDS = ("def", "abbrev", "opaque", "instance", "structure", "class", "inductive")


class LeanSourceRefused(Refusal):
    """The Lean source cannot be read as requirements input, or the person has not chosen Lean."""


def _extract_facts(root: Path) -> dict:
    """The one call into the existing Lean facts choke (pure reads; no process)."""
    return extract(root)


def _parse_anchor(anchor: str) -> dict | None:
    m = _ANCHOR.match(anchor)
    if not m:
        return None
    return {"file": unquote(m.group("path")), "line": int(m.group("line")),
            "name": m.group("name"), "sha16": m.group("sha")}


def _anchor(rel: str, line: int, name: str, sha16: str) -> str:
    return f"lean:{quote(rel, safe='/')}:{line}:{name}#{sha16}"


def _header_excerpt(lines: list[str], decl: dict) -> str:
    """The declaration's verbatim header lines, from the keyword through ``:=``/``where`` (bounded)."""
    out: list[str] = []
    for ln in lines[decl["start"] - 1:decl["end"]]:
        if out and ln.lstrip().startswith("|"):
            break
        if ":=" in ln:
            out.append(ln.split(":=", 1)[0].rstrip())
            break
        out.append(ln)
        if re.search(r"\bwhere\b", ln) or len(out) >= 12:
            break
    return "\n".join(out)


def _source_fields(lines: list[str], decl: dict) -> list[dict]:
    out = []
    if decl["kind"] not in ("structure", "class", "inductive"):
        return out
    for ln in lines[decl["start"]:decl["end"]]:
        s = ln.strip()
        if not s or s.startswith(("--", "/-")):
            continue
        m = _FIELD.match(s)
        if m:
            out.append({"name": m.group(1), "type": m.group(2).strip()})
    return out


def _module_pass(rel: str, mod: str, text: str) -> dict:
    """Source pass over one module: module docs, named declarations with strict docs/anchors, skips."""
    scan = _scan_file(rel, text)
    lines = scan["lines"]
    blocks = lean_doc_blocks(text)
    module_docs = []
    for m in _MODULE_DOC.finditer(text):
        start = text.count("\n", 0, m.start()) + 1
        end = text.count("\n", 0, m.end()) + 1
        module_docs.append({"kind": "module_doc", "file": rel, "module": mod, "line": start,
                            "end": end, "text": " ".join(m.group(1).split()), "anchor": None})
    used_doc_ends: set[int] = set()
    anonymous = 0
    declarations = []
    for d in scan["decls"]:
        block = blocks.get(d.get("atop", d["start"] - 1))
        if block:
            used_doc_ends.add(block["end"])
        if d.get("anonymous"):
            anonymous += 1
            continue
        start_idx = block["start"] - 1 if block else d["atop"]
        sha16 = hashlib.sha256("\n".join(lines[start_idx:d["end"]]).encode()).hexdigest()[:16]
        words = set(re.findall(r"\w+", d.get("prefix", "")))
        declarations.append({
            "kind": d["kind"], "name": d["q"], "file": rel, "module": mod,
            "line": d["start"], "end": d["end"], "doc": block["text"] if block else "",
            "doc_start": block["start"] if block else None,
            "doc_end": block["end"] if block else None,
            "header": _header_excerpt(lines, d), "fields": _source_fields(lines, d),
            "private": "private" in words, "sha16": sha16,
            "anchor": _anchor(rel, d["start"], d["q"], sha16),
        })
    orphan = sum(1 for key in blocks if key not in used_doc_ends)
    declarations.sort(key=lambda r: (r["line"], r["name"]))
    return {"module_docs": module_docs, "declarations": declarations,
            "anonymous_skipped": anonymous, "orphan_docs": orphan}


#: Lean's three standard logical axioms: ``#print axioms`` reports these for ordinary
#: classical proofs. ``Lean.ofReduceBool`` (the ``native_decide`` oracle) and
#: ``sorryAx`` are deliberately not standard here: they are trust holes, kept as
#: non-standard so a candidate using them stays ungrounded.
_STANDARD_AXIOMS = frozenset({"propext", "Classical.choice", "Quot.sound"})


def _axiom_name(name: str) -> str:
    return name[len("_root_."):] if name.startswith("_root_.") else name


def _classify_axioms(rows: list) -> tuple[set, dict]:
    """Split ``lean_trust.axioms`` rows into custom-axiom users and standard-axiom users.

    Each elaborated row is ``{"decl": <user>, "axioms": [<axiom names>]}``. A
    declaration stays grounded only when every listed axiom is one of Lean's
    standard axioms; anything else (including an unknown row shape) keeps the
    conservative ungrounded status.
    """
    custom_users: set[str] = set()
    standard: dict[str, list[str]] = {}
    for row in rows:
        if isinstance(row, dict) and row.get("decl"):
            decl = row["decl"]
            deps = row.get("axioms")
            if not isinstance(deps, list):
                custom_users.add(decl)
                continue
            names = [a for a in deps if isinstance(a, str)]
            if len(names) != len(deps):
                custom_users.add(decl)
                continue
            bad = sorted({_axiom_name(a) for a in names
                          if _axiom_name(a) not in _STANDARD_AXIOMS})
            good = sorted({_axiom_name(a) for a in names
                           if _axiom_name(a) in _STANDARD_AXIOMS})
            if bad:
                custom_users.add(decl)
            elif good:
                standard[decl] = sorted(set(standard.get(decl, [])) | set(good))
        elif isinstance(row, str):
            custom_users.add(row)
    return custom_users, standard


def _warning_flags(trust: dict, weak: bool) -> dict:
    if weak:
        sorry = set()
        sorry_spotted = trust.get("sorry_spotted") or []
        sorry = {r.get("decl") for r in sorry_spotted if isinstance(r, dict) and r.get("decl")}
        sorry |= set(trust.get("sorry_trans_spotted") or [])
        axioms = {r.get("decl") for r in (trust.get("axioms_spotted") or [])
                  if isinstance(r, dict) and r.get("decl")}
        standard: dict[str, list[str]] = {}
        unsafe = set(trust.get("unsafe_spotted") or [])
        partial = set(trust.get("partial_spotted") or [])
        native = {r.get("decl") for r in (trust.get("native_spotted") or [])
                  if isinstance(r, dict) and r.get("decl")}
        extern = trust.get("extern_spotted") or []
    else:
        sorry = set(trust.get("sorry_direct") or []) | set(trust.get("sorry_trans") or [])
        axioms, standard = _classify_axioms(trust.get("axioms") or [])
        unsafe = set(trust.get("unsafe") or [])
        partial = set(trust.get("partial") or [])
        native = {r.get("decl") for r in (trust.get("native_decide") or [])
                  if isinstance(r, dict) and r.get("decl")}
        extern = trust.get("extern") or []
    ext_sym = {}
    for row in extern:
        if isinstance(row, dict) and row.get("decl"):
            ext_sym.setdefault(row["decl"], row.get("sym"))
    return {"sorry": sorry, "axioms": axioms, "standard_axioms": standard,
            "unsafe": unsafe, "partial": partial, "native": native, "extern": ext_sym}


def _candidate_status(grade: str, q: str, kind: str, trust: dict, frow: dict | None) -> tuple[str, bool | None, list, list]:
    flags = _warning_flags(trust, grade == "weak")
    if grade == "weak":
        basis, grounded = "weak", None
    elif kind != "theorem" or frow is None or q in flags["sorry"] or q in flags["axioms"]:
        basis, grounded = "ungrounded", False
    else:
        basis, grounded = "lean-kernel-reported", True
    warnings = []
    if q in flags["native"]:
        warnings.append("native_decide")
    if q in flags["unsafe"]:
        warnings.append("unsafe")
    if q in flags["partial"]:
        warnings.append("partial")
    refs = set((frow or {}).get("refs") or [])
    for decl in sorted((refs | {q}) & set(flags["extern"])):
        sym = flags["extern"].get(decl)
        if decl == q:
            warnings.append(f"extern: {decl} ({sym})")
        else:
            warnings.append(f"references @[extern] {decl} ({sym})")
    # Only a grounded candidate carries a standard-axiom note; an ungrounded
    # row (custom axiom, sorry, absent declaration row or weak grade) reports [].
    standard = flags["standard_axioms"].get(q, []) if grounded is True else []
    return basis, grounded, warnings, standard


def _excerpt_chars(row: dict) -> int:
    return sum(len(row.get(k) or "") for k in ("doc", "header", "text", "statement", "statement_type"))


def read_lean_source(root: str | Path, path: str | None = None) -> dict:
    """Read a Lean package (or one relative ``.lean`` file/subdirectory) as requirements input.

    Refused until the person chose Lean, when there are no Lean modules, for an absolute/escaping/
    missing/non-``.lean`` path, or when the facts path raises ``LeanError`` (bad/stale export) —
    never falling back to text behind an explicit export.
    """
    root = Path(root)
    root_res = root.resolve()
    if not chosen(root, "lean"):
        raise LeanSourceRefused(LEAN_OFFER)
    files = lean_module_files(root)
    if not files:
        raise LeanSourceRefused(f"no Lean modules under {root}")
    if path is not None:
        p = Path(path)
        if p.is_absolute() or ".." in p.parts:
            raise LeanSourceRefused(f"path {path!r} must be relative to {root} with no '..'")
        target = (root / p).resolve()
        if target != root_res and root_res not in target.parents:
            raise LeanSourceRefused(f"path {path!r} escapes {root}")
        if not target.exists():
            raise LeanSourceRefused(f"path {path!r} does not exist inside {root}")
        if target.is_file():
            if target.suffix != ".lean":
                raise LeanSourceRefused(f"path {path!r} is not a .lean file")
            rel = target.relative_to(root_res).as_posix()
            selected = [(r, m) for r, m in files if r == rel]
            if not selected:
                raise LeanSourceRefused(f"no Lean module at {path!r} inside {root}")
        elif target.is_dir():
            rel_dir = target.relative_to(root_res).as_posix()
            prefix = "" if rel_dir == "." else rel_dir.rstrip("/") + "/"
            selected = [(r, m) for r, m in files if r.startswith(prefix)]
            if not selected:
                raise LeanSourceRefused(f"no Lean modules under {path!r} in {root}")
        else:
            raise LeanSourceRefused(f"path {path!r} is not a .lean file or directory inside {root}")
    else:
        selected = files
    try:
        raw = _extract_facts(root)
    except LeanError as exc:
        raise LeanSourceRefused(f"cannot read Lean facts: {exc}")
    grade = "weak" if is_weak_raw(raw) else "elaborated"
    facts_reader = (raw.get("provenance") or {}).get("reader") or ("lean-text" if grade == "weak" else "lean-extract")
    limits = list(raw.get("limits") or [])
    trust = raw.get("lean_trust") or {}
    fns_by_q: dict[str, dict] = {}
    for row in raw.get("functions") or []:
        if isinstance(row, dict) and row.get("q"):
            fns_by_q.setdefault(row["q"], row)
    classes_by_q = {c.get("name"): c for c in raw.get("classes") or [] if isinstance(c, dict)}

    passes = []
    seen_q: set[str] = set()
    shadowed = 0
    counts = {"files_count": len(selected), "candidates_count": 0, "context_count": 0,
              "private_skipped": 0, "anonymous_skipped": 0, "orphan_docs": 0,
              "shadowed_rows": 0, "omitted": 0}
    for rel, mod in selected:
        try:
            text = (root / rel).read_text(errors="replace")
        except OSError as exc:
            raise LeanSourceRefused(f"cannot read Lean source {rel}: {exc}")
        mp = _module_pass(rel, mod, text)
        counts["anonymous_skipped"] += mp["anonymous_skipped"]
        counts["orphan_docs"] += mp["orphan_docs"]
        candidates = []
        context = list(mp["module_docs"])
        for d in mp["declarations"]:
            if d["name"] in seen_q:
                shadowed += 1
            else:
                seen_q.add(d["name"])
            if d["private"]:
                counts["private_skipped"] += 1
                continue
            if d["kind"] in _THEOREM_KINDS:
                frow = fns_by_q.get(d["name"])
                basis, grounded, warnings, standard_axioms = _candidate_status(
                    grade, d["name"], "theorem", trust, frow)
                candidates.append({
                    "kind": "theorem", "name": d["name"], "file": rel, "module": mod,
                    "line": d["line"], "end": d["end"], "doc": d["doc"],
                    "statement": d["header"], "statement_type": (frow or {}).get("type") or "",
                    "anchor": d["anchor"], "proof_basis": basis, "grounded": grounded,
                    "standard_axioms": standard_axioms, "warnings": warnings,
                })
            elif d["kind"] in _CONTEXT_KINDS:
                fields = d["fields"]
                fact_fields = classes_by_q.get(d["name"], {}).get("fields") or []
                if fact_fields:
                    fields = [{"name": f.get("name"), "type": f.get("type", "")}
                              for f in fact_fields]
                context.append({
                    "kind": d["kind"], "name": d["name"], "file": rel, "module": mod,
                    "line": d["line"], "end": d["end"], "doc": d["doc"],
                    "header": d["header"], "fields": fields, "anchor": d["anchor"],
                })
        counts["candidates_count"] += len(candidates)
        counts["context_count"] += len(context)
        passes.append({"rel": rel, "mod": mod, "sha16": sha_text(text),
                       "candidates": candidates, "context": context,
                       "declarations": len(mp["declarations"]),
                       "private_skipped": sum(1 for d in mp["declarations"] if d["private"]),
                       "anonymous_skipped": mp["anonymous_skipped"], "orphan_docs": mp["orphan_docs"]})
    counts["shadowed_rows"] = shadowed

    used_chars = 0
    kept_rows = 0
    omitted: list[dict] = []
    out_files, out_candidates, out_context = [], [], []
    for p in passes:
        file_excerpt = sum(_excerpt_chars(r) for r in p["candidates"] + p["context"])
        if used_chars + file_excerpt > READ_CAP:
            omitted.append({"kind": "file", "path": p["rel"], "module": p["mod"], "reason": "READ_CAP"})
            continue
        used_chars += file_excerpt
        out_files.append({"path": p["rel"], "module": p["mod"], "sha16": p["sha16"],
                          "declarations": p["declarations"], "candidates": len(p["candidates"]),
                          "context": len(p["context"]), "private_skipped": p["private_skipped"],
                          "anonymous_skipped": p["anonymous_skipped"],
                          "orphan_docs": p["orphan_docs"]})
        for r in p["candidates"]:
            if kept_rows >= ROWS_MAX:
                omitted.append({"kind": "candidate", "path": p["rel"], "name": r["name"],
                                "reason": "ROWS_MAX"})
                continue
            out_candidates.append(r)
            kept_rows += 1
        for r in p["context"]:
            if kept_rows >= ROWS_MAX:
                omitted.append({"kind": "context", "path": p["rel"],
                                "name": r.get("name") or r["kind"], "reason": "ROWS_MAX"})
                continue
            out_context.append(r)
            kept_rows += 1
    counts["omitted"] = len(omitted)
    note_lean_sources(root, {p["rel"]: p["sha16"] for p in passes})
    next_sentence = (
        "Read grade and trust first: a weak text read proposes only (grounded is null), and elaborated facts "
        "report what the Lean build says (a theorem depending only on Lean's standard axioms remains grounded; "
        "a custom axiom makes it ungrounded) without checking generated code. Number public theorem/lemma "
        "candidates (never axioms or definitions); use context rows as vocabulary or C<n> context; ask the "
        "person about a missing or ambiguous requirement sentence. Put 'Source: Lean <root>' above the "
        "requirements and a trailing '@lean <anchor>' on each numbered line; re-read after edits and let the "
        "done gates check anchors."
    )
    if omitted:
        next_sentence += " This view is partial: omitted lists what the caps left out, beside the true counts."
    source = {"kind": "Lean", "path": str(root), "grade": grade, "facts_reader": facts_reader,
              "limits": limits,
              "attribution": "Lean source read through the existing Lean facts path; deixon proposes "
                             "anchored requirement candidates, not a proof of generated code"}
    return {"source": source, "grade": grade, "facts_reader": facts_reader, "limits": limits,
            "files": out_files, "omitted": omitted, "candidates": out_candidates,
            "context": out_context, "counts": counts, "trust": trust,
            "next": next_sentence}


def _source_entries(root: str | Path) -> list[dict]:
    root = Path(root)
    out = []
    for rel, mod in lean_module_files(root):
        try:
            text = (root / rel).read_text(errors="replace")
        except OSError:
            continue
        for d in _module_pass(rel, mod, text)["declarations"]:
            out.append({k: d[k] for k in ("kind", "name", "file", "module", "line", "end",
                                          "doc", "sha16", "anchor")})
    return out


def lean_source_index(root: str | Path) -> dict:
    """Pure source index of every named Lean declaration, keyed by its current anchor token."""
    return {d["anchor"]: d for d in _source_entries(root)}


def _as_reqs(reqs):
    from ..refine.requirements import Requirements, load_requirements
    if isinstance(reqs, (str, Path)):
        return load_requirements(reqs)
    if isinstance(reqs, Requirements):
        return reqs
    return reqs


def _evaluate(root: str | Path, reqs) -> tuple[list[str], dict | None]:
    reqs = _as_reqs(reqs)
    markers = []
    for rid, r in reqs.items.items():
        for anchor in getattr(r, "lean", ()) or ():
            markers.append((rid, anchor))
    if not markers:
        return [], None
    entries = _source_entries(root)
    by_file_name: dict[tuple[str, str], list[dict]] = {}
    for d in entries:
        by_file_name.setdefault((d["file"], d["name"]), []).append(d)
    has_modules = bool(lean_modules(root))
    choice = chosen(root, "lean")
    reasons: list[str] = []
    if not choice:
        reasons.append(
            "lean-anchors: the lean integration is not chosen; ask the person and record it with "
            "set_integration(name='lean', enabled=true) before relying on @lean anchors")
    counts = {"resolved": 0, "stale": 0, "unknown": 0, "malformed": 0}
    results = []
    for rid, anchor in markers:
        parsed = _parse_anchor(anchor)
        reason = ""
        if parsed is None:
            status = "malformed"
            reason = (f"lean-anchors: {rid} @lean {anchor}: malformed "
                      f"(expected lean:<file>:<line>:<decl>#<sha16>)")
        else:
            matches = by_file_name.get((parsed["file"], parsed["name"]), [])
            if any(e["line"] == parsed["line"] and e["sha16"] == parsed["sha16"] for e in matches):
                status = "resolved"
            elif matches:
                status = "stale"
                cur = matches[0]
                reason = (f"lean-anchors: {rid} @lean {anchor}: stale (now line {cur['line']} "
                          f"sha16 {cur['sha16']}; re-read read_lean_source and update the anchor)")
            else:
                status = "unknown"
                where = "" if has_modules else " (no Lean modules under root)"
                reason = f"lean-anchors: {rid} @lean {anchor}: unknown (no such declaration{where})"
        counts[status] += 1
        if reason:
            reasons.append(reason)
        results.append({"requirement": rid, "anchor": anchor, "status": status, "reason": reason})
    summary = {"total": len(markers), **counts, "choice": bool(choice), "markers": results}
    return reasons, summary


def lean_anchor_reasons(root: str | Path, reqs) -> list[str]:
    """Done-gate reasons for every non-resolved ``@lean`` marker (and for a missing Lean choice)."""
    return _evaluate(root, reqs)[0]


def lean_anchors_summary(root: str | Path, reqs) -> dict | None:
    """The ``lean_anchors`` summary reported beside the done-gate reasons (None with no markers)."""
    return _evaluate(root, reqs)[1]


def drift(root: str | Path, recorded: dict[str, str]) -> list[dict]:
    """Recorded Lean files that changed or went since a requirements read (shared drift shape)."""
    out = []
    for rel, h in sorted(recorded.items()):
        p = Path(root) / rel
        try:
            now = sha_text(p.read_text(errors="replace")) if p.is_file() else None
        except OSError:
            now = None
        if now != h:
            out.append({"file": rel, "change": "removed" if now is None else "changed since it was read"})
    return out
