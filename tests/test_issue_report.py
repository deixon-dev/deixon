"""Issue reporting: collect locally, redact, verify, approve, file — raw bytes never ship."""
import importlib
import importlib.util
import inspect
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from deixon_engine.diagnostics import IssueRefused, bundle as B, github as G, redact as R, verify as V
from deixon_engine.mcp.server import build_server

TLA = """---- MODULE AcmeCounter ----
EXTENDS Naturals, TLC
CONSTANTS Limit
VARIABLES AcmeCount
TypeOK == AcmeCount \\in 0..Limit
Init == AcmeCount = 0
Bump == /\\ AcmeCount < Limit
        /\\ AcmeCount' = AcmeCount + 1
Next == Bump
Spec == Init /\\ [][Next]_AcmeCount
====
"""
CFG = "INIT Init\nNEXT Next\nINVARIANT TypeOK\nCONSTANT Limit = 3\n"


def _tree(tmp_path, tla=TLA, cfg=CFG):
    proj = tmp_path / "acmeproj"
    (proj / "src").mkdir(parents=True)
    (proj / "src" / "AcmeCounter.tla").write_text(tla)
    (proj / "src" / "AcmeCounter.cfg").write_text(cfg)
    return proj


def _collect(tmp_path, **kw):
    proj = _tree(tmp_path)
    args = {"root": str(proj), "tool": "tla_check", "error": "boom",
            "spec_paths": [str(proj / "src" / "AcmeCounter.tla"),
                           str(proj / "src" / "AcmeCounter.cfg")]}
    args.update(kw)
    return Path(B.collect_bundle(**args)["bundle"]), proj


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


# ---------------------------------------------------------------- collect


def test_collect_lays_out_the_bundle_with_hashes_and_engine_identity(tmp_path):
    b, _ = _collect(tmp_path, args={"root": "/x", "token": "s3cr3t"})
    mf = json.loads((b / "manifest.json").read_text())
    assert mf["engine"]["version"] and mf["engine"]["digest"]
    assert mf["args"] == {"root": "/x", "token": "<redacted-secret>"}
    assert (b / "raw" / "error.txt").read_text() == "boom"
    assert len(mf["files"]) == 2 and all(len(f["sha256"]) == 64 for f in mf["files"])


def test_collect_refuses_a_missing_root_or_file(tmp_path):
    with pytest.raises(IssueRefused):
        B.collect_bundle(str(tmp_path / "nope"), "t", "e")
    with pytest.raises(IssueRefused):
        B.collect_bundle(str(tmp_path), "t", "e", spec_paths=[str(tmp_path / "nope.tla")])


def test_load_manifest_refuses_a_non_bundle(tmp_path):
    with pytest.raises(IssueRefused):
        B.load_manifest(tmp_path)


# ---------------------------------------------------------------- redact


def test_redact_maps_every_project_token_and_stays_clean(tmp_path):
    b, _ = _collect(tmp_path)
    rep = R.redact_bundle(b)
    assert rep["clean"] and rep["leaks"] == [] and rep["unknowns"] == []
    mapping = json.loads((b / "map.json").read_text())["map"]
    assert {"AcmeCounter", "AcmeCount", "Limit", "Bump"} <= set(mapping)
    files = [p for p in (b / "redacted").rglob("*") if p.is_file()]
    blob = "\n".join([p.read_text() for p in files] + [p.name for p in files])
    for k in mapping:
        assert k not in blob, k
    for k in ("AcmeCounter", "AcmeCount", "Limit", "Bump"):
        assert re.search(r"\b" + re.escape(mapping[k]) + r"\b", blob), k
    names = [p.name for p in files]
    assert not any("Acme" in n for n in names) and any(n.endswith(".tla") for n in names)
    R.redact_bundle(b)
    again = json.loads((b / "map.json").read_text())["map"]
    assert again == mapping


def test_redact_honours_pins_and_rejects_bad_ones(tmp_path):
    b, _ = _collect(tmp_path)
    R.redact_bundle(b, rename_map={"AcmeCount": "Counter"})
    blob = "\n".join(p.read_text() for p in (b / "redacted").rglob("*") if p.is_file())
    assert "Counter" in blob and "AcmeCount" not in blob
    with pytest.raises(IssueRefused):
        R.make_map(["AcmeCount"], set(), {"AcmeCount": "not an identifier"})
    with pytest.raises(IssueRefused):
        R.make_map(["AcmeCount"], set(), {"AcmeCount": "MODULE"})


