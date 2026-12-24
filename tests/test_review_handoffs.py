"""Handed-off interface re-checks: stale pins warn, open items queue, outcomes resolve.

A client pinning a superseded interface version gets a ``stale_pins`` WARN in the
review (never a refusal); every handed-off re-check is an open item in ``handoffs``,
queued in ``slices/handoffs.jsonl`` until the re-check outcome is carried back into
this tree. ``pending`` lists what is still open, in the shape F14's resume block takes.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from deixon_engine.compose.interfaces import bind_client, publish_interface
from deixon_engine.index.python import build_index
from deixon_engine.review.diff import review
from deixon_engine.review.handoffs import (
    collect,
    handoff_id,
    handoff_rows,
    is_stale,
    is_unpublished,
    pending,
    record,
    record_recheck,
    stale_lines,
)

FIX = Path(__file__).resolve().parent / "fixtures"
ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
IFACE = ".deixon/interfaces/shop.inventory/Inventory_Iface.tla"
INV = "shop/inventory/.deixon/Inventory.tla"

PROV = "shop.inventory"
CLIENT = "shop.reports"


def _row(provider=PROV, client=CLIENT, pin="v1", new="v2"):
    return {"id": handoff_id(provider, client, pin, new), "provider": provider,
            "client": client, "pin": pin, "new_version": new}


# ---------------------------------------------------------------- collect + record + pending


def test_collect_takes_handoff_rows_sorted():
    rows = [_row(client="shop.z"), _row(client="shop.a"), {"id": ""}, {"no": "id"}, "junk"]
    got = collect({"handoffs": rows})
    assert [d["id"] for d in got] == sorted(d["id"] for d in got)
    assert [d["client"] for d in got] == ["shop.a", "shop.z"]
    assert got[0]["new_version"] == "v2"


def test_collect_survives_a_missing_section():
    assert collect({}) == []
    assert collect({"handoffs": None}) == []


def test_record_then_pending_roundtrip(tmp_path):
    r = record(tmp_path, [_row(client="shop.z"), _row(client="shop.a")], ref="abc123")
    assert r["queued"] == [handoff_id(PROV, "shop.z", "v1", "v2"),
                           handoff_id(PROV, "shop.a", "v1", "v2")] and r["skipped"] == []
    assert Path(r["file"]).name == "handoffs.jsonl"
    p = pending(tmp_path)
    assert [d["client"] for d in p] == ["shop.a", "shop.z"]
    assert p[0]["ref"] == "abc123" and p[0]["time"]
    # the F14 contract: exactly these keys, so the resume block can rely on the shape
    assert [sorted(d) for d in p] == [["client", "id", "new_version", "pin", "provider",
                                       "ref", "time"]] * 2


def test_record_never_duplicates(tmp_path):
    record(tmp_path, [_row(client="shop.a")])
    r = record(tmp_path, [_row(client="shop.a"), _row(client="shop.b")])
    assert r["queued"] == [handoff_id(PROV, "shop.b", "v1", "v2")]
    assert r["skipped"] == [handoff_id(PROV, "shop.a", "v1", "v2")]
    assert len((tmp_path / ".deixon" / "slices" / "handoffs.jsonl").read_text().splitlines()) == 2


def test_malformed_lines_are_skipped(tmp_path):
    record(tmp_path, [_row(client="shop.a")])
    with (tmp_path / ".deixon" / "slices" / "handoffs.jsonl").open("a") as fh:
        fh.write("not json\n{}\n")
    assert [d["client"] for d in pending(tmp_path)] == ["shop.a"]


def test_a_carried_back_recheck_resolves_the_handoff(tmp_path):
    a, b = handoff_id(PROV, "shop.a", "v1", "v2"), handoff_id(PROV, "shop.b", "v1", "v2")
    record(tmp_path, [_row(client="shop.a"), _row(client="shop.b")])
    rec = record_recheck(tmp_path, a, {"outcome": "clean"},
                         client="shop.a", provider=PROV, version="v2")
    assert rec == {"file": str(tmp_path / ".deixon" / "slices" / "client_rechecks.jsonl"),
                   "handoff": a}
    assert [d["id"] for d in pending(tmp_path)] == [b]
    record_recheck(tmp_path, "someone|else|x|y", {"outcome": "clean"})  # unknown id: harmless
    assert [d["id"] for d in pending(tmp_path)] == [b]
    record_recheck(tmp_path, b, {"outcome": "violated", "violated": "SoldWithinStock"})
    assert pending(tmp_path) == []


def test_recheck_rows_survive_malformed_lines(tmp_path):
    record(tmp_path, [_row(client="shop.a")])
    d = tmp_path / ".deixon" / "slices"
    d.mkdir(parents=True, exist_ok=True)
    with (d / "client_rechecks.jsonl").open("a") as fh:
        fh.write("not json\n{}\n")
    assert [d["client"] for d in pending(tmp_path)] == ["shop.a"]


# ---------------------------------------------------------------- the stale definition


def test_superseded_means_anything_but_the_current_version():
    assert is_stale("v1", "v2") is True       # a lagging digest
    assert is_stale("v2", "v2") is False      # the current digest
    assert is_stale("v9", "v2") is True       # unknown digests stale too: no ordering exists
    assert is_stale("v2", None) is True       # a deleted interface stales every pin


def test_handoff_rows_carry_the_join_fields():
    [row] = handoff_rows(PROV, "v2", {CLIENT: "v1"})
    assert row == {"id": f"{PROV}|{CLIENT}|v1|v2", "provider": PROV, "client": CLIENT,
                   "pin": "v1", "new_version": "v2"}
    [deleted] = handoff_rows(PROV, None, {CLIENT: "v1"})
    assert deleted["new_version"] is None and deleted["id"].endswith("|deleted")


def test_stale_lines_name_the_lag_and_keep_the_pins_infix():
    [line] = stale_lines(PROV, "v2", {CLIENT: "v1"})
    assert line == (f"{CLIENT} (pins v1) pins a superseded {PROV} interface "
                    f"(now v2); re-check against the new interface")
    assert stale_lines(PROV, "v2", {CLIENT: "v2"}) == []
    [gone] = stale_lines(PROV, None, {CLIENT: "v1"})
    assert gone == f"{CLIENT} (pins v1) pins {PROV}'s deleted interface; re-check what replaces it"


# ---------------------------------------------------------------- the review carries the WARN


@pytest.fixture
def trees(tmp_path):
    base = tmp_path / "base"
    shutil.copytree(FIX / "shop", base)
    publish_interface(build_index(base), ("shop.inventory",), base / IFACE,
                      module_spec=base / INV)
    bind_client(base, "shop.inventory", "shop.notify+shop.orders")
    bind_client(base, "shop.inventory", "shop.reports")            # a client outside this clone
    head = tmp_path / "head"
    shutil.copytree(base, head)
    return base, head


def _version(root: Path) -> str:
    return json.loads((root / ".deixon/interfaces/shop.inventory/interface.json").read_text())["version"]


def _republish(head: Path) -> None:
    p = head / IFACE
    p.write_text(p.read_text().replace("/\\ sold \\in 0..InitialStock", "/\\ sold \\in Nat"))
    publish_interface(build_index(head), ("shop.inventory",), p, module_spec=head / INV)


def test_a_lagging_pin_warns_and_hands_off(trees):
    base, head = trees
    v1 = _version(base)
    _republish(head)
    v2 = _version(head)
    assert v1 != v2
    r = review(base, head, service="shop", profile="dev")
    assert r["out_of_clone_clients"] == [
        f"{CLIENT} (pins {v1}) is not in this clone and needs re-checking "
        f"against {PROV}'s new interface"]
    assert r["stale_pins"] == [
        f"{CLIENT} (pins {v1}) pins a superseded {PROV} interface (now {v2}); "
        f"re-check against the new interface"]
    assert r["handoffs"] == [{"id": f"{PROV}|{CLIENT}|{v1}|{v2}", "provider": PROV,
                              "client": CLIENT, "pin": v1, "new_version": v2}]
    # the in-clone client pins v1 too, but its re-check ran for real: no WARN for it
    assert all("shop.notify+shop.orders" not in line for line in r["stale_pins"])
    assert r["client_rechecks"] != []


def test_a_current_pin_hands_off_without_warning(trees):
    base, head = trees
    _republish(head)
    v2 = _version(head)
    bind_client(head, "shop.inventory", CLIENT)                    # re-binds to the new version
    r = review(base, head, service="shop", profile="dev")
    assert len(r["out_of_clone_clients"]) == 1 and r["stale_pins"] == []
    assert r["handoffs"] == [{"id": f"{PROV}|{CLIENT}|{v2}|{v2}", "provider": PROV,
                              "client": CLIENT, "pin": v2, "new_version": v2}]


def test_a_deleted_interface_stales_every_pin(trees):
    base, head = trees
    v1 = _version(base)
    (head / IFACE).unlink()
    (head / ".deixon/interfaces/shop.inventory/interface.json").unlink()
    r = review(base, head, service="shop", profile="dev")
    assert r["stale_pins"] == [
        f"{CLIENT} (pins {v1}) pins {PROV}'s deleted interface; re-check what replaces it"]
    assert r["handoffs"] == [{"id": f"{PROV}|{CLIENT}|{v1}|deleted", "provider": PROV,
                              "client": CLIENT, "pin": v1, "new_version": None}]


def test_a_version_less_unknown_flag_hands_off_nothing(trees):
    base, head = trees
    (base / ".deixon/interfaces/shop.inventory/interface.json").unlink()
    (head / IFACE).unlink()
    (head / ".deixon/interfaces/shop.inventory/interface.json").unlink()
    r = review(base, head, service="shop", profile="dev")
    assert r["out_of_clone_clients"] == ["shop.inventory: base pin registry unavailable; out-of-clone "
                                         "clients unknown"]
    assert r["stale_pins"] == [] and r["handoffs"] == []


def test_pending_handoffs_surface_in_the_review(trees):
    base, head = trees
    hid = handoff_id(PROV, CLIENT, "v1", "v2")
    record(head, [{"id": hid, "provider": PROV, "client": CLIENT, "pin": "v1",
                   "new_version": "v2"}])
    r = review(base, head, service="shop", profile="dev")
    assert [d["id"] for d in r["pending_handoffs"]] == [hid]
    assert r["stale_pins"] == [] and r["handoffs"] == []          # nothing handed off here
    record_recheck(head, hid, {"outcome": "clean"})
    assert pending(head) == []


# ---------------------------------------------------------------- an unpublished interface edit


def _edit(head: Path, old: str, new: str) -> str:
    """Edit the head interface text without republishing; returns the text's digest."""
    from deixon_engine.compose.interfaces import _digest
    p = head / IFACE
    text = p.read_text()
    assert text.count(old) == 1
    p.write_text(text.replace(old, new))
    return _digest(p.read_text())


