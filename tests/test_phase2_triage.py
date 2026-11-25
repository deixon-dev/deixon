"""Phase 2 triage (survey/bundles.py, survey/intent.py, catalogue/bundles.yaml): bundle
validation against the catalogue, diff matching with file/line evidence, the
async-ordering condition, and intent validation + grounding + per-item acceptance."""

import textwrap
from pathlib import Path

import pytest

from deixon_engine.index.python import build_index
from deixon_engine.survey.bundles import BundleError, _bundles_from_data, _site_vocabulary, load_bundles, match_bundles
from deixon_engine.survey.intent import ground_items, status_error, validate_intent

T_PY = """import asyncio
import threading

bus = None

def sync_handler(event):
    print(event)

async def async_handler(event):
    await asyncio.sleep(0)
    print(event)

def setup():
    bus.connect(sync_handler)
    t = threading.Thread(target=sync_handler)
    t.start()
    lock = threading.Lock()
    with lock:
        print("held")
    asyncio.create_task(async_handler(None))
"""

D_PY = """from django.dispatch import receiver

@receiver("tick")
def on_tick(event):
    print(event)

@receiver("tock")
async def on_tock(event):
    await log(event)
"""


def _tree(root: Path):
    (root / "pkg").mkdir()
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "t.py").write_text(T_PY)
    (root / "pkg" / "d.py").write_text(D_PY)
    return build_index(root)


def _diff(*blocks: str) -> str:
    return "\n".join(blocks) + "\n"


T_HEAD = "--- a/pkg/t.py\n+++ b/pkg/t.py"
D_HEAD = "--- a/pkg/d.py\n+++ b/pkg/d.py"


def _hunk(start: int, count: int = 1) -> str:
    return f"@@ -{start},{count} +{start},{count} @@"


# ---------------------------------------------------------------- bundles file


def test_bundles_load_and_match_memo():
    bundles = load_bundles()
    by_id = {b.id: b for b in bundles}
    assert set(by_id) == {"new-thread", "new-callback", "new-lock"}
    assert [p.id for p in by_id["new-thread"].properties] == [
        "mutual-exclusion", "atomicity", "deadlock", "responsiveness"]
    assert [p.id for p in by_id["new-lock"].properties] == ["deadlock", "mutual-exclusion"]
    cb = by_id["new-callback"].properties
    assert [p.id for p in cb] == ["ordering-causality", "data-consistency", "interleaving",
                                 "async-ordering"]
    assert [p.when for p in cb] == [None, None, None, "handler-has-await-or-yield"]


