"""The coverage map: what was examined, and how deeply.

Three states, never two: **examined** (census only, or a partial spec), **present but
unexamined**, and **not in this clone**. A module with a spec lists which of its exported
operations the spec models, and separately the private functions it models: a function counts
when a ``@code`` tag on a TLA+ definition with a written body names it. A placeholder models
nothing: a definition whose body is still ``FALSE`` or that is tagged ``@not-checked`` (the
skeleton's unwritten actions). Each definition is judged on its own, so two definitions of one
name (a skeleton's ``Next(t)`` beside the spec's ``Next``) cannot lend each other a body. A
skeleton module that cannot be checked yet (``Init == FALSE``, or every action a placeholder) is
listed under ``skeletons``, not ``specs``. Every tag that no longer resolves in the code index is
reported as stale. Unexamined areas are listed in risk order. Without this map, "no findings"
reads as "clean".

A tagged form (``skeleton/tagged_forms.py``: ``X:iter``, ``X:tmp``, ``X:len``, ``<library.Class>:ended``, a
function-local path, a local lock, a library lifecycle method) resolves by the rule the lint uses
(``tagged_forms.names_code``, which ``compose/check.py`` applies), so a form the lint accepts is never stale. A form that names a project function (a function-local path, a local's
``:iter``) claims that function as confirm reads it (``tagged_forms.form_function``), so a private function modelled
only through a form is listed under ``modelled_private``.

A fourth state, **not indexed (unparsed)**: a file this Python cannot parse, even through the index's Python 2
rewrite, has no functions in the index, so it can be neither modelled nor counted as unmodelled. Each such
file is listed in a row of its own (``file``, ``parse_error``), and its bundle's row names it under
``unparsed_files``; a bundle none of whose files parse is itself in that state. Files the index read only
through the Python 2 rewrite (``CodeIndex.py2_files``) are named under ``py2_rewritten``: indexed, but from
rewritten text. ``parse_summary`` counts both.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..index.python import CodeIndex, bundle_name
from ..layout import module_spec_dir
from ..skeleton import tagged_forms
from ..tla.text import _DEF, _END, _declaration_tags, strip_comments, tla_tags
from ..trace.tags import Tags, parse_tags
from .census import Census


@dataclass
class ModuleCoverage:
    bundle: str
    members: list[str]
    state: str                     # examined | present but unexamined | not in this clone | not indexed (unparsed)
    depth: str                     # partial spec | census only | none
    specs: list[str] = field(default_factory=list)
    exported: int = 0
    modelled: list[str] = field(default_factory=list)
    unmodelled: list[str] = field(default_factory=list)
    stale_tags: list[str] = field(default_factory=list)
    risk: float | None = None
    modelled_private: list[str] = field(default_factory=list)   # modelled functions that are not exported
    skeletons: list[str] = field(default_factory=list)          # generated placeholders: nothing checkable yet
    unparsed_files: list[str] = field(default_factory=list)     # this bundle's files the index could not parse
    py2_rewritten: list[str] = field(default_factory=list)      # this bundle's files parsed only through the Py2 rewrite
    file: str | None = None                                     # an unparsed file's row: the file
    parse_error: str | None = None                              # an unparsed file's row: "line N: message"


UNPARSED = "not indexed (unparsed)"


def unparsed_files(index: CodeIndex) -> list[dict]:
    """Every file the index could not parse: {file, module, dotted, line, error}."""
    return [{"file": s.file, "module": s.module, "dotted": s.function, "line": s.line, "error": s.note}
            for s in sorted(index.of("unparsed-file"), key=lambda s: s.file)]


def py2_rewritten(index: CodeIndex) -> list[str]:
    """The files the index parsed only through its Python 2 rewrite (``CodeIndex.py2_files``, when the index
    records it)."""
    p2 = getattr(index, "py2_files", None) or {}
    if isinstance(p2, dict):
        return sorted(p2)
    return sorted(str(getattr(x, "file", x)) for x in p2)


def parse_summary(index: CodeIndex) -> dict:
    """How much of the code the index could read: file counts, the unparsed files with their errors, and the
    files read only through the Python 2 rewrite."""
    files = sorted({f for m in index.modules.values() for f in m.files})
    bad = unparsed_files(index)
    p2 = py2_rewritten(index)
    return {"files": len(files), "unparsed": len(bad), "py2_rewritten": len(p2),
            "parsed_directly": len(files) - len(bad) - len(p2),
            "unparsed_files": [f"{u['file']}:{u['line']} ({u['error']})" for u in bad],
            "py2_rewritten_files": p2,
            "note": (f"{len(bad)} of {len(files)} file(s) could not be parsed, even through the Python 2 rewrite: "
                     f"their functions are absent from the index, so they are neither modelled nor counted as "
                     f"unmodelled ({UNPARSED})" if bad else "every file was parsed")
                    + (f"; {len(p2)} file(s) were parsed only through the Python 2 rewrite" if p2 else "")}


def spec_code_refs(path: Path) -> list[str]:
    text = path.read_text()
    if path.suffix == ".tla":
        _, comments = strip_comments(text)
        return [r for c in comments for r in tla_tags(c[2]).code]
    chunks = [line for line in text.splitlines() if "--" in line or "//" in line]
    refs: list[str] = []
    for c in chunks:
        refs += parse_tags(c).code
    return refs


def definition_occurrences(text: str) -> list[tuple[str, str, Tags]]:
    """(name, comment-free body, tags of the comments directly above) for every definition in a TLA+
    module, in order. Unlike ``read_module``'s name-keyed map, a name defined twice appears twice."""
    code, comments = strip_comments(text)
    end = _END.search(code)
    body_end = end.start() if end else len(code)
    _, decl_comments = _declaration_tags(code, comments)
    starts = [m for m in _DEF.finditer(code) if m.start() < body_end]
    out = []
    for idx, m in enumerate(starts):
        stop = starts[idx + 1].start() if idx + 1 < len(starts) else body_end
        tail = re.search(r"^(VARIABLES?|CONSTANTS?|ASSUME|THEOREM|-{4,})\b", code[m.end():stop], re.M)
        if tail:
            stop = m.end() + tail.start()
        prev_end = starts[idx - 1].end() if idx else 0
        above = "\n".join(c[2] for c in comments if prev_end <= c[0] < m.start() and c[0] not in decl_comments)
        out.append((m.group(1), code[m.end():stop].strip(), tla_tags(above)))
    return out


