"""Layer 1 of the first look: the structural census.

Counted, not inferred: every number comes from the code index, and every deployment
mismatch names the site, the deployment value it depends on, and whether the deployment
model it used is confirmed. Census results are **structural weaknesses, not bugs**.

Two multi-writer counts, because they answer different questions:

- ``multi_writer_states`` / ``multi_writer``: a state item (a SQL column or a module-level state write in
  the code index) written by MORE THAN ONE MODULE. On a one-module library it is 0.
- ``multi_writer_attributes``: an attribute or global the concurrency facts see written by more than
  one FUNCTION (construction in ``__init__`` excluded). This is the count the slice proposer
  (``survey/slices.py``) uses for "written by N functions": both come from :func:`attribute_writers`.

The census is scoped by the clone boundary: numbers are labelled ``local`` unless a
shared census supplies them, and the report says how many imported modules are absent.

**Deployment scope** (otherwise a census counts, say, the transports the answers file marks
unused). When the person's ``scope:`` answers place code in unused scope (``deploy/effects.py``: a module or class
named unused, and code ruled out by it, ``scope.dead``), ``scope`` is ``deployment`` (``deployment + shared`` with a
shared census) and every count built from the index's sites (retries, locks, timeouts, workers, consumers,
check-then-act, in-process state, state machines, multi-writer states, deployment mismatches, the risk rankings)
leaves out sites in that code; the concurrency counts leave out contexts whose every entry is such code and
candidates whose every conflicting pair needs it; ``multi_writer_attributes`` leaves out writer functions there.
``deployment`` says what was left out (per count, with up to five sites each) and which answers did it; the clone's
size (files, packages, modules) is the clone's, unchanged. Option answers do not narrow the census. Without such an
answer nothing changes, and the report has no ``deployment`` key.

**Granularity.** A "module" is a package directory or a top-level script, so a one-package library is one
module however many files it holds. The denominator therefore also counts bundles, packages and files, and
how many files did not parse (``Boundary.size``, ``clone_size``; also in ``counts()``). The risk ranking is
per module (``risk``, unchanged; a module of more than one file lists its files' scores under ``files``) and
per file (``risk_files``, :func:`risk_by_file`), each file row carrying its module's score.

**Python target** (``python_target``, in the boundary and so in both reports): the switch-point analysis
(``index/concurrency.py``) assumes CPython 3.12-3.14, so the boundary says when the code targets Python 2.
Cheap, static evidence only (:func:`python_target`): an ``except X, e:`` (in a file Python 3 cannot parse, or,
since Python 3.14 parses it as a tuple, one whose last name the handler uses as a variable) or a
``print`` statement (by tokens); in parsed files, a module-level use of an alias Python 3 removed
(``collections.MutableSet`` and the other ABCs, ``string.letters``, ``itertools.izip``, ``sys.maxint`` ...) or
an import of a Python-2-only module (``urllib2``, ``cPickle``, ``Queue`` ...), outside a ``try`` that catches
the failure; a Python-2-only builtin (``unicode``, ``xrange``, ``reduce`` ...) never bound in the file and not
under a version test or a ``NameError`` guard. These say ``2.x``. A comparison of ``sys.version_info`` with a
tuple or major version that tells 2 from 3 alone says ``2.x and 3.x``: code that also supports Python 2.

The evidence is the package's own (:func:`python2_scope`): a vendored copy (a file under a
``vendor/``, ``_vendor/`` or ``extern/`` directory, such as ``pkg/vendor/six.py``) and a script outside the package
(``setup.py``, ``benchmarks/*.py``, a top-level ``demo.py``; only when the clone has a package and no ``src/``
layout) are not evidence about the library. When they hold all of it, the target says ``3.x`` and names them. When
the package itself has Python 2 names or imports (no Python 2 syntax) and also a version check that tells 2 from 3,
it says ``2.x and 3.x``: code written for both, whose Python 2 branch is not behind a guard this reads.

**Dual-target signals** (code can read ``3.x`` though it branches on ``six.PY2``, keeps a ``*_PY2`` class and
declares ``python_requires >=2.7``). Two package-level signals say ``2.x and 3.x``:

- a **Python 2 branch** in the package (:func:`_py2_branches`): the arm of an ``if``, a conditional expression or
  an ``and``/``or`` chain that runs on Python 2 and on no Python 3, under a version test (``six.PY2``, ``six.PY3``,
  a ``PY2``/``PY3``/``PY3K``/``IS_PY2``/``PYTHON2`` name, or a ``sys.version_info`` comparison; read by evaluating
  the test at Python 2.5-2.7 and 3.0-3.14), and doing something there: an arm that is only ``pass``, a ``raise``,
  a ``sys.exit()`` or a constant does not count;
- **package metadata** (:func:`package_metadata`) at the clone root, parsed and never imported or run: a
  ``python_requires`` (``setup.cfg``; a literal ``setup()`` keyword in ``setup.py``) or ``requires-python`` /
  Poetry ``python`` (``pyproject.toml``) that admits a 2.x version, or a ``Programming Language :: Python :: 2``
  trove classifier (``:: 2``, ``:: 2.7``, ``:: 2 :: Only``).

**The rule** for a version check: a check alone does not make code dual-target. ``if sys.version_info >= (3,):
import asyncio`` with no ``else`` guards Python 3-only code and says nothing about Python 2 support, so version
checks (``sys.version_info`` comparisons) say ``2.x and 3.x`` only beside a Python 2 branch or Python 2 metadata;
without either the target says ``3.x`` and names the checks. Python 2 names or imports in the package say ``2.x and
3.x`` beside any of a check that tells 2 from 3, a Python 2 branch or Python 2 metadata. Plain ``2.x`` still needs
Python 2 code in the package, and Python 2 syntax says ``2.x`` whatever the metadata declares. Vendored code and
scripts outside the package give neither branches nor checks; metadata files are read whatever the scope.

**Metadata that excludes Python 2** (a package can declare ``requires-python >=3.7`` but keep a dead Python 2
``else:`` in ``pkg/lib/compat.py``; :func:`metadata_excluding_python2`): a readable
``python_requires`` / ``requires-python`` / Poetry ``python`` that admits no 2.x, or a ``Python :: 3 :: Only``
classifier, with no requirement that admits 2.x. Then Python 2 branches, version checks and Python 2 classifiers
do not make the code dual-target: it says ``3.x`` and names the metadata, the dead branches, the checks and any
classifier it overrides. Python 2 *code* is not overridden: Python 2 syntax still says ``2.x``, and Python 2 names
or imports outside a guard still say what they said, since that code does run, and fails, on Python 3.

**Code that cannot run on CPython 3.7+**: a package file the index read only through the
``async-await-names`` rewrite uses ``async`` / ``await`` as a name, a keyword since 3.7. The target then says so
and where (:func:`_async_names`: a module of that name the package imports, the lines that define the name, or,
with no definition, the lines that use it), and the switch-point note says the 3.12-3.14 verdicts are about a
runtime the code cannot run on. Not added to a ``2.x`` that rests on Python 2 syntax, which runs on no Python 3.

**Names removed from newer Pythons** (older code can run
``getattr(sys, 'setswitchinterval', getattr(sys, 'setcheckinterval'))`` in ``TMonitor.__init__``; the inner
``getattr`` has no default and is evaluated first, as an argument, so it raises ``AttributeError`` on 3.9+ and no
monitor can start on the 3.12-3.14 runtimes the GIL verdicts assume). :func:`removed_name_uses` reads the package's
own files (the package scope above) for a use of a name in ``REMOVED_NAMES`` (a short list; each entry cites the "Removed"
note of the "What's New in Python" page that removed it): ``mod.name`` through ``import mod``,
``getattr(mod, 'name')`` with no default (as an argument, a default included, it is evaluated eagerly), or
``from mod import name``. A use is *guarded*, and not evidence, when it sits

- in the body of a ``try`` with a handler catching ``AttributeError`` (``ImportError`` for an import), a
  superclass of it, or everything; or in any ``except`` handler (a fallback, run only when something failed);
- under an ``if``, a conditional expression or a later operand of ``and`` / ``or`` whose test mentions
  ``hasattr``, ``getattr`` or ``sys.version_info``;
- in a ``getattr`` that has a default (``getattr(sys, 'setcheckinterval', None)``).

Each unguarded use adds a clause ``(cannot run on CPython ≥ 3.9: sys.setcheckinterval at pkg/_monitor.py:68)`` (the
lowest removal version among the uses), and the switch-point note then says the verdicts are about a runtime the
code cannot run on. Not added to a ``2.x`` that rests on Python 2 syntax, which runs on no Python 3. Test
directories are outside the index, so a test suite's own incompatibility is not counted.

**The interpreter version is an assumption**: switch points are read from the bytecode of the interpreter
running the analysis, and they move between versions (on 3.14 iterating a ``WeakSet`` snapshots it in one C call;
on 3.9 it is a Python loop with back-edges). ``Boundary.switch_note`` (also ``switch_note`` in the census JSON)
names that interpreter and says GIL verdicts are for its version and may differ on others; the same sentence ends
the concurrency facts' ``switch_analysis``, which every verdict's assumptions quote.

**Strings and comments are not evidence** (a docstring's ``print id, name`` example is not Python 2 code): the token
reading skips them, and the line-regex fallback skips a line that starts inside a string or a comment
(``index/py2.py``'s ``literal_lines``).
"""

from __future__ import annotations

import ast
import io
import json
import math
import re
import subprocess
import tokenize
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..deploy.model import DeploymentModel
from ..index.concurrency import concurrency_facts, version_note
from ..index.python import CodeIndex, Site
from ..skeleton.tla import verified_writers
from ..layout import state_path


@dataclass(frozen=True)
class Mismatch:
    kind: str
    module: str
    site: str              # function and file:line
    detail: str
    depends_on: str        # the deployment value it rests on, or the open question
    status: str            # "mismatch" | "open" (depends on an unanswered or unsure dimension)


