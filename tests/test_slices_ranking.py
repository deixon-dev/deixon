"""The slice proposer's ranking (survey/slices.py, "Score" and "Structure"): configuration state is
decided from the facts and labelled but not demoted (the 0.35 stale-read demotion was removed: without it
true init-value bugs ranked higher and none ranked lower), writers and contexts weigh in,
caller-vs-caller races are consumed, pattern proposals survive a limit, and the census counts writers
the way the proposer does. The fixture (tests/fixtures/slices/ranking) is read statically, never run."""

import copy
import math
from collections import namedtuple
from pathlib import Path

import pytest

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.survey import slices as S
from deixon_engine.survey.census import attribute_writers, census
from deixon_engine.survey.slices import CONFIG_LABEL, propose_slices

FIX = Path(__file__).resolve().parent / "fixtures" / "slices" / "ranking"
Pattern = namedtuple("Pattern", "kind function file line state property evidence")
E = "rk.engine.Engine."


@pytest.fixture(scope="module")
def index():
    return build_index(FIX)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


def _propose(index, facts, **kw):
    kw.setdefault("patterns", None)
    return propose_slices(index, root=FIX, history_root=None, facts=facts, **kw)


def _p(res, attr):
    return next(p for p in res if E + attr in p.state)


def test_configuration_state_is_decided_from_the_facts_and_labelled_not_demoted(index, facts):
    res = _propose(index, facts)
    for attr in ("host", "port"):                 # caller-only plain stores, read by the worker
        p = _p(res, attr)
        assert p.structure[E + attr]["configuration"] is True
        assert [s.label for s in p.signals if s.kind == "race"] == [CONFIG_LABEL]
        assert "configuration state" in p.why
    # written by the starter AFTER its thread start: not configuration
    assert _p(res, "mode").structure[E + "mode"]["configuration"] is False
    # written by a function the starter calls after its thread start: not configuration
    assert _p(res, "timeout").structure[E + "timeout"]["configuration"] is False
    # written from another class: not configuration
    assert _p(res, "retries").structure[E + "retries"]["configuration"] is False
    # written on the worker thread: not configuration
    assert _p(res, "status").structure[E + "status"]["configuration"] is False
    for attr in ("host", "port"):                 # single-writer, no other S terms: the bare factor
        assert _p(res, attr).structure[E + attr]["factor"] == pytest.approx(1.0, abs=1e-4)
    cfg = [p.rank for p in res if any(v["configuration"] for v in p.structure.values())]
    other = [p.rank for p in res if not any(v["configuration"] for v in p.structure.values())]
    assert min(cfg) < max(other)                # no longer systematically buried below the rest


def test_a_multi_writer_counter_outranks_single_setters(index, facts):
    res = _propose(index, facts)
    pending = _p(res, "pending")
    st = pending.structure[E + "pending"]
    assert st["writers"] == 6 and len(st["writer_contexts"]) == 2
    assert st["read_modify_write"] and st["inconsistent_write_locks"]     # _drop writes outside the lock
    assert st["factor"] == pytest.approx(math.sqrt((1 + 0.3 * math.log2(6)) * 1.5 * 1.25 * 1.25), abs=1e-4)
    assert pending.rank == 1
    assert pending.score > _p(res, "status").score and pending.score > _p(res, "host").score
    assert _p(res, "host").structure[E + "host"]["factor"] == pytest.approx(1.0, abs=1e-4)


def test_a_race_where_every_write_is_locked_weighs_less(index, facts):
    f = copy.copy(facts)
    cands = []
    for c in facts.candidates:
        if c.state == E + "status":
            c = copy.deepcopy(c)
            c.write_lockset, c.common_lockset = [E + "_lock"], []
        cands.append(c)
    f.candidates = cands
    plain, guarded = _p(_propose(index, facts), "status"), _p(_propose(index, f), "status")
    st = guarded.structure[E + "status"]
    assert st["only_unlocked_reads_conflict"] and st["factor"] == pytest.approx(math.sqrt(0.5), abs=1e-4)
    assert guarded.score < plain.score
    race = next(s for s in guarded.signals if s.kind == "race")
    assert f"locks at every write: {E}_lock" in race.detail and "only unlocked reads conflict" in guarded.why


