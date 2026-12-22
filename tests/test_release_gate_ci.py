"""The release receipt, checked in the build that publishes, and the check that makes a tag rule bite.

`tools/release/verify_receipt.py` is what the publishing jobs run. The receipt is a JSON file a person can write,
so nothing in it is taken as true: the commit is the tag's own and **all 40 hex** of it, the wheel digest is the one
measured from the wheel this run built, the release number is the one being cut or published, the gate summaries
are read, and the signer must be one of the named reviewers configured for the repository.
`test_the_workflow_verifies_the_receipt_where_a_release_happens` is the other half: it reads the workflow and shows
the step in place, before the upload, in **both** jobs -- a receipt checked only on the manual path leaves a plain
tag push publishing without one.

The second half of this file is `.github/workflows/release-gate.yml`, the status check a `v*` tag rule can require.
Each claim is read from that workflow and each is planted in `GATE_MUTATIONS`: the job name and the status context
are one name and the status is posted on the commit; the final status step runs on failure and posts the job's own
verdict; the pending status is posted before anything is verified; `gate`, `cut-release` and `publish` each run the
verifier, none runs it with `continue-on-error`, and each step is read as shell -- the verifier is invoked, its exit
is the step's, and no `if:`, `|| true`, `exit 0` or `echo` can stand in for it; the commit and the release number are
the ones the job holds; the gate runs on release branches and a dispatch from anywhere else is refused; a cut refuses
without a green status, checks the version exactly, compares the wheel's version with the one it cuts, and adopts an
existing tag only when its draft is found in the release list; a failed or cancelled cut leaves no tag and no draft
behind, and deletes only what it created; the receipt is uploaded before anything publishes and `publish` finds the
release in the list of releases because the cut makes a draft, refusing when two carry the tag; one dispatch never
both cuts and publishes; the gate stays read-only and reads a published carrier, the build toolchain is pinned, and
the header claims no enforcement this plan lacks and lists the settings a release depends on, including PyPI's
trusted publisher for this file's name and the ruleset check's source. A row proves both halves -- the shipped
workflow passes the check, and the edit makes the check report the sentence that names the fault -- so a check here
cannot rot into prose.

Three of those claims are facts about GitHub rather than about the YAML, and the YAML alone cannot carry them:
**a draft release's tag is created when the release is published**, so `gh release create --draft` leaves no
`git/ref/tags/v*` behind; `git/ref/tags/{tag}` answers for a published release only; and a **draft** is listed only
to a token with push access. So the steps that read them are *run*: `_sandbox` builds a tree with one wheel, a
receipt, a verifier that exits what the test says, and a stand-in `gh` whose answers come from a JSON world, and
`resume_problems` / `publish_one_release_problems` / `test_a_verify_step_fails_when_the_verifier_refuses` run the
step as the runner would and read its exit code. The stub's `git/ref/tags/` answer is **404 while the world holds a
draft and no tag ref**, which is the platform fact this whole file now turns on: a resume branch that trusted the ref
would make a second draft, and the world that says so is a fixture rather than an assumption.
"""

import ast
import fnmatch
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "release" / "verify_receipt.py"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
GATE = ROOT / ".github" / "workflows" / "release-gate.yml"

WHEEL = "03d4a1b65c1e9dc50c85957a16f4b3b433b0a3a0ac731948ab353162a884ad8e"
COMMIT = "b0b6ffca2c7227f36ef8ec30fca2b628d15d0f5d"
SIGNERS = "evaluator,release-reviewer"