@dataclass
class Boundary:
    missing_imports: list[str]
    unparsed_files: list[str]
    shallow: bool | None
    sparse: bool | None
    partial_filter: str | None
    history: str                    # what the risk ranking can use
    denominator: str
    # "3.x (...)", "2.x (...evidence...)" or "2.x and 3.x (...)": the switch-point analysis assumes CPython 3.12-3.14
    python_target: str = ""
    python2_evidence: list[str] = field(default_factory=list)
    # the size of the clone at three granularities (``clone_size``): a "module" is a package directory or a
    # top-level script, so a one-package library is one module however many files it has
    size: dict = field(default_factory=dict)
    # GIL verdicts are for the version of the interpreter that read the bytecode
    switch_note: str = ""
    # Go modules whose load failed outright ({"module", "error"} rows from
    # the extractor's module_errors); empty for Java/Python, which have no modules.
    module_errors: list = field(default_factory=list)


@dataclass
class Census:
    scope: str
    boundary: Boundary
    modules: list[str]
    cycles: list[tuple[str, ...]]
    multi_writer: dict[str, list[str]]                  # state -> writing MODULES (only states with >1)
    state_machines: dict[str, dict]                     # field -> {"values": [...], "writers": [...]}
    sites: dict[str, list[dict]]                        # retries, locks, timeouts, workers, consumers, ...
    mismatches: dict[str, list[Mismatch]] = field(default_factory=dict)   # profile -> mismatches
    profiles: dict[str, str] = field(default_factory=dict)                # profile -> label
    risk: list[dict] = field(default_factory=list)
    shared: dict = field(default_factory=dict)       # the shared census merged in, every number labelled
    concurrency: dict = field(default_factory=dict)  # static concurrency facts, counted (index/concurrency.py)
    multi_writer_attributes: dict[str, list[str]] = field(default_factory=dict)   # state -> writing FUNCTIONS (>1)
    # the risk ranking per file (``risk_by_file``): separates the files of one large package, each row also
    # carrying its module's (bundle's) score
    risk_files: list[dict] = field(default_factory=list)
    # what the deployment's scope answers left out of the counts (module docstring); {} without such answers
    deployment: dict = field(default_factory=dict)

    def counts(self) -> dict:
        """Flat counts, the shape a hand count is written in."""
        s = self.sites
        return {
            "modules": len(self.modules),
            "import_cycles": len(self.cycles),
            "multi_writer_states": len(self.multi_writer),
            "multi_writer_attributes": len(self.multi_writer_attributes),
            "state_machines": len(self.state_machines),
            "retries": len(s["retry"]),
            "retries_unkeyed": sum(1 for r in s["retry"] if r["note"] == "unkeyed"),
            "lock_sites": len(s["lock"]),
            "lock_sites_in_process": sum(1 for r in s["lock"] if r["note"] == "in-process"),
            "lock_sites_database": sum(1 for r in s["lock"] if r["note"] == "database"),
            "timeouts": len(s["timeout"]),
            "workers": len(s["worker"]),
            "consumers": len(s["consumer"]),
            "check_then_act": len(s["check-then-act"]),
            "in_process_state": len(s["in-process-state"]),
            "missing_imports": len(self.boundary.missing_imports),
            "files": self.boundary.size.get("files", 0),
            "packages": self.boundary.size.get("packages", 0),
            "bundles": self.boundary.size.get("bundles", 0),
            "unparsed_files": self.boundary.size.get("unparsed_files", 0),
            "py2_rewritten_files": self.boundary.size.get("py2_rewritten_files", 0),
            "mismatches": {p: sum(1 for m in ms if m.status == "mismatch") for p, ms in sorted(self.mismatches.items())},
            "open_mismatches": {p: sum(1 for m in ms if m.status == "open") for p, ms in sorted(self.mismatches.items())},
            "concurrency": self.concurrency,
        }

    def to_json(self) -> str:
        d = asdict(self)
        if not d.get("deployment"):
            d.pop("deployment", None)             # no scope answer: the report keeps its bytes
        d["python_target"] = self.boundary.python_target
        d["switch_note"] = self.boundary.switch_note
        d["counts"] = self.counts()
        d["count_definitions"] = COUNT_DEFINITIONS
        return json.dumps(d, indent=1, sort_keys=True, default=list)


COUNT_DEFINITIONS = {
    "multi_writer_states": "state items (SQL columns, module-level state) written by more than one MODULE",
    "multi_writer_attributes": "attributes and globals written by more than one FUNCTION, construction excluded "
                               "(the slice proposer's 'written by N functions')",
    "modules": "package directories and top-level scripts (a one-package library is one module)",
    "files": "Python files in the index, parsed or not",
    "packages": "directories with an __init__.py, subpackages included",
    "bundles": "the units a module spec covers: modules merged where their files import each other in a loop",
    "unparsed_files": "files the index could not parse, even through its Python 2 rewrite (absent from every count)",
    "py2_rewritten_files": "files the index parsed only through its Python 2 rewrite",
}


def clone_size(index: CodeIndex) -> dict:
    """The clone's size: modules, bundles, packages, files, and how many files did not parse or parsed only
    through the Python 2 rewrite."""
    files = sorted({f for m in index.modules.values() for f in m.files})
    packages = {f.rsplit("/", 1)[0] if "/" in f else "" for f in files if f.endswith("__init__.py")}
    p2 = getattr(index, "py2_files", None) or {}
    return {"modules": len(index.modules), "bundles": len(index.bundles), "packages": len(packages),
            "scripts": sum(1 for m in index.modules.values() if m.path.endswith(".py")), "files": len(files),
            "unparsed_files": len({s.file for s in index.of("unparsed-file")}), "py2_rewritten_files": len(p2)}


def _size_text(z: dict) -> str:
    def n(k, word):
        return f"{z[k]} {word}{'' if z[k] == 1 else 's'}"
    extra = []
    if z["unparsed_files"]:
        extra.append(f"{z['unparsed_files']} of them unparsed")
    if z["py2_rewritten_files"]:
        extra.append(f"{z['py2_rewritten_files']} parsed only through the Python 2 rewrite")
    return (f"{n('modules', 'module')} ({n('bundles', 'bundle')}, {n('packages', 'package')}, "
            f"{n('files', 'file')}{'; ' + ', '.join(extra) if extra else ''})")


def attribute_writers(facts) -> dict[str, list[str]]:
    """State item -> the functions that write it, construction in ``__init__`` excluded, from the
    concurrency facts. The census and the slice proposer both count writers with this."""
    out: dict[str, set[str]] = {}
    for q, d in (facts.functions or {}).items():
        for a in d["accesses"]:
            if a["rw"] == "write" and a["via"] != "construction":
                out.setdefault(a["state"], set()).add(q)
    return {k: sorted(v) for k, v in sorted(out.items())}


def _where(s: Site) -> str:
    return f"{s.function} ({s.file}:{s.line})"


