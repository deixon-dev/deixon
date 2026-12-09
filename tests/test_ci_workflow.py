"""The CI workflow's safety properties: pinned actions, a read-only token outside the publishing jobs, and a release
path that publishes nothing untested.

Three things it holds:
  * `release` runs only for a v* tag, after `full`, through PyPI trusted publishing, with no stored secret.
  * `full` has the time and the runner-sized workers to finish on a small runner, so a tag's run is not cancelled
    at its own timeout and skipped past `release`.
  * `publish` is the manual, token-free way out when `full` cannot complete: reachable only by naming a tag on an
    explicit dispatch input, it repeats the release gate (check out that tag, build the wheel, smoke it in a fresh
    venv, hold the tag against the package version) before it publishes anything, and it is the only thing a
    publish dispatch runs.

Each check is a function over the parsed workflow; the planted-fault tests show each one fires (Rule 2).
"""
import re
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml"
_PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
# The only jobs allowed a writable token: they create the GitHub release and request the PyPI identity token.
PUBLISHING_JOBS = ("release", "publish")
PUBLISH_ACTION = "pypa/gh-action-pypi-publish@"


def _load() -> dict:
    return yaml.safe_load(WORKFLOW.read_text())


def _triggers(wf: dict) -> dict:
    # YAML 1.1 reads the bare key `on` as the boolean True.
    return wf.get("on") or wf.get(True) or {}


def unpinned_actions(wf: dict) -> list[str]:
    return [s["uses"] for job in wf["jobs"].values() for s in job.get("steps", [])
            if "uses" in s and not _PINNED.match(s["uses"])]


def write_permissions_outside_publishing(wf: dict) -> list[str]:
    bad = [f"workflow: {k}={v}" for k, v in (wf.get("permissions") or {}).items() if v != "read"]
    if wf.get("permissions") in (None, "write-all"):
        bad.append("workflow: permissions not limited")
    for name, job in wf["jobs"].items():
        if name not in PUBLISHING_JOBS:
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


def full_budget_problems(wf: dict) -> list[str]:
    """A tag's `full` run has one job: finish, so `release` is reached. A 120-minute limit stopped the last tag at
    its own timeout, before `release` could run; and a worker count not tied to the runner's cores makes a small
    runner slower rather than faster."""
    job = wf["jobs"]["full"]
    problems = []
    timeout = job.get("timeout-minutes") or 0
    if timeout < 300:
        problems.append(f"full timeout {timeout} minutes")
    suites = [str(s.get("run", "")) for s in job.get("steps", []) if "pytest" in str(s.get("run", ""))]
    if not suites:
        problems.append("full runs no pytest")
        return problems
    # `-n auto` sizes the workers to the cores in front of it. A fixed count (4, say) or `-n0` does not, and both
    # look like "some worker count" to a looser check.
    if not any(re.search(r"(?:^|\s)-n\s*=?\s*auto\b", s) for s in suites):
        problems.append("full does not size its workers to the runner")
    if not any("--durations" in s for s in suites):
        problems.append("full no longer reports durations")
    return problems