def test_redact_refuses_reasonless_allowlists_and_flags_non_ascii(tmp_path):
    b, _ = _collect(tmp_path)
    with pytest.raises(IssueRefused):
        R.redact_bundle(b, allowlist={"Limit": ""})
    rep = R.redact_bundle(b, allowlist={"Limit": "generic English word"})
    blob = "\n".join(p.read_text() for p in (b / "redacted").rglob("*") if p.is_file())
    assert re.search(r"\bLimit\b", blob) and rep["allowlisted"] == ["Limit"]
    (b / "raw" / "note.txt").write_text("status \u03a9\u03a9 ok\n")
    rep = R.redact_bundle(b, allowlist={"Limit": "generic English word"})
    assert any(u.startswith("non-ascii:") for u in rep["unknowns"]) and not rep["clean"]


def test_read_text_refuses_binary_files(tmp_path):
    p = tmp_path / "b.bin"
    p.write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(IssueRefused):
        R._read_text(p)


def test_scan_catches_a_planted_leak_and_an_uncovered_file(tmp_path):
    b, _ = _collect(tmp_path)
    R.redact_bundle(b)
    red = next((b / "redacted").glob("*.tla"))
    red.write_text(red.read_text() + "\n\\* AcmeCount\n")
    rep = R.leak_scan(b)
    assert not rep["clean"] and rep["leaks"] and rep["leaks"][0]["token"] == "AcmeCount"
    (b / "raw" / "late.txt").write_text("hello\n")
    rep = R.leak_scan(b)
    assert rep["uncovered"] == ["late.txt"] and not rep["clean"]


def test_scan_without_a_map_is_refused(tmp_path):
    b, _ = _collect(tmp_path)
    with pytest.raises(IssueRefused):
        R.leak_scan(b)


# ---------------------------------------------------------------- verify


def test_verify_matches_identical_specs_and_mismatches_changed_ones(tmp_path):
    b, _ = _collect(tmp_path)
    R.redact_bundle(b)
    raw_spec = str(b / "raw" / "AcmeCounter.tla")
    red_spec = str(next((b / "redacted").glob("*.tla")))
    raw_cfg = str(b / "raw" / "AcmeCounter.cfg")
    red_cfg = str(next((b / "redacted").glob("*.cfg")))
    assert V.verify_repro(b, "lint_tla", raw_spec, red_spec, raw_cfg, red_cfg)["match"] is True
    Path(red_cfg).write_text("INIT Init\nNEXT Next\n")
    assert V.verify_repro(b, "lint_tla", raw_spec, red_spec, raw_cfg, red_cfg)["match"] is False


def test_verify_matches_through_a_real_tlc_run(tmp_path):
    b, _ = _collect(tmp_path)
    R.redact_bundle(b)
    out = V.verify_repro(b, "check_tla", str(b / "raw" / "AcmeCounter.tla"),
                         str(next((b / "redacted").glob("*.tla"))),
                         str(b / "raw" / "AcmeCounter.cfg"),
                         str(next((b / "redacted").glob("*.cfg"))), timeout=120)
    assert out["match"] is True and out["raw"]["outcome"] == out["redacted"]["outcome"]


def test_verify_validates_its_inputs(tmp_path):
    b, _ = _collect(tmp_path)
    with pytest.raises(IssueRefused):
        V.verify_repro(b, "bogus", "a", "b")
    with pytest.raises(IssueRefused):
        V.verify_repro(b, "lint_tla", "nope", "nope")
    with pytest.raises(IssueRefused):
        V.verify_repro(b, "none")
    assert V.verify_repro(b, "none", reason="crash in unrelated code")["entry"] == "none"
    with pytest.raises(IssueRefused):
        V._signature("bogus", "a", None, b, 1)