def _git(root: Path, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def clone_boundary(index: CodeIndex, shared: dict | None = None) -> Boundary:
    root = index.root
    inside = _git(root, "rev-parse", "--is-inside-work-tree") == "true"
    shallow = (_git(root, "rev-parse", "--is-shallow-repository") == "true") if inside else None
    sparse = (_git(root, "config", "--get", "core.sparseCheckout") == "true") if inside else None
    pfilter = _git(root, "config", "--get", "remote.origin.partialclonefilter") if inside else None
    if not inside:
        history = "no git repository: change frequency and defect history unavailable to the risk ranking"
    elif shallow:
        history = "shallow clone: history is truncated, so change frequency and defect history are incomplete"
    elif pfilter:
        history = f"partial clone ({pfilter}): full history available"
    else:
        history = "full history available"
    missing = sorted({s.target for s in index.of("missing-import")})
    size = clone_size(index)
    if shared:
        denom = (f"shared census of {shared.get('date', '?')}: the full system has {shared.get('modules', '?')} modules; "
                 f"this clone holds {_size_text(size)}")
    else:
        denom = f"this clone holds {_size_text(size)}; the full system size is unknown"
    unparsed = sorted(f"{s.file}:{s.line} ({s.note})" for s in index.of("unparsed-file"))
    target, evidence = python_target(index)
    return Boundary(missing, unparsed, shallow, sparse, pfilter, history, denom, target, evidence, size,
                    version_note())


# ----------------------------------------------------------------------------- python target (module docstring)

SWITCH_RULES = "switch-point analysis assumes CPython 3.12-3.14"
_REMOVED_ABCS = {"Awaitable", "Coroutine", "AsyncIterable", "AsyncIterator", "AsyncGenerator", "Hashable",
                 "Iterable", "Iterator", "Generator", "Reversible", "Sized", "Container", "Callable", "Collection",
                 "Set", "MutableSet", "Mapping", "MutableMapping", "MappingView", "KeysView", "ItemsView",
                 "ValuesView", "Sequence", "MutableSequence", "ByteString"}
# module -> attributes Python 3 removed (collections: the ABC aliases, removed in 3.10)
_REMOVED_ATTRS = {
    "collections": _REMOVED_ABCS,
    "string": {"letters", "lowercase", "uppercase", "maketrans", "atoi", "atol", "atof", "joinfields",
               "splitfields"},
    "itertools": {"izip", "imap", "ifilter", "ifilterfalse", "izip_longest"},
    "sys": {"maxint", "exc_clear", "setdefaultencoding", "exc_type"},
    "os": {"getcwdu"},
    "types": {"StringType", "UnicodeType", "IntType", "LongType", "ListType", "DictType", "TupleType",
              "ClassType", "InstanceType", "StringTypes"},
}
# Names removed from CPython 3.9 and later that old code still uses: (module, name) -> (version, source).
# Kept short, and each entry cites the "Removed" section of the "What's New in Python X.Y" page (docs.python.org).
REMOVED_NAMES: dict[tuple[str, str], tuple[tuple[int, int], str]] = {
    ("sys", "setcheckinterval"): ((3, 9), "What's New in Python 3.9, Removed: sys.getcheckinterval() and "
                                          "sys.setcheckinterval() (bpo-37392)"),
    ("sys", "getcheckinterval"): ((3, 9), "What's New in Python 3.9, Removed: sys.getcheckinterval() and "
                                          "sys.setcheckinterval() (bpo-37392)"),
    ("sys", "callstats"): ((3, 9), "What's New in Python 3.9, Removed: the undocumented sys.callstats() (bpo-37414)"),
    ("base64", "encodestring"): ((3, 9), "What's New in Python 3.9, Removed: base64.encodestring() and "
                                         "base64.decodestring() (bpo-39351)"),
    ("base64", "decodestring"): ((3, 9), "What's New in Python 3.9, Removed: base64.encodestring() and "
                                         "base64.decodestring() (bpo-39351)"),
    ("inspect", "getargspec"): ((3, 11), "What's New in Python 3.11, Removed: inspect.getargspec() (bpo-45320)"),
    ("inspect", "formatargspec"): ((3, 11), "What's New in Python 3.11, Removed: inspect.formatargspec() "
                                            "(bpo-45320)"),
    ("asyncio", "coroutine"): ((3, 11), "What's New in Python 3.11, Removed: the @asyncio.coroutine decorator "
                                        "(bpo-43216)"),
    ("ssl", "wrap_socket"): ((3, 12), "What's New in Python 3.12, Removed: ssl.wrap_socket() (gh-94199)"),
    ("ssl", "match_hostname"): ((3, 12), "What's New in Python 3.12, Removed: ssl.match_hostname() (gh-94199)"),
}
_ATTR_GUARDS = {"AttributeError", "Exception", "BaseException"}
_IMPORT_ONLY_GUARDS = {"ImportError", "ModuleNotFoundError", "Exception", "BaseException"}
_PY2_MODULES = {"urllib2", "urlparse", "cPickle", "cStringIO", "StringIO", "ConfigParser", "Queue", "thread",
                "httplib", "__builtin__", "commands", "Tkinter", "SocketServer", "HTMLParser", "cookielib",
                "xmlrpclib", "BaseHTTPServer", "SimpleHTTPServer", "dummy_thread", "anydbm", "copy_reg", "repr"}
_PY2_BUILTINS = {"basestring", "unicode", "xrange", "long", "unichr", "raw_input", "execfile", "reduce", "cmp",
                 "apply", "buffer", "intern", "coerce", "file"}
_IMPORT_GUARDS = {"ImportError", "ModuleNotFoundError", "AttributeError", "Exception", "BaseException"}
_VERSION_WORDS = re.compile(r"\b_?(?:PY_?[23]K?|IS_PY_?[23]K?|PYTHON_?[23]|six\.PY[23])\b", re.I)
# a directory holding a vendored copy of someone else's code: not evidence about the library
_VENDOR_DIRS = {"vendor", "_vendor", "vendored", "_vendored", "extern", "_extern"}
_SYNTAX_EVIDENCE = ("except syntax", "`print` statement", "parsed only through the Python 2 rewrite")
_EXCLUDED_NAMED = 6
_EVIDENCE_SHOWN = 4
_EVIDENCE_KEPT = 50


def python2_scope(index: CodeIndex) -> dict[str, str]:
    """The indexed files whose Python 2 evidence says nothing about the library: ``rel -> why`` (``"vendored"``
    or ``"script outside the package"``). Every other file is the package's own (module docstring)."""
    root = Path(index.root)
    src_layout = (root / "src").is_dir()
    has_package = any(not m.path.endswith(".py") for m in index.modules.values())
    scripts = {f for m in index.modules.values() if m.path.endswith(".py") for f in m.files}
    out: dict[str, str] = {}
    for rel in sorted({f for m in index.modules.values() for f in m.files}):
        if any(part.lower() in _VENDOR_DIRS for part in rel.split("/")[:-1]):
            out[rel] = "vendored"
        elif has_package and not src_layout and rel in scripts:
            out[rel] = "script outside the package"
    return out


def _file_evidence(index: CodeIndex, rel: str, text: str, unparsed: set[str], rewritten
                   ) -> tuple[list, list, list, list]:
    """``(strong, compat, split, branches)`` for one file: Python 2 evidence, version checks, the version checks
    that tell 2 from 3 (a subset of ``compat``), and the Python 2 branches (:func:`_py2_branches`)."""
    if rel in unparsed:
        return _py2_syntax(rel, text), [], [], []
    if rel in rewritten:
        # parsed only through the index's Python 2 rewrite: the original text is the evidence, and the
        # rewrites that only Python 2 syntax needs (not ``async`` as a name, valid up to Python 3.6)
        try:
            tree = index.source_ast(rel)
        except (AttributeError, OSError, SyntaxError, ValueError):
            tree = None
        found = _py2_syntax(rel, text, tree)
        rec = rewritten[rel] if isinstance(rewritten, dict) else {}
        py2_only = sorted(set(rec.get("rewrites", []) if isinstance(rec, dict) else []) - {"async-await-names"})
        if not found and py2_only:
            found = [f"{rel} parsed only through the Python 2 rewrite ({', '.join(py2_only)})"]
        return found, [], [], []
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return [], [], [], []
    s, c, split = _py2_names(rel, tree)
    return _py2_except_tuples(rel, tree, text) + s, c, split, _py2_branches(rel, tree)


def python_target(index: CodeIndex) -> tuple[str, list[str]]:
    """``(python_target, evidence)`` for the indexed code (module docstring, "Python target")."""
    unparsed = {s.file for s in index.of("unparsed-file")}
    rewritten = getattr(index, "py2_files", None) or {}
    files = sorted({f for m in index.modules.values() for f in m.files})
    scope = python2_scope(index)
    strong: list[str] = []
    compat: list[str] = []
    split: list[str] = []
    branches: list[str] = []
    excluded: dict[str, list[str]] = {}          # why -> files holding Python 2 evidence or version checks
    for rel in files:
        why = scope.get(rel)
        if why and len(excluded.get(why, [])) > _EXCLUDED_NAMED:
            continue                             # enough named: the rest are only counted as "more"
        try:
            text = (Path(index.root) / rel).read_text(errors="replace")
        except OSError:
            continue
        s, c, sp, br = _file_evidence(index, rel, text, unparsed, rewritten)
        if why:
            if s or c or br:
                excluded.setdefault(why, []).append(rel)
            continue
        strong += s
        compat += c
        split += sp
        branches += br
    meta = package_metadata(index.root)
    excludes = metadata_excluding_python2(index.root)
    # ``async`` / ``await`` as names in the package's own files: it cannot run on CPython 3.7+
    async_files = [f for f in files if f not in scope and isinstance(rewritten.get(f), dict)
                   and "async-await-names" in (rewritten[f].get("rewrites") or [])]
    meta_part = f"; package metadata: {_shown(meta)}" if meta else ""
    rank = (lambda e: 0 if any(w in e for w in _SYNTAX_EVIDENCE[:2]) else 2 if "builtin" in e else 1)
    syntax = any(w in e for e in strong for w in _SYNTAX_EVIDENCE)
    # Python 2 syntax runs on no Python 3 at all: the 3.7 clause would add nothing to its ``2.x``
    no37 = _async_names(index, async_files) if async_files and not syntax else []
    cannot = _cannot_run(no37, sorted({k for f in async_files for k in rewritten[f].get("renames") or {}})) \
        if no37 else ""
    removed = [] if syntax else removed_name_uses(index, [f for f in files if f not in scope])
    if removed:
        cannot += _cannot_run_removed(removed)
    if cannot:
        tail_3 = f"{cannot}; {SWITCH_RULES}, a runtime this code cannot run on, so its switch points and GIL " \
                 f"verdicts are about an interpreter it does not run on"
        dual_tail = tail_2 = tail_3
    else:
        tail_3 = f"; {SWITCH_RULES}"
        dual_tail = f"; {SWITCH_RULES}: on Python 2 its switch points and GIL verdicts may not hold"
        tail_2 = (f"; {SWITCH_RULES}, not the Python 2 interpreter this code targets, so its switch points and GIL "
                  f"verdicts may not hold for it")
    if strong and (split or branches or meta) and not syntax:
        # Python 2 names or imports beside a check that tells 2 from 3, a Python 2 branch or Python 2
        # metadata: written for both
        code = sorted(strong, key=rank)
        why_dual = f"version checks: {_shown(split)}" if split else f"Python 2 branches: {_shown(branches)}" \
            if branches else ""
        parts = "; ".join(p for p in (why_dual, f"Python 2 code: {_shown(code)}") if p) + meta_part
        ev = (compat if split else branches) + code + meta
        return f"2.x and 3.x ({parts}){dual_tail}", ev[:_EVIDENCE_KEPT]
    if strong:
        ev = sorted(strong, key=rank) + compat
        return f"2.x ({_shown(ev)}){tail_2}", ev[:_EVIDENCE_KEPT]
    if excludes and (branches or meta):
        # metadata rules Python 2 out: its branches, checks and classifiers are dead code (module docstring,
        # "Metadata that excludes Python 2")
        parts = "; ".join(p for p in (
            f"package metadata excludes Python 2: {_shown(excludes)}",
            f"dead Python 2 branches: {_shown(branches)}" if branches else "",
            f"version checks: {_shown(compat)}" if compat else "",
            f"Python 2 metadata overridden: {_shown(meta)}" if meta else "") if p)
        return f"3.x ({parts}){tail_3}", []
    if compat and (branches or meta):
        # version checks beside a Python 2 branch or Python 2 metadata (module docstring, "The rule")
        return f"2.x and 3.x (version checks: {_shown(compat)}{meta_part}){dual_tail}", (compat + meta)[:_EVIDENCE_KEPT]
    if branches or meta:
        parts = "; ".join(p for p in (f"Python 2 branches: {_shown(branches)}" if branches else "",
                                      f"package metadata: {_shown(meta)}" if meta else "") if p)
        return f"2.x and 3.x ({parts}){dual_tail}", (branches + meta)[:_EVIDENCE_KEPT]
    if compat:
        # only checks that guard Python 3 code: no sign the package runs on Python 2
        return (f"3.x (no Python 2 evidence in the package; version checks with no Python 2 branch: "
                f"{_shown(compat)}){tail_3}"), []
    if excluded:
        named = []
        for why in ("vendored", "script outside the package"):
            fs = excluded.get(why, [])
            if fs:
                more = len(fs) - _EXCLUDED_NAMED
                named.append(f"{'vendored code' if why == 'vendored' else 'scripts outside the package'} "
                             f"{', '.join(fs[:_EXCLUDED_NAMED])}{' and more' if more > 0 else ''}")
        return (f"3.x (no Python 2 evidence in the package; Python 2 evidence excluded from {'; '.join(named)})"
                f"{tail_3}"), []
    return f"3.x (no Python 2 evidence found){tail_3}", []


def _async_names(index: CodeIndex, files: list[str]) -> list[str]:
    """Where the package uses ``async`` / ``await`` as a name: code that cannot run on
    CPython 3.7 or later, where both are keywords. ``files``: the package's own files the index read only through
    the ``async-await-names`` rewrite. Named: a module whose name is ``async`` / ``await`` that the package imports
    by statement (``rpyc/core/async.py``), and the lines that define such a name (a ``def``, a class, an
    assignment, an attribute set, a parameter, an import alias); when nothing in the package defines one, the lines
    that use it."""
    from ..index.py2 import name_lines
    by_dotted = {d: rel for rel, d in index.dotted.items()}
    modules, defs, uses = [], [], []
    for rel in files:
        rec = index.py2_files.get(rel) or {}
        renames = rec.get("renames") or {}
        if not renames:
            continue
        back = {new: old for old, new in renames.items()}
        try:
            text = (Path(index.root) / rel).read_text(errors="replace")
            tree = index.source_ast(rel)
        except (OSError, SyntaxError, ValueError):
            continue
        lines = {ln for v in name_lines(text, set(renames)).values() for ln in v}
        here = index.dotted.get(rel, "")
        pkg = here.split(".") if rel.endswith("__init__.py") else here.split(".")[:-1]
        file_defs, file_uses = [], []
        for n in ast.walk(tree):
            line = getattr(n, "lineno", 0)
            if line not in lines:
                continue
            if isinstance(n, (ast.Import, ast.ImportFrom)):
                paths = []
                if isinstance(n, ast.Import):
                    paths = [a.name for a in n.names]
                else:
                    base = n.module or ""
                    if n.level:
                        up = pkg[:len(pkg) - (n.level - 1)] if n.level > 1 else pkg
                        base = ".".join(up + ([base] if base else []))
                    paths = [base] + [f"{base}.{a.name}" for a in n.names]
                for path in paths:
                    parts = path.split(".")
                    for i, part in enumerate(parts):
                        if part in back:
                            orig = ".".join(back.get(x, x) for x in parts[:i + 1])
                            target = by_dotted.get(orig) or (by_dotted.get(index.import_target(orig, rel))
                                                             if not getattr(n, "level", 0) else None)
                            if target and target not in modules:
                                modules.append(target)
                if any((a.asname or "") in back for a in n.names):
                    file_defs.append(line)
                continue
            named = (n.name if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                     else n.arg if isinstance(n, (ast.arg, ast.keyword))
                     else n.id if isinstance(n, ast.Name) else n.attr if isinstance(n, ast.Attribute) else None)
            if named not in back:
                continue
            store = isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.arg)) or \
                isinstance(getattr(n, "ctx", None), ast.Store)
            (file_defs if store else file_uses).append(line)
        defs += [f"{rel}:{ln}" for ln in sorted(set(file_defs))]
        uses += [f"{rel}:{ln}" for ln in sorted(set(file_uses))]
    modules.sort()
    return modules + (defs or ([] if modules else uses))