def publish_path_problems(wf: dict) -> list[str]:
    """The manual publish path: no stored secret, an explicit dispatch input, and the release gate repeated."""
    job = wf["jobs"].get("publish")
    if job is None:
        return ["no publish job"]
    problems = []
    dispatch = _triggers(wf).get("workflow_dispatch") or {}
    inputs = (dispatch.get("inputs") or {}) if isinstance(dispatch, dict) else {}
    if "publish_tag" not in inputs:
        problems.append("no publish_tag dispatch input")
    if job.get("if") != "github.event_name == 'workflow_dispatch' && inputs.publish_tag != ''":
        problems.append("publish is not limited to an explicit dispatch input")
    if job.get("needs"):
        problems.append(f"publish waits for {job['needs']}: it is the way out when full cannot finish")
    if "password" in str(job) or "secrets." in str(job):
        problems.append("publish uses a stored secret")
    perms = job.get("permissions") or {}
    if set(perms) != {"contents", "id-token"}:
        problems.append(f"publish permissions {sorted(perms)}")
    if (job.get("environment") or {}).get("name") != "pypi":
        problems.append("publish does not run under the pypi environment")
    # One dispatch names one tag, and one job publishes it: `full` must not also run for a publish dispatch, or a
    # dispatch made on a tag's ref would reach `release` as well.
    if "inputs.publish_tag" not in str(wf["jobs"]["full"].get("if", "")):
        problems.append("full also runs on a publish dispatch")
    steps = job.get("steps", [])
    if not any((s.get("with") or {}).get("ref") == "${{ inputs.publish_tag }}" for s in steps):
        problems.append("publish does not check out the tag it was given")
    publishers = [s for s in steps if str(s.get("uses", "")).startswith(PUBLISH_ACTION)]
    if not publishers:
        problems.append("publish does not use the PyPI publisher action")
    elif not (publishers[0].get("with") or {}).get("skip-existing"):
        problems.append("publish does not skip a version already on PyPI")
    runs = " ".join(str(s.get("run", "")) for s in steps)
    if "python -m build --wheel" not in runs:
        problems.append("publish does not build the wheel from that tag")
    if "pip install dist/*.whl" not in runs:
        problems.append("publish does not smoke the wheel in a fresh venv")
    if 'test "$PUBLISH_TAG" = "v$v"' not in runs:
        problems.append("publish does not check the tag against the package version")
    if "gh release create" not in runs:
        problems.append("publish does not create the GitHub release")
    return problems


def test_actions_are_pinned_to_commits():
    assert unpinned_actions(_load()) == []


def test_only_the_publishing_jobs_can_write():
    assert write_permissions_outside_publishing(_load()) == []


def test_release_runs_only_for_a_tested_tag():
    assert release_gate_problems(_load()) == []


def test_full_has_time_to_finish_on_a_small_runner():
    assert full_budget_problems(_load()) == []


def test_publish_is_token_free_and_limited_to_a_named_tag():
    assert publish_path_problems(_load()) == []


def test_the_checks_fire_on_planted_faults():
    wf = _load()
    wf["jobs"]["fast"]["steps"].append({"uses": "actions/checkout@v7"})
    assert unpinned_actions(wf) == ["actions/checkout@v7"]

    wf = _load()
    wf["jobs"]["fast"]["permissions"] = {"contents": "write"}
    wf["permissions"] = {"contents": "write"}
    assert len(write_permissions_outside_publishing(wf)) == 2

    wf = _load()
    wf["jobs"]["release"]["needs"] = "fast"
    wf["jobs"]["release"]["if"] = "always()"
    wf["jobs"]["release"]["permissions"]["packages"] = "write"
    wf["jobs"]["release"]["steps"].append({"with": {"password": "${{ secrets.PYPI_TOKEN }}"}})
    wf["jobs"]["full"]["steps"] = [s for s in wf["jobs"]["full"]["steps"]
                                   if "GITHUB_REF_NAME" not in str(s.get("run", ""))]
    assert len(release_gate_problems(wf)) == 5


def test_the_full_budget_checks_fire_on_planted_faults():
    # The old 120-minute limit, which cancelled the last tag's run.
    wf = _load()
    wf["jobs"]["full"]["timeout-minutes"] = 120
    assert full_budget_problems(wf) == ["full timeout 120 minutes"]

    # The old fixed worker count, and no durations reported.
    wf = _load()
    for step in wf["jobs"]["full"]["steps"]:
        if "pytest" in str(step.get("run", "")):
            step["run"] = "python -m pytest -q -p no:cacheprovider -rfE"
    assert full_budget_problems(wf) == ["full does not size its workers to the runner",
                                        "full no longer reports durations"]

    # A fixed count is not sizing to the runner either: the file's own addopts ask for 4.
    wf = _load()
    for step in wf["jobs"]["full"]["steps"]:
        if "pytest" in str(step.get("run", "")):
            step["run"] = str(step["run"]).replace("-n auto", "-n 4")
    assert full_budget_problems(wf) == ["full does not size its workers to the runner"]

    # Nor is running it serially.
    wf = _load()
    for step in wf["jobs"]["full"]["steps"]:
        if "pytest" in str(step.get("run", "")):
            step["run"] = str(step["run"]).replace("-n auto", "-n0")
    assert full_budget_problems(wf) == ["full does not size its workers to the runner"]

    wf = _load()
    wf["jobs"]["full"]["steps"] = [s for s in wf["jobs"]["full"]["steps"]
                                   if "pytest" not in str(s.get("run", ""))]
    assert full_budget_problems(wf) == ["full runs no pytest"]


