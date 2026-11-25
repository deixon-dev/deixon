"""Propose deployment models from what the repository holds.

Reads Kubernetes manifests (Deployment, StatefulSet, HorizontalPodAutoscaler),
docker-compose files and YAML configuration. A file's profile is the first path segment
naming one (``prod``, ``staging``, ``dev``, ...); files under no profile apply to every
profile. What cannot be read stays ``unknown`` and becomes a question; nothing is guessed
except the documented defaults below, each labelled with its source:

- PostgreSQL's default isolation is read committed; MySQL InnoDB's is repeatable read;
  SQLite's is serializable.
- Kubernetes restarts killed pods, and a Deployment rolls updates by default.

The Python runtime is read only from explicit evidence: a Dockerfile/Containerfile base image
(``python:3.13t`` free-threaded, ``python:3.12`` CPython with the GIL, ``pypy:3`` PyPy), a
``PYTHON_GIL=0`` setting (Dockerfile ``ENV``, compose ``environment``, Kubernetes ``env``), or a
``.python-version`` file. Nothing else (a ``python_requires``, a CI matrix) says which build runs.

When no file states a single deployment fact (a library, or configuration kept elsewhere),
``propose`` proposes nothing, and ``no_deployment`` says so explicitly: what was searched, and
the questions a person must answer, asked under the ``library`` profile — always the Python
runtime, and whether it is a library, which applications use it and how (threads, async).
Nothing is guessed: the answers come only by elicitation.

**A library's Dockerfile does not make it a service** (a library may keep a ``Dockerfile``,
``FROM python:3.7-alpine`` with ``ENTRYPOINT ["<its own tool>"]``, its own command-line tool; read as a deployment, the
image's runtime would make a ``default`` profile, and every verdict would say "default (UNCONFIRMED): instances unknown, checked with 2 in-process
copies"). Decided from structure by :func:`library_reading`: the repository is a library, and ``propose`` proposes
nothing (as with no deployment files), when all of these hold:

- no YAML file states a deployment fact (no Kubernetes manifest, compose service or configuration key) and there
  is no ``Procfile``;
- the clone root has package metadata (``setup.py``, ``setup.cfg`` or ``pyproject.toml``, parsed, never run)
  whose entry points, if any, are only ``console_scripts`` / ``gui_scripts`` (``[project.scripts]``,
  ``[project.gui-scripts]``, Poetry ``scripts``); any other group, or entry points that cannot be read, decide
  nothing and the old reading stands;
- every runtime file is a development artefact: a ``.python-version`` (an interpreter pin for development), or a
  Dockerfile/Containerfile whose final stage names no server (``gunicorn``, ``uvicorn``,
  ``hypercorn``, ``daphne``, ``waitress``, ``uwsgi``, ``celery``, ``runserver``, ``flask run``, ``http.server``)
  and whose command (``ENTRYPOINT``, else ``CMD``) is the package's own console script or ``python -m <package>``,
  a test or development tool (``pytest``, ``tox``, ``nox``, ``make``, a shell, a bare ``python``, ``ipython``,
  ``jupyter``), or absent; or a file whose path names ``dev`` / ``test`` / ``ci``. An ``EXPOSE`` decides only with
  a command behind it: a final stage that exposes ports but runs nothing (no ``ENTRYPOINT`` or ``CMD``) is a
  packaging or base image (e.g. a ``FROM <base>:onbuild`` image), noted, not
  deciding.

Then ``no_deployment`` asks the library questions and lists those files under ``noted`` (and in its note) as
artefacts read and not deciding. A Dockerfile that runs a web server, exposes a port with a command behind it, or
runs any other command, or any compose/Kubernetes/Procfile definition, keeps the old reading: a deployed service.

**An example deployment is not this project's** (a library may keep
``example/deployment/kubernetes/deployment.yaml`` and a Dockerfile beside it, an example application's deployment;
read as its own, they would make a ``default`` profile, "1 replica", runtime from the example's image, where the
right reading is ``library``). A deployment or runtime file (YAML, Dockerfile/Containerfile, ``.python-version``, ``Procfile``) with a
directory named ``example(s)``, ``doc(s)``, ``demo(s)``, ``sample(s)``, ``benchmark(s)`` or ``contrib`` anywhere in
its path (or as the last ``-``/``_`` word of a directory's name, as ``log4j-samples``), or ``test(s)``/``testing``
when that directory holds Python files or sits directly under ``src`` (a test suite, not a ``test`` environment's
manifests; ``src/test/resources`` in Maven and Gradle), never decides a profile, whether or not the repository reads as a library: a service with
a real ``deploy/`` and an ``examples/`` gets its profile from ``deploy/`` alone. When nothing else states a
deployment fact, ``propose`` proposes nothing and ``no_deployment`` lists those files under ``noted`` ("example
deployment ..., not this project's"); they never block the library reading (an example ``Procfile`` included).

**CI configuration is a test environment, not a deployment** (a library may keep
``.github/workflows/tests.yaml`` whose test job sets ``APP_PG_DSN=postgresql://...``; read as a deployment, it would make
a ``default`` profile "postgresql read-committed", and every slice skeleton would instantiate ``Db_ReadCommitted``). A file under a CI
directory (``.github/``, ``.gitlab/``, ``.circleci/``, ``ci/`` ...) or a CI file by name (``.gitlab-ci.yml``,
``.travis.yml``, ``azure-pipelines.yml``, ``appveyor.yml``, ``.drone.yml`` ...) never decides a profile, and a
Dockerfile there is not a runtime file; one stating what would read as a deployment fact is listed under ``noted``
("CI configuration: the test environment ..., not a deployment").

**A server with a command-line entry point is not a library** (a job-queue server started by
``python -m <server>`` / a console script whose ``main`` binds a socket and runs a reactor may ship no manifest;
without this rule ``propose`` would propose nothing and offer only ``library`` questions, "Is this a library?",
which do not fit a server). When no YAML file states a deployment fact and either the repository reads as a library or it has no
runtime file, :func:`server_reading` reads the package's own entry points (``console_scripts`` / ``[project.scripts]``
/ Poetry scripts, and a package's ``__main__.py``) and follows calls by name through the package's functions; when
that code opens a listening socket (``bind`` and ``listen``, or ``create_server``, ``start_server``, ``HTTPServer``
...) and runs a serving loop (``serve_forever``, ``run_forever``, ``asyncio.run``, or a ``while`` loop that waits on
``select``/``poll``/``accept``, directly or through a call), ``propose`` proposes profile ``server``: one instance
(nothing runs more copies), one process unless the reachable code forks or spawns workers (then a question), threads
from what it starts; every dimension nothing states stays a question. Each value's source names its file and line.
When the package is also importable as a library (``library_option``: its ``__init__`` exports names, or its README
or docs show ``import <pkg>``), the tool lists ``library`` beside ``server`` as an option, with its questions. A CLI
that reaches no listening socket (a client, a converter) changes nothing.
"""

from __future__ import annotations

import ast
import configparser
import json
import re
import shlex
from pathlib import Path

import yaml

from ..index.python import CodeIndex, parse_quiet
from ..layout import STATE
from .model import LIBRARY_DIMENSIONS, LIBRARY_PROFILE, QUESTIONS, DeploymentModel, Value, library_dimensions, question, tree_language