def test_verify_refuses_repro_files_outside_the_bundle(tmp_path):
    b, _ = _collect(tmp_path)
    R.redact_bundle(b)
    raw_spec = str(b / "raw" / "AcmeCounter.tla")
    red_spec = str(next((b / "redacted").glob("*.tla")))
    raw_cfg = str(b / "raw" / "AcmeCounter.cfg")
    red_cfg = str(next((b / "redacted").glob("*.cfg")))
    outside = tmp_path / "outside.tla"
    outside.write_text(Path(raw_spec).read_text())
    with pytest.raises(IssueRefused, match="outside the bundle"):
        V.verify_repro(b, "lint_tla", str(outside), red_spec, raw_cfg, red_cfg)
    with pytest.raises(IssueRefused, match="outside the bundle"):
        V.verify_repro(b, "lint_tla", raw_spec, red_spec, str(outside), red_cfg)
    with pytest.raises(IssueRefused, match="outside the bundle"):
        V._under(b, "raw_spec", str(outside))
    V._under(b, "raw_spec", raw_spec)              # inside: silent


def test_verify_refuses_repro_specs_pointing_at_the_tree(tmp_path):
    b, _ = _collect(tmp_path)
    R.redact_bundle(b)
    red_spec = str(next((b / "redacted").glob("*.tla")))
    raw_cfg = str(b / "raw" / "AcmeCounter.cfg")
    red_cfg = str(next((b / "redacted").glob("*.cfg")))
    tagged = b / "raw" / "Tagged.tla"
    tagged.write_text((b / "raw" / "AcmeCounter.tla").read_text()
                      + "\n\\* @code acmeproj.src.Counter.incr\n")
    with pytest.raises(IssueRefused, match="@code"):
        V.verify_repro(b, "lint_tla", str(tagged), red_spec, raw_cfg, red_cfg)
    tagged.write_text((b / "raw" / "AcmeCounter.tla").read_text()
                      + "\n\\* @at acmeproj/src/counter.py: v = self.val\n")
    with pytest.raises(IssueRefused, match="@at"):
        V.verify_repro(b, "lint_tla", str(tagged), red_spec, raw_cfg, red_cfg)
    red_tagged = next((b / "redacted").glob("*.tla"))
    red_tagged.write_text(red_tagged.read_text() + "\n\\* @code acmeproj.src.Counter.incr\n")
    with pytest.raises(IssueRefused, match="redacted_spec.*@code"):
        V.verify_repro(b, "lint_tla", str(b / "raw" / "AcmeCounter.tla"), str(red_tagged),
                       raw_cfg, red_cfg)
    with pytest.raises(IssueRefused, match="@code"):
        V._refuse_tree_tags("raw_spec", str(red_tagged))


# ---------------------------------------------------------------- review + zip


def test_review_records_approval_over_the_digest(tmp_path):
    b, _ = _collect(tmp_path)
    with pytest.raises(IssueRefused):
        B.record_review(b, "approve")
    with pytest.raises(IssueRefused):
        B.record_review(b, "maybe")
    R.redact_bundle(b)
    sheet = B.review_sheet(b)
    assert sheet["redacted_files"] and sheet["map"] is not None
    rec = B.record_review(b, "approve")
    assert rec["digest"] == B.bundle_digest(b)
    assert B.record_review(b, "reject")["decision"] == "reject"


def test_zip_holds_no_raw_bytes_or_paths(tmp_path):
    b, proj = _collect(tmp_path)
    (b / "raw" / "secret.txt").write_text("zzAcmeLeak/inner\n")
    R.redact_bundle(b, allowlist={})
    zf = G.build_zip(b)
    with zipfile.ZipFile(zf["zip"]) as z:
        names = z.namelist()
        assert not any(n.startswith("raw/") or n == "raw" for n in names)
        blob = "\n".join(names) + "\n" + "\n".join(
            z.read(n).decode("utf-8", errors="replace") for n in names)
    assert "zzAcmeLeak" not in blob and "acmeproj" not in blob and str(proj) not in blob
    assert len(zf["sha256"]) == 64


def test_build_zip_refuses_without_a_map_or_with_a_leak(tmp_path):
    b, _ = _collect(tmp_path)
    with pytest.raises(IssueRefused):
        G.build_zip(b)
    R.redact_bundle(b)
    red = next((b / "redacted").glob("*.tla"))
    red.write_text(red.read_text() + "\n\\* AcmeCount\n")
    with pytest.raises(IssueRefused):
        G.build_zip(b)


