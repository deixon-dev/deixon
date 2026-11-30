"""The deployment model: a small declared artifact per service and profile.

Each dimension carries its value, where the value came from, and a status:

    inferred         read from configuration the agent could see (the source names the file)
    answered         a person answered the question by MCP elicitation
    unknown          nothing says; a question is owed to a person
    not-applicable   the code has nothing this dimension affects (the source says why)

A model is usable for a verdict only with its profile named, and it is *confirmed* only
when a person has confirmed it by elicitation (``store.DeploymentStore.confirm``).
Until then every verdict that uses it says "unconfirmed".

**A library** has no deployment of its own: the applications that import it decide its
threads, processes and runtime. Its answers are stored under the profile ``library`` (``none``
is accepted as another name for it), as a model of kind ``library``: the service dimensions
are not applicable, and three questions stay open for a person — ``python_runtime``,
``gil_specialisation`` and ``library_usage`` (is it a library, which applications use it, and
how: threads, async).
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field, replace

DIMENSIONS = ("instances", "processes", "threads", "db_engine", "db_isolation", "db_replica_reads",
              "cache", "sessions", "messaging", "failure", "rollout", "python_runtime",
              "gil_specialisation")
#: Greenfield-only dimensions (kind "greenfield"): the spec-shaping assumptions a prose doc owes, each consumed
#: by an encoding rule (refine/nfr.py). Raw metrics (users, req/s, nines, milliseconds) are deliberately absent:
#: only values that shape specs are recorded, whatever user units the question was asked in.
GREENFIELD_DIMENSIONS = ("critical_flows", "step_bounds", "placement", "recovery")

# How the Python interpreter switches threads decides which interleavings a static confirmation
# (confirm.py) may claim: CPython with the GIL switches only at certain bytecodes, a free-threaded
# build anywhere, CPython 2 between any two bytecodes. PyPy's switch points are
# not modelled. Only these values are understood.
PYTHON_RUNTIMES = ("cpython-gil", "cpython-free-threaded", "pypy", "cpython2-gil", "unknown")

STATUSES = ("inferred", "answered", "unknown", "not-applicable")

# a library's answers live under this profile; "none" (the profile a verdict without a model names) is an alias
LIBRARY_PROFILE = "library"
LIBRARY_PROFILES = (LIBRARY_PROFILE, "none")
LIBRARY_DIMENSIONS = ("python_runtime", "gil_specialisation", "library_usage")
# a Java tree's model asks the JVM, never Python
JAVA_LIBRARY_DIMENSIONS = ("java_runtime", "library_usage")
# a Go tree's model asks the toolchain, never Python
GO_LIBRARY_DIMENSIONS = ("go_runtime", "library_usage")
# a Node tree's model asks the runtime, never Python
NODE_LIBRARY_DIMENSIONS = ("node_runtime", "library_usage")
PYTHON_ONLY = ("python_runtime", "gil_specialisation")
LANGUAGES = ("python", "java", "go", "node", "lean")
KINDS = ("service", "library", "greenfield")


def tree_language(root) -> str:
    """The language a tree's deployment model is of: ``java`` for a Java tree (``index.java.is_java_tree``),
    else ``go`` for a Go tree (``index.go.is_go_tree``), else ``node`` for a Node tree
    (``index.node.is_node_tree``), else ``lean`` for a Lean tree (``index.lean.is_lean_tree``),
    else ``python``. Java is checked first, then Go, so every
    tree classified before Node support keeps its classification unless it carries ``package.json`` or JS/TS
    sources without Python."""
    from ..index.go import is_go_tree
    from ..index.java import is_java_tree
    from ..index.lean import is_lean_tree
    from ..index.node import is_node_tree
    if root and is_java_tree(root):
        return "java"
    if root and is_go_tree(root):
        return "go"
    if root and is_node_tree(root):
        return "node"
    return "lean" if root and is_lean_tree(root) else "python"


def library_dimensions(root) -> tuple[str, ...]:
    """The library questions for the tree at ``root``."""
    lang = tree_language(root)
    if lang == "java":
        return JAVA_LIBRARY_DIMENSIONS
    if lang == "go":
        return GO_LIBRARY_DIMENSIONS
    return NODE_LIBRARY_DIMENSIONS if lang == "node" else LIBRARY_DIMENSIONS


def canonical_profile(profile: str) -> str:
    return LIBRARY_PROFILE if profile in LIBRARY_PROFILES else profile

#: free-text dimensions name the worst-case escape (choice dims already offer 'unknown'; greenfield
#: dims use the NFR 'deferred: <reason>' convention instead).
_WORST_CASE = " If unsure, answer 'worst case'."
QUESTIONS = {
    "instances": "Will this service run on several instances? Fixed, or autoscaling — and to how many?"
                 + _WORST_CASE,
    "processes": "How many worker processes does each instance run (for example gunicorn --workers)?" + _WORST_CASE,
    "threads": "Does each process handle requests on several threads or an async loop, and how many at once?"
               + _WORST_CASE,
    "db_engine": "Which database does this service use?" + _WORST_CASE,
    "db_isolation": "Which transaction isolation level does the database run at for this service?" + _WORST_CASE,
    "db_replica_reads": "Do any reads go to a read replica? Is replication synchronous or asynchronous?"
                        + _WORST_CASE,
    "cache": "Is there a shared cache (Redis, Memcached)? Does it have a TTL, eviction, compare-and-set, persistence?"
             + _WORST_CASE,
    "sessions": "Where do user sessions live: sticky to one instance, replicated, in a shared store, or lost when a pod dies?"
                + _WORST_CASE,
    "messaging": "Which delivery semantics does the message queue give — at-least-once or at-most-once? "
                 "Is ordering kept per partition, per queue, or not at all?" + _WORST_CASE,
    "failure": "Can an instance be killed at any point (pod eviction, OOM) and restarted?" + _WORST_CASE,
    "rollout": "Are deploys rolling, so that the old and new versions run side by side for a while?" + _WORST_CASE,
    # each fits one form (``service (profile): question``, at most 280 characters), with the same answer words
    "python_runtime": "Which Python runs this service? Answer 'cpython-gil' (the usual build), 'cpython-free-threaded' "
                      "(3.13t/3.14t or PYTHON_GIL=0), 'pypy', 'cpython2-gil' (CPython 2) or 'unknown'.",
    "library_usage": "Is this a library? Which applications use it, and how do they call it: from several "
                     "threads at once, from an async event loop, or from one thread only?" + _WORST_CASE,
    "java_runtime": "Which JVM runs this code? Answer its major version (for example 17 or 21) and the distribution "
                    "if known, or 'unknown'.",
    "go_runtime": "Which Go toolchain builds this code? Answer its version (for example 1.22 or 1.23), "
                  "or 'unknown'.",
    "node_runtime": "Which Node.js runtime runs this code? Answer its major version (for example 20 or 22), "
                  "or 'unknown'.",
    "gil_specialisation": "Does this code run long enough for CPython to specialise inline calls such as len() and "
                          "isinstance()? Answer 'warmed' (long-running: those calls cannot switch threads), "
                          "'unwarmed' (short-lived or cold: they can) or 'unknown'.",
    # greenfield questions, each short enough for one form with the service/profile prefix
    "critical_flows": "Which user-facing flows must the specs cover deeply? Name them in priority order.",
    "step_bounds": "Per critical flow: within how many model steps must a request complete, and what happens "
                   "on timeout (retry, fail, shed)? Answer per flow, e.g. 'checkout: 6 steps, then fail'.",
    "placement": "How many independent locations run this system, and what may partition across them? "
                 "Where do replicas live?",
    "recovery": "Which state must survive an instance crash, and where is it kept (replicated store, disk, "
                "memory)? What may be lost?",
}

#: Go wordings for shared dimensions: a Go tree is never asked about threads or event loops.
GO_QUESTIONS = {
    "library_usage": "Is this a library? Which applications use it, and how do they call it: from several "
                     "goroutines at once, or from one goroutine only?" + _WORST_CASE,
}

#: Node wordings for shared dimensions: a Node tree is never asked about threads or event loops.
NODE_QUESTIONS = {
    "library_usage": "Is this a library? Which applications use it, and how do they call it: from several "
                     "worker threads at once, from promises on one loop, or from one thread only?" + _WORST_CASE,
}


def question(dimension: str, root=None, *, lang: str | None = None) -> str:
    """The question text for ``dimension``, in the tree's language: Go and Node override where the
    shared wording speaks threads or event loops; every other tree reads ``QUESTIONS`` exactly as before."""
    lang = lang or tree_language(root)
    if lang == "go" and dimension in GO_QUESTIONS:
        return GO_QUESTIONS[dimension]
    if lang == "node" and dimension in NODE_QUESTIONS:
        return NODE_QUESTIONS[dimension]
    return QUESTIONS[dimension]


#: What each greenfield dimension shapes in the specs (shown with the owed list, so the agent states the impact
#: of its guess when asking; every entry names a refine/nfr.py encoding rule).
NFR_WHY = {
    "critical_flows": "which flows get deep specs and per-flow deadline counters (nfr:scope, nfr:deadlines)",
    "step_bounds": "per-flow step bounds and timeout actions in TLA+ (nfr:deadlines)",
    "placement": "Alloy location/replica topology and TLA+ partition domains (nfr:topology, nfr:partitions)",
    "recovery": "Alloy data-survival constraints and TLA+ crash properties (nfr:survival)",
}


def python_runtime(model: "DeploymentModel | None") -> str:
    """The model's Python runtime as one of ``PYTHON_RUNTIMES``; ``unknown`` without a model, when the
    dimension is unanswered, or when the answer is none of the understood values."""
    if model is None:
        return "unknown"
    v = model.get("python_runtime").strip().lower()
    if v in PYTHON_RUNTIMES:
        return v
    if re.search(r"free|nogil|no gil|gil\s*=\s*0|\b3\.\d+t\b", v):
        return "cpython-free-threaded"
    if re.search(r"\bpython\s*2\b|\bpy2\b|\b2\.x\b|cpython\s*2\b|2\.7", v):
        return "cpython2-gil"
    if "pypy" in v:
        return "pypy"
    if "cpython" in v or v in ("gil", "with the gil", "with gil", "standard"):
        return "cpython-gil"
    return "unknown"


# Whether CPython's adaptive interpreter has specialised the code's inline calls is
# execution history, not source: a deployment fact. Only these values are understood.
GIL_SPECIALISATIONS = ("warmed", "unwarmed")


def gil_specialisation(model: "DeploymentModel | None") -> str | None:
    """The model's `gil_specialisation` answer as ``warmed`` or ``unwarmed``; None without a model,
    when the dimension is unanswered, or when the answer is none of the understood values (confirm
    then keeps its maybe, as today)."""
    if model is None:
        return None
    v = model.get("gil_specialisation").strip().lower()
    if v in GIL_SPECIALISATIONS:
        return v
    if re.search(r"unwarmed|unspecial|cold|short|start ?up|not warmed|never warmed", v):
        return "unwarmed"
    if re.search(r"warmed|quickened|special|long[- ]running|long[- ]lived|steady", v):
        return "warmed"
    return None


# Platform modules, chosen from the model's values.
DB_ISOLATION_MODULE = {"read_committed": "Db_ReadCommitted", "serializable": "Db_Serializable",
                       "repeatable_read": "Db_RepeatableRead"}


@dataclass
class Value:
    value: str
    source: str
    status: str
    # an answered value's evidence, as the other stores keep it (client, version, request, typed); never compared,
    # and stored only when present, so inferred values and older files are unchanged
    elicitation: dict | None = field(default=None, compare=False)

    def __post_init__(self):
        if self.status not in STATUSES:
            raise ValueError(f"status must be one of {STATUSES}, got {self.status!r}")


@dataclass
class DeploymentModel:
    service: str
    profile: str
    values: dict[str, Value] = field(default_factory=dict)
    confirmation: dict | None = None     # set only by DeploymentStore.confirm (elicitation)
    kind: str = "service"                # service | library (a library has no deployment of its own)
    # the copies the spec's cfg declares (``Instances = 1``), which a check uses instead of the profile's
    # (``bound_to_cfg``); never stored
    cfg_copies: tuple[int, str] | None = field(default=None, compare=False, repr=False)
    language: str = "python"             # "java"/"go"/"node"/"lean" for a non-Python tree

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}, got {self.kind!r}")
        if self.language not in LANGUAGES:
            raise ValueError(f"language must be one of {LANGUAGES}, got {self.language!r}")
        for d in self.dimensions():
            if self.language in ("java", "go", "node", "lean") and d in PYTHON_ONLY:
                why = {"java": "the JVM runs no Python interpreter and has no interpreter lock",
                       "go": "the Go toolchain builds no Python and goroutines share no interpreter lock",
                       "node": "Node.js runs no Python interpreter and its event loop shares no interpreter lock",
                       "lean": "Lean builds no Python and Tasks share no interpreter lock"}
                self.values.setdefault(d, Value("", f"{self.language.capitalize()}: {why[self.language]}",
                                                    "not-applicable"))
            if self.kind == "library" and d not in self.library_dimensions():
                self.values.setdefault(d, Value("", "a library has no deployment of its own: the applications "
                                                    "that use it decide this (see library_usage)", "not-applicable"))
            self.values.setdefault(d, Value("", "nothing read says", "unknown"))

    @classmethod
    def library(cls, service: str, root=None) -> "DeploymentModel":
        """The model a library's answers are stored in, before any answer: of the language of the tree at ``root``
        (``tree_language``), Python when no root is given."""
        return cls(service, LIBRARY_PROFILE, kind="library", language=tree_language(root) if root else "python")

    @classmethod
    def greenfield(cls, service: str = "system", profile: str = "default",
                   language: str = "python") -> "DeploymentModel":
        """A greenfield system under design: no code to infer from, so every dimension starts unknown and each
        is owed to the person. The stack choice is a requirement, not a dimension."""
        return cls(service, profile, kind="greenfield", language=language)

    def dimensions(self) -> tuple[str, ...]:
        runtime = {"java": ("java_runtime",), "go": ("go_runtime",), "node": ("node_runtime",)}.get(self.language, ())
        return DIMENSIONS + runtime + \
            (("library_usage",) if self.kind == "library" else ()) + \
            (GREENFIELD_DIMENSIONS if self.kind == "greenfield" else ())

    def library_dimensions(self) -> tuple[str, ...]:
        """The questions a library of this language is asked."""
        if self.language == "java":
            return JAVA_LIBRARY_DIMENSIONS
        if self.language == "go":
            return GO_LIBRARY_DIMENSIONS
        return NODE_LIBRARY_DIMENSIONS if self.language == "node" else LIBRARY_DIMENSIONS

    # -- reading -------------------------------------------------------------------------
    def get(self, dim: str) -> str:
        return self.values[dim].value

    def unsure(self, dim: str) -> bool:
        """Whether ``dim`` carries an explicit unsure answer: answered `'worst case'` (or `'unknown'`,
        accepted as an alias), so consumers treat it as unanswered while labels name the person's answer."""
        return (self.values[dim].status == "answered"
                and self.values[dim].value.strip().lower() in ("worst case", "unknown"))

    def unknown(self) -> list[str]:
        return [d for d in self.dimensions() if self.values[d].status == "unknown"]

    def questions(self) -> list[tuple[str, str]]:
        return [(d, question(d, lang=self.language)) for d in self.unknown()]

    @property
    def confirmed(self) -> bool:
        return self.confirmation is not None

    def instance_range(self) -> tuple[int, int] | None:
        v = self.get("instances")
        if not v:
            return None
        lo, _, hi = v.partition("-")
        try:
            return int(lo), int(hi or lo)
        except ValueError:
            return None

    def in_process_copies(self) -> tuple[int, int] | None:
        """(min, max) independent copies of in-process state: instances x processes per instance."""
        r = self.instance_range()
        if r is None:
            return None
        p = int(self.get("processes")) if self.get("processes").isdigit() else 1
        return r[0] * p, r[1] * p

    def checked_copies(self) -> tuple[int, str]:
        """How many in-process copies a spec checks, and the note the verdict carries.

        Most multi-instance bugs need only two copies, so anything
        above two is checked with two and the verdict says so.
        """
        if self.cfg_copies is not None:
            return self.cfg_copies
        if self.kind == "library":
            return 1, "a library: one copy of its state per application process that imports it"
        c = self.in_process_copies()
        if c is None:
            if self.unsure("instances"):
                return 2, "instances worst case (person unsure): checked with 2"
            return 2, "instances unknown: checked with 2 (worst case of 1 or more)"
        lo, hi = c
        if hi <= 1:
            return 1, "1 instance"
        return 2, f"{lo}–{hi} copies of in-process state" + (" (checked with 2)" if hi > 2 else "")

    def bound_to_cfg(self, declared: int) -> tuple["DeploymentModel", str | None]:
        """The model a check of a cfg declaring ``Instances = declared`` runs under, and the difference from the
        profile's own count to report (None when they agree): never a silent override (a cfg
        saying ``Instances = 1`` must not be checked with 2 and the difference said only inside the profile line).

        - The profile's count rests on no deployment fact (instances unknown, so "worst case 2"; or a library's
          "one copy per process"): the cfg's ``declared`` is checked, and the difference says the profile would
          check more.
        - The profile states its instances (a manifest's replicas, an answer): the profile's count is checked, as
          it always was (a multi-instance bug the cfg's single copy would hide stays found), and the difference
          says the cfg's value was raised."""
        n, why = self.checked_copies()
        if declared == n:
            return self, None
        if self.kind == "library" or self.in_process_copies() is None:
            diff = (f"the cfg declares Instances = {declared}, but profile {self.profile} would check {n} ({why}); "
                    f"checked with the cfg's {declared}, since the profile states no instance count: the verdict "
                    f"covers {declared} in-process cop{'y' if declared == 1 else 'ies'}, not the profile's {n}")
            return replace(self, cfg_copies=(declared, f"the cfg's Instances = {declared} (profile {self.profile} "
                                                       f"would check {n}: {why})")), diff
        diff = (f"the cfg declares Instances = {declared}, but profile {self.profile} states {why} "
                f"({self.values['instances'].source}); checked with the profile's {n}, not the cfg's {declared}")
        return self, diff

    def platform_modules(self) -> list[str]:
        """The platform-module library entries this model's values name (platform/LIBRARY.json).

        An unanswered database isolation is taken at its worst case the person has not ruled
        out (read committed); every other unanswered dimension adds nothing, and the census
        reports what depends on it as open.
        """
        mods = set()
        iso = self.get("db_isolation")
        if iso in DB_ISOLATION_MODULE:
            mods.add(DB_ISOLATION_MODULE[iso])
        elif (self.values["db_isolation"].status == "unknown" or self.unsure("db_isolation")) \
                and self.get("db_engine"):
            mods.add("Db_ReadCommitted")
        reads = self.get("db_replica_reads").lower()
        if "async" in reads or reads == "yes":
            mods.add("Db_AsyncReplicaRead")
        elif "sync" in reads:
            mods.add("Db_SyncReplicaRead")
        if self.get("failure").startswith("pod-kill"):
            mods.add("Pod_CrashRestart")
        cache = self.get("cache").lower()
        if cache and cache not in ("no", "none") and not self.unsure("cache"):
            mods.add("Cache_CAS" if ("cas" in cache or "compare" in cache) else "Cache_TTL_NoCAS")
        msg = self.get("messaging").lower()
        if "at-least" in msg or "at least" in msg:
            mods.add("Queue_AtLeastOnce")
        elif "at-most" in msg or "at most" in msg:
            mods.add("Queue_AtMostOnce")
        if msg and msg != "present" and not self.unsure("messaging"):
            mods.add("Queue_OrderedPerPartition" if ("partition" in msg or "fifo" in msg) and "not" not in msg
                     else "Queue_Unordered")
        sess = self.get("sessions").lower()
        if "sticky" in sess:
            mods.add("Session_Sticky")
        elif "local" in sess or "memory" in sess:
            mods.add("Session_LocalMemory")
        roll = self.get("rollout").lower()
        if roll.startswith("rolling"):
            mods.add("RollingDeploy_TwoVersions")
        elif roll.startswith("recreate"):
            mods.add("Deploy_Recreate")
        return sorted(mods)

    def answered_by(self) -> str:
        """"; answered by <client>" when the person's headless answers file (``.deixon/answers.yaml``) gave a value
        or the confirmation, and "; corrected by <who> (<dimensions>)" for each corrected inference (the file's, or a
        person's through confirm_deployment_model); else "" (an elicited answer adds nothing: the label stays as it
        was)."""
        clients = []
        corrected: dict[str, list[str]] = {}
        for d in self.dimensions():
            mt = re.match(r"answered by (.+) \((?:answers\.yaml|driver\.json)\)$", self.values[d].source)
            if mt and mt.group(1) not in clients:
                clients.append(mt.group(1))
            mc = re.match(r"corrected by (.+?), was ", self.values[d].source)
            if mc and self.values[d].status == "answered":
                corrected.setdefault(mc.group(1), []).append(d)
        c = (self.confirmation or {}).get("client") if (self.confirmation or {}).get("via") in ("answers-file",
                                                                                                     "driver-envelope") \
            else None
        if c and c not in clients:
            clients.append(c)
        # a corrected inference (the answers file, or confirm_deployment_model's corrections) is named with what
        # it corrected
        fix = "".join(f"; corrected by {who} ({', '.join(ds)})" for who, ds in corrected.items())
        return (f"; answered by {', '.join(clients)}" if clients else "") + fix

    def label(self) -> str:
        """The profile line every verdict carries."""
        state = "confirmed" if self.confirmed else "UNCONFIRMED"
        if self.kind == "library":
            java = getattr(self, "language", None) == "java"      # a Java library names its JVM
            runtime = (f"java runtime: {self.get('java_runtime') or 'unknown'}" if java else
                       f"python runtime: {self.get('python_runtime') or 'unknown'}")
            return (f"{self.profile} ({state}): a library; used by: {self.get('library_usage') or 'unknown'}; "
                    + runtime + self.answered_by())
        parts = []
        r = self.instance_range()
        if r:
            parts.append(f"{r[0]} replica{'s' if r[1] > 1 else ''}" if r[0] == r[1] else f"{r[0]}–{r[1]} replicas")
        else:
            parts.append("instances unknown")
        if self.get("processes").isdigit():
            parts.append(f"{self.get('processes')} process(es) per instance")
        if self.get("db_engine"):
            iso = self.get("db_isolation") or "isolation unknown"
            parts.append(f"{self.get('db_engine')} {iso.replace('_', '-')}")
        if self.get("messaging"):
            parts.append(f"queue: {self.get('messaging')}")
        parts.append(f"checked with {self.checked_copies()[0]} in-process copies")
        state = "confirmed" if self.confirmed else "UNCONFIRMED"
        return f"{self.profile} ({state}): " + ", ".join(parts) + self.answered_by()

    # -- storage -------------------------------------------------------------------------
    def to_json(self) -> str:
        d = {"service": self.service, "profile": self.profile,
             "values": {k: {f: x for f, x in asdict(v).items() if f != "elicitation" or x is not None}
                        for k, v in sorted(self.values.items())},
             "confirmation": self.confirmation}
        if self.kind != "service":       # a service's file stays as it was before kinds existed
            d["kind"] = self.kind
        if self.language != "python":    # so does a Python model's
            d["language"] = self.language
        return json.dumps(d, indent=1, sort_keys=True)

    @classmethod
    def from_json(cls, text: str) -> "DeploymentModel":
        d = json.loads(text)
        return cls(d["service"], d["profile"], {k: Value(**v) for k, v in d["values"].items()}, d.get("confirmation"),
                   d.get("kind", "service"), language=d.get("language", "python"))

    def text_for_confirmation(self) -> str:
        """Exactly what a person is shown and confirms; stored with the confirmation."""
        kind = " (a library)" if self.kind == "library" else \
            (" (greenfield: no code yet, every value answered)" if self.kind == "greenfield" else "")
        lines = [f"Deployment model for {self.service}, profile {self.profile}{kind}:"]
        for d in self.dimensions():
            v = self.values[d]
            shown = v.value or "(none)"
            lines.append(f"- {d}: {shown}  [{v.status}; {v.source}]")
        return "\n".join(lines)