def _cannot_run(found: list[str], words: list[str]) -> str:
    """The clause a target line carries when the code cannot run on CPython 3.7+."""
    w = " and ".join(f"`{x}`" for x in words)
    return f" (cannot run on CPython ≥ 3.7: {w} used as a name at {', '.join(found[:_EVIDENCE_SHOWN])}" \
           f"{f' and {len(found) - _EVIDENCE_SHOWN} more' if len(found) > _EVIDENCE_SHOWN else ''})"


def _cannot_run_removed(found: list[tuple[tuple[int, int], str, str]]) -> str:
    """The clause for uses of names newer Pythons removed: ``(version, "sys.setcheckinterval", "f.py:68")``."""
    low = min(v for v, _, _ in found)
    shown = [f"{name} at {where}" + (f" (removed in {v[0]}.{v[1]})" if v != low else "")
             for v, name, where in found[:_EVIDENCE_SHOWN]]
    more = len(found) - _EVIDENCE_SHOWN
    return f" (cannot run on CPython ≥ {low[0]}.{low[1]}: {', '.join(shown)}{f' and {more} more' if more > 0 else ''})"


def _handler_names(h: ast.ExceptHandler) -> set[str] | None:
    """The exception names a handler catches; None for a bare ``except:`` (everything)."""
    if h.type is None:
        return None
    elts = h.type.elts if isinstance(h.type, ast.Tuple) else [h.type]
    return {e.attr if isinstance(e, ast.Attribute) else getattr(e, "id", "") for e in elts}


def _runtime_test(e) -> bool:
    """A test that asks whether the running Python has a name or which version it is."""
    for n in ast.walk(e):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("hasattr", "getattr"):
            return True
        if isinstance(n, ast.Attribute) and n.attr in ("version_info", "hexversion", "version"):
            return True
        if isinstance(n, ast.Name) and _VERSION_WORDS.fullmatch(n.id):
            return True
    return False


def removed_name_uses(index: CodeIndex, files: list[str]) -> list[tuple[tuple[int, int], str, str]]:
    """Unguarded uses of ``REMOVED_NAMES`` in ``files`` (module docstring, "Names removed from newer Pythons"):
    ``[(removed-in version, "mod.name", "file:line")]`` in file and line order."""
    out: list[tuple[tuple[int, int], str, str]] = []
    mods = {m for m, _ in REMOVED_NAMES}
    for rel in files:
        try:
            text = (Path(index.root) / rel).read_text(errors="replace")
            tree = ast.parse(text)
        except (OSError, SyntaxError, ValueError):
            try:
                tree = index.source_ast(rel)
            except (AttributeError, OSError, SyntaxError, ValueError):
                continue
        if tree is None:
            continue
        # names bound to a module by ``import mod`` / ``import mod as m`` anywhere in the file
        alias = {(a.asname or a.name): a.name for n in ast.walk(tree) if isinstance(n, ast.Import)
                 for a in n.names if a.name in mods}
        found: dict[tuple[int, str], tuple[int, int]] = {}

        def visit(n, guard: frozenset):
            hit = None
            if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Load) and isinstance(n.value, ast.Name) \
                    and (alias.get(n.value.id), n.attr) in REMOVED_NAMES and "attr" not in guard:
                hit = (alias[n.value.id], n.attr)
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "getattr" \
                    and len(n.args) == 2 and not n.keywords and isinstance(n.args[0], ast.Name) \
                    and isinstance(n.args[1], ast.Constant) and "attr" not in guard \
                    and (alias.get(n.args[0].id), n.args[1].value) in REMOVED_NAMES:
                hit = (alias[n.args[0].id], n.args[1].value)
            elif isinstance(n, ast.ImportFrom) and n.module in mods and not n.level and "import" not in guard:
                for a in n.names:
                    if (n.module, a.name) in REMOVED_NAMES:
                        found[(n.lineno, f"{n.module}.{a.name}")] = REMOVED_NAMES[(n.module, a.name)][0]
            if hit:
                found[(n.lineno, f"{hit[0]}.{hit[1]}")] = REMOVED_NAMES[hit][0]
            if isinstance(n, ast.Try) or type(n).__name__ == "TryStar":
                caught: set[str] = set()
                bare = False
                for h in n.handlers:
                    names = _handler_names(h)
                    bare |= names is None
                    caught |= names or set()
                body_guard = set(guard)
                if bare or caught & _ATTR_GUARDS:
                    body_guard.add("attr")
                if bare or caught & _IMPORT_ONLY_GUARDS:
                    body_guard.add("import")
                for x in n.body:
                    visit(x, frozenset(body_guard))
                for h in n.handlers:                  # a fallback: runs only when something failed
                    visit(h, frozenset(guard | {"attr", "import"}))
                for x in n.orelse + n.finalbody:
                    visit(x, guard)
                return
            if isinstance(n, (ast.If, ast.IfExp, ast.While)) and _runtime_test(n.test):
                visit(n.test, guard)
                inner = frozenset(guard | {"attr", "import"})
                for x in ([n.body] if isinstance(n, ast.IfExp) else n.body) + \
                        ([n.orelse] if isinstance(n, ast.IfExp) else n.orelse):
                    visit(x, inner)
                return
            if isinstance(n, ast.BoolOp):
                g = guard
                for v in n.values:
                    visit(v, g)
                    if _runtime_test(v):
                        g = frozenset(g | {"attr", "import"})
                return
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "getattr" \
                    and len(n.args) >= 3:
                # getattr(mod, 'name', default): the looked-up name is guarded, the default is evaluated eagerly
                visit(n.args[0], guard)
                for x in n.args[2:] + [k.value for k in n.keywords]:
                    visit(x, guard)
                return
            for ch in ast.iter_child_nodes(n):
                visit(ch, guard)

        visit(tree, frozenset())
        out += [(v, name, f"{rel}:{line}") for (line, name), v in sorted(found.items())]
    return out


def _py2_except_tuples(rel: str, tree: ast.Module, text: str) -> list[str]:
    """``except X, e:`` in a file that parses: since Python 3.14 (PEP 758) it is read as ``except (X, e):``, so the
    file no longer fails to parse. The detection is ``index/py2.py``'s ``except_bindings``, which the index's rewrite
    also uses."""
    from ..index.py2 import except_bindings
    return [f"{rel}:{h.lineno} except syntax `except {ast.unparse(h.type.elts[0])}, {h.type.elts[-1].id}:` (Python 2 "
            f"binding; Python 3.14 reads it as a tuple of exception types)" for h in except_bindings(tree, text)]


def _shown(ev: list[str]) -> str:
    more = len(ev) - _EVIDENCE_SHOWN
    return "; ".join(ev[:_EVIDENCE_SHOWN]) + (f"; and {more} more" if more > 0 else "")


def _py2_syntax(rel: str, text: str, tree: ast.Module | None = None) -> list[str]:
    """``except X, e:`` and ``print`` statements in a file Python 3 cannot parse, read by tokens (lines, when
    the file does not tokenize). Strings and comments are not code: never evidence."""
    out: list[str] = []
    try:
        toks = [t for t in tokenize.generate_tokens(io.StringIO(text).readline)
                if t.type not in (tokenize.COMMENT, tokenize.NL)]
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return _py2_syntax_lines(rel, text, tree)
    start = True
    for i, t in enumerate(toks):
        if t.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT):
            start = True
            continue
        first, start = start, False
        if not first or t.type != tokenize.NAME:
            continue
        nxt = toks[i + 1] if i + 1 < len(toks) else None
        if t.string == "print" and nxt is not None and not (nxt.type == tokenize.OP and nxt.string in
                                                            ("(", "=", ".", ",", ")", "[")):
            out.append(f"{rel}:{t.start[0]} `print` statement")
        elif t.string == "except":
            depth = 0
            for u in toks[i + 1:]:
                if u.type == tokenize.OP and u.string in "([{":
                    depth += 1
                elif u.type == tokenize.OP and u.string in ")]}":
                    depth -= 1
                elif u.type == tokenize.OP and u.string == ":" and depth == 0:
                    break
                elif u.type == tokenize.OP and u.string == "," and depth == 0:
                    out.append(f"{rel}:{t.start[0]} `{t.line.strip()[:60]}` (Python 2 except syntax)")
                    break
                elif u.type == tokenize.NEWLINE:
                    break
    return out