PROFILE_WORDS = {"prod": "prod", "production": "prod", "staging": "staging", "stage": "staging",
                 "dev": "dev", "development": "dev", "qa": "qa", "test": "test", "local": "dev"}
_SKIP = {".git", "node_modules", ".venv", "venv", "__pycache__", STATE}
_DB_DEFAULTS = {"postgres": ("postgresql", "read_committed", "PostgreSQL default isolation"),
                "mysql": ("mysql", "repeatable_read", "MySQL InnoDB default isolation"),
                "sqlite": ("sqlite", "serializable", "SQLite default isolation")}
_ISO = {"read committed": "read_committed", "read_committed": "read_committed",
        "repeatable read": "repeatable_read", "repeatable_read": "repeatable_read",
        "serializable": "serializable", "read uncommitted": "read_uncommitted"}


def _profile(rel: Path) -> str | None:
    for part in rel.parts[:-1] + (rel.stem,):
        for word in re.split(r"[._-]", part.lower()):
            if word in PROFILE_WORDS:
                return PROFILE_WORDS[word]
    return None


_EXAMPLE_DIRS = {"example", "examples", "doc", "docs", "demo", "demos", "sample", "samples", "benchmark",
                 "benchmarks", "contrib"}
_TEST_DIRS = {"test", "tests", "testing"}


def _example_dir(root: Path, rel: Path) -> str | None:
    """The directory (relative path) that makes ``rel`` an example deployment, not this project's (module
    docstring, "An example deployment is not this project's"); None when it is not under one."""
    for k, part in enumerate(rel.parts[:-1]):
        low = part.lower()
        if low in _EXAMPLE_DIRS or re.split(r"[-_]", low)[-1] in _EXAMPLE_DIRS or (
                low in _TEST_DIRS and ((k and rel.parts[k - 1] == "src")
                                       or _holds_python(root.joinpath(*rel.parts[:k + 1])))):
            return "/".join(rel.parts[:k + 1])
    return None


def _holds_python(d: Path) -> bool:
    return any(not any(part in _SKIP for part in f.relative_to(d).parts) for f in d.rglob("*.py"))


# continuous-integration configuration: the environment the tests run in, never a deployment (a test job's
# APP_PG_DSN=postgresql://... must not propose a "default" profile with PostgreSQL read committed for a library that
# runs on whatever storage its user picks)
_CI_DIRS = {".github", ".gitlab", ".circleci", ".buildkite", ".woodpecker", ".forgejo", ".gitea", ".azure-pipelines",
            ".ci", "ci", ".travis", ".semaphore", ".drone", ".tekton"}
_CI_FILES = {".gitlab-ci.yml", ".gitlab-ci.yaml", ".travis.yml", ".travis.yaml", "azure-pipelines.yml",
             "azure-pipelines.yaml", "appveyor.yml", "appveyor.yaml", ".appveyor.yml", "bitbucket-pipelines.yml",
             ".drone.yml", ".drone.yaml", ".cirrus.yml", ".cirrus.yaml", "codecov.yml", ".codecov.yml",
             ".pre-commit-config.yaml", ".readthedocs.yaml", ".readthedocs.yml", "tox.yaml", "noxfile.yaml"}


def _ci_file(rel: Path) -> bool:
    """Is ``rel`` continuous-integration (or other tooling) configuration: a test environment, not a deployment?"""
    return rel.name.lower() in _CI_FILES or any(part.lower() in _CI_DIRS for part in rel.parts[:-1])


def _yaml_files(root: Path, *, examples: bool = False) -> list[Path]:
    """YAML files under ``root``: this project's (default), or with ``examples`` those of example deployments.
    CI configuration (``_ci_file``) is neither: ``_ci_yaml`` lists it, as noted, never deciding."""
    out = []
    for p in sorted(list(root.rglob("*.yaml")) + list(root.rglob("*.yml"))):
        rel = p.relative_to(root)
        if any(part in _SKIP for part in rel.parts) or (_example_dir(root, rel) is not None) != examples \
                or _ci_file(rel):
            continue
        out.append(p)
    return out


def _ci_yaml(root: Path) -> list[str]:
    """The CI files that state what would otherwise read as a deployment fact (a database URL, a compose service),
    as ``noted`` lists them: a test environment, not a deployment."""
    out = []
    for p in sorted(list(root.rglob("*.yaml")) + list(root.rglob("*.yml"))):
        rel = p.relative_to(root)
        if any(part in {".git", "node_modules", ".venv", "venv"} for part in rel.parts) or not _ci_file(rel):
            continue
        facts = _facts_from_file(p, rel.as_posix(), "\0")
        if facts:
            what = ", ".join(sorted({f"{d} {v}" for d, v, _ in facts}))
            out.append(f"{rel.as_posix()} (CI configuration: the test environment ({what}), not a deployment)")
    return out


def _walk_values(doc, path=()):
    if isinstance(doc, dict):
        for k, v in doc.items():
            yield from _walk_values(v, path + (str(k),))
    elif isinstance(doc, list):
        for i, v in enumerate(doc):
            yield from _walk_values(v, path + (str(i),))
    else:
        yield path, doc


def _server_flags(command) -> dict[str, str]:
    text = " ".join(command) if isinstance(command, list) else str(command or "")
    out = {}
    m = re.search(r"--workers[ =](\d+)|-w\s*(\d+)", text)
    if m:
        out["processes"] = m.group(1) or m.group(2)
    m = re.search(r"--threads[ =](\d+)", text)
    if m:
        out["threads"] = m.group(1)
    if re.search(r"\b(gunicorn|uvicorn)\b", text) and "processes" not in out:
        out["processes"] = "1"
    if re.search(r"\buvicorn\b|-k\s*uvicorn|--worker-class[ =]\S*(async|gevent|eventlet|uvicorn)", text):
        out["threads"] = out.get("threads", "async")
    return out


_CACHE_IMAGE = r"redis|memcached|valkey|keydb|dragonfly"      # Redis-compatible forks
_BROKER_IMAGE = r"rabbitmq|kafka|nats|redpanda|sqs"


def _backing_images(doc: dict) -> list[tuple[str, str]] | None:
    """A workload's (container, image) pairs when it has a container and every container's image names a
    database, cache or broker (the tests compose services use); None for any other workload."""
    cs = ((doc.get("spec") or {}).get("template") or {}).get("spec", {}).get("containers", []) or []
    out = [(str(c.get("name")), str(c.get("image", ""))) for c in cs if isinstance(c, dict)]
    if not out or len(out) != len(cs):
        return None
    if all(any(eng in image for eng in _DB_DEFAULTS) or re.search(_CACHE_IMAGE, image) or re.search(_BROKER_IMAGE, image)
           for _, image in out):
        return out
    return None


