"""The coverage map: what was examined, and how deeply.

Three states, never two: **examined** (census only, or a partial spec), **present but
unexamined**, and **not in this clone**. A module with a spec lists which of its exported
operations the spec models, and separately the private functions it models: a function counts
when a ``@code`` tag on a TLA+ definition with a written body names it. A placeholder models
nothing: a definition whose body is still ``FALSE`` or that is tagged ``@not-checked`` (the
skeleton's unwritten actions). Each definition is judged on its own, so two definitions of one
name (a skeleton's ``Next(t)`` beside the spec's ``Next``) cannot lend each other a body. A
skeleton module that cannot be checked yet (``Init == FALSE``, or a spec descending from a skeleton in which no
action is the agent's: ``is_unwritten``, the predicate ``PlaceholderRefused`` uses too) is listed under
``skeletons``, not ``specs``; each TLA+ spec's placeholder census is on the row under ``placeholders``. Every tag that no longer resolves in the code index is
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
    placeholders: dict = field(default_factory=dict)            # TLA+ spec path -> placeholder_census().to_dict()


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
    return [(name, body, tags) for name, body, tags, _ in _occurrences(text)]


def _occurrences(text: str) -> list[tuple[str, str, Tags, str]]:
    """``definition_occurrences`` with the raw text of the comments directly above each definition."""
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
        out.append((m.group(1), code[m.end():stop].strip(), tla_tags(above), above))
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


#: definitions the census never counts as actions: the spec's structure, not a step of the code
CENSUS_STRUCTURAL = ("Init", "Next", "Spec", "Fairness", "TypeOK", "vars")

#: an S3d split step's first comment line names its source action's origin (``workflow/split.py``); a step
#: written before that line carried the origin reads as generated
_SPLIT_SOURCE = re.compile(r"Mechanical split of \S+ \(S3d\), source origin (\w+)\.")

#: the header line the generator writes (``skeleton/tla.py``): prose, never a tag
CENSUS_LINE = re.compile(r"^\\\*\s*placeholders when last generated or merged: (\d+) of (\d+) actions\b.*$", re.M)


@dataclass(frozen=True)
class PlaceholderCensus:
    """How many of a TLA+ spec's actions are still the generator's ``FALSE`` placeholders.

    ``count`` of ``of`` actions are placeholders (``placeholders``, by name); ``agent_actions`` is how many
    written actions are the agent's; ``generated`` says whether any element is tagged ``@origin generated``
    (the spec descends from a skeleton)."""
    count: int
    of: int
    placeholders: tuple[str, ...]
    agent_actions: int
    generated: bool

    def to_dict(self) -> dict:
        return {"count": self.count, "of": self.of, "actions": list(self.placeholders),
                "agent_actions": self.agent_actions, "generated": self.generated}

    def line(self) -> str:
        """The skeleton header's line: when the figure was taken, and the names still FALSE."""
        names = f": {', '.join(self.placeholders)}" if self.placeholders else ""
        return (f"\\* placeholders when last generated or merged: {self.count} of {self.of} actions are FALSE, "
                f"not in Next, not checked{names}")


#: a TLA+ string literal, and a line-tail comment: neither is code, so a prime inside one is no prime
_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')
_TAIL_COMMENT = re.compile(r"\\\*.*$", re.M)
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _is_written_action(body: str) -> bool:
    """A written action body: a prime or ``UNCHANGED`` in its code (``skeleton.tla``'s ``_is_action_body``,
    with string literals and comments removed, so ``"job's"`` is no prime), and not a temporal formula (a
    ``[][A]_v`` property is the agent's property, not a step)."""
    code = _TAIL_COMMENT.sub("", _STRING.sub('""', body))
    s = code.strip()
    if s.startswith("[]") or s.startswith("<>") or "~>" in s:
        return False
    return "'" in code or "UNCHANGED" in code


def _reached_from_next(occ) -> set[str] | None:
    """The definitions ``Next`` reaches, by name through the bodies it uses; None when the module defines no
    ``Next`` (then nothing narrows the agent's actions)."""
    bodies: dict[str, list[str]] = {}
    for name, body, _tags, _above in occ:
        bodies.setdefault(name, []).append(body)
    if "Next" not in bodies:
        return None
    seen, todo = {"Next"}, ["Next"]
    while todo:
        for body in bodies.get(todo.pop(), ()):
            for tok in _IDENT.findall(_STRING.sub('""', body)):
                if tok in bodies and tok not in seen:
                    seen.add(tok)
                    todo.append(tok)
    return seen


