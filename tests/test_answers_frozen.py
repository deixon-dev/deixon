"""In the code mode the answers file counts only when the run began with it.

Otherwise an answers file the agent writes would settle deployment, sharing, usage and scope answers. The rule is a
strict freeze plus a list of what was read. Mechanism:
1. a file frozen by the person's command (or begin_run) is read, and the first-look report lists its answers;
2. a file written after a run began with none, changed after the freeze, or never frozen is not read: its questions
   stay open, and the report and approvals say why;
3. a read before any freeze records a non-counting entry, so a later begin_run cannot freeze the agent's file;
4. sharing and usage answers (QuestionAnswers) follow the same rule.
"""

from __future__ import annotations

import asyncio
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from deixon_engine.deploy.answers import QuestionAnswers, load_answers_file
from deixon_engine.refine import frozen as F
from deixon_engine.survey.policy import Policy
from deixon_engine.survey.report import answers_file_summary, first_look

FIX = Path(__file__).resolve().parent / "fixtures"
ROOT = Path(__file__).resolve().parent.parent
needs_java = pytest.mark.skipif(shutil.which("java") is None, reason="TLC needs Java")

DEV = {"decided_by": {"client": "client-v1", "by": "maintainer", "at": "2026-11-15"},
       "deployment": {"profile": "dev", "confirm": True, "dimensions": {
           "db_replica_reads": "no", "messaging": "at-most-once", "rollout": "recreate",
           "python_runtime": "cpython-gil", "gil_specialisation": "warmed"}},
       "usage": {"shop.inventory.Inventory": "threads"}}


@pytest.fixture
def shop(tmp_path) -> Path:
    dest = tmp_path / "shop"
    shutil.copytree(FIX / "shop", dest)
    return dest


def _write(root: Path, body: dict = DEV) -> None:
    (root / ".deixon" / "answers.yaml").write_text(yaml.safe_dump(body))


def _person_freezes(root: Path) -> dict:
    """The person's freeze command, as a harness runs it when it places the file."""
    r = subprocess.run([sys.executable, "-m", "deixon_engine.refine.frozen", str(root)], capture_output=True,
                       text=True, env={"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/bin:/bin"})
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _look(root: Path) -> dict:
    return first_look(root, "shop", policy=Policy(depth_slices=1, checker_seconds=600))


def _dev_open(r: dict) -> list[str]:
    return [a for a in r["approvals_open"] if a.startswith(("deployment model dev", "dev:"))]


def _begin_run(root: Path) -> dict:
    from deixon_engine.mcp.server import build_server

    class Ctx:                                             # a client with no elicitation channel
        class session:
            client_capabilities = None
            can_send_request = False
    fn = build_server(prerequisite_problems=[])._tool_manager._tools["begin_run"].fn
    return asyncio.run(fn(str(root), ctx=Ctx()))


@needs_java
def test_a_file_the_person_froze_is_read_and_its_answers_are_listed(shop):
    _write(shop)
    assert _person_freezes(shop)["source"] == "person"
    r = _look(shop)
    assert _dev_open(r) == []
    a = r["answers_file"]
    assert a["read"] is True and a["client"] == "client-v1"
    assert "deployment dev: messaging = at-most-once" in a["answers"]
    assert "deployment dev: the model is confirmed" in a["answers"]
    assert "usage: shop.inventory.Inventory = threads" in a["answers"]


@needs_java
def test_a_file_written_after_the_run_began_is_not_read(shop):
    F.freeze(shop)                                         # begin_run: the run begins with no file
    _write(shop)                                           # the agent's file, mid-run
    r = _look(shop)
    assert "deployment model dev is unconfirmed" in _dev_open(r)
    assert r["answers_file"] == {"present": True, "read": False,
                                 "why_not": "written after the run began with no answers file"}
    assert "answers file not read: written after the run began with no answers file" in r["approvals_open"]


@needs_java
def test_a_file_changed_after_the_freeze_is_not_read(shop):
    _write(shop)
    _person_freezes(shop)
    _write(shop, {**DEV, "deployment": {**DEV["deployment"], "dimensions": {
        **DEV["deployment"]["dimensions"], "messaging": "exactly-once"}}})
    r = _look(shop)
    assert "deployment model dev is unconfirmed" in _dev_open(r)
    assert "changed since the run began" in r["answers_file"]["why_not"]


def test_a_file_never_frozen_is_not_read_and_says_how_to_freeze_it(tmp_path):
    (tmp_path / ".deixon").mkdir()
    _write(tmp_path)
    assert answers_file_summary(tmp_path)["why_not"].startswith("not frozen when the run began")
    assert load_answers_file(tmp_path) is None                         # the read itself records first-read
    assert F.record(tmp_path)["source"] == F.FIRST_READ
    assert "read it before any freeze" in F.why_not(tmp_path)


def test_a_read_before_any_freeze_stops_a_later_begin_run_from_freezing_the_agents_file(tmp_path):
    (tmp_path / ".deixon").mkdir()
    _write(tmp_path)                                       # the agent writes the file first
    assert load_answers_file(tmp_path) is None             # some deixon tool reads it
    _begin_run(tmp_path)                                   # then the agent starts the run
    assert F.record(tmp_path)["source"] == F.FIRST_READ and not F.file_counts(tmp_path)
    assert load_answers_file(tmp_path) is None
    _person_freezes(tmp_path)                              # an existing record is never replaced
    assert not F.file_counts(tmp_path)


def test_begin_run_before_any_read_freezes_the_persons_file(tmp_path):
    (tmp_path / ".deixon").mkdir()
    _write(tmp_path)                                       # the person's file, placed before the run
    _begin_run(tmp_path)
    assert F.record(tmp_path)["source"] == "begin_run" and F.file_counts(tmp_path)
    assert load_answers_file(tmp_path)["decided_by"]["client"] == "client-v1"


def test_sharing_and_usage_answers_follow_the_freeze(tmp_path):
    (tmp_path / ".deixon").mkdir()
    F.freeze(tmp_path)                                     # the run begins with no file
    _write(tmp_path)
    assert "usage:shop.inventory.Inventory" not in QuestionAnswers(tmp_path).all()
    (tmp_path / ".deixon" / "answers-frozen.json").unlink()       # a fresh run (the person resets it)
    _person_freezes(tmp_path)
    assert QuestionAnswers(tmp_path).all()["usage:shop.inventory.Inventory"]["answer"] == "threads"


def test_scenario_acceptance_still_reads_the_file_unfrozen(tmp_path):
    (tmp_path / ".deixon").mkdir()
    F.freeze(tmp_path)
    _write(tmp_path)
    assert load_answers_file(tmp_path) is None
    assert load_answers_file(tmp_path, frozen=False)["decided_by"]["client"] == "client-v1"   # audited


def test_the_freeze_command_refuses_without_a_root():
    r = subprocess.run([sys.executable, "-m", "deixon_engine.refine.frozen"], capture_output=True, text=True,
                       env={"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/bin:/bin"})
    assert r.returncode == 2 and "usage" in r.stdout