def test_unpublished_means_head_text_differs_from_the_record():
    assert is_unpublished("d2", "v1") is True
    assert is_unpublished("v1", "v1") is False
    assert is_unpublished(None, "v1") is False    # deleted: not an edit
    assert is_unpublished("d2", None) is False    # no record to differ from


def test_unpublished_rows_and_lines_follow_the_head_text():
    [row] = handoff_rows(PROV, "d2", {CLIENT: "v1"}, "v1")
    assert row == {"id": f"{PROV}|{CLIENT}|v1|d2", "provider": PROV, "client": CLIENT,
                   "pin": "v1", "new_version": "d2", "unpublished": True, "published_version": "v1"}
    [line] = stale_lines(PROV, "d2", {CLIENT: "v1"}, "v1")
    assert line == (f"{CLIENT} (pins v1) pins a {PROV} interface with an unpublished interface "
                    f"edit (head text d2, published v1); re-check against the head interface")
    # published and current agree: no mark, the plain wording
    [row] = handoff_rows(PROV, "v2", {CLIENT: "v1"}, "v2")
    assert "unpublished" not in row and "published_version" not in row


def test_an_unpublished_edit_warns_and_a_second_edit_reopens(trees):
    base, head = trees
    v1 = _version(base)
    d1 = _edit(head, "/\\ sold \\in 0..InitialStock", "/\\ sold \\in Nat")
    assert _version(head) == v1 and d1 != v1           # the record did not move
    r = review(base, head, service="shop", profile="dev")
    assert r["stale_pins"] == [
        f"{CLIENT} (pins {v1}) pins a {PROV} interface with an unpublished interface edit "
        f"(head text {d1}, published {v1}); re-check against the head interface"]
    first = f"{PROV}|{CLIENT}|{v1}|{d1}"
    assert r["handoffs"] == [{"id": first, "provider": PROV, "client": CLIENT, "pin": v1,
                              "new_version": d1, "unpublished": True, "published_version": v1}]
    record(head, r["handoffs"], ref="c1")
    record_recheck(head, first, {"outcome": "clean"}, client=CLIENT, provider=PROV, version=d1)
    assert pending(head) == []
    # a second unpublished edit after the resolution is a new item, not the resolved one
    d2 = _edit(head, "\\* @code InventoryService.reserve\n",
               "\\* @code InventoryService.reserve\n\\* one unit per reservation\n")
    assert d2 not in (v1, d1) and _version(head) == v1
    r2 = review(base, head, service="shop", profile="dev")
    second = f"{PROV}|{CLIENT}|{v1}|{d2}"
    assert [h["id"] for h in r2["handoffs"]] == [second]
    assert r2["stale_pins"] == [
        f"{CLIENT} (pins {v1}) pins a {PROV} interface with an unpublished interface edit "
        f"(head text {d2}, published {v1}); re-check against the head interface"]
    q = record(head, r2["handoffs"], ref="c2")
    assert q["queued"] == [second] and q["skipped"] == []
    assert [d["id"] for d in pending(head)] == [second]


