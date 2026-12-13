"""The golden store inside the review: what it claims, on which bytes, and what refuses.

Thirteen cases, each with the mutation that must fail it (``MUTATIONS`` at the bottom). The fixtures are the
``Counter``/``BUGGY`` pair of ``tests/test_golden_jit.py``: the one known tree where a curated property goes
held-at-approval -> confirmed-at-head, so the review's refusal has something to refuse.
``tests/fixtures/shop`` cannot serve here — its spec ``INSTANCEs`` its interface, so a bare ``run_tlc`` on it returns
``tlc:error`` and the golden's own property run would have no verdict.

Everything runs on a real git repository: ancestry (``current``/``behind``/``unrelated``/``unverified``) and the
package-tree identity are git facts, and a plain directory cannot answer them.

``MUTATIONS`` is the executable break-verification list: each row patches one file of a copy of the engine and runs
one test in a subprocess whose ``PYTHONPATH`` points at that copy. The worktree is never patched.
``test_mutations_replay`` drives every row, and first runs one unpatched copy as its control: a harness that fails
everything would prove nothing.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from deixon_engine.guard import canonical, jit, rank
from deixon_engine.review import ReviewRefused
from deixon_engine.review import golden as golden_mod
from deixon_engine.review.diff import review
from deixon_engine.review.report import check_review_report, report_template

# the Counter pair: SPEC's NoLostUpdate holds against FIXED (the lock serialises the increment) and confirms against
# BUGGY. test_golden_jit.test_curated_property_blocks_a_regression_under_gate proves the guard reads the same pair as
# BLOCKING; the review must read it as its refusal, or the two halves of one report disagree.
from test_golden_jit import BUGGY, FIXED, SPEC  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()
CLAIM = "No lost update: when both threads finish, every increment is counted."
CLAIM_LINE = f"    \\* {CLAIM}\n    NoLostUpdate =="
CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n"
SPECS = "pkg/.deixon"


# -- the fixture: a real git repository ---------------------------------------------------------

def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def _commit(repo: Path, msg: str) -> None:
    _git(repo, "commit", "-qam", msg)


def _extract(repo: Path, ref: str, dest: Path) -> Path:
    """``ref``'s tree as plain files: the review compares trees, and the git facts come from ``repo``."""
    from deixon_engine.gitexport import extract_tree
    archive = subprocess.run(["git", "-C", str(repo), "archive", ref], check=True, capture_output=True).stdout
    extract_tree(archive, dest)
    return dest


def _write_counter(repo: Path, code: str) -> None:
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "c.py").write_text(textwrap.dedent(code))
    d = repo / SPECS
    d.mkdir(parents=True, exist_ok=True)
    spec = SPEC.replace("    TypeOK ==", "    \\* The state stays within its declared bounds.\n    TypeOK ==")
    (d / "Counter.tla").write_text(textwrap.dedent(spec.replace("    NoLostUpdate ==", CLAIM_LINE)))
    (d / "Counter.cfg").write_text(CFG)