def _facts_from_file(path: Path, rel: str, service: str) -> list[tuple[str, str, str]]:
    """(dimension, value, source) facts one file states."""
    facts: list[tuple[str, str, str]] = []
    try:
        docs = [d for d in yaml.safe_load_all(path.read_text()) if d is not None]
    except yaml.YAMLError:
        return facts
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        kind = doc.get("kind")
        backing = _backing_images(doc) if kind in ("Deployment", "StatefulSet") else None
        if backing is not None:        # a workload that runs only a database, cache or broker is not the service
            name = (doc.get("metadata") or {}).get("name")
            for cname, image in backing:
                where = f"{rel}#{kind} {name} container {cname}.image"
                for eng in _DB_DEFAULTS:
                    if eng in image:
                        facts.append(("db_engine", _DB_DEFAULTS[eng][0], where))
                if re.search(_CACHE_IMAGE, image):
                    facts.append(("cache", "present", where))
                if re.search(_BROKER_IMAGE, image):
                    facts.append(("messaging", "present", where))
        elif kind in ("Deployment", "StatefulSet"):
            spec = doc.get("spec") or {}
            facts.append(("instances", str(spec.get("replicas", 1)), f"{rel}#{kind}.spec.replicas"))
            facts.append(("failure", "pod-kill at any point, restart", f"{rel}#{kind} (Kubernetes restarts pods)"))
            strategy = (spec.get("strategy") or {}).get("type", "RollingUpdate")
            facts.append(("rollout", "rolling: two versions live" if strategy == "RollingUpdate" else "recreate",
                          f"{rel}#{kind}.spec.strategy ({'default' if 'strategy' not in spec else 'stated'})"))
            for c in (spec.get("template") or {}).get("spec", {}).get("containers", []) or []:
                for dim, v in _server_flags((c.get("command") or []) + (c.get("args") or [])).items():
                    facts.append((dim, v, f"{rel}#container {c.get('name')} command"))
        elif kind == "HorizontalPodAutoscaler":
            spec = doc.get("spec") or {}
            lo, hi = spec.get("minReplicas", 1), spec.get("maxReplicas")
            if hi:
                facts.append(("instances", f"{lo}-{hi}", f"{rel}#HorizontalPodAutoscaler min/maxReplicas"))
        elif isinstance(doc.get("services"), dict):
            for name, svc in sorted(doc["services"].items()):
                if not isinstance(svc, dict):
                    continue
                image = str(svc.get("image", ""))
                for eng in _DB_DEFAULTS:
                    if eng in image:
                        facts.append(("db_engine", _DB_DEFAULTS[eng][0], f"{rel}#services.{name}.image"))
                if re.search(_CACHE_IMAGE, image):
                    facts.append(("cache", "present", f"{rel}#services.{name}.image"))
                if re.search(_BROKER_IMAGE, image):
                    facts.append(("messaging", "present", f"{rel}#services.{name}.image"))
                if name == service or service in image:
                    reps = (svc.get("deploy") or {}).get("replicas", svc.get("scale", 1))
                    facts.append(("instances", str(reps), f"{rel}#services.{name}.deploy.replicas"
                                  + (" (absent: compose runs one)" if reps == 1 else "")))
                    facts.append(("failure", "process restart", f"{rel}#services.{name} (compose)"))
                    for dim, v in _server_flags(svc.get("command")).items():
                        facts.append((dim, v, f"{rel}#services.{name}.command"))
        for keypath, value in _walk_values(doc):
            key = keypath[-1].lower() if keypath else ""
            sval = str(value)
            if (key == "python_gil" or sval.replace(" ", "").upper() == "PYTHON_GIL=0") and \
                    sval.split("=")[-1].strip() == "0":
                facts.append(("python_runtime", "cpython-free-threaded", f"{rel}#{'.'.join(keypath)} (PYTHON_GIL=0)"))
            if key == "value" and str(value).strip() == "0" and len(keypath) > 1:
                parent = _at(doc, keypath[:-1])
                if isinstance(parent, dict) and parent.get("name") == "PYTHON_GIL":
                    facts.append(("python_runtime", "cpython-free-threaded",
                                  f"{rel}#{'.'.join(keypath[:-1])} (env PYTHON_GIL=0)"))
            if key in ("isolation_level", "default_transaction_isolation", "transaction_isolation") \
                    and sval.lower().replace("-", " ") in _ISO:
                facts.append(("db_isolation", _ISO[sval.lower().replace("-", " ")], f"{rel}#{'.'.join(keypath)}"))
            if key in ("read_replicas", "use_replicas", "replica_reads"):
                facts.append(("db_replica_reads", "yes" if value is True else ("no" if value is False else sval),
                              f"{rel}#{'.'.join(keypath)}"))
            m = re.match(r"(postgres(?:ql)?|mysql|sqlite)(\+\w+)?://", sval)
            if m:
                eng = "postgres" if m.group(1).startswith("postgres") else m.group(1)
                facts.append(("db_engine", _DB_DEFAULTS[eng][0], f"{rel}#{'.'.join(keypath)}"))
    return facts


def _at(doc, keypath):
    for k in keypath:
        doc = doc[int(k)] if isinstance(doc, list) else doc[k]
    return doc


_FROM = re.compile(r"^\s*FROM\s+(?:--\S+\s+)*(\S+)", re.M | re.I)
_ENV_GIL = re.compile(r"^\s*ENV\s+.*\bPYTHON_GIL[= ]\s*0\b", re.M | re.I)


def _runtime_of(text: str) -> str | None:
    """The runtime a base image or a version string names, or None when it names no Python."""
    t = text.lower().rsplit("/", 1)[-1]
    if t.startswith("pypy") or re.match(r"pypy", t):
        return "pypy"
    if t.startswith("python:"):                  # the official CPython image; a 't' tag is free-threaded
        return "cpython-free-threaded" if re.search(r"\b\d+\.\d+t\b", t) else "cpython-gil"
    m = re.match(r"python-?(\d+\.\d+)(t?)\b", t) or re.match(r"(\d+\.\d+)(?:\.\d+)?(t?)$", t)
    if m:
        return "cpython-free-threaded" if m.group(2) == "t" else "cpython-gil"
    return None


_RUNTIME_FILES = ("Dockerfile", "*.Dockerfile", "Dockerfile.*", "Containerfile", ".python-version")


def _runtime_files(root: Path, *, examples: bool = False) -> list[Path]:
    """Runtime files under ``root``: this project's (default), or with ``examples`` those of example deployments."""
    files = {p for pat in _RUNTIME_FILES for p in root.rglob(pat)}
    return sorted(f for f in files if f.is_file() and not any(part in _SKIP for part in f.relative_to(root).parts)
                  and (_example_dir(root, f.relative_to(root)) is not None) == examples
                  and not _ci_file(f.relative_to(root)))     # a CI image runs the tests, not the program


def _deployment_yaml(f: Path, root: Path) -> bool:
    """Does a YAML file define a deployment (a Kubernetes workload or autoscaler, compose services) or state a
    deployment fact, for any service?"""
    if _facts_from_file(f, f.relative_to(root).as_posix(), "\0"):
        return True
    try:
        docs = [d for d in yaml.safe_load_all(f.read_text()) if isinstance(d, dict)]
    except (yaml.YAMLError, OSError, UnicodeDecodeError):
        return False
    return any(d.get("kind") in ("Deployment", "StatefulSet", "HorizontalPodAutoscaler")
               or isinstance(d.get("services"), dict) for d in docs)


def _example_deployments(root: Path) -> list[str]:
    """The example deployments' files, as ``noted`` lists them: YAML stating a deployment fact, runtime files and
    Procfiles under an example, docs, test-suite ... directory (module docstring)."""
    files = [f for f in _yaml_files(root, examples=True) if _deployment_yaml(f, root)]
    files += _runtime_files(root, examples=True)
    files += [f for f in root.rglob("Procfile") if f.is_file()
              and not any(part in _SKIP for part in f.relative_to(root).parts)
              and _example_dir(root, f.relative_to(root)) is not None]
    out = []
    for f in sorted(set(files)):
        rel = f.relative_to(root)
        out.append(f"{rel.as_posix()} (example deployment under {_example_dir(root, rel)}/, not this project's)")
    return out