# ---------------------------------------------------------------- file gates


def _approved(tmp_path, monk=None):
    b, _ = _collect(tmp_path)
    R.redact_bundle(b)
    raw_spec = str(b / "raw" / "AcmeCounter.tla")
    red_spec = str(next((b / "redacted").glob("*.tla")))
    V.verify_repro(b, "lint_tla", raw_spec, red_spec, str(b / "raw" / "AcmeCounter.cfg"),
                   str(next((b / "redacted").glob("*.cfg"))))
    B.record_review(b, "approve")
    return b


def test_file_refuses_without_approval_clean_scan_and_match(tmp_path):
    b, _ = _collect(tmp_path)
    R.redact_bundle(b)
    with pytest.raises(IssueRefused):
        G.file_issue(b, "o/r", "t", decision="file")
    with pytest.raises(IssueRefused):
        G.file_issue(b, "o/r", "t", decision="maybe")
    B.record_review(b, "approve")
    red = next((b / "redacted").glob("*.tla"))
    red.write_text(red.read_text() + "x")
    with pytest.raises(IssueRefused):
        G.file_issue(b, "o/r", "t", decision="file")
    R.redact_bundle(b)
    (b / "redacted" / red.name).write_text((b / "redacted" / red.name).read_text() + "\n\\* AcmeCount\n")
    B.record_review(b, "approve")
    with pytest.raises(IssueRefused):
        G.file_issue(b, "o/r", "t", decision="file")


def test_file_refuses_a_bundle_that_was_never_verified(tmp_path):
    b, _ = _collect(tmp_path)
    R.redact_bundle(b)
    B.record_review(b, "approve")
    with pytest.raises(IssueRefused, match="nothing verified"):
        G.file_issue(b, "o/r", "t", decision="file")
    with pytest.raises(IssueRefused, match="nothing verified"):
        G.filing_gates(b, "o/r", "t")


def test_filing_gates_precheck_gates_and_upload_flag(tmp_path, monkeypatch):
    b, _ = _collect(tmp_path / "one")
    with pytest.raises(IssueRefused, match="not approved"):
        G.filing_gates(b, "o/r", "t")
    b = _approved(tmp_path / "two")
    monkeypatch.setattr(G, "gh_available", lambda: False)
    assert G.filing_gates(b, "o/r", "t") is False
    monkeypatch.setattr(G, "gh_available", lambda: True)
    monkeypatch.setattr(G, "gh_authed", lambda: True)
    assert G.filing_gates(b, "o/r", "t") is True


def test_file_preview_shows_what_would_ship(tmp_path):
    b = _approved(tmp_path)
    out = G.file_issue(b, "o/r", "TLA crash on X")
    assert out["title"] == "TLA crash on X" and out["zip"]["bytes"] > 0
    assert "gh_available" in out and "approvals" in out


def test_file_without_gh_returns_paste_ready_text(tmp_path, monkeypatch):
    b = _approved(tmp_path)
    monkeypatch.setattr(G, "gh_available", lambda: False)
    out = G.file_issue(b, "o/r", "TLA crash on X", decision="file")
    assert out["filed"] is False and "zip" in out["paste_ready"]
    assert "TLA crash on X" in out["paste_ready"]["title"]
    assert Path(out["paste_ready"]["zip"]).is_file()


def test_file_requires_the_persons_yes_before_uploading(tmp_path, monkeypatch):
    from types import SimpleNamespace
    b = _approved(tmp_path)
    monkeypatch.setattr(G, "gh_available", lambda: True)
    monkeypatch.setattr(G, "gh_authed", lambda: True)
    calls = []

    def _boom(argv, timeout):
        calls.append(argv)
        raise AssertionError("must not upload without proof")

    monkeypatch.setattr(G, "_run", _boom)
    with pytest.raises(IssueRefused, match="person's yes"):
        G.file_issue(b, "o/r", "t", decision="file")
    with pytest.raises(IssueRefused, match="person's yes"):
        G.file_issue(b, "o/r", "t", decision="file",
                     filed_decided_by={"action": "decline", "request_id": "r"})
    assert calls == []
    outs = [SimpleNamespace(returncode=0, stdout="https://gist/x\n", stderr=""),
            SimpleNamespace(returncode=0, stdout="https://github.com/o/r/issues/1\n", stderr="")]

    def _ok(argv, timeout):
        calls.append(argv)
        return outs[(len(calls) - 1) % len(outs)]

    monkeypatch.setattr(G, "_run", _ok)
    out = G.file_issue(b, "o/r", "t", decision="file",
                       filed_decided_by={"action": "accept", "request_id": "r1"})
    assert out["filed"] is True and len(calls) == 2
    out = G.file_issue(b, "o/r", "t", decision="file", filed_decided_by={"via": "driver"})
    assert out["filed"] is True


