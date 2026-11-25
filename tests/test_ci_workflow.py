"""The CI workflow's safety properties: pinned actions, a read-only token outside the release job, and a release
job that only runs for a v* tag after the full suite and release gate pass.

Each check is a function over the parsed workflow; the planted-fault tests show each one fires (Rule 2).
"""
import re
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml"
_PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")


def _load() -> dict:
    return yaml.safe_load(WORKFLOW.read_text())


def unpinned_actions(wf: dict) -> list[str]:
    return [s["uses"] for job in wf["jobs"].values() for s in job.get("steps", [])
            if "uses" in s and not _PINNED.match(s["uses"])]


def write_permissions_outside_release(wf: dict) -> list[str]:
    bad = [f"workflow: {k}={v}" for k, v in (wf.get("permissions") or {}).items() if v != "read"]
    if wf.get("permissions") in (None, "write-all"):
        bad.append("workflow: permissions not limited")
    for name, job in wf["jobs"].items():
        if name != "release":
            bad += [f"{name}: {k}={v}" for k, v in (job.get("permissions") or {}).items() if v != "read"]
    return bad


def release_gate_problems(wf: dict) -> list[str]:
    job = wf["jobs"].get("release")
    if job is None:
        return ["no release job"]
    problems = []
    if job.get("needs") != "full":
        problems.append("release does not wait for full")
    if job.get("if") != "startsWith(github.ref, 'refs/tags/v')":
        problems.append("release is not limited to v* tags")
    perms = job.get("permissions") or {}
    if set(perms) != {"contents", "id-token"}:
        problems.append(f"release permissions {sorted(perms)}")
    if "password" in str(job) or "secrets." in str(job):
        problems.append("release uses a stored secret")
    full_steps = " ".join(str(s.get("run", "")) for s in wf["jobs"]["full"]["steps"])
    if 'test "$GITHUB_REF_NAME" = "v$v"' not in full_steps:
        problems.append("full does not check the tag against the package version")
    return problems


def test_actions_are_pinned_to_commits():
    assert unpinned_actions(_load()) == []


def test_only_the_release_job_can_write():
    assert write_permissions_outside_release(_load()) == []


def test_release_runs_only_for_a_tested_tag():
    assert release_gate_problems(_load()) == []


def test_the_checks_fire_on_planted_faults():
    wf = _load()
    wf["jobs"]["fast"]["steps"].append({"uses": "actions/checkout@v7"})
    assert unpinned_actions(wf) == ["actions/checkout@v7"]

    wf = _load()
    wf["jobs"]["fast"]["permissions"] = {"contents": "write"}
    wf["permissions"] = {"contents": "write"}
    assert len(write_permissions_outside_release(wf)) == 2

    wf = _load()
    wf["jobs"]["release"]["needs"] = "fast"
    wf["jobs"]["release"]["if"] = "always()"
    wf["jobs"]["release"]["permissions"]["packages"] = "write"
    wf["jobs"]["release"]["steps"].append({"with": {"password": "${{ secrets.PYPI_TOKEN }}"}})
    wf["jobs"]["full"]["steps"] = [s for s in wf["jobs"]["full"]["steps"]
                                   if "GITHUB_REF_NAME" not in str(s.get("run", ""))]
    assert len(release_gate_problems(wf)) == 5