# ---------------------------------------------------------------- the carry-back has no entry point yet


def test_the_text_says_no_agent_can_file_the_outcome_while_nothing_calls_it():
    """The skill and module say an agent cannot yet file a re-check outcome; that stays
    true only while no engine module calls ``record_recheck``. A new entry point reddens
    this test, so the sentence is rewritten with it."""
    import re
    callers = sorted(str(p.relative_to(SRC)) for p in SRC.rglob("*.py")
                     if p.name != "handoffs.py" and re.search(r"\brecord_recheck\s*\(|import[^\n]*\brecord_recheck\b(?!_)",
                                                              p.read_text(encoding="utf-8")))
    assert callers == [], f"record_recheck has an entry point now: {callers}; update the text"
    skill = (SRC / "deixon_engine/skills/review-diff.md").read_text(encoding="utf-8")
    assert "No agent can file that outcome yet" in skill
    module = (SRC / "deixon_engine/review/handoffs.py").read_text(encoding="utf-8")
    assert "The outcome cannot yet be filed by an agent" in module
    assert "No entry point calls this yet" in module


# ---------------------------------------------------------------- the hook queues the handoff


def test_hook_line_queues_and_reports(tmp_path):
    from deixon_engine.guard.hook import handoffs_line
    res = {"handoffs": [_row(client="shop.b"), _row(client="shop.a")]}
    line = handoffs_line(str(tmp_path), res, "abc123")
    assert line == "  handoffs: 2 flagged (2 queued, 0 already queued)"
    assert [d["client"] for d in pending(tmp_path)] == ["shop.a", "shop.b"]
    line = handoffs_line(str(tmp_path), res, "def456")
    assert line == "  handoffs: 2 flagged (0 queued, 2 already queued)"