def searched(root: str | Path) -> str:
    """What ``propose`` reads, in words a person can check."""
    root = Path(root).resolve()
    ys, rs = _yaml_files(root), _runtime_files(root)
    return (f"{len(ys)} YAML file(s) (Kubernetes Deployment/StatefulSet/HorizontalPodAutoscaler manifests, "
            f"docker-compose services, configuration keys) and {len(rs)} runtime file(s) "
            f"({', '.join(_RUNTIME_FILES)}) under {root.name}/, skipping {', '.join(sorted(_SKIP))} and not "
            f"reading as this project's the files under example, docs, demo, sample, benchmark, contrib or "
            f"test-suite directories, nor CI configuration (.github/, .gitlab-ci.yml, .travis.yml ...: a test "
            f"environment)")


def no_deployment(root: str | Path, service: str) -> dict:
    """The explicit result when ``propose`` finds nothing: no profiles, why, and the library questions
    (profile ``library``) for the caller to ask the person by elicitation."""
    lib = library_reading(root)
    noted = lib["noted"] if lib else _example_deployments(Path(root).resolve()) + _ci_yaml(Path(root).resolve())
    if lib and noted:
        extra = (f"; the repository is a library ({lib['why']}), so {'; '.join(noted)} "
                 f"{'is' if len(noted) == 1 else 'are'} noted, not deciding")
    elif noted:
        extra = f"; {'; '.join(noted)} {'is' if len(noted) == 1 else 'are'} noted, not deciding"
    else:
        extra = ""
    return {"profiles": [],
            "note": f"no deployment configuration found: searched {searched(root)}, and none states a "
                    f"deployment fact for {service}{extra}; treat it as a library or ask the person how it is "
                    f"deployed",
            "noted": noted,
            "questions": [{"profile": LIBRARY_PROFILE, "dimension": d, "question": question(d, root)}
                          for d in library_dimensions(root)]}


def _runtime_facts(root: Path) -> list[tuple[str | None, tuple[str, str, str]]]:
    """(profile, fact) for each explicit statement of the Python runtime (module docstring)."""
    out = []
    files = _runtime_files(root)
    for f in sorted(set(files)):
        rel = f.relative_to(root)
        if any(part in _SKIP for part in rel.parts) or not f.is_file():
            continue
        try:
            text = f.read_text()
        except (OSError, UnicodeDecodeError):
            continue
        prof = _profile(rel)
        if f.name == ".python-version":
            first = next((l.strip() for l in text.splitlines() if l.strip() and not l.startswith("#")), "")
            rt = _runtime_of(first)
            if rt:
                out.append((prof, ("python_runtime", rt, f"{rel.as_posix()} ({first})")))
            continue
        images = _FROM.findall(text)
        if images:
            rt = _runtime_of(images[-1])          # the final stage is what runs
            if rt:
                out.append((prof, ("python_runtime", rt, f"{rel.as_posix()}#FROM {images[-1]}")))
        if _ENV_GIL.search(text):
            out.append((prof, ("python_runtime", "cpython-free-threaded", f"{rel.as_posix()}#ENV PYTHON_GIL=0")))
    return out


_CMD_SOURCE = " (Dockerfile CMD)"


def _cmd_facts(root: Path) -> list[tuple[str | None, tuple[str, str, str]]]:
    """Server flags (``--workers``, ``--threads``) from the final stage's ENTRYPOINT/CMD of each runtime
    Dockerfile. A compose or Kubernetes command for the service outranks them (``propose``)."""
    out = []
    for f in sorted(set(_runtime_files(root))):
        rel = f.relative_to(root)
        if f.name == ".python-version" or any(part in _SKIP for part in rel.parts) or not f.is_file():
            continue
        try:
            text = f.read_text()
        except (OSError, UnicodeDecodeError):
            continue
        stages = re.split(r"(?im)^\s*FROM\s", text)
        final = stages[-1] if len(stages) > 1 else text
        found = {}
        for m in _INSTR.finditer(final):
            found[m.group(1).upper()] = m.group(2)
        command = " ".join(x for x in (found.get("ENTRYPOINT"), found.get("CMD")) if x)
        if not _SERVER.search(command):
            continue
        words = [w for x in (found.get("ENTRYPOINT"), found.get("CMD")) if x for w in _command_words(x)]
        for dim, v in _server_flags(words).items():
            out.append((_profile(rel), (dim, v, f"{rel.as_posix()}#{'ENTRYPOINT' if found.get('ENTRYPOINT') else 'CMD'}"
                                                 f"{_CMD_SOURCE}")))
    return out


# -- a library's development artefacts (module docstring, "A library's Dockerfile does not make it a service")

_SCRIPT_GROUPS = {"console_scripts", "gui_scripts"}
_SERVER = re.compile(r"\b(gunicorn|uvicorn|hypercorn|daphne|waitress(?:-serve)?|uwsgi|celery|runserver|"
                     r"http\.server)\b|\bflask\s+run\b", re.I)
_DEV_TOOLS = {"pytest", "py.test", "tox", "nox", "make", "sh", "bash", "ash", "zsh", "ipython", "jupyter",
              "coverage", "flake8", "pylint", "mypy", "python", "python3", "python2"}
_DEV_PATH = {"dev", "development", "test", "tests", "testing", "ci", "local"}
_INSTR = re.compile(r"^\s*(ENTRYPOINT|CMD|EXPOSE)\b\s*(.*)$", re.I | re.M)


