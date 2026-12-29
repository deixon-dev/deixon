"""The v2 cutover: every routed MCP tool answers identically through-raw and native.

Each test runs one tool on two pristine copies of a tree -- once with
the native pipeline forced, once routed through raw v2 -- and compares
with wall time and tree paths scrubbed. ``NATIVE_ENV`` / ``ROUTED_ENV``
are the forcing toggles (rewritten by the default flip; the comparison
is the same either way). Any mismatch is the cutover's stop-and-reflect
signal.
"""

import json
from answers_helper import person_froze  # the person's file, frozen when placed
import shutil
from pathlib import Path

from test_scope_contexts import THREADED_USED, _root  # noqa: E402 -- repo precedent
from test_v2_deployment_answers import LOOP_OWN, SHOP_MIXED  # noqa: E402

# Forcing toggles: the escape hatch restores native; default (unset) routes through raw.
NATIVE_ENV = {"DEIXON_NATIVE_PYTHON": "1"}
ROUTED_ENV = {"DEIXON_NATIVE_PYTHON": None}


def test_switch_forcing_toggles_the_path(tmp_path, monkeypatch):
    from deixon_engine.mcp import server as srv
    dest = tmp_path / "t"
    shutil.copytree(ROOT / "tests/fixtures/v2diff/t03_class", dest)
    root = str(dest)
    monkeypatch.setenv("DEIXON_NATIVE_PYTHON", "1")
    srv._FACTS_CACHE.clear()
    assert srv._inputs_for(root) == (None, None)
    assert getattr(srv._cached_facts(root), "_engine", None) is not None
    monkeypatch.delenv("DEIXON_NATIVE_PYTHON", raising=False)
    srv._FACTS_CACHE.clear()
    routed, lang = srv._inputs_for(root)
    assert lang == "python" and getattr(srv._cached_facts(root), "_engine", None) is None

ROOT = Path(__file__).resolve().parent.parent
TREES = ["tests/fixtures/v2diff/t03_class", "tests/fixtures/hang", "tests/fixtures/slices/ranking",
         "tests/fixtures/shop/shop", "tests/fixtures/v2diff/t10_unparse"]


def _scrub(x, root=""):
    s = json.dumps(x, sort_keys=True, default=str)
    if root:
        s = s.replace(root, "<ROOT>")
    d = json.loads(s)

    def drop(v):
        if isinstance(v, dict):
            return {k: drop(u) for k, u in v.items() if k not in ("seconds", "elapsed", "saved", "cost")}
        if isinstance(v, list):
            return [drop(u) for u in v]
        return v

    return drop(d)


def _tools():
    from deixon_engine.mcp import server as srv
    return srv.build_server()._tool_manager._tools


def _fresh(rel_or_src, dest, answers_yaml=None):
    from deixon_engine.refine.begin import note_stateless
    if dest.exists():
        shutil.rmtree(dest)
    src = ROOT / rel_or_src if isinstance(rel_or_src, str) else rel_or_src
    shutil.copytree(src, dest)
    if answers_yaml is not None:
        (dest / ".deixon").mkdir(exist_ok=True)
        (dest / ".deixon" / "answers.yaml").write_text(answers_yaml)
        person_froze(dest)
    else:
        note_stateless(str(dest), "parity tests run outside a run")
    return str(dest)


def _both(monkeypatch, tmp_path, rel, fn, answers_yaml=None):
    """Run ``fn(root)`` with native forced and routed, on pristine copies; return (native, routed)."""
    from deixon_engine.mcp import server as srv
    out = []
    for label, env in (("native", NATIVE_ENV), ("routed", ROUTED_ENV)):
        for k, v in env.items():
            if v is None:
                monkeypatch.delenv(k, raising=False)
            else:
                monkeypatch.setenv(k, v)
        srv._FACTS_CACHE.clear()
        srv._TABLES.clear()
        root = _fresh(rel, tmp_path / label, answers_yaml)
        out.append(_scrub(fn(root), root))
    return out


def _scope_tree(base):
    return _root(base, None)


def test_switch_concurrency_facts(tmp_path, monkeypatch):
    tools = _tools()
    for rel in TREES:
        for detail in (False, True):
            native, routed = _both(monkeypatch, tmp_path / Path(rel).name,
                                   rel, lambda r: tools["concurrency_facts"].fn(root=r, detail=detail))
            assert routed == native, f"concurrency_facts(detail={detail}) mismatch on {rel}"


def test_switch_coverage_and_propose(tmp_path, monkeypatch):
    tools = _tools()
    for rel in TREES:
        native, routed = _both(monkeypatch, tmp_path / ("cov-" + Path(rel).name),
                               rel, lambda r: tools["coverage"].fn(root=r))
        assert routed == native, f"coverage mismatch on {rel}"
        native, routed = _both(monkeypatch, tmp_path / ("pro-" + Path(rel).name),
                               rel, lambda r: tools["propose_slices"].fn(root=r, limit=None))
        assert routed == native, f"propose_slices mismatch on {rel}"