def _planted_publish_faults():
    """One workflow per fault, each breaking exactly the property its expected message names."""
    wf = _load()
    del wf["jobs"]["publish"]
    yield wf, "no publish job"

    # No dispatch input at all: the job is unreachable.
    wf = _load()
    del _triggers(wf)["workflow_dispatch"]["inputs"]["publish_tag"]
    yield wf, "no publish_tag dispatch input"

    # Reachable by a tag push or an ordinary dispatch, not only by naming a tag.
    wf = _load()
    wf["jobs"]["publish"]["if"] = "always()"
    yield wf, "publish is not limited to an explicit dispatch input"

    # Waiting for `full` is what leaves a tag stuck in the first place.
    wf = _load()
    wf["jobs"]["publish"]["needs"] = "full"
    yield wf, "publish waits for full: it is the way out when full cannot finish"

    # A stored token is exactly what this path exists to remove.
    wf = _load()
    wf["jobs"]["publish"]["steps"].append({"with": {"password": "${{ secrets.PYPI_TOKEN }}"}})
    yield wf, "publish uses a stored secret"

    wf = _load()
    wf["jobs"]["publish"]["permissions"]["packages"] = "write"
    yield wf, "publish permissions ['contents', 'id-token', 'packages']"

    wf = _load()
    wf["jobs"]["publish"]["environment"]["name"] = "release"
    yield wf, "publish does not run under the pypi environment"

    # A dispatch on a tag's ref would run `full` and then `release` as well as `publish`.
    wf = _load()
    wf["jobs"]["full"]["if"] = "github.event_name == 'workflow_dispatch' || startsWith(github.ref, 'refs/tags/v')"
    yield wf, "full also runs on a publish dispatch"

    wf = _load()
    for step in wf["jobs"]["publish"]["steps"]:
        (step.get("with") or {}).pop("ref", None)
    yield wf, "publish does not check out the tag it was given"

    wf = _load()
    wf["jobs"]["publish"]["steps"] = [s for s in wf["jobs"]["publish"]["steps"]
                                      if not str(s.get("uses", "")).startswith(PUBLISH_ACTION)]
    yield wf, "publish does not use the PyPI publisher action"

    wf = _load()
    for step in wf["jobs"]["publish"]["steps"]:
        (step.get("with") or {}).pop("skip-existing", None)
    yield wf, "publish does not skip a version already on PyPI"

    wf = _load()
    wf["jobs"]["publish"]["steps"] = [s for s in wf["jobs"]["publish"]["steps"]
                                      if "python -m build --wheel" not in str(s.get("run", ""))]
    yield wf, "publish does not build the wheel from that tag"

    wf = _load()
    wf["jobs"]["publish"]["steps"] = [s for s in wf["jobs"]["publish"]["steps"]
                                      if "pip install dist/*.whl" not in str(s.get("run", ""))]
    yield wf, "publish does not smoke the wheel in a fresh venv"

    wf = _load()
    wf["jobs"]["publish"]["steps"] = [s for s in wf["jobs"]["publish"]["steps"]
                                      if '"v$v"' not in str(s.get("run", ""))]
    yield wf, "publish does not check the tag against the package version"

    wf = _load()
    for step in wf["jobs"]["publish"]["steps"]:
        if "gh release create" in str(step.get("run", "")):
            step["run"] = "echo nothing to do"
    yield wf, "publish does not create the GitHub release"


def test_the_publish_path_checks_fire_on_planted_faults():
    for wf, expected in _planted_publish_faults():
        assert publish_path_problems(wf) == [expected]