def test_scores_are_spread(index, facts):
    scores = [p.score for p in _propose(index, facts)]
    assert max(scores) / min(scores) > 2.5


def test_caller_vs_caller_candidates_weigh_a_little_below_cross_context(index, facts):
    f = copy.copy(facts)
    base = next(c for c in facts.candidates if c.state == E + "status")
    pair = copy.deepcopy(base)
    pair.state, pair.contexts, pair.kind = E + "twin", ["caller", "caller"], "caller-caller"
    f.candidates = list(facts.candidates) + [pair]
    res = _propose(index, f)
    twin, status = _p(res, "twin"), _p(res, "status")
    race = lambda p: next(s for s in p.signals if s.kind == "race")  # noqa: E731
    assert race(twin).contribution == pytest.approx(race(status).contribution * 2.5 / 3.0)
    assert "two user threads" in twin.why
    # a flag on an otherwise cross-context candidate counts too (absent: old behaviour)
    assert S._is_caller_pair(type("C", (), {"kind": "cross-context", "contexts": ["caller", "thread:x"],
                                            "caller_vs_caller": True})())
    assert not S._is_caller_pair(base)


def test_caller_pairs_of_a_cross_context_candidate_are_a_second_signal():
    root = FIX.parent / "single"
    index = build_index(root)
    facts = concurrency_facts(index)
    cand = next(c for c in facts.candidates if c.state == "svc.box.Box.count")
    if not getattr(cand, "caller_caller", False):
        pytest.skip("the concurrency facts report no caller pairs here")
    res = propose_slices(index, root=root, patterns=None, history_root=None, facts=facts)
    count = next(p for p in res if "svc.box.Box.count" in p.state)
    races = sorted((s for s in count.signals if s.kind == "race"), key=lambda s: -s.contribution)
    assert [s.source.startswith("concurrency_facts caller-vs-caller") for s in races] == [False, True]
    S_ = count.structure["svc.box.Box.count"]["factor"]
    assert races[1].contribution == pytest.approx(2.5 * S.GIL_FACTOR[cand.caller_gil or cand.gil] * S_, abs=1e-3)
    # without the flag (the old facts), the second signal is absent
    cand.caller_caller = False
    again = propose_slices(index, root=root, patterns=None, history_root=None, facts=facts)
    assert len([s for s in next(p for p in again if "svc.box.Box.count" in p.state).signals if s.kind == "race"]) == 1


def test_pattern_proposals_survive_the_limit_and_the_budget_is_given(index, facts):
    pats = [Pattern("lock-order-cycle", "rk.engine.connect", "rk/engine.py", 14, None, None, "A then B")]
    full = _propose(index, facts, patterns=lambda i: pats)
    lone = next(p for p in full if any(s.kind == "pattern" for s in p.signals))
    assert lone.rank > 1
    res = _propose(index, facts, patterns=lambda i: pats, limit=1)
    assert [p.id for p in res] == [full[0].id, lone.id] and not hasattr(res, "beyond_limit")
    assert res.total == full.total
    d = res.to_dict()
    # two headings: the race track (cut at the limit) and the pattern track (whole)
    assert [p["id"] for p in d["scored_proposals"]] == [full[0].id]
    assert [p["id"] for p in d["pattern_proposals"]] == [lone.id]
    assert d["pattern_proposals"][0]["track"] == "pattern" and d["pattern_proposals"][0]["track_rank"] == 1
    # no "beyond limit" stubs; the pattern proposal below the limit is there in full
    assert not any("beyond" in k for k in d)
    assert d["pattern_proposals"][0]["signals"] and d["pattern_proposals"][0]["functions"] == ["rk.engine.connect"]
    assert d["tracks"]["scored"] == {"shown": 1, "total": full.total - 1}
    d = full.to_dict(limit=1)
    assert [p["id"] for p in d["scored_proposals"]] == [full[0].id]
    assert [p["id"] for p in d["pattern_proposals"]] == [lone.id]
    assert {k: d["budget"][k] for k in ("depth_slices", "from")} == {"depth_slices": 3, "from": "default"}
    assert "companion group" in d["budget"]["counting"]
    # the global rank is the score order; the track rank counts within the track
    assert [p.track_rank for p in full if p.track == "scored"] == list(range(1, full.total))
    assert lone.track_rank == 1 and lone.rank > 1