def test_switch_bundle_stays_native(tmp_path, monkeypatch):
    tools = _tools()
    native, routed = _both(monkeypatch, tmp_path, "tests/fixtures/shop/shop",
                             lambda r: tools["concurrency_facts"].fn(root=r, bundle="orders"))
    assert routed == native and "note" not in routed


def test_switch_usage_questions(tmp_path, monkeypatch):
    tools = _tools()
    scope = _scope_tree(tmp_path / "scope-src")
    for rel, answers in ((scope, None), ("tests/fixtures/shop/shop", None),
                         (scope, THREADED_USED), ("tests/fixtures/shop/shop", SHOP_MIXED)):
        tag = ("scope" if isinstance(rel, Path) else Path(rel).name) + ("-a" if answers else "")
        native, routed = _both(monkeypatch, tmp_path / tag, rel,
                               lambda r: tools["usage_questions"].fn(root=r), answers)
        assert routed == native, f"usage_questions mismatch on {tag}"


def test_switch_usage_carve_out_keeps_derived_answers(tmp_path, monkeypatch):
    tools = _tools()
    scope = _scope_tree(tmp_path / "scope-src2")
    native, routed = _both(monkeypatch, tmp_path, scope,
                            lambda r: tools["usage_questions"].fn(root=r), LOOP_OWN)
    assert routed == native
    assert routed["derived"], "usage answers must derive sharing answers (native facts)"


def test_switch_resolve_questions(tmp_path, monkeypatch):
    from deixon_engine.mcp import server as srv
    from deixon_engine.sharing import resolve_question
    scope = _scope_tree(tmp_path / "scope-src3")
    for rel in (scope, ROOT / "tests/fixtures/shop/shop"):

        def _ids(root, env):
            for k, v in env.items():
                if v is None:
                    monkeypatch.delenv(k, raising=False)
                else:
                    monkeypatch.setenv(k, v)
            srv._FACTS_CACHE.clear()
            facts = srv._cached_facts(root)
            return sorted((q.id, resolve_question(facts, q.id)) for q in facts.questions)

        dest_n, dest_r = tmp_path / "n", tmp_path / "r"

        def _owners(root, env):
            for k, v in env.items():
                if v is None:
                    monkeypatch.delenv(k, raising=False)
                else:
                    monkeypatch.setenv(k, v)
            srv._FACTS_CACHE.clear()
            return srv._cached_facts(root)._owners

        # the 3b/2-proven representation on both branches (parseable modules, not index keys)
        assert _owners(_fresh(rel, dest_n), NATIVE_ENV)[1] == _owners(_fresh(rel, dest_r), ROUTED_ENV)[1]
        rn = _ids(_fresh(rel, dest_n), NATIVE_ENV)
        rr = _ids(_fresh(rel, dest_r), ROUTED_ENV)
        assert [i for i, _ in rr] == [i for i, _ in rn]
        for (i, a), (_, b) in zip(rn, rr):
            assert json.loads(json.dumps(b, sort_keys=True, default=str)) == \
                json.loads(json.dumps(a, sort_keys=True, default=str)), f"resolve {i} differs"


def test_switch_skeleton(tmp_path, monkeypatch):
    tools = _tools()
    kw = {"bundle": "inventory", "functions": ["inventory.service.InventoryService.reserve"], "module": "T"}
    native, routed = _both(monkeypatch, tmp_path, "tests/fixtures/shop/shop",
                           lambda r: tools["generate_skeleton"].fn(root=r, **kw))
    assert routed == native, "skeleton (with functions) mismatch"
    kw = {"bundle": "inventory", "functions": None, "module": "T2"}
    native, routed = _both(monkeypatch, tmp_path / "t2", "tests/fixtures/shop/shop",
                           lambda r: tools["generate_skeleton"].fn(root=r, **kw))
    assert routed == native, "skeleton (no functions) mismatch"


def test_switch_module_check_and_confirm(tmp_path, monkeypatch):
    tools = _tools()
    kw = {"bundle": "confapp", "module": "Counter", "cfg": "Counter.cfg"}
    native, routed = _both(monkeypatch, tmp_path, "tests/fixtures/confirm/confapp",
                           lambda r: tools["module_check"].fn(root=r, **kw))
    assert routed == native, "module_check mismatch"
    native, routed = _both(monkeypatch, tmp_path / "c2", "tests/fixtures/confirm/confapp",
                           lambda r: tools["confirm_counterexample"].fn(root=r, **kw))
    for d in (native, routed):
        (d.get("confirmation") or {}).pop("at", None)  # recorded-at wall time, not behavior
    assert routed == native, "confirm mismatch"
    assert native["confirmation"]["verdict"] == "confirmed"  # a real confirmation, not refusal parity