def test_hook_line_is_silent_without_handoffs(tmp_path):
    from deixon_engine.guard.hook import handoffs_line
    assert handoffs_line(str(tmp_path), {"handoffs": []}) is None
    assert handoffs_line(str(tmp_path), {}) is None
    assert not (tmp_path / ".deixon").exists()


def _review_section(tmp_path, monkeypatch, handoffs):
    """The hook's change-review section over a canned review result (no subprocess)."""
    from deixon_engine.guard import hook
    from deixon_engine.mcp import headless
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    canned = {"implications": [], "breaks": [], "restores": [], "out_of_clone_clients": [],
              "modules": [], "touched_proposals": {"proposals": []}, "handoffs": handoffs}
    monkeypatch.setattr(headless, "call_tool", lambda *a, **k: dict(canned))
    out = tmp_path / "out"
    out.mkdir()
    return repo, hook.review_section(str(repo), "p" * 40, "c" * 40, out)


def test_the_report_section_carries_the_handoffs_line(tmp_path, monkeypatch):
    """Pins the wiring in ``review_section``: dropping the ``handoffs:`` line reddens this."""
    repo, section = _review_section(tmp_path, monkeypatch, [_row(client="shop.a")])
    assert "  handoffs: 1 flagged (1 queued, 0 already queued)" in section.splitlines()
    assert [d["client"] for d in pending(repo)] == ["shop.a"]


def test_the_report_section_is_silent_without_handoffs(tmp_path, monkeypatch):
    repo, section = _review_section(tmp_path, monkeypatch, [])
    assert "handoff" not in section and pending(repo) == []


# ---------------------------------------------------------------- Rule 12's replay: the stale comparison bites


#: Each row patches one anchor (exactly once in the shipped module) and names the probe
#: that fails on the patched overlay. ``stale-comparison-inverted`` turns ``!=`` into
#: ``==``: the lagging pin reads current. ``head-digest-dropped`` puts the tree record's
#: version back as the current one: an unpublished interface edit then warns nothing.
MUTATIONS = {
    "stale-comparison-inverted": {
        "file": "deixon_engine/review/handoffs.py",
        "old": "    return current_version is None or pin != current_version\n",
        "new": ("    return current_version is None or pin == current_version   "
                "# mutation: the stale comparison is inverted\n"),
        "test": "test_superseded_means_anything_but_the_current_version",
        "probe": "stale",
    },
    "report-handoffs-line-dropped": {
        "file": "deixon_engine/guard/hook.py",
        "old": "        hl = handoffs_line(root, res, commit)\n",
        "new": "        hl = None   # mutation: the report drops the handoffs line\n",
        "test": "test_the_report_section_carries_the_handoffs_line",
        "probe": "report",
    },
    "head-digest-dropped": {
        "file": "deixon_engine/review/diff.py",
        "old": '                current = _iface_digest(hi.read_text(errors="replace"))\n',
        "new": "                current = published   # mutation: the record, not the head text\n",
        "test": "test_an_unpublished_edit_warns_and_a_second_edit_reopens",
        "probe": "unpublished",
    },
}