@pytest.fixture(scope="module")
def bank(tmp_path_factory) -> dict:
    """The approved Counter repository: FIXED approved, a BUGGY commit on top, and a second lineage beside it.

    One real repository, because the golden's ancestry and its package tree are git facts. The store is approved at
    the FIXED commit's sha (not at ``HEAD``: a store whose ``ref`` is not a sha is ``unverified``, which is its own
    case), so a review of FIXED -> BUGGY sees a ``behind`` store, a clean base and a head that confirms.
    """
    root = tmp_path_factory.mktemp("golden-review")
    repo = root / "repo"
    (repo / "pkg").mkdir(parents=True)
    _write_counter(repo, FIXED)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    _git(repo, "add", "-A")
    _commit(repo, "the lock serialises the increment")
    base_sha = _git(repo, "rev-parse", "HEAD")

    store = root / "golden.json"
    props = [("Counter.tla", "Counter.cfg")]
    jit.review(str(repo), base_sha, "pkg", store, props, "accept",
               accept_decided_by={"action": "accept", "request_id": "fixture"})
    data = jit.approve(str(repo), base_sha, "pkg", store, props)
    # the stored-format additions the design needs before R1/R3 and the slice claim can be decided (§2d)
    assert data["ref"] == base_sha and data["pkg"] == "pkg" and data["tree"]
    assert data["properties"][0]["claim"] == CLAIM
    assert data["properties"][0]["verdict_at_approve"] != "confirmed", data["properties"]

    (repo / "pkg" / "c.py").write_text(textwrap.dedent(BUGGY))
    _commit(repo, "drop the lock")
    head_sha = _git(repo, "rev-parse", "HEAD")

    # a second store, approved at the reviewed head itself: `current`, and the property's inputs are the head's own,
    # so a review reuses the approval verdict instead of re-establishing it
    head_store = root / "golden-head.json"
    jit.review(str(repo), head_sha, "pkg", head_store, props, "accept",
               accept_decided_by={"action": "accept", "request_id": "fixture-head"})
    head_data = jit.approve(str(repo), head_sha, "pkg", head_store, props)
    assert head_data["ref"] == head_sha and head_data["properties"][0]["verdict_at_approve"] == "confirmed"

    # a second lineage: a commit that is not an ancestor of the reviewed head, so a store approved there is stale
    _git(repo, "checkout", "-q", "-b", "other", base_sha)
    (repo / "pkg" / "other.py").write_text("x = 1\n")
    _git(repo, "add", "-A")
    _commit(repo, "another lineage")
    other_sha = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-q", "-")

    return {"repo": repo, "base_sha": base_sha, "head_sha": head_sha, "other_sha": other_sha, "store": store,
            "head_store": head_store,
            "base": _extract(repo, base_sha, root / "base"), "head": _extract(repo, head_sha, root / "head")}


@pytest.fixture
def trees(bank, tmp_path) -> tuple[Path, Path]:
    """This test's own copies: the review writes state beside a tree, and one test's state is not another's."""
    base, head = tmp_path / "base", tmp_path / "head"
    shutil.copytree(bank["base"], base)
    shutil.copytree(bank["head"], head)
    return base, head


def _store(bank, tmp_path: Path, name: str = "store.json", drop: tuple[str, ...] = (), **changes) -> Path:
    """A copy of the approved store, with the named keys changed or dropped: each case is one state, nothing else."""
    data = json.loads(bank["store"].read_text())
    for k in drop:
        data.pop(k, None)
    data.update(changes)
    path = tmp_path / name
    path.write_text(json.dumps(data, indent=1))
    return path


def _review(bank, base: Path, head: Path, store: Path | None = None) -> dict:
    """The review of ``base`` -> ``head``, judged against ``store``, with the repository's history for ancestry."""
    return review(base, head, service="pkg", store=None if store is None else str(store),
                  git_root=bank["repo"], head_ref=bank["head_sha"])


# -- 1. a review claims the golden without one --------------------------------------------------

def test_no_claim_without_a_golden(bank, trees, tmp_path):
    """Absent, slices-only, unrelated and unverified all say ``claim: none``, and the report says why."""
    base, head = trees
    buggy = tmp_path / "buggy"
    shutil.copytree(head, buggy)

    absent = _review(bank, base, head)["golden"]
    slices_only = _review(bank, base, head, _store(bank, tmp_path, properties=[]))["golden"]
    unrelated = _review(bank, buggy, buggy,
                        _store(bank, tmp_path, "unrelated.json", ref=bank["other_sha"]))["golden"]
    unverified = _review(bank, base, head, _store(bank, tmp_path, "unverified.json", ref="HEAD"))["golden"]

    cases = [("absent", absent, golden_mod.ABSENT), ("slices-only", slices_only, golden_mod.NO_PROPERTY),
             ("unrelated", unrelated, "not an ancestor"), ("unverified", unverified, "ancestry unverified")]
    for label, block, sentence in cases:
        assert block["claim"] == "none", (label, block["claim"])
        assert block["can_refuse"] is False, label
        assert sentence in block["note"], (label, block["note"])
        rendered = "\n".join(golden_mod.render(block))
        assert "claim: none" in rendered and "no golden claim" in rendered, (label, rendered)
    # each state arrived at for its own reason, and only the states that carry a baseline can refuse
    assert absent["state"] == "absent" and absent["digest"] is None
    assert slices_only["state"] == "slices-only"
    assert unrelated["state"] == "unrelated" and unrelated["items"] == []
    assert unverified["state"] == "unverified"
    # `unverified` forces every finding to fyi: with the ancestry unknown, R1 cannot say this change did it
    assert unverified["items"] and all(i["tier"] == "fyi" for i in unverified["items"]), unverified["items"]