def is_placeholder(body: str, tags: Tags) -> bool:
    """An unwritten action: its body is still ``FALSE``, or it is tagged ``@not-checked``."""
    return body.strip() == "FALSE" or tags.not_checked is not None


def modelling_refs(path: Path) -> list[str]:
    """The @code references that claim a model. In a TLA+ module, those on definitions that are not
    placeholders (``is_placeholder``); tags elsewhere (on variables, constants) model state, not
    operations. In an Alloy model, every reference."""
    if path.suffix != ".tla":
        return spec_code_refs(path)
    return [r for _, body, tags in definition_occurrences(path.read_text())
            if not is_placeholder(body, tags) for r in tags.code]


def is_skeleton_placeholder(path: Path) -> bool:
    """A TLA+ module nothing can be checked against yet: its ``Init`` is ``FALSE`` (or missing), or
    it has ``@code``-tagged actions and every one of them is a placeholder."""
    if path.suffix != ".tla":
        return False
    occ = definition_occurrences(path.read_text())
    init = [body for name, body, _ in occ if name == "Init"]
    if not init or any(b.strip() == "FALSE" for b in init):
        return True
    tagged = [(body, tags) for name, body, tags in occ if tags.code and name not in ("Init", "Next", "Spec")]
    return bool(tagged) and all(is_placeholder(b, t) for b, t in tagged)


def module_specs(index: CodeIndex, bundle: tuple[str, ...]) -> list[Path]:
    """A bundle's specs, from the ``.deixon/`` directory of any of its member packages."""
    out = []
    for member in bundle:
        d = module_spec_dir(index, (member,))
        if d.is_dir():
            out += [p for p in d.iterdir() if p.suffix in (".tla", ".als") and not p.name.endswith("_Refines.tla")]
    return sorted(set(out))


def _in_bundle(sym, bundle: tuple[str, ...]) -> bool:
    return sym is not None and any(sym.name == m or sym.name.startswith(m + ".") for m in bundle)


