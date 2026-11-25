"""Deployment readings for Go trees (``deploy/java_build``'s shape, Go's files).

- library: go.mod module(s), no main package, no Procfile/compose/Kubernetes service;
- server: a ``package main`` entry reaching a listening call (net/http, net, grpc);
- runtime: the ``go`` directive of each go.mod (what the code needs), a Dockerfile final ``FROM`` (what runs it),
  a ``.go-version`` pin.
"""

from __future__ import annotations

import re
from pathlib import Path

_BUILD_FILES = ("go.mod",)
_RUNTIME_FILES = ("Dockerfile", "*.Dockerfile", "Dockerfile.*", "Containerfile", ".go-version")
_GO_EXCLUDED = ("vendor", "testdata")


def _files(root: Path, names, skip, example_dir) -> list[Path]:
    out = []
    for name in names:
        for f in root.rglob(name):
            rel = f.relative_to(root)
            if any(part in skip or part in _GO_EXCLUDED for part in rel.parts):
                continue
            if example_dir(root, rel) is not None:
                continue
            out.append(f)
    return sorted(out)


def _go_directive(path: Path) -> str | None:
    """The ``go 1.xx`` version a go.mod declares, or None."""
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return None
    m = re.search(r"(?m)^\s*go\s+(\d+\.\d+(?:\.\d+)?)\s*$", text)
    return m.group(1) if m else None


def _excluded(root: Path, rel: Path, skip, example_dir) -> bool:
    """A path the readings never use: skipped, vendored, test fixtures, examples, or a test file."""
    if any(part in skip or part in _GO_EXCLUDED for part in rel.parts):
        return True
    if rel.name.endswith("_test.go"):
        return True
    return example_dir(root, rel) is not None


def _has_main_package(root: Path, skip, example_dir) -> str | None:
    """The first non-excluded ``package main`` dir holding a ``func main`` (relative path), or None."""
    for f in sorted(root.rglob("*.go")):
        rel = f.relative_to(root)
        if _excluded(root, rel, skip, example_dir):
            continue
        try:
            text = f.read_text(errors="replace")
        except OSError:
            continue
        if re.search(r"(?m)^\s*package\s+main\s*$", text) and re.search(r"(?m)^\s*func\s+main\s*\(", text):
            return rel.parent.as_posix() if str(rel.parent) != "." else "."
    return None


def go_library_reading(root: Path, *, skip, example_dir, deployment_fact, procfile, noted_extra) -> dict | None:
    """``{"why", "noted"}`` when the Go tree at ``root`` is a library, else None. Same contract as
    ``java_build.java_library_reading``."""
    if procfile or deployment_fact:
        return None
    builds = _files(root, _BUILD_FILES, skip, example_dir)
    if not builds:
        return None
    if _has_main_package(root, skip, example_dir) is not None:
        return None
    noted = []
    for f in _files(root, _RUNTIME_FILES, skip, example_dir):
        noted.append(f"{f.relative_to(root).as_posix()} (noted, not deciding: no main package uses it)")
    names = sorted({f.name for f in builds})
    return {"why": f"go.mod module(s) ({', '.join(names)}) with no main package and no Procfile/compose/Kubernetes "
                   f"service definition",
            "noted": noted + noted_extra}


#: listening calls: method names, with the package text that must name them (stdlib net/http, grpc, rpc).
_LISTEN = [({"net/http", "http"}, ("ListenAndServe", "Serve")),
           ({"net"}, ("Listen",)),
           ({"grpc"}, ("Serve",)),
           ({"net/rpc", "rpc"}, ("Accept",))]
#: calls that spawn OS processes.
_PROCESS_CALLS = ({"os/exec"}, ("Start", "Run", "Output", "CombinedOutput"))


def _listening(c: dict) -> tuple[str, str | None] | None:
    """(The server package, an assumption or None) for a raw call row that opens a listening endpoint."""
    m, where = c.get("method") or "", f"{c.get('rtype') or ''} {c.get('text') or ''}"
    for pkgs, methods in _LISTEN:
        if m not in methods:
            continue
        if any(p in where for p in pkgs):
            return next(p for p in pkgs if p in where), None
        if not c.get("rtype"):
            return sorted(pkgs)[0], f"{c['text']} taken as a listening call: its receiver's type is not resolved"
    return None