def test_file_refuses_project_tokens_in_title_body_and_blank_titles(tmp_path):
    b = _approved(tmp_path)
    with pytest.raises(IssueRefused):
        G.file_issue(b, "o/r", "AcmeCount crash", decision="file")
    with pytest.raises(IssueRefused):
        G.file_issue(b, "o/r", "crash", "see AcmeCount", decision="file")
    with pytest.raises(IssueRefused):
        G.file_issue(b, "o/r", "  ", decision="file")


def test_file_honours_the_latest_review_decision(tmp_path):
    b = _approved(tmp_path)
    B.record_review(b, "reject")
    with pytest.raises(IssueRefused):
        G.file_issue(b, "o/r", "crash", decision="file")


def test_paste_ready_body_carries_no_project_tokens(tmp_path, monkeypatch):
    proj = _tree(tmp_path)
    out = B.collect_bundle(str(proj), "tla_check", "boom in AcmeCount",
                           [str(proj / "src" / "AcmeCounter.tla")], note="AcmeCount breaks")
    b = Path(out["bundle"])
    R.redact_bundle(b)
    V.verify_repro(b, "none", reason="notes only")
    B.record_review(b, "approve")
    monkeypatch.setattr(G, "gh_available", lambda: False)
    body = G.file_issue(b, "o/r", "counter breaks", decision="file")["paste_ready"]["body"]
    assert "AcmeCount" not in body and "acmeproj" not in body


def test_file_with_gh_files_and_records_urls(tmp_path, monkeypatch):
    b = _approved(tmp_path)
    calls = []

    def fake_run(argv, timeout):
        calls.append(argv)
        class R:
            returncode = 0
            stdout = ("https://gist.github.com/u/abc\n" if "gist" in argv
                      else "https://github.com/o/r/issues/7\n")
            stderr = ""
        return R()
    monkeypatch.setattr(G, "_run", fake_run)
    monkeypatch.setattr(G, "gh_available", lambda: True)
    monkeypatch.setattr(G, "gh_authed", lambda: True)
    out = G.file_issue(b, "o/r", "TLA crash on X", decision="file",
                       filed_decided_by={"action": "accept", "request_id": "t"})
    assert out["filed"] is True and out["issue_url"].endswith("/issues/7")
    assert json.loads((b / "manifest.json").read_text())["filed"]["issue_url"] == out["issue_url"]
    assert any("gist" in a for a in calls) and any("issue" in a for a in calls)


def test_file_reports_gh_failures_explicitly(tmp_path, monkeypatch):
    b = _approved(tmp_path)

    def fake_run(argv, timeout):
        class R:
            returncode = 1
            stdout = ""
            stderr = "auth broken"
        return R()
    monkeypatch.setattr(G, "_run", fake_run)
    monkeypatch.setattr(G, "gh_available", lambda: True)
    monkeypatch.setattr(G, "gh_authed", lambda: True)
    out = G.file_issue(b, "o/r", "t", decision="file",
                       filed_decided_by={"action": "accept", "request_id": "t"})
    assert out["filed"] is False and "auth broken" in out["error"]


def _ctx(answer="yes", action="accept"):
    from types import SimpleNamespace as NS

    async def elicit(text, schema):
        _ctx.shown.append(text)
        return NS(action=action, data=NS(answer=answer))
    _ctx.shown = []
    return NS(session=NS(client_capabilities=NS(elicitation=object()), can_send_request=True,
                         client_params=NS(client_info=NS(name="scripted", version="0"))),
              request_id="scripted-1", elicit=elicit)