def _entry_points(root: Path, targets: dict[str, str] | None = None) -> tuple[bool, set[str] | None, set[str],
                                                                               list[str]]:
    """``(has_metadata, groups, script names, files)`` from the clone root's package metadata; ``groups`` is
    None when an ``entry_points`` is present and cannot be read literally. ``targets``, when given, receives each
    console/gui script's ``module:function`` target by script name."""
    groups: set[str] | None = set()
    scripts: set[str] = set()
    files: list[str] = []

    def ini(text: str) -> None:
        nonlocal groups
        cp = configparser.ConfigParser(interpolation=None, delimiters=("=",))
        try:
            cp.read_string(text)
        except configparser.Error:
            groups = None
            return
        for g in cp.sections():
            lines(g, [f"{k} = {v}" for k, v in cp[g].items()])

    def lines(group: str, value) -> None:
        if groups is None:
            return
        groups.add(group)
        items = value if isinstance(value, (list, tuple)) else str(value).splitlines()
        for it in items:
            name, _, target = str(it).partition("=")
            name = name.strip()
            if group in _SCRIPT_GROUPS and name:
                scripts.add(name)
                if targets is not None and target.strip():
                    targets.setdefault(name, target.strip())

    sp = root / "setup.py"
    if sp.is_file():
        files.append("setup.py")
        try:
            tree = ast.parse(sp.read_text(errors="replace"))
        except (SyntaxError, ValueError):
            tree = None
        consts = {}
        if tree is not None:
            for n in tree.body:
                if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                    consts[n.targets[0].id] = n.value
            for n in ast.walk(tree):
                if not (isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) == "setup"):
                    continue
                for k in n.keywords:
                    if k.arg != "entry_points":
                        continue
                    v = consts.get(k.value.id, k.value) if isinstance(k.value, ast.Name) else k.value
                    try:
                        lit = ast.literal_eval(v)
                    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
                        groups = None
                        continue
                    if isinstance(lit, str):
                        ini(lit)
                    elif isinstance(lit, dict):
                        for g, val in lit.items():
                            lines(str(g), val)
                    else:
                        groups = None
    sc = root / "setup.cfg"
    if sc.is_file():
        files.append("setup.cfg")
        cp = configparser.ConfigParser(interpolation=None)
        try:
            cp.read_string(sc.read_text(errors="replace"))
            if cp.has_section("options.entry_points"):
                for g, val in cp["options.entry_points"].items():
                    lines(g, val)
        except configparser.Error:
            groups = None
    pp = root / "pyproject.toml"
    if pp.is_file():
        import tomllib
        try:
            data = tomllib.loads(pp.read_text(errors="replace"))
        except (tomllib.TOMLDecodeError, ValueError):
            data = None
            groups = None
        if data is not None and (data.get("project") or (data.get("tool") or {}).get("poetry")
                                 or (data.get("build-system"))):
            files.append("pyproject.toml")
            proj = data.get("project") or {}
            poetry = (data.get("tool") or {}).get("poetry") or {}
            for g, key in (("console_scripts", "scripts"), ("gui_scripts", "gui-scripts")):
                if isinstance(proj.get(key), dict):
                    lines(g, [_script_item(k, v) for k, v in proj[key].items()])
            if isinstance(poetry.get("scripts"), dict):
                lines("console_scripts", [_script_item(k, v) for k, v in poetry["scripts"].items()])
            for src in (proj.get("entry-points"), poetry.get("plugins")):
                if isinstance(src, dict):
                    for g, val in src.items():
                        lines(g, list(val) if isinstance(val, dict) else val)
    return bool(files), groups, scripts, files


def _script_item(name, value) -> str:
    """``name = target`` for a pyproject script (a string, or Poetry's ``{callable = "..."}``); the bare name when
    the target cannot be read."""
    if isinstance(value, dict):
        value = value.get("callable") or value.get("reference")
    return f"{name} = {value}" if isinstance(value, str) else str(name)


def _packages(root: Path) -> set[str]:
    out = {p.parent.name for p in root.glob("*/__init__.py")} | {p.parent.name for p in root.glob("src/*/__init__.py")}
    return out


def _command_words(arg: str) -> list[str]:
    arg = arg.strip()
    if arg.startswith("["):
        try:
            v = json.loads(arg)
            return [str(x) for x in v] if isinstance(v, list) else []
        except ValueError:
            pass
    try:
        return shlex.split(arg)
    except ValueError:
        return arg.split()


def _dockerfile_role(rel: Path, text: str, scripts: set[str], packages: set[str]) -> str | None:
    """Why a Dockerfile is a development artefact of a library, or None when it may run a service."""
    stages = re.split(r"(?im)^\s*FROM\s", text)
    final = stages[-1] if len(stages) > 1 else text
    found = {"ENTRYPOINT": None, "CMD": None, "EXPOSE": None}
    for m in _INSTR.finditer(final):
        found[m.group(1).upper()] = m.group(2)
    command = found["ENTRYPOINT"] if found["ENTRYPOINT"] is not None else found["CMD"]
    if _SERVER.search(" ".join(x for x in (found["ENTRYPOINT"], found["CMD"]) if x)):
        return None
    if any(w in _DEV_PATH for part in rel.parts for w in re.split(r"[._-]", part.lower())):
        return f"a development/test image ({rel.as_posix()} names it)"
    if command is None:
        # an image that exposes ports but runs nothing (no ENTRYPOINT or CMD) is a
        # packaging or base image, not a deployed service: noted, not deciding.
        if found["EXPOSE"] is not None:
            return "exposes ports but runs nothing (no ENTRYPOINT or CMD): a packaging or base image"
        return "no ENTRYPOINT or CMD: a build or development image"
    if found["EXPOSE"] is not None:
        return None
    words = _command_words(command)
    if not words:
        return "no ENTRYPOINT or CMD: a build or development image"
    exe = words[0].rsplit("/", 1)[-1]
    if re.fullmatch(r"python[\d.]*", exe) and len(words) >= 3 and words[1] == "-m":
        mod = words[2].split(".")[0]
        if mod in packages or mod in scripts:
            return f"its command is the package's own CLI (python -m {words[2]})"
        if mod in ("pytest", "tox", "nox", "unittest", "coverage"):
            return f"a test/development image (python -m {words[2]})"
        return None
    if exe in scripts:
        return f"its command is the package's own console script `{exe}`"
    if exe in _DEV_TOOLS or re.fullmatch(r"python[\d.]*", exe):
        if re.fullmatch(r"python[\d.]*", exe) and len(words) > 1 and not words[1].startswith("-"):
            return None                                   # python app.py: a program of unknown role
        return f"a test/development image (runs `{' '.join(words)[:60]}`)"
    return None


def library_reading(root: str | Path) -> dict | None:
    """``{"why": ..., "noted": [...]}`` when the repository is a library whose runtime files are development
    artefacts (module docstring, "A library's Dockerfile does not make it a service"); None otherwise. A Java tree
    is read from its build files instead (``deploy/java_build.java_library_reading``), as is a Go tree from its
    go.mod files (``deploy/go_build.go_library_reading``)."""
    root = Path(root).resolve()
    procfile = any(f.name == "Procfile" and not any(part in _SKIP for part in f.relative_to(root).parts)
                   and _example_dir(root, f.relative_to(root)) is None for f in root.rglob("Procfile"))
    if tree_language(root) == "java":
        from .java_build import java_library_reading
        from .java_build import spring_facts, spring_files
        fact = any(_facts_from_file(f, f.relative_to(root).as_posix(), "\0") for f in _yaml_files(root)) or \
            any(spring_facts(f, f.relative_to(root).as_posix())
                for f in spring_files(root, skip=_SKIP, example_dir=_example_dir))
        return java_library_reading(root, skip=_SKIP, example_dir=_example_dir, deployment_fact=fact,
                                    procfile=procfile, noted_extra=_example_deployments(root) + _ci_yaml(root))
    if tree_language(root) == "go":                    # go.mod modules, no main package
        from .go_build import go_library_reading
        fact = any(_facts_from_file(f, f.relative_to(root).as_posix(), "\0") for f in _yaml_files(root))
        return go_library_reading(root, skip=_SKIP, example_dir=_example_dir, deployment_fact=fact,
                                  procfile=procfile, noted_extra=_example_deployments(root) + _ci_yaml(root))
    if tree_language(root) == "node":                  # package.json packages, no listener
        from .node_build import node_library_reading
        fact = any(_facts_from_file(f, f.relative_to(root).as_posix(), "\0") for f in _yaml_files(root))
        return node_library_reading(root, skip=_SKIP, example_dir=_example_dir, deployment_fact=fact,
                                    procfile=procfile, noted_extra=_example_deployments(root) + _ci_yaml(root))
    if procfile:
        return None
    for f in _yaml_files(root):
        if _facts_from_file(f, f.relative_to(root).as_posix(), "\0"):
            return None
    has_meta, groups, scripts, meta_files = _entry_points(root)
    if not has_meta or groups is None or groups - _SCRIPT_GROUPS:
        return None
    packages = _packages(root)
    noted = []
    for f in _runtime_files(root):
        rel = f.relative_to(root)
        if f.name == ".python-version":
            noted.append(f"{rel.as_posix()} (an interpreter pin for development)")
            continue
        try:
            text = f.read_text(errors="replace")
        except OSError:
            return None
        role = _dockerfile_role(rel, text, scripts, packages)
        if role is None:
            return None
        images = _FROM.findall(text)
        noted.append(f"{rel.as_posix()} ({'FROM ' + images[-1] + ', ' if images else ''}{role})")
    noted += _example_deployments(root) + _ci_yaml(root)
    scripts_part = f"console scripts only ({', '.join(sorted(scripts))})" if scripts else "no entry points"
    return {"why": f"package metadata in {', '.join(meta_files)} with {scripts_part}; no compose, Kubernetes or "
                   f"Procfile service definition", "noted": noted}


