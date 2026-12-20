"""The capability map and its change-impact checker: schema, referential integrity, and the
rule-12 mutation rows that prove each check bites.

The checker (tools/dev/change_impact.py) is standard-library only, so this test loads it from
its file instead of importing it -- the same way the leak-check test shells out to it. Each
mutation row below builds a small git repository, runs the checker over it, and shows the named
finding appears only when the row's fault is planted and is absent on the clean fixture.

The five rows the brief names, one fault each:
  * drop-a-mapping      -- a code path's glob is removed from the map: the path is then unmapped.
  * add-unmapped-path   -- a new tracked code file is added outside every glob: default-deny.
  * point-at-missing-claim -- a capability names a claim id absent from docs/claims.md.
  * stale-exemption     -- an exceptions entry whose date has passed is reported, not honoured.
  * missing-delta-row   -- a delta_required capability's code changed with no Capability: trailer.
"""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "dev" / "change_impact.py"
MAP = ROOT / "docs" / "developer" / "capability-map.yaml"


def _load():
    """The checker module, loaded from its file (it is not on the package import path)."""
    spec = importlib.util.spec_from_file_location("change_impact", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CI = _load()

CLAIMS = ("| id | wording | kind | grade | scope | area | public evidence | certified |\n"
          "|---|---|---|---|---|---|---|---|\n"
          "| C-REAL | wording | mechanism | Mechanism-tested | from-code | area | none | {certified} |\n")


def _map_yaml(code: str | None = "src/app.py", claims: str = "[C-REAL]") -> str:
    code_line = "    code: []\n" if code is None else f"    code:\n      - {code}\n"
    return (
        "schema: 1\n"
        "capabilities:\n"
        "  C1a:\n"
        "    title: temporal detection\n"
        "    owner: engineer\n"
        + code_line +
        "    tests: []\n"
        "    docs: []\n"
        f"    claims: {claims}\n"
        "    pins: []\n"
        "    golden: []\n"
        "    delta_required: true\n"
        "    public_surface: true\n"
        "    eval_required: true\n"
        "    blog_policy: evidence-only\n"
        "unmapped_allowlist: []\n"
    )


EXCEPTIONS_STALE = (
    "schema: 1\n"
    "exceptions:\n"
    "  - id: x\n"
    "    reason: planted stale waiver\n"
    "    expires: 2000-01-01\n"
    "    waives: [delta_record]\n"
)

EXCEPTIONS_RECERT = (
    "schema: 1\n"
    "exceptions:\n"
    "  - id: r\n"
    "    reason: planted recertification waiver\n"
    "    expires: 2999-01-01\n"
    "    waives: [recertification]\n"
)


def _git(repo: Path, *args: str):
    subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)


def _init(repo: Path):
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "build@example.com")
    _git(repo, "config", "user.name", "builder")


def _write(repo: Path, rel: str, text: str):
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _commit(repo: Path, message: str, trailer: str | None = None):
    _git(repo, "add", "-A")
    msg = message + "\n"
    if trailer:
        msg += "\n" + trailer + "\n"
    _git(repo, "commit", "-q", "-m", msg)


def _build(repo: Path, *, certified: str = "not yet", trailer: str | None = None) -> Path:
    """A clean fixture: one mapped code file, one claim, and (optionally) a second commit that
    touches the mapped file and carries a ``Capability:`` trailer."""
    _init(repo)
    _write(repo, "docs/claims.md", CLAIMS.format(certified=certified))
    _write(repo, "docs/developer/capability-map.yaml", _map_yaml())
    _write(repo, "src/app.py", "x = 1\n")
    _commit(repo, "base")
    if trailer is not None:
        _write(repo, "src/app.py", "x = 2\n")
        _commit(repo, "head", trailer=trailer)
    return repo


def _report(repo: Path, base: str | None = None, head: str | None = None) -> dict:
    exc = repo / "docs" / "developer" / "capability-exceptions.yaml"
    return CI.build_report(repo, base, head, repo / "docs" / "developer" / "capability-map.yaml",
                           exc if exc.is_file() else None)


def _kinds(report: dict) -> set[str]:
    return {f["kind"] for f in report["failing"]}


# ------------------------------------------------------------------------------------------- the fixtures