def _file(b, ctx):
    import asyncio
    return asyncio.run(_tool("file_issue")(str(b), "TLA crash on X", repo="o/r", decision="file",
                                           ctx=ctx))


def test_tool_asks_before_filing_and_files_on_yes(tmp_path, monkeypatch):
    from types import SimpleNamespace
    b = _approved(tmp_path)
    monkeypatch.setattr(G, "gh_available", lambda: True)
    monkeypatch.setattr(G, "gh_authed", lambda: True)
    outs = [SimpleNamespace(returncode=0, stdout="https://gist/x\n", stderr=""),
            SimpleNamespace(returncode=0, stdout="https://github.com/o/r/issues/1\n", stderr="")]
    monkeypatch.setattr(G, "_run", lambda *a, **k: outs.pop(0))
    out = _file(b, _ctx("yes"))
    assert out["filed"] is True and out["issue_url"].endswith("/issues/1")
    assert "TLA crash on X" in _ctx.shown[0] and "o/r" in _ctx.shown[0]


def test_tool_no_decline_or_no_client_files_nothing(tmp_path, monkeypatch):
    b = _approved(tmp_path)
    monkeypatch.setattr(G, "gh_available", lambda: True)
    monkeypatch.setattr(G, "gh_authed", lambda: True)
    monkeypatch.setattr(G, "_run", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("must not upload")))
    out = _file(b, _ctx("no"))
    assert out["status"] == "not-filed"
    assert json.loads((b / "manifest.json").read_text())["filed"] is None
    out = _file(b, _ctx("", "decline"))
    assert out["status"] == "not-filed"
    import asyncio
    out = asyncio.run(_tool("file_issue")(str(b), "TLA crash on X", repo="o/r", decision="file",
                                           ctx=None))
    assert out["refused"] == "FileNeedsThePerson" and out["recorded_as_open"] is True


def test_tool_paste_ready_asks_nothing(tmp_path, monkeypatch):
    b = _approved(tmp_path)
    monkeypatch.setattr(G, "gh_available", lambda: False)
    out = _file(b, None)
    assert out["filed"] is False and "paste_ready" in out


# ---------------------------------------------------------------- MCP surface + skill


def test_issue_tools_exist_with_the_documented_parameters():
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    for name in ("collect_issue_bundle", "redact_issue_bundle", "review_issue_bundle",
                 "verify_issue_repro", "file_issue"):
        assert name in tools, name
    assert "decision" in inspect.signature(tools["file_issue"].fn).parameters


def test_collect_tool_refuses_through_the_server_shape(tmp_path):
    out = _tool("collect_issue_bundle")(root=str(tmp_path / "nope"), tool="t", error="e")
    assert out["refused"] == "IssueRefused" and "not a directory" in out["reason"]


def test_report_issue_skill_names_only_tools_and_parameters_the_server_has():
    text = " ".join((Path(__file__).resolve().parent.parent / "src" / "deixon_engine"
                     / "skills" / "report-issue.md").read_text().split())
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    for name, args in re.findall(r"`((?:\w*_issue_\w+|file_issue))\(([^)]*)\)`", text):
        assert name in tools, name
        params = set(inspect.signature(tools[name].fn).parameters)
        assert {a.strip() for a in args.split(",") if a.strip()} <= params
    assert "You MUST NOT decide for them" in text

# ---------------------------------------------------------------- the replay rows

ROOT = Path(__file__).resolve().parents[1]


def _assert_file_refuses_unmapped_token(github_module, tmp_path):
    """A bundle carrying an identifier no rename map accounts for is refused at filing.

    The bundle is approved over the changed digest first, so the scan is the gate under test and not the
    approval digest; without the scan check the call gets as far as a zip preview or upload."""
    b = _approved(tmp_path)
    red = next((b / "redacted").glob("*.tla"))
    red.write_text(red.read_text() + "\n\\* ZzqxUnmappedMarker\n")
    B.record_review(b, "approve")
    try:
        out = github_module.file_issue(b, "o/r", "t", decision="file")
    except IssueRefused as exc:
        assert "not clean" in str(exc), f"refused for another reason: {exc}"
        return
    raise AssertionError(f"a bundle carrying an unmapped token was not refused at filing: {out}")