def test_unverified_store_withholds_the_claim_and_still_refuses_another_package(bank, trees, tmp_path):
    """R3 does not depend on ancestry: a store approved for another package is a category error either way."""
    base, head = trees
    store = _store(bank, tmp_path, "other-package.json", ref="HEAD", pkg="src/foo")
    (head / SPECS / "golden.json").write_text(json.dumps({"store": str(store), "pkg": "pkg"}))
    with pytest.raises(ReviewRefused) as exc:
        review(base, head, service="pkg", git_root=bank["repo"], head_ref=bank["head_sha"])
    text = str(exc.value)
    assert "src/foo" in text and "'pkg'" in text, text


# -- 2. a newly confirming property does not refuse ---------------------------------------------

def test_newly_confirming_property_refuses_the_review(bank, trees, tmp_path):
    """The claim held at approval and confirms a defect at head; the base tree is clean. R1 refuses."""
    base, head = trees
    with pytest.raises(ReviewRefused) as exc:
        _review(bank, base, head, _store(bank, tmp_path))
    text = str(exc.value)
    assert "no longer holds" in text, text
    assert CLAIM in text, text
    assert bank["base_sha"] in text, text
    assert "counterexample" in text and "Result:" in text, text       # the failing side's own evidence
    assert "not a filed finding" in text, text


# -- 3. a pre-existing break refuses a clean change ---------------------------------------------

def test_pre_existing_break_warns_only(bank, tmp_path):
    """Approved as holding, confirming at base *and* at head: not this change's break, so a warn."""
    buggy = tmp_path / "buggy"
    shutil.copytree(bank["head"], buggy)
    out = _review(bank, buggy, buggy, _store(bank, tmp_path))
    block = out["golden"]
    assert block["state"] == "behind" and block["behind"] == 1, block["note"]
    item = block["items"][0]
    assert item["kind"] == "property" and item["tier"] == "warn", item
    assert "confirms a defect at head and at base" in item["because"], item["because"]
    assert item["base_verdict"] == "confirmed" and item["verdict_at_head"] == "confirmed", item
    assert block["claim"] != "none" and block["can_refuse"] is True


# -- 4. a stale store refuses ------------------------------------------------------------------

def test_unrelated_store_withholds(bank, tmp_path):
    """A store approved on another lineage is withheld, not printed: every item would be noise."""
    buggy = tmp_path / "buggy"
    shutil.copytree(bank["head"], buggy)
    out = _review(bank, buggy, buggy, _store(bank, tmp_path, "unrelated.json", ref=bank["other_sha"]))
    block = out["golden"]
    assert block["state"] == "unrelated", block["note"]
    assert block["items"] == [], block["items"]
    assert "not an ancestor" in block["note"], block["note"]
    assert block["claim"] == "none" and block["can_refuse"] is False
    assert out["breaks"] == [] and out["restores"] == []      # the review of the change itself is unaffected


# -- 5. the review re-anchors the golden --------------------------------------------------------