_PROBES = {
    "stale": ("from deixon_engine.review.handoffs import is_stale; "
              "assert is_stale('v1', 'v2') is True and is_stale('v2', 'v2') is False"),
    # the hook's report section over a canned review: the handoffs line must be there
    "report": "\n".join([
        "import subprocess, tempfile",
        "from pathlib import Path",
        "from deixon_engine.guard import hook",
        "from deixon_engine.mcp import headless",
        "t = Path(tempfile.mkdtemp())",
        "repo, out = t / 'repo', t / 'out'",
        "repo.mkdir(); out.mkdir()",
        "subprocess.run(['git', 'init', '-q', str(repo)], check=True)",
        "row = {'id': 'p|c|v1|v2', 'provider': 'p', 'client': 'c', 'pin': 'v1', 'new_version': 'v2'}",
        "canned = {'implications': [], 'breaks': [], 'restores': [], 'out_of_clone_clients': [],",
        "          'modules': [], 'touched_proposals': {'proposals': []}, 'handoffs': [row]}",
        "headless.call_tool = lambda *a, **k: dict(canned)",
        "s = hook.review_section(str(repo), 'p' * 40, 'c' * 40, out)",
        "assert '  handoffs: 1 flagged (1 queued, 0 already queued)' in s.splitlines(), s",
    ]),
    # an edit without a republish: the review's handoff must follow the head text
    "unpublished": "\n".join([
        "import json, shutil, sys, tempfile",
        "from pathlib import Path",
        "from deixon_engine.compose.interfaces import bind_client, publish_interface",
        "from deixon_engine.index.python import build_index",
        "from deixon_engine.review.diff import review",
        "fix, iface, inv = Path(sys.argv[1]), sys.argv[2], sys.argv[3]",
        "t = Path(tempfile.mkdtemp())",
        "base = t / 'base'",
        "shutil.copytree(fix / 'shop', base)",
        "publish_interface(build_index(base), ('shop.inventory',), base / iface, module_spec=base / inv)",
        "bind_client(base, 'shop.inventory', 'shop.reports')",
        "head = t / 'head'",
        "shutil.copytree(base, head)",
        "p = head / iface",
        "p.write_text(p.read_text().replace('/\\\\ sold \\\\in 0..InitialStock', '/\\\\ sold \\\\in Nat'))",
        "r = review(base, head, service='shop', profile='dev')",
        "assert [h.get('unpublished') for h in r['handoffs']] == [True], r['handoffs']",
        "assert len(r['stale_pins']) == 1, r['stale_pins']",
    ]),
}


def _overlay(tmp_path: Path, row: dict) -> Path:
    """A copy of ``src`` of symlinks with the row's file rewritten: the real package, one patched module."""
    source = ROOT / "src"
    dst = tmp_path / "src"
    for path in sorted(source.rglob("*")):
        rel = path.relative_to(source)
        target = dst / rel
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(path)
    path = dst / row["file"]
    text = (source / row["file"]).read_text(encoding="utf-8")
    assert text.count(row["old"]) == 1, f"{row['test']}: the row patches text that is not there exactly once"
    path.unlink()
    path.write_text(text.replace(row["old"], row["new"]), encoding="utf-8")
    return dst


def _probe(src_root: Path, probe: str) -> None:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONHASHSEED", "PYTHONPATH")}
    env["PYTHONPATH"] = str(src_root)
    proc = subprocess.run([sys.executable, "-c", _PROBES[probe], str(FIX), IFACE, INV],
                          capture_output=True, text=True, env=env, timeout=600, cwd=ROOT)
    assert proc.returncode == 0, f"the {probe} probe failed: {proc.stderr[-2000:]}"


def test_every_mutation_row_bites(tmp_path):
    """The probe passes on the shipped src and fails on the patched overlay."""
    assert set(MUTATIONS) == {"stale-comparison-inverted", "head-digest-dropped",
                              "report-handoffs-line-dropped"}
    for name, row in sorted(MUTATIONS.items()):
        assert row["test"] in globals(), f"{name} names no test in this file: {row['test']}"
        _probe(SRC, row["probe"])
        overlay = _overlay(tmp_path / name, row)
        with pytest.raises(AssertionError):
            _probe(overlay, row["probe"])
