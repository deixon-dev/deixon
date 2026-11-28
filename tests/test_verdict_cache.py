"""A golden property's verdict is cached under the property, its inputs, the engine, the checkers and the
interpreter, and any later run with the same key reuses it, not only a run at the approval's inputs. Only
definite verdicts are kept: a timeout or a refusal is never replayed."""

import json
import subprocess
import textwrap
from pathlib import Path

from deixon_engine.guard import jit
from test_golden_jit import FIXED, SPEC, _commit
from test_golden_jit_alloy import ALS_HOLDS, _repo as _alloy_repo
from test_golden_jit_review import _repo

TLA = [("Counter.tla", "Counter.cfg")]
ALS = [("Pool.als", "NoBoth")]


def _change(repo, rel, text, msg="change"):
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True, text=True)
    _commit(repo, msg)


def _spy(monkeypatch, name):
    calls, real = [], getattr(jit, name)

    def spy(*a, **k):
        calls.append(a)
        return real(*a, **k)
    monkeypatch.setattr(jit, name, spy)
    return calls


def _approved(tmp_path):
    repo = _repo(tmp_path, FIXED)
    store = repo / "golden.json"
    jit.review(str(repo), "HEAD", "pkg", store, TLA, "accept", accept_decided_by={"action": "accept", "request_id": "t"})
    jit.approve(str(repo), "HEAD", "pkg", store, TLA)
    _change(repo, "tools/helper.py", "def helper():\n    return 1\n")   # TLA inputs now differ from approval's
    return repo, store


def _verdicts(repo):
    gdir = jit._git(str(repo), "rev-parse", "--absolute-git-dir").strip()
    return sorted((Path(gdir) / "deixon-guard" / "verdicts").glob("*.json"))


def test_a_second_run_over_the_same_head_reuses_the_verdict(tmp_path, monkeypatch):
    repo, store = _approved(tmp_path)
    _change(repo, "README.md", "docs only\n")                  # a third commit: same TLA inputs as HEAD~1
    calls = _spy(monkeypatch, "property_verdict")
    first = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)
    assert len(calls) == 1 and first[2]["properties_checked"] == 1
    second = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)
    assert len(calls) == 1 and second[2]["properties_cached"] == 1 and second[2]["properties_checked"] == 0
    assert first[:2] == second[:2]
    strip = lambda st: {k: v for k, v in st.items() if not k.startswith("properties_")}   # noqa: E731
    assert strip(first[2]) == strip(second[2])
    other_base = jit.run(str(repo), "HEAD~2", "HEAD", "pkg", store)                      # same head inputs
    assert len(calls) == 1 and other_base[2]["properties_cached"] == 1


def test_without_the_cache_every_run_checks(tmp_path, monkeypatch):
    repo, store = _approved(tmp_path)
    before = _verdicts(repo)                                                            # approve's entry
    calls = _spy(monkeypatch, "property_verdict")
    jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store, cache=False)
    jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store, cache=False)
    assert len(calls) == 2 and _verdicts(repo) == before                                # nothing read or added


def test_an_alloy_verdict_is_cached_too(tmp_path, monkeypatch):
    repo = _alloy_repo(tmp_path, ALS_HOLDS)
    store = repo / "golden.json"
    jit.review(str(repo), "HEAD", "pkg", store, [], "accept", ALS, accept_decided_by={"action": "accept", "request_id": "t"})
    jit.approve(str(repo), "HEAD", "pkg", store, [], ALS)
    _change(repo, "pkg/.deixon/Other.als", textwrap.dedent(ALS_HOLDS).replace("PoolStruct", "Other"))
    calls = _spy(monkeypatch, "alloy_property_verdict")                                 # Alloy inputs moved
    _, _, first = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)
    _, _, second = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)
    assert len(calls) == 1 and first["properties_checked"] == 1 and second["properties_cached"] == 1


def test_another_engine_checker_or_interpreter_misses(tmp_path, monkeypatch):
    repo, store = _approved(tmp_path)
    jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)                                 # fills the cache
    calls = _spy(monkeypatch, "property_verdict")
    for name, value in (("_engine_digest", "another-engine"), ("_checker_digest", "another-checker"),
                        ("_interpreter_key", "pypy-3.9")):
        with monkeypatch.context() as m:
            m.setattr(jit, name, lambda *a, v=value: v)
            _, _, st = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)
            assert st["properties_cached"] == 0, name
    assert len(calls) == 3


def test_two_properties_sharing_one_inputs_digest_keep_their_own_verdicts(tmp_path):
    repo = _repo(tmp_path, FIXED)
    d = repo / "pkg" / ".deixon"
    # a second spec beside the first: one .deixon, so one TLA inputs digest for both. Its property
    # cannot hold (TypeOK alone is violated nowhere, so give it one that fails on any reachable step)
    (d / "Always.tla").write_text(textwrap.dedent(SPEC.replace("MODULE Counter", "MODULE Always").replace(
        "    NoLostUpdate ==",
        "    \\* Nothing ever runs: the counter stays at zero.\n    NeverRuns == val = 0\n\n    NoLostUpdate ==")))
    (d / "Always.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NeverRuns\n")
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True, text=True)
    _commit(repo, "second property")
    store = repo / "golden.json"
    both = TLA + [("Always.tla", "Always.cfg")]
    jit.review(str(repo), "HEAD", "pkg", store, both, "accept", accept_decided_by={"action": "accept", "request_id": "t"})
    data = jit.approve(str(repo), "HEAD", "pkg", store, both)
    assert len({p["inputs"] for p in data["properties"]}) == 1                          # one digest
    verdicts = {p["spec"]: p["verdict_at_approve"] for p in data["properties"]}
    assert verdicts["Counter.tla"] != verdicts["Always.tla"], verdicts
    _change(repo, "tools/helper.py", "def helper():\n    return 1\n")
    jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)                                 # checks both, stores both
    _, _, st = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)
    assert st["properties_cached"] == 2
    head = jit.property_inputs(jit._blobs(str(repo), "HEAD"), "pkg", "tla")
    own = {s: json.loads(jit._verdict_entry(jit._verdict_path(str(repo), s, c, "tla", head)).read_text())["verdict"]
           for s, c in both}
    assert own == verdicts                                 # each property's own key holds its own verdict


def test_a_timeout_or_refusal_is_never_stored(tmp_path, monkeypatch):
    repo, store = _approved(tmp_path)
    monkeypatch.setattr(jit, "property_verdict", lambda *a, **k: "tlc:timeout")
    jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)
    assert not [p for p in _verdicts(repo) if json.loads(p.read_text())["verdict"].startswith("tlc:")]
    calls = []
    monkeypatch.setattr(jit, "property_verdict", lambda *a, **k: calls.append(a) or "refused:backend")
    jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)
    jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)
    assert len(calls) == 2                                                              # checked every time


def test_a_damaged_entry_is_checked_again_and_rewritten(tmp_path, monkeypatch):
    repo, store = _approved(tmp_path)
    jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)
    for p in _verdicts(repo):
        p.write_text("{not json")
    calls = _spy(monkeypatch, "property_verdict")
    _, _, st = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store)
    assert len(calls) == 1 and st["properties_checked"] == 1
    head = jit.property_inputs(jit._blobs(str(repo), "HEAD"), "pkg", "tla")
    entry = jit._verdict_entry(jit._verdict_path(str(repo), "Counter.tla", "Counter.cfg", "tla", head))
    assert json.loads(entry.read_text())["verdict"] in jit._DEFINITE                     # rewritten, whole