def test_review_never_writes_the_store(bank, trees, tmp_path):
    """The store's bytes are the same before and after — including for the review that refuses."""
    base, head = trees
    buggy = tmp_path / "buggy"
    shutil.copytree(head, buggy)
    store = _store(bank, tmp_path)
    before = store.read_bytes()
    with pytest.raises(ReviewRefused):
        _review(bank, base, head, store)
    assert store.read_bytes() == before, "a refusing review wrote the store"
    out = _review(bank, buggy, buggy, store)
    assert store.read_bytes() == before, "a passing review wrote the store"
    # the claim names exactly the bytes it was made with
    assert out["golden"]["digest"] == hashlib.sha256(before).hexdigest()


# -- 6. an empty store reads as "no baseline" ----------------------------------------------------

def test_empty_store_refuses(bank, trees, tmp_path):
    """``{}`` approves nothing: proceeding would report a baseline that never existed."""
    base, head = trees
    empty = tmp_path / "empty.json"
    empty.write_text("{}")
    with pytest.raises(ReviewRefused) as exc:
        _review(bank, base, head, empty)
    assert "approves nothing" in str(exc.value), str(exc.value)
    # a path that is not a store file at all is the same state stated plainly
    with pytest.raises(ReviewRefused) as exc:
        _review(bank, base, head, tmp_path)
    assert "is a directory" in str(exc.value), str(exc.value)


# -- 7. another package's store is judged --------------------------------------------------------

def test_other_package_refuses(bank, trees, tmp_path):
    """A store approved for another package, registered here: R3, and both packages are named."""
    base, head = trees
    store = _store(bank, tmp_path, "other-package.json", pkg="src/foo")
    (head / SPECS / "golden.json").write_text(json.dumps({"store": str(store), "pkg": "pkg"}))
    with pytest.raises(ReviewRefused) as exc:
        review(base, head, service="pkg", git_root=bank["repo"], head_ref=bank["head_sha"])
    text = str(exc.value)
    assert "approved for package 'src/foo'" in text, text
    assert "registers its golden for 'pkg'" in text, text


# -- 8. a review without a store changes a verdict it made before this design ---------------------

def test_store_does_not_change_the_module_review(bank, trees, tmp_path):
    """The golden block is additive: every other verdict is the one the review made without a store."""
    base, head = trees
    store = _store(bank, tmp_path, "unverified.json", ref="HEAD")
    with_store = _review(bank, base, head, store)
    without = _review(bank, base, head)
    for key in ("modules", "implications", "breaks", "restores", "drift", "touched_proposals", "unmodelled",
                "stop_rule", "client_rechecks", "out_of_clone_clients"):
        assert with_store[key] == without[key], key
    assert with_store["golden"]["state"] == "unverified" and with_store["golden"]["items"]
    assert without["golden"]["state"] == "absent"


# -- a store approved at the reviewed head: `current`, and the approval verdict reused -------------

def test_current_store_reuses_the_approval_on_the_same_bytes(bank, trees):
    """The inputs are the head's own, so no check runs: the approval verdict stands, and the claim is the cfg's.

    Reuse is ``jit.property_inputs``' decision, taken over git blob ids computed in Python: the two plain trees
    here carry no ``.git``, and the ids still equal the ones approval took from the repository.
    """
    base, head = trees
    out = _review(bank, base, head, bank["head_store"])
    block = out["golden"]
    assert block["state"] == "current" and block["behind"] == 0, block["note"]
    assert block["claim"] != "none" and block["can_refuse"] is True
    assert block["properties_reused"] == 1 and block["properties_checked"] == 0, block
    item = block["items"][0]
    assert item["kind"] == "property" and item["tier"] == "fyi", item
    assert "unchanged since approval" in item["because"], item["because"]
    # a curated property is a spec:cfg pair, and its claim is the cfg's declared claims with TypeOK left out
    claims = jit.property_claims(head / SPECS / "Counter.tla", head / SPECS / "Counter.cfg")
    assert {c["name"]: c["claim"] for c in claims}["TypeOK"], claims
    assert jit.claim_at(head, "pkg", "Counter.tla", "Counter.cfg") == CLAIM


# -- 9. the review pays for the canonical derivation ---------------------------------------------

