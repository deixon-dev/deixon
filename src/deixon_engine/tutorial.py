"""Guided walkthroughs of specs (tutorial mode).

``tutorial_spec`` (the MCP tool) narrates a TLA+ module or Alloy model for someone who
never reads specs: why this slice was chosen (its brief's rank and reason), the goal
(the checked properties in their claim words), a tour of the blocks, and how each
variable and step maps to code. ``side_by_side`` adds paired spec/code excerpts; without
it the walkthrough ends in the offer. Everything resolved comes from the checked
machinery (tags, points, digests); what does not resolve is marked, never guessed.
"""

from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path

import yaml

from .errors import Refusal
from .layout import STATE
from .tla.cfg import TlcConfig
from .trace.points import PointError, step_points

SKIP_DIRS = frozenset({".git", ".venv", "venv", "node_modules", "__pycache__", "target", "build",
                       "dist", STATE})
_REQ_LINE = re.compile(r"^(R\d+|NFR[\w-]*)\.\s*(.*)$")
_PY_DEF = re.compile(r"^\s*(?:def|class)\s+([A-Za-z_]\w*)|^\s*(?:[A-Za-z_]\w*\.)*([A-Za-z_]\w*)\s*=")
_JAVA_DEF = re.compile(r"\b([A-Za-z_]\w*)\s*[\(\=;]\s*(?:\{?\s*)$|^\s*(?:public|private|protected)?\s*"
                       r"(?:static\s+)?[\w<>\[\]., ]+\s+([A-Za-z_]\w*)\s*\(")


@dataclass(frozen=True)
class CodeSite:
    file: str            # relative to the root, posix; "" when unresolved
    line: int | None     # None when the file matched but the name did not
    excerpt: str | None = None


def _read(path: Path) -> list[str]:
    return path.read_text(errors="replace").splitlines()


def _inside(root: Path, path: Path) -> Path | None:
    try:
        return path.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return None


def _excerpt(lines: list[str], line: int | None, radius: int = 3) -> str | None:
    if line is None or not 1 <= line <= len(lines):
        return None
    lo, hi = max(0, line - 1 - radius), min(len(lines), line + radius)
    return "\n".join(f"{i + 1}: {lines[i]}" for i in range(lo, hi))


def locate_code(root: str | Path, ref: str) -> CodeSite | None:
    """The file (and, when found, the line) a dotted ``@code`` ref names. Candidate files are
    those whose stem is one of the ref's leading parts, ranked by longest dotted-tail match;
    the line is the trailing name's definition or assignment. None names nothing on disk."""
    root = Path(root)
    parts = [p for p in ref.split(".") if p]
    if len(parts) < 2:
        return None
    stems, want = set(parts[:-1]), parts[-1]
    best: tuple[int, Path] | None = None
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for fn in filenames:
            stem, ext = os.path.splitext(fn)
            if stem not in stems or ext not in (".py", ".java"):
                continue
            rel = Path(dirpath, fn).relative_to(root).as_posix()
            tail = rel[: -len(ext)].replace("/", ".")
            score = len(os.path.commonprefix([tail[::-1], ref[::-1]]))
            if best is None or score > best[0]:
                best = (score, Path(dirpath, fn))
    if best is None:
        return None
    rel = best[1].relative_to(root).as_posix()
    try:
        lines = _read(best[1])
    except OSError:
        return CodeSite(rel, None)
    rx = _PY_DEF if best[1].suffix == ".py" else _JAVA_DEF
    for i, ln in enumerate(lines, 1):
        m = rx.search(ln)
        if m and want in m.groups():
            return CodeSite(rel, i)
    return CodeSite(rel, None)


def _claim(comment: str, marker: str) -> str:
    """The prose above a definition: comment lines minus tag lines, markers stripped."""
    out = []
    for ln in comment.splitlines():
        t = re.sub(rf"^[\s{re.escape(marker)}]*", "", ln).strip()
        if t and not t.startswith("@"):
            out.append(t)
    return " ".join(out)


def _tla_claim(mod, name: str) -> str:
    d = mod.definitions.get(name)
    return _claim(d.comment, r"\\*()") if d else ""


def _alloy_claim(text: list[str], line: int) -> str:
    above = []
    for ln in text[line - 2::-1]:
        s = ln.strip()
        if not s.startswith("--"):
            break
        above.append(s)
    return _claim("\n".join(reversed(above)), "-")