def test_the_budget_is_read_from_the_policy(tmp_path, index, facts):
    (tmp_path / ".deixon").mkdir()
    (tmp_path / ".deixon" / "policy.yaml").write_text("first_look:\n  depth_slices: 5\n")
    res = propose_slices(index, root=tmp_path, patterns=None, history_root=None, facts=facts)
    assert res.budget["depth_slices"] == 5 and res.budget["from"].startswith(".deixon/policy.yaml")


def test_census_counts_multi_writer_attributes_as_the_proposer_does(index, facts):
    c = census(index)
    res = _propose(index, facts)
    by_proposer = {s: w for p in res for s, w in p.writers.items() if len(w) > 1}
    assert c.multi_writer_attributes[E + "pending"] == by_proposer[E + "pending"]
    assert {s: w for s, w in attribute_writers(facts).items() if len(w) > 1} == c.multi_writer_attributes
    counts = c.counts()
    assert counts["multi_writer_attributes"] == len(c.multi_writer_attributes) >= 1
    assert counts["multi_writer_states"] == 0            # one module: nothing is written by two MODULES
    assert "FUNCTION" in __import__("json").loads(c.to_json())["count_definitions"]["multi_writer_attributes"]


# ----------------------------------------------------------------------------- thread-safety intent

IV = FIX.parent / "intent"


@pytest.fixture(scope="module")
def iv():
    index = build_index(IV)
    facts = concurrency_facts(index)
    return index, facts, propose_slices(index, root=IV, history_root=None, patterns=None, facts=facts)


def _race(p):
    return max((s for s in p.signals if s.kind == "race"), key=lambda s: s.contribution)


def test_caller_vs_caller_without_thread_safety_intent_is_demoted_and_labelled(iv):
    index, facts, res = iv
    by = {p.state[0].rsplit(".", 2)[-2]: p for p in res}
    cand = {c.state: c for c in facts.candidates}
    for cls in ("Counter", "Claimed", "Locked"):
        assert cand[f"iv.plain.{cls}.n"].kind == "caller-caller"
    counter, claimed, locked = by["Counter"], by["Claimed"], by["Locked"]
    # no lock, no sync primitive, no thread start, and "Not thread-safe." is no claim: x0.75, labelled
    assert _race(counter).label.startswith("needs sharing: ") and "no thread-safety intent" in _race(counter).detail
    st = counter.structure["iv.plain.Counter.n"]["factor"]
    assert _race(counter).contribution == pytest.approx(S.W_RACE_CALLER_PAIR * S.NO_INTENT * st, abs=1e-3)
    assert "needs sharing" in counter.why and "ranks well below cross-context races" in counter.why
    # a docstring claim counts as intent (a claim to test), and so does a lock taken elsewhere in the class
    assert "multiple threads" in _race(claimed).detail and not _race(claimed).label
    assert "threading.Lock" in _race(locked).detail or "takes" in _race(locked).detail
    assert _race(claimed).contribution == pytest.approx(
        S.W_RACE_CALLER_PAIR * claimed.structure["iv.plain.Claimed.n"]["factor"], abs=1e-3)
    assert counter.rank > claimed.rank and counter.rank > locked.rank
    assert res.sources["intent"].startswith("thread-safety intent read for")
    assert S.weights()["no_thread_safety_intent"] == S.NO_INTENT == 0.75  # lifted 0.5 -> 0.75
    assert S.weights()["no_thread_safety_intent_loop"] == S.LOOP_NO_INTENT == 0.25