def test_review_runs_no_canonical_derivation(bank, trees, tmp_path, monkeypatch):
    """Slice presence is free and identity is one git fact: the review derives no canonical proposal form."""
    def boom(*a, **k):
        raise AssertionError("canonical_proposals ran on the review path")

    for mod in (canonical, jit, rank):
        monkeypatch.setattr(mod, "canonical_proposals", boom)
    base, head = trees
    out = _review(bank, base, head, _store(bank, tmp_path, properties=[]))
    assert out["golden"]["state"] == "slices-only", out["golden"]["note"]
    assert out["golden"]["items"]        # the slice comparison did happen, from the proposals the review already had


# -- 10. the report gate re-runs a review without its store --------------------------------------

def test_report_gate_passes_the_store(bank, trees, tmp_path):
    """The recorded review and the re-run judge with the same bytes, or they disagree about the golden items."""
    base, head = trees
    store = _store(bank, tmp_path, "unverified.json", ref="HEAD")
    recorded = _review(bank, base, head, store)
    assert recorded["golden"]["items"]
    report = report_template(recorded)
    for entry in report["golden"]:
        item = next(i for i in recorded["golden"]["items"] if i["id"] == entry["id"])
        entry["sentence"] = f"Golden: {item['because']}"
    checked = check_review_report(base, head, "pkg", report, store=str(store))
    assert checked["pass"] is True, checked["reasons"]
    # the control: the same report against a re-run that was given no store is a report about another review
    control = check_review_report(base, head, "pkg", report)
    assert control["pass"] is False
    assert any("the review does not list" in r for r in control["reasons"]), control["reasons"]


# -- 11. a refusal is filed as a finding --------------------------------------------------------

def test_refusal_is_not_a_finding(bank, trees, tmp_path):
    """A refusal is the review's verdict: nothing is appended to the finding contract's store."""
    def findings_state(root: Path) -> list:
        return sorted((p.relative_to(root).as_posix(), p.read_bytes() if p.is_file() else b"")
                      for p in root.rglob("*") if "findings" in p.name)

    base, head = trees
    before = (findings_state(base), findings_state(head))
    with pytest.raises(ReviewRefused):
        _review(bank, base, head, _store(bank, tmp_path))
    assert (findings_state(base), findings_state(head)) == before
    assert not (head / ".deixon" / "findings").exists() and not (head / ".deixon" / "findings.jsonl").exists()


# -- 12. a curated property whose file is gone, with ancestry established ---------------------------

def _gone(head: Path, name: str) -> Path:
    """A copy of ``head`` with the curated property's spec deleted: the state ``approve`` refuses to write."""
    copy = head.parent / name
    shutil.copytree(head, copy)
    (copy / SPECS / "Counter.tla").unlink()
    return copy


def test_gone_property_file_refuses_when_ancestry_is_known(bank, trees, tmp_path):
    """R2 where it can decide: the file is gone at head, the store logs no drop, and ancestry places the approval.

    Two stores, `behind` (approved at the base, one commit back) and `current` (approved at the reviewed head itself):
    ancestry is established in both, so "this change dropped it" is a question the review can answer, and it answers
    with a refusal rather than a line a reader can skip.
    """
    base, head = trees
    behind = _gone(head, "gone-behind")
    store = _store(bank, tmp_path, "behind.json")
    with pytest.raises(ReviewRefused) as exc:
        _review(bank, base, behind, store)
    text = str(exc.value)
    assert "is gone at head" in text and "logs no drop" in text, text
    assert "Counter.tla:Counter.cfg" in text, text
    assert bank["base_sha"] in text, text                  # the approval the missing file belonged to
    assert "not a filed finding" in text, text

    # the gate by its own name, so tests/test_rules.py's "every refusal has a negative test" covers `assess`
    with pytest.raises(ReviewRefused):
        golden_mod.assess(base, behind, str(store), source="argument",
                          git_root=bank["repo"], head_sha=bank["head_sha"])

    current = _gone(head, "gone-current")
    with pytest.raises(ReviewRefused) as exc:
        _review(bank, base, current, bank["head_store"])
    text = str(exc.value)
    assert "is gone at head" in text and bank["head_sha"] in text, text


