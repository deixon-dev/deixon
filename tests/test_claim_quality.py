"""The claim quality floor (F5): vague claims are refused, and quality trends are shown.

A checked property's English claim must clear the floor -- one plain sentence stating what
must hold, in the reader's terms: under four words, boilerplate ("works correctly"), or a
restatement of the formula is refused by ``module_check`` (CLAIM-VAGUE, beside the TAG-*
lints, with the Alloy parallel). A missing claim stays the claim gate's refusal
(``tests/test_claim_gate.py``), never this lint's. The review sheet pairs each claim
adjacently with its verdict and counterexample, and the first-look report records
per-spec indicators with a per-session trend line.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from deixon_engine.alloy.text import read_model
from deixon_engine.guard import jit
from deixon_engine.lints.alloy import lint_claims as alloy_lint_claims
from deixon_engine.lints.claim_quality import (
    MIN_CLAIM_WORDS,
    session_aggregate,
    spec_indicators,
    trend_inputs,
    trend_line,
    vague_reasons,
)
from deixon_engine.lints.tla import lint_claims as tla_lint_claims
from deixon_engine.mcp.server import build_server
from deixon_engine.skeleton.tla import ClaimRefused, require_claims
from deixon_engine.survey.policy import Policy
from deixon_engine.survey.report import first_look
from deixon_engine.tla.cfg import read_cfg
from deixon_engine.tla.text import read_module

FIX = Path(__file__).resolve().parent / "fixtures"
CONFAPP = FIX / "confirm" / "confapp"
needs_java = pytest.mark.skipif(shutil.which("java") is None, reason="TLC needs Java")


def _tla(claim: str, body: str = "x >= 0", name: str = "Counted"):
    comment = f"\\* {claim}\n" if claim else ""
    text = ("---- MODULE M ----\nEXTENDS Integers\nVARIABLES x\n"
            f"{comment}{name} == {body}\n====\n")
    return read_module(text), read_cfg(f"SPECIFICATION Spec\nINVARIANT {name}\n")


def _codes(findings):
    return [f.code for f in findings]


#: (claim, body, vague?) -- the lint corpus: boilerplate, restatement and short claims
#: are refused; reader's-terms claims pass; a missing claim reads clean (presence is the
#: claim gate's refusal, so the two never double-refuse).
CORPUS = [
    ("works correctly", "x >= 0", True),
    ("the counter works correctly", "counter = 2", True),
    ("val equals 2 when done", "done => val = 2", True),
    ("holds", "x >= 0", True),
    ("Every run counts every increment exactly once.", "x >= 0", False),
    ("No bump is lost: once both have run, the counter is 2.", "counter = 2", False),
    ("", "x >= 0", False),
]


@pytest.mark.parametrize("claim,body,vague", CORPUS)
def test_claim_corpus(claim, body, vague):
    mod, cfg = _tla(claim, body)
    found = tla_lint_claims(mod, cfg)
    assert ("CLAIM-VAGUE" in _codes(found)) == vague, (claim, found)


def test_the_length_floor_alone_refuses_a_short_observable_claim():
    # three words, an observable, no boilerplate, no overlap with the body: only the floor refuses
    claim = "counter never decreases"
    assert vague_reasons(claim, "x >= 0") == [f"only 3 words (fewer than {MIN_CLAIM_WORDS})"]
    mod, cfg = _tla(claim)
    [finding] = tla_lint_claims(mod, cfg)
    assert finding.code == "CLAIM-VAGUE" and "only 3 words" in finding.message, finding


def test_all_boilerplate_words_alone_refuse_a_claim_past_the_floor():
    # five words, every content word boilerplate, no boilerplate phrase, no overlap with the
    # body: only the all-boilerplate-words branch refuses
    claim = "fine, valid, okay and good"
    assert vague_reasons(claim, "x >= 0") == ["states no observable (boilerplate)"]
    mod, cfg = _tla(claim)
    [finding] = tla_lint_claims(mod, cfg)
    assert finding.code == "CLAIM-VAGUE" and "boilerplate" in finding.message, finding


def test_vague_finding_names_the_property_and_the_line():
    mod, cfg = _tla("works correctly")
    [finding] = tla_lint_claims(mod, cfg)
    assert finding.code == "CLAIM-VAGUE"
    assert "Counted" in finding.message and "boilerplate" in finding.message
    assert finding.where == "line 5"


def test_a_missing_claim_is_the_presence_gate_not_the_lint(tmp_path):
    mod = tmp_path / "M.tla"
    mod.write_text("---- MODULE M ----\nEXTENDS Integers\nVARIABLES x\nCounted == x >= 0\n====\n")
    cfg = tmp_path / "M.cfg"
    cfg.write_text("SPECIFICATION Spec\nINVARIANT Counted\n")
    with pytest.raises(ClaimRefused, match="Counted"):
        require_claims(mod, cfg)
    parsed, conf = read_module(mod.read_text()), read_cfg(cfg.read_text())
    assert tla_lint_claims(parsed, conf) == []


def test_module_check_refuses_a_boilerplate_claim_before_any_checker_runs(tmp_path):
    root = tmp_path / "confapp"
    shutil.copytree(CONFAPP, root)
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "claim tests run outside a run")
    d = root / "confapp" / ".deixon"
    vague = (d / "Counter.tla").read_text().replace(
        "\\* Catalogue: lost update. Once both threads finished, both increments are counted.\n",
        "\\* works correctly\n")
    (d / "Counter.tla").write_text(vague)
    fn = build_server(prerequisite_problems=[])._tool_manager._tools["module_check"].fn
    out = fn(root=str(root), bundle="confapp", module=str(d / "Counter.tla"), cfg=str(d / "Counter.cfg"))
    assert out["refused"] == "LintRejected", out
    assert "CLAIM-VAGUE" in out["reason"] and "NoLostUpdate" in out["reason"], out


def _alloy(claim: str):
    comment = f"-- {claim}\n" if claim else ""
    return read_model("module parcel\n"
                      "sig Box {}\n"
                      "sig Sent in Box {}\n"
                      f"{comment}assert PostedInOrder {{ all b: Box - Sent | no b }} \n"
                      "run Witness { some Sent } for 3\n"
                      "check PostedInOrder for 3\n")


def test_alloy_boilerplate_claim_is_vague_and_a_good_claim_passes():
    found = alloy_lint_claims(_alloy("works correctly"))
    assert _codes(found) == ["CLAIM-VAGUE"]
    assert "PostedInOrder" in found[0].message
    assert alloy_lint_claims(_alloy("Every posted parcel leaves the shelf in the order it arrived.")) == []
    assert alloy_lint_claims(_alloy("")) == []          # missing: the review's refusal, not the lint's


TALLY = """---- MODULE Tally ----
EXTENDS Integers
CONSTANT Max
VARIABLES n
Init == n = 0
Next == n' = (n + 1) % (Max + 1)
Spec == Init /\\ [][Next]_n
\\* Every tally run counts upward without skipping a beat.
CountedUp == n >= 0
\\* Tallies never dip below where they started out.
NeverDips == n >= 0
====
"""

TALLY_CFG = "SPECIFICATION Spec\nCONSTANT Max = 3\nINVARIANT CountedUp\nINVARIANT NeverDips\n"


def _git(repo: Path, *args):
    env = {"PATH": "/usr/bin:/bin", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", "-C", str(repo), *args], check=True,
                   capture_output=True, text=True, env=env)


@needs_java
def test_review_sheet_pairs_each_claim_adjacently_with_its_verdict(tmp_path):
    repo = tmp_path
    (repo / "pkg").mkdir()
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "t.py").write_text("def tally(n):\n    return n + 1\n")
    d = repo / "pkg" / ".deixon"
    d.mkdir()
    (d / "Tally.tla").write_text(TALLY)
    (d / "Tally.cfg").write_text(TALLY_CFG)
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qam", "tally")
    sheet, records = jit.review(str(repo), "HEAD", "pkg", repo / "golden.json",
                                [("Tally.tla", "Tally.cfg")])
    assert [c["name"] for c in records[0]["claims"]] == ["CountedUp", "NeverDips"]
    assert records[0]["verdict"] == "holds"
    lines = sheet.splitlines()
    head = next(i for i, ln in enumerate(lines) if ln.startswith("PROPERTY REVIEW Tally.tla"))
    body = lines[head + 1:]
    claims = [ln for ln in body if ln.startswith("  claim (")]
    assert len(claims) == 2, sheet
    assert "without skipping a beat" in claims[0] and "never dip below" in claims[1], sheet
    first = body.index(claims[0])
    assert body[first:first + 2] == claims, sheet                    # the claims sit together
    assert body[first + 2].startswith("  verdict now: holds"), sheet  # verdict adjacent below
    assert body[first + 3].startswith("  counterexample: none"), sheet


def _session(mean_words, mean_restatement, unrefuted, narrow_scope, known=2):
    return {"specs": 2, "claims": 4, "mean_words": mean_words,
            "mean_restatement": mean_restatement, "unrefuted": unrefuted,
            "unrefuted_known": known, "narrow_scope": narrow_scope}


def test_canned_declining_sessions_render_a_declining_line():
    sessions = [_session(9.2, 0.12, 0, 0),
                _session(6.0, 0.31, 1, 0),
                _session(4.1, 0.55, 3, 1)]
    assert trend_line(sessions) == ("claim quality over 3 sessions: words/claim 9.2 -> 4.1 down, "
                                    "restatement 0.12 -> 0.55 up, unrefuted 0 -> 3 up, "
                                    "narrow-scope 0 -> 1 up - declining")


def test_trend_line_golden_improving_steady_baseline_and_empty():
    assert trend_line([_session(4.1, 0.55, 3, 1), _session(9.2, 0.12, 0, 0)]).endswith("- improving")
    assert trend_line([_session(6.0, 0.3, 1, 0), _session(6.0, 0.3, 1, 0)]).endswith("- steady")
    assert trend_line([_session(9.2, 0.12, 0, 0)]) == ("claim quality (1 session): words/claim 9.2, "
                                                      "restatement 0.12, unrefuted 0, narrow-scope 0 - baseline")
    assert trend_line([]) == "claim quality: no sessions recorded"


def test_trend_line_marks_the_unmeasured_past_not_zero():
    old = _session(9.2, 0.12, 0, 0, known=0)     # a verdict older than falsification counts
    new = _session(9.2, 0.12, 0, 0)
    line = trend_line([old, new])
    assert "unrefuted n/a" in line and line.endswith("- steady"), line


def test_session_aggregate_combines_per_spec_pairs():
    pairs = [{"claims": [{"name": "A", "words": 8, "restatement": 0.1},
                         {"name": "B", "words": 6, "restatement": 0.3}],
              "narrow_scope": 1, "unrefuted": 2},
             {"claims": [{"name": "C", "words": 7, "restatement": 0.2}],
              "narrow_scope": 0, "unrefuted": None}]
    assert session_aggregate(pairs) == {"specs": 2, "claims": 3, "mean_words": 7.0,
                                        "mean_restatement": 0.2, "unrefuted": 2,
                                        "unrefuted_known": 1, "narrow_scope": 1}


def test_spec_indicators_read_claims_and_narrow_scope(tmp_path):
    spec = tmp_path / "M.tla"
    spec.write_text("---- MODULE M ----\n"
                    "\\* narrow-scope: the shelf model omits restocking, which never touches the till.\n"
                    "EXTENDS Integers\nVARIABLES x\n"
                    "\\* Every run counts every increment exactly once.\n"
                    "Counted == x >= 0\n====\n")
    cfg = tmp_path / "M.cfg"
    cfg.write_text("SPECIFICATION Spec\nINVARIANT Counted\n")
    assert spec_indicators(spec, cfg) == {"claims": [{"name": "Counted", "words": 7, "restatement": 0.0}],
                                          "narrow_scope": 1}
    assert spec_indicators(tmp_path / "Gone.tla", cfg) == {"claims": [], "narrow_scope": 0}


@pytest.fixture
def shop(tmp_path) -> Path:
    dest = tmp_path / "shop"
    shutil.copytree(FIX / "shop", dest)
    return dest


@needs_java
def test_first_look_records_indicators_and_a_trend_line(shop):
    first = first_look(shop, "shop", policy=Policy(depth_slices=1, checker_seconds=600))
    entries = [e for e in first["depth"]["checked"] if "claim_quality" in e]
    assert entries, first["depth"]
    for entry in entries:
        quality = entry["claim_quality"]
        assert set(quality) == {"claims", "narrow_scope", "unrefuted"}, entry
    trend = first["claim_quality_trend"]
    assert trend["sessions"] == 1 and trend["line"].endswith("- baseline"), trend
    assert trend["this_session"]["specs"] == len(entries), trend
    assert trend["rerun"] is False, trend
    # a rerun over unchanged inputs is not another session: it refreshes the one recorded
    again = first_look(shop, "shop", policy=Policy(depth_slices=1, checker_seconds=600))
    assert again["claim_quality_trend"]["sessions"] == 1, again["claim_quality_trend"]
    assert again["claim_quality_trend"]["rerun"] is True, again["claim_quality_trend"]
    assert again["claim_quality_trend"]["line"].endswith("- baseline"), again["claim_quality_trend"]
    # a changed input (a spec's text) is a new session
    spec = shop / "shop" / "inventory" / ".deixon" / "Inventory.tla"
    spec.write_text(spec.read_text() + "\n")
    second = first_look(shop, "shop", policy=Policy(depth_slices=1, checker_seconds=600))
    assert second["claim_quality_trend"]["sessions"] == 2, second["claim_quality_trend"]
    assert second["claim_quality_trend"]["rerun"] is False, second["claim_quality_trend"]
    assert "over 2 sessions" in second["claim_quality_trend"]["line"]


def test_trend_inputs_fingerprint_the_check_keys_and_never_match_an_unkeyed_run():
    assert trend_inputs(["k1", "k2"]) == trend_inputs(["k2", "k1"])     # order is not an input
    assert trend_inputs(["k1", "k2"]) != trend_inputs(["k1", "k3"])     # a changed key is
    assert trend_inputs(["k1", None]) is None                          # unreadable: never a rerun
    assert trend_inputs([]) is None