# -- a server with a command-line entry point (module docstring, "A server with a command-line entry point")

SERVER_PROFILE = "server"
# a listening socket: bind + listen on one object's methods, or one call that opens a listening server
_SERVER_CALLS = {"create_server", "start_server", "start_unix_server", "create_unix_server", "make_server",
                 "run_app", "HTTPServer", "ThreadingHTTPServer", "TCPServer", "ThreadingTCPServer", "ForkingTCPServer",
                 "UDPServer", "ThreadingUDPServer", "ForkingUDPServer", "UnixStreamServer",
                 "ThreadingUnixStreamServer", "WSGIServer"}
# what keeps the process serving: an event-loop runner, or an I/O wait inside a while loop
_RUNNERS = {"serve_forever", "run_forever", "run_until_complete"}
_IO_WAITS = {"select", "poll", "accept", "epoll", "kqueue", "control", "handle_request"}
_WORKERS = re.compile(r"(^|\.)(fork|forkpty|posix_spawn\w*|spawnv\w*|spawnl\w*|Process|ProcessPoolExecutor|"
                      r"ForkingTCPServer|ForkingUDPServer|ForkingMixIn)$|(^|\.)multiprocessing\.(\w+\.)?Pool$|"
                      r"(^|\.)(mp|multiprocessing)\.\w*Pool$")
_THREADS = re.compile(r"(^|\.)(Thread|ThreadPoolExecutor|start_new_thread|ThreadingMixIn|ThreadingTCPServer|"
                      r"ThreadingUDPServer|ThreadingHTTPServer|ThreadingUnixStreamServer|Timer)$")
_ASYNC = re.compile(r"(^|\.)(asyncio\.run|run_until_complete|run_forever|start_server|create_server)$")


def _call_name(c: ast.Call) -> str:
    try:
        return ast.unparse(c.func)
    except Exception:                                # noqa: BLE001 - an odd node names nothing
        return ""


def _short(name: str) -> str:
    return name.rsplit(".", 1)[-1].split("(", 1)[0]


def _package_files(root: Path) -> list[tuple[str, Path]]:
    """``(dotted module, file)`` for the program's own package modules: tests, examples and skipped directories
    left out."""
    from ..index.python import is_test_module
    out = []
    for base in (root, root / "src"):
        for pkg in sorted({p.parent.name for p in base.glob("*/__init__.py")}):
            for f in sorted((base / pkg).rglob("*.py")):
                rel = f.relative_to(base)
                if any(part in _SKIP or part.lower() in _TEST_DIRS for part in rel.parts[:-1]) \
                        or _example_dir(base, rel) is not None or is_test_module(f):
                    continue
                parts = list(rel.with_suffix("").parts)
                if parts[-1] == "__init__":
                    parts.pop()
                out.append((".".join(parts), f))
    return out


def server_reading(root: str | Path) -> dict | None:
    """``{"entries", "listen", "loop", "workers", "threads", "evidence", "library"}`` when the repository's own
    command-line entry point (a ``console_scripts`` / ``[project.scripts]`` / Poetry script, or a package's
    ``__main__.py``) reaches code that opens a listening socket and runs a serving loop: a server, not (only) a
    library. None otherwise. Reachability is by called name over the package's own functions (a call ``x.f()``
    reaches every package function or method named ``f``; a call of a class reaches its ``__init__``), an
    over-approximation: what it finds is evidence, each item with its file and line, never proof."""
    root = Path(root).resolve()
    targets: dict[str, str] = {}
    _entry_points(root, targets)
    files = _package_files(root)
    if not files:
        return None
    trees: dict[str, tuple[Path, ast.Module]] = {}
    for mod, f in files:
        try:
            trees[mod] = (f, parse_quiet(f.read_text(errors="replace")))
        except (SyntaxError, ValueError, OSError):
            continue
    by_name: dict[str, list[tuple[str, ast.AST]]] = {}
    for mod, (f, tree) in trees.items():
        for n in ast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                by_name.setdefault(n.name, []).append((mod, n))
            elif isinstance(n, ast.ClassDef):
                for m in n.body:
                    if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and \
                            m.name in ("__init__", "__new__", "__post_init__"):
                        by_name.setdefault(n.name, []).append((mod, m))
    seeds: list[tuple[str, ast.AST]] = []
    entries: list[str] = []
    for name, target in sorted(targets.items()):
        mod, _, fn = target.partition(":")
        mod, fn = mod.strip(), fn.strip().split()[0] if fn.strip() else ""
        if mod not in trees or not fn:
            continue
        hits = [n for n in ast.walk(trees[mod][1]) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                and n.name == fn.rsplit(".", 1)[-1]]
        if hits:
            seeds += [(mod, h) for h in hits]
            entries.append(f"console script `{name} = {target}` ({_rel(root, trees[mod][0])}:{hits[0].lineno})")
    for mod, (f, tree) in sorted(trees.items()):
        if f.name == "__main__.py":
            body = ast.Module(body=[st for st in tree.body if not isinstance(
                st, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))], type_ignores=[])
            seeds.append((mod, body))
            entries.append(f"`python -m {mod.rsplit('.', 1)[0]}` ({_rel(root, f)})")
    if not seeds:
        return None
    seen: set[int] = set()
    todo = list(seeds)
    reached: list[tuple[str, ast.AST]] = []
    while todo:
        mod, node = todo.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        reached.append((mod, node))
        for c in ast.walk(node):
            if isinstance(c, ast.Call):
                todo += by_name.get(_short(_call_name(c)), [])

    def where(mod: str, line: int) -> str:
        return f"{_rel(root, trees[mod][0])}:{line}"

    # the functions that wait for I/O, themselves or through a call: a while loop calling one is a serving loop
    calls_of = {id(node): {_short(_call_name(c)) for c in ast.walk(node) if isinstance(c, ast.Call)}
                for _, node in reached}
    wait_fns: set[str] = set()
    while True:
        more = {node.name for _, node in reached if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name not in wait_fns and calls_of[id(node)] & (_IO_WAITS | wait_fns)}
        if not more:
            break
        wait_fns |= more
    binds, listens, servers, runners, loops, workers, threads, asyncs = ([] for _ in range(8))
    paired: list[str] = []                   # bind and listen in one function: the listening socket itself
    for mod, node in reached:
        fb = fl = None
        for c in ast.walk(node):
            if isinstance(c, ast.While) and any(
                    isinstance(x, ast.Call) and (_short(_call_name(x)) in _IO_WAITS
                                                 or _short(_call_name(x)) in wait_fns) for x in ast.walk(c)):
                waited = next(_call_name(x) for x in ast.walk(c) if isinstance(x, ast.Call) and (
                    _short(_call_name(x)) in _IO_WAITS or _short(_call_name(x)) in wait_fns))
                loops.append(f"a while loop at {where(mod, c.lineno)} calling {waited}()")
            if not isinstance(c, ast.Call):
                continue
            name = _call_name(c)
            short = _short(name)
            at = f"{name}() at {where(mod, c.lineno)}"
            if isinstance(c.func, ast.Attribute) and short == "bind":
                binds.append(at)
                fb = fb or at
            elif isinstance(c.func, ast.Attribute) and short == "listen":
                listens.append(at)
                fl = fl or at
            if short in _SERVER_CALLS and short not in by_name:
                servers.append(at)
            if short in _RUNNERS or name == "asyncio.run":
                runners.append(at)
            if _WORKERS.search(name) and short not in by_name:
                workers.append(at)
            if _THREADS.search(name) and short not in by_name:
                threads.append(at)
            if _ASYNC.search(name):
                asyncs.append(at)
        if fb and fl:
            paired.append(f"{fb} and {fl}")
    listen = servers + (paired or ([f"{binds[0]} and {listens[0]}"] if binds and listens else []))
    loop = runners + loops
    if not listen or not loop:
        return None
    evidence = ([f"entry point: {e}" for e in entries] + [f"listening socket: {x}" for x in sorted(set(listen))[:3]]
                + [f"serving loop: {x}" for x in sorted(set(loop))[:3]])
    return {"entries": entries, "listen": sorted(set(listen)), "loop": sorted(set(loop)),
            "workers": sorted(set(workers)), "threads": sorted(set(threads)), "async": sorted(set(asyncs)),
            "evidence": evidence, "library": library_option(root)}


