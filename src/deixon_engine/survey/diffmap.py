"""Diff-to-slice map: a unified diff's new-side hunks -> stored proposals.

``map_diff_to_slices`` resolves each hunk to dotted function names with the same
convention ``function_history`` uses (index module + file-local qualified name,
matched exactly against proposal ``functions``), then tiers every stored
proposal: ``direct`` (a touched function is named), ``module`` (its module was
touched but none of its functions was named), or unaffected (absent from the
map). Touched functions no proposal names, and files that cannot be resolved,
are reported as unmapped: they are the bundle matcher's input, not silence.
Only the new side is mapped: the gate asks what the change touches now.
"""

from __future__ import annotations

from pathlib import Path

from ..index.python import CodeIndex
from .slices import _function_ranges_parsed, _hunk_functions, parse_hunks


def _proposal_dicts(proposals) -> list[dict]:
    if isinstance(proposals, dict) and ("scored_proposals" in proposals or "proposals" in proposals):
        from .slices import scored_of
        return scored_of(proposals) + list(proposals.get("pattern_proposals") or [])
    items = list(proposals)
    out = []
    for p in items:
        out.append(p.to_dict() if hasattr(p, "to_dict") else p)
    return out


def _java_ranges(index, path: str, mod: str) -> list[tuple[int, int, str]]:
    """A Java file's methods (and lambdas) as (start, end, name within the file's module), from the index."""
    return [(s.start, s.end, s.name[len(mod) + 1:]) for s in index.symbols.values()
            if s.kind == "method" and s.file == path and s.name.startswith(mod + ".")]


def map_diff_to_slices(diff: str, proposals, index: CodeIndex) -> dict:
    """Map ``diff`` (unified, ``-U0``) onto stored proposal dicts. Deterministic.

    Returns ``affected`` ([{id, tier, functions, modules}] in proposal order),
    ``unmapped_functions`` ([{function, file, hunks}]), ``unmapped_files``
    ([{file, reason}]), and ``touched_modules`` (sorted).
    """
    prop_dicts = _proposal_dicts(proposals)
    java = getattr(index, "language", "python") == "java"
    # a Java file's module symbol is its top-level class, so the files come from the index's own map
    dotted = dict(index.dotted) if java else {s.file: s.name for s in index.symbols.values() if s.kind == "module"}
    root = Path(index.root)
    touched: dict[str, dict] = {}
    touched_modules: set[str] = set()
    unmapped_files: list[dict] = []
    for path, hunks in parse_hunks(diff, "new").items():
        mod = dotted.get(path)
        if mod is None:
            unmapped_files.append({"file": path, "reason": "no module in index"})
            continue
        touched_modules.add(mod)
        try:
            src = (root / path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            unmapped_files.append({"file": path, "reason": "unreadable in tree"})
            continue
        ranges = _java_ranges(index, path, mod) if java else _function_ranges_parsed(src)[0]
        for s, c in hunks:
            for q in _hunk_functions(ranges, s, c):
                cell = touched.setdefault(f"{mod}.{q}", {"file": path, "hunks": []})
                cell["hunks"].append([s, c])
    named = set()
    for p in prop_dicts:
        named.update(p.get("functions") or [])
    affected = []
    for p in prop_dicts:
        funcs = set(p.get("functions") or [])
        hit = sorted(set(touched) & funcs)
        if hit:
            mods = sorted({touched[f]["file"] and dotted.get(touched[f]["file"], "") for f in hit} - {""})
            affected.append({"id": p["id"], "tier": "direct", "functions": hit, "modules": mods})
            continue
        mods = sorted(set(p.get("modules") or []) & touched_modules)
        if mods:
            affected.append({"id": p["id"], "tier": "module", "functions": [], "modules": mods})
    unmapped_functions = [{"function": f, "file": touched[f]["file"], "hunks": touched[f]["hunks"]}
                          for f in sorted(set(touched) - named)]
    return {"affected": affected, "unmapped_functions": unmapped_functions,
            "unmapped_files": unmapped_files, "touched_modules": sorted(touched_modules)}
