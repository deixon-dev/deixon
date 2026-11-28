"""The skeleton called ``@dataclass`` fields class attributes.

A ``@dataclass class Job`` declares ``attempts: int = 0`` and ``state: str = NEW``; the per-slice skeleton
tagged both "per class: shared by every instance in the process (a class attribute ...)", and the user had to
overrule it: a record class's fields are set on every instance by the generated ``__init__``. Dataclass, attrs and
NamedTuple fields are now per instance. Controls: a ``ClassVar`` and an unannotated name in a dataclass body, and an
annotated class attribute of a plain class, stay class-level.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from deixon_engine.index.python import build_index
from deixon_engine.mcp.server import build_server
from deixon_engine.skeleton.tla import class_level

JOBS = '''import attr
import attrs
from dataclasses import dataclass, field
from typing import ClassVar, NamedTuple


@dataclass
class Job:
    id: int
    attempts: int = 0
    state: str = "new"
    tags: list = field(default_factory=list)
    registry: ClassVar[dict] = {}
    created = []


@dataclass(frozen=False)
class Lease:
    owner: str = ""


@attr.s
class Old:
    count = attr.ib(default=0)
    shared = {}


@attrs.define
class New:
    count: int = 0


class Point(NamedTuple):
    x: int = 0


class Plain:
    shared: dict = {}
    hits = []

    def note(self, k):
        self.shared[k] = 1
        self.hits.append(k)


class Store:
    def __init__(self):
        self.jobs = {}

    def take(self, job_id):
        job = self.jobs[job_id]
        job.attempts += 1
        job.state = "leased"
        Plain.shared[job_id] = job

    def kick(self, job_id):
        job = self.jobs[job_id]
        job.attempts = 0
        job.state = "ready"
        Plain.shared.pop(job_id, None)
'''


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


@pytest.fixture
def repo(tmp_path) -> Path:
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "record tests run outside a run")
    (tmp_path / "rq").mkdir()
    (tmp_path / "rq" / "__init__.py").write_text("")
    (tmp_path / "rq" / "jobs.py").write_text(JOBS)
    return tmp_path


@pytest.mark.parametrize("ref", ["rq.jobs.Job.attempts", "rq.jobs.Job.state", "rq.jobs.Job.tags",
                                 "rq.jobs.Lease.owner", "rq.jobs.Old.count", "rq.jobs.New.count",
                                 "rq.jobs.Point.x"])
def test_record_fields_are_per_instance(repo, ref):
    assert class_level(build_index(repo), ref) is None              # unfixed: "a class attribute: ... shares one"


@pytest.mark.parametrize("ref", ["rq.jobs.Job.registry", "rq.jobs.Job.created", "rq.jobs.Old.shared",
                                 "rq.jobs.Plain.shared", "rq.jobs.Plain.hits"])
def test_control_class_attributes_stay_class_level(repo, ref):
    why = class_level(build_index(repo), ref)
    assert why is not None and why.startswith("a class attribute: assigned in the class body of"), why


def test_the_skeleton_tags_dataclass_fields_per_instance(repo):
    # a slice whose state names the fields (``job`` is an untyped local)
    (repo / ".deixon" / "slices").mkdir(parents=True)
    (repo / ".deixon" / "slices" / "own-jobs.yaml").write_text(
        "id: own-jobs\nfunctions:\n- rq.jobs.Store.take\n- rq.jobs.Store.kick\nstate:\n- rq.jobs.Job.attempts\n"
        "- rq.jobs.Job.state\n- rq.jobs.Plain.shared\n")
    out = _tool("generate_skeleton")(root=str(repo), bundle="rq", slice="own-jobs", module="Jobs")
    assert "text" in out, out
    cl = out.get("class_level", {})
    assert "rq.jobs.Job.attempts" not in cl and "rq.jobs.Job.state" not in cl, cl
    text = out["text"].splitlines()                 # each variable: its @code line, then its sharing tag
    lines = {l.split("@code", 1)[-1].strip(): text[k + 1] for k, l in enumerate(text) if "@code" in l}
    attempts = next(l for k, l in lines.items() if k.startswith("rq.jobs.Job.attempts"))
    assert "per instance" in attempts and "per class" not in attempts, attempts
    shared = next(l for k, l in lines.items() if k.startswith("rq.jobs.Plain.shared"))   # the control
    assert "per class: shared by every instance" in shared, shared
