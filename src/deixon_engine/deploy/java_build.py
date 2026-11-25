"""The library reading for a Java tree, from its build files. Static: Maven and Gradle files are parsed, never run.

A Java tree reads as a library (``java_library_reading``: ``{"why", "noted"}``, as ``infer.library_reading``) when no
deployment file states a fact, it has a build file, every Maven module and every Gradle build file is a library's
(packaging, plugins, no main class), and every runtime file is a development artefact. Anything a reader cannot
decide (a computed Gradle plugin, an unparsable POM) gives None, the old reading: nothing decided.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

_LIBRARY_PACKAGING = {"jar", "bundle", "pom"}
_APP_PLUGINS_MAVEN = {"spring-boot-maven-plugin"}
_MAIN_PLUGINS_MAVEN = {"maven-jar-plugin", "maven-shade-plugin", "maven-assembly-plugin"}
_APP_PLUGINS_GRADLE = re.compile(r"""(?:id\s*\(?\s*['"](?:application|org\.springframework\.boot)['"]|"""
                                 r"""apply\s+plugin\s*:\s*['"](?:application|org\.springframework\.boot)['"]|"""
                                 r"""^\s*application\s*$|^\s*`?application`?\s*$)""", re.M)
_MAIN_GRADLE = re.compile(r"\b(mainClass|mainClassName)\b|Main-Class")
_COMPUTED_GRADLE = re.compile(r"\balias\s*\(|\bid\s*\(?\s*[A-Za-z_]\w*(?:\.\w+)*\s*\)?\s*(?:version|$)", re.M)
_APPLY_FROM = re.compile(r"""apply\s+from\s*:\s*['"]([^'"]+)['"]""")
_JVM_COMMAND = re.compile(r"\bjava\b|\.jar\b|catalina|jetty|\bspring-boot\b", re.I)
_BUILD_FILES = ("pom.xml", "build.gradle", "build.gradle.kts")
_RUNTIME_FILES = ("Dockerfile", "Containerfile")


def _example_module(rel: Path) -> bool:
    """A module directory ``<name>-example(s)`` is an example, as ``example/`` is; so is a benchmark module,
    ``<name>-perf``, ``<name>-perf-test(s)`` or ``<name>-jmh`` (a shaded JMH jar has a main class)."""
    return any(re.search(r"-(examples?|perf|perf-tests?|jmh)$", p) for p in rel.parts[:-1])


def _files(root: Path, names, skip, example_dir) -> list[Path]:
    out = []
    for name in names:
        for f in root.rglob(name):
            rel = f.relative_to(root)
            if any(part in skip for part in rel.parts) or example_dir(root, rel) is not None or _example_module(rel):
                continue
            if "src" in rel.parts and "test" in rel.parts:
                continue
            out.append(f)
    return sorted(out)


def _strip(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def maven_module(path: Path) -> tuple[bool | None, str]:
    """(is a library's, why) for one ``pom.xml``; None when it cannot be parsed."""
    try:
        tree = ET.parse(path)
    except (ET.ParseError, OSError) as exc:
        return None, f"{path.name}: cannot parse ({exc})"
    root = tree.getroot()
    for el in root.iter():
        el.tag = _strip(el.tag)
    packaging = (root.findtext("packaging") or "jar").strip()
    if packaging not in _LIBRARY_PACKAGING:
        return False, f"packaging {packaging}"
    for plugin in root.iter("plugin"):
        art = (plugin.findtext("artifactId") or "").strip()
        if art in _APP_PLUGINS_MAVEN:
            return False, art
        if art in _MAIN_PLUGINS_MAVEN:
            text = ET.tostring(plugin, encoding="unicode")
            if "<mainClass>" in text or "Main-Class" in text:
                return False, f"{art} with a main class"
    return True, f"packaging {packaging}"


def gradle_build(path: Path, root: Path) -> tuple[bool | None, str]:
    """(is a library's, why) for one Gradle build file, with the in-tree scripts it applies; None when a plugin is
    computed or an applied script is not in the tree."""
    texts, seen, work = [], set(), [path]
    while work:
        f = work.pop()
        if f in seen:
            continue
        seen.add(f)
        try:
            text = f.read_text(errors="replace")
        except OSError:
            return None, f"{f.name}: unreadable"
        texts.append(text)
        for target in _APPLY_FROM.findall(text):
            t = target.replace("${rootDir}", str(root)).replace("$rootDir", str(root)) \
                .replace("${projectDir}", str(f.parent)).replace("$projectDir", str(f.parent))
            if "$" in t or "://" in t:
                return None, f"{f.name}: applies {target!r}, which is not read"
            p = (f.parent / t).resolve() if not Path(t).is_absolute() else Path(t).resolve()
            if root.resolve() not in p.parents or not p.is_file():
                return None, f"{f.name}: applies {target!r}, outside the tree or missing"
            work.append(p)
    text = "\n".join(texts)
    plugins = "\n".join(m.group(0) for m in re.finditer(r"plugins\s*\{[^}]*\}", text, re.S))
    if _COMPUTED_GRADLE.search(plugins):
        return None, f"{path.name}: a plugin it applies is computed, not literal"
    if _APP_PLUGINS_GRADLE.search(text):
        return False, f"{path.name}: an application plugin"
    if _MAIN_GRADLE.search(text):
        return False, f"{path.name}: a main class"
    return True, path.name


def _runtime_role(path: Path) -> str | None:
    """None when the file runs a JVM (a service); else why it is a development artefact."""
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return None
    stages = re.split(r"(?im)^\s*FROM\s+", text)
    final = stages[-1] if len(stages) > 1 else text
    image = final.split()[0] if final.split() else "?"
    cmds = re.findall(r"(?im)^\s*(?:ENTRYPOINT|CMD)\s+(.+)$", final)
    if not cmds:
        return f"FROM {image}, no command: a development or base image"
    if any(_JVM_COMMAND.search(c) for c in cmds):
        return None
    return f"FROM {image}, its command runs no JVM"


def java_library_reading(root: Path, *, skip, example_dir, deployment_fact, procfile, noted_extra) -> dict | None:
    """``{"why", "noted"}`` when the Java tree at ``root`` is a library (module docstring), else None. The
    deployment-file checks and the skip and example rules are ``infer``'s, passed in."""
    if procfile or deployment_fact:
        return None
    builds = _files(root, _BUILD_FILES, skip, example_dir)
    if not builds:
        return None
    modules = 0
    for f in builds:
        ok, why = maven_module(f) if f.name == "pom.xml" else gradle_build(f, root)
        if not ok:
            return None
        modules += 1
    noted = []
    for f in _files(root, _RUNTIME_FILES, skip, example_dir):
        role = _runtime_role(f)
        if role is None:
            return None
        noted.append(f"{f.relative_to(root).as_posix()} ({role})")
    names = sorted({f.name for f in builds})
    return {"why": f"build files ({', '.join(names)}) for {modules} module(s) of library packaging, with no "
                   f"application plugin, main class or deployment file", "noted": noted + noted_extra}


# -- the server reading ------------------------------------------------------------------------------------

#: listening calls: (receiver types, method)
_LISTEN = [({"java.net.ServerSocket"}, "accept"),
           ({"java.nio.channels.ServerSocketChannel", "java.nio.channels.AsynchronousServerSocketChannel"}, "bind"),
           ({"java.nio.channels.ServerSocketChannel", "java.nio.channels.AsynchronousServerSocketChannel"}, "accept"),
           ({"com.sun.net.httpserver.HttpServer", "com.sun.net.httpserver.HttpsServer"}, "start"),
           ({"io.netty.bootstrap.ServerBootstrap"}, "bind"),
           ({"org.eclipse.jetty.server.Server"}, "start"),
           ({"io.undertow.Undertow"}, "start"),
           ({"io.grpc.Server"}, "start"),
           ({"org.springframework.boot.SpringApplication"}, "run")]
#: a listening call made by a server framework: it runs its own threads
_FRAMEWORKS = {"io.netty.bootstrap.ServerBootstrap", "org.eclipse.jetty.server.Server", "io.undertow.Undertow",
               "io.grpc.Server", "org.springframework.boot.SpringApplication"}
_PROCESS_CALLS = {("java.lang.ProcessBuilder", "start"), ("java.lang.Runtime", "exec")}
_ENTRY_TEXT = re.compile(r"static\s+void\s+main\s*\(|SpringApplication\s*\.\s*run\s*\(")


def _listening(c: dict) -> tuple[str, str | None] | None:
    """(the class it is on, an assumption or None) for a raw call row that opens a listening endpoint."""
    m, rtype = c.get("method"), (c.get("rtype") or "").split("<", 1)[0]
    for types, method in _LISTEN:
        if m != method:
            continue
        if rtype in types:
            return rtype, None
        if not rtype and any(t.rsplit(".", 1)[-1] in c.get("text", "") for t in types):
            cls = next(t for t in types if t.rsplit(".", 1)[-1] in c["text"])
            return cls, f"{c['text']} taken as {cls}: its receiver's type is not resolved"
    return None


def _has_entry_text(root: Path, skip, example_dir) -> bool:
    for f in root.rglob("*.java"):
        rel = f.relative_to(root)
        if any(p in skip or p in ("test", "tests") for p in rel.parts) or example_dir(root, rel) is not None \
                or _example_module(rel):
            continue
        try:
            if _ENTRY_TEXT.search(f.read_text(errors="replace")):
                return True
        except OSError:
            continue
    return False


def java_server_reading(root: Path, *, skip, example_dir, queries=None) -> dict | None:
    """``{"entries", "listen", "threads", "workers", "evidence"}`` when a Java entry point reaches a listening call
    (the server reading), else None. ``queries`` (a ``JavaQueries``) is built from the tree when not given, and only
    when some file names an entry point."""
    if queries is None and not _has_entry_text(root, skip, example_dir):
        return None
    if queries is None:
        from ..queries import JavaQueries
        queries = JavaQueries(root)
    q = queries
    lines: dict[str, list[str]] = {}

    def decl(f: dict) -> str:
        if f["file"] not in lines:
            try:
                lines[f["file"]] = (root / f["file"]).read_text(errors="replace").splitlines()
            except OSError:
                lines[f["file"]] = []
        src = lines[f["file"]]
        return " ".join(src[f["start"] - 1:f["start"] + 2]) if src else ""
    entries = []
    for name, f in sorted(q.r.fns.items()):
        rel = Path(f["file"])
        if example_dir(root, rel) is not None or _example_module(rel):
            continue
        is_main = name.endswith(".main") and f.get("static") and f.get("public") and \
            re.search(r"main\s*\(\s*(final\s+)?String\s*(\[\s*\]|\.\.\.)", decl(f))
        boots = any(c.get("method") == "run" and "SpringApplication" in (c.get("rtype") or c.get("text", ""))
                    for c in f["calls"])
        if is_main or boots:
            entries.append(name)
    for entry in entries:
        region = q.region(entry)
        listen, evidence, framework = [], [], False
        workers = []
        for fn in region:
            g = q.r.fns[fn]
            for c in g["calls"]:
                hit = _listening(c)
                if hit is not None:
                    cls, assumption = hit
                    listen.append(f"{c['text']} ({cls}.{c['method']}, {g['file']}:{c['line']})")
                    evidence.append(assumption or f"{g['file']}:{c['line']}: {c['text']}")
                    framework |= cls in _FRAMEWORKS
                rtype = (c.get("rtype") or "").split("<", 1)[0]
                if (rtype, c.get("method")) in _PROCESS_CALLS:
                    workers.append(f"{c['text']} ({g['file']}:{c['line']})")
        if not listen:
            continue
        threads = [f"{s['text']} ({s['file']}:{s['line']})" for s in q.r.raw.get("starts", [])
                   if s.get("function") in region]
        if framework:
            threads.insert(0, "the server framework runs its own threads")
        return {"entries": [entry], "listen": listen, "threads": threads, "workers": workers, "evidence": evidence}
    return None


def java_server_model(service: str, srv: dict):
    """The ``server`` profile's proposed Java model from ``java_server_reading``: one instance, one JVM process
    unless the reachable code spawns processes, threads from what it starts (a framework server: a question)."""
    from .model import DeploymentModel, Value
    m = DeploymentModel(service, "server", language="java")
    entry = srv["entries"][0]
    m.values["instances"] = Value("1", f"{entry} starts one server JVM ({srv['listen'][0]}); no compose, Kubernetes or "
                                       f"Procfile definition runs more copies", "inferred")
    if srv["workers"]:
        m.values["processes"] = Value("", f"the code reachable from {entry} spawns processes "
                                          f"({'; '.join(srv['workers'][:3])}): how many run is a question", "unknown")
    else:
        m.values["processes"] = Value("1", f"no ProcessBuilder.start or Runtime.exec reachable from {entry}: one JVM",
                                      "inferred")
    if srv["threads"]:
        m.values["threads"] = Value("", f"threads run the server ({'; '.join(srv['threads'][:3])}): how many at once "
                                        f"is a question", "unknown")
    else:
        m.values["threads"] = Value("1", f"no thread start reachable from {entry}: one thread runs the serving loop "
                                         f"({srv['listen'][0]})", "inferred")
    return m


# -- service facts from Spring configuration ---------------------------------------------------------------

_SPRING_FILE = re.compile(r"^application(-[\w.-]+)?\.(properties|ya?ml)$")
_THREAD_KEYS = {"server.tomcat.threads.max", "server.tomcat.maxthreads", "server.jetty.threads.max",
                "server.undertow.threads.worker", "spring.task.execution.pool.maxsize"}
_JDBC = re.compile(r"^(?:jdbc|r2dbc):(postgresql|mysql|mariadb|h2|sqlite|oracle|sqlserver)\b", re.I)
_ENGINES = {"postgresql": "postgresql", "mysql": "mysql", "mariadb": "mysql", "h2": "h2", "sqlite": "sqlite",
            "oracle": "oracle", "sqlserver": "sqlserver"}
_SPRING_ISO = {"transaction_read_committed": "read_committed", "transaction_repeatable_read": "repeatable_read",
               "transaction_serializable": "serializable", "transaction_read_uncommitted": "read_uncommitted"}


def _relaxed(key: str) -> str:
    """Spring's relaxed binding, as far as these keys need it: case, ``-`` and ``_`` do not count."""
    return key.lower().replace("-", "").replace("_", "")


def _flatten(doc, prefix: str = ""):
    if isinstance(doc, dict):
        for k, v in doc.items():
            yield from _flatten(v, f"{prefix}.{k}" if prefix else str(k))
    elif not isinstance(doc, list):
        yield prefix, doc


def _spring_pairs(path: Path) -> list[tuple[str, str]]:
    text = path.read_text(errors="replace")
    if path.suffix == ".properties":
        out = []
        for line in text.splitlines():
            line = line.strip()
            if not line or line[0] in "#!":
                continue
            m = re.match(r"([^=:\s]+)\s*[=:]\s*(.*)$", line)
            if m:
                out.append((m.group(1), m.group(2).strip()))
        return out
    import yaml
    try:
        docs = [d for d in yaml.safe_load_all(text) if d is not None]
    except yaml.YAMLError:
        return []
    return [(k, "" if v is None else str(v).lower() if isinstance(v, bool) else str(v))
            for d in docs for k, v in _flatten(d)]


def spring_files(root: Path, *, skip, example_dir) -> list[Path]:
    """A Java tree's own ``application*`` configuration files: not under skipped, example or test directories."""
    out = []
    for f in sorted(root.rglob("application*")):
        rel = f.relative_to(root)
        if not f.is_file() or not _SPRING_FILE.match(f.name):
            continue
        if any(p in skip or p in ("test", "tests") for p in rel.parts) or example_dir(root, rel) is not None \
                or _example_module(rel):
            continue
        out.append(f)
    return out


def spring_facts(path: Path, rel: str) -> list[tuple[str, str, str]]:
    """(dimension, value, source) facts one Spring configuration file states (the table below); a ``${…}`` placeholder
    states nothing."""
    facts = []
    for key, value in _spring_pairs(path):
        k, v = _relaxed(key), value.strip().strip("'\"")
        if not v or "${" in v:
            continue
        src = f"{rel}#{key}"
        if k in {_relaxed(x) for x in _THREAD_KEYS} and v.isdigit():
            facts.append(("threads", v, src))
        elif k == _relaxed("spring.threads.virtual.enabled") and v.lower() == "true":
            facts.append(("threads", "virtual threads (many, unpooled)", src))
        elif k in (_relaxed("spring.datasource.url"), _relaxed("spring.r2dbc.url")) and (m := _JDBC.match(v)):
            facts.append(("db_engine", _ENGINES[m.group(1).lower()], src))
        elif k == _relaxed("spring.datasource.hikari.transaction-isolation") and v.lower() in _SPRING_ISO:
            facts.append(("db_isolation", _SPRING_ISO[v.lower()], src))
        elif k == _relaxed("spring.cache.type"):
            facts.append(("cache", v.lower(), src))
        elif k.startswith(("spring.data.redis.", "spring.redis.")):
            facts.append(("cache", "redis", src))
        elif k.startswith("spring.kafka."):
            facts.append(("messaging", "kafka", src))
        elif k.startswith("spring.rabbitmq."):
            facts.append(("messaging", "rabbitmq", src))
        elif k == _relaxed("spring.session.store-type"):
            facts.append(("sessions", v.lower(), src))
    seen, out = set(), []
    for f in facts:                                     # one fact per dimension and value, the first source kept
        if (f[0], f[1]) not in seen:
            seen.add((f[0], f[1]))
            out.append(f)
    return out


# -- the JVM runtime ---------------------------------------------------------------------------------------

_JVM_IMAGES = [(re.compile(r"(?:^|/)eclipse-temurin:(\d+)"), "temurin"),
               (re.compile(r"(?:^|/)amazoncorretto:(\d+)"), "corretto"),
               (re.compile(r"(?:^|/)openjdk:(\d+)"), "openjdk"),
               (re.compile(r"distroless/java(\d+)"), "distroless"),
               (re.compile(r"(?:^|/)liberica[\w-]*:(\d+)"), "liberica"),
               (re.compile(r"(?:^|/)zulu-openjdk[\w-]*:(\d+)"), "zulu")]
_SDK_DIST = {"tem": "temurin", "amzn": "corretto", "zulu": "zulu", "librca": "liberica", "open": "openjdk",
             "graal": "graalvm", "graalce": "graalvm", "ms": "microsoft", "sem": "semeru"}
_FROM_LINE = re.compile(r"(?im)^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)")
_RELEASE = [re.compile(r"<maven\.compiler\.release>\s*(\d+)\s*<"), re.compile(r"<release>\s*(\d+)\s*</release>"),
            re.compile(r"JavaLanguageVersion\.of\(\s*(\d+)\s*\)"),
            re.compile(r"sourceCompatibility\s*=\s*['\"]?(?:JavaVersion\.VERSION_)?(?:1\.)?(\d+)")]


def _image_runtime(image: str) -> str | None:
    for pat, dist in _JVM_IMAGES:
        m = pat.search(image)
        if m:
            return f"{m.group(1)} ({dist})"
    return None


def java_runtime_facts(root: Path, *, skip, example_dir, profile) -> list[tuple[str | None, tuple[str, str, str]]]:
    """(profile, ("java_runtime", value, source)) for each explicit statement of the JVM that runs the tree: a runtime
    file's final ``FROM`` (one that runs a JVM), a ``.java-version``, ``.sdkmanrc`` or ``.tool-versions``."""
    out = []
    files = _files(root, _RUNTIME_FILES + (".java-version", ".sdkmanrc", ".tool-versions"), skip, example_dir)
    for f in files:
        rel = f.relative_to(root)
        if any(p in ("test", "tests") for p in rel.parts):
            continue
        try:
            text = f.read_text(errors="replace")
        except OSError:
            continue
        prof = profile(rel)
        if f.name in _RUNTIME_FILES:
            images = _FROM_LINE.findall(text)
            if images and _runtime_role(f) is None:          # it runs a JVM: its final stage is what runs
                rt = _image_runtime(images[-1])
                if rt:
                    out.append((prof, ("java_runtime", rt, f"{rel.as_posix()}#FROM {images[-1]}")))
        elif f.name == ".java-version":
            m = re.match(r"\s*(?:1\.(?=\d))?(\d+)", text)          # 1.8 is Java 8
            if m:
                out.append((prof, ("java_runtime", m.group(1), f"{rel.as_posix()} ({text.strip()})")))
        elif f.name == ".sdkmanrc":
            m = re.search(r"(?m)^\s*java\s*=\s*(\d+)[\w.]*?(?:-(\w+))?\s*$", text)
            if m:
                dist = _SDK_DIST.get(m.group(2) or "", m.group(2))
                out.append((prof, ("java_runtime", f"{m.group(1)}" + (f" ({dist})" if dist else ""),
                                   f"{rel.as_posix()} (java={m.group(0).split('=', 1)[1].strip()})")))
        elif f.name == ".tool-versions":
            m = re.search(r"(?m)^\s*java\s+(?:(\w+)-)?(\d+)", text)
            if m:
                out.append((prof, ("java_runtime", f"{m.group(2)}" + (f" ({m.group(1)})" if m.group(1) else ""),
                                   f"{rel.as_posix()} (java {m.group(1) + '-' if m.group(1) else ''}{m.group(2)})")))
    return out


def compiled_for(root: Path, *, skip, example_dir) -> tuple[str, str] | None:
    """(release, file) the build compiles for, or None: what the code needs, never what runs it."""
    for f in _files(root, _BUILD_FILES, skip, example_dir):
        try:
            text = f.read_text(errors="replace")
        except OSError:
            continue
        for pat in _RELEASE:
            m = pat.search(text)
            if m:
                return m.group(1), f.relative_to(root).as_posix()
    return None