def parse_corrections(text: str, dimensions) -> tuple[dict[str, str], str | None, str]:
    """A person's corrections to a deployment model (``confirm_deployment_model``): ``<dimension>: <value>`` (or
    ``=``) per line or ``;``-separated item, and ``profile: <profile>`` (also "it is a library", "a server"). Returns
    ({dimension: value}, the corrected profile or None, what could not be read)."""
    dims: dict[str, str] = {}
    profile = None
    rest = []
    for item in re.split(r"[\n;]+", text or ""):
        item = item.strip().strip(".")
        if not item:
            continue
        m = re.match(r"^\s*([A-Za-z_ ]+?)\s*[:=]\s*(.+)$", item)
        key = m.group(1).strip().lower().replace(" ", "_") if m else ""
        if m and key in ("profile", "deployment_profile"):
            profile = m.group(2).strip()
        elif m and key in dimensions:
            dims[key] = m.group(2).strip()
        elif re.search(r"\b(it is|it's|this is) (a |an )?(library|server)\b", item, re.I):
            profile = re.search(r"(library|server)", item, re.I).group(1).lower()
        else:
            rest.append(item)
    return dims, profile, "; ".join(rest)


def usage_kind(text: str) -> str | None:
    """A free-text ``library_usage`` answer read as F2 (a)'s kinds: ``none`` (one thread or task at a time), ``loop``
    (tasks of one event loop), ``threads`` (several threads), ``both``; None when it says none of these. Confirm's
    loop checks read it: "one thread only"
    must not become "includes calls from tasks of one event loop"."""
    t = (text or "").strip().lower()
    if not t:
        return None
    if t in ("none", "loop", "threads", "both"):
        return t
    loop = bool(re.search(r"\b(async|asyncio|event[ -]?loop|loop|tasks?|coroutines?|await)\b", t))
    one = bool(re.search(r"\b(one|single|a single|only one)\s+(thread|caller)\b|\bsingle[- ]threaded\b|"
                         r"\bone thread only\b|\bnot (shared|concurrent)", t))
    several = bool(re.search(r"\b(several|multiple|many|concurrent|parallel|multi[- ]?threaded|"
                             r"different)\s*(threads?)?\b|\bthreads\b|\bthread ?pool\b", t)) and not one
    if loop and several:
        return "both"
    if loop and not re.search(r"\bno (async|asyncio|event loop)\b|\bnot (from )?(an )?(async|event loop)", t):
        return "loop"
    if several:
        return "threads"
    if one:
        return "none"
    return None