def _rel(root: Path, f: Path) -> str:
    try:
        return f.relative_to(root).as_posix()
    except ValueError:
        return f.as_posix()


def library_option(root: str | Path) -> str | None:
    """Why the package is also importable as a library (its ``__init__.py`` exports names, or its README/docs show
    ``import <pkg>`` / ``from <pkg> ...``), or None when nothing says so."""
    root = Path(root).resolve()
    pkgs = sorted(_packages(root))
    for pkg in pkgs:
        for init in (root / pkg / "__init__.py", root / "src" / pkg / "__init__.py"):
            if not init.is_file():
                continue
            try:
                tree = parse_quiet(init.read_text(errors="replace"))
            except (SyntaxError, ValueError):
                continue
            for st in tree.body:
                if isinstance(st, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__all__"
                                                      for t in st.targets):
                    return f"{_rel(root, init)}:{st.lineno} declares __all__"
                if isinstance(st, ast.ImportFrom) and st.level >= 1 and any(
                        not a.name.startswith("_") for a in st.names):
                    return f"{_rel(root, init)}:{st.lineno} re-exports names (from .{st.module or ''} import ...)"
                if isinstance(st, (ast.FunctionDef, ast.ClassDef)) and not st.name.startswith("_"):
                    return f"{_rel(root, init)}:{st.lineno} defines {st.name}"
    docs = sorted(root.glob("README*")) + sorted((root / "docs").rglob("*.rst")) + sorted((root / "docs").rglob(
        "*.md")) + sorted((root / "doc").rglob("*.rst"))
    for d in docs:
        try:
            text = d.read_text(errors="replace")
        except OSError:
            continue
        for k, line in enumerate(text.splitlines(), 1):
            for pkg in pkgs:
                if re.match(rf"\s*(>>>\s*)?(from\s+{re.escape(pkg)}(\.\w+)*\s+import\b|import\s+{re.escape(pkg)}\b)",
                            line):
                    return f"{_rel(root, d)}:{k} shows `{line.strip()[:80]}`"
    return None


def server_model(service: str, srv: dict, index: CodeIndex | None = None) -> DeploymentModel:
    """The ``server`` profile's proposed model from :func:`server_reading`: one instance, one process unless the
    reachable code forks or spawns workers, threads from what it starts; every other dimension stays a question
    (or not applicable when the code says so)."""
    m = DeploymentModel(service, SERVER_PROFILE)
    entry = srv["entries"][0]
    if index is not None:
        _apply_code_facts(m, index)
        if not index.of("sql-read") and not index.of("sql-write"):
            for d in ("db_engine", "db_isolation"):
                if m.values[d].status == "unknown":
                    m.values[d] = Value("", "no SQL in the code index", "not-applicable")
    m.values["instances"] = Value("1", f"{entry} starts one server process ({srv['listen'][0]}); no compose, "
                                       f"Kubernetes or Procfile definition runs more copies", "inferred")
    if srv["workers"]:
        m.values["processes"] = Value("", f"the code reachable from the entry point may fork or spawn worker "
                                          f"processes ({'; '.join(srv['workers'][:3])}): how many run is a question",
                                      "unknown")
    else:
        m.values["processes"] = Value("1", f"no fork or process spawn reachable from {entry} (os.fork, "
                                           f"multiprocessing, ProcessPoolExecutor): a single process", "inferred")
    if srv["threads"]:
        m.values["threads"] = Value("", f"the code reachable from the entry point starts threads "
                                        f"({'; '.join(srv['threads'][:3])}): how many at once is a question",
                                    "unknown")
    elif srv["async"]:
        m.values["threads"] = Value("async", f"an asyncio event loop ({srv['async'][0]}) and no thread start "
                                             f"reachable from the entry point", "inferred")
    else:
        m.values["threads"] = Value("1", f"no thread start reachable from {entry}: one thread runs the serving "
                                         f"loop ({srv['loop'][0]})", "inferred")
    return m