def test_a_cross_context_race_is_never_demoted(iv):
    index, facts, res = iv
    box = next(p for p in res if "iv.plain.Box.items" in p.state)
    c = next(c for c in facts.candidates if c.state == "iv.plain.Box.items")
    assert c.kind == "cross-context" and any(x.startswith("thread:") for x in c.contexts)
    cross = next(s for s in box.signals if s.source == "concurrency_facts candidate iv.plain.Box.items")
    assert "needs sharing" not in cross.label and "no thread-safety intent" not in cross.detail
    # nor are its caller pairs (a second signal): the cross-context race shows the item shared (post hoc, see
    # the slices docstring)
    pairs = [s for s in box.signals if s.source.startswith("concurrency_facts caller-vs-caller")]
    assert pairs and not [s for s in pairs if "needs sharing" in s.label or "no thread-safety intent" in s.detail]
    st = box.structure["iv.plain.Box.items"]["factor"]
    c = next(c for c in facts.candidates if c.state == "iv.plain.Box.items")
    assert pairs[0].contribution == pytest.approx(
        S.W_RACE_CALLER_PAIR * S.GIL_FACTOR[c.caller_gil or c.gil] * st, abs=1e-3)


def test_a_race_between_a_caller_and_a_hand_off_context_weighs_as_cross_context(iv):
    """A context the facts add for a hand-off (a loop or pool thread) is just another context: the race is
    cross-context and weighs W_RACE_CROSS, whatever the context's kind is called."""
    index, facts, _ = iv
    f = copy.copy(facts)
    cands = []
    for c in facts.candidates:
        if c.state == "iv.plain.Counter.n":
            c = copy.deepcopy(c)
            c.kind, c.contexts, c.question = "cross-context", ["caller", "loop:iv.plain.Counter.bump"], ""
            c.caller_caller, c.caller_pairs = False, []
        cands.append(c)
    f.candidates = cands
    res = propose_slices(index, root=IV, history_root=None, patterns=None, facts=f)
    p = next(p for p in res if "iv.plain.Counter.n" in p.state)
    st = p.structure["iv.plain.Counter.n"]["factor"]
    assert _race(p).contribution == pytest.approx(S.W_RACE_CROSS * S.GIL_FACTOR[p.gil] * st, abs=1e-3)
    assert "needs sharing" not in _race(p).label and "2 contexts" in p.why


def test_without_an_analysis_nothing_is_demoted_and_the_result_says_so(iv):
    index, facts, _ = iv
    f = copy.copy(facts)
    f.__dict__.pop("_engine", None)
    res = propose_slices(index, root=IV, history_root=None, patterns=None, facts=f)
    counter = next(p for p in res if "iv.plain.Counter.n" in p.state)
    assert not _race(counter).label and any(n.startswith("thread-safety intent unavailable") for n in res.notes)


def test_a_pool_worker_racing_a_caller_is_cross_context_from_the_real_facts(iv):
    """iv/pooled.py: ``_apply`` is handed to an executor. When the facts give the pool its own context, the
    race with the caller's ``add`` is cross-context and weighs as one; nothing names the context kind."""
    index, facts, res = iv
    c = next((c for c in facts.candidates if c.state == "iv.pooled.Tally.total"), None)
    if c is None or not any(x != "caller" for x in c.contexts):
        pytest.skip("the concurrency facts give no hand-off context for an executor here")
    assert c.kind == "cross-context"
    p = next(p for p in res if "iv.pooled.Tally.total" in p.state)
    race = next(s for s in p.signals if s.source == "concurrency_facts candidate iv.pooled.Tally.total")
    st = p.structure["iv.pooled.Tally.total"]
    assert race.contribution == pytest.approx(S.W_RACE_CROSS * S.GIL_FACTOR[c.gil] * st["factor"], abs=1e-3)
    assert len(st["writer_contexts"]) == 2 and not st["configuration"] and "needs sharing" not in race.label
    assert p.rank < min(q.rank for q in res if any("needs sharing" in s.label for s in q.signals))


