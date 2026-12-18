"""One derivation builds the whole-program concurrency analysis once. ``propose_slices`` used to build it for
``concurrency_facts`` and again inside ``bug_patterns``; the patterns now reuse the facts' analysis when both are
the defaults, with the proposals unchanged."""

import json
from pathlib import Path

import pytest

from deixon_engine.index import concurrency as C
from deixon_engine.index.patterns import bug_patterns
from deixon_engine.index.python import build_index
from deixon_engine.survey.slices import propose_slices

FIX = Path(__file__).resolve().parent / "fixtures" / "patterns"


@pytest.fixture
def built(monkeypatch):
    calls = []
    real = C._Analysis.__init__

    def counted(self, *a, **k):
        calls.append(a)
        real(self, *a, **k)
    monkeypatch.setattr(C._Analysis, "__init__", counted)
    return calls


def _untimed(x):
    if isinstance(x, dict):
        return {k: _untimed(v) for k, v in x.items() if k != "seconds"}
    return [_untimed(v) for v in x] if isinstance(x, list) else x


def _proposals(index, **kw):
    d = propose_slices(index, root=FIX, history_root=None, **kw).to_dict(limit=None)
    return json.dumps(_untimed(d), sort_keys=True, default=repr)


def test_one_derivation_builds_one_analysis(built):
    idx = build_index(FIX)
    d = propose_slices(idx, root=FIX, history_root=None).to_dict(limit=None)
    assert len(built) == 1 and d["pattern_proposals"]          # the fixture has patterns, so the detectors ran


def test_the_shared_analysis_gives_the_same_proposals_as_two():
    idx = build_index(FIX)
    shared = _proposals(idx)
    separate = _proposals(build_index(FIX), patterns=lambda ix: bug_patterns(ix))   # a provider: its own analysis
    assert shared == separate


def test_patterns_from_a_used_analysis_equal_fresh_ones():
    idx = build_index(FIX)
    facts = C.concurrency_facts(idx)
    # 64 once owntask's own create_task left basic's two untyped `self._loop` receivers unreported;
    # 68 with four bad loop-else cases in attrinits.py; 69 with pat/dbrows.py's db-read-modify-write;
    # 73 with sql-shared-write (dbrows bad_withdraw plus three sqlqueue.py lease sites); 84 with
    # pat/scopes.py's bad_scope_kept (the true twin that keeps the `with`-scope fix honest) and
    # typedstores' Conn.bad_read, Annotated.bad_conn and Node.bad_state (the three shapes the review
    # of that fix said must stay reported); 89 with the three shapes the review of the refutations found
    # over-reaching -- a scope that frees on one exit path only (bad_partial_scope,
    # bad_early_exit_scope), a name rebound to another object before the registration
    # (bad_rebound_before_use), and a base __init__ the construction never runs (OwnInit.bad_conn,
    # BranchSuper.bad_conn); 91 with the two release loops that jump past the release (bad_continue_skip_scope,
    # bad_break_skip_scope); 93 with the two controls for a conditional before super() (ConditionalBeforeSuper,
    # ReturnBeforeSuper); 94 with the reentrant-protocol fixture (pat/reentrant.py)
    assert bug_patterns(idx, facts._engine) == bug_patterns(idx) and len(bug_patterns(idx)) == 94


def test_a_caller_that_brings_facts_or_a_provider_is_not_handed_the_analysis(built):
    idx = build_index(FIX)
    facts = C.concurrency_facts(idx)
    n = len(built)
    propose_slices(idx, root=FIX, history_root=None, facts=facts)
    assert len(built) == n + 2                    # its own facts: bug_patterns and the census each build one
    seen = []
    n = len(built)
    propose_slices(idx, root=FIX, history_root=None, patterns=lambda ix, *rest: seen.append(rest) or [])
    assert seen == [()] and len(built) == n + 1   # a provider gets the index alone; facts and census share one