def _write_bundles(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "bundles.yaml"
    p.write_text(textwrap.dedent(body))
    return p


def test_load_rejects_unknown_ids_kinds_idioms_conditions(tmp_path):
    base = """\
        bundles:
          - id: b1
            summary: s
            triggers: {TRIG}
            properties: {PROPS}
        """
    with pytest.raises(BundleError):
        load_bundles(_write_bundles(tmp_path, base.format(TRIG="{}", PROPS="[no-such-pattern]")))
    with pytest.raises(BundleError):
        load_bundles(_write_bundles(
            tmp_path, base.format(TRIG="{sites: [{kind: no-such-site}]}", PROPS="[deadlock]")))
    with pytest.raises(BundleError):
        load_bundles(_write_bundles(
            tmp_path, base.format(TRIG="{line_idioms: ['([']} ", PROPS="[deadlock]")))
    with pytest.raises(BundleError):
        load_bundles(_write_bundles(
            tmp_path, base.format(TRIG="{}",
                                  PROPS="[{id: deadlock, when: no-such-condition}]")))


def test_shared_validator_refuses_bad_data_directly():
    with pytest.raises(BundleError, match="unknown catalogue id"):
        _bundles_from_data([{"id": "x", "summary": "s", "triggers": {},
                             "properties": ["nope"]}], "t.yaml")


def test_site_vocabulary_covers_worker_and_lock_and_refuses_empty():
    assert {"worker", "lock"} <= _site_vocabulary()
    with pytest.raises(BundleError):
        _site_vocabulary("x = 1\n")


def test_load_rejects_duplicate_ids(tmp_path):
    with pytest.raises(BundleError, match="duplicate bundle id"):
        load_bundles(_write_bundles(tmp_path, """\
            bundles:
              - {id: dup, summary: s, triggers: {}, properties: [deadlock]}
              - {id: dup, summary: s, triggers: {}, properties: [deadlock]}
            """))


# ---------------------------------------------------------------- matcher


def _match_by_id(matches):
    return {m["id"]: m for m in matches}


def test_new_thread_fires_with_evidence_and_skips_async(tmp_path):
    index = _tree(tmp_path)
    diff = _diff(T_HEAD, _hunk(15))  # threading.Thread(...) line
    m = _match_by_id(match_bundles(diff, index))
    assert set(m) == {"new-thread"}
    assert m["new-thread"]["evidence"][0]["line"] == 15
    assert m["new-thread"]["evidence"][0]["site"] == "worker"
    assert [p["id"] for p in m["new-thread"]["properties"]] == [
        "mutual-exclusion", "atomicity", "deadlock", "responsiveness"]
    solo_async = _diff(T_HEAD, _hunk(20), "+    asyncio.create_task(async_handler(None))")
    assert match_bundles(solo_async, index) == []


def test_new_lock_fires_on_ctor_and_with(tmp_path):
    index = _tree(tmp_path)
    assert "new-lock" in _match_by_id(match_bundles(_diff(T_HEAD, _hunk(17)), index))
    assert "new-lock" in _match_by_id(match_bundles(_diff(T_HEAD, _hunk(18)), index))


def test_deletion_only_hunk_fires_nothing(tmp_path):
    index = _tree(tmp_path)
    assert match_bundles(_diff(T_HEAD, "@@ -15,1 +15,0 @@"), index) == []


def test_new_callback_sync_handler_skips_async_ordering(tmp_path):
    index = _tree(tmp_path)
    diff = _diff(T_HEAD, _hunk(14), "+    bus.connect(sync_handler)")
    m = _match_by_id(match_bundles(diff, index))
    assert set(m) == {"new-callback"}
    props = {p["id"]: p for p in m["new-callback"]["properties"]}
    assert props["async-ordering"]["met"] is False
    assert props["ordering-causality"]["met"] is True


def test_new_callback_async_and_decorator_forms(tmp_path):
    index = _tree(tmp_path)
    diff = _diff(T_HEAD, _hunk(14), "+    bus.connect(async_handler)")
    props = {p["id"]: p for p in _match_by_id(match_bundles(diff, index))["new-callback"]["properties"]}
    assert props["async-ordering"]["met"] is True
    d_diff = _diff(D_HEAD, _hunk(3), '+@receiver("tick")')
    props = {p["id"]: p for p in _match_by_id(match_bundles(d_diff, index))["new-callback"]["properties"]}
    assert props["async-ordering"]["met"] is False
    d_async = _diff(D_HEAD, _hunk(7), '+@receiver("tock")')
    props = {p["id"]: p for p in _match_by_id(match_bundles(d_async, index))["new-callback"]["properties"]}
    assert props["async-ordering"]["met"] is True


def test_new_callback_unresolvable_handler_is_unknown_but_included(tmp_path):
    index = _tree(tmp_path)
    diff = _diff(T_HEAD, _hunk(14), "+    bus.connect(self.handler)")
    props = {p["id"]: p for p in _match_by_id(match_bundles(diff, index))["new-callback"]["properties"]}
    assert props["async-ordering"]["met"] == "unknown"


def test_quiet_diff_matches_nothing(tmp_path):
    index = _tree(tmp_path)
    diff = _diff(T_HEAD, _hunk(7), '+    print("more logging")')
    assert match_bundles(diff, index) == []


# ---------------------------------------------------------------- intent


def _intent(**kw) -> dict:
    d = {"kind": "feature", "prose": "add a background export worker", "refs": [],
         "items": [{"id": "I1", "text": "exports never interleave", "properties": ["deadlock"],
                    "status": "grounded",
                    "grounding": {"slices": ["S1"], "bundles": ["new-thread"]}}]}
    d.update(kw)
    return d


def test_validate_intent_ok_and_bad(tmp_path):
    assert validate_intent(_intent()) == []
    bad_kind = _intent(kind="spike")
    assert any("kind" in e for e in validate_intent(bad_kind))
    bad_prop = _intent(items=[{"id": "I1", "text": "t", "properties": ["nope"],
                               "status": "blocked", "reason": "r"}])
    assert any("unknown catalogue id" in e for e in validate_intent(bad_prop))


def test_validate_intent_acceptance_and_blocked_rules():
    no_by = _intent(items=[{"id": "I1", "text": "t", "properties": [],
                            "status": "accepted-ungrounded",
                            "acceptance": {"date": "2026-10-18"}}])
    assert any("acceptance.by" in e for e in validate_intent(no_by))
    bad_date = _intent(items=[{"id": "I1", "text": "t", "properties": [],
                               "status": "accepted-ungrounded",
                               "acceptance": {"by": "owner", "date": "soon"}}])
    assert any("not an ISO date" in e for e in validate_intent(bad_date))
    ok = _intent(items=[{"id": "I1", "text": "t", "properties": [],
                         "status": "accepted-ungrounded",
                         "acceptance": {"by": "owner", "date": "2026-10-18"}}])
    assert validate_intent(ok) == []
    no_reason = _intent(items=[{"id": "I1", "text": "t", "status": "blocked"}])
    assert any("need a reason" in e for e in validate_intent(no_reason))


def test_ground_items_and_status_error():
    items = [{"id": "I1", "properties": ["deadlock", "consensus"]},
             {"id": "I2", "properties": []}]
    got = ground_items(items, {"S1": ["deadlock"]}, {"new-thread": ["responsiveness"]})
    assert got["I1"]["supported"] == ["deadlock"]
    assert got["I1"]["unsupported"] == ["consensus"]
    assert got["I1"]["grounded_by"] == {"slices": {"S1": ["deadlock"]}, "bundles": {}}
    assert got["I2"]["supported"] == got["I2"]["unsupported"] == []
    assert status_error({"id": "I1", "status": "grounded"}, got["I1"]) is None
    assert "no asserted property" in status_error({"id": "I2", "status": "grounded"}, got["I2"])
    assert status_error({"id": "I2", "status": "blocked"}, got["I2"]) is None