def go_server_reading(root: Path, *, skip, example_dir, queries=None) -> dict | None:
    """``{"entries", "listen", "threads", "workers", "evidence"}`` when a Go entry point (``func main``) reaches a
    listening call, else None. ``queries`` (a ``GoQueries``) is built from the tree when not given, and only when
    some file holds an entry point."""
    main = _has_main_package(root, skip, example_dir)
    if main is None:
        return None
    if queries is None:
        from ..queries import GoQueries
        queries = GoQueries(root)
    q = queries
    pkg_main: dict[str, bool] = {}

    def is_main_package(rel: str) -> bool:
        if rel not in pkg_main:
            try:
                text = (root / rel).read_text(errors="replace")
            except OSError:
                text = ""
            pkg_main[rel] = re.search(r"(?m)^\s*package\s+main\s*$", text) is not None
        return pkg_main[rel]

    entries = sorted({n for n, s in q.r.fns.items()
                      if (n == "main" or n.endswith(".main")) and is_main_package(s["file"])
                      and not _excluded(root, Path(s["file"]), skip, example_dir)})
    for entry in entries:
        region = q.region(entry)
        listen, evidence, framework = [], [], False
        workers = []
        for fn in region:
            g = q.r.fns[fn]
            for c in g["calls"]:
                hit = _listening(c)
                if hit is not None:
                    pkg, assumption = hit
                    listen.append(f"{c['text']} ({pkg}, {g['file']}:{c['line']})")
                    evidence.append(assumption or f"{g['file']}:{c['line']}: {c['text']}")
                    framework |= pkg in ("net/http", "http", "grpc")
                pkgs, methods = _PROCESS_CALLS
                if c.get("method") in methods and any(p in f"{c.get('rtype') or ''} {c.get('text') or ''}"
                                                      for p in pkgs):
                    workers.append(f"{c['text']} ({g['file']}:{c['line']})")
        if not listen:
            continue
        threads = [f"{s['text']} ({s['file']}:{s['line']})" for s in q.r.raw.get("starts", [])
                   if s.get("function") in region]
        if framework:
            threads.insert(0, "the server framework runs its own goroutines (one per connection)")
        return {"entries": [entry], "listen": listen, "threads": threads, "workers": workers, "evidence": evidence}
    return None


def go_server_model(service: str, srv: dict):
    """The ``server`` profile's proposed Go model from ``go_server_reading``: one instance, one Go process
    unless the reachable code spawns processes, goroutines from what it starts (a framework server: a question)."""
    from .model import DeploymentModel, Value
    m = DeploymentModel(service, "server", language="go")
    entry = srv["entries"][0]
    m.values["instances"] = Value("1", f"{entry} starts one server process ({srv['listen'][0]}); no compose, "
                                       f"Kubernetes or Procfile definition runs more copies", "inferred")
    if srv["workers"]:
        m.values["processes"] = Value("", f"the code reachable from {entry} spawns processes "
                                          f"({'; '.join(srv['workers'][:3])}): how many run is a question", "unknown")
    else:
        m.values["processes"] = Value("1", f"no os/exec start reachable from {entry}: one Go process", "inferred")
    if srv["threads"]:
        m.values["threads"] = Value("", f"goroutines run the server ({'; '.join(srv['threads'][:3])}): how many at "
                                        f"once is a question", "unknown")
    else:
        m.values["threads"] = Value("1", f"no go statement reachable from {entry}: one goroutine runs the serving "
                                         f"loop ({srv['listen'][0]})", "inferred")
    return m


_GO_IMAGES = [re.compile(r"golang:(\d+\.\d+(?:\.\d+)?)")]
_FROM_LINE = re.compile(r"(?m)^\s*FROM\s+(\S+)")


def go_runtime_facts(root: Path, *, skip, example_dir, profile) -> list[tuple[str | None, tuple[str, str, str]]]:
    """(profile, ("go_runtime", value, source)) for each explicit statement of the Go toolchain that runs the tree:
    a runtime file's final ``FROM`` (one that runs Go), a ``.go-version`` pin."""
    out = []
    files = _files(root, _RUNTIME_FILES, skip, example_dir)
    for f in files:
        rel = f.relative_to(root)
        if any(p in ("test", "tests") for p in rel.parts):
            continue
        try:
            text = f.read_text(errors="replace")
        except OSError:
            continue
        prof = profile(rel)
        if f.name in ("Dockerfile", "Containerfile") or f.suffix == ".Dockerfile" or f.name.startswith("Dockerfile."):
            images = _FROM_LINE.findall(text)
            if images:
                for pat in _GO_IMAGES:
                    m = pat.search(images[-1])
                    if m:
                        out.append((prof, ("go_runtime", m.group(1), f"{rel.as_posix()}#FROM {images[-1]}")))
                        break
        elif f.name == ".go-version":
            m = re.match(r"\s*(\d+\.\d+(?:\.\d+)?)", text)
            if m:
                out.append((prof, ("go_runtime", m.group(1), f"{rel.as_posix()} ({text.strip()})")))
    return out


def compiled_for(root: Path, *, skip, example_dir) -> tuple[str, str] | None:
    """(release, file) the go.mod files say the code needs (the highest ``go`` directive), or None: what the code
    needs, never what runs it."""
    best = None
    for f in _files(root, _BUILD_FILES, skip, example_dir):
        v = _go_directive(f)
        key = tuple(int(x) for x in v.split(".")) if v is not None else None
        if key is not None and (best is None or key > best[0]):
            best = (key, (v, f.relative_to(root).as_posix()))
    return best[1] if best else None
