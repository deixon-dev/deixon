"""Greenfield NFR encodings: stored assumptions into spec patterns.

Every greenfield dimension that shapes specs has one rule here, named ``nfr:<rule>`` (the names
``deploy/model.NFR_WHY`` cites). The agent records ``step_bounds`` in the parseable shape the question shows
(``flow: N steps, then <retry|fail|shed|...>``); ``placement`` and ``recovery`` stay free text and render as
quoted constraints with ``TODO(agent)`` slots, since locations and data cannot be parsed reliably.

The fragments are patterns to instantiate in the feature specs, not complete modules: each names the flows,
bounds, domains and state it came from, so a reviewer can check the encoding against the stored answer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_BOUND = re.compile(r"([A-Za-z_][\w./-]*)\s*:\s*(\d+)\s*steps?\s*,?\s*then\s+([A-Za-z_][\w-]*)")


@dataclass(frozen=True)
class StepBound:
    flow: str
    steps: int
    on_timeout: str


def parse_step_bounds(value: str) -> tuple[list[StepBound], list[str]]:
    """(bounds, unparsed): the ``flow: N steps, then X`` entries of a ``step_bounds`` answer, in order, plus
    the ``;``-separated segments no entry could be read from (each is owed back to the person)."""
    bounds, unparsed = [], []
    for seg in (s.strip().strip(".") for s in re.split(r";|\n", value or "")):
        if not seg:
            continue
        m = _BOUND.search(seg)
        if m:
            bounds.append(StepBound(m.group(1), int(m.group(2)), m.group(3)))
        else:
            unparsed.append(seg)
    return bounds, unparsed


def parse_flows(value: str) -> list[str]:
    """Critical flows in priority order: comma/newline-separated names."""
    return [s.strip().strip(".") for s in re.split(r",|\n", value or "") if s.strip().strip(".")]


def deadline_pattern(b: StepBound) -> str:
    """TLA+ deadline-counter pattern for one flow (nfr:deadlines): the request completes within ``steps``
    model steps or the timeout action fires."""
    v = b.flow.replace(".", "_").replace("/", "_").replace("-", "_")
    return ("\n".join([
        f"\\* nfr:deadlines ({b.flow}: {b.steps} steps, then {b.on_timeout}).",
        f"\\* A step counter: set {v}_due when the request starts, tick it down per step, fire the",
        f"\\* timeout action at zero. Bound counts model steps, not wall clock.",
        f"Timeout_{v} == \\* TODO(agent): {b.on_timeout} the {b.flow} request and release its resources",
        f"    /\\ {v}_due = 0",
        f"    /\\ {v}_due' = 0  \\* TODO(agent): replace with the {b.on_timeout} effect",
    ]))


def failure_pattern(domain: str) -> str:
    """TLA+ crash/recover + partition/heal patterns for one failure domain (nfr:partitions)."""
    v = re.sub(r"\W+", "_", domain.strip()).strip("_") or "Domain"
    return ("\n".join([
        f"\\* nfr:partitions ({domain}).",
        f"Crash_{v} == \\* TODO(agent): {domain} stops responding; in-flight work is lost or queued",
        f"    /\\ {v}_up",
        f"    /\\ {v}_up' = FALSE",
        f"Recover_{v} == \\* TODO(agent): {domain} restarts; durable state is as nfr:survival says",
        f"    /\\ ~{v}_up",
        f"    /\\ {v}_up' = TRUE",
        f"Partition_{v} == \\* TODO(agent): {domain} splits; each side keeps serving its own reads",
        f"    /\\ {v}_up",
        f"    /\\ {v}_partitioned' = TRUE",
        f"Heal_{v} == \\* TODO(agent): the partition heals; conflicting writes resolve as specified",
        f"    /\\ {v}_partitioned",
        f"    /\\ {v}_partitioned' = FALSE",
    ]))


def topology_facts(placement: str) -> str:
    """Alloy location/replica topology pattern (nfr:topology): the stored placement answer as quoted
    constraints with slots for the location and replica sigs."""
    q = " ".join(placement.split())
    return ("\n".join([
        "// nfr:topology. Stored placement: \"%s\"" % q,
        "// TODO(agent): model each independent location as a sig, each replica with a `location` field,",
        "// and write the multiplicity the answer states, e.g.:",
        "//   fact Placement { all r: Replica | one r.location }",
        "//   assert NoSingleLocation { no r1, r2: Replica | r1 != r2 and r1.location = r2.location }",
    ]))


def survival_facts(recovery: str) -> str:
    """Alloy data-survival pattern (nfr:survival): what a crash keeps, from the stored recovery answer."""
    q = " ".join(recovery.split())
    return ("\n".join([
        "// nfr:survival. Stored recovery: \"%s\"" % q,
        "// TODO(agent): split state into SurvivesCrash (replicated store, disk) and Ephemeral (memory);",
        "// a crash keeps the first and may lose the second:",
        "//   pred crash_keeps[s, s': State] { s'.durable = s.durable }",
    ]))


def scope_note(flows: list[str]) -> str:
    """nfr:scope: which flows the specs cover deeply, in priority order."""
    if not flows:
        return "// nfr:scope: no critical flows recorded."
    return "// nfr:scope: model deeply, in this order: " + "; ".join(flows) + "."


def render_nfr(values: dict[str, str]) -> dict:
    """The NFR encodings for stored greenfield answers (missing/blank answers render as owed notes)."""
    flows = parse_flows(values.get("critical_flows", ""))
    bounds, unparsed = parse_step_bounds(values.get("step_bounds", ""))
    placement, recovery = values.get("placement", "").strip(), values.get("recovery", "").strip()
    tla = [scope_note(flows).replace("//", "\\*")]
    tla += [deadline_pattern(b) for b in bounds]
    if placement:
        tla.append("\\* nfr:partitions: instantiate failure_pattern per domain named below.\n\\* Stored: \"%s\"" % placement)
    else:
        tla.append("\\* nfr:partitions: owed (no placement answer).")
    alloy = [scope_note(flows)]
    alloy.append(topology_facts(placement) if placement else "// nfr:topology: owed (no placement answer).")
    alloy.append(survival_facts(recovery) if recovery else "// nfr:survival: owed (no recovery answer).")
    if unparsed:
        tla.append("\\* nfr:deadlines: unreadable step_bounds segments, owed back: " + "; ".join(unparsed))
    return {"tla": "\n\n".join(tla) + "\n", "alloy": "\n\n".join(alloy) + "\n", "unparsed_step_bounds": unparsed,
            "flows": flows, "bounds": [(b.flow, b.steps, b.on_timeout) for b in bounds]}


def is_deferred(value: str) -> bool:
    """A stored answer that explicitly defers the dimension ("deferred: <reason>"): recorded, non-blocking."""
    return value.strip().lower().startswith("deferred")


def done_reasons(root: str | Path, service: str = "system", profile: str = "default") -> list[str]:
    """Why the greenfield NFR pass is not done: each unknown assumption of the stored greenfield model.
    No stored model means no NFR pass ran (a single-feature doc): nothing owed. Deferred dimensions pass."""
    from ..deploy.store import DeploymentStore
    from ..errors import Refusal
    st = DeploymentStore(root)
    if not st.path(service, profile).exists():
        return []
    from ..deploy.store import apply_answers_file
    from .frozen import file_counts, late
    use_file = file_counts(root)          # a file the run did not begin with answers nothing here
    try:
        m = apply_answers_file(st.load_stored(service, profile), root, with_file=use_file)
    except Refusal:
        return []
    if m.kind != "greenfield":
        return []
    m = _corrected(st, root, service, profile, m, with_file=use_file)
    owed = [f"NFR assumption owed: {d} (answer it, or defer with a reason)" for d in m.unknown()]
    for d in m.dimensions():
        v = m.values[d]
        el = v.elicitation or {}
        if v.status == "answered" and el.get("via") == "answers-file" and late(root, el) is not False:
            owed.append(f"NFR assumption owed: {d} (answered from an answers file the run did not begin with: ask "
                        "the person with ask_deployment_question)")
    return owed


def _corrected(st, root, service: str, profile: str, m, *, with_file: bool = True):
    """When the answers file or driver envelope names another profile for this proposal (
    ``file_profile``), its answers are for this proposal: fill them in under the corrected profile. Without this the
    gate read the proposal as the bare profile, so an envelope (or answers file) saying ``profile: library`` left
    every greenfield assumption owed forever while ``confirm_deployment_model`` already followed the correction."""
    from dataclasses import replace
    from ..deploy.store import apply_answers_file, file_profile
    fix = file_profile(root, service, profile, with_file=with_file)
    if fix is None:
        return m
    return apply_answers_file(replace(st.load_stored(service, profile), profile=fix["profile"]), root,
                              with_file=with_file)


#: Deployment dimensions that become NFR requirements (E2): answered
#: values are written to the requirements document's NFR section, each carried
#: by the golden copy's profile. Runtimes are toolchain assumptions, not product
#: requirements, so they stay out.
NFR_DIMENSIONS = ("instances", "processes", "threads", "db_engine", "db_isolation",
                  "db_replica_reads", "cache", "sessions", "messaging", "failure",
                  "rollout")

_NFR_TEMPLATES = {
    "instances": "The service runs {v} replicas.",
    "processes": "Each replica runs {v} processes.",
    "threads": "Each process runs {v} threads.",
    "db_engine": "State is stored in {v}.",
    "db_isolation": "The database runs at {v} isolation.",
    "db_replica_reads": "Replica reads are {v}.",
    "cache": "Caching is {v}.",
    "sessions": "Sessions are {v}.",
    "messaging": "Messaging is {v}.",
    "failure": "The service survives {v}.",
    "rollout": "Deploys roll out {v}.",
}


def deployment_nfr(model) -> list[tuple[str, str]]:
    """(dimension, sentence) for each answered, non-deferred deployment dimension
    of a deployment model. Inferred and unknown values stay out: only what the
    person confirmed becomes a requirement."""
    out = []
    for dim in NFR_DIMENSIONS:
        v = model.values.get(dim)
        if v is None or v.status != "answered" or is_deferred(v.value):
            continue
        out.append((dim, _NFR_TEMPLATES[dim].format(v=v.value.strip())))
    return out


def append_nfr_bullets(requirements, bullets: list[tuple[str, str]]) -> list[str]:
    """Append deployment bullets to the requirements document's NFR section,
    numbered NFR-(max+1) up (NFR-0 when none exist). Returns the assigned ids.
    A missing NFR section is appended; the rest of the document is untouched."""
    from pathlib import Path as _Path
    import re as _re
    path = _Path(requirements)
    text = path.read_text()
    ids = [int(m.group(1)) for m in _re.finditer(r"^-\s*NFR-(\d+)\.", text, _re.M)]
    nxt = max(ids, default=-1) + 1
    lines, assigned = text.rstrip("\n").splitlines(), []
    if not any(_re.match(r"^#{2,}\s*NFR\b", l, _re.I) for l in lines):
        lines += ["", "## NFR (system-wide)", ""]
    for dim, sentence in bullets:
        rid = f"NFR-{nxt}"
        nxt += 1
        lines.append(f"- {rid}. [deployment:{dim}] {sentence}")
        assigned.append(rid)
    path.write_text("\n".join(lines) + "\n")
    return assigned