def _load():
    spec = importlib.util.spec_from_file_location("verify_receipt_tool", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


verify_receipt = _load()

CHECK_READY = ROOT / "tools" / "release" / "check_publish_ready.py"


def _load_ready():
    spec = importlib.util.spec_from_file_location("check_publish_ready_tool", CHECK_READY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_publish_ready = _load_ready()


def _receipt(**over) -> dict:
    """A receipt that verifies, plus whatever a test wants wrong with it."""
    data = {
        "receipt": "deixon release receipt",
        "format": 1,
        "release": "0.7.0",
        "candidate": {"engine_git": COMMIT, "wheel_sha256": WHEEL},
        "gates": [{"name": name, "exit": 0, "summary": f"pass: {name} held"}
                  for name in ("adequacy", "matrix", "gap-ledger", "battery")],
        "ledger": {"ranks": 79, "counts": {"landed-and-run": 79}},
        "battery": {"capabilities": ["suite-adequacy"],
                    "cells": [{"id": "suite-adequacy/unit[gap=R01-C10.6]", "exit": 0,
                               "signature": {"evaluator": "evaluator", "independent": True,
                                             "date": "2026-12-13"}}]},
        "inputs": {"ledger": {"path": "release/gap-ledger.yaml", "sha256": "a" * 64}},
        "digest": "b" * 64,
        "signature": {"reviewer": "evaluator", "role": "reviewer", "independent": True,
                      "date": "2026-12-13"},
        "written_at": "2026-12-13T12:00:00+00:00",
    }
    data.update(over)
    return data


def _expanded_receipt(**over) -> dict:
    """A format-1 receipt with the extended gate set, as the producer writes it for a release at 0.8.0."""
    gates = [{"name": name, "exit": 0, "summary": f"pass: {name} held"}
             for name in ("adequacy", "matrix", "gap-ledger", "battery",
                          "readiness", "engine-suite", "lockstep", "owner-auth")]
    data = _receipt(release="0.8.0", gates=gates)
    data.update(over)
    return data


def _run(tmp_path, receipt=None, wheel: str = WHEEL, commit: str = COMMIT, signers: str = SIGNERS):
    path = tmp_path / "RELEASE-OK.json"
    path.write_text(json.dumps(receipt if receipt is not None else _receipt()))
    return verify_receipt.main([str(path), "--tag-commit", commit, "--wheel", wheel, "--signers", signers])


def test_a_receipt_for_this_tag_and_this_wheel_verifies(tmp_path, capsys):
    assert _run(tmp_path) == 0
    assert "pass:" in capsys.readouterr().out


def test_the_wheel_is_measured_from_the_file_this_run_built(tmp_path):
    wheel = tmp_path / "deixon_engine-0.7.0-py3-none-any.whl"
    wheel.write_bytes(b"the wheel this run built")
    path = tmp_path / "RELEASE-OK.json"
    path.write_text(json.dumps(_receipt(candidate={"engine_git": COMMIT,
                                                   "wheel_sha256": hashlib.sha256(wheel.read_bytes()).hexdigest()})))
    assert verify_receipt.main([str(path), "--tag-commit", COMMIT, "--wheel-file", str(wheel),
                                "--signers", SIGNERS]) == 0
    # and the same receipt against another wheel's bytes does not
    other = tmp_path / "other.whl"
    other.write_bytes(b"a wheel somebody else built")
    assert verify_receipt.main([str(path), "--tag-commit", COMMIT, "--wheel-file", str(other),
                                "--signers", SIGNERS]) == 2


@pytest.mark.parametrize("field, value, rule", [
    ("commit", "f" * 40, "candidate-mismatch"),
    ("wheel", "c" * 64, "candidate-mismatch"),
])
def test_a_receipt_for_another_pair_is_refused(tmp_path, capsys, field, value, rule):
    kwargs = {"commit": value} if field == "commit" else {"wheel": value}
    assert _run(tmp_path, **kwargs) == 2
    assert rule in capsys.readouterr().out


def test_a_seven_hex_abbreviation_is_not_the_commit(tmp_path, capsys):
    """F5: CI demands all 40 hex. Seven name a commit only while no other commit begins with the same seven.

    The abbreviation matched (`same_commit` expanded it), so a receipt could certify a commit it named to nobody:
    `0b6ffca` is a prefix of every commit that shares it, and the reader of the receipt holds nothing they can look
    up. The full form is the only spelling this script accepts, and the same rule applies to the commit CI is
    handed.
    """
    abbreviated = _receipt(candidate={"engine_git": COMMIT[:7], "wheel_sha256": WHEEL})
    assert _run(tmp_path, abbreviated) == 2
    assert "candidate-mismatch" in capsys.readouterr().out
    # ... and the commit CI is handed is held to the same form: an abbreviation is not the tag's commit either
    assert _run(tmp_path, commit=COMMIT[:7]) == 2
    assert "candidate-mismatch" in capsys.readouterr().out
    # the full form, both sides, is what passes
    assert _run(tmp_path) == 0


def test_a_receipt_for_another_release_number_is_refused(tmp_path, capsys):
    """F5: the receipt is bound to the version being cut, not only to the commit and the wheel.

    One commit can be cut twice -- a fix-forward version, a re-tag -- and a receipt that certifies 0.6.0 is not a
    statement about 0.7.0. The caller names the release it is cutting or publishing; a receipt carrying another
    number, or none, is refused.
    """
    path = tmp_path / "RELEASE-OK.json"
    path.write_text(json.dumps(_receipt()))
    argv = [str(path), "--tag-commit", COMMIT, "--wheel", WHEEL, "--signers", SIGNERS]
    assert verify_receipt.main(argv + ["--release", "0.7.0"]) == 0
    assert verify_receipt.main(argv + ["--release", "0.8.0"]) == 2
    assert "release-mismatch" in capsys.readouterr().out
    path.write_text(json.dumps(_receipt(release="")))
    assert verify_receipt.main(argv + ["--release", "0.7.0"]) == 2
    assert "release-mismatch" in capsys.readouterr().out


def test_a_receipt_missing_a_gate_is_refused(tmp_path, capsys):
    receipt = _receipt(gates=[gate for gate in _receipt()["gates"] if gate["name"] != "battery"])
    assert _run(tmp_path, receipt) == 2
    assert "gate-missing" in capsys.readouterr().out


def test_a_gate_with_no_summary_is_refused(tmp_path, capsys):
    """A gate that says nothing is not a verdict, and the recorded sentence is what a reader is owed."""
    gates = [dict(gate) for gate in _receipt()["gates"]]
    gates[0]["summary"] = "  "
    assert _run(tmp_path, _receipt(gates=gates)) == 2
    assert "no summary for adequacy" in capsys.readouterr().out


def test_a_failing_gate_is_refused(tmp_path, capsys):
    gates = [dict(gate) for gate in _receipt()["gates"]]
    gates[2]["exit"] = 1
    assert _run(tmp_path, _receipt(gates=gates)) == 2
    assert "gap-ledger exit 1" in capsys.readouterr().out


def test_a_ledger_numbering_fewer_than_the_rule_is_refused(tmp_path, capsys):
    assert _run(tmp_path, _receipt(ledger={"ranks": 3})) == 2
    assert "ledger-short" in capsys.readouterr().out


def test_a_receipt_with_no_battery_cell_is_refused(tmp_path, capsys):
    assert _run(tmp_path, _receipt(battery={"capabilities": ["suite-adequacy"], "cells": []})) == 2
    assert "battery-empty" in capsys.readouterr().out


@pytest.mark.parametrize("who", ["Ashit Patel", "claude", "AI coding agent", "deixon-engineer"])
def test_a_signer_outside_the_allow_list_is_refused(tmp_path, capsys, who):
    """The bar is an allow-list of named reviewers, not a deny-list of words: an unknown name is the refusal."""
    signature = {"reviewer": who, "role": "reviewer", "independent": True, "date": "2026-12-13"}
    assert _run(tmp_path, _receipt(signature=signature)) == 2
    assert "not one of the reviewers allowed to sign" in capsys.readouterr().out


@pytest.mark.parametrize("signature, says", [
    ({"reviewer": "evaluator", "role": "reviewer", "independent": False, "date": "2026-12-13"},
     "independent"),
    ({"reviewer": "evaluator", "role": "reviewer", "independent": True}, "undated"),
    ({"reviewer": "evaluator", "role": "engineer", "independent": True, "date": "2026-12-13"}, "only a reviewer"),
    ({"role": "reviewer", "independent": True, "date": "2026-12-13"}, "names no reviewer"),
])
def test_a_signature_that_does_not_bind_is_refused(tmp_path, capsys, signature, says):
    assert _run(tmp_path, _receipt(signature=signature)) == 2
    assert says in capsys.readouterr().out


def test_an_empty_allow_list_refuses_everything(tmp_path, capsys, monkeypatch):
    """Fail closed when a caller asks for nobody: with no named reviewer configured, no receipt passes."""
    monkeypatch.delenv("RELEASE_SIGNERS", raising=False)
    (tmp_path / "RELEASE-OK.json").write_text(json.dumps(_receipt()))
    assert verify_receipt.main([str(tmp_path / "RELEASE-OK.json"), "--tag-commit", COMMIT, "--wheel", WHEEL,
                                "--signers", ""]) == 2
    assert "names no reviewer" in capsys.readouterr().out


def test_a_receipt_of_another_format_is_refused(tmp_path, capsys):
    assert _run(tmp_path, _receipt(format=2)) == 2
    assert "unreadable" in capsys.readouterr().out


def _jobs() -> dict:
    return yaml.safe_load(WORKFLOW.read_text())["jobs"]


def _steps(job: dict) -> list:
    return job["steps"]


def _index(steps: list, needle: str) -> int:
    for index, step in enumerate(steps):
        text = (step.get("name") or "") + "\n" + (step.get("run") or "")
        if needle in text:
            return index
    return -1


def test_the_workflow_verifies_the_receipt_where_a_release_happens():
    """F2: the receipt is verified in `release`, not only in the manual `publish`, and before anything is uploaded.

    The `release` job is the one a plain `v*` tag push runs: a receipt step only in `publish` leaves the ordinary
    path publishing with nothing checked, which is how a tag pushed from another clone reached PyPI.
    """
    for job_name in ("release", "publish"):
        steps = _steps(_jobs()[job_name])
        verify = _index(steps, "tools/release/verify_receipt.py")
        assert verify >= 0, f"the {job_name} job runs no receipt verification"
        upload = min(index for index in (_index(steps, "gh-action-pypi-publish"),
                                         _index(steps, "gh release upload")) if index >= 0)
        assert verify < upload, f"the {job_name} job verifies the receipt after it publishes"

        # it verifies contents, so the receipt is downloaded and measured -- a name in a list is not evidence
        download = _index(steps, 'select(.name == "RELEASE-OK.json")')
        assert 0 <= download < verify, f"the {job_name} job does not download the receipt before checking it"
        runs = "\n".join(step.get("run") or "" for step in steps)
        assert "grep -qx" not in runs, f"the {job_name} job checks the receipt's name instead of its contents"
        must = _index(steps, "--wheel-file")
        assert must > verify - 1, f"the {job_name} job does not measure the wheel it built"


def test_the_release_job_builds_what_it_publishes():
    """The wheel the `release` job publishes is the artifact `full` built from the tag, and its digest is what the
    receipt is checked against -- never a digest the pusher states."""
    steps = _steps(_jobs()["release"])
    artifact = [step for step in steps if str(step.get("uses", "")).startswith("actions/download-artifact")]
    assert artifact and artifact[0]["with"]["name"] == "wheel"     # the artifact `full` uploaded
    verify = _index(steps, "tools/release/verify_receipt.py")
    assert '$GITHUB_REF_NAME^{commit}' in (steps[verify].get("run") or "")


def test_the_workflow_names_no_private_record():
    """The workflow is public text: no decision path, no private record, no absolute home directory."""
    text = WORKFLOW.read_text()
    for private in ("decisions/", "governance", "deixon-evals", "~/" + "projects"):
        assert private not in text


# ------------------------------------------------------------------------- the wheel is one build per commit
#
# The receipt is written before the run that builds the wheel, and it names the wheel's digest. That is only
# possible if one commit builds to one file. A wheel records the timestamps of what it packs, so the build is made
# reproducible by pinning `SOURCE_DATE_EPOCH` to the commit's own time, in every job that builds one -- and in the
# jobs that publish or verify the artifact, so a rerun cannot produce a second wheel for one commit.

#: Where `SOURCE_DATE_EPOCH` comes from: the commit's committer date in seconds, which is the form the packaging
#: tooling reads. Not `date +%s` (that is the runner's clock, which is what makes two builds differ), and not a
#: value a person types into the workflow.
EPOCH_SOURCE = "git log -1 --format=%ct"


def _pins_epoch(steps: list, before: int) -> bool:
    """A step before `before` that puts SOURCE_DATE_EPOCH from the commit into the rest of the job's environment."""
    for step in steps[:before]:
        run = str(step.get("run") or "")
        if "SOURCE_DATE_EPOCH=" in run and EPOCH_SOURCE in run and "GITHUB_ENV" in run:
            return True
    return False


def _wheel_building_jobs(workflow: Path) -> list[str]:
    """Every job of a workflow whose steps run a wheel build: these are the jobs that must pin the timestamp."""
    jobs = yaml.safe_load(workflow.read_text())["jobs"]
    return sorted(name for name, job in jobs.items()
                  if "python -m build --wheel" in " ".join(str(step.get("run") or "") for step in job["steps"]))


def test_every_job_that_builds_the_wheel_pins_source_date_epoch():
    """`full`, `release` and `publish` (ci.yml), `gate`, `cut-release` and `publish` (release-gate.yml).

    The jobs that build are read from the workflow, not listed here, so a seventh job that starts building cannot
    be forgotten. `release` in ci.yml and `publish` in both workflows build nothing -- they publish or verify what
    another job built -- and are asserted too, because a rerun of either must not produce a second wheel for one
    commit, and because a step that builds added to them later would otherwise inherit an unpinned clock.
    """
    assert _wheel_building_jobs(WORKFLOW) == ["full", "publish"]
    assert _wheel_building_jobs(GATE) == ["cut-release", "gate"]
    for workflow, jobs in ((WORKFLOW, ("full", "release", "publish")), (GATE, ("gate", "cut-release", "publish"))):
        loaded = yaml.safe_load(workflow.read_text())["jobs"]
        for name in jobs:
            steps = loaded[name]["steps"]
            build = _index(steps, "python -m build --wheel")
            assert build >= 0 or name in ("release", "publish"), f"{workflow.name}: {name} builds nothing and is not a publisher"
            pinned = _pins_epoch(steps, build if build >= 0 else len(steps))
            assert pinned, f"{workflow.name}: the {name} job does not pin SOURCE_DATE_EPOCH from the commit"
            run = [str(step.get("run") or "") for step in steps if "SOURCE_DATE_EPOCH=" in str(step.get("run") or "")]
            assert run and "date +%s" not in run[0], f"{workflow.name}: {name} takes the epoch from the clock"


def _build_wheel(tree: Path, into: Path, epoch: str | None) -> str:
    """Build one wheel through the hook `python -m build` calls, and return its digest."""
    into.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONPATH": ""}
    env.pop("SOURCE_DATE_EPOCH", None)
    if epoch is not None:
        env["SOURCE_DATE_EPOCH"] = epoch
    done = subprocess.run(
        [sys.executable, "-c",
         "import sys; from setuptools import build_meta; print(build_meta.build_wheel(sys.argv[1]))", str(into)],
        cwd=str(tree), capture_output=True, text=True, env=env)
    assert done.returncode == 0, done.stdout + done.stderr
    wheels = sorted(into.glob("*.whl"))
    assert len(wheels) == 1, done.stdout
    return hashlib.sha256(wheels[0].read_bytes()).hexdigest()


def test_two_builds_of_one_tree_are_one_wheel_when_the_epoch_is_pinned(tmp_path):
    """The fact the design rests on, measured: the epoch decides the timestamps, so two builds are one file.

    A wheel carries a timestamp per file it packs and a `RECORD` that hashes them, so a build reads the clock
    wherever the epoch does not say otherwise. Built twice with the same epoch they are byte-identical; built
    again with the files' mtimes moved and no epoch they are not, which is what makes the pin the reason rather
    than a coincidence of a fast clock. `setuptools.build_meta` is the hook `python -m build` calls, so this is the
    packaging path the workflows run, minus the isolation.
    """
    tree = tmp_path / "fixture-pkg"
    (tree / "fixture_pkg").mkdir(parents=True)
    (tree / "fixture_pkg" / "__init__.py").write_text("__version__ = '1.0.0'\n")
    (tree / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["setuptools>=61"]\nbuild-backend = "setuptools.build_meta"\n\n'
        '[project]\nname = "fixture-pkg"\nversion = "1.0.0"\n')
    epoch = "1765584000"                       # any fixed second; the design takes it from the commit
    first = _build_wheel(tree, tmp_path / "one", epoch)
    for path in tree.rglob("*"):
        if path.is_file():
            os.utime(path, (1770000000, 1770000000))       # the files are touched between the two builds
    second = _build_wheel(tree, tmp_path / "two", epoch)
    assert first == second, "two builds of one tree with one SOURCE_DATE_EPOCH produced two wheels"
    unpinned = _build_wheel(tree, tmp_path / "three", None)
    assert unpinned != first, (
        "the build records no timestamp the epoch governs, so the row proves nothing about SOURCE_DATE_EPOCH"
    )


# ---------------------------------------------------------------- the status gate (release-gate.yml)
#
# Every claim below is a fact about the shipped file, and every one of them is planted in `GATE_MUTATIONS`: the
# workflow as shipped passes the check, and the edit in the row makes the check report the sentence that names the
# fault. The list of properties is the review's F3 list -- the ones a regression would walk straight past -- plus
# the ones this round's fixes rest on (the draft the cut makes, the version, the header's claims).

#: The status context a tag rule requires and this workflow sets. One spelling, in the job's name, in the job's
#: `STATUS_CONTEXT`, in the `gh api` call that posts it and in the one that reads it: a rule requiring one name and a
#: workflow setting another is a rule satisfied by nothing, and a name is exactly the kind of thing that drifts.
STATUS_NAME = "release-gate / receipt"
#: The branches the gate must admit, matched as git matches a glob. One sample is not a measurement of the family:
#: `release/0.7` matches the branch a single sample would have used and drops `release/0.8` a release later.
RELEASE_BRANCHES = ("release/0.7", "release/0.7.0", "release/10.3", "release/next")
#: The sentence the workflow owes a reader about the one setting it cannot make for itself.
ENVIRONMENT_NOTE = "required reviewers are a repository setting"
#: The refusal a cut without a green status makes, as the line is written: accepting any other state is the fault.
STATUS_REFUSAL = '[ "$state" != "success" ]'
#: The branch the final status step takes, as written: anything else posts green without reading the verdict.
VERDICT_BRANCH = '[ "$VERDICT" = "success" ]'
#: Where each verifying job takes its commit from. `gate` and `cut-release` verify the commit they checked out;
#: `publish` verifies the commit the tag names and refuses a dispatch from any other.
COMMIT_SOURCE = {
    "gate": 'commit="$GITHUB_SHA"',
    "cut-release": 'commit="$GITHUB_SHA"',
    "publish": 'if [ "$commit" != "$GITHUB_SHA" ]; then',
}
#: The jobs that must run the verifier, and the two that must bind the release number as well.
VERIFYING_JOBS = ("gate", "cut-release", "publish")
VERSION_BOUND_JOBS = ("cut-release", "publish")
#: The one source of a receipt before a cut, as the header must say it (F-B). An asset on a release that already
#: exists -- not a path a dispatcher names, because that path is inside the commit being verified, and not a file in
#: the tree, because a file committed in commit C cannot name C.
PRECUT_NOTE = "The only receipt before a cut is an asset on an existing release"
#: And the limit that follows from it: the first release has nothing to read, which is said rather than papered over.
BOOTSTRAP_NOTE = "the bootstrap is a limit of this plan"
#: What the header must say about this plan, and what it must not claim (F6, F7, F9, F-A, F-D, F-G). The decision
#: records that rulesets, tag protection and environment reviewers are all refused until the repository is public,
#: so a header that claims a tag cannot skip the gate or that an approval is asked is a claim the plan cannot keep;
#: and the platform facts this round rests on -- a draft's tag is created on publish, a read token is not shown
#: drafts -- are claims too, so the header names them rather than leaving them in the readers' memory.
HEADER_REQUIRED = (
    "No claim of server-side enforcement is made",
    "has no required reviewers today",
    "a file committed in a commit cannot name that commit",
    "PyPI trusted publisher",
    "release-gate.yml",
    "source** set to GitHub Actions",
    "does not create a **draft** release's tag",
    "drafts only to a token with push access",
    "404 while a draft carries the tag",
    "the toolchain is pinned",
    PRECUT_NOTE,
)
#: And what the header may not say. Each of these is a claim an earlier round made and this one cannot keep: a tag
#: push cannot be stopped (no ruleset), publishing is not approved (no reviewers), and a path a dispatcher names is
#: not a pre-cut source (it lives inside the commit being verified).
HEADER_REFUSED = (
    "cannot skip",
    "needs that environment's approval",
    "requires that environment's approval",
    "the path a dispatcher names in the `receipt` input",
    "the call that creates the tag",
)
#: A `uses:` pinned to a full commit SHA, the same rule the ci.yml pin holds.
_SHA_PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
#: A commit as this tree writes one: full length, so a task cannot be satisfied by a prefix.
_FULL_SHA = re.compile(r"^[0-9a-f]{40}$")
#: What each job may do with the token, and nothing else: a status is what `gate` exists to set, `cut-release`
#: reads that verdict and creates a tag and a release, and `publish` adds to the release and asks PyPI for the
#: identity token.
GATE_PERMISSIONS = {
    "gate": {"contents": "read", "statuses": "write"},
    "cut-release": {"contents": "write", "statuses": "read"},
    "publish": {"contents": "write", "id-token": "write"},
}
#: The jobs that verify the receipt and must therefore measure the wheel they built; `publish` measures the wheel
#: the release carries instead, because it publishes in a dispatch of its own.
WHEEL_BUILDERS = ("gate", "cut-release")


def _gate_workflow() -> dict:
    return yaml.safe_load(GATE.read_text())


def _gate_events(wf: dict) -> dict:
    """The workflow's `on:` as a mapping: YAML 1.1 reads the bare key `on` as the boolean True."""
    events = wf["on"] if "on" in wf else wf.get(True)
    if isinstance(events, str):
        return {events: None}
    if isinstance(events, (list, tuple)):
        return {str(event): None for event in events}
    return events or {}


def _gate_job(wf: dict, name: str) -> dict | None:
    return (wf.get("jobs") or {}).get(name)


def _needs(job: dict) -> list:
    needs = job.get("needs")
    if needs is None:
        return []
    return list(needs) if isinstance(needs, (list, tuple)) else [needs]


def _runs(job: dict) -> str:
    return "\n".join(str(step.get("run") or "") for step in _steps(job))


def _verify_steps(job: dict) -> list:
    return [step for step in _steps(job) if "tools/release/verify_receipt.py" in str(step.get("run") or "")]


def _covers(patterns, ref: str) -> bool:
    """Whether a filter admits one ref, matched as git matches a glob and with `!` excluding again."""
    covered = False
    for pattern in (patterns if isinstance(patterns, (list, tuple)) else [patterns] if patterns else []):
        pattern = str(pattern)
        if pattern.startswith("!"):
            if fnmatch.fnmatchcase(ref, pattern[1:]):
                covered = False
        elif fnmatch.fnmatchcase(ref, pattern):
            covered = True
    return covered


def status_name_problems(wf: dict) -> list[str]:
    """The job's name and the status context are the same name, posted on the commit, and failing when it fails.

    The name is what a ruleset matches. It is read in four places -- the job's `name`, the job's `STATUS_CONTEXT`,
    the `gh api .../statuses/` call and the context it carries -- because GitHub matches a required check on one
    string and nothing reconciles two spellings of it. The pending and failing posts are as load-bearing as the
    green one: a status is the latest per context, so a refusal that posts nothing leaves an earlier green standing
    and a tag rule reads that green. The status is posted on the commit in the URL as well as in `COMMIT`: a call to
    `statuses/main` posts on `main` whatever the environment says, and a rule reading the released commit sees a
    green it never earned.
    """
    job = _gate_job(wf, "gate")
    if job is None:
        return ["no gate job"]
    problems = []
    if job.get("name") != STATUS_NAME:
        problems.append(f"the gate job is named {job.get('name')!r} and the status the rule requires is {STATUS_NAME!r}")
    if (job.get("env") or {}).get("STATUS_CONTEXT") != STATUS_NAME:
        problems.append(
            f"the gate posts its status as {(job.get('env') or {}).get('STATUS_CONTEXT')!r}, "
            f"and the status the rule requires is {STATUS_NAME!r}")
    posts = [step for step in _steps(job) if "statuses/" in str(step.get("run", ""))]
    if not posts:
        return problems + ["the gate posts no commit status, so no rule on this commit can be satisfied"]
    runs = "\n".join(str(step.get("run", "")) for step in posts)
    for state in ("pending", "success", "failure"):
        if f"state={state}" not in runs:
            problems.append(f"the gate posts no {state} status")
    for step in posts:
        if (step.get("env") or {}).get("COMMIT") != "${{ github.sha }}":
            problems.append("a status the gate posts is set on something other than the commit")
        if "statuses/$COMMIT" not in str(step.get("run", "")):
            problems.append("a status the gate posts is not posted on $COMMIT: the URL names a ref of its own")
        if 'context="$STATUS_CONTEXT"' not in str(step.get("run", "")):
            problems.append("a status the gate posts carries no context from the one spelling the job names")
    return problems


def final_status_problems(wf: dict) -> list[str]:
    """The last post runs on failure and posts the job's own verdict, not a success it assumes.

    A status is the latest per context, so the post that matters is the one after a refusal: without `always()` a
    failed run posts nothing and the previous green stands. And the branch it takes must read `job.status`: a step
    forced to the success branch, or one that never asks, turns every refusal into a green -- which is the one
    failure this whole workflow exists to make impossible.
    """
    job = _gate_job(wf, "gate")
    if job is None:
        return ["no gate job"]
    final = [step for step in _steps(job)
             if (step.get("env") or {}).get("VERDICT") == "${{ job.status }}"]
    if not final:
        return ["the gate posts no status from the job's own verdict, so a refusal need not post at all"]
    problems = []
    for step in final:
        if step.get("if") != "always()":
            problems.append(
                "the final status step does not run after a failure, so a refusal leaves the last green standing")
        run = str(step.get("run") or "")
        if VERDICT_BRANCH not in run:
            problems.append("the final status posts success without reading the job's verdict")
        for state in ("state=success", "state=failure"):
            if state not in run:
                problems.append(f"the final status never posts {state.split('=')[1]}")
    return problems


def step_order_problems(wf: dict) -> list[str]:
    """The pending status is the gate's first act, before anything can succeed or fail.

    An earlier run's green satisfies a rule until this run posts over it, so the pending post comes first: a gate
    that reads and verifies before saying "pending" leaves a green from last night in place while it judges the same
    commit, and a rule that fires in that window passes on a verdict nobody has reached yet.
    """
    job = _gate_job(wf, "gate")
    if job is None:
        return ["no gate job"]
    steps = _steps(job)
    pending = _index(steps, "state=pending")
    verify = _index(steps, "tools/release/verify_receipt.py")
    if pending < 0:
        return ["the gate posts no pending status"]
    if verify < 0:
        return ["the gate runs no receipt verification"]
    problems = []
    if pending != 0:
        problems.append("the pending status is not the gate's first step, so an earlier green stands while it judges")
    if pending > verify:
        problems.append("the gate posts pending after it has verified, so the run's verdict is already decided")
    return problems


def release_branch_problems(wf: dict) -> list[str]:
    """The gate is a `release/**` job, not a tag job, and a dispatch runs on a release branch or a release tag.

    A tag push is the thing being prevented: a gate that only runs on tags verifies a release after the ref the
    rule reads already exists. So the `push` trigger must carry a branch filter that admits the release family, and
    a `tags`-only trigger is the fault rather than the shape. `workflow_dispatch` is the other half: a receipt
    attached after the branch push is verified by a run someone starts, and a workflow that cannot be started has
    no way to say yes to it -- but the dispatch has no ref filter of its own, so the ref is refused in a step: a
    release branch, or a release tag (a publish is about a tag whose commit the branch may have moved past), and
    nothing else. A cut dispatched from a feature branch would name a version whose commit no release branch gated.
    """
    events = _gate_events(wf)
    problems = []
    push = events.get("push")
    if push is None or push == {}:
        problems.append("the gate has no push trigger, so no release branch reaches it")
    elif not isinstance(push, dict):
        problems.append("the gate's push is a value where a set of filters belongs, so what it admits is not read")
    else:
        branches = push.get("branches")
        if branches is None:
            if push.get("tags") is not None:
                problems.append("the gate's push names tags and no branch: it runs only on tags, after the ref a "
                                "tag rule reads already exists")
            else:
                problems.append("the gate's push names no branch filter, so no release branch is verified")
        else:
            problems += [f"the gate's push misses the release branch {branch}"
                         for branch in RELEASE_BRANCHES if not _covers(branches, branch)]
    if "workflow_dispatch" not in events:
        problems.append("the workflow cannot be run by hand, so a receipt attached after the push is never verified")
    else:
        guard = _runs(_gate_job(wf, "gate") or {})
        for ref in ("refs/heads/release/*", "refs/tags/v*"):
            if ref not in guard:
                problems.append(f"a dispatch does not check that it runs on {ref}, so a cut can name a version off "
                                f"a branch nobody gated")
    return problems


def cut_release_problems(wf: dict) -> list[str]:
    """`cut-release` names a version, waits for the gate, refuses without a green status, and reads the tag first.

    The refusal reads the commit's statuses rather than this run's history: a green set by an earlier run on the
    same commit is the same verdict, and a green set on another commit is no verdict at all. `needs: gate` alone
    would not do it -- the job that sets the status can be skipped, and a skipped dependency is not a green check.
    The version is matched whole, not by prefix (`[0-9]*` admits `0.7.0-py3`), and the tag is read before anything
    is created: a tag that already exists is adopted only when the draft under it carries the receipt, so a rerun
    after a cut finishes what that cut started and a tag somebody made by hand is refused.
    """
    job = _gate_job(wf, "cut-release")
    if job is None:
        return ["no cut-release job"]
    problems = []
    condition = str(job.get("if", ""))
    for clause in ("github.event_name == 'workflow_dispatch'", "inputs.operation == 'cut'",
                   "inputs.version != ''"):
        if clause not in condition:
            problems.append(f"cut-release runs outside a dispatch that names a version (`{clause}` is missing)")
    if "gate" not in _needs(job):
        problems.append("cut-release does not wait for the gate")
    steps = _steps(job)
    version_step = next((step for step in steps
                         if "bare version" in str(step.get("name") or "") + str(step.get("run") or "")), None)
    if version_step is None:
        problems.append("cut-release does not check that the version it is given is a version")
    else:
        run = str(version_step.get("run") or "")
        if "grep -Eqx" not in run:
            problems.append("cut-release matches the version by prefix glob, so 0.7.0-py3 would name the tag `v0.7.0-py3`")
        if "[0-9]*" in run:
            problems.append("cut-release matches the version by prefix glob, so 0.7.0-py3 would name the tag `v0.7.0-py3`")
    lookup = _index(steps, "commits/$COMMIT/status")
    if lookup < 0:
        return problems + ["cut-release does not read the commit's release-gate status"]
    run = str(steps[lookup].get("run", ""))
    if f'context == "{STATUS_NAME}"' not in run:
        problems.append(f"cut-release reads a status context other than {STATUS_NAME!r}")
    if STATUS_REFUSAL not in run:
        problems.append("cut-release does not refuse a commit whose release-gate status is not success")
    if "exit 1" not in run:
        problems.append("cut-release's refusal does not end the job")
    tag = next((step for step in steps if "the tag and the draft" in str(step.get("name") or "")), None)
    if tag is None:
        problems.append("cut-release does not check whether the tag already exists")
    else:
        tag_run = str(tag.get("run") or "")
        if "git/ref/tags/v$VERSION" not in tag_run:
            problems.append("cut-release does not read the tag it is about to create")
        if "select(.tag_name ==" not in tag_run:
            problems.append("cut-release decides whether this cut is new from the tag ref alone, and a draft "
                            "release has no tag ref until it is published: a rerun would make a second draft")
        # both halves are planned here, one variable each, and the cleanup deletes only what a run created.
        for variable in ("CREATED_TAG", "CREATED_RELEASE"):
            if variable not in tag_run:
                problems.append(f"cut-release does not record whether this run created the "
                                f"{'tag' if variable.endswith('TAG') else 'release'} (`{variable}`)")
    created_tag = next((index for index, step in enumerate(steps)
                        if "git/refs" in str(step.get("run") or "")), -1)
    created_release = next((index for index, step in enumerate(steps)
                            if "gh release create" in str(step.get("run") or "")), -1)
    if created_tag < 0:
        problems.append("cut-release creates no tag, and GitHub does not create a draft release's tag: nothing "
                        "would exist for publish to read")
    if created_release < 0:
        problems.append("cut-release creates no draft release")
    if created_tag >= 0 and created_release >= 0 and created_tag > created_release:
        problems.append("cut-release creates the draft before the tag, and a draft's tag is not created with it")
    for index in (created_tag, created_release):
        if index >= 0 and lookup > index:
            problems.append("cut-release creates the tag before it reads the gate's status")
    if created_release >= 0:
        create_run = str(steps[created_release].get("run") or "")
        if "--draft" not in create_run:
            problems.append("cut-release creates a release that is not a draft, so it publishes on creation")
        if "--verify-tag" not in create_run:
            problems.append("cut-release does not ask for the tag it needs (`--verify-tag`), so a draft can be "
                            "created with no tag under it")
    return problems


def failed_cut_problems(wf: dict) -> list[str]:
    """A cut that fails, is cancelled or hangs leaves no tag and no draft behind, and deletes only its own.

    The upload is the last thing that can fail on a release that now exists, and the cleanup is what makes the next
    attempt start from nothing rather than meeting a tag it did not make. Two findings are fixed here. A cancelled
    or timed-out job's steps are `failure() = false`, so a cleanup guarded on `failure()` alone leaves the draft --
    and now the tag -- behind: both conditions are named. And the tag and the draft are created by two calls, so
    each is tracked by its own variable: a resumed cut created neither and is left alone, and a tag this run did not
    make is not this run's to delete.

    A job the runner kills at its own `timeout-minutes` runs no further step at all, so the last thing a hanging cut
    does has to be a *step* failing: every step of the job carries its own limit and the job's limit is above their
    sum, which is the only arrangement in which the cleanup is reached by a cut that hung.
    """
    job = _gate_job(wf, "cut-release")
    if job is None:
        return ["no cut-release job"]
    steps = _steps(job)
    upload = next((index for index, step in enumerate(steps)
                   if "gh release upload" in str(step.get("run") or "")
                   and "RELEASE-OK.json" in str(step.get("run") or "")), -1)
    cleanup = next((index for index, step in enumerate(steps)
                    if "cleanup" in str(step.get("name") or "")), -1)
    problems = []
    if upload < 0:
        problems.append("cut-release uploads no receipt to the release")
    if cleanup < 0:
        problems.append("a cut whose upload fails leaves a tag and a receipt-less draft behind for the next run to meet")
        return problems
    step = steps[cleanup]
    condition = str(step.get("if") or "")
    if "failure()" not in condition:
        problems.append("cut-release's cleanup runs whether or not the cut failed")
    if "cancelled()" not in condition:
        problems.append("a cancelled cut leaves its tag and its draft behind: the cleanup does not run on cancel")
    if upload >= 0 and cleanup < upload:
        problems.append("cut-release deletes the tag before the upload it exists to repair")
    run = str(step.get("run") or "")
    for variable in ("CREATED_TAG", "CREATED_RELEASE"):
        if f'[ "${{{variable}:-0}}" = "1" ]' not in run:
            problems.append(f"cut-release deletes the tag even when this run did not create it (`{variable}` does "
                            f"not guard the deletion)")
    # a step that hangs must fail as a step, or the job the runner kills runs no cleanup at all
    limit = job.get("timeout-minutes")
    per_step = [step.get("timeout-minutes") for step in steps]
    if limit is None:
        problems.append("cut-release has no job timeout, so a hung cut is cancelled by nothing and cleaned by nothing")
    else:
        missing = [step.get("name") for step in steps if step.get("timeout-minutes") is None]
        if missing:
            problems.append(f"cut-release's step {missing[0]!r} has no timeout of its own, so a hang there is a "
                            f"job the runner kills and a cleanup step that never runs")
        elif sum(per_step) > limit:
            problems.append(f"cut-release's steps are given {sum(per_step)} minutes between them and the job "
                            f"{limit}: a hang exhausts the job, and the runner runs no step after that")
    return problems


def receipt_source_problems(wf: dict, text: str | None = None) -> list[str]:
    """Before a cut there is one source, and it is an asset on a release that already exists (F-B).

    A file in the tree cannot be the source: a `receipt/RELEASE-OK.json` committed in commit C cannot name C, and
    one that names another commit is not a receipt for this one. A path the dispatcher names cannot be the source
    either, for the same reason: the input names a path in *this checkout*, which is the commit being verified, so
    the `receipt` input is gone rather than qualified. What is left is an asset on a release that already exists,
    read by `receipt_asset_id` or by trying every release's asset in turn, and the header says so.
    """
    problems = []
    inputs = ((_gate_events(wf).get("workflow_dispatch") or {}).get("inputs") or {})
    if "receipt" in inputs:
        problems.append("the dispatch takes a `receipt` path input, and a path in the checkout is a path inside the "
                        "commit being verified: it can never name that commit")
    for name in WHEEL_BUILDERS:
        job = _gate_job(wf, name)
        if job is None:
            continue
        source = next((step for step in _steps(job)
                       if "the receipt, by asset id" in str(step.get("name") or "")), None)
        if source is None:
            problems.append(f"{name} has no step that takes the receipt from a release asset")
            continue
        run = str(source.get("run") or "")
        if "RECEIPT_ASSET_ID" not in run:
            problems.append(f"{name} does not read the receipt asset this dispatch names")
        if "RECEIPT" in (source.get("env") or {}) or 'test -f "$RECEIPT"' in run:
            problems.append(f"{name} reads a receipt from a path in the checkout")
        if "[ -f receipt/RELEASE-OK.json ]" in run:
            problems.append(f"{name} takes the receipt from receipt/RELEASE-OK.json whether or not a step put it there")
    prose = _header_prose(GATE.read_text() if text is None else text)
    if PRECUT_NOTE not in prose:
        problems.append(f"the workflow does not say that {PRECUT_NOTE}")
    if BOOTSTRAP_NOTE not in prose:
        problems.append(f"the workflow does not say that {BOOTSTRAP_NOTE}")
    return problems


def _commands(run: str) -> list[str]:
    """The `run` block as shell commands: a line ending in a backslash is joined to the next one.

    A command split over three lines is one command, and reading it line by line is how a `|| true` on the third
    line of a call reads as nothing. The join is what makes the checks below see the command the shell will run.
    """
    commands, current = [], ""
    for line in run.splitlines():
        current += line
        if current.rstrip().endswith("\\"):
            current = current.rstrip()[:-1] + " "
            continue
        commands.append(current)
        current = ""
    if current:
        commands.append(current)
    return commands


def invocation_problems(wf: dict) -> list[str]:
    """Each verify step invokes the verifier and its exit is the step's: nothing skips, echoes or swallows it.

    The F-C finding is that this guard was textual: with the step and its text intact, edits that passed every test
    were `if: false` on the step (a skipped step leaves the job `success`, so the status is green with nothing
    verified), `|| true` after the call, `exit 0` above it, and `echo` of the path in place of the call. A step is
    not a guard because its `run` mentions the verifier; it is a guard because the verifier is invoked and its exit
    reaches the job. So the `run` is read as the shell commands it is: one of them must be the verifier (or the
    function that calls it), no `if:` may make the step skippable, nothing may print the path instead of running it,
    nothing may exit successfully before it runs, and no `|| true` may sit on the call.
    """
    problems = []
    for name in VERIFYING_JOBS:
        job = _gate_job(wf, name)
        if job is None:
            problems.append(f"no {name} job, so nothing verifies where it should")
            continue
        steps = _verify_steps(job)
        if not steps:
            problems.append(f"{name} has no step that runs the verifier")
            continue
        for step in steps:
            label = f"{name}'s verify step"
            condition = step.get("if")
            if condition is not None:
                problems.append(f"{label} is conditional (`if: {condition}`), so a skipped step leaves the job "
                                f"green with nothing verified")
            commands = _commands(str(step.get("run") or ""))
            def calls(command: str) -> bool:
                text = command.strip()
                return bool(re.match(r"^(if\s+)?python3?\s+tools/release/verify_receipt\.py\b", text)
                            or re.match(r"^(if\s+)?check\b", text))
            if not any("verify_receipt.py" in command for command in commands):
                problems.append(f"{label} never invokes the verifier: it names its path and runs nothing")
                continue
            invoked = [index for index, command in enumerate(commands) if calls(command)]
            if not invoked:
                problems.append(f"{label} never invokes the verifier: it names its path and runs nothing")
                continue
            if any(re.search(r"\b(echo|printf)\b", command) and "verify_receipt.py" in command
                   for command in commands):
                problems.append(f"{label} echoes the verifier's path instead of running it")
            for command in commands[:invoked[0]]:
                if re.search(r"(^|;\s*)(exit\s+0|true)\s*(;|$)", command) or re.search(r";\s*(exit 0|true)\s*$", command):
                    problems.append(f"{label} exits 0 before it runs the verifier, so a refusal never reaches the "
                                    f"job: {command.strip()!r}")
                    break
            for command in commands:
                if calls(command) and re.search(r"\|\|\s*(true|:|exit\s+0)\b", command):
                    problems.append(f"{label} swallows the verifier's exit with `|| true`, so a refusal is a step "
                                    f"that passes: {command.strip()!r}")
                    break
    return problems


def wheel_version_problems(wf: dict) -> list[str]:
    """The cut compares the wheel's own version with the version it is cutting, exactly, and refuses on a mismatch.

    A cut of 0.7.0 tags and publishes the wheel this run built. If that wheel names 0.8.0, the tag names one version
    and PyPI receives another -- and a version on PyPI can never be replaced. The comparison is why the deletion of
    the step is a fault and not tidy-up: nothing else in the file reads the wheel's version field.
    """
    job = _gate_job(wf, "cut-release")
    if job is None:
        return ["no cut-release job"]
    step = next((candidate for candidate in _steps(job)
                 if "names the version" in str(candidate.get("name") or "")), None)
    if step is None:
        return ["cut-release does not compare the wheel's version with the version it is cutting, so a wheel for "
                "another version can be tagged and published under this one"]
    run = str(step.get("run") or "")
    problems = []
    if "cut -d- -f2" not in run:
        problems.append("cut-release does not read the version from the wheel's file name")
    if '[ "$named" != "$VERSION" ]' not in run:
        problems.append("cut-release does not compare the wheel's version with the version being cut")
    if "exit 1" not in run:
        problems.append("cut-release's version comparison does not end the job")
    return problems


def pagination_problems(wf: dict) -> list[str]:
    """Every release listing is read to the end: a receipt on the thirty-first release is still a receipt.

    `releases?per_page=100` without `--paginate` reads one page, so a project with more releases than fit on it has
    receipts the workflow cannot see -- and the gate then reports "no release carries RELEASE-OK.json" for a receipt
    that is there. The page size is a bound on the reader, not on the repository.
    """
    problems = []
    for name, job in (wf.get("jobs") or {}).items():
        for step in _steps(job):
            for command in _commands(str(step.get("run") or "")):
                if "releases?per_page=" in command and "--paginate" not in command:
                    problems.append(f"{name}'s step {step.get('name')!r} reads one page of releases: a receipt on a "
                                    f"later page is invisible, and --paginate is what reads them all")
                    break
    return problems


def carrier_problems(wf: dict, text: str | None = None) -> list[str]:
    """`gate` posts the status a rule trusts and holds no write; the pre-cut receipt is on a published release (F-D).

    GitHub lists a **draft** release only to a token with push access, so a job holding `contents: read` cannot see
    the draft a cut makes. The alternative to raising the gate's token is to read a receipt the read token can see:
    one on a release that is already **published**. The gate posts the status a ruleset will read, so it stays the
    job that cannot create anything; the draft is read by `cut-release` and `publish`, which hold write because
    they create and publish. The header says which job reads which, because a reader who does not know the listing
    rule cannot tell a permission that is deliberate from one that was forgotten.
    """
    problems = []
    gate = _gate_job(wf, "gate") or {}
    if (gate.get("permissions") or {}) != {"contents": "read", "statuses": "write"}:
        problems.append("the gate holds contents: write, and the job that only posts the status a rule trusts is not "
                        "the job that should be able to create releases: its pre-cut receipt is on a published "
                        "release, which a read token sees")
    prose = _header_prose(GATE.read_text() if text is None else text)
    if CARRIER_NOTE not in prose:
        problems.append(f"the header does not say that {CARRIER_NOTE}, so a read-only gate over a list of releases "
                        f"looks like an oversight and the next edit gives it write")
    if "a published carrier" not in prose:
        problems.append("the header does not name the published carrier the gate reads its receipt from")
    return problems


def build_pin_problems(wf: dict) -> list[str]:
    """The wheel's toolchain is pinned, installed, and carried into the build that would otherwise resolve it (F-G).

    A wheel records its contents' timestamps, so `SOURCE_DATE_EPOCH` from the commit is what makes two builds of one
    commit one file -- but only for one toolchain. `python -m build` creates a fresh environment and resolves
    `setuptools` afresh on every run, so the versions are pinned in `env`, installed in the job, and handed to the
    isolated build as a pip constraint file. A build with other versions may produce other bytes, and the receipt
    then refuses that wheel: measured on one toolchain, not on a family of them.
    """
    problems = []
    env = wf.get("env") or {}
    for key, prefix in EXPECTED_PINS.items():
        value = str(env.get(key) or "")
        if not re.fullmatch(re.escape(prefix) + r"\d+(\.\d+)*([.+-][\w.]*)?", value):
            problems.append(f"the workflow does not pin `{key}`: {value!r} is not a version")
    for name in WHEEL_BUILDERS:
        job = _gate_job(wf, name) or {}
        steps = _steps(job)
        build = next((step for step in steps if "python -m build --wheel" in str(step.get("run") or "")), None)
        if build is None:
            continue
        before = "\n".join(str(step.get("run") or "") for step in steps[:steps.index(build) + 1])
        if not all(f'"${key}"' in before for key in EXPECTED_PINS):
            problems.append(f"{name} builds a wheel without installing the pinned toolchain")
        if "PIP_CONSTRAINT" not in str(build.get("run") or ""):
            problems.append(f"{name} builds in an isolated environment that resolves setuptools afresh, so the pin "
                            f"does not reach the build (PIP_CONSTRAINT)")
        if re.search(r"-m pip install[^\n]*\bbuild\b\s+setuptools\b", _runs(job)):
            problems.append(f"{name} installs the build tools unpinned")
    return problems


# ------------------------------------------------------------------------------ the platform, run against a stub
#
# A check that reads a file can only see what the file says. The facts about GitHub these steps rest on are run
# instead: each step's `run` is given to bash with a stand-in `gh` that answers the few calls the step makes, and
# the exit code is read. Two of those answers are the whole of this round:
#
#   * `git/ref/tags/v$VERSION` answers 404 while a draft carries the tag. That is what GitHub does -- a draft's tag
#     is created when the release is published -- and it is why the cut's resume branch cannot be driven by the ref;
#   * the release list shows the draft, which is what a token with push access gets.

GH_STUB = '''#!/usr/bin/env python3
"""A stand-in for `gh`: the calls these steps make, answered from a JSON world on disk.

It encodes the platform fact the workflow rests on. `git/ref/tags/<tag>` answers 404 unless the world's
`tag_refs` has it -- which is how GitHub behaves for a *draft* release, whose tag is created when the release is
published -- while the release list still shows that draft. A step that trusted the ref would see "no tag" and plan
a second draft; that is the defect the resume check exists to catch.
"""
import json, os, re, sys

world = json.load(open(os.environ["GH_STUB_WORLD"]))
args = sys.argv[1:]
url = next((arg for arg in args if arg.startswith("repos/")), "")
jq = args[args.index("--jq") + 1] if "--jq" in args else ""
with open(os.environ["GH_STUB_LOG"], "a") as log:
    log.write(" ".join(args) + "\\n")


def say(text):
    print(text)
    sys.exit(0)


if "/releases/assets/" in url:
    say(world.get("receipt_body", "{}"))
if "git/ref/tags/" in url:
    tag = url.rsplit("/", 1)[1]
    ref = world.get("tag_refs", {}).get(tag)
    if ref is None:
        sys.stderr.write("gh: Not Found (HTTP 404)\\n")
        sys.exit(1)
    say(ref.get("type", "commit") if ".object.type" in jq else ref["sha"])
if re.search(r"/releases/\\d+$", url):
    release = next(r for r in world["releases"] if str(r["id"]) == url.rsplit("/", 1)[1])
    if ".draft" in jq:
        say("true" if release.get("draft") else "false")
    if "target_commitish" in jq:
        say(release.get("target_commitish", ""))
    if 'endswith(".whl")' in jq:
        asset = next(a for a in release["assets"] if a["name"].endswith(".whl"))
        say(asset["name"] if jq.strip().endswith(".name") else str(asset["id"]))
    if "RELEASE-OK.json" in jq:
        say("\\n".join(str(a["id"]) for a in release["assets"] if a["name"] == "RELEASE-OK.json"))
    raise SystemExit("stub: unhandled release query " + jq)
if "releases?" in url:
    if "select(.tag_name ==" in jq:
        tag = re.search(r'tag_name == \\"([^\\"]+)\\"', jq).group(1)
        say("\\n".join(str(r["id"]) for r in world["releases"] if r["tag_name"] == tag))
    say("\\n".join(str(a["id"]) for r in world["releases"] for a in r["assets"]
                   if a["name"] == "RELEASE-OK.json"))
if "POST" in args or "DELETE" in args:
    say("{}")
raise SystemExit("stub: unhandled call " + " ".join(args))
'''

#: The version the stub's world answers for, and the commit the stub's tag names.
CUT_VERSION = "0.7.0"
#: The pins the toolchain note rests on: the name each constraint must carry, and the ones a build cannot resolve.
EXPECTED_PINS = {"PIN_BUILD": "build==", "PIN_SETUPTOOLS": "setuptools==", "PIN_WHEEL": "wheel=="}
#: The listing rule F-D turns on, as the header must state it.
CARRIER_NOTE = "drafts only to a token with push access"


def _sandbox(root: Path, verifier_exit: int, world: dict) -> Path:
    """A tree one step can run in: one wheel, a receipt, a verifier that exits `verifier_exit`, and the `gh` stub."""
    tree = root / "tree"
    (tree / "dist").mkdir(parents=True)
    (tree / "dist" / f"deixon_engine-{CUT_VERSION}-py3-none-any.whl").write_bytes(b"the wheel this run built")
    (tree / "receipt").mkdir()
    (tree / "receipt" / "RELEASE-OK.json").write_text(json.dumps({"release": CUT_VERSION}))
    (tree / "tools" / "release").mkdir(parents=True)
    (tree / "tools" / "release" / "verify_receipt.py").write_text(
        "import sys\nprint('candidate-mismatch: the verifier refused this receipt')\nsys.exit(%d)\n" % verifier_exit)
    (tree / "bin").mkdir()
    for name, body in (("gh", GH_STUB), ("sha256sum", "#!/bin/sh\nsha=1\nexit 0\n")):
        path = tree / "bin" / name
        path.write_text(body)
        path.chmod(0o755)
    (tree / "world.json").write_text(json.dumps(world))
    (tree / "github-env").touch()
    return tree


def _run_step(tree: Path, run: str, **env) -> subprocess.CompletedProcess:
    """Run one step's `run` the way the runner does: bash, the job's environment, and the tree as the checkout."""
    environment = {
        "PATH": f"{tree / 'bin'}:{os.environ['PATH']}",
        "HOME": str(tree),
        "GH_TOKEN": "stub-token",
        "GITHUB_REPOSITORY": "deixon-dev/deixon",
        "GITHUB_SERVER_URL": "https://github.example",
        "GITHUB_SHA": COMMIT,
        "GITHUB_RUN_ID": "4242",
        "COMMIT": COMMIT,
        "GITHUB_ENV": str(tree / "github-env"),
        "RUNNER_TEMP": str(tree / "temp"),
        "GH_STUB_WORLD": str(tree / "world.json"),
        "GH_STUB_LOG": str(tree / "gh.log"),
        "VERSION": CUT_VERSION,
        "RELEASE_SIGNERS": SIGNERS,
        "STATUS_CONTEXT": STATUS_NAME,
    }
    environment.update({key: str(value) for key, value in env.items()})
    return subprocess.run(["bash", "-c", run], cwd=str(tree), env=environment, capture_output=True, text=True)


def _written(tree: Path) -> dict:
    """What the step wrote to `$GITHUB_ENV`, as the next step would read it."""
    pairs = (line.split("=", 1) for line in (tree / "github-env").read_text().splitlines() if "=" in line)
    return {key: value for key, value in pairs}


def _log(tree: Path) -> str:
    return (tree / "gh.log").read_text() if (tree / "gh.log").exists() else ""


def _tail(done: subprocess.CompletedProcess) -> str:
    return (done.stdout + done.stderr).strip().splitlines()[-1] if (done.stdout + done.stderr).strip() else ""


def _world(releases=(), tag=COMMIT, receipt=True) -> dict:
    """A stub world: releases by `(id, tag_name, draft, target, assets)`, and the tag ref if there is one."""
    return {
        "tag_refs": {} if tag is None else {f"v{CUT_VERSION}": {"sha": tag, "type": "commit"}},
        "receipt_body": json.dumps({"release": CUT_VERSION, "candidate": {"engine_git": COMMIT}}),
        "releases": [{"id": ident, "tag_name": name, "draft": draft, "target_commitish": target,
                      "assets": [{"id": 100 + ident, "name": asset} for asset in assets]}
                     for ident, name, draft, target, assets in releases],
    }


RECEIPT_ASSET = ("RELEASE-OK.json",)


def _resume_step(wf: dict) -> dict | None:
    return next((step for step in _steps(_gate_job(wf, "cut-release") or {})
                 if "CREATED_RELEASE" in str(step.get("run") or "")), None)


def resume_problems(wf: dict) -> list[str]:
    """The cut's resume branch works against the state GitHub actually leaves, run against the stub (F-A).

    A draft release has no tag ref until it is published, so a step that decides "is this cut new?" by reading the
    ref reads 404 for its own draft: it plans a second tag and a second draft under one name, and the receipt on the
    first is stranded. The branch is therefore decided from the release list, and the run here is the assertion:
    a world with a draft and no tag ref must be resumed, not re-created; two drafts must be refused rather than
    `head -1`; a new version must create both halves; a published release must be refused.
    """
    problems = []
    step = _resume_step(wf)
    if step is None:
        return ["cut-release has no step that decides whether this cut is new or a resume"]
    run = str(step.get("run") or "")
    cases = [
        ("a draft carries the tag and the tag ref answers 404",
         _world(releases=[(7, f"v{CUT_VERSION}", True, COMMIT, RECEIPT_ASSET)], tag=None),
         0, {"CREATED_RELEASE": "0"}, "a draft with no tag ref is the state GitHub leaves for every draft, and the "
                                      "cut does not recognise it: it would create a second draft for the same tag"),
        ("a tag and a draft both exist",
         _world(releases=[(7, f"v{CUT_VERSION}", True, COMMIT, RECEIPT_ASSET)], tag=COMMIT),
         0, {"CREATED_RELEASE": "0", "CREATED_TAG": "0"}, "a tag that exists beside its draft is not a resume for "
                                                          "this cut: it would create a second draft"),
        ("no tag and no release",
         _world(tag=None), 0, {"CREATED_RELEASE": "1", "CREATED_TAG": "1"},
         "the cut does not create the tag and the draft for a new version"),
        ("a tag on this commit with no release under it",
         _world(releases=[], tag=COMMIT), 0, {"CREATED_RELEASE": "1", "CREATED_TAG": "0"},
         "a tag on this commit that no release carries is left without a draft, and a release tag is never moved"),
        ("two drafts carry the tag",
         _world(releases=[(7, f"v{CUT_VERSION}", True, COMMIT, RECEIPT_ASSET),
                          (8, f"v{CUT_VERSION}", True, COMMIT, RECEIPT_ASSET)], tag=COMMIT),
         1, None, "two releases carry the tag and the cut picks one (`head -1`): with a receipt on each, the guess "
                  "decides which release's receipt the publish verifies"),
        ("the release carrying the tag is published",
         _world(releases=[(7, f"v{CUT_VERSION}", False, COMMIT, RECEIPT_ASSET)], tag=COMMIT),
         1, None, "the release carrying the tag is published and the cut runs anyway"),
    ]
    for label, world, expected, written, fault in cases:
        with tempfile.TemporaryDirectory() as temporary:
            tree = _sandbox(Path(temporary), 0, world)
            done = _run_step(tree, run)
            if (done.returncode == 0) != (expected == 0):
                problems.append(f"the cut's resume branch with {label}: expected exit {expected} and got "
                                f"{done.returncode} ({_tail(done)}). {fault}")
                continue
            for key, value in (written or {}).items():
                if _written(tree).get(key) != value:
                    problems.append(f"the cut's resume branch with {label}: {key} is "
                                    f"{_written(tree).get(key)!r} and not {value!r}. {fault}")
            if expected == 0 and written and written.get("CREATED_RELEASE") == "0":
                if "release create" in _log(tree):
                    problems.append(f"the cut's resume branch with {label} runs `gh release create` again: {fault}")
    return problems


def publish_one_release_problems(wf: dict) -> list[str]:
    """`publish` publishes the one release that carries the tag, and refuses when there is not exactly one (F-E).

    `head -1` over two drafts under one tag name is undefined: it picks whichever the API listed first, and the
    receipt and wheel verified are then that one's while the person asked for the version. The lookup is run
    against the stub: one release writes its id, two are refused, none is refused.
    """
    job = _gate_job(wf, "publish")
    if job is None:
        return ["no publish job"]
    step = next((candidate for candidate in _steps(job)
                 if "select(.tag_name ==" in str(candidate.get("run") or "")), None)
    if step is None:
        return ["publish does not find the release by its tag among the releases, drafts included"]
    run = str(step.get("run") or "")
    problems = []
    if "head -1" in run:
        problems.append("publish takes the first release that carries the tag (`head -1`): two drafts under one "
                        "name have no order, and the pick is the listing's")
    one = _world(releases=[(7, f"v{CUT_VERSION}", True, COMMIT, RECEIPT_ASSET)], tag=COMMIT)
    two = _world(releases=[(7, f"v{CUT_VERSION}", True, COMMIT, RECEIPT_ASSET),
                           (8, f"v{CUT_VERSION}", True, COMMIT, RECEIPT_ASSET)], tag=COMMIT)
    none = _world()
    for label, world, expected, says in (
            ("one release", one, 0, None),
            ("two releases", two, 1, "releases carry the tag"),
            ("no release", none, 1, "nothing to publish")):
        with tempfile.TemporaryDirectory() as temporary:
            tree = _sandbox(Path(temporary), 0, world)
            done = _run_step(tree, run)
            if (done.returncode == 0) != (expected == 0):
                problems.append(f"publish's lookup with {label}: expected exit {expected} and got "
                                f"{done.returncode} ({_tail(done)})")
            elif says and says not in done.stdout + done.stderr:
                problems.append(f"publish's lookup with {label} does not say {says!r}")
            elif expected == 0 and _written(tree).get("RELEASE_ID") != "7":
                problems.append(f"publish's lookup with {label} does not hold the release it found")
    return problems


def receipt_before_publish_problems(wf: dict) -> list[str]:
    """The receipt is an asset of the release before anything publishes, and publish finds the release it is on.

    Three orderings, each of which on its own would publish something uncertified: the receipt is uploaded to the
    release the tag names; the publisher reads it from that release by asset id, so an upload that did not happen is
    a job that fails; and the publisher verifies it against the wheel it received before the upload to PyPI, because
    a version on PyPI can never be replaced. The release is found in the list of releases, not at
    `releases/tags/{tag}`: that endpoint answers for a *published* release, and the cut makes a **draft**, so a
    lookup by tag can never find the release this workflow made. Publish does not wait for `gate` at all: the gate
    holds a read token that cannot see the draft publish reads, and publish verifies the receipt and wheel itself
    with its write token, so a `needs: gate` on this job is the fault rather than the safety it looks like.
    """
    publish = _gate_job(wf, "publish")
    if publish is None:
        return ["no publish job"]
    problems = []
    if "gate" in _needs(publish):
        problems.append("publish waits for the gate, and the gate's read token cannot see the draft this publish "
                        "reads: publish verifies the receipt and wheel itself with its write token")
    uploads = [step for step in _steps(_gate_job(wf, "cut-release") or {})
               if "gh release upload" in str(step.get("run", ""))
               and "RELEASE-OK.json" in str(step.get("run", ""))]
    if not uploads:
        problems.append("no job uploads RELEASE-OK.json to the release, so publish has no receipt to read")
    steps = _steps(publish)
    if any("releases/tags/" in str(step.get("run", "")) for step in steps):
        problems.append("publish looks the release up at releases/tags/, which answers for a published release only "
                        "and the cut makes a draft: an honest release could never be found there")
    if any("releases/latest" in str(step.get("run", "")) for step in steps):
        problems.append("publish takes the release from releases/latest, which is the last *published* release: "
                        "after a draft is cut that is the previous version, so another release's receipt and wheel "
                        "would be published under this version's name")
    if not any("select(.tag_name ==" in str(step.get("run", "")) for step in steps):
        problems.append("publish does not find the release by its tag among the releases, drafts included")
    download = _index(steps, 'select(.name == "RELEASE-OK.json")')
    verify = _index(steps, "tools/release/verify_receipt.py")
    published = [index for index in (_index(steps, "gh-action-pypi-publish"), _index(steps, "gh release upload"))
                 if index >= 0]
    if download < 0:
        problems.append("publish does not download the receipt by asset id")
    if verify < 0:
        problems.append("publish does not verify the receipt it downloads")
    if not published:
        problems.append("publish publishes nothing")
    if download >= 0 and verify >= 0 and download > verify:
        problems.append("publish verifies a receipt it has not downloaded")
    if published and verify >= 0 and verify > min(published):
        problems.append("publish uploads the wheel before it verifies the receipt")
    return problems


def one_operation_problems(wf: dict) -> list[str]:
    """A dispatch does one of three things, and a cut is never also a publish.

    The decision makes publishing a person's act, taken after the draft exists; an input that lets one dispatch cut
    the release and publish it collapses the two acts into one button press, and the environment asks nobody. So the
    dispatch takes an `operation` and each job names the one it is: `cut-release` the `cut`, `publish` the `publish`.
    """
    problems = []
    dispatch = _gate_events(wf).get("workflow_dispatch") or {}
    inputs = (dispatch.get("inputs") or {}) if isinstance(dispatch, dict) else {}
    if "publish" in inputs:
        problems.append("the workflow takes a `publish` input, so one dispatch can cut a release and publish it")
    if "operation" not in inputs:
        problems.append("the dispatch names no operation, so a cut and a publish are the same request")
    cut, publish = _gate_job(wf, "cut-release"), _gate_job(wf, "publish")
    if cut is None or publish is None:
        return problems + ["one of the cut and publish jobs is missing"]
    if "inputs.operation == 'cut'" not in str(cut.get("if", "")):
        problems.append("cut-release does not run on the `cut` operation alone")
    if "inputs.operation == 'publish'" not in str(publish.get("if", "")):
        problems.append("publish does not run on the `publish` operation alone, so one dispatch can cut a release "
                        "and publish it")
    return problems


def gate_publish_skip_problems(wf: dict) -> list[str]:
    """The gate stays out of a publish dispatch, so it cannot post a misleading failure on a commit it cannot read.

    Publish verifies the receipt and wheel itself with the write token that sees the draft; the gate holds a read
    token, and running it on a publish dispatch would post a failure status for a release the gate was never meant
    to judge. The condition is `inputs.operation != 'publish'`, which also lets the gate run on a push -- there the
    inputs context is empty, so `!= 'publish'` is true.
    """
    gate = _gate_job(wf, "gate")
    if gate is None:
        return ["no gate job"]
    condition = str(gate.get("if", ""))
    if "inputs.operation != 'publish'" not in condition:
        return ["the gate does not exclude the publish dispatch, so it runs there and posts a misleading failure "
                "status on a commit it cannot read"]
    return []


def environment_problems(wf: dict, text: str | None = None) -> list[str]:
    """Publishing runs under `pypi`, and the workflow says where that setting lives and that it is empty today.

    The environment's required reviewers cannot be declared here -- they are a repository setting -- so the file's
    claim is the environment's name and one sentence naming the setting a fleet has to put in place. A workflow
    that names the environment and forgets the sentence leaves a reader believing the file is the approval; and a
    file that says the reviewers are configured, when the decision records that they are not, is the overclaim this
    round removes.
    """
    text = GATE.read_text() if text is None else text
    job = _gate_job(wf, "publish")
    if job is None:
        return ["no publish job"]
    environment = job.get("environment")
    name = environment if isinstance(environment, str) else (environment or {}).get("name")
    problems = []
    if name != "pypi":
        problems.append(f"publish runs under {name!r} and not under the pypi environment, so no reviewer is asked")
    if ENVIRONMENT_NOTE not in text:
        problems.append(f"the workflow does not say the environment's {ENVIRONMENT_NOTE}")
    if "has no required reviewers today" not in text:
        problems.append("the workflow does not say the environment has no required reviewers today")
    return problems


def verifier_problems(wf: dict) -> list[str]:
    """Every verifying job runs the verifier, measures the wheel it holds, and reads the signer allow-list.

    A `--wheel` digest is a value a person typed; `--wheel-file` is the wheel the job holds, and `gate` and
    `cut-release` build that wheel themselves. `RELEASE_SIGNERS` is passed from the repository variable in every job
    that verifies. And each of the three jobs must contain the call: a verifier that survives in one job while the
    job that posts the status has none is a status set by nothing, which is exactly the shape a hurried edit takes.
    `publish` measures the wheel the release carries, downloaded by asset id, since it publishes in its own
    dispatch.
    """
    problems = []
    for name in VERIFYING_JOBS:
        job = _gate_job(wf, name)
        if job is None:
            problems.append(f"no {name} job, so nothing verifies where it should")
            continue
        verifiers = _verify_steps(job)
        if not verifiers:
            problems.append(f"{name} runs no receipt verification, so a receipt that job needs is never checked")
    verifiers = [(name, step) for name, job in (wf.get("jobs") or {}).items()
                 for step in _verify_steps(job)]
    if not verifiers:
        return problems + ["no job runs tools/release/verify_receipt.py, so no receipt is checked anywhere"]
    built = {name: "python -m build --wheel" in _runs(job) for name, job in (wf.get("jobs") or {}).items()}
    for name, step in verifiers:
        run = str(step.get("run", ""))
        if "--tag-commit" not in run:
            problems.append(f"{name} runs the verifier without the commit it is releasing")
        if "--wheel-file" not in run:
            problems.append(f"{name} runs the verifier without a wheel file, so the wheel is not measured")
        if re.search(r"--wheel[\s=]", run):
            problems.append(f"{name} passes the verifier a stated digest instead of the wheel it holds")
        if (step.get("env") or {}).get("RELEASE_SIGNERS") != "${{ vars.RELEASE_SIGNERS }}":
            problems.append(f"{name} runs the verifier without the repository's RELEASE_SIGNERS")
        if name in WHEEL_BUILDERS and not built.get(name):
            problems.append(f"{name} verifies a wheel it did not build from the commit")
        if name == "publish":
            steps = _steps(_gate_job(wf, name))
            verify = _index(steps, "tools/release/verify_receipt.py")
            sourced = any('endswith(".whl")' in str(other.get("run", "")) for other in steps[:verify])
            if not sourced:
                problems.append("publish verifies a wheel it neither built nor downloaded from the release")
    return problems


def verify_commit_problems(wf: dict) -> list[str]:
    """The commit the verifier is fed is the commit the job holds, in full, and the release number goes with it.

    A verifier fed a commit nobody derived is a verifier that certifies whatever the caller typed: the gate passes
    the commit it checked out, the cut the commit the tag will name, and the publish the commit the tag names --
    refused unless that is the commit the dispatch is on. Both the full 40 hex (a prefix is not a commit) and the
    release number are passed, since a receipt that certifies 0.6.0 does not certify a cut of 0.7.0.
    """
    problems = []
    for name, job in (wf.get("jobs") or {}).items():
        for step in _verify_steps(job):
            run = str(step.get("run") or "")
            if '--tag-commit "$commit"' not in run:
                problems.append(f"{name} passes the verifier a commit other than the one it holds")
            if name in COMMIT_SOURCE and COMMIT_SOURCE[name] not in run:
                if name == "publish":
                    problems.append("publish does not tie the tag's commit to the commit this dispatch is on")
                else:
                    problems.append(f"{name} does not take the commit it verifies from the commit it checked out")
            if name in VERSION_BOUND_JOBS and '--release "$VERSION"' not in run:
                problems.append(f"{name} verifies a receipt without binding it to the release number")
            if re.search(r"--tag-commit\s+(?!\"\$commit\")\S+", run):
                problems.append(f"{name} passes the verifier a commit written out in the step")
    return problems


def continue_on_error_problems(wf: dict) -> list[str]:
    """No step is `continue-on-error`, and the sentence names the job, so one job's fault is its own row.

    `continue-on-error: true` on a verify step makes a refusal a job that still ends `success`, and the final status
    step reads `job.status` -- so the bypass is a green status with nothing verified, without a single line of the
    status logic changed. There is no step in this file whose failure is not the job's failure. The job is named in
    the sentence because the three verify steps are three separate faults: a row that read "carries
    continue-on-error" was satisfied by any one of the three, so one edit passed three rows.
    """
    problems = []
    for name, job in (wf.get("jobs") or {}).items():
        for step in _steps(job):
            if step.get("continue-on-error") not in (None, False):
                problems.append(f"{name}'s step {step.get('name')!r} carries continue-on-error, so a step that "
                                f"refuses can still leave {name} green")
    return problems


def token_problems(wf: dict) -> list[str]:
    """Pinned actions, a read-only workflow token, and no job that may do more than its job needs."""
    problems = [f"unpinned action {step['uses']}" for job in (wf.get("jobs") or {}).values()
                for step in _steps(job) if "uses" in step and not _SHA_PINNED.match(step["uses"])]
    if (wf.get("permissions") or {}) != {"contents": "read"}:
        problems.append(f"workflow permissions {wf.get('permissions')!r}")
    for name, job in (wf.get("jobs") or {}).items():
        if (job.get("permissions") or {}) != GATE_PERMISSIONS.get(name):
            problems.append(f"{name} permissions {sorted((job.get('permissions') or {}))}")
    if "secrets." in json.dumps(wf):
        problems.append("the workflow uses a stored secret")
    return problems


def _header_prose(text: str) -> str:
    """The header as one paragraph: its comment lines with the `#` and the wraps taken out.

    A claim a reader meets is a sentence, not a line. Read line by line, "a file committed in a commit cannot name
    that commit" is two fragments and a check for it passes on a file that says neither -- so the block is joined
    before it is read, and a wrap cannot hide a missing clause or invent one.
    """
    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            lines.append(stripped.lstrip("#").strip())
        elif stripped:
            break
    return " ".join(lines)


def header_problems(text: str) -> list[str]:
    """The header claims what this plan can do, and lists every setting the release depends on.

    Three claims were removed this round because the decision records that none of them holds yet: a tag cannot
    skip the gate (there is no ruleset until the repository is public), publishing needs the environment's approval
    (it has no reviewers today), and nothing about who may post the status. What the header must say instead is
    which settings the fleet applies and when; and the settings list must carry the two that are easy to leave out
    and fatal to leave out: the ruleset's required check needs its **source** set to GitHub Actions (or any writer
    can post the context), and PyPI's trusted publisher is registered per *workflow filename*, so `release-gate.yml`
    needs its own registration beside any other workflow's.
    """
    prose = _header_prose(text)
    problems = [f"the header claims {phrase!r}, and this plan cannot do it"
                for phrase in HEADER_REFUSED if phrase in prose]
    problems += [f"the header does not say {phrase!r}" for phrase in HEADER_REQUIRED if phrase not in prose]
    return problems


#: The words this project uses for itself, in the file a reader outside it meets first (F-F). A release document is
#: public text: "the fleet", "the seats" and "the coordinator" name a way of working this repository does not
#: describe anywhere, so a reader cannot tell whether a sentence is a rule about GitHub or a rule about the team.
INTERNAL_WORDS = ("fleet", "seat", "seats", "seats'", "coordinator")


def _no_private_record_problems(text: str) -> list[str]:
    """The workflow is public text: no private record path, no home directory, no private repository name.

    And no internal vocabulary: a word this project uses for its own way of working is not a statement about the
    release, and the release document is read by people who are not in it.
    """
    problems = [f"the workflow names a private path: {private!r}"
                for private in ("decisions/", "governance", "deixon-evals", "~/" + "projects") if private in text]
    for word in INTERNAL_WORDS:
        if re.search(rf"\b{re.escape(word)}\b", text):
            problems.append(f"the workflow uses the internal word {word!r}, which says nothing to a reader outside "
                            f"this project")
            break
    return problems


def test_the_gate_sets_the_status_the_rule_requires():
    """The job's name and the status context are one name, and the failing case posts too."""
    assert status_name_problems(_gate_workflow()) == []


def test_the_final_status_runs_on_failure_and_posts_the_job_s_verdict():
    """`always()` on the last post, and the success branch only when `job.status` says success."""
    assert final_status_problems(_gate_workflow()) == []


def test_the_pending_status_is_posted_before_anything_is_verified():
    """An earlier green must be replaced before this run judges the same commit."""
    assert step_order_problems(_gate_workflow()) == []


def test_the_gate_runs_on_release_branches_and_not_only_on_tags():
    """A tag-only gate verifies a release after the ref a rule reads exists, which is the case it cannot cover."""
    assert release_branch_problems(_gate_workflow()) == []


def test_cut_release_refuses_without_a_green_gate():
    """No tag and no release are created unless the commit already carries a green `release-gate / receipt`."""
    assert cut_release_problems(_gate_workflow()) == []


def test_a_failed_or_cancelled_cut_leaves_no_tag_behind():
    """F-E: the tag and the draft are deleted on failure and on cancel, and only when this run created them."""
    assert failed_cut_problems(_gate_workflow()) == []


def test_the_receipt_has_one_documented_source_before_a_cut():
    """F-B: an asset on a release that already exists -- and nothing read from the tree or named by a path."""
    assert receipt_source_problems(_gate_workflow()) == []


def test_the_receipt_is_uploaded_before_publish():
    """The receipt is on the release first; the publisher reads it there, verifies, and only then uploads."""
    assert receipt_before_publish_problems(_gate_workflow()) == []


def test_a_dispatch_cuts_or_publishes_and_never_both():
    """F6: two acts, two dispatches; the `publish` input that made them one is gone."""
    assert one_operation_problems(_gate_workflow()) == []


def test_publish_runs_under_the_pypi_environment():
    """Publishing runs under the environment the settings list names, and the file says where that setting lives."""
    assert environment_problems(_gate_workflow()) == []
    assert GATE.read_text().count(ENVIRONMENT_NOTE) == 1


def test_the_verifier_is_invoked_with_the_wheel_this_run_built():
    """Every call passes `--wheel-file` and the repository's `RELEASE_SIGNERS`; none passes a stated digest."""
    assert verifier_problems(_gate_workflow()) == []


def test_every_verifier_is_fed_the_commit_and_the_version_it_holds():
    """F5: the commit is the job's own and all 40 hex; the cut and the publish bind the release number too."""
    assert verify_commit_problems(_gate_workflow()) == []


def test_no_step_is_continue_on_error():
    """F3: `continue-on-error` on a verify step is a green status with nothing verified."""
    assert continue_on_error_problems(_gate_workflow()) == []


def test_every_verify_step_invokes_the_verifier_and_keeps_its_exit():
    """F-C: the step is a guard because the verifier runs and its refusal reaches the job, not because it says so."""
    assert invocation_problems(_gate_workflow()) == []


def test_a_verify_step_fails_when_the_verifier_refuses():
    """The premise `invocation_problems` reads for: run as the runner runs it, the step's exit is the verifier's.

    Both directions, in all three jobs. With a verifier that refuses, the step must exit non-zero -- a step that
    passes there is a step that would post a green status for a receipt nobody accepted; with a verifier that
    passes, the step must exit zero, or the refusal test would be satisfied by a step that always fails.
    """
    world = _world(releases=[(7, f"v{CUT_VERSION}", True, COMMIT, RECEIPT_ASSET)], tag=COMMIT)
    for name in VERIFYING_JOBS:
        for verifier_exit, want_zero in ((2, False), (0, True)):
            with tempfile.TemporaryDirectory() as temporary:
                tree = _sandbox(Path(temporary), verifier_exit, world)
                step = _verify_step(_gate_job(_gate_workflow(), name))
                done = _run_step(tree, step["run"])
                assert (done.returncode == 0) == want_zero, (
                    f"{name}'s verify step exited {done.returncode} with the verifier at {verifier_exit}: "
                    f"{_tail(done)}")


def test_the_cut_refuses_a_wheel_that_names_another_version():
    """Run as the runner runs it: the version in the wheel's name is the version being cut, or the cut stops."""
    step = _gate_step(_gate_job(_gate_workflow(), "cut-release"), "names the version")
    with tempfile.TemporaryDirectory() as temporary:
        tree = _sandbox(Path(temporary), 0, _world())
        (tree / "dist" / f"deixon_engine-{CUT_VERSION}-py3-none-any.whl").unlink()
        (tree / "dist" / "deixon_engine-0.8.0-py3-none-any.whl").write_bytes(b"another version's wheel")
        done = _run_step(tree, step["run"])
        assert done.returncode != 0, "the cut tagged and published a wheel whose version is not the one it cut"
        assert "names version 0.8.0" in done.stdout + done.stderr
        (tree / "dist" / "deixon_engine-0.8.0-py3-none-any.whl").unlink()
        (tree / "dist" / f"deixon_engine-{CUT_VERSION}-py3-none-any.whl").write_bytes(b"the wheel this run built")
        assert _run_step(tree, step["run"]).returncode == 0


def test_the_cut_compares_the_wheel_s_version_with_the_version_it_cuts():
    """F-C: the step that reads the wheel's version field is not tidy-up, and its absence is a named fault."""
    assert wheel_version_problems(_gate_workflow()) == []


def test_every_release_listing_is_read_to_the_end():
    """F-C: `--paginate`, because the page size is a bound on the reader and not on the repository."""
    assert pagination_problems(_gate_workflow()) == []


def test_the_gate_posts_the_status_and_holds_no_write_while_reading_a_published_carrier():
    """F-D: the decision, tested -- `gate` stays read-only and the header says which release its receipt sits on."""
    assert carrier_problems(_gate_workflow(), GATE.read_text()) == []
    assert (GATE_PERMISSIONS["gate"]) == {"contents": "read", "statuses": "write"}


def test_the_build_toolchain_is_pinned():
    """F-G: one commit builds to one file for one toolchain, and the toolchain is the one pinned here."""
    assert build_pin_problems(_gate_workflow()) == []


def test_the_cut_resumes_a_tag_and_a_draft():
    """F-A: run against a stub that 404s on a draft's tag ref, the resume branch must recognise its own draft."""
    assert resume_problems(_gate_workflow()) == []


def test_publish_publishes_one_release_or_none():
    """F-E: `head -1` over two drafts under one tag name is a guess, and the guess decides what is published."""
    assert publish_one_release_problems(_gate_workflow()) == []


def test_the_header_claims_only_what_this_plan_can_enforce():
    """F6, F7, F9: the claims removed, and the settings list including the source and the publisher."""
    assert header_problems(GATE.read_text()) == []


def test_the_gate_workflow_keeps_its_tokens_and_pins():
    """The token reads outside the three jobs that say why they need more, and every action is pinned."""
    assert token_problems(_gate_workflow()) == []


def test_the_gate_workflow_names_no_private_record():
    """The workflow is public text, exactly as ci.yml is."""
    assert _no_private_record_problems(GATE.read_text()) == []


def test_the_shipped_allow_list_is_the_three_seats_the_variable_documents(tmp_path, capsys, monkeypatch):
    """The default is the value the repository variable is documented to hold: `evaluator,release-reviewer,owner`.

    Two signer lists in two spellings is what made an honest receipt unpassable: one side hard-coded person-shaped
    names while the other read `evaluator,release-reviewer,owner`, so a receipt signed by a seat was refused by the
    CI that was supposed to accept it. The default here is therefore not "no names" (which refuses every receipt)
    and not a list of people: it is the three seats, and `$RELEASE_SIGNERS` or `--signers` overrides it. The
    documentation, the constant and the workflow's own note are one value, and this test reads all three.
    """
    assert verify_receipt.DEFAULT_SIGNERS == ("evaluator", "release-reviewer", "owner")
    assert ",".join(verify_receipt.DEFAULT_SIGNERS) == "evaluator,release-reviewer,owner"
    prose = ast.get_docstring(ast.parse(SCRIPT.read_text()), clean=False) or ""
    assert "evaluator,release-reviewer,owner" in prose, "the verifier's docstring does not give the variable's value"
    # the value as the workflow documents it, rebuilt from the default rather than searched for whole: the gate
    # file is public text and the third seat's name is an internal word there, so the note names that role as the
    # value's third entry and the two seats it spells out -- dropping the third seat from the default breaks this
    # read just as a docstring that stopped giving the value does.
    note = ",".join(verify_receipt.DEFAULT_SIGNERS[:-1])
    assert f"the value is `{note}` followed by that third role" in GATE.read_text(), \
        "the gate workflow does not document the variable's value as the verifier ships it"
    # nothing configured: every seat passes, and no other name does -- the new seat alone admitted, nothing
    # beside it. A receipt signed as `owner` verifies locally and in CI with no configuration, and a name that
    # merely resembles a seat (`owner-foo`) or is nobody's seat at all is refused by the same default.
    monkeypatch.delenv("RELEASE_SIGNERS", raising=False)
    (tmp_path / "seat.json").write_text(json.dumps(_receipt()))
    assert verify_receipt.main([str(tmp_path / "seat.json"), "--tag-commit", COMMIT, "--wheel", WHEEL]) == 0, \
        capsys.readouterr().out
    (tmp_path / "owner.json").write_text(json.dumps(_receipt(
        signature={"reviewer": "owner", "role": "reviewer", "independent": True, "date": "2026-12-13"})))
    assert verify_receipt.main([str(tmp_path / "owner.json"), "--tag-commit", COMMIT, "--wheel", WHEEL]) == 0, \
        capsys.readouterr().out
    for name in ("someone", "owner-foo", "admin"):
        (tmp_path / "other.json").write_text(json.dumps(_receipt(
            signature={"reviewer": name, "role": "reviewer", "independent": True, "date": "2026-12-13"})))
        assert verify_receipt.main([str(tmp_path / "other.json"), "--tag-commit", COMMIT, "--wheel", WHEEL]) == 2, name
        assert "not one of the reviewers allowed to sign" in capsys.readouterr().out
    person = {"reviewer": "evaluator-9f2c", "role": "reviewer", "independent": True, "date": "2026-12-13"}
    (tmp_path / "person.json").write_text(json.dumps(_receipt(signature=person)))
    assert verify_receipt.main([str(tmp_path / "person.json"), "--tag-commit", COMMIT, "--wheel", WHEEL]) == 2
    assert "not one of the reviewers allowed to sign" in capsys.readouterr().out


def test_the_variable_overrides_the_default_and_an_empty_flag_refuses(tmp_path, capsys, monkeypatch):
    """`RELEASE_SIGNERS` names who may sign here; `--signers ""` asks for nobody, and gets nobody."""
    monkeypatch.setenv("RELEASE_SIGNERS", "evaluator-9f2c")
    (tmp_path / "person.json").write_text(json.dumps(_receipt(
        signature={"reviewer": "evaluator-9f2c", "role": "reviewer", "independent": True, "date": "2026-12-13"})))
    assert verify_receipt.main([str(tmp_path / "person.json"), "--tag-commit", COMMIT, "--wheel", WHEEL]) == 0
    (tmp_path / "seat.json").write_text(json.dumps(_receipt()))
    assert verify_receipt.main([str(tmp_path / "seat.json"), "--tag-commit", COMMIT, "--wheel", WHEEL]) == 2
    assert "not one of the reviewers allowed to sign" in capsys.readouterr().out
    assert verify_receipt.main([str(tmp_path / "seat.json"), "--tag-commit", COMMIT, "--wheel", WHEEL,
                                "--signers", ""]) == 2
    assert "names no reviewer" in capsys.readouterr().out


# ----------------------------------------------------------------------------------- the replay, in this file


def _gate_step(job: dict, needle: str) -> dict:
    """The one step of a job whose name or command carries `needle`."""
    return next(step for step in _steps(job)
                if needle in str(step.get("name") or "") + "\n" + str(step.get("run") or ""))


def _gate_env(key: str, value: str):
    def edit(wf, text):
        _gate_job(wf, "gate")["env"][key] = value
        return wf, text
    return edit


def _gate_renamed(name: str):
    def edit(wf, text):
        _gate_job(wf, "gate")["name"] = name
        return wf, text
    return edit


def _gate_posts_edited(old: str, new: str):
    """Edit a status the gate posts: the shape a future edit to the failing or the pending line takes."""
    def edit(wf, text):
        for step in _steps(_gate_job(wf, "gate")):
            step["run"] = str(step.get("run", "")).replace(old, new)
        return wf, text
    return edit


def _gate_commit_set_on(what: str):
    def edit(wf, text):
        for step in _steps(_gate_job(wf, "gate")):
            if "statuses/" in str(step.get("run", "")):
                step["env"]["COMMIT"] = what
        return wf, text
    return edit


def _final_status_step(wf) -> dict:
    """The gate's last post: the one that reads `job.status`."""
    return next(step for step in _steps(_gate_job(wf, "gate"))
                if (step.get("env") or {}).get("VERDICT") is not None)


def _final_status_if_removed():
    def edit(wf, text):
        _final_status_step(wf).pop("if", None)
        return wf, text
    return edit


def _final_status_forced():
    """The branch a hurried edit writes: `if true; then`, which posts success whatever happened."""
    def edit(wf, text):
        step = _final_status_step(wf)
        step["run"] = str(step["run"]).replace(VERDICT_BRANCH, "true")
        return wf, text
    return edit


def _final_status_reads_a_ref():
    def edit(wf, text):
        _final_status_step(wf)["env"]["VERDICT"] = "${{ github.ref_name }}"
        return wf, text
    return edit


def _status_url_fixed():
    """The post that lands on `main` whatever commit the run is judging."""
    def edit(wf, text):
        for step in _steps(_gate_job(wf, "gate")):
            step["run"] = str(step.get("run", "")).replace("statuses/$COMMIT", "statuses/main")
        return wf, text
    return edit


def _pending_moved_last():
    """The pending post after the verification: the ordering that leaves an earlier green in place."""
    def edit(wf, text):
        job = _gate_job(wf, "gate")
        pending = job["steps"].pop(_index(job["steps"], "state=pending"))
        job["steps"].append(pending)
        return wf, text
    return edit


def _dispatch_guard_removed():
    def edit(wf, text):
        job = _gate_job(wf, "gate")
        job["steps"] = [step for step in job["steps"]
                        if "refs/heads/release/" not in str(step.get("run") or "")]
        return wf, text
    return edit


def _push_set(filters):
    def edit(wf, text):
        _gate_events(wf)["push"] = filters
        return wf, text
    return edit


def _event_removed(event: str):
    def edit(wf, text):
        _gate_events(wf).pop(event, None)
        return wf, text
    return edit


def _verify_step(job: dict) -> dict:
    return _verify_steps(job)[0]


def _verify_step_removed(job_name: str):
    def edit(wf, text):
        job = _gate_job(wf, job_name)
        job["steps"] = [step for step in job["steps"] if step not in _verify_steps(job)]
        return wf, text
    return edit


def _verify_step_replaced(job_name: str):
    """The verify step kept as an echo: `cut-release` and `publish` still run the verifier, so "some job runs it"
    stays true while the job that posts the status checks nothing."""
    def edit(wf, text):
        _verify_step(_gate_job(wf, job_name))["run"] = "echo the receipt is fine"
        return wf, text
    return edit


def _continue_on_error(job_name: str):
    def edit(wf, text):
        _verify_step(_gate_job(wf, job_name))["continue-on-error"] = True
        return wf, text
    return edit


def _commit_fed_as(what: str):
    def edit(wf, text):
        step = _verify_step(_gate_job(wf, "gate"))
        step["run"] = str(step["run"]).replace('commit="$GITHUB_SHA"', f'commit="{what}"')
        return wf, text
    return edit


def _release_dropped(job_name: str):
    def edit(wf, text):
        step = _verify_step(_gate_job(wf, job_name))
        step["run"] = str(step["run"]).replace(' --release "$VERSION"', "")
        return wf, text
    return edit


def _publish_commit_guard_removed():
    def edit(wf, text):
        step = _verify_step(_gate_job(wf, "publish"))
        step["run"] = str(step["run"]).replace(COMMIT_SOURCE["publish"], "if false; then")
        return wf, text
    return edit


def _version_check_loosened():
    """The prefix glob: `[0-9]*` admits `0.7.0-py3`."""
    def edit(wf, text):
        step = _gate_step(_gate_job(wf, "cut-release"), "bare version")
        step["run"] = ('case "$VERSION" in [0-9]*) ;; *) echo "version must be a bare version such as 0.7.0" >&2; '
                       'exit 1 ;; esac')
        return wf, text
    return edit


def _tag_check_neutered():
    """The refusal this round removes: the tag ref is the only question, so a draft's own tag reads as "no tag"."""
    def edit(wf, text):
        step = _gate_step(_gate_job(wf, "cut-release"), "the tag and the draft")
        step["run"] = ('if gh api "repos/$GITHUB_REPOSITORY/git/ref/tags/v$VERSION" >/dev/null 2>&1; then\n'
                       '  echo "tag v$VERSION already exists: a release tag is never moved" >&2\n  exit 1\nfi')
        return wf, text
    return edit


def _cleanup_removed():
    def edit(wf, text):
        job = _gate_job(wf, "cut-release")
        job["steps"] = [step for step in job["steps"] if "cleanup" not in str(step.get("name") or "")]
        return wf, text
    return edit


def _receipt_from_an_unnamed_file(job_name: str):
    """The fourth source this round removes: `receipt/RELEASE-OK.json` read on the chance it is there."""
    def edit(wf, text):
        step = _gate_step(_gate_job(wf, job_name), "the receipt, by asset id")
        step["run"] = str(step["run"]).replace(
            "mkdir -p receipt\n",
            'mkdir -p receipt\nif [ -f receipt/RELEASE-OK.json ]; then echo "taking the receipt from the checkout"; fi\n')
        return wf, text
    return edit


def _publish_lookup_by_tag():
    """The lookup F2 fixes: `releases/tags/{tag}` answers for a published release, and the cut makes a draft."""
    def edit(wf, text):
        step = _gate_step(_gate_job(wf, "publish"), "select(.tag_name ==")
        step["run"] = ('id=$(gh api "repos/$GITHUB_REPOSITORY/releases/tags/v$VERSION" --jq .id 2>/dev/null || true)\n'
                       'test -n "$id" || exit 1\n')
        return wf, text
    return edit


def _publish_with_the_cut():
    def edit(wf, text):
        _gate_job(wf, "publish")["if"] = ("github.event_name == 'workflow_dispatch' && inputs.operation == 'cut' "
                                          "&& inputs.version != ''")
        return wf, text
    return edit


def _publish_input_restored():
    """The input that let one dispatch cut and publish."""
    def edit(wf, text):
        inputs = _gate_events(wf)["workflow_dispatch"]["inputs"]
        inputs["publish"] = {"description": "publish it too", "type": "boolean", "default": False}
        return wf, text
    return edit


def _cut_step_removed(needle: str):
    def edit(wf, text):
        job = _gate_job(wf, "cut-release")
        job["steps"] = [step for step in job["steps"]
                        if needle not in str(step.get("name") or "") + "\n" + str(step.get("run") or "")]
        return wf, text
    return edit


def _cut_edited(old: str, new: str):
    def edit(wf, text):
        for step in _steps(_gate_job(wf, "cut-release")):
            step["run"] = str(step.get("run", "")).replace(old, new)
        return wf, text
    return edit


def _cut_check_moved_last():
    """The status lookup after the tag creation: the order a hurried edit produces, and the one that tags anyway."""
    def edit(wf, text):
        job = _gate_job(wf, "cut-release")
        lookup = job["steps"].pop(_index(job["steps"], "commits/$COMMIT/status"))
        job["steps"].append(lookup)
        return wf, text
    return edit


def _publish_needs_restored():
    """The `needs: gate` this round removes: publish must verify with its write token, not wait for a read-only job."""
    def edit(wf, text):
        _gate_job(wf, "publish")["needs"] = "gate"
        return wf, text
    return edit


def _gate_runs_on_publish():
    """Remove the gate's publish exclusion: a publish dispatch then runs the gate and posts a misleading failure."""
    def edit(wf, text):
        _gate_job(wf, "gate").pop("if", None)
        return wf, text
    return edit


def _publish_verify_moved_last():
    def edit(wf, text):
        job = _gate_job(wf, "publish")
        verify = job["steps"].pop(_index(job["steps"], "tools/release/verify_receipt.py"))
        job["steps"].append(verify)
        return wf, text
    return edit


def _environment_named(name: str):
    def edit(wf, text):
        _gate_job(wf, "publish")["environment"] = {"name": name, "url": "https://pypi.org/project/deixon-engine/"}
        return wf, text
    return edit


def _note_dropped():
    def edit(wf, text):
        return wf, text.replace(ENVIRONMENT_NOTE, "a setting")
    return edit


def _header_edited(old: str, new: str):
    def edit(wf, text):
        return wf, text.replace(old, new)
    return edit


def _verify_step_edited(job_name: str, old: str, new: str):
    def edit(wf, text):
        step = _verify_step(_gate_job(wf, job_name))
        step["run"] = str(step["run"]).replace(old, new)
        return wf, text
    return edit


def _verify_env_dropped(job_name: str, key: str):
    def edit(wf, text):
        _verify_step(_gate_job(wf, job_name))["env"].pop(key, None)
        return wf, text
    return edit


def _build_step_removed(job_name: str):
    def edit(wf, text):
        job = _gate_job(wf, job_name)
        job["steps"] = [step for step in job["steps"] if "python -m build --wheel" not in str(step.get("run", ""))]
        return wf, text
    return edit


# --- F-C: the six edits that kept every test green while the guard stayed textual ----------------------------------
#
# Each of these leaves the step in place with its words in it, and each was measured passing all 96 tests before this
# round. Two are caught by reading the step and two by running it; the row for each names the sentence it now
# reports, and `MASKING_EDITS` runs the ones that change the shell.


def _verify_step_skipped(job_name: str):
    """`if: false`: the step is skipped, the job ends `success`, and the status posted is green with nothing read."""
    def edit(wf, text):
        _verify_step(_gate_job(wf, job_name))["if"] = False
        return wf, text
    return edit


def _verify_call_swallowed(job_name: str):
    """`|| true` on the call: the verifier runs, refuses, and the step's last command succeeds."""
    def edit(wf, text):
        step = _verify_step(_gate_job(wf, job_name))
        step["run"] = str(step["run"]).replace("check receipt/RELEASE-OK.json\n",
                                               "check receipt/RELEASE-OK.json || true\n")
        return wf, text
    return edit


def _verify_step_exits_first(job_name: str):
    """`exit 0` as the step's first line: the verifier is named three inches below and never reached."""
    def edit(wf, text):
        step = _verify_step(_gate_job(wf, job_name))
        step["run"] = "exit 0\n" + str(step["run"])
        return wf, text
    return edit


def _verify_step_echoed(job_name: str):
    """The verifier's path printed instead of run: a step that succeeds and checks nothing."""
    def edit(wf, text):
        step = _verify_step(_gate_job(wf, job_name))
        step["run"] = ('echo "python3 tools/release/verify_receipt.py receipt/RELEASE-OK.json '
                       '--tag-commit $GITHUB_SHA --wheel-file dist/*.whl"\n')
        return wf, text
    return edit


def _wheel_version_loosened():
    """The step kept, its comparison gone: the wheel's version is printed and nothing refuses it."""
    def edit(wf, text):
        step = _gate_step(_gate_job(wf, "cut-release"), "names the version")
        step["run"] = 'set -eu\nwheel=$(ls dist/*.whl)\necho "the wheel names $VERSION"\n'
        return wf, text
    return edit


def _paginate_removed():
    def edit(wf, text):
        for job in (wf.get("jobs") or {}).values():
            for step in _steps(job):
                step["run"] = str(step.get("run") or "").replace(" --paginate", "")
        return wf, text
    return edit


def _publish_reads_the_latest():
    """The other lookup that finds a release and the wrong one: the most recent *published* release."""
    def edit(wf, text):
        step = _gate_step(_gate_job(wf, "publish"), "select(.tag_name ==")
        step["run"] = ('set -eu\nid=$(gh api "repos/$GITHUB_REPOSITORY/releases/latest" --jq .id)\n'
                       'echo "RELEASE_ID=$id" >> "$GITHUB_ENV"\n')
        return wf, text
    return edit


# --- F-A: the order this round removes, planted as code, so the resume check has something to refuse ---------------


def _resume_reads_the_ref_only():
    """The tag ref as the only question: 404 for the workflow's own draft, and a second draft is made."""
    def edit(wf, text):
        step = _resume_step(wf)
        step["run"] = (
            "set -eu\n"
            "created=0\n"
            'if gh api "repos/$GITHUB_REPOSITORY/git/ref/tags/v$VERSION" >/dev/null 2>&1; then\n'
            '  tagged=$(gh api "repos/$GITHUB_REPOSITORY/git/ref/tags/v$VERSION" --jq \'.object.sha\')\n'
            '  if [ "$tagged" != "$COMMIT" ]; then echo "a release tag is never moved" >&2; exit 1; fi\n'
            '  echo "tag v$VERSION already exists: resuming the cut"\n'
            "else\n"
            "  created=1\n"
            "fi\n"
            '{\n  echo "CREATED_TAG=$created"\n  echo "CREATED_RELEASE=$created"\n} >> "$GITHUB_ENV"\n')
        return wf, text
    return edit


def _resume_ignores_two_drafts():
    """`head -1` over two drafts: the first one the API listed is the one that gets finished."""
    def edit(wf, text):
        step = _resume_step(wf)
        step["run"] = str(step["run"]).replace('if [ "$count" -gt 1 ]; then', "if false; then")
        return wf, text
    return edit


def _publish_head_1_over_two_drafts():
    """The guess on the publish side: the first release carrying the tag is the one published, whatever the second."""
    def edit(wf, text):
        step = _gate_step(_gate_job(wf, "publish"), "select(.tag_name ==")
        step["run"] = ('set -eu\n'
                       'id=$(gh api "repos/$GITHUB_REPOSITORY/releases?per_page=100" --paginate \\\n'
                       '       --jq ".[] | select(.tag_name == \\"v$VERSION\\") | .id" | head -1)\n'
                       'if [ -z "${id:-}" ]; then echo "nothing to publish" >&2; exit 1; fi\n'
                       'echo "RELEASE_ID=$id" >> "$GITHUB_ENV"\n')
        return wf, text
    return edit


# --- F-E: what a cut that is cancelled, times out or did not create must not leave behind --------------------------


def _cleanup_without_cancel():
    def edit(wf, text):
        step = next(candidate for candidate in _steps(_gate_job(wf, "cut-release"))
                    if "cleanup" in str(candidate.get("name") or ""))
        step["if"] = "failure()"
        return wf, text
    return edit


def _cleanup_deletes_what_it_did_not_create():
    def edit(wf, text):
        step = next(candidate for candidate in _steps(_gate_job(wf, "cut-release"))
                    if "cleanup" in str(candidate.get("name") or ""))
        step["run"] = str(step["run"]).replace('if [ "${CREATED_TAG:-0}" = "1" ]; then', "if true; then")
        return wf, text
    return edit


def _job_timeout_under_its_steps():
    def edit(wf, text):
        _gate_job(wf, "cut-release")["timeout-minutes"] = 10
        return wf, text
    return edit


# --- F-D: the permission decision, and the header that says why ---------------------------------------------------


def _gate_given_write():
    def edit(wf, text):
        _gate_job(wf, "gate")["permissions"] = {"contents": "write", "statuses": "write"}
        return wf, text
    return edit


def _carrier_note_dropped():
    return _header_edited(CARRIER_NOTE, "drafts are listed too")


# --- F-B: the source that cannot work, planted back ---------------------------------------------------------------


def _receipt_path_input_restored():
    def edit(wf, text):
        inputs = _gate_events(wf)["workflow_dispatch"]["inputs"]
        inputs["receipt"] = {"description": "path to RELEASE-OK.json in this checkout", "type": "string",
                             "default": ""}
        return wf, text
    return edit


# --- F-G: the toolchain the reproducibility claim is measured on --------------------------------------------------


def _pin_dropped(key: str):
    def edit(wf, text):
        (wf.get("env") or {})[key] = str(wf["env"][key]).split("==")[0]
        return wf, text
    return edit


def _constraint_file_dropped():
    def edit(wf, text):
        for name in WHEEL_BUILDERS:
            step = next(candidate for candidate in _steps(_gate_job(wf, name))
                        if "python -m build --wheel" in str(candidate.get("run") or ""))
            step["run"] = str(step["run"]).replace('PIP_CONSTRAINT="$RUNNER_TEMP/build-constraints.txt" ', "")
        return wf, text
    return edit


#: The citation a row plants in the workflow, spelled from parts: written out whole it would be the very citation
#: the public-tree rule refuses in this file, which is tracked and scanned like every other.
_PLANTED_CITATION = ("see " + "/".join(("decisions", "2026-12-13-example.md")))


def _private_path_added():
    def edit(wf, text):
        return wf, text + "\n# " + _PLANTED_CITATION + "\n"
    return edit


# --- the unified publish preconditions ------------------------------------------------------------------------
#
# The publish job runs `check_publish_ready.py` after the receipt verifies and before PyPI. The check reads the
# step and the verify steps that carry `--require`, so each of the preconditions can be planted back as a mutation
# and shown to flip the verdict.


REQUIRE_SET = "readiness,engine-suite,lockstep,owner-auth"


def _publish_ready_step(wf: dict) -> dict | None:
    return next((step for step in _steps(_gate_job(wf, "publish") or {})
                 if "tools/release/check_publish_ready.py" in str(step.get("run") or "")), None)


def _require_gate_dropped(gate: str):
    """Remove one extended gate from every verify step's `--require` list."""
    def edit(wf, text):
        remaining = [name for name in REQUIRE_SET.split(",") if name != gate]
        old = "--require " + REQUIRE_SET
        new = "--require " + ",".join(remaining)
        for job in (wf.get("jobs") or {}).values():
            for step in _steps(job):
                step["run"] = str(step.get("run") or "").replace(old, new)
        return wf, text
    return edit


def _publish_ready_step_removed():
    def edit(wf, text):
        job = _gate_job(wf, "publish")
        job["steps"] = [step for step in job["steps"]
                        if "tools/release/check_publish_ready.py" not in str(step.get("run") or "")]
        return wf, text
    return edit


def _publish_ready_moved_after_pypi():
    def edit(wf, text):
        job = _gate_job(wf, "publish")
        step = _publish_ready_step(wf)
        job["steps"].remove(step)
        job["steps"].append(step)
        return wf, text
    return edit


def _publish_ready_continue_on_error():
    def edit(wf, text):
        _publish_ready_step(wf)["continue-on-error"] = True
        return wf, text
    return edit


def _publish_ready_swallows_exit():
    def edit(wf, text):
        step = _publish_ready_step(wf)
        step["run"] = str(step["run"]).replace('--commit "$commit"', '--commit "$commit" || true')
        return wf, text
    return edit


def _publish_ready_env_dropped(key: str):
    def edit(wf, text):
        (_publish_ready_step(wf).get("env") or {}).pop(key, None)
        return wf, text
    return edit


def _decision_download_removed():
    """Delete only the decision-record download step, leaving the receipt and wheel download in place."""
    def edit(wf, text):
        job = _gate_job(wf, "publish")
        job["steps"] = [step for step in job["steps"]
                        if 'select(.name == "publish-decision.md")' not in str(step.get("run") or "")]
        return wf, text
    return edit


def _decision_passed_unconditionally():
    """Pass `--decision` as a bare flag: the asset may be absent, and the checker then gets a dangling path."""
    def edit(wf, text):
        step = _publish_ready_step(wf)
        step["run"] = (
            "set -eu\n"
            "python3 tools/release/check_publish_ready.py \\\n"
            '  --receipt receipt/RELEASE-OK.json \\\n'
            '  --version "$VERSION" \\\n'
            '  --commit "$commit" \\\n'
            '  --decision receipt/publish-decision.md\n'
        )
        return wf, text
    return edit


def publish_ready_problems(wf: dict, text: str) -> list[str]:
    """The unified preconditions run after the receipt verifies and before PyPI, and their exit reaches the job.

    The publish-ready step is the one place the preconditions that are not receipt fields are enforced, so it must
    be present, must run the checker (not echo it), must pass the receipt, version and commit, must run before
    PyPI, must not be skipped or swallow the checker's exit, and must hand the checker the two things it reads
    from the environment: the signer allow-list and the decision source. The three verify steps must also name the
    extended gate set in `--require`, because the verifier enforces it by the receipt's release.
    """
    publish = _gate_job(wf, "publish")
    if publish is None:
        return ["no publish job"]
    steps = _steps(publish)
    ready = [step for step in steps if "tools/release/check_publish_ready.py" in str(step.get("run") or "")]
    if not ready:
        return ["publish has no step that runs check_publish_ready.py"]
    problems = []
    step = ready[0]
    run = str(step.get("run") or "")
    for flag in ("--receipt", "--version", "--commit"):
        if flag not in run:
            problems.append(f"the publish-ready step does not pass {flag} to the checker")
    ready_index = _index(steps, "tools/release/check_publish_ready.py")
    pypi_index = _index(steps, "Publish to PyPI")
    if pypi_index < 0:
        pypi_index = next((index for index, candidate in enumerate(steps)
                           if "gh-action-pypi-publish" in str(candidate.get("uses") or "")), -1)
    if pypi_index >= 0 and ready_index > pypi_index:
        problems.append("the publish-ready step runs after Publish to PyPI")
    if step.get("continue-on-error") not in (None, False):
        problems.append("the publish-ready step carries continue-on-error, so a refusal leaves publish green")
    commands = _commands(run)
    if any("check_publish_ready.py" in command and re.search(r"\|\|\s*(true|:|exit\s+0)\b", command)
           for command in commands):
        problems.append("the publish-ready step swallows the checker's exit with `|| true`")
    env = step.get("env") or {}
    if env.get("RELEASE_SIGNERS") != "${{ vars.RELEASE_SIGNERS }}":
        problems.append("the publish-ready step does not pass RELEASE_SIGNERS to the checker")
    if env.get("DEIXON_GOVERNANCE_REPO") != "${{ vars.DEIXON_GOVERNANCE_REPO }}":
        problems.append("the publish-ready step does not pass the decision source to the checker")
    for name in VERIFYING_JOBS:
        job = _gate_job(wf, name)
        if job is None:
            continue
        for vstep in _verify_steps(job):
            vrun = str(vstep.get("run") or "")
            if ("--require " + REQUIRE_SET) not in vrun:
                for gate in REQUIRE_SET.split(","):
                    if gate not in vrun:
                        problems.append(f"{name} does not require the {gate} gate")
    return problems


def publish_decision_problems(wf: dict, text: str) -> list[str]:
    """The decision record is a publish-decision.md asset on the release, read by id and passed to the checker.

    The publish job downloads the decision record by asset id from the same release it publishes -- never from a
    name in a list or a path in the tree -- before the preconditions run, and passes it as `--decision` only when
    the asset was present. An unconditional `--decision receipt/publish-decision.md` points the checker at a path
    that may not exist, so the step must gate the flag on the file it downloaded.
    """
    publish = _gate_job(wf, "publish")
    if publish is None:
        return ["no publish job"]
    steps = _steps(publish)
    problems = []
    download = next((step for step in steps
                     if 'select(.name == "publish-decision.md")' in str(step.get("run") or "")), None)
    ready = _publish_ready_step(wf)
    if download is None:
        problems.append("publish does not download publish-decision.md by asset id from the release, so the "
                        "decision record never reaches the preconditions")
    else:
        run = str(download.get("run") or "")
        if "releases/$RELEASE_ID" not in run:
            problems.append("publish downloads publish-decision.md from something other than the release it publishes")
        if "releases/assets/" not in run:
            problems.append("publish downloads publish-decision.md not by asset id")
        ready_index = _index(steps, "tools/release/check_publish_ready.py")
        if ready_index < 0:
            problems.append("publish has no preconditions step to hand the decision record to")
        elif steps.index(download) > ready_index:
            problems.append("publish downloads publish-decision.md after the preconditions run, so the decision is "
                            "never read")
    if ready is not None:
        rrun = str(ready.get("run") or "")
        if "receipt/publish-decision.md" not in rrun:
            problems.append("the publish-ready step never names the downloaded decision record")
        elif "[ -f receipt/publish-decision.md ]" not in rrun:
            problems.append("the publish-ready step passes --decision unconditionally, so an absent asset leaves a "
                            "dangling path for the checker")
        if "--decision" not in rrun:
            problems.append("the publish-ready step never passes --decision, so the downloaded decision record is ignored")
    return problems


#: The checks, each keyed by the claim it makes. Every row below names one, so a row cannot be read against a check
#: it does not drive.
GATE_CHECKS = {
    "status-name": lambda wf, text: status_name_problems(wf),
    "final-status": lambda wf, text: final_status_problems(wf),
    "step-order": lambda wf, text: step_order_problems(wf),
    "release-branch": lambda wf, text: release_branch_problems(wf),
    "cut-release": lambda wf, text: cut_release_problems(wf),
    "failed-cut": lambda wf, text: failed_cut_problems(wf),
    "receipt-source": receipt_source_problems,
    "receipt-before-publish": lambda wf, text: receipt_before_publish_problems(wf),
    "one-operation": lambda wf, text: one_operation_problems(wf),
    "environment": environment_problems,
    "verifier": lambda wf, text: verifier_problems(wf),
    "invocation": lambda wf, text: invocation_problems(wf),
    "wheel-version": lambda wf, text: wheel_version_problems(wf),
    "pagination": lambda wf, text: pagination_problems(wf),
    "publish-one-release": lambda wf, text: publish_one_release_problems(wf),
    "resume": lambda wf, text: resume_problems(wf),
    "carrier": carrier_problems,
    "build-pins": lambda wf, text: build_pin_problems(wf),
    "verify-commit": lambda wf, text: verify_commit_problems(wf),
    "no-continue-on-error": lambda wf, text: continue_on_error_problems(wf),
    "tokens": lambda wf, text: token_problems(wf),
    "header": lambda wf, text: header_problems(text),
    "public-text": lambda wf, text: _no_private_record_problems(text),
    "publish-ready": lambda wf, text: publish_ready_problems(wf, text),
    "gate-publish-skip": lambda wf, text: gate_publish_skip_problems(wf),
    "publish-decision": publish_decision_problems,
}

#: Rule 12's replay, over the workflow this file reads: (the check, the edit that breaks the claim, the sentence the
#: check reports). Each row proves both halves -- the shipped workflow passes the check, and the edit makes the one
#: sentence that names the fault appear -- so the list of claims cannot rot into prose. The mutation is the tree's,
#: not this file's: a workflow is configuration, and the fixture a row drives is the shipped one edited in memory.
#: The first block is the review's F3 list: every one of those edits kept the old 54 tests green.
GATE_MUTATIONS = {
    # --- F3: the status a rule reads, and the failure paths behind it.
    "final-status-not-always": (
        "final-status", _final_status_if_removed(),
        "the final status step does not run after a failure"),
    "final-status-forced-true": (
        "final-status", _final_status_forced(),
        "the final status posts success without reading the job's verdict"),
    "final-status-reads-the-ref": (
        "final-status", _final_status_reads_a_ref(),
        "the gate posts no status from the job's own verdict"),
    "pending-post-moved-after-verification": (
        "step-order", _pending_moved_last(),
        "the pending status is not the gate's first step"),
    "status-posted-on-a-fixed-ref": (
        "status-name", _status_url_fixed(),
        "a status the gate posts is not posted on $COMMIT"),
    "gate-verify-deleted": (
        "verifier", _verify_step_removed("gate"),
        "gate runs no receipt verification"),
    "gate-verify-replaced-with-echo": (
        "verifier", _verify_step_replaced("gate"),
        "gate runs no receipt verification"),
    "cut-verify-deleted": (
        "verifier", _verify_step_removed("cut-release"),
        "cut-release runs no receipt verification"),
    "verify-continue-on-error": (
        "no-continue-on-error", _continue_on_error("gate"),
        "gate's step"),
    "cut-verify-continue-on-error": (
        "no-continue-on-error", _continue_on_error("cut-release"),
        "cut-release's step"),
    "publish-verify-continue-on-error": (
        "no-continue-on-error", _continue_on_error("publish"),
        "publish's step"),
    "verifier-fed-another-commit": (
        "verify-commit", _commit_fed_as("0" * 40),
        "gate does not take the commit it verifies from the commit it checked out"),
    "publish-verifies-the-dispatch-ref": (
        "verify-commit", _publish_commit_guard_removed(),
        "publish does not tie the tag's commit to the commit this dispatch is on"),
    "release-not-bound": (
        "verify-commit", _release_dropped("cut-release"),
        "cut-release verifies a receipt without binding it to the release number"),
    "cut-tag-check-removed": (
        "cut-release", _cut_step_removed("the tag and the draft"),
        "cut-release does not check whether the tag already exists"),
    # --- the name a rule matches.
    "gate-job-renamed": (
        "status-name", _gate_renamed("release-gate"),
        "'release-gate' and the status the rule requires is 'release-gate / receipt'"),
    "status-context-renamed": (
        "status-name", _gate_env("STATUS_CONTEXT", "release-gate/receipt"),
        "'release-gate/receipt', and the status the rule requires is 'release-gate / receipt'"),
    "pending-status-dropped": (
        "status-name", _gate_posts_edited("state=pending", "state=success"),
        "the gate posts no pending status"),
    # a refusal that posts nothing leaves an earlier green standing, and a tag rule reads that green.
    "failure-status-dropped": (
        "status-name", _gate_posts_edited("state=failure", "state=pending"),
        "the gate posts no failure status"),
    "status-on-the-ref": (
        "status-name", _gate_commit_set_on("${{ github.ref_name }}"),
        "a status the gate posts is set on something other than the commit"),
    # --- F8: the refs a dispatch may come from, and the tag a failed cut leaves.
    "tags-only": (
        "release-branch", _push_set({"tags": ["v*"]}),
        "names tags and no branch: it runs only on tags"),
    "one-release-branch": (
        "release-branch", _push_set({"branches": ["release/0.7"]}),
        "the gate's push misses the release branch release/0.7.0"),
    "no-dispatch": (
        "release-branch", _event_removed("workflow_dispatch"),
        "the workflow cannot be run by hand"),
    "dispatch-from-any-ref": (
        "release-branch", _dispatch_guard_removed(),
        "a dispatch does not check that it runs on refs/heads/release/*"),
    "failed-cut-strands-the-tag": (
        "failed-cut", _cleanup_removed(),
        "a cut whose upload fails leaves a tag and a receipt-less draft behind"),
    # --- the cut: no status read at all, a status read that accepts anything, or the tag created first.
    "cut-status-not-read": (
        "cut-release", _cut_step_removed("commits/$COMMIT/status"),
        "cut-release does not read the commit's release-gate status"),
    "cut-accepts-any-state": (
        "cut-release", _cut_edited(STATUS_REFUSAL, '[ "$state" != "pending" ]'),
        "cut-release does not refuse a commit whose release-gate status is not success"),
    "cut-tags-before-reading": (
        "cut-release", _cut_check_moved_last(),
        "cut-release creates the tag before it reads the gate's status"),
    "version-is-a-prefix-glob": (
        "cut-release", _version_check_loosened(),
        "cut-release matches the version by prefix glob"),
    "cut-resume-back-to-the-ref": (
        "cut-release", _tag_check_neutered(),
        "cut-release decides whether this cut is new from the tag ref alone"),
    # --- F4: the source of a receipt before the first cut.
    "receipt-taken-from-an-unnamed-file": (
        "receipt-source", _receipt_from_an_unnamed_file("gate"),
        "gate takes the receipt from receipt/RELEASE-OK.json whether or not a step put it there"),
    "receipt-path-input-restored": (
        "receipt-source", _receipt_path_input_restored(),
        "the dispatch takes a `receipt` path input, and a path in the checkout is a path inside the commit being "
        "verified"),
    "pre-cut-source-undocumented": (
        "receipt-source",
        _header_edited("The only receipt before a cut is an asset on an",
                       "A receipt before a cut is an asset somewhere on an"),
        f"the workflow does not say that {PRECUT_NOTE}"),
    "bootstrap-limit-unstated": (
        "receipt-source", _header_edited("the bootstrap is a limit of this plan",
                                         "the first release is gated like every other"),
        "the workflow does not say that the bootstrap is a limit of this plan"),
    # --- F2: the release the cut made is a draft, and publish must find it.
    "publish-looks-up-published-releases-only": (
        "receipt-before-publish", _publish_lookup_by_tag(),
        "publish looks the release up at releases/tags/"),
    "receipt-never-uploaded": (
        "receipt-before-publish", _cut_step_removed("gh release upload"),
        "no job uploads RELEASE-OK.json to the release"),
    "publish-needs-gate-restored": (
        "receipt-before-publish", _publish_needs_restored(),
        "publish waits for the gate"),
    "gate-runs-on-publish": (
        "gate-publish-skip", _gate_runs_on_publish(),
        "the gate does not exclude the publish dispatch"),
    "publish-verifies-late": (
        "receipt-before-publish", _publish_verify_moved_last(),
        "publish uploads the wheel before it verifies the receipt"),
    # --- F6: two acts, two dispatches.
    "one-dispatch-cuts-and-publishes": (
        "one-operation", _publish_with_the_cut(),
        "one dispatch can cut a release and publish it"),
    "publish-input-restored": (
        "one-operation", _publish_input_restored(),
        "the workflow takes a `publish` input"),
    # --- the environment, and the three listed settings.
    "environment-renamed": (
        "environment", _environment_named("release"),
        "publish runs under 'release' and not under the pypi environment"),
    "repository-setting-undocumented": (
        "environment", _note_dropped(),
        "the workflow does not say the environment's required reviewers are a repository setting"),
    "header-claims-a-tag-cannot-skip": (
        "header", _header_edited("the status check a v* tag rule can require",
                                 "the status check a v* tag cannot skip"),
        "the header claims 'cannot skip', and this plan cannot do it"),
    "header-claims-the-environment-approves": (
        "header", _header_edited("has no required reviewers today",
                                 "needs that environment's approval"),
        "the header claims \"needs that environment's approval\", and this plan cannot do it"),
    "trusted-publisher-not-listed": (
        "header", _header_edited("A PyPI trusted publisher registered", "A PyPI API token registered"),
        "the header does not say 'PyPI trusted publisher'"),
    "ruleset-source-not-actions": (
        "header", _header_edited("with that check's **source** set to GitHub Actions",
                                 "with that check required"),
        "the header does not say 'source** set to GitHub Actions'"),
    # --- the verifier: the wheel it holds, the signers it reads, and the build it measures.
    "stated-digest-not-the-wheel": (
        "verifier", _verify_step_edited("gate", '--wheel-file "$wheel"', '--wheel "$wheel_digest"'),
        "gate passes the verifier a stated digest instead of the wheel it holds"),
    "signers-not-read": (
        "verifier", _verify_env_dropped("gate", "RELEASE_SIGNERS"),
        "gate runs the verifier without the repository's RELEASE_SIGNERS"),
    "cut-verifies-an-unbuilt-wheel": (
        "verifier", _build_step_removed("cut-release"),
        "cut-release verifies a wheel it did not build from the commit"),
    # --- the token and the pins.
    "unpinned-action": (
        "tokens", lambda wf, text: (wf["jobs"]["gate"]["steps"].append({"uses": "actions/checkout@v7"}), (wf, text))[1],
        "unpinned action actions/checkout@v7"),
    "gate-cannot-set-a-status": (
        "tokens",
        lambda wf, text: (wf["jobs"]["gate"]["permissions"].pop("statuses"), (wf, text))[1],
        "gate permissions ['contents']"),
    # --- F-C: the guard was textual. Each of these kept all 96 tests green before this round.
    "gate-verify-skipped": (
        "invocation", _verify_step_skipped("gate"),
        "gate's verify step is conditional"),
    "publish-verify-skipped": (
        "invocation", _verify_step_skipped("publish"),
        "publish's verify step is conditional"),
    "gate-verify-swallows-the-exit": (
        "invocation", _verify_call_swallowed("gate"),
        "gate's verify step swallows the verifier's exit with `|| true`"),
    "cut-verify-exits-before-checking": (
        "invocation", _verify_step_exits_first("cut-release"),
        "cut-release's verify step exits 0 before it runs the verifier"),
    "gate-verify-echoed": (
        "invocation", _verify_step_echoed("gate"),
        "gate's verify step never invokes the verifier"),
    "wheel-version-step-deleted": (
        "wheel-version", _cut_step_removed("names the version"),
        "cut-release does not compare the wheel's version with the version it is cutting"),
    "wheel-version-step-loosened": (
        "wheel-version", _wheel_version_loosened(),
        "cut-release does not compare the wheel's version with the version being cut"),
    "release-list-without-paginate": (
        "pagination", _paginate_removed(),
        "reads one page of releases"),
    "publish-takes-the-latest-release": (
        "receipt-before-publish", _publish_reads_the_latest(),
        "publish takes the release from releases/latest"),
    # --- F-E: two drafts under one tag name, and the guess that picks one.
    "publish-head-1-over-two-drafts": (
        "publish-one-release", _publish_head_1_over_two_drafts(),
        "publish's lookup with two releases: expected exit 1"),
    "cut-head-1-over-two-drafts": (
        "resume", _resume_ignores_two_drafts(),
        "two releases carry the tag and the cut picks one"),
    # --- F-A: the resume branch, against the state GitHub leaves: a draft with no tag ref.
    "cut-resume-reads-the-ref-only": (
        "resume", _resume_reads_the_ref_only(),
        "a draft with no tag ref is the state GitHub leaves for every draft"),
    # --- F-E: what a cancelled, timed-out or resumed cut must not leave, and what it must not delete.
    "cleanup-without-cancelled": (
        "failed-cut", _cleanup_without_cancel(),
        "a cancelled cut leaves its tag and its draft behind"),
    "cleanup-deletes-what-it-did-not-create": (
        "failed-cut", _cleanup_deletes_what_it_did_not_create(),
        "cut-release deletes the tag even when this run did not create it"),
    "job-timeout-below-its-steps": (
        "failed-cut", _job_timeout_under_its_steps(),
        "and the runner runs no step after that"),
    # --- F-D: the gate's token, and the header that says why it is the token it is.
    "gate-given-contents-write": (
        "carrier", _gate_given_write(),
        "the gate holds contents: write"),
    "carrier-note-dropped": (
        "carrier", _carrier_note_dropped(),
        "the header does not say that drafts only to a token with push access"),
    # --- F-G: the toolchain the reproducibility claim is measured on.
    "setuptools-pin-dropped": (
        "build-pins", _pin_dropped("PIN_SETUPTOOLS"),
        "the workflow does not pin `PIN_SETUPTOOLS`"),
    "constraint-file-dropped": (
        "build-pins", _constraint_file_dropped(),
        "builds in an isolated environment that resolves setuptools afresh"),
    "header-claims-the-call-creates-the-tag": (
        "header", _header_edited("creates the tag `v$VERSION` with its own `git/refs`",
                                 "creates the tag and the draft in the call that creates the tag"),
        "the header claims 'the call that creates the tag'"),
    "internal-word-added": (
        "public-text", lambda wf, text: (wf, text + "\n# the fleet reads this file\n"),
        "the workflow uses the internal word 'fleet'"),
    # --- the public tree: a citation of a private record is the one thing this workflow may not carry.
    "private-record-cited": (
        "public-text", _private_path_added(), "the workflow names a private path: 'decisions/'"),
    # --- the unified publish preconditions, one row per precondition the check reads.
    "publish-ready-step-deleted": (
        "publish-ready", _publish_ready_step_removed(),
        "no step that runs check_publish_ready.py"),
    "require-readiness-dropped": (
        "publish-ready", _require_gate_dropped("readiness"),
        "does not require the readiness gate"),
    "require-engine-suite-dropped": (
        "publish-ready", _require_gate_dropped("engine-suite"),
        "does not require the engine-suite gate"),
    "require-lockstep-dropped": (
        "publish-ready", _require_gate_dropped("lockstep"),
        "does not require the lockstep gate"),
    "require-owner-auth-dropped": (
        "publish-ready", _require_gate_dropped("owner-auth"),
        "does not require the owner-auth gate"),
    "signers-check-dropped": (
        "publish-ready", _publish_ready_env_dropped("RELEASE_SIGNERS"),
        "does not pass RELEASE_SIGNERS to the checker"),
    "trusted-publisher-record-dropped": (
        "publish-ready", _publish_ready_env_dropped("DEIXON_GOVERNANCE_REPO"),
        "does not pass the decision source to the checker"),
    "publish-ready-moved-after-pypi": (
        "publish-ready", _publish_ready_moved_after_pypi(),
        "runs after Publish to PyPI"),
    "publish-ready-continue-on-error": (
        "publish-ready", _publish_ready_continue_on_error(),
        "carries continue-on-error"),
    "publish-ready-swallows-exit": (
        "publish-ready", _publish_ready_swallows_exit(),
        "swallows the checker's exit"),
    "decision-download-deleted": (
        "publish-decision", _decision_download_removed(),
        "does not download publish-decision.md by asset id"),
    "decision-passed-unconditionally": (
        "publish-decision", _decision_passed_unconditionally(),
        "passes --decision unconditionally"),
}


@pytest.mark.parametrize("name", sorted(GATE_MUTATIONS))
def test_each_gate_mutation_flips_the_verdict_it_names(name):
    """The shipped workflow passes the check; the edit makes the check report the sentence, and only that one.

    Read as a pair: `GATE_CHECKS[check](shipped) == []` is the claim holding, and the mutation is what shows the
    lines the claim rests on are read rather than asserted. A row whose mutation changes nothing fails here with
    the check's list unchanged, which is the same failure a check that cannot fail produces.
    """
    check, mutate, expected = GATE_MUTATIONS[name]
    shipped, text = _gate_workflow(), GATE.read_text()
    assert GATE_CHECKS[check](shipped, text) == [], f"{check} reports the shipped workflow"
    mutated, mutated_text = mutate(_gate_workflow(), text)
    problems = GATE_CHECKS[check](mutated, mutated_text)
    assert any(expected in problem for problem in problems), \
        f"{name}: {check} reports {problems}, and the mutation is not the trap"


def test_every_gate_claim_has_a_mutation_row():
    """A check no row drives is a claim nobody watched fail."""
    assert {row[0] for row in GATE_MUTATIONS.values()} == set(GATE_CHECKS)


#: The edits to a verify step's shell that make a refusal a pass. The rows above say the static check names each one;
#: this runs them, so the check is known to be reading something that would otherwise be green. `if: false` is not
#: here: it changes no shell, and what it does is GitHub's (a skipped step, a `success` job) rather than bash's.
MASKING_EDITS = {
    "the-exit-swallowed": ("gate", _verify_call_swallowed("gate")),
    "exit-zero-first": ("cut-release", _verify_step_exits_first("cut-release")),
    "the-verifier-echoed": ("gate", _verify_step_echoed("gate")),
}


@pytest.mark.parametrize("name", sorted(MASKING_EDITS))
def test_a_masked_verify_step_lets_a_refusal_through_and_is_named(name, tmp_path):
    """F-C: the edited step, run with a verifier that refuses, passes -- which is why the check that reads it exists."""
    job, edit = MASKING_EDITS[name]
    wf, _ = edit(_gate_workflow(), GATE.read_text())
    step = _verify_step(_gate_job(wf, job))
    tree = _sandbox(tmp_path, 2, _world(releases=[(7, f"v{CUT_VERSION}", True, COMMIT, RECEIPT_ASSET)], tag=COMMIT))
    done = _run_step(tree, step["run"])
    assert done.returncode == 0, f"the edit did not neuter the step: {_tail(done)}"
    assert invocation_problems(wf), f"{name}: a verify step that passes the verifier's refusal is not reported"


#: The edits to the shipped verifier's own default: the seat the shipped default admits, dropped. The rows above
#: edit a workflow -- configuration -- while these edit the verifier's text and run the edited copy, so the row
#: cannot be satisfied by the module this file imported at collection: dropping a seat from the default must make
#: the no-configuration run refuse that seat's signature, or the test that reads the default is prose.
SIGNER_DEFAULT_MUTATIONS = {
    # (the default as shipped, the default as edited, the signer the edit must refuse, the seat the control uses)
    "owner-dropped-from-the-default": (
        'DEFAULT_SIGNERS = ("evaluator", "release-reviewer", "owner")',
        'DEFAULT_SIGNERS = ("evaluator", "release-reviewer")',
        "owner", "owner",
    ),
    "owner-admitted-by-prefix": (
        'DEFAULT_SIGNERS = ("evaluator", "release-reviewer", "owner")',
        'DEFAULT_SIGNERS = ("evaluator", "release-reviewer", "owner-foo")',
        "owner", "owner",
    ),
}


@pytest.mark.parametrize(("name", "old", "new", "refused", "control"),
                         [(name, *row) for name, row in sorted(SIGNER_DEFAULT_MUTATIONS.items())])
def test_dropping_a_seat_from_the_shipped_default_refuses_it(name, old, new, refused, control,
                                                             tmp_path, capsys, monkeypatch):
    """The shipped default is read off the file, not the imported module: an edited copy must refuse the dropped
    seat, which is what makes the no-configuration admits above a behaviour rather than a constant's spelling."""
    monkeypatch.delenv("RELEASE_SIGNERS", raising=False)
    text = SCRIPT.read_text()
    assert old in text, f"{name}: the shipped default has moved under the row"
    edited = tmp_path / "verify_receipt.py"
    edited.write_text(text.replace(old, new, 1))
    spec = importlib.util.spec_from_file_location(f"verify_receipt_{name}", edited)
    mutated = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mutated)
    seat = tmp_path / "seat.json"
    seat.write_text(json.dumps(_receipt(
        signature={"reviewer": refused, "role": "reviewer", "independent": True, "date": "2026-12-13"})))
    assert mutated.main([str(seat), "--tag-commit", COMMIT, "--wheel", WHEEL]) == 2, \
        f"{name}: a receipt signed {refused!r} verifies against a default that does not name it"
    assert "not one of the reviewers allowed to sign" in capsys.readouterr().out
    seat.write_text(json.dumps(_receipt(
        signature={"reviewer": control, "role": "reviewer", "independent": True, "date": "2026-12-13"})))
    assert verify_receipt.main([str(seat), "--tag-commit", COMMIT, "--wheel", WHEEL]) == 0, \
        f"{name}: the shipped verifier refuses a seat its own default names"


# ------------------------------------------------------------------- the verifier's --require / --require-full


def test_an_older_receipt_keeps_the_four_gate_bar_without_a_flag(tmp_path, capsys):
    """Neither flag leaves the 0.7.0 bar byte-compatible: four gates, no extended set demanded."""
    assert _run(tmp_path) == 0
    assert "pass:" in capsys.readouterr().out


def test_require_full_demands_the_extended_set_from_an_older_receipt(tmp_path, capsys):
    path = tmp_path / "RELEASE-OK.json"
    path.write_text(json.dumps(_receipt()))
    assert verify_receipt.main([str(path), "--tag-commit", COMMIT, "--wheel", WHEEL, "--signers", SIGNERS,
                                "--require-full"]) == 2
    assert "gate-missing" in capsys.readouterr().out


def test_require_names_the_extended_set_but_an_older_receipt_still_uses_the_four_gate_bar(tmp_path, capsys):
    """`--require` only names what to demand once the set is active; it does not force it for an older receipt."""
    path = tmp_path / "RELEASE-OK.json"
    path.write_text(json.dumps(_receipt()))
    assert verify_receipt.main([str(path), "--tag-commit", COMMIT, "--wheel", WHEEL, "--signers", SIGNERS,
                                "--require", "readiness,engine-suite,lockstep,owner-auth"]) == 0


def test_an_expanded_receipt_passes_with_and_without_require_full(tmp_path, capsys):
    path = tmp_path / "RELEASE-OK.json"
    path.write_text(json.dumps(_expanded_receipt()))
    argv = [str(path), "--tag-commit", COMMIT, "--wheel", WHEEL, "--signers", SIGNERS]
    assert verify_receipt.main(argv) == 0
    assert verify_receipt.main(argv + ["--require-full"]) == 0


def test_an_expanded_receipt_missing_an_extended_gate_is_refused(tmp_path, capsys):
    receipt = _expanded_receipt(gates=[gate for gate in _expanded_receipt()["gates"]
                                       if gate["name"] != "lockstep"])
    path = tmp_path / "RELEASE-OK.json"
    path.write_text(json.dumps(receipt))
    assert verify_receipt.main([str(path), "--tag-commit", COMMIT, "--wheel", WHEEL, "--signers", SIGNERS]) == 2
    assert "lockstep" in capsys.readouterr().out


# ------------------------------------------------------------------- check_publish_ready.py refusals


def _ready_receipt(tmp_path, receipt=None) -> Path:
    path = tmp_path / "RELEASE-OK.json"
    path.write_text(json.dumps(receipt if receipt is not None else _expanded_receipt()))
    return path


def _decision(tmp_path, body: str) -> Path:
    decision = tmp_path / "decision.md"
    decision.write_text(body)
    return decision


def test_check_publish_ready_refuses_an_unset_signer_list(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("RELEASE_SIGNERS", raising=False)
    path = _ready_receipt(tmp_path)
    decision = _decision(tmp_path, f"authorizes release 0.8.0 at {COMMIT}\n"
                                   "trusted publisher registered for release-gate.yml and the pypi environment\n")
    assert check_publish_ready.main(["--receipt", str(path), "--version", "0.8.0", "--commit", COMMIT,
                                     "--decision", str(decision)]) == 2
    assert "RELEASE_SIGNERS is unset or empty" in capsys.readouterr().out


def test_check_publish_ready_refuses_without_a_decision_source(tmp_path):
    path = _ready_receipt(tmp_path)
    lines = check_publish_ready.refusal_lines(str(path), "0.8.0", COMMIT, None, {"RELEASE_SIGNERS": SIGNERS})
    assert any("no decision source" in line for line in lines)


def test_check_publish_ready_refuses_a_decision_that_names_a_wrong_sha(tmp_path):
    path = _ready_receipt(tmp_path)
    decision = _decision(tmp_path, "authorizes release 0.8.0 at " + "f" * 40 + "\n"
                                   "trusted publisher registered for release-gate.yml and the pypi environment\n")
    lines = check_publish_ready.refusal_lines(str(path), "0.8.0", COMMIT, [str(decision)],
                                               {"RELEASE_SIGNERS": SIGNERS})
    assert any("owner-auth-missing" in line for line in lines)


def test_check_publish_ready_refuses_without_a_trusted_publisher_attestation(tmp_path):
    path = _ready_receipt(tmp_path)
    decision = _decision(tmp_path, f"authorizes release 0.8.0 at {COMMIT}\n")
    lines = check_publish_ready.refusal_lines(str(path), "0.8.0", COMMIT, [str(decision)],
                                               {"RELEASE_SIGNERS": SIGNERS})
    assert any("trusted-publisher-missing" in line for line in lines)


def test_check_publish_ready_passes_when_all_preconditions_hold(tmp_path):
    path = _ready_receipt(tmp_path)
    decision = _decision(tmp_path, f"authorizes release 0.8.0 at {COMMIT}\n"
                                   "trusted publisher registered for release-gate.yml and the pypi environment\n")
    lines = check_publish_ready.refusal_lines(str(path), "0.8.0", COMMIT, [str(decision)],
                                               {"RELEASE_SIGNERS": SIGNERS})
    assert lines == []


def test_check_publish_ready_refuses_a_receipt_missing_an_extended_gate(tmp_path):
    receipt = _expanded_receipt(gates=[gate for gate in _expanded_receipt()["gates"]
                                       if gate["name"] != "engine-suite"])
    path = _ready_receipt(tmp_path, receipt)
    decision = _decision(tmp_path, f"authorizes release 0.8.0 at {COMMIT}\n"
                                   "trusted publisher registered for release-gate.yml and the pypi environment\n")
    lines = check_publish_ready.refusal_lines(str(path), "0.8.0", COMMIT, [str(decision)],
                                               {"RELEASE_SIGNERS": SIGNERS})
    assert any("extended-gates-missing" in line and "engine-suite" in line for line in lines)