def _slice_briefs(root: Path) -> list[dict]:
    out = []
    d = root / STATE / "slices"
    if d.is_dir():
        for p in sorted(d.glob("sl-*.yaml")) + sorted(d.glob("own-*.yaml")):
            try:
                data = yaml.safe_load(p.read_text()) or {}
            except (OSError, yaml.YAMLError):
                continue
            if isinstance(data, dict) and data.get("id"):
                out.append(data)
    return out


def _match(a: str, b: str) -> bool:
    return a == b or a.endswith("." + b) or b.endswith("." + a)


def _why(root: Path, targets: list[str], wanted: str | None) -> dict | None:
    briefs = _slice_briefs(root)
    if wanted:
        brief = next((b for b in briefs if b.get("id") == wanted), None)
        if brief is None:
            raise Refusal(f"no slice brief {wanted!r} under {STATE}/slices/")
        picks = [brief]
    else:
        scored = []
        for b in briefs:
            names = list(b.get("functions") or []) + list(b.get("state") or [])
            hit = sum(1 for n in names for t in targets if _match(str(n), t))
            if hit:
                scored.append((hit, -(b.get("rank") or 0), b))
        if not scored:
            return None
        picks = [sorted(scored, reverse=True)[0][2]]
    b = picks[0]
    return {"slice": b.get("id"), "rank": b.get("rank"), "track": b.get("track"),
            "score": b.get("score"), "why": b.get("why"), "properties": b.get("properties")}


def _requirements(root: Path, spec: Path, ids: list[str], given: str | None) -> dict | None:
    if not ids:
        return None
    cands = [Path(given)] if given else [spec.parent / "requirements.md", root / "requirements.md"]
    for c in cands:
        p = c if c.is_absolute() else root / c
        if not p.is_file():
            continue
        if _inside(root, p) is None:
            raise Refusal(f"{c} is outside the root")
        want, quotes = set(ids), []
        for ln in _read(p):
            m = _REQ_LINE.match(ln.strip())
            if m and m.group(1) in want:
                quotes.append({"id": m.group(1), "text": m.group(2)})
        return {"path": p.relative_to(root).as_posix(), "quotes": quotes}
    return None


def _sites(root: Path, spec: Path) -> tuple[dict[str, dict], bool]:
    """Step ``@at`` locations ({step: {file, line}}) and whether some tag failed to resolve."""
    try:
        points = step_points(root, spec)
    except (PointError, Refusal, OSError, ValueError):
        return {}, True
    return {name.lower(): {"file": pt.file, "line": pt.line}   # steps resolve case-insensitively
            for name, pt in points.items()}, False


def _pair(spec_lines: list[str], start: int, end: int, site: CodeSite | None,
          root: Path) -> dict:
    body = "\n".join(f"{i + 1}: {ln}" for i, ln in enumerate(spec_lines) if start <= i + 1 <= end)
    shown = "\n".join(body.splitlines()[:14])
    if len(body.splitlines()) > 14:
        shown += "\n…"
    out = {"spec": shown, "code": None}
    if site and site.file:
        p = root / site.file
        try:
            out["code"] = {"file": site.file, "line": site.line,
                           "excerpt": _excerpt(_read(p), site.line)}
        except OSError:
            out["code"] = {"file": site.file, "line": site.line, "excerpt": None}
    return out