def test_file_refuses_a_bundle_carrying_an_unmapped_token(tmp_path):
    """A bundle carrying an identifier the map does not account for is refused at filing, not filed."""
    _assert_file_refuses_unmapped_token(G, tmp_path)


#: The independent surviving-token oracle: literals written here, not read from the redactor's map.
_SURVIVING_SCAN_TOKENS = ("AcmeCounter", "AcmeCount", "Limit", "Bump")


def _assert_no_test_listed_token_survives(redact_module, tmp_path):
    """The redacted tree carries none of the surviving-scan tokens written down in this file.

    The oracle is the literal tuple above, never the redactor's own map: a redactor allowlist widened to
    excuse every mined token keeps its own scan clean while those tokens survive verbatim."""
    b, _ = _collect(tmp_path)
    report = redact_module.redact_bundle(b)
    assert report["clean"], f"the redactor's own scan is not clean: {report}"
    red = b / "redacted"
    files = [p for p in red.rglob("*") if p.is_file()]
    blob = "\n".join([p.read_text() for p in files] + [p.name for p in files])
    survived = [tok for tok in _SURVIVING_SCAN_TOKENS if re.search(r"\b" + re.escape(tok) + r"\b", blob)]
    assert not survived, f"surviving-scan tokens remain in the redacted tree: {survived}"


def test_no_token_from_the_tests_surviving_scan_remains(tmp_path):
    """None of the test's own surviving-scan tokens remains in the redacted tree."""
    _assert_no_test_listed_token_survives(R, tmp_path)


_REDACT_IN_A_PROCESS = '''\
import json, sys
from pathlib import Path
from deixon_engine.diagnostics import redact

bundle = Path(sys.argv[1])
report = redact.redact_bundle(bundle)
red = bundle / "redacted"
files = {p.relative_to(red).as_posix(): p.read_text(encoding="utf-8")
         for p in sorted(red.rglob("*")) if p.is_file()}
saved = json.loads((bundle / "map.json").read_text(encoding="utf-8"))
print(json.dumps({"map": saved["map"], "files": files, "clean": report["clean"],
                  "module": redact.__file__}, sort_keys=True))
'''


