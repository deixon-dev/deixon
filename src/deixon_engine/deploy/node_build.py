"""Deployment readings for Node trees (``package.json`` evidence, library/server shapes).

A library is a ``package.json`` package with no listening call and no deployment definition; a server is an
entry file reaching one. Runtime evidence comes from Dockerfiles (``node:`` images), ``.nvmrc`` /
``.node-version`` pins and ``package.json`` ``engines``. Pure file reading plus the extractor's rows, no
toolchain, beside ``deploy/go_build``.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

_BUILD_FILES = ("package.json",)
_RUNTIME_FILES = ("Dockerfile", "*.Dockerfile", "Dockerfile.*", "Containerfile", ".nvmrc", ".node-version")
_NODE_EXCLUDED = ("node_modules",)
_NODE_IMAGES = [re.compile(r"(?:^|/|\s)node:(\d+(?:\.\d+)*)", re.I)]
_FROM_LINE = re.compile(r"(?m)^\s*FROM\s+(\S+)", re.I)


def _files(root: Path, names, skip, example_dir) -> list[Path]:
    out = []
    for pat in names:
        for f in sorted(root.glob(f"**/{pat}")) if "*" in pat else [root / pat]:
            if not f.is_file():
                continue
            rel = f.relative_to(root)
            if not _excluded(root, rel, skip, example_dir):
                out.append(f)
    return sorted(set(out))


def _excluded(root: Path, rel: Path, skip, example_dir) -> bool:
    if any(part in skip or part in _NODE_EXCLUDED for part in rel.parts[:-1]):
        return True
    return example_dir(root, rel) is not None


def _package_jsons(root: Path, skip, example_dir) -> list[Path]:
    return _files(root, _BUILD_FILES, skip, example_dir)


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(errors="replace"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


_LISTEN_METHODS = frozenset({"listen"})
_LISTEN_RECVS = frozenset({"http", "https", "net", "tls", "fastify", "express", "koa", "hapi", "server", "app"})


def _has_listen(root: Path, skip, example_dir) -> str | None:
    """The first shipped JS/TS dir holding a listen call (relative path), or None (a regex pre-check: the
    server reading below confirms through the extractor's rows)."""
    from ..index.node import NODE_SOURCE_SUFFIXES
    for f in sorted(root.rglob("*")):
        if not f.is_file() or not f.name.endswith(NODE_SOURCE_SUFFIXES):
            continue
        rel = f.relative_to(root)
        if _excluded(root, rel, skip, example_dir):
            continue
        try:
            text = f.read_text(errors="replace")
        except OSError:
            continue
        stripped = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", text, flags=re.S))
        if re.search(r"\.\s*listen\s*\(", stripped):
            return rel.parent.as_posix() if str(rel.parent) != "." else "."
    return None


def node_library_reading(root: Path, *, skip, example_dir, deployment_fact, procfile, noted_extra) -> dict | None:
    """``{"why", "noted"}`` when the Node tree at ``root`` is a library, else None. Same contract as
    ``go_build.go_library_reading``."""
    if procfile or deployment_fact:
        return None
    builds = _package_jsons(root, skip, example_dir)
    if not builds:
        return None
    if _has_listen(root, skip, example_dir) is not None:
        return None
    noted = []
    for f in _files(root, _RUNTIME_FILES, skip, example_dir):
        noted.append(f"{f.relative_to(root).as_posix()} (noted, not deciding: no listener uses it)")
    names = sorted({f.parent.name if f.parent != root else f.name for f in builds})
    return {"why": f"package.json package(s) ({', '.join(names)}) with no listening call and no Procfile/compose/"
                   f"Kubernetes service definition",
            "noted": noted + noted_extra}


def _listening_call(method: str, rtype: str, text: str) -> tuple[str, str | None] | None:
    """(The server framework, an assumption or None) for a call that opens a listening endpoint."""
    if method not in _LISTEN_METHODS:
        return None
    where = f"{rtype} {text}"
    if any(p in where for p in _LISTEN_RECVS):
        return next(p for p in _LISTEN_RECVS if p in where), None
    if not rtype:
        return "http", f"{text} taken as a listening call: its receiver is not resolved"
    return None


def _listening(c: dict) -> tuple[str, str | None] | None:
    """(The server framework, an assumption or None) for a raw call row that opens a listening endpoint."""
    if (c.get("method") or "") not in _LISTEN_METHODS:
        return None
    return _listening_call(c.get("method") or "", c.get("rtype") or "", c.get("text") or "")


def node_server_reading(root: Path, *, skip, example_dir, queries=None) -> dict | None:
    """``{"entries", "listen", "threads", "workers", "evidence"}`` when a Node entry file ($init) reaches a
    listening call, else None. ``queries`` (a ``NodeQueries``) is built from the tree when not given."""
    root = Path(root)
    if queries is None:
        from ..queries import NodeQueries
        queries = NodeQueries(root)
    q = queries
    for rel in sorted({s["file"] for s in q.r.raw.get("functions", []) if s["q"].endswith(".$init")}):
        if _excluded(root, Path(rel), skip, example_dir):
            continue
        entry = next((n for n, s in q.r.fns.items() if s["file"] == rel and n.endswith(".$init")), None)
        if entry is None:
            continue
        listen, evidence, framework = [], [], False
        workers = []
        seen_listen: set[tuple[str, int]] = set()
        lines_of: dict[str, list[str]] = {}
        for fn in q.region(entry):
            g = q.r.fns[fn]
            for c in g["calls"]:
                hit = _listening(c)
                if hit is not None:
                    pkg, assumption = hit
                    listen.append(f"{c['text']} ({pkg}, {g['file']}:{c['line']})")
                    evidence.append(assumption or f"{g['file']}:{c['line']}: {c['text']}")
                    framework |= pkg in ("http", "https", "fastify", "express", "koa", "hapi")
                    seen_listen.add((g["file"], c["line"]))
                if c.get("method") in ("fork", "spawn", "exec") and "child_process" in (
                        f"{c.get('rtype') or ''} {c.get('text') or ''}"):
                    workers.append(f"{c['text']} ({g['file']}:{c['line']})")
            rel = g["file"]
            if rel not in lines_of:
                try:
                    lines_of[rel] = (root / rel).read_text(errors="replace").splitlines()
                except OSError:
                    lines_of[rel] = []
            for ln in range(g.get("start", 0), (g.get("end", 0) or 0) + 1):
                if ln < 1 or ln > len(lines_of[rel]) or (rel, ln) in seen_listen:
                    continue
                code = re.sub(r"//[^\n]*", "", lines_of[rel][ln - 1])
                m = re.search(r"(\w[\w.]*)\s*\.\s*listen\s*\(", code)
                if m is None:
                    continue
                hit = _listening_call("listen", "", m.group(0).strip())
                if hit is not None:
                    pkg, assumption = hit
                    listen.append(f"{m.group(0).strip()} ({pkg}, {rel}:{ln})")
                    evidence.append(assumption or f"{rel}:{ln}: {m.group(0).strip()}")
                    framework |= pkg in ("http", "https", "fastify", "express", "koa", "hapi")
                    seen_listen.add((rel, ln))
        if not listen:
            continue
        threads = [f"{s['text']} ({s['file']}:{s['line']})" for s in q.r.raw.get("starts", [])
                   if s.get("function") in q.region(entry)]
        return {"entries": [entry], "listen": listen, "threads": threads, "workers": workers,
                "evidence": evidence}
    return None


def node_server_model(service: str, srv: dict):
    """The ``server`` profile's proposed Node model from ``node_server_reading``: one instance, one Node
    process unless the reachable code spans processes, workers from what it starts."""
    from .model import DeploymentModel, Value
    m = DeploymentModel(service, "server", language="node")
    entry = srv["entries"][0]
    m.values["instances"] = Value("1", f"{entry} starts one server process ({srv['listen'][0]}); no compose, "
                                       f"Kubernetes or Procfile definition runs more copies", "inferred")
    if srv["workers"]:
        m.values["processes"] = Value("", f"the code reachable from {entry} spawns processes "
                                          f"({'; '.join(srv['workers'][:3])}): how many run is a question", "unknown")
    else:
        m.values["processes"] = Value("1", f"no child_process start reachable from {entry}: one Node process",
                                      "inferred")
    if srv["threads"]:
        m.values["threads"] = Value("", f"worker threads run the server ({'; '.join(srv['threads'][:3])}): how many "
                                        f"at once is a question", "unknown")
    else:
        m.values["threads"] = Value("1", f"no Worker start reachable from {entry}: the event loop is one thread",
                                    "inferred")
    return m


def _engines_node(path: Path) -> str | None:
    data = _read_json(path)
    eng = data.get("engines")
    node = eng.get("node") if isinstance(eng, dict) else None
    return node.strip() if isinstance(node, str) and node.strip() else None


def node_runtime_facts(root: Path, *, skip, example_dir, profile) -> list[tuple[str | None, tuple[str, str, str]]]:
    """(profile, ("node_runtime", value, source)) for each explicit statement of the Node.js runtime that runs
    the tree: a runtime file's final ``FROM`` (one that runs Node), an ``.nvmrc``/``.node-version`` pin, or a
    ``package.json`` ``engines.node`` range."""
    out = []
    for f in _files(root, _RUNTIME_FILES, skip, example_dir):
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
                for pat in _NODE_IMAGES:
                    m = pat.search(images[-1])
                    if m:
                        out.append((prof, ("node_runtime", m.group(1), f"{rel.as_posix()}#FROM {images[-1]}")))
                        break
        elif f.name in (".nvmrc", ".node-version"):
            m = re.match(r"\s*v?(\d+(?:\.\d+)*)", text)
            if m:
                out.append((prof, ("node_runtime", m.group(1), f"{rel.as_posix()} ({text.strip()})")))
    for f in _package_jsons(root, skip, example_dir):
        rel = f.relative_to(root)
        v = _engines_node(f)
        if v is not None:
            out.append((profile(rel), ("node_runtime", v, f"{rel.as_posix()}#engines.node")))
    return out


def engines_for(root: Path, *, skip, example_dir) -> tuple[str, str] | None:
    """(release, file) the ``package.json`` files say the code needs (the highest ``engines.node`` floor), or
    None: what the code needs, never what runs it."""
    best = None
    for f in _package_jsons(root, skip, example_dir):
        v = _engines_node(f)
        m = re.search(r"(\d+(?:\.\d+)*)", v) if v is not None else None
        key = tuple(int(x) for x in m.group(1).split(".")) if m else None
        if key is not None and (best is None or key > best[0]):
            best = (key, (v, f.relative_to(root).as_posix()))
    return best[1] if best else None