_EXCEPT_COMMA = re.compile(r"^\s*except\s+(\([^)]*\)|[\w.]+)\s*,\s*[A-Za-z_]\w*\s*:")
_PRINT_STMT = re.compile(r"^\s*print(\s+[^\s=(.,)\[]|\s*>>)")


def _py2_syntax_lines(rel: str, text: str, tree: ast.Module | None = None) -> list[str]:
    """The line-regex reading, skipping a line that starts inside a string or a comment (a docstring's ``print x``
    example). Those lines come from the lexer of ``index/py2.py``,
    else from the string constants of ``tree`` (the index's parse of the rewritten text)."""
    from ..index.py2 import literal_lines
    skip = literal_lines(text)
    if skip is None:
        skip = set()
        for n in ast.walk(tree) if tree is not None else ():
            if isinstance(n, ast.Constant) and isinstance(n.value, (str, bytes)):
                skip.update(range(n.lineno + (0 if _starts_line(text, n) else 1), (n.end_lineno or n.lineno) + 1))
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        if n in skip:
            continue
        if _EXCEPT_COMMA.match(line):
            out.append(f"{rel}:{n} `{line.strip()[:60]}` (Python 2 except syntax)")
        elif _PRINT_STMT.match(line):
            out.append(f"{rel}:{n} `print` statement")
    return out


def _starts_line(text: str, node) -> bool:
    """Whether ``node`` is the first thing on its line."""
    lines = text.splitlines()
    return 0 < node.lineno <= len(lines) and not lines[node.lineno - 1].encode("utf-8")[:node.col_offset].strip()


def _guarded(node, parents) -> bool:
    """Inside a ``try`` that catches an import or attribute failure, or under a version test."""
    cur = parents.get(id(node))
    while cur is not None:
        if isinstance(cur, ast.Try):
            for h in cur.handlers:
                names = {x.id if isinstance(x, ast.Name) else x.attr for x in ast.walk(h.type)
                         if isinstance(x, (ast.Name, ast.Attribute))} if h.type else {"*"}
                if names & (_IMPORT_GUARDS | {"NameError", "*"}):
                    return True
        if isinstance(cur, (ast.If, ast.IfExp)) and (
                _VERSION_WORDS.search(ast.unparse(cur.test))
                or any(isinstance(c, ast.Compare) and _version_compare(c, split_only=True) for c in ast.walk(cur.test))):
            return True                      # a branch for one major version: ``if PY2:``, ``if sys.version_info < (3,):``
        cur = parents.get(id(cur))
    return False


def _py2_names(rel: str, tree: ast.Module) -> tuple[list[str], list[str], list[str]]:
    parents: dict[int, ast.AST] = {}
    in_def: set[int] = set()
    for n in ast.walk(tree):
        for c in ast.iter_child_nodes(n):
            parents[id(c)] = n
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)) or id(n) in in_def:
                in_def.add(id(c))
    imported: dict[str, str] = {}          # local name -> module, for ``import collections [as c]``
    bound: set[str] = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                imported[(a.asname or a.name).split(".")[0]] = a.name.split(".")[0] if not a.asname else a.name
                bound.add((a.asname or a.name).split(".")[0])
        elif isinstance(n, ast.ImportFrom):
            bound |= {a.asname or a.name for a in n.names}
        elif isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            bound.add(n.id)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(n.name)
        elif isinstance(n, ast.arg):
            bound.add(n.arg)
        elif isinstance(n, ast.ExceptHandler) and n.name:
            bound.add(n.name)
    strong, compat, split = [], [], []
    for n in ast.walk(tree):
        line = getattr(n, "lineno", 0)
        if isinstance(n, ast.Import) and not _guarded(n, parents):
            for a in n.names:
                if a.name.split(".")[0] in _PY2_MODULES:
                    strong.append(f"{rel}:{line} `import {a.name}` (a Python 2 module)")
        elif isinstance(n, ast.ImportFrom) and n.module and n.level == 0 and not _guarded(n, parents):
            top = n.module.split(".")[0]
            if top in _PY2_MODULES:
                strong.append(f"{rel}:{line} `from {n.module} import ...` (a Python 2 module)")
            gone = sorted({a.name for a in n.names} & _REMOVED_ATTRS.get(n.module, set()))
            if gone and id(n) not in in_def:
                strong.append(f"{rel}:{line} `from {n.module} import {', '.join(gone)}` (removed in Python 3)")
        elif isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and id(n) not in in_def:
            mod = imported.get(n.value.id)
            if mod in _REMOVED_ATTRS and n.attr in _REMOVED_ATTRS[mod] and not _guarded(n, parents):
                strong.append(f"{rel}:{line} `{mod}.{n.attr}` at module level (removed in Python 3)")
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in _PY2_BUILTINS \
                and n.id not in bound and not _guarded(n, parents):
            strong.append(f"{rel}:{line} the Python 2 builtin `{n.id}`")
        elif isinstance(n, ast.Compare) and _version_compare(n):
            compat.append(f"{rel}:{line} `{ast.unparse(n)[:60]}`")
            if _version_compare(n, split_only=True):
                split.append(compat[-1])
    return strong, compat, split


def _version_compare(n: ast.Compare, split_only: bool = False) -> bool:
    """``sys.version_info`` (or its ``[0]`` / ``.major``) compared with a tuple or major number that tells
    Python 2 from 3 (``< (3,)``, ``>= (3, 0)``, ``[0] == 2``) or names a Python 2 version (``>= (2, 6)``; not
    with ``split_only``, which asks only whether the test separates the major versions). ``>= (3, 8)`` does
    neither."""
    sides = [n.left] + list(n.comparators)

    def vinfo(x) -> str:
        if isinstance(x, ast.Attribute) and x.attr == "version_info":
            return "tuple"
        if isinstance(x, ast.Subscript) and vinfo(x.value) == "tuple" and isinstance(x.slice, ast.Constant) \
                and x.slice.value == 0:
            return "major"
        if isinstance(x, ast.Attribute) and x.attr == "major" and vinfo(x.value) == "tuple":
            return "major"
        return ""

    kinds = {vinfo(x) for x in sides} - {""}
    if not kinds:
        return False
    for x in sides:
        if isinstance(x, ast.Tuple) and "tuple" in kinds and x.elts and all(isinstance(e, ast.Constant) for e in x.elts):
            vals = [e.value for e in x.elts]
            if (vals[0] == 2 and not split_only) or (vals[0] == 3 and all(v == 0 for v in vals[1:])):
                return True
        if isinstance(x, ast.Constant) and "major" in kinds and x.value in (2, 3):
            return True
    return False


# ----------------------------------------------------------------------------- dual-target signals

_PY2_VERSIONS = ((2, 5, 0), (2, 6, 0), (2, 7, 18))
_PY3_VERSIONS = ((3, 0, 0), (3, 6, 0), (3, 12, 0), (3, 14, 0))
_VERSION_NAME = re.compile(r"^_?(?:IS_?)?PY(?:THON)?_?([23])K?$", re.I)
_EXIT_CALLS = {"sys.exit", "exit", "quit", "os._exit"}
_CMP = {ast.Lt: lambda a, b: a < b, ast.LtE: lambda a, b: a <= b, ast.Gt: lambda a, b: a > b,
        ast.GtE: lambda a, b: a >= b, ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b}


def _version_value(x, ver: tuple):
    """The value ``x`` (``sys.version_info``, its ``[0]``/``.major``/``[:n]``, or a constant) has under Python
    ``ver``, or ``None`` when it is not one of those."""
    if isinstance(x, ast.Attribute) and x.attr == "version_info":
        return ver
    if isinstance(x, ast.Attribute) and x.attr == "major" and _version_value(x.value, ver) == ver:
        return ver[0]
    if isinstance(x, ast.Subscript) and isinstance(x.value, ast.Attribute) and x.value.attr == "version_info":
        s = x.slice
        if isinstance(s, ast.Constant) and isinstance(s.value, int) and 0 <= s.value < 3:
            return ver[s.value]
        if isinstance(s, ast.Slice) and s.lower is None and s.step is None and isinstance(s.upper, ast.Constant) \
                and isinstance(s.upper.value, int):
            return ver[:s.upper.value]
    return None


def _version_const(x):
    if isinstance(x, ast.Constant) and isinstance(x.value, int) and not isinstance(x.value, bool):
        return x.value
    if isinstance(x, ast.Tuple) and x.elts and all(isinstance(e, ast.Constant) and isinstance(e.value, int)
                                                    and not isinstance(e.value, bool) for e in x.elts):
        return tuple(e.value for e in x.elts)
    return None


def _version_test(t, ver: tuple):
    """``True``/``False`` when the test ``t`` has that value under Python ``ver`` whatever else holds, else
    ``None`` (it does not depend on the version alone)."""
    if isinstance(t, (ast.Name, ast.Attribute)):
        m = _VERSION_NAME.match(t.id if isinstance(t, ast.Name) else t.attr)
        return (ver[0] == int(m.group(1))) if m else None
    if isinstance(t, ast.UnaryOp) and isinstance(t.op, ast.Not):
        v = _version_test(t.operand, ver)
        return None if v is None else not v
    if isinstance(t, ast.BoolOp):
        return _chain(t.op, t.values, ver)
    if isinstance(t, ast.Compare) and len(t.ops) == 1 and type(t.ops[0]) in _CMP:
        left, right = t.left, t.comparators[0]
        a, b = _version_value(left, ver), _version_const(right)
        if a is None or b is None:               # the constant on the left: ``(3,) <= sys.version_info``
            a, b = _version_const(left), _version_value(right, ver)
        if a is None or b is None or isinstance(a, tuple) != isinstance(b, tuple):
            return None
        return _CMP[type(t.ops[0])](a, b)
    return None