def tutorial_tla(root: str | Path, module: str | Path, cfg: TlcConfig | None = None, *,
                 slice: str | None = None, requirements: str | None = None,
                 side_by_side: bool = False) -> dict:
    """Walk through a TLA+ module: why its slice, its goal, its blocks, and its code map."""
    from .tla.text import load_module
    root, spec = Path(root), Path(module)
    if not spec.is_absolute():
        spec = root / spec
    if not spec.is_file() or _inside(root, spec) is None:
        raise Refusal(f"{module} is not a spec under the root")
    mod = load_module(spec)
    lines = spec.read_text(errors="replace").splitlines()
    declared = list(cfg.declared()) if cfg else []
    targets = [c for _, t in mod.declaration_tags.values() for c in t.code]
    targets += [c for d in mod.definitions.values() for c in d.tags.code]
    points, map_failed = _sites(root, spec)
    tour_vars, tour_defs = [], []
    for v in mod.variables:
        line, tags = mod.declaration_tags.get(v, (None, None))
        refs = list(tags.code) if tags else []
        tour_vars.append({"name": v, "line": line, "kinds": mod.variable_kinds().get(v, []),
                          "code": [{"ref": r, **asdict(locate_code(root, r) or CodeSite("", None))}
                                   for r in refs]})
    for name, d in mod.definitions.items():
        kind = ("property" if name in declared else "action" if d.tags.at else
                "setup" if name in ("Init", "Next") or
                (cfg and name in (cfg.init, cfg.next, cfg.specification)) else "helper")
        tour_defs.append({"name": name, "line": d.line, "kind": kind, "claim": _tla_claim(mod, name),
                          "req": list(d.tags.req),
                          "at": points.get(name.lower())})
    req_ids = sorted({r for d in mod.definitions.values() for r in d.tags.req})
    out = {"kind": "tla", "spec": spec.relative_to(root).as_posix(),
           "why": _why(root, targets, slice),
           "goal": [{"name": n, "kind": "invariant" if cfg and n in cfg.invariants else "property",
                     "claim": _tla_claim(mod, n),
                     "req": list(mod.definitions[n].tags.req) if n in mod.definitions else []}
                    for n in declared],
           "constants": [{"name": c, "value": (cfg.constants.get(c) if cfg else None)}
                         for c in mod.constants],
           "variables": tour_vars, "definitions": tour_defs,
           "requirements": _requirements(root, spec, req_ids, requirements)}
    if map_failed:
        out["map_note"] = "some @at tags do not resolve; rerun the lints for the reason"
    if side_by_side:
        out["pairs"] = [{"step": n, **_pair(lines, d.line, d.line + d.body.count("\n"),
                                            CodeSite(**points[n.lower()], excerpt=None), root)}
                        for n, d in mod.definitions.items() if n.lower() in points]
        if not out["pairs"]:
            out["pairs_note"] = "no steps map to code lines, so there is nothing to pair"
    else:
        out["offer"] = ("call tutorial_spec again with side_by_side=true for spec/code excerpts "
                        "paired step by step")
    return out


def tutorial_alloy(root: str | Path, model: str | Path, *,
                   slice: str | None = None, requirements: str | None = None,
                   side_by_side: bool = False) -> dict:
    """Walk through an Alloy model: why its slice, its goal, its paragraphs, and its code map."""
    from .alloy.text import load_model
    root, spec = Path(root), Path(model)
    if not spec.is_absolute():
        spec = root / spec
    if not spec.is_file() or _inside(root, spec) is None:
        raise Refusal(f"{model} is not a model under the root")
    mod = load_model(spec)
    lines = spec.read_text(errors="replace").splitlines()
    targets = [c for p in mod.paragraphs for c in p.tags.code]
    tour, req_ids = [], set()
    for p in mod.paragraphs:
        req_ids |= set(p.tags.req)
        entry = {"kind": p.kind, "name": p.name, "line": p.line,
                 "claim": _alloy_claim(lines, p.line), "req": list(p.tags.req)}
        if p.kind in ("run", "check"):
            entry["target"] = p.target
        if p.tags.code:
            entry["code"] = [{"ref": r, **asdict(locate_code(root, r) or CodeSite("", None))}
                             for r in p.tags.code]
        tour.append(entry)
    checks = [p for p in mod.paragraphs if p.kind == "check"]
    out = {"kind": "alloy", "spec": spec.relative_to(root).as_posix(),
           "why": _why(root, targets, slice),
           "goal": [{"name": p.target or p.name, "kind": "assert",
                     "claim": _alloy_claim(lines, (mod.named("assert", p.target).line
                                                   if p.target and mod.named("assert", p.target) else p.line)),
                     "req": list((mod.named("assert", p.target).tags.req
                                  if p.target and mod.named("assert", p.target) else p.tags.req))}
                    for p in checks],
           "paragraphs": tour, "requirements": _requirements(root, spec, sorted(req_ids), requirements)}
    if side_by_side:
        out["pairs"] = []
        for p in mod.paragraphs:
            if not p.tags.code:
                continue
            site = locate_code(root, p.tags.code[0])
            end_line = mod.text.count("\n", 0, p.end) + 1
            out["pairs"].append({"step": p.name or p.kind,
                                 **_pair(lines, p.line, end_line, site, root)})
        if not out["pairs"]:
            out["pairs_note"] = "no paragraphs cite code, so there is nothing to pair"
    else:
        out["offer"] = ("call tutorial_spec again with side_by_side=true for spec/code excerpts "
                        "paired paragraph by paragraph")
    return out