def placeholder_census(text: str) -> PlaceholderCensus:
    """The census of a TLA+ module's text (one rule for every surface).

    An action is a definition with a written action body, or whose body is exactly ``FALSE`` and that is
    tagged ``@not-checked`` (operation and F5 failure placeholders alike, with or without ``@code``, whatever
    its name). The structural names (``CENSUS_STRUCTURAL``) are never actions, and a value set is not one; a
    terminally named written body with no ``@code`` (``confirm.TERMINAL_PCS``: a guarded ``Done``, completion,
    not a code step, as ``require_code_tags`` reads it) is not one either, while an ``End`` or ``Exit`` that
    models a function (``@code``) is an action like any other. A placeholder is an action whose body is
    ``FALSE``. An agent action is a written action that ``Next`` reaches (when the module defines ``Next``)
    and that is not tagged ``@origin generated`` (untagged counts as the agent's, as ``merge`` treats it), or
    such an S3d split step whose recorded source origin is not ``generated``; a split step with no recorded
    source origin counts as generated."""
    from ..confirm import TERMINAL_PCS
    occ = _occurrences(text)
    _, comments = strip_comments(text)
    generated = any(tla_tags(c[2]).origin == "generated" for c in comments)
    of, agent = 0, 0
    holders: list[str] = []
    reached = _reached_from_next(occ)
    for name, body, tags, above in occ:
        if name in CENSUS_STRUCTURAL:
            continue
        if body.strip() == "FALSE":
            if tags.not_checked is not None:
                of += 1
                holders.append(name)
            continue
        if not _is_written_action(body):
            continue
        if name.lower() in TERMINAL_PCS and not tags.code:
            continue          # a guarded Done is completion, not a step of the code (as require_code_tags reads it)
        of += 1
        if reached is not None and name not in reached:
            continue          # an action the checked behaviour never takes models nothing that was checked
        if tags.origin != "generated":
            agent += 1
            continue
        src = _SPLIT_SOURCE.search(above)
        if src is not None and src.group(1) != "generated":
            agent += 1
    return PlaceholderCensus(len(holders), of, tuple(sorted(holders)), agent, generated)


def census_line(text: str) -> tuple[int, int] | None:
    """The (count, of) the skeleton header's census line records, or None when the text has no such line."""
    m = CENSUS_LINE.search(text)
    return (int(m.group(1)), int(m.group(2))) if m else None


def is_unwritten(text: str) -> bool:
    """A TLA+ module nothing can be checked against yet, and the one predicate for coverage and for
    ``PlaceholderRefused``: its ``Init`` is ``FALSE`` (or missing), or it descends from a skeleton
    (``@origin generated``) and no action in it is the agent's."""
    occ = definition_occurrences(text)
    init = [body for name, body, _ in occ if name == "Init"]
    if not init or any(b.strip() == "FALSE" for b in init):
        return True
    c = placeholder_census(text)
    return c.generated and c.agent_actions == 0


#: an Alloy countable element's first line: a sig (any multiplicity, abstract or var), a fact, assert, pred, run
#: or check. ``module``, ``open`` and ``fun`` are not elements: a helper function is checked only through the
#: elements that call it, so it neither lifts the refusal nor carries it.
_ALLOY_ELEMENT = re.compile(
    r"^(?:(?:(?:abstract|one|lone|some|set|var)\s+)*sig\s+[A-Za-z_]\w*|(?:fact|assert|pred|run|check)\b)")


def _alloy_origins(text: str) -> tuple[list[str | None], bool, bool, bool]:
    """(origins, tagged, header, generated_tag): each countable element's ``@origin`` in order (None when the
    element carries none); whether any ``@origin`` tag, the structural skeleton's header line, and any
    ``@origin generated`` tag appear.

    An ``@origin`` tag governs the elements below it until a blank line (the datamodel arm's two-sigs-one-tag
    and assert+check shapes share one tag this way); only a blank line or another ``@origin`` tag ends its
    reach. Comments between a tag and its element (the structural arm's TODOs) neither spend nor move it, and
    neither does any other code line: a stray tag covers more rather than less (fail-closed)."""
    from ..skeleton.alloy import SKEL_HEADER
    origins: list[str | None] = []
    pending: str | None = None
    tagged = header = generated_tag = False
    for line in text.splitlines():
        s = line.strip()
        if not s:
            pending = None
            continue
        if s.startswith("--") or s.startswith("//"):
            if s.startswith(SKEL_HEADER):
                header = True
            origin = parse_tags(line).origin
            if origin is not None:
                pending = origin
                tagged = True
                generated_tag = generated_tag or origin == "generated"
            continue
        if _ALLOY_ELEMENT.match(s):
            origins.append(pending)
    return origins, tagged, header, generated_tag


def is_unwritten_alloy(text: str) -> bool:
    """An Alloy model nothing can be checked against yet, and the predicate ``PlaceholderRefused`` uses for it:
    it descends from a generator and no element in it is the agent's.

    Descent is any ``@origin generated`` tag, or the structural skeleton's header line with no ``@origin`` tag
    at all (a model generated before per-element tagging). An element is the agent's when it is untagged or
    tagged ``@origin agent`` — the TLA+ census's untagged rule — so a hand-extended model counts as written. A
    hand-written model quoting the header line with no ``@origin`` tags is refused until the line goes: that
    over-fire is fail-closed, with a one-line remedy (delete the false header)."""
    origins, tagged, header, generated_tag = _alloy_origins(text)
    if generated_tag:
        return not any(o is None or o == "agent" for o in origins)
    return header and not tagged


def alloy_generated_count(text: str) -> int:
    """How many countable Alloy elements are tagged ``@origin generated`` (the refusal's figure)."""
    origins, _, _, _ = _alloy_origins(text)
    return sum(1 for o in origins if o == "generated")


def is_skeleton_placeholder(path: Path) -> bool:
    """A TLA+ module listed under ``skeletons``, not ``specs``: ``is_unwritten`` of its text."""
    if path.suffix != ".tla":
        return False
    return is_unwritten(path.read_text())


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
        rows[-1].placeholders = {p.relative_to(index.root).as_posix(): placeholder_census(p.read_text()).to_dict()
                                 for p in specs if p.suffix == ".tla"}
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