def _chain(op, values, ver: tuple):
    vals = [_version_test(v, ver) for v in values]
    stop = isinstance(op, ast.Or)                # the value that decides the chain
    if stop in vals:
        return stop
    return (not stop) if all(v is not None for v in vals) else None


def _py2_only(test_true: bool, test) -> bool:
    """Whether the arm taken when ``test`` is ``test_true`` runs on some Python 2 and on no Python 3."""
    on3 = [_version_test(test, v) for v in _PY3_VERSIONS]
    on2 = [_version_test(test, v) for v in _PY2_VERSIONS]
    return all(x is not None and x != test_true for x in on3) and any(x is None or x == test_true for x in on2)


def _does_something(arm) -> bool:
    """An arm that is not only ``pass``, a ``raise``, an exit call, ``...`` or a constant: rejecting Python 2, or
    doing nothing on it, is not supporting it."""
    stmts = arm if isinstance(arm, list) else [ast.Expr(arm)]
    for s in stmts:
        if isinstance(s, (ast.Pass, ast.Raise)):
            continue
        if isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant):
            continue
        if isinstance(s, ast.Expr) and isinstance(s.value, ast.Call) and ast.unparse(s.value.func) in _EXIT_CALLS:
            continue
        return True
    return False


def _py2_branches(rel: str, tree: ast.Module) -> list[str]:
    """The Python 2 branches in one file (module docstring, "Dual-target signals"), one per line."""
    out: dict[int, str] = {}

    def add(node, shown):
        out.setdefault(node.lineno, f"{rel}:{node.lineno} `{shown}` (a Python 2 branch)")

    for n in ast.walk(tree):
        if isinstance(n, (ast.If, ast.IfExp)):
            t = ast.unparse(n.test)[:60]
            stmt = isinstance(n, ast.If)
            if _py2_only(True, n.test) and _does_something(n.body):
                add(n, f"if {t}:" if stmt else f"... if {t} else ...")
            elif n.orelse and _py2_only(False, n.test) and _does_something(n.orelse):
                add(n, f"if {t}: ... else:" if stmt else f"... if {t} else ...")
        elif isinstance(n, ast.BoolOp):
            # ``six.PY2 and f()``: ``f()`` runs only on Python 2; ``not six.PY2 or g()``: so does ``g()``
            stop = isinstance(n.op, ast.Or)
            for i in range(1, len(n.values)):
                head = n.values[:i]
                test = head[0] if i == 1 else ast.BoolOp(op=n.op, values=head)
                if _py2_only(not stop, test) and _does_something(n.values[i]) \
                        and not isinstance(n.values[i], ast.Constant):
                    add(n, f"{ast.unparse(test)[:60]} {'or' if stop else 'and'} ...")
                    break
    return [out[k] for k in sorted(out)]


_PY2_CLASSIFIER = re.compile(r"^\s*Programming Language :: Python :: 2(?:\.\d+)?(?: :: Only)?\s*$")
_SPEC = re.compile(r"^\s*(===|==|!=|~=|>=|<=|>|<|\^|~)?\s*v?([0-9][0-9.]*)(\.\*)?\s*$")
_PY2_CANDIDATES = tuple((2, m, p) for m in range(8) for p in (0, 18))


def _ver(s: str) -> tuple:
    return tuple(int(p) for p in s.split(".") if p.isdigit())


def _clause_admits(clause: str, v: tuple) -> bool | None:
    m = _SPEC.match(clause)
    if not m:
        return None if clause.strip() not in ("", "*") else True
    op, num, star = m.group(1) or "==", _ver(m.group(2)), bool(m.group(3))
    pad = lambda t: (t + (0, 0, 0))[:3]
    a, b = pad(v), pad(num)
    if op in ("==", "===", "!="):
        hit = v[:len(num)] == num if star else a == b
        return hit if op != "!=" else not hit
    if op == ">=":
        return a >= b
    if op == ">":
        return a > b
    if op == "<=":
        return a <= b
    if op == "<":
        return a < b
    if op == "~=":                               # ~=2.7 means >=2.7, ==2.*
        return a >= b and v[:max(len(num) - 1, 1)] == num[:max(len(num) - 1, 1)]
    if op == "^":                                # Poetry: same major
        return a >= b and v[0] == num[0]
    if op == "~":                                # Poetry: same major.minor (same major when only one given)
        return a >= b and v[:min(len(num), 2)] == num[:min(len(num), 2)]
    return None


def requires_admits_python2(spec: str) -> bool:
    """Whether a ``python_requires`` / ``requires-python`` / Poetry ``python`` specifier admits some 2.x version
    (``>=2.7,!=3.0.*`` yes; ``>=3.6`` no; ``^2.7 || ^3.5`` yes). An unreadable clause admits nothing."""
    for alt in spec.split("||"):
        clauses = [c for c in re.split(r"[,\s]+(?=[<>=!~^0-9v])", alt.strip()) if c.strip()]
        if not clauses:
            continue
        for v in _PY2_CANDIDATES:
            res = [_clause_admits(c, v) for c in clauses]
            if None not in res and all(res):
                return True
    return False


def _requires_readable(spec: str) -> bool:
    """Every clause of the specifier is one :func:`_clause_admits` reads: only then does "admits no 2.x" mean
    the specifier excludes Python 2, not that it could not be read."""
    alts = [a for a in spec.split("||") if a.strip()]
    return bool(alts) and all(_SPEC.match(c) for a in alts
                              for c in re.split(r"[,\s]+(?=[<>=!~^0-9v])", a.strip()) if c.strip())


def _setup_py_metadata(text: str) -> tuple[list[str], list[str]]:
    """``(python_requires values, classifiers)`` written as literals in ``setup.py``'s ``setup(...)`` call (or
    module-level names it passes): parsed, never run."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return [], []
    consts: dict[str, ast.AST] = {}
    for s in tree.body:
        if isinstance(s, ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name):
            consts[s.targets[0].id] = s.value

    def lit(x):
        if isinstance(x, ast.Name) and x.id in consts:
            x = consts[x.id]
        try:
            return ast.literal_eval(x)
        except (ValueError, TypeError, SyntaxError, RecursionError):
            return None

    req, cls = [], []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            for k in n.keywords:
                v = lit(k.value) if k.arg in ("python_requires", "classifiers") else None
                if k.arg == "python_requires" and isinstance(v, str):
                    req.append(v)
                elif k.arg == "classifiers" and isinstance(v, (list, tuple)):
                    cls += [c for c in v if isinstance(c, str)]
    return req, cls


def _metadata_entries(root) -> list[tuple[str, str, str]]:
    """``(file, what, value)`` for every ``python_requires`` / ``requires-python`` / Poetry ``python`` value and
    trove classifier at the clone root (``setup.cfg``, ``setup.py``, ``pyproject.toml``), read as data, never
    imported or run."""
    root = Path(root)
    found: list[tuple[str, str, str]] = []       # (file, what, value)

    def read(name):
        try:
            return (root / name).read_text(errors="replace")
        except OSError:
            return None

    text = read("setup.cfg")
    if text is not None:
        import configparser
        cp = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            cp.read_string(text)
        except configparser.Error:
            cp = None
        if cp is not None:
            for sec in ("options", "metadata"):
                if cp.has_option(sec, "python_requires"):
                    found.append(("setup.cfg", "python_requires", cp.get(sec, "python_requires").strip()))
            if cp.has_option("metadata", "classifiers"):
                found += [("setup.cfg", "classifier", c.strip())
                          for c in cp.get("metadata", "classifiers").splitlines() if c.strip()]
    text = read("setup.py")
    if text is not None:
        req, cls = _setup_py_metadata(text)
        found += [("setup.py", "python_requires", r) for r in req] + [("setup.py", "classifier", c) for c in cls]
    text = read("pyproject.toml")
    if text is not None:
        try:
            import tomllib
            data = tomllib.loads(text)
        except Exception:                        # unreadable TOML (or no tomllib): no metadata from it
            data = {}
        project = data.get("project") if isinstance(data.get("project"), dict) else {}
        if isinstance(project.get("requires-python"), str):
            found.append(("pyproject.toml", "requires-python", project["requires-python"]))
        poetry = (data.get("tool") or {}).get("poetry") if isinstance(data.get("tool"), dict) else None
        if isinstance(poetry, dict):
            py = (poetry.get("dependencies") or {}).get("python")
            if isinstance(py, str):
                found.append(("pyproject.toml", "tool.poetry python", py))
        for src in (project, poetry if isinstance(poetry, dict) else {}):
            if isinstance(src.get("classifiers"), list):
                found += [("pyproject.toml", "classifier", c) for c in src["classifiers"] if isinstance(c, str)]
    return found


def package_metadata(root) -> list[str]:
    """The clone root's package metadata that declares Python 2 support (module docstring, "Dual-target
    signals")."""
    out = []
    for f, what, value in _metadata_entries(root):
        if what == "classifier":
            if _PY2_CLASSIFIER.match(value):
                out.append(f"{f} classifier `{value.strip()}`")
        elif requires_admits_python2(value):
            out.append(f"{f} {what} `{value}` (admits 2.x)")
    return list(dict.fromkeys(out))


_PY3_ONLY_CLASSIFIER = re.compile(r"^\s*Programming Language :: Python :: 3 :: Only\s*$")


def metadata_excluding_python2(root) -> list[str]:
    """The clone root's package metadata that rules Python 2 out (module docstring, "Metadata that excludes
    Python 2"): a ``python_requires`` / ``requires-python`` / Poetry ``python`` that admits no 2.x version, or the
    ``Programming Language :: Python :: 3 :: Only`` classifier. Empty when any requirement admits 2.x: the
    requirements disagree, and one that admits Python 2 is not overridden."""
    out, admits = [], False
    for f, what, value in _metadata_entries(root):
        if what == "classifier":
            if _PY3_ONLY_CLASSIFIER.match(value):
                out.append(f"{f} classifier `{value.strip()}`")
        elif requires_admits_python2(value):
            admits = True
        elif _requires_readable(value):
            out.append(f"{f} {what} `{value}`")
    return [] if admits else list(dict.fromkeys(out))


def change_frequency(index: CodeIndex) -> dict[str, int] | None:
    """Commits touching each module, when full history is available."""
    files = change_frequency_files(index)
    if files is None:
        return None
    counts: dict[str, int] = {}
    for rel, n in files.items():
        mod = index.module_of_file(rel)
        if mod:
            counts[mod] = counts.get(mod, 0) + n
    return counts