def propose(root: str | Path, service: str, *, index: CodeIndex | None = None) -> dict[str, DeploymentModel]:
    """One proposed model per profile found (``default`` when no file names a profile); ``server`` for a server
    with a command-line entry point and no deployment files (``server_reading``); nothing for a library whose only
    runtime files are development artefacts (module docstring)."""
    root = Path(root).resolve()
    per_profile: dict[str | None, list[tuple[str, str, str]]] = {}
    for f in _yaml_files(root):
        rel = f.relative_to(root)
        per_profile.setdefault(_profile(rel), []).extend(_facts_from_file(f, rel.as_posix(), service))
    if tree_language(root) == "java":                  # Spring configuration
        from .java_build import spring_facts, spring_files
        for f in spring_files(root, skip=_SKIP, example_dir=_example_dir):
            rel = f.relative_to(root)
            per_profile.setdefault(_profile(rel), []).extend(spring_facts(f, rel.as_posix()))
    if not any(per_profile.values()):
        lib = library_reading(root)
        if lib is not None or not _runtime_facts(root):
            # a server with a command-line entry point and no deployment files proposes a ``server`` profile
            # a library proposes nothing
            if tree_language(root) == "java":            # a Java entry point reaching a listening call
                from .java_build import java_server_model, java_server_reading
                jsrv = java_server_reading(root, skip=_SKIP, example_dir=_example_dir)
                if jsrv is not None:
                    return {SERVER_PROFILE: java_server_model(service, jsrv)}
                srv = None
            elif tree_language(root) == "go":           # a Go entry point reaching a listening call
                from .go_build import go_server_model, go_server_reading
                gsrv = go_server_reading(root, skip=_SKIP, example_dir=_example_dir)
                if gsrv is not None:
                    return {SERVER_PROFILE: go_server_model(service, gsrv)}
                srv = None
            elif tree_language(root) == "node":         # a Node entry file reaching a listening call
                from .node_build import node_server_model, node_server_reading
                nsrv = node_server_reading(root, skip=_SKIP, example_dir=_example_dir)
                if nsrv is not None:
                    return {SERVER_PROFILE: node_server_model(service, nsrv)}
                srv = None
            else:
                srv = server_reading(root)
            if srv is not None:
                return {SERVER_PROFILE: server_model(service, srv, index)}
        if lib is not None:
            return {}                 # a library: its Dockerfile is noted by ``no_deployment``, not deciding
    if tree_language(root) == "java":                  # the JVM, not a Python image
        from .java_build import java_runtime_facts
        runtime = java_runtime_facts(root, skip=_SKIP, example_dir=_example_dir, profile=_profile)
    elif tree_language(root) == "go":                 # the Go toolchain, not a Python image
        from .go_build import go_runtime_facts
        runtime = go_runtime_facts(root, skip=_SKIP, example_dir=_example_dir, profile=_profile)
    elif tree_language(root) == "node":               # the Node.js runtime, not a Python image
        from .node_build import node_runtime_facts
        runtime = node_runtime_facts(root, skip=_SKIP, example_dir=_example_dir, profile=_profile)
    else:
        runtime = _runtime_facts(root) + _cmd_facts(root)
    for prof, fact in runtime:
        per_profile.setdefault(prof, []).append(fact)
    if not any(per_profile.values()):
        # no file states a single deployment fact (a library, or configuration kept elsewhere):
        # propose nothing rather than a model of unknowns. Whether it is deployed is a
        # question for a person, asked by the caller, not a model to confirm.
        return {}
    profiles = sorted(p for p in per_profile if p) or ["default"]
    out = {}
    for prof in profiles:
        m = DeploymentModel(service, prof, language=tree_language(root))
        # profile-less facts first, then the profile's own, which win
        for dim, value, source in per_profile.get(None, []) + per_profile.get(prof, []):
            prev = m.values[dim]
            if dim == "instances" and prev.status == "inferred" and "-" in prev.value and "HorizontalPod" not in source:
                continue    # an autoscaler's range outranks the Deployment's fixed replica count
            if source.endswith(_CMD_SOURCE) and prev.status == "inferred":
                continue    # a compose or Kubernetes command outranks the image's default CMD
            m.values[dim] = Value(value, source, "inferred")
        conflict = _engine_conflict(per_profile.get(prof, [])) or (
            None if any(d == "db_engine" for d, _, _ in per_profile.get(prof, []))
            else _engine_conflict(per_profile.get(None, [])))
        if conflict is not None:       # two engines in the deciding layer are a question, not the last one read
            m.values["db_engine"] = Value("", conflict, "unknown")
        eng = m.get("db_engine")
        key = next((k for k, v in _DB_DEFAULTS.items() if v[0] == eng), None)   # h2, oracle ... have no default
        if eng and key is not None and m.values["db_isolation"].status == "unknown":
            m.values["db_isolation"] = Value(_DB_DEFAULTS[key][1], f"{_DB_DEFAULTS[key][2]} (nothing overrides it)",
                                             "inferred")
        if m.language == "java" and m.values["java_runtime"].status == "unknown":
            from .java_build import compiled_for
            cf = compiled_for(root, skip=_SKIP, example_dir=_example_dir)
            if cf is not None:
                m.values["java_runtime"] = Value("", f"compiled for Java {cf[0]} ({cf[1]}); what runs it is not stated",
                                                 "unknown")
        if m.language == "go" and m.values["go_runtime"].status == "unknown":
            from .go_build import compiled_for as go_compiled_for
            cf = go_compiled_for(root, skip=_SKIP, example_dir=_example_dir)
            if cf is not None:
                m.values["go_runtime"] = Value("", f"code needs Go {cf[0]} ({cf[1]}); what runs it is not stated",
                                               "unknown")
        if m.language == "node" and m.values["node_runtime"].status == "unknown":
            from .node_build import engines_for as node_engines_for
            cf = node_engines_for(root, skip=_SKIP, example_dir=_example_dir)
            if cf is not None:
                m.values["node_runtime"] = Value("", f"code needs Node {cf[0]} ({cf[1]}); what runs it is not stated",
                                                 "unknown")
        if index is not None:
            _apply_code_facts(m, index)
        out[prof] = m
    return out


def _engine_conflict(facts: list[tuple[str, str, str]]) -> str | None:
    """The unknown ``db_engine``'s source when one layer's facts name two or more engines; None otherwise."""
    by: dict[str, list[str]] = {}
    for dim, value, source in facts:
        if dim == "db_engine":
            by.setdefault(value, []).append(source)
    if len(by) < 2:
        return None
    named = "; ".join(f"{e} ({', '.join(s)})" for e, s in sorted(by.items()))
    return f"{len(by)} database engines are stated: {named}. Which one does this profile's service use?"


def _apply_code_facts(m: DeploymentModel, index: CodeIndex) -> None:
    """Dimensions the code says nothing about are not applicable; ones it uses stay asked. The database's engine and
    isolation are not applicable when no configuration names an engine and the index has no SQL (as
    ``server_model`` already did: they were asked 36 times of codebases with no SQL)."""
    if not m.get("db_engine") and not index.of("sql-read") and not index.of("sql-write"):
        for d in ("db_engine", "db_isolation"):
            if m.values[d].status == "unknown":
                m.values[d] = Value("", "no SQL in the code index", "not-applicable")
    if not index.of("consumer") and m.values["messaging"].status == "unknown":
        m.values["messaging"] = Value("", "no queue consumer in the code index", "not-applicable")
    elif index.of("consumer") and m.values["messaging"].value in ("", "present"):
        sites = ", ".join(sorted({s.target for s in index.of("consumer")}))
        late = [s for s in index.of("queue-config") if s.target == "acks_late" and s.note == "true"]
        if late:        # Celery acknowledges after the task runs, so a crash redelivers it
            m.values["messaging"] = Value("at-least-once", f"{late[0].file}:{late[0].line} acks late (Celery "
                                          f"acknowledges after the task runs); consumers: {sites}", "inferred")
        else:
            m.values["messaging"] = Value("", f"consumers in code ({sites}); delivery semantics not stated anywhere",
                                          "unknown")
    if m.values["sessions"].status == "unknown" and not any("session" in s.target.lower()
                                                            for s in index.of("in-process-state")):
        m.values["sessions"] = Value("", "no session state in the code index", "not-applicable")
    if m.values["cache"].status == "unknown":
        m.values["cache"] = Value("", "no shared cache in configuration; in-process caches are in the census",
                                  "not-applicable")
    if m.values["db_replica_reads"].status == "unknown" and m.get("db_engine"):
        m.values["db_replica_reads"] = Value("", "nothing states where reads go", "unknown")
    elif m.values["db_replica_reads"].status == "unknown":
        m.values["db_replica_reads"] = Value("", "no database configured", "not-applicable")
    if m.values["threads"].status == "unknown" and m.get("processes"):
        m.values["threads"] = Value("1", "server command sets no --threads (sync worker: one request at a time)",
                                    "inferred")
