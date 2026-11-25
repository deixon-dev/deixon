"""Function line ranges of a JS/TS source text, for history and labels.

Unlike ``java_ranges``/``go_ranges`` (brace matching, because history reads every past version and the
extractors are out-of-process), this parses the text with the same tree-sitter grammars and runs the same
``_File`` collection as the extractor: the names are the extractor's q-names minus the module, by construction
never drifted. ``$init`` (the file top level) is left out: it is not a function for history's purposes.
Never raises: history reads every past version of a file, including broken ones.
"""

from __future__ import annotations

_PARSERS: dict[str, object] = {}


def _parse(source: str, suffix: str):
    from .node_extract import _parsers_for
    if suffix not in _PARSERS:
        _PARSERS[suffix] = _parsers_for(suffix)
    return _PARSERS[suffix].parse(source.encode("utf-8", "replace"))


def node_ranges(source: str, suffix: str = ".js") -> list[tuple[int, int, str]]:
    """(start line, end line, name) of every function the extractor would emit for ``source``.

    ``suffix`` picks the grammar (``.ts``/``.mts``/``.cts``/``.tsx`` are TypeScript, the rest JavaScript);
    names are q-names relative to the module (``f``, ``Cls.method``, ``outer$1``); ``$init`` excluded.
    """
    try:
        tree = _parse(source, suffix)
    except Exception:
        return []
    try:
        from .node_extract import _File, module_key
        rel = f"n{suffix}"
        mod = module_key(rel)
        f = _File(rel, source.encode("utf-8", "replace"), tree, mod)
        out = []
        for g in f.functions:
            if g["q"] == f"{mod}.$init":
                continue
            name = g["q"][len(mod) + 1:] if g["q"].startswith(mod + ".") else g["q"]
            out.append((g["start"], g["end"], name))
        return sorted(out)
    except Exception:
        return []