# -- 13. the same gone file, with ancestry unverifiable -------------------------------------------

def test_gone_property_file_is_fyi_when_ancestry_is_unverified(bank, trees, tmp_path):
    """R2 withheld under ``unverified``: it asserts that *this change* dropped the file, and a store whose ref is not
    a sha cannot place the approval in this change — the head may simply be another tree.

    So the property is reported, at FYI, with the claim withheld and nothing refused. R3 is the refusal that survives
    here, because a package mismatch is decidable without ancestry (its own test above).
    """
    base, head = trees
    gone = _gone(head, "gone-unverified")
    out = _review(bank, base, gone, _store(bank, tmp_path, "unverified.json", ref="HEAD"))
    block = out["golden"]
    assert block["state"] == "unverified" and block["claim"] == "none", block["note"]
    assert block["can_refuse"] is False, block
    assert "ancestry unverified" in block["note"], block["note"]
    (item,) = [i for i in block["items"] if i["kind"] == "property"]
    assert item["tier"] == "fyi", item
    assert "is gone at head" in item["because"], item["because"]
    assert "Ancestry is unverified" in item["because"], item["because"]
    assert item["verdict_at_approve"] != "confirmed", item       # approved as holding: the same property as R1's


# -- where the store came from, in the section a person reads -----------------------------------

def test_the_rendered_report_names_where_the_store_came_from(bank, trees, tmp_path):
    """``source`` is a field *and* a sentence: an explicit ``store=`` says ``argument``, a pointer names the file.

    "An explicit argument overrides the pointer and says so" is only true of the report if the line the person reads
    carries it, and the two can differ while the review's other lines are identical.
    """
    base, head = trees
    store = _store(bank, tmp_path, properties=[])          # slices-only: the render path without a refusal
    block = _review(bank, base, head, store)["golden"]
    assert block["source"] == "argument"
    assert "from argument" in golden_mod.render(block)[0], golden_mod.render(block)[0]

    # the same review, with the store registered in the head tree instead of named by the caller
    (head / SPECS / "golden.json").write_text(json.dumps({"store": str(store), "pkg": "pkg"}))
    pointer_block = review(base, head, service="pkg", git_root=bank["repo"], head_ref=bank["head_sha"])["golden"]
    assert pointer_block["source"] == "pointer pkg/.deixon/golden.json", pointer_block["source"]
    line = golden_mod.render(pointer_block)[0]
    assert "from pointer pkg/.deixon/golden.json" in line, line


# -- a caller that judged no store says so, and no pointer is read -------------------------------

def test_no_store_is_a_request_of_its_own(bank, trees, tmp_path):
    """``NO_STORE`` suppresses the pointer lookup: a review told that no store was judged claims nothing.

    ``None`` means "resolve the pointer", so a caller that judged no store — the post-commit hook's review half, beside
    a guard half that found none — cannot say so with ``None``: the review would read the registered pointer and claim
    a baseline the guard never saw, and one report would carry two answers. The control is the same tree with no
    request at all, which does resolve the pointer.
    """
    base, head = trees
    store = _store(bank, tmp_path, properties=[])
    (head / SPECS / "golden.json").write_text(json.dumps({"store": str(store), "pkg": "pkg"}))
    # the control: left to resolve for itself, the review reads the pointer and reports its store
    assert golden_mod.resolve(head, None)[1] == "pointer pkg/.deixon/golden.json"
    assert _review(bank, base, head)["golden"]["state"] == "slices-only"
    block = review(base, head, service="pkg", store=golden_mod.NO_STORE,
                   git_root=bank["repo"], head_ref=bank["head_sha"])["golden"]
    assert block["state"] == "absent" and block["claim"] == "none" and block["digest"] is None, block
    assert block["source"] == golden_mod.NO_STORE_SOURCE, block["source"]
    assert block["note"] == golden_mod.NO_STORE_NOTE, block["note"]
    rendered = "\n".join(golden_mod.render(block))
    assert "no store was judged" in rendered and "no golden claim" in rendered, rendered
    assert "from pointer" not in rendered and str(store) not in rendered, rendered


