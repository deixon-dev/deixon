"""Engine fixes in coverage, the census, condition waits and finding withdrawal.

Synthetic fixtures only; nothing analysed is imported or run.

    1    a file the index cannot parse is listed in the coverage map as "not indexed (unparsed)", with its parse
         error, and the first-look report's coverage and depth sections count the unparsed files and name those
         parsed only through the Python 2 rewrite
    2    the census denominator counts bundles, packages and files, not only modules; the risk ranking is also
         per file, so two files of one large package rank apart, each row keeping its module's score
    3    a step that writes a Condition's waiters matches the ``wait()`` call on the line the thread's next step
         is anchored at (it joins the waiters inside that call); without that match it was a mismatch
    4    (server) ``withdraw_finding`` and ``report_finding(supersedes=...)``
    docs ``@at``'s ``within`` and ``occurrence N``; where ``generate_skeleton`` writes; ``choose_slices``' skips
(Create-without-cleanup under a cleaning handler, is in tests/test_patterns.py with its fixtures.)
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from deixon_engine.index.concurrency import concurrency_facts  # noqa: E402
from deixon_engine.index.python import build_index  # noqa: E402
from deixon_engine.mcp.server import build_server  # noqa: E402
from deixon_engine.survey.census import census  # noqa: E402
from deixon_engine.survey.coverage import UNPARSED, coverage_map, parse_summary  # noqa: E402
from deixon_engine.survey.policy import Policy  # noqa: E402
from deixon_engine.survey.report import first_look  # noqa: E402


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


# ----------------------------------------------------------------------------- fixtures

TRANSPORT = '''import threading


class Transport(threading.Thread):
    def __init__(self):
        threading.Thread.__init__(self)
        self.lock = threading.Lock()
        self.active = True
        self.queue = []

    def run(self):
        with self.lock:
            self.active = False

    def send(self, m):
        with self.lock:
            self.queue.append(m)

    def close(self):
        with self.lock:
            self.active = False
            self.queue = []
'''

PACKET = '''class Packetizer:
    def __init__(self):
        self.n = 0

    def bump(self):
        self.n = self.n + 1
'''


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    """One package, ``wire``: two parsed files of different risk, one file nothing can parse, a one-file
    top-level script that does not parse, and a Python 2 file (``0L``) that only the index's rewrite reads."""
    root = tmp_path_factory.mktemp("paramiko_run4") / "lib"
    pkg = root / "wire"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "transport.py").write_text(TRANSPORT)
    (pkg / "packet.py").write_text(PACKET)
    (pkg / "broken.py").write_text("def f(:\n    return 1\n")
    (pkg / "old.py").write_text("LIMIT = 0L\n\n\ndef g():\n    return LIMIT\n")
    (root / "tool.py").write_text("def h(:\n    pass\n")
    return root


@pytest.fixture(scope="module")
def index(lib):
    return build_index(lib)


# ------------------------------------------------------------------------------ 1: unparsed files in coverage

def test_coverage_lists_each_unparsed_file_with_its_error(index):
    rows = coverage_map(index, census(index))
    unparsed = {r.file: r for r in rows if r.state == UNPARSED}
    assert set(unparsed) == {"wire/broken.py", "tool.py"}, [(r.bundle, r.state, r.file) for r in rows]
    assert unparsed["wire/broken.py"].parse_error.startswith("line 1: ")
    assert unparsed["wire/broken.py"].members == []            # the package's own row lists the module once
    # a one-file module that does not parse: its row is the file's
    assert unparsed["tool.py"].members == ["tool"] and unparsed["tool.py"].bundle == "tool"
    wire = next(r for r in rows if r.bundle == "wire" and r.file is None)
    assert wire.state == "examined" and wire.unparsed_files == ["wire/broken.py"]
    present = [m for r in rows if r.state != "not in this clone" for m in r.members]
    assert sorted(present) == sorted(index.modules) and len(present) == len(set(present))


def test_coverage_names_files_parsed_only_through_the_python_2_rewrite(index):
    p2 = sorted(getattr(index, "py2_files", None) or {})
    s = parse_summary(index)
    assert s["py2_rewritten_files"] == p2 and s["unparsed"] == 2 and s["files"] == 6
    wire = next(r for r in coverage_map(index) if r.bundle == "wire" and r.file is None)
    assert wire.py2_rewritten == [f for f in p2 if f.startswith("wire/")]
    if p2:                                                     # the index's Python 2 rewrite is present
        assert "wire/old.py" in p2 and "Python 2 rewrite" in s["note"]


def test_parse_summary_reads_the_rewrite_record_when_present(index, monkeypatch):
    monkeypatch.setattr(index, "py2_files", {"wire/old.py": {"rewrites": ["long-suffix"]}}, raising=False)
    s = parse_summary(index)
    assert s["py2_rewritten_files"] == ["wire/old.py"] and s["py2_rewritten"] == 1
    assert "1 file(s) were parsed only through the Python 2 rewrite" in s["note"]


def test_first_look_coverage_and_depth_count_unparsed_files(lib):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(lib), "defect tests run outside a run")
    r = first_look(lib, "lib", policy=Policy(depth_slices=1, checker_seconds=0))
    summary = r["sections"]["4_coverage_summary"]
    assert summary["unparsed"] == 2 and any(f.startswith("wire/broken.py:1 ") for f in summary["unparsed_files"])
    assert "2 of 6 file(s) could not be parsed" in summary["note"]
    assert r["depth"]["parse"]["unparsed"] == 2 and "outside every depth check" in r["depth"]["parse"]["depth_note"]
    assert any(row["state"] == UNPARSED for row in r["sections"]["4_coverage_map"])
    cov = _tool("coverage")(root=str(lib))
    assert cov["parse"]["unparsed"] == 2