def _redact_in_a_process(src_root: Path, bundle: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = os.pathsep.join([str(src_root), str(ROOT / "shims" / "python")])
    proc = subprocess.run([sys.executable, "-B", "-c", _REDACT_IN_A_PROCESS, str(bundle)],
                          capture_output=True, text=True, env=env, timeout=120)
    assert proc.returncode == 0, f"redaction failed ({proc.returncode}):\n{proc.stderr[-2000:]}"
    return json.loads(proc.stdout)


def _probe_redaction_across_interpreters(src_root: Path, tmp_path: Path):
    """The same bundle redacted in two fresh interpreters gives identical redacted bytes and ids."""
    b, _ = _collect(tmp_path / "collect")
    runs = []
    for i in (0, 1):
        copy = tmp_path / f"redact-{i}"
        shutil.copytree(b, copy)
        runs.append(_redact_in_a_process(src_root, copy))
    first, second = runs
    assert Path(first["module"]).resolve().parents[2] == src_root.resolve(), (
        f"the child imported {first['module']}, not the source under test {src_root}")
    assert first["clean"] and first["map"] and first["files"], (
        f"the redaction fixture is empty or not clean: {first}")
    assert (second["map"] == first["map"] and second["files"] == first["files"]), (
        "the same bundle redacted in two interpreters differs: "
        f"map {first['map']} vs {second['map']}")


def test_redaction_is_identical_in_two_interpreters(tmp_path):
    """One bundle redacted in two fresh interpreters keeps the same ids and redacted bytes."""
    _probe_redaction_across_interpreters(ROOT / "src", tmp_path)


#: Rule 12's replay: each row patches one anchor in a shipped module. ``evaluation-state-files`` disables the
#: scan gate in the filing path so a bundle whose scan is not clean gets as far as filing;
#: ``allowlist-widened-past-the-surviving-scan`` widens the redactor's allowlist to every mined token so the
#: tokens survive while the redactor's own scan stays clean; ``counter-read-into-the-rename-map`` adds a
#: process counter to the generated neutral name so two interpreters disagree. Every anchor must occur
#: exactly once in the shipped module.
MUTATIONS = {
    "evaluation-state-files": {
        "module": "deixon_engine.diagnostics.github",
        "old": '    if not scan["clean"]:\n',
        "new": '    if False:   # mutation: a bundle whose scan is not clean and carries a held-out token is filed\n',
        "test": "test_file_refuses_a_bundle_carrying_an_unmapped_token",
        "probe": _assert_file_refuses_unmapped_token,
    },
    "allowlist-widened-past-the-surviving-scan": {
        "module": "deixon_engine.diagnostics.redact",
        "old": '    mapping = make_map([t for t in mined if t not in allowlist], used, rename_map)\n',
        "new": ('    allowlist = dict(allowlist, **{t: "mutation" for t in mined})   '
                '# mutation: the allowlist is widened past the surviving scan\n'
                '    mapping = make_map([t for t in mined if t not in allowlist], used, rename_map)\n'),
        "test": "test_no_token_from_the_tests_surviving_scan_remains",
        "probe": _assert_no_test_listed_token_survives,
    },
    "counter-read-into-the-rename-map": {
        "file": "deixon_engine/diagnostics/redact.py",
        "old": '        n = counters.get(prefix, 0) + 1\n',
        "new": ('        n = counters.get(prefix, 0) + 1 + __import__("os").getpid()   '
                '# mutation: a process counter read into the rename map\n'),
        "test": "test_redaction_is_identical_in_two_interpreters",
        "probe": _probe_redaction_across_interpreters,
    },
}

_SERIAL = itertools.count()


def _mutant_module(qualname: str, needle: str, replacement: str, workspace: Path):
    """``qualname``'s module with one textual patch, loaded under a unique in-package name."""
    source = Path(importlib.import_module(qualname).__file__).read_text(encoding="utf-8")
    assert source.count(needle) == 1, f"the row patches {qualname} {source.count(needle)} times, not once"
    package, _, leaf = qualname.rpartition(".")
    unique = f"{package}._mutant_{leaf}_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source.replace(needle, replacement, 1), encoding="utf-8")
    spec = importlib.util.spec_from_file_location(unique, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[unique] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(unique, None)
        raise
    finally:
        path.unlink(missing_ok=True)
    return module


def _src_overlay(workspace: Path, row: dict) -> Path:
    """A copy of ``src`` of symlinks with the row's file rewritten: the real package, one patched module."""
    source = ROOT / "src"
    dst = workspace / "src"
    for path in sorted(source.rglob("*")):
        rel = path.relative_to(source)
        if "__pycache__" in rel.parts:
            continue
        target = dst / rel
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(path)
    path = dst / row["file"]
    text = (source / row["file"]).read_text(encoding="utf-8")
    assert text.count(row["old"]) == 1, f"the row patches {row['file']} {text.count(row['old'])} times, not once"
    path.unlink()
    path.write_text(text.replace(row["old"], row["new"], 1), encoding="utf-8")
    return dst


def test_every_mutation_row_bites(tmp_path):
    """Each row's probe passes on the shipped module and fails with AssertionError on the patched copy."""
    expected = {
        "evaluation-state-files",
        "allowlist-widened-past-the-surviving-scan",
        "counter-read-into-the-rename-map",
    }
    assert set(MUTATIONS) == expected
    assert len(MUTATIONS) == 3
    for name, row in sorted(MUTATIONS.items()):
        assert row["test"] in globals(), f"{name} names no test in this file: {row['test']}"
        if "file" in row:
            row["probe"](ROOT / "src", tmp_path / name / "healthy")
            overlay = _src_overlay(tmp_path / name / "mutant", row)
            with pytest.raises(AssertionError):
                row["probe"](overlay, tmp_path / name / "mutant-run")
            continue
        healthy = importlib.import_module(row["module"])
        row["probe"](healthy, tmp_path / name / "healthy")
        mutant = _mutant_module(row["module"], row["old"], row["new"], tmp_path / name)
        try:
            with pytest.raises(AssertionError):
                row["probe"](mutant, tmp_path / name / "mutant")
        finally:
            sys.modules.pop(mutant.__name__, None)