# -- the executable break-verification list ------------------------------------------------------
#: The break-verification list: each row breaks one gate and names the test that must fail because of it.
#: (module path under ``deixon_engine``, the text to replace, its replacement, the test that must fail).
MUTATIONS = {
    "claim_set_without_a_golden": (
        "review/golden.py",
        '"claim": "none"',
        '"claim": "current"',
        "test_no_claim_without_a_golden"),
    "r1_dropped": (
        "review/golden.py",
        '            if bverdict != "confirmed":',
        "            if False:  # R1 dropped",
        "test_newly_confirming_property_refuses_the_review"),
    "pre_existing_becomes_a_refusal": (
        "review/golden.py",
        '            if bverdict != "confirmed":',
        "            if True:  # a pre-existing break counted as newly confirming",
        "test_pre_existing_break_warns_only"),
    "unrelated_not_withheld": (
        "review/golden.py",
        '    if state == "unrelated":',
        "    if False:  # a stale store's items printed instead of withheld",
        "test_unrelated_store_withholds"),
    "write_on_the_review_path": (
        "review/golden.py",
        "    data = load(path)                              # a store that approves nothing refuses here",
        '    data = load(path)                              # a store that approves nothing refuses here\n'
        "    Path(path).write_text(json.dumps(data))        # the review re-anchoring the golden",
        "test_review_never_writes_the_store"),
    "empty_store_check_dropped": (
        "review/golden.py",
        '    if not isinstance(data, dict) or not ({"slices", "properties"} & set(data)):',
        "    if not isinstance(data, dict):",
        "test_empty_store_refuses"),
    "r3_dropped": (
        "review/golden.py",
        '    if pkg is not None and data.get("pkg") is not None and str(data["pkg"]) != str(pkg):',
        "    if False:  # R3 dropped",
        "test_other_package_refuses"),
    "report_gate_drops_the_store": (
        "review/report.py",
        "    out = review(base_root, head_root, service=service, profile=profile, store=store)",
        "    out = review(base_root, head_root, service=service, profile=profile, store=None)",
        "test_report_gate_passes_the_store"),
    "gone_file_never_refuses": (
        "review/golden.py",
        '("fyi" if (unverified or dropped) else "blocking")',
        '"fyi"',
        "test_gone_property_file_refuses_when_ancestry_is_known"),
    "unverified_gone_file_refuses": (
        "review/golden.py",
        '("fyi" if (unverified or dropped) else "blocking")',
        '("fyi" if dropped else "blocking")',
        "test_gone_property_file_is_fyi_when_ancestry_is_unverified"),
    "render_drops_the_source": (
        "review/golden.py",
        '        head += f", from {block[\'source\']}"',
        '        head += ""  # the source is a field, not a sentence',
        "test_the_rendered_report_names_where_the_store_came_from"),
    "no_store_request_reads_the_pointer": (
        "review/golden.py",
        "    if store is not None and str(store) == NO_STORE:",
        "    if False:  # the no-store request falls through to the pointer",
        "test_no_store_is_a_request_of_its_own"),
}


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file(s), which are real patched copies."""
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert old in text, f"stale mutation anchor in {rel}: {old!r}"
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir()
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    """A whole engine under ``dest``, symlinked to the worktree's with only ``patches`` differing."""
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    """One test of ``path``, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=1800)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """Every row breaks its gate and fails its test; an unpatched copy passes the control."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest("test_unrelated_store_withholds", _mutant(tmp_path / "control", {}))
    assert control.returncode == 0, (f"the harness fails the control without any mutation: {_summary(control.stdout)}"
                                     f"\n{control.stdout[-3000:]}")
    assert survived == [], survived