def change_frequency_files(index: CodeIndex) -> dict[str, int] | None:
    """Commits touching each file (relative to the root), when full history is available."""
    out = _git(index.root, "log", "--name-only", "--format=", "--", ".")
    if out is None:
        return None
    prefix = _git(index.root, "rev-parse", "--show-prefix") or ""
    counts: dict[str, int] = {}
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith(prefix):
            continue
        rel = line[len(prefix):]
        counts[rel] = counts.get(rel, 0) + 1
    return counts


def deployment_mismatches(index: CodeIndex, model: DeploymentModel) -> list[Mismatch]:
    out: list[Mismatch] = []
    copies = model.in_process_copies()
    many = copies is not None and copies[1] > 1
    copies_text = (f"{copies[0]}–{copies[1]} copies of in-process state ({model.get('instances')} instances x "
                   f"{model.get('processes') or 1} processes)") if copies \
        else ("instances worst case (person unsure)" if model.unsure("instances") else "instances unknown")
    threads = model.get("threads")
    concurrent = many or (threads not in ("", "1"))
    iso = model.get("db_isolation")
    unknown_instances = copies is None

    for s in index.of("lock-guards-write"):
        if "." in s.target and not s.target.startswith(s.module):     # a table column: shared state
            if many or unknown_instances:
                out.append(Mismatch("in-process lock guards shared state", s.module, _where(s),
                                    f"an in-process lock guards a write to {s.target}; each copy has its own lock",
                                    copies_text, "open" if unknown_instances else "mismatch"))
    for s in index.of("in-process-state"):
        if s.note == "cache" and (many or unknown_instances):
            out.append(Mismatch("in-memory cache with several copies", s.module, _where(s),
                                f"{s.target} is cached per copy; copies can disagree or serve stale values",
                                copies_text, "open" if unknown_instances else "mismatch"))
        if "session" in s.target.lower() and model.get("sessions") not in ("sticky", "shared store") and many:
            out.append(Mismatch("sessions in local memory", s.module, _where(s),
                                f"{s.target} holds sessions in process memory",
                                f"sessions: {model.get('sessions') or 'unknown'}", "mismatch"))
    for s in index.of("check-then-act"):
        if " -> " in s.target:
            # an attribute check-then-act (checks self.A, then changes self.B): a race between threads of
            # one process, whatever the database does, so it turns on threads, not on isolation
            checked, changed = s.target.split(" -> ", 1)
            if threads not in ("", "1"):
                threads_note = "worst case (person unsure)" if model.unsure("threads") else threads or "unknown"
                out.append(Mismatch("check-then-act on in-process state", s.module, _where(s),
                                    f"checks {checked}, then changes {changed}, with no lock held",
                                    f"threads: {threads_note}",
                                    "open" if (not threads or model.unsure("threads")) else "mismatch"))
            continue
        if iso == "serializable":
            continue
        guarded_locally = s.note == "in-process lock"
        if (guarded_locally and many) or (not guarded_locally and concurrent):
            why = ("guarded only by an in-process lock, which other copies do not share" if guarded_locally
                   else "with no lock or constraint")
            iso_note = "worst case (person unsure)" if model.unsure("db_isolation") else iso or "unknown"
            threads_note = "worst case (person unsure)" if model.unsure("threads") else threads or "unknown"
            out.append(Mismatch("check-then-act under " + (iso or "unknown isolation").replace("_", "-"), s.module,
                                _where(s), f"reads {s.target} then writes it, {why}",
                                f"db_isolation: {iso_note}; {copies_text}; threads: {threads_note}",
                                "mismatch" if (iso and not model.unsure("db_isolation")) else "open"))
    if model.get("db_replica_reads") in ("yes", "async"):
        for s in index.of("sql-read"):
            writes = [w for w in index.of("sql-write") if w.function == s.function
                      and w.target.split(".")[0] == s.target and w.line < s.line]
            if writes:
                out.append(Mismatch("read-your-own-write from a replica", s.module, _where(s),
                                    f"reads {s.target} after writing it, and reads may go to a replica",
                                    f"db_replica_reads: {model.get('db_replica_reads')}", "mismatch"))
    msg = model.get("messaging").lower()
    for s in index.of("consumer"):
        if s.note.startswith("unkeyed"):
            if "at-least" in msg:
                out.append(Mismatch("at-least-once consumer without an idempotency key", s.module, _where(s),
                                    f"{s.target} handles redelivered messages twice", f"messaging: {msg}", "mismatch"))
            elif model.values["messaging"].status == "unknown" or model.unsure("messaging"):
                note = "worst case (person unsure)" if model.unsure("messaging") else "unanswered question"
                out.append(Mismatch("at-least-once consumer without an idempotency key", s.module, _where(s),
                                    f"{s.target} has no idempotency key; harmful if the queue redelivers",
                                    f"messaging: {note}", "open"))
    return sorted(out, key=lambda m: (m.kind, m.module, m.site))


_WEIGHTS = {"multi-writer state": 3, "check-then-act": 2, "unkeyed retry": 2, "deployment mismatch": 2,
            "import cycle": 2, "lock": 1, "state-machine writer": 1, "worker or consumer": 1}


def risk_ranking(index: CodeIndex, multi_writer: dict[str, list[str]], machines: dict[str, dict],
                 mismatches: list[Mismatch], cycles: list[tuple[str, ...]],
                 history: dict[str, int] | None) -> list[dict]:
    rows = []
    for mod in index.modules:
        reasons: dict[str, int] = {}

        def add(k, n=1):
            if n:
                reasons[k] = reasons.get(k, 0) + n
        add("multi-writer state", sum(1 for st, ws in multi_writer.items() if mod in ws))
        add("check-then-act", sum(1 for s in index.of("check-then-act") if s.module == mod))
        add("unkeyed retry", sum(1 for s in index.of("retry") if s.module == mod and s.note == "unkeyed"))
        add("deployment mismatch", sum(1 for m in mismatches if m.module == mod and m.status == "mismatch"))
        add("import cycle", sum(1 for c in cycles if mod in c))
        add("lock", sum(1 for s in index.of("lock") if s.module == mod))
        add("state-machine writer", sum(1 for f, d in machines.items() if mod in d["writers"]))
        add("worker or consumer", sum(1 for s in index.of("worker") + index.of("consumer") if s.module == mod))
        score = sum(_WEIGHTS[k] * n for k, n in reasons.items())
        changes = history.get(mod, 0) if history else None
        # change frequency on a log scale: a long history must reorder modules, not swamp the signals
        weighted = score * (1 + math.log10(1 + (changes or 0))) if history else score
        rows.append({"module": mod, "score": round(weighted, 2), "structural_score": score,
                     "changes": changes, "reasons": dict(sorted(reasons.items()))})
    return sorted(rows, key=lambda r: (-r["score"], r["module"]))


_FILE_WEIGHTS = {**_WEIGHTS, "multi-writer attribute": 1}


def _site_file(site: str) -> str:
    """The file of a ``function (file:line)`` site text."""
    m = re.search(r"\(([^()]*):\d+\)\s*$", site)
    return m.group(1) if m else ""


def risk_by_file(index: CodeIndex, multi_writer: dict[str, list[str]], machines: dict[str, dict],
                 mismatches: list[Mismatch], cycles: list[tuple[str, ...]], history: dict[str, int] | None,
                 attr_writers: dict[str, list[str]], module_rows: list[dict]) -> list[dict]:
    """The risk ranking per file, with the signals of ``risk_ranking`` counted where their sites are, so the
    files of one large package rank apart (``transport.py`` against ``packet.py``). Two signals differ:
    a multi-writer state counts in each file that writes it; an import cycle counts in every file of its modules;
    and an attribute written by more than one function (``multi_writer_attributes``) counts, weight 1, in each
    file holding one of its writers (the module ranking has no such signal: on a one-package library its
    multi-writer count is 0). Each row also carries its module's score (``module_score``) and bundle."""
    by_file: dict[str, dict[str, int]] = {}

    def add(f, k, n=1):
        if f and n:
            d = by_file.setdefault(f, {})
            d[k] = d.get(k, 0) + n
    for f, _ in sorted({(s.file, s.target) for s in index.of("sql-write") + index.of("state-write")
                        if s.target in multi_writer}):
        add(f, "multi-writer state")
    for s in index.of("check-then-act"):
        add(s.file, "check-then-act")
    for s in index.of("retry"):
        if s.note == "unkeyed":
            add(s.file, "unkeyed retry")
    for m in mismatches:
        if m.status == "mismatch":
            add(_site_file(m.site), "deployment mismatch")
    for s in index.of("lock"):
        add(s.file, "lock")
    for s in index.of("status-write"):
        add(s.file, "state-machine writer")
    for s in index.of("worker") + index.of("consumer"):
        add(s.file, "worker or consumer")
    for c in cycles:
        for m in c:
            for f in index.modules[m].files:
                add(f, "import cycle")
    for _, fns in attr_writers.items():
        for f in sorted({sym.file for q in fns if (sym := index.symbols.get(q)) is not None}):
            add(f, "multi-writer attribute")
    mod_score = {r["module"]: r["score"] for r in module_rows}
    unparsed = {s.file for s in index.of("unparsed-file")}
    rows = []
    for mod, m in index.modules.items():
        b = index.bundle_of(mod)
        for f in m.files:
            reasons = by_file.get(f, {})
            score = sum(_FILE_WEIGHTS[k] * n for k, n in reasons.items())
            changes = history.get(f, 0) if history else None
            weighted = score * (1 + math.log10(1 + (changes or 0))) if history else score
            rows.append({"file": f, "module": mod, "bundle": "+".join(b), "score": round(weighted, 2),
                         "structural_score": score, "changes": changes, "reasons": dict(sorted(reasons.items())),
                         "module_score": mod_score.get(mod, 0),
                         **({"unparsed": True} if f in unparsed else {})})
    return sorted(rows, key=lambda r: (-r["score"], r["file"]))


