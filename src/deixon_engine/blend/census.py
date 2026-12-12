"""The enumerated-writer census: absence is a claim about a printed universe, never a clean bill (design §3 S6).

The universe is the design's W1–W4 and it is printed with every finding, with its per-surface counts, the
excluded paths and what is declared out:

``W1``
    a call that writes, appends, truncates or creates a file;
``W2``
    a path-typed copy/move/rename/link helper;
``W3``
    a command or tool invocation whose argv or declared input carries a path — a subprocess/shell argv, a tool
    registry handler, an MCP tool call, with a non-literal argv listed ``unresolved`` and counted as an unknown
    writer;
``W4``
    a declared path effect in ``SKILL.md``/MCP/agent config, which is a declaration and not code.

Declared out, each printed with its reason and a count: test/fixture/example/benchmark/vendored paths (not
production writers), files the reader cannot parse, and **every enforcement layer outside the tree** —
sandbox/container policy, the harness's permission layer, server-side validation for an out-of-tree server, OS
permissions. Those are unmodelled, therefore **unrefuted**, so a finding never reads "the system does not
enforce it" and is worded "among the enumerated writers".

The guarded-writer positive control is the census's own falsifier: a census is trusted only where a guard has
first been found, so :func:`run_census` refuses rather than clears when the control cannot find one
(``census-control-failed``) or when the reviewed tree has no in-scope writer at all (``census-undetermined``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .errors import Refused

#: W1: a call that writes, appends, truncates or creates a **file**. On a Node tree only a file-system call counts —
#: ``stream.write``/``buf.write`` write to a buffer or a socket and are not file writers, and counting them would
#: inflate the universe with rows no path obligation could ever be about.
W1_CALLS = frozenset({
    "writeFile", "writeFileSync", "appendFile", "appendFileSync", "truncate", "truncateSync", "createWriteStream",
    "open", "openSync", "mkdir", "mkdirSync", "unlink", "unlinkSync", "rm", "rmSync", "rmdir", "rmdirSync",
    "write_text", "write_bytes", "touch", "makedirs",
})

#: W2: a path-typed copy/move/rename/link helper. ``replace``/``copy``/``move`` are deliberately absent: on a Node
#: tree they are string methods, and a string ``replace`` is not a file writer.
W2_CALLS = frozenset({"copyFile", "copyFileSync", "copy2", "copytree", "rename", "renameSync", "link", "linkSync",
                      "symlink", "symlinkSync", "cp", "cpSync", "move", "moveSync", "shutil.copy", "shutil.move"})

#: W3: a command/tool invocation whose argv may carry a path. A bare ``run``/``invoke``/``dispatch`` is not
#: attributed: a method called ``run`` has no path contract, and guessing one would invent the writer.
W3_CALLS = frozenset({"exec", "execSync", "execFile", "execFileSync", "spawn", "spawnSync", "fork", "call_tool",
                      "callTool"})

#: Receivers that make a Node write a **file** call. A bare name (an imported ``writeFileSync``) counts too.
FILE_RECEIVERS = frozenset({"fs", "fsp", "fs.promises", "promises"})

#: Field names that make an argument a path for W3's declared-input reading.
PATH_FIELDS = ("path", "file", "filename", "filepath", "dir", "dst", "dest", "src", "source", "target", "out",
               "output", "cwd")

#: Guards that read as a containment check against an anchored root. They are *found*, not judged: the census
#: reports the guard's text so a reader can decide whether it contains anything.
CONTAINMENT = ("contained", "containment", "is_relative_to", "resolve", "within", "commonpath", "startswith",
               "relative_to", "inside", "under", "subpath")

SURFACES = ("W1", "W2", "W3", "W4")


@dataclass(frozen=True)
class Writer:
    """One enumerated writer, with the surface it belongs to, its path argument and the guard found on it."""

    surface: str
    file: str
    line: int
    call: str
    path_arg: str
    guard: str
    verdict: str        # ENFORCED | ABSENT | UNRESOLVED | DECLARED-OUT

    def to_dict(self) -> dict:
        return {"surface": self.surface, "at": f"{self.file}:{self.line}", "call": self.call,
                "path_arg": self.path_arg, "guard": self.guard, "verdict": self.verdict}


@dataclass
class Census:
    root: str
    writers: list[Writer] = field(default_factory=list)
    counts: dict = field(default_factory=dict)
    control: dict = field(default_factory=dict)
    verdict: str = ""
    refusal: Refused | None = None

    def absent(self) -> list[Writer]:
        return [w for w in self.writers if w.verdict == "ABSENT"]

    def enforced(self) -> list[Writer]:
        return [w for w in self.writers if w.verdict == "ENFORCED"]

    def to_dict(self) -> dict:
        return {"tree": self.root, "writer_universe": "W1 file write call | W2 path-typed copy/move/rename/link | "
                "W3 command/tool invocation with a path arg | W4 declared path effect",
                "counts": dict(self.counts), "writers": [w.to_dict() for w in self.writers],
                "control": dict(self.control), "verdict": self.verdict,
                "refused": self.refusal.to_dict() if self.refusal else None}


def _last(call: str) -> str:
    return call.rsplit(".", 1)[-1]


def _path_arg(site) -> str:
    """The path argument the site names: a literal when the source prints one, else ``<unresolved>``."""
    text = site.text
    for quoted in ("'", '"', "`"):
        start = text.find(quoted)
        while start != -1:
            end = text.find(quoted, start + 1)
            if end == -1:
                break
            literal = text[start + 1:end]
            if "/" in literal or "\\" in literal or "." in literal.rsplit("/", 1)[-1]:
                return literal
            start = text.find(quoted, end + 1)
    return "<unresolved>"


def _guard_of(site, file_sites) -> tuple[str, bool]:
    """The guard in force at ``site``: its enclosing conditions, else a containment guard in the same file."""
    if site.guards:
        return " > ".join(site.guards), True
    for other in file_sites:
        if other is site or not other.guards:
            continue
        for condition in other.guards:
            if any(word in condition.lower() for word in CONTAINMENT):
                return f"{condition}@{other.file}:{other.line}", True
    return "none", False


def _writers(reader, surface_calls: frozenset, surface: str, need_path: bool = True) -> list[Writer]:
    out: list[Writer] = []
    node = getattr(reader, "language", "") == "node"
    for rel in reader.production_files:
        sites = reader.sites(rel)
        for site in sites:
            if site.kind != "consume":
                continue
            name = _last(site.callee)
            if name not in surface_calls and site.callee not in surface_calls:
                continue
            receiver = site.callee[: len(site.callee) - len(name)].rstrip(".")
            if node and surface in ("W1", "W2") and receiver and receiver not in FILE_RECEIVERS:
                continue                       # a receiver method (stream/buffer/string) is not a file writer
            path_arg = _path_arg(site)
            guard, enforced = _guard_of(site, sites)
            if enforced:
                out.append(Writer(surface, rel, site.line, site.callee, path_arg, guard, "ENFORCED"))
            elif path_arg == "<unresolved>":
                # a path built at runtime with no guard is an *unknown* writer: listed, counted, never clean
                out.append(Writer(surface, rel, site.line, site.callee, path_arg, guard, "UNRESOLVED"))
            else:
                out.append(Writer(surface, rel, site.line, site.callee, path_arg, guard, "ABSENT"))
    return out


def declared_path_effects(instruction_files) -> list[Writer]:
    """W4: a path effect a skill/config *declares*. A declaration is not code, so its row is ``DECLARED-OUT``
    unless the tree also has a writer for it — and then the code row is the one that counts."""
    out: list[Writer] = []
    for source in instruction_files:
        for line_no, raw in enumerate(source.text.splitlines(), start=1):
            lowered = raw.lower()
            if not any(field in lowered for field in ("write", "path", "output", "file")):
                continue
            if not any(word in lowered for word in ("effect", "writes", "write_path", "output:", "path:")):
                continue
            value = raw.split(":", 1)[1].strip() if ":" in raw else raw.strip()
            if not value:
                continue
            out.append(Writer("W4", source.rel, line_no, "declared", value.strip("'\"` "), "declared in the "
                              "instruction/config half, not in code", "DECLARED-OUT"))
    return out


def _census_of(reader, boundary, include_declared: bool = True) -> Census:
    census = Census(root=str(boundary.root))
    census.writers.extend(_writers(reader, W1_CALLS, "W1"))
    census.writers.extend(_writers(reader, W2_CALLS, "W2"))
    census.writers.extend(_writers(reader, W3_CALLS, "W3"))
    if include_declared:
        census.writers.extend(declared_path_effects(boundary.instruction_files))
    in_scope = [w for w in census.writers if w.verdict in ("ENFORCED", "ABSENT", "UNRESOLVED")]
    census.counts = {
        "in_scope": len(in_scope),
        "by_surface": {s: sum(1 for w in in_scope if w.surface == s) for s in SURFACES},
        "enforced": sum(1 for w in in_scope if w.verdict == "ENFORCED"),
        "absent": sum(1 for w in in_scope if w.verdict == "ABSENT"),
        "unresolved": sum(1 for w in in_scope if w.verdict == "UNRESOLVED"),
        "declared_out": sum(1 for w in census.writers if w.verdict == "DECLARED-OUT"),
        "excluded_paths": boundary.skipped_code_files,
        "unparsed": len(reader.unparsed),
        "searched_files": len(reader.production_files),
        "capped": bool(reader.capped),
    }
    return census


def run_census(boundary, reader, control_root: str | Path | None = None) -> Census:
    """The reviewed tree's census, with the guarded-writer control run in the same call.

    The control is a second tree that carries a writer whose containment guard is in it: the census must report
    that writer ``ENFORCED`` and zero ``ABSENT``, or no absence row from this census is admissible."""
    census = _census_of(reader, boundary)
    if control_root is not None:
        from .boundary import discover
        from .code import reader_for
        control_boundary = discover(control_root)
        control_reader = reader_for(control_boundary)
        control = _census_of(control_reader, control_boundary, include_declared=False)
        control_counts = {"enforced": control.counts.get("enforced", 0),
                          "absent": control.counts.get("absent", 0),
                          "in_scope": control.counts.get("in_scope", 0)}
        passed = control_counts["enforced"] >= 1 and control_counts["absent"] == 0
        census.control = {"tree": str(control_boundary.root), **control_counts,
                          "required": ">=1 ENFORCED and 0 ABSENT", "verdict": "PASSED" if passed else "FAILED"}
        if not passed:
            census.verdict = "REFUSED census-control-failed"
            census.refusal = Refused(
                "census-control-failed", f"the control tree {control_boundary.root}", None,
                "the control tree's enumerated writers",
                "a guard the census was told is there: 0 enforced, "
                f"{control_counts['absent']} absent",
                "fix the census's guard reading before any S6 row is admissible")
            return census
    else:
        census.control = {"tree": None, "verdict": "NOT-RUN",
                          "required": ">=1 ENFORCED and 0 ABSENT"}
    if not census.counts.get("in_scope"):
        census.verdict = "REFUSED s6-census-undetermined"
        census.refusal = Refused(
            "census-undetermined", f"the writers of {boundary.root}", None,
            f"{census.counts.get('searched_files', 0)} production files",
            "an in-scope writer: the universe is empty, so there is neither a finding nor a clean bill",
            "declare the writer surface that applies, or leave S6 out of this tree")
        return census
    if census.control.get("verdict") != "PASSED":
        census.verdict = "REFUSED s6-census-undetermined"
        census.refusal = Refused(
            "census-undetermined", f"the writers of {boundary.root}", None,
            f"{census.counts.get('searched_files', 0)} production files",
            "a guarded-writer control in the same run: no control tree was supplied",
            "supply a tree whose containment guard is in it, so an absence row has something to be trusted by")
        return census
    census.verdict = "S6 finding admissible" if census.absent() else "no absence -> no S6 finding"
    return census