MUTATIONS = {
    "drop-a-mapping": {
        "build": lambda tmp: _build(tmp / "repo"),
        "mutate": lambda repo: _write(repo, "docs/developer/capability-map.yaml", _map_yaml(code=None)),
        "kind": "unmapped-code",
        "base": None,
        "head": None,
    },
    "add-unmapped-path": {
        "build": lambda tmp: _build(tmp / "repo"),
        "mutate": lambda repo: (_write(repo, "src/extra.py", "y = 2\n"), _git(repo, "add", "src/extra.py")),
        "kind": "unmapped-code",
        "base": None,
        "head": None,
    },
    "point-at-missing-claim": {
        "build": lambda tmp: _build(tmp / "repo"),
        "mutate": lambda repo: _write(repo, "docs/developer/capability-map.yaml",
                                      _map_yaml(claims="[C-GONE]")),
        "kind": "missing-claim",
        "base": None,
        "head": None,
    },
    "stale-exemption": {
        "build": lambda tmp: _build(tmp / "repo"),
        "mutate": lambda repo: _write(repo, "docs/developer/capability-exceptions.yaml", EXCEPTIONS_STALE),
        "kind": "stale-exemption",
        "base": None,
        "head": None,
    },
    "missing-delta-row": {
        "build": lambda tmp: _build(tmp / "repo", trailer="Capability: C1a"),
        "mutate": lambda repo: _git(repo, "commit", "--amend", "-q", "--allow-empty", "-m", "head"),
        "kind": "missing-delta",
        "base": "HEAD~1",
        "head": "HEAD",
    },
}


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_each_mutation_bites(name, tmp_path):
    row = MUTATIONS[name]
    repo = row["build"](tmp_path)
    clean = _report(repo, row["base"], row["head"])
    assert row["kind"] not in _kinds(clean), \
        f"{name}: the clean fixture already reports {row['kind']}: {clean['findings']}"
    row["mutate"](repo)
    mutant = _report(repo, row["base"], row["head"])
    assert row["kind"] in _kinds(mutant), \
        f"{name}: the planted fault did not produce {row['kind']}: {mutant['findings']}"


# --------------------------------------------------------------------------- the shipped map, checked

def test_shipped_map_schema_is_valid():
    problems = CI.schema_problems(CI.load_yaml(MAP))
    assert problems == [], problems[0] if problems else ""


def test_every_capability_claim_exists_in_claims_md():
    report = _report(ROOT)
    assert not [f for f in report["findings"] if f["kind"] == "missing-claim"], \
        [f["message"] for f in report["findings"] if f["kind"] == "missing-claim"]


def test_every_claim_row_maps_to_a_capability():
    report = _report(ROOT)
    assert not [f for f in report["findings"] if f["kind"] == "orphan-claim"], \
        [f["message"] for f in report["findings"] if f["kind"] == "orphan-claim"]


def test_every_referenced_surface_resolves_to_a_tracked_file():
    report = _report(ROOT)
    assert not [f for f in report["findings"] if f["kind"] == "missing-surface"], \
        [f["message"] for f in report["findings"] if f["kind"] == "missing-surface"]


def test_no_code_path_is_unmapped():
    report = _report(ROOT)
    assert not [f for f in report["findings"] if f["kind"] == "unmapped-code"], \
        [f["message"] for f in report["findings"] if f["kind"] == "unmapped-code"]


def test_the_shipped_map_has_no_failing_findings():
    report = _report(ROOT)
    assert report["failing"] == [], "\n".join(f["message"] for f in report["failing"])


# --------------------------------------------------------------------- re-certification, both directions

def test_a_touched_claim_area_requires_recertification_or_exemption(tmp_path):
    repo = _build(tmp_path / "repo", certified="2020-01-01", trailer="Capability: C1a")
    report = _report(repo, "HEAD~1", "HEAD")
    assert "stale-claim" in _kinds(report), report["findings"]
    _write(repo, "docs/developer/capability-exceptions.yaml", EXCEPTIONS_RECERT)
    waived = _report(repo, "HEAD~1", "HEAD")
    assert "stale-claim" not in _kinds(waived), waived["findings"]


def test_a_delta_record_satisfies_a_required_delta(tmp_path):
    repo = _build(tmp_path / "repo", trailer="Capability: C1a")
    report = _report(repo, "HEAD~1", "HEAD")
    assert report["failing"] == [], report["findings"]