class _ScopedIndex:
    """The index seen through the deployment's scope: ``of`` and ``sites`` leave out sites the answers rule
    out (``drop``), counting each left out by kind; everything else is the index's."""

    def __init__(self, index: CodeIndex, drop):
        self._index, self._drop = index, drop
        self.left_out: dict[str, list] = {}

    def _keep(self, s) -> bool:
        why = self._drop(s)
        if why:
            got = self.left_out.setdefault(s.kind, [])
            key = (s.function, s.file, s.line, s.target)
            if all(k != key for k, _ in got):
                got.append((key, why))
            return False
        return True

    def of(self, kind: str):
        return [s for s in self._index.of(kind) if self._keep(s)]

    @property
    def sites(self):
        return [s for s in self._index.sites if self._keep(s)]

    def __getattr__(self, name):
        return getattr(self._index, name)


def _module_dotted(index: CodeIndex) -> dict:
    """File -> dotted module name, from the index alone. Equivalent to
    ``{f.rel: f.dotted for f in engine.e.files.values()}`` (same module
    symbols, same unparseable-file skip); the engine branch below stays
    until the equivalence test has held it across the corpus."""
    import ast

    out = {}
    for s in index.symbols.values():
        if s.kind != "module":
            continue
        try:
            ast.parse(index.source_text(s.file), filename=s.file)
        except (SyntaxError, ValueError):
            continue
        out[s.file] = s.name
    return out


def _deployment_scope(index: CodeIndex, facts):
    """(the index to count, a function finishing the record) under the scope answers (module docstring); the index
    itself and None when no scope answer leaves anything out."""
    dep = getattr(facts, "deployment", None) or {}
    sc = dep.get("scope") or {}
    if not any(e["status"] == "unused" for e in sc.get("entries", ())):
        return index, None
    from ..deploy.effects import scope_reason
    eng = getattr(facts, "_engine", None)
    if eng is not None:
        dotted = {f.rel: f.dotted for f in eng.e.files.values()}
    elif getattr(index, "language", "python") == "python":
        dotted = _module_dotted(index)
    else:
        dotted = {}          # Java behavior preserved exactly (no verified equivalent yet)

    def drop(s):
        return scope_reason(dep, s.function or None, s.file, s.line, module=dotted.get(s.file))
    return _ScopedIndex(index, drop), dep


def census(index: CodeIndex, models: list[DeploymentModel] | None = None, shared: dict | None = None,
           facts=None) -> Census:
    # ``facts``: the caller's ``concurrency_facts(index)``, when it already has them (computing them
    # twice was most of a slice proposal's time)
    facts = concurrency_facts(index) if facts is None else facts
    full = index
    index, dep = _deployment_scope(full, facts)
    writers: dict[str, set[str]] = {}
    for s in index.of("sql-write") + index.of("state-write"):
        writers.setdefault(s.target, set()).add(s.module)
    # a DELETE writes every column of its table
    for s in index.of("sql-write"):
        if s.target.endswith(".*"):
            table = s.target[:-2]
            for t in list(writers):
                if t.startswith(table + "."):
                    writers[t].add(s.module)
    multi = {t: sorted(m) for t, m in sorted(writers.items()) if len(m) > 1 and not t.endswith(".*")}
    machines: dict[str, dict] = {}
    for s in index.of("status-write"):
        d = machines.setdefault(s.target, {"values": set(), "writers": set(), "sites": 0})
        if s.note:
            d["values"].add(s.note)
        d["writers"].add(s.module)
        d["sites"] += 1
    # values passed to a method that writes the field through its parameter (self.state = state)
    for s in index.of("status-value"):
        d = machines.setdefault(s.target, {"values": set(), "writers": set(), "sites": 0})
        if s.note:
            d["values"].add(s.note)
        else:
            d["partial"] = True                 # a value the index cannot read: the set is not complete
    machines = {k: {"values": sorted(v["values"]), "writers": sorted(v["writers"]), "sites": v["sites"],
                    **({"partial": True} if v.get("partial") else {})}
                for k, v in sorted(machines.items())}
    kinds = ("retry", "lock", "timeout", "worker", "consumer", "check-then-act", "in-process-state",
             "lock-guards-write")
    sites = {k: [{"module": s.module, "function": s.function, "file": s.file, "line": s.line,
                  "target": s.target, "note": s.note} for s in index.of(k)] for k in kinds}
    cycles = [b for b in index.bundles if len(b) > 1]
    boundary = clone_boundary(full, shared)
    c = Census(scope=("deployment" if dep is not None else "local") + (" + shared" if shared else ""),
               boundary=boundary, modules=list(index.modules),
               cycles=cycles, multi_writer=multi, state_machines=machines, sites=sites)
    all_mismatches: list[Mismatch] = []
    for m in models or []:
        mm = deployment_mismatches(index, m)
        c.mismatches[m.profile] = mm
        c.profiles[m.profile] = m.label()
        all_mismatches += mm
    file_history = change_frequency_files(full) if not boundary.shallow else None
    history = None
    if file_history is not None:
        history = {}
        for rel, n in file_history.items():
            mod = index.module_of_file(rel)
            if mod:
                history[mod] = history.get(mod, 0) + n
    c.risk = risk_ranking(index, multi, machines, all_mismatches, cycles, history)
    cf = facts.counts()
    c.concurrency = {k: cf[k] for k in ("contexts", "candidates", "questions", "unresolved_calls")}
    aw = verified_writers(full, attribute_writers(facts))     # subclass self-stores are not base writes
    if dep is not None:
        aw = _scope_concurrency(c, facts, dep, aw)
    c.multi_writer_attributes = {k: v for k, v in aw.items() if len(v) > 1}
    c.risk_files = risk_by_file(index, multi, machines, all_mismatches, cycles, file_history,
                                c.multi_writer_attributes, c.risk)
    unused_files: list[str] = []
    unused_modules: list[str] = []
    if dep is not None:
        # files and modules (package directories) wholly in unused scope have no risk row
        unused_files = sorted({r["file"] for r in c.risk_files if index._drop(_FileSite(r["file"]))})
        c.risk_files = [r for r in c.risk_files if r["file"] not in unused_files]
        unused_modules = sorted({r["module"] for r in c.risk if index._drop(_FileSite("", r["module"]))})
        c.risk = [r for r in c.risk if r["module"] not in unused_modules]
    # each module row names its files' ranking when it has more than one file (a large single package)
    per_mod: dict[str, list[dict]] = {}
    for r in c.risk_files:
        per_mod.setdefault(r["module"], []).append({"file": r["file"], "score": r["score"]})
    for r in c.risk:
        if len(per_mod.get(r["module"], [])) > 1:
            r["files"] = per_mod[r["module"]]
    if dep is not None:
        sc = dep.get("scope") or {}
        c.deployment.update({
            "scope": [{"entry": e["entry"], "status": e["status"], "by": e["by"]} for e in sc.get("entries", ())],
            "ruled_out": [{k: r[k] for k in ("function", "kind", "why")} for r in sc.get("dead") or ()],
            "excluded_sites": {k: {"count": len(v), "examples": [f"{f} ({fl}:{ln})" for (f, fl, ln, _t), _w in v[:5]]}
                               for k, v in sorted(index.left_out.items())},
            "excluded_files": unused_files,
            "excluded_risk_modules": unused_modules,
            "note": ("counts leave out code the deployment does not use (scope answers); the clone's size and the "
                     "boundary are the whole clone's")})
    if shared:
        c.shared = merge_shared(c, writers, shared)
    return c


class _FileSite:
    """A whole file (or, with ``module``, a module), as a site, for the scope test: in unused scope as a whole."""
    kind = "file"

    def __init__(self, rel: str, module: str = ""):
        self.function, self.file, self.line, self.target = module, rel, None, ""


def _scope_concurrency(c: Census, facts, dep: dict, aw: dict) -> dict:
    """The concurrency counts and the attribute writers under the scope answers; records what was left out."""
    from ..deploy.effects import _live_pair, _pairs, scope_reason
    dead_classes = [r["function"] for r in (dep.get("scope") or {}).get("dead") or () if r["kind"] == "base-class"]
    out_cands = []
    for x in facts.candidates:
        pairs = _pairs(x)
        if scope_reason(dep, x.state, None, None) or any(x.state.startswith(k + ".") for k in dead_classes) or (
                pairs and all(any(scope_reason(dep, a.function, a.file, a.line) for a in p) for p in pairs)
                and not _live_pair(dep, x)):
            out_cands.append(x.state)
    ctx_out = sorted(x.id for x in facts.contexts if x.id != "caller" and x.entries
                     and all(scope_reason(dep, q, None, None) for q in x.entries))
    c.concurrency = dict(c.concurrency)
    c.concurrency["contexts"] = c.concurrency["contexts"] - len(ctx_out)
    c.concurrency["candidates"] = c.concurrency["candidates"] - len(out_cands)
    new_aw, dropped = {}, {}
    for st, ws in aw.items():
        if scope_reason(dep, st, None, None):
            dropped[st] = list(ws)
            continue
        keep = [q for q in ws if not scope_reason(dep, q, None, None)]
        if len(keep) < len(ws):
            dropped[st] = sorted(set(ws) - set(keep))
        if keep:
            new_aw[st] = keep
    c.deployment["excluded_concurrency"] = {"contexts": ctx_out, "candidates": out_cands,
                                            "attribute_writers_left_out": len(dropped)}
    return new_aw


def merge_shared(c: Census, local_writers: dict[str, set[str]], shared: dict) -> dict:
    """Local and shared numbers side by side, each labelled.

    A shared census is produced wherever a full view exists. Writers to shared state outside
    the clone are invisible locally, so "1 writer seen locally" must never read as "1 writer".
    """
    date = shared.get("date", "undated")
    states = sorted(set(shared.get("multi_writer", {})) | {s for s, w in local_writers.items() if not s.endswith(".*")})
    view = {}
    for s in states:
        local = sorted(local_writers.get(s, set()))
        full = sorted(shared.get("multi_writer", {}).get(s, []))
        if len(full) > 1 or len(local) > 1:
            view[s] = {"local": local, f"shared ({date})": full,
                       "outside this clone": sorted(set(full) - set(c.modules))}
    names = shared.get("module_names", [])
    return {"date": date, "modules (shared)": shared.get("modules", len(names) or None),
            "modules (local)": len(c.modules),
            "not_in_clone": sorted(set(names) - set(c.modules)),
            "multi_writer": view}



def load_shared(root: str | Path) -> dict | None:
    p = state_path(root, "shared-census.json")
    return json.loads(p.read_text(errors="replace")) if p.exists() else None