# ------------------------------------------------------------------------------ 2: census granularity

def test_the_denominator_counts_bundles_packages_and_files(index):
    c = census(index)
    d = c.boundary.denominator
    assert d.startswith(f"this clone holds {len(index.modules)} modules (")
    assert f"{len(index.bundles)} bundles" in d and "1 package," in d and "6 files" in d and "2 of them unparsed" in d
    counts = c.counts()
    assert counts["modules"] == len(index.modules) and counts["files"] == 6 and counts["packages"] == 1
    assert counts["unparsed_files"] == 2 and counts["bundles"] == len(index.bundles)


def test_the_risk_ranking_separates_the_files_of_one_package(index):
    c = census(index)
    by_file = {r["file"]: r for r in c.risk_files}
    t, p = by_file["wire/transport.py"], by_file["wire/packet.py"]
    assert t["score"] > p["score"] and t["reasons"].get("lock")
    mod = next(r for r in c.risk if r["module"] == "wire")
    assert t["module_score"] == p["module_score"] == mod["score"]          # the module's score is kept
    assert [f["file"] for f in mod["files"]][0] == "wire/transport.py"
    assert by_file["wire/broken.py"].get("unparsed") is True
    assert {"module", "score", "structural_score", "changes", "reasons"} <= set(mod)   # existing fields kept


# ------------------------------------------------------------------------------ 3: a wait() at the step boundary

def test_a_condition_waiter_joined_in_the_wait_on_the_next_steps_line_matches(tmp_path, monkeypatch):
    import deixon_engine.confirm as confirm_mod
    from test_confirm_0e07 import CLIB, CORE, confirm, effects, scheduled
    root = tmp_path / "roundapp"
    (root / "roundapp" / ".deixon").mkdir(parents=True)
    (root / "roundapp" / "__init__.py").write_text("")
    (root / "roundapp" / "core.py").write_text(CORE)
    (root / "roundapp" / "clib.py").write_text(CLIB)
    index = build_index(root)
    facts = concurrency_facts(index)
    # Check finds no item and joins the waiters; the thread's next step is anchored at the wait() line, as the
    # deadlock rule anchors a blocked label
    text = scheduled("BoxJoin", [("waiters", "@code roundapp.core.Box._cond")], ["waiters = {}"],
                     [("Check", "if not self._items: within Box.take", "check",
                       "/\\ waiters' = waiters \\cup {t} /\\ pc' = [pc EXCEPT ![t] = \"wait\"]"),
                      ("Wait", "self._cond.wait() within Box.take", "wait",
                       "/\\ pc' = [pc EXCEPT ![t] = \"done\"] /\\ UNCHANGED waiters")],
                     ["a", "a"], {"a": "check"}, {"waiters": "SUBSET Threads"})
    c = confirm(root, index, facts, "BoxJoin", text)
    [eff] = effects(c, "waiters")
    assert eff.status == "pass", eff.reason
    assert eff.detail.get("boundary") and "self._cond.wait()" in eff.reason and "next location" in eff.reason
    assert any("step boundary" in a for a in c.assumptions)
    # control: without the boundary match the same spec is a mismatch, as before the fix
    monkeypatch.setattr(confirm_mod, "_boundary_sync_ops", lambda *a: [])
    c = confirm(root, index, facts, "BoxJoin", text)
    [eff] = effects(c, "waiters")
    assert eff.status == "mismatch" and "never acquires or releases" in eff.reason


# ----------------------------------------------------------------------------- server: withdraw and supersede

def test_withdraw_and_supersede_a_finding(tmp_path):
    import asyncio
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(tmp_path), "defect tests run outside a run")
    report, _withdraw = _tool("report_finding"), _tool("withdraw_finding")

    def withdraw(**kw):                                    # async: it may ask the person
        return asyncio.run(_withdraw(**kw))
    root = str(tmp_path)
    args = dict(root=root, status="model-level finding", subject="PacketOrder", property="Inv",
                catalogue="lost update")
    a = report(title="first", **args)
    assert a["index"] == 0
    b = report(title="second", supersedes="0", **args)
    assert "refused" not in b, b
    from deixon_engine.repro import FindingLog
    assert [f["title"] for f in FindingLog(root).findings()] == ["second"]
    w = withdraw(root=root, finding="second", reason="the spec was corrected")
    assert "refused" not in w and w["withdrawn"]["reason"] == "the spec was corrected"
    assert FindingLog(root).findings() == []
    again = withdraw(root=root, finding="1", reason="x")
    assert again["refused"] and "already withdrawn" in again["reason"]
    assert withdraw(root=root, finding="0", reason=" ")["refused"]


# ----------------------------------------------------------------------------- docs

def test_tool_docstrings_document_at_skeleton_paths_and_skips():
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    for name in ("module_check", "tla_check"):
        doc = tools[name].fn.__doc__
        assert "occurrence N" in doc and "within" in doc and "Transport.run" in doc, name
    sk = tools["generate_skeleton"].fn.__doc__
    assert "defaults to False" in sk and ".deixon/" in sk and "spec directory" in sk
    ch = tools["choose_slices"].fn.__doc__
    assert '{"id": <proposal id>, "reason": <non-empty text>}' in ch and "never a map" in ch
    assert "supersedes" in tools["report_finding"].fn.__doc__