def test_a_caller_vs_event_loop_race_needs_caller_side_intent(iv):
    """iv/looped.py: state written by a caller and by callbacks the object queues to an event loop. With no lock,
    sync primitive or context start in the class and no claim on the caller's API, the race needs a user thread
    other than the loop's: demoted like caller-vs-caller, with its caller pairs. A lock in the class or a claim
    on the caller-side function keeps the full weight; a pool context is never demoted. A sched ordering
    signal (the queued callback vs its sibling step, conditional evidence needing no other thread) tops the
    proposal; the intent contract below is pinned on the candidate-track signal by source."""
    index, facts, res = iv
    c = next((c for c in facts.candidates if c.state == "iv.looped.Client.state"), None)
    loops = [x for x in (c.contexts if c else []) if x != "caller"]
    if c is None or not loops or not getattr(facts.context(loops[0]), "loop_thread", False) and \
            getattr(facts.context(loops[0]), "handoff", "") != "loop":
        pytest.skip("the concurrency facts give no event-loop context here")
    by = {p.state[0]: p for p in res}
    client = by["iv.looped.Client.state"]
    sched = _race(client)
    assert sched.source == "concurrency_facts project-loop ordering iv.looped.Client.state"
    assert "sched:iv.looped.EventLoop" in sched.detail and "Client._on_open" in sched.detail \
        and "Client.poke" in sched.detail and "needs sharing" not in sched.label
    race = next(s for s in client.signals
                if s.source == "concurrency_facts candidate iv.looped.Client.state")
    assert "used from a thread other than its event loop's" in race.label and "event loop" in race.detail
    assert all("needs sharing" in s.label for s in client.signals if s.kind == "race"
               and "project-loop ordering" not in s.source)
    st = client.structure["iv.looped.Client.state"]["factor"]
    assert race.contribution == pytest.approx(S.W_RACE_CROSS * S.GIL_FACTOR[c.gil] * st * S.LOOP_NO_INTENT,
                                              abs=1e-3)
    assert "project event loop `EventLoop`" in client.why and "Client._on_open" in client.why \
        and "their order" in client.why
    guarded, claimant = by["iv.looped.Guarded.state"], by["iv.looped.Claimant.state"]
    assert not [s for s in guarded.signals if "needs sharing" in s.label]
    assert "caller side shows thread-safety intent" in _race(guarded).detail
    assert not [s for s in claimant.signals if "needs sharing" in s.label]
    assert "any thread" in _race(claimant).detail
    assert client.rank > guarded.rank and client.rank > claimant.rank
    assert not [s for s in by["iv.pooled.Tally.total"].signals if "needs sharing" in s.label]
    # a claim elsewhere in the class (on connect, which only queues work) is not caller-side intent
    noted = by["iv.looped.Noted.state"]
    noted_race = next(s for s in noted.signals
                      if s.source == "concurrency_facts candidate iv.looped.Noted.state")
    assert "needs sharing" in noted_race.label


def test_threads_no_window_weighs_full_while_one_loop_no_window_keeps_half(index, facts):
    """The thread/loop split, pinned absolutely: a threads race whose window holds no
    suspension point weighs the full W_RACE_CROSS (GIL no-window 1.0: true races ranked higher
    and none ranked lower); the same window on one event loop keeps the 0.5
    demotion (ONE_LOOP_NOWINDOW). The factors are literals, never read back from the
    constants, so retuning either breaks this test."""
    for one_loop, factor in ((False, 1.0), (True, 0.5)):
        f = copy.copy(facts)
        cands = []
        for c in facts.candidates:
            c = copy.deepcopy(c)
            if c.state == E + "status":
                c.gil, c.one_loop = "no-window", one_loop
            cands.append(c)
        f.candidates = cands
        res = _propose(index, f)
        st = _p(res, "status").structure[E + "status"]["factor"]
        assert _race(_p(res, "status")).contribution == pytest.approx(
            S.W_RACE_CROSS * factor * st, abs=1e-3)