def coverage_map(index: CodeIndex, census: Census | None = None) -> list[ModuleCoverage]:
    risk = {r["module"]: r["score"] for r in census.risk} if census else {}
    rows: list[ModuleCoverage] = []
    bad = unparsed_files(index)
    p2 = set(py2_rewritten(index))
    java = getattr(index, "language", "python") == "java"
    for b in index.bundles:
        specs = module_specs(index, b)
        if java:
            # one Java module's state folder serves every package in it, so a spec counts for a bundle only when
            # it cites that bundle's code (else every package of a module reads "partial spec" for specs of one)
            specs = [p for p in specs if any(_in_bundle(index.resolve(r), b) for r in spec_code_refs(p))]
        exported = sorted(op for m in b for op in index.modules[m].exported)
        refs = [r for p in specs for r in spec_code_refs(p)]
        resolved = {r: index.resolve(r) for r in refs}
        # a tagged form names code by the lint's rule: never stale
        forms = {r for r, s in resolved.items() if s is None and tagged_forms.names_code(index, r)}
        for r in sorted(forms):
            fq = tagged_forms.form_function(index, r)
            if fq is not None and index.symbols.get(fq) is not None:
                resolved[r] = index.symbols[fq]       # the function the form is written in, as confirm reads it
        # file citations (migrations/0042.sql#uq_order) are checked by the data-model generator, not here
        stale = sorted({r for r, s in resolved.items() if s is None and r not in forms and "#" not in r
                        and "/" not in r})
        claimed = [s for p in specs for r in modelling_refs(p) if (s := resolved.get(r)) is not None]
        hit = {s.name for s in claimed}
        modelled = [op for op in exported if op in hit]
        # the bundle's own functions a written action models that are not exported (private helpers)
        private = sorted({s.name for s in claimed if s.kind in ("function", "method") and s.module in b
                          and s.name not in exported})
        skeletons = [p for p in specs if is_skeleton_placeholder(p)]
        real = [p for p in specs if p not in skeletons]
        bad_here = [u for u in bad if u["module"] in b]
        files_here = {f for m in b for f in index.modules[m].files}
        if real or modelled or private:
            state, depth = "examined", "partial spec"
        elif files_here and len({u["file"] for u in bad_here}) >= len(files_here):
            state, depth = UNPARSED, "none"          # nothing of the bundle is in the index
        elif census is not None:
            state, depth = "examined", "census only"
        else:
            state, depth = "present but unexamined", "none"
        rows.append(ModuleCoverage(bundle_name(b), list(b), state, depth,
                                   [p.relative_to(index.root).as_posix() for p in real], len(exported),
                                   modelled, [op for op in exported if op not in hit], stale,
                                   max((risk.get(m, 0) for m in b), default=None) if risk else None,
                                   private, [p.relative_to(index.root).as_posix() for p in skeletons],
                                   [u["file"] for u in bad_here], sorted(f for f in p2 if f in files_here)))
        if state == UNPARSED and len(bad_here) == 1:
            rows[-1].file, rows[-1].parse_error = bad_here[0]["file"], f"line {bad_here[0]['line']}: {bad_here[0]['error']}"
            continue                                 # a one-file module: its row is the file's
        for u in bad_here:
            # members stays empty: the bundle's row lists its modules once; this row is one file of them
            rows.append(ModuleCoverage(bundle_name(b), [], UNPARSED, "none", file=u["file"],
                                       parse_error=f"line {u['line']}: {u['error']}"))
    if census is not None:
        absent = set(census.boundary.missing_imports) | set(census.shared.get("not_in_clone", []))
        for name in sorted(absent):
            rows.append(ModuleCoverage(name, [name], "not in this clone", "none"))
    order = {"partial spec": 0, "census only": 1, "none": 2}
    return sorted(rows, key=lambda r: (r.state == "not in this clone", order[r.depth],
                                       -(r.risk or 0), r.bundle, r.file is not None, r.file or ""))


#: The first-look report's last section: the marker line plus the canonical rendering below it, pasted
#: from the ``coverage`` reply's ``report_block`` unedited. The prose gate (``review/prose.py``) refuses
#: a ``first-look`` draft whose tail is not these bytes against live coverage.
COVERAGE_MARKER = "## Coverage map (unedited paste of the coverage reply)"


def render_coverage(report: dict) -> str:
    """The canonical text of a ``coverage`` reply (its ``modules`` and ``parse``): sorted keys, indent 1,
    no trailing newline. Canonical so a faithful paste byte-matches and an edited number cannot."""
    return json.dumps({k: report[k] for k in ("modules", "parse")}, sort_keys=True, indent=1)


def coverage_block(report: dict) -> str:
    """The paste-ready block: the marker line plus the canonical rendering."""
    return COVERAGE_MARKER + "\n" + render_coverage(report)
