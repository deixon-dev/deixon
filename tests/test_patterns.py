"""Static bug-pattern detectors (src/deixon_engine/index/patterns.py).

Each kind has positive and negative cases in tests/fixtures/patterns/basic/pat, one module per
kind: functions named ``bad_*`` (or the helper a bad path reaches) must be reported, ``good_*``
must not. Nothing in the fixtures is imported or run; ``pat/boom.py`` raises on import to prove it.

Mutation checks: each detector's key condition is reverted in a copy of the module's source, the
copy is loaded under a scratch name and run on the same fixtures, and the expectations must fail.
"""

import ast
import builtins
import shutil
import sys
import types
from pathlib import Path

import pytest

from deixon_engine.index import patterns as patterns_mod
from deixon_engine.index.patterns import KINDS, PROPERTY, Pattern, bug_patterns
from deixon_engine.index.python import build_index

FIX = Path(__file__).resolve().parent / "fixtures" / "patterns" / "basic"
SRC = Path(patterns_mod.__file__)

EXPECTED = {
    ("wait-without-predicate-loop", "pat.waits.Result.bad_factory_wait"),
    ("wait-without-predicate-loop", "pat.waits.Direct.bad_plain_wait"),
    ("wait-without-predicate-loop", "pat.waits.Direct.bad_helper_made_wait"),
    ("wait-without-predicate-loop", "pat.waits.bad_local_wait"),
    ("late-binding-closure-in-loop", "pat.closures.Async.bad_set"),
    ("late-binding-closure-in-loop", "pat.closures.bad_nested_def"),
    ("late-binding-closure-in-loop", "pat.closures.bad_stored"),
    ("late-binding-closure-in-loop", "pat.boom.bad_closure"),
    ("create-without-cleanup", "pat.cleanup.Queue.bad_take"),
    ("create-without-cleanup", "pat.cleanup.bad_early_return"),
    ("create-without-cleanup", "pat.cleanup.bad_open_swallow"),
    ("create-without-cleanup", "pat.cleanup.bad_handler_misses"),
    ("create-without-cleanup", "pat.scopes.bad_scope_kept"),
    ("create-without-cleanup", "pat.scopes.bad_remote_scope"),
    ("create-without-cleanup", "pat.scopes.bad_close_not_called"),
    ("create-without-cleanup", "pat.scopes.bad_del_only"),
    ("create-without-cleanup", "pat.scopes.bad_partial_scope"),
    ("create-without-cleanup", "pat.scopes.bad_early_exit_scope"),
    ("create-without-cleanup", "pat.scopes.bad_rebound_before_use"),
    ("create-without-cleanup", "pat.scopes.bad_continue_skip_scope"),
    ("create-without-cleanup", "pat.scopes.bad_break_skip_scope"),
    ("lock-order-cycle", "pat.lockorder.Bank.bad_transfer"),
    ("callback-under-lock", "pat.callbacks.Emitter.bad_emit"),
    ("callback-under-lock", "pat.callbacks.Emitter._notify_close"),
    ("callback-under-lock", "pat.callbacks.Emitter.bad_with_param"),
    ("join-own-thread", "pat.joins.Loop.bad_stop"),
    ("join-own-thread", "pat.joins.Loop.bad_guarded_stop"),
    ("join-own-thread", "pat.joins.Worker.bad_join"),
    ("join-own-thread", "pat.joins.Registered.bad_stop"),
    ("callback-under-lock", "pat.callbacks.Guarded._fire"),
    ("process-global-state", "pat.globalstate._encode"),
    ("process-global-state", "pat.globalstate.Pool.bad_configure"),
    ("process-global-state", "pat.globalstate.Pool.bad_quiet"),
    ("process-global-state", "pat.globalstate.Spawner._work"),
    ("process-global-state", "pat.globalstate.Batch._one"),
    ("blocking-under-lock", "pat.blocking.Dispatcher.bad_dispatch_loop"),
    ("blocking-under-lock", "pat.blocking.Poller._pause"),
    ("blocking-under-lock", "pat.blocking.Pipeline.bad_consume"),
    ("blocking-under-lock", "pat.blocking.Gate.bad_wait_ready"),
    ("blocking-under-lock", "pat.blocking.Reader.bad_read"),
    ("blocking-under-lock", "pat.blocking.Reader.bad_recv"),
    ("blocking-under-lock", "pat.blocking.Reader.bad_select"),
    ("stop-without-join", "pat.stops.Emitter.bad_stop"),
    ("stop-without-join", "pat.stops.Hub.bad_shutdown"),
    ("stop-without-join", "pat.stops.Service.bad_close"),
    ("stop-without-join", "pat.stops.Relay.bad_stop"),
    ("sync-lock-across-await", "pat.asyncwait.Sink.bad_flush"),
    ("sync-lock-across-await", "pat.asyncwait.Sink.bad_complete"),
    ("sync-lock-across-await", "pat.asyncwait.Sink.bad_acquire"),
    ("sync-lock-across-await", "pat.asyncwait.Completer.__await__"),
    ("sync-lock-across-await", "pat.asyncwait.bad_untyped"),
    ("thread-local-across-await", "pat.asyncwait.Sink.bad_complete"),
    ("thread-local-across-await", "pat.asyncwait.Sink.bad_mark"),
    ("conditional-store-unconditional-read", "pat.attrinits.Stepper.bad_motor_enable"),
    ("conditional-store-unconditional-read", "pat.attrinits.Fallback.bad_use"),
    ("conditional-store-unconditional-read", "pat.attrinits.Collector.bad_last"),
    ("conditional-store-unconditional-read", "pat.attrinits.EarlyBreak.bad_first"),
    ("conditional-store-unconditional-read", "pat.attrinits.ElseSkips.bad_pick"),
    ("conditional-store-unconditional-read", "pat.attrinits.SiblingStore.bad_choice"),
    ("conditional-store-unconditional-read", "pat.attrinits.NestedBreak.bad_cell"),
    ("conditional-store-unconditional-read", "pat.typedstores.Conn.bad_read"),
    ("conditional-store-unconditional-read", "pat.typedstores.Annotated.bad_conn"),
    ("conditional-store-unconditional-read", "pat.typedstores.Node.bad_state"),
    ("conditional-store-unconditional-read", "pat.typedstores.Cache.bad_slot"),
    ("conditional-store-unconditional-read", "pat.typedstores.EarlyReturnHelper.bad_slot"),
    ("conditional-store-unconditional-read", "pat.typedstores.FastChild.bad_slug"),
    ("conditional-store-unconditional-read", "pat.typedstores.HelperRaises.bad_slot"),
    ("conditional-store-unconditional-read", "pat.typedstores.OwnInit.bad_conn"),
    ("conditional-store-unconditional-read", "pat.typedstores.BranchSuper.bad_conn"),
    ("conditional-store-unconditional-read", "pat.typedstores.ConditionalBeforeSuper.bad_token"),
    ("conditional-store-unconditional-read", "pat.typedstores.ReturnBeforeSuper.bad_return_route"),
    ("restore-skipped-on-error", "pat.saverestore.Calibrator.bad_handler_returns"),
    ("restore-skipped-on-error", "pat.saverestore.Calibrator.bad_swallow"),
    ("restore-skipped-on-error", "pat.saverestore.Calibrator.bad_early_return"),
    ("restore-skipped-on-error", "pat.saverestore.Calibrator.bad_save_in_try"),
    ("terminate-under-guard", "pat.guards.Pool.bad_stop"),
    ("blocking-under-guard", "pat.guards.Pool.bad_push"),
    ("blocking-under-guard", "pat.guards.Pool.bad_sleep"),
    ("blocking-under-guard", "pat.guards.PPool.bad_push"),
    ("blocking-under-guard", "pat.guards.Pool.bad_pipe"),
    ("blocking-under-guard", "pat.guards.Pool.bad_via"),
    ("blocking-under-guard", "pat.guards.p_loop"),
    ("discarded-task", "pat.tasks.Conn.bad_loop_method"),
    ("discarded-task", "pat.tasks.Conn.bad_nested_cancel"),
    ("discarded-task", "pat.tasks.Conn.bad_module"),
    ("discarded-task", "pat.tasks.Conn.bad_imported_name"),
    ("discarded-task", "pat.tasks.Conn.bad_ensure"),
    ("db-read-modify-write", "pat.dbrows.bad_withdraw"),         # ORM pattern
    ("sql-shared-write", "pat.dbrows.bad_withdraw"),            # same bug via raw-SQL sharing
    ("sql-shared-write", "pat.sqlqueue.reclaim_job"),           # raw-SQL lease, shared column
    ("sql-shared-write", "pat.sqlqueue.fail_job"),
    ("reentrant-protocol-mutates-shared-resource", "pat.reentrant.BadLoader.__iter__"),
}

#: One positive and one negative fixture per kind: the pair the positive's detector must distinguish.
FIXTURE_PAIRS = {
    "wait-without-predicate-loop": ("pat.waits.Result.bad_factory_wait", "pat.waits.Result.good_factory_wait"),
    "late-binding-closure-in-loop": ("pat.closures.Async.bad_set", "pat.closures.Async.good_set_partial"),
    "create-without-cleanup": ("pat.cleanup.Queue.bad_take", "pat.cleanup.Queue.good_take"),
    "lock-order-cycle": ("pat.lockorder.Bank.bad_transfer", "pat.lockorder.Ordered.good_one"),
    "callback-under-lock": ("pat.callbacks.Emitter.bad_emit", "pat.callbacks.Emitter.good_emit"),
    "join-own-thread": ("pat.joins.Loop.bad_stop", "pat.joins.Loop.good_guarded_stop"),
    "process-global-state": ("pat.globalstate._encode", "pat.globalstate.Plain.good_setlocale"),
    "blocking-under-lock": ("pat.blocking.Dispatcher.bad_dispatch_loop",
                            "pat.blocking.Dispatcher.good_get_outside"),
    "stop-without-join": ("pat.stops.Emitter.bad_stop", "pat.stops.Emitter.good_stop_joined"),
    "sync-lock-across-await": ("pat.asyncwait.Sink.bad_flush", "pat.asyncwait.Sink.good_released"),
    "thread-local-across-await": ("pat.asyncwait.Sink.bad_mark", "pat.asyncwait.Sink.good_flag_before"),
    "conditional-store-unconditional-read": ("pat.attrinits.Stepper.bad_motor_enable",
                                              "pat.attrinits.Stepper.good_caught"),
    "restore-skipped-on-error": ("pat.saverestore.Calibrator.bad_handler_returns",
                                 "pat.saverestore.Calibrator.good_finally"),
    "terminate-under-guard": ("pat.guards.Pool.bad_stop", "pat.guards.Pool.good_stop"),
    "blocking-under-guard": ("pat.guards.Pool.bad_push", "pat.guards.Pool.good_bare"),
    "discarded-task": ("pat.tasks.Conn.bad_nested_cancel", "pat.tasks.Conn.good_kept"),
    "db-read-modify-write": ("pat.dbrows.bad_withdraw", "pat.dbrows.good_locked"),
    "sql-shared-write": ("pat.sqlqueue.reclaim_job", "pat.sqlqueue.fetch_job"),
    "reentrant-protocol-mutates-shared-resource": ("pat.reentrant.BadLoader.__iter__",
                                                   "pat.reentrant.GoodLoader.__iter__"),
}

FIXTURE_ROW = "fixture-pair-reduced-to-one"
FIXTURE_PAIR_FILE = "pat/waits.py"
FIXTURE_PAIR_OLD = (
    "    def good_factory_wait(self, timeout=None):\n"
    "        with self._cond:\n"
    "            while not self._ready:\n"
    "                self._cond.wait(timeout)\n"
    "        return self._ready\n")


def check_fixture_pairs(found, index) -> None:
    """Every kind's positive fires and its negative fixture is present and quiet."""
    hits = {(p.kind, p.function) for p in found}
    names = set(index.symbols)
    for kind, (positive, negative) in sorted(FIXTURE_PAIRS.items()):
        assert (kind, positive) in EXPECTED, f"{kind}: positive {positive} is not in EXPECTED"
        assert (kind, positive) in hits, f"{kind}: positive fixture {positive} did not fire"
        assert negative in names, f"{kind}: negative fixture {negative} is absent from the tree"
        assert (kind, negative) not in hits, f"{kind}: negative fixture {negative} fired"


def failures(found: list[Pattern]) -> list[str]:
    """What is wrong with a run over the fixtures: a missing positive, or any extra finding (every
    ``good_*`` function and every negative is quiet)."""
    got = {(p.kind, p.function) for p in found}
    return [f"missing {x}" for x in sorted(EXPECTED - got)] + [f"extra {x}" for x in sorted(got - EXPECTED)]


@pytest.fixture(scope="module")
def index():
    return build_index(FIX)


@pytest.fixture(scope="module")
def found(index):
    return bug_patterns(index)


def by(found, kind, function):
    return [p for p in found if p.kind == kind and p.function == function]


def line_of(module: str, needle: str) -> int:
    text = (FIX / "pat" / f"{module}.py").read_text()
    return next(i for i, l in enumerate(text.splitlines(), 1) if needle in l)


# ----------------------------------------------------------------------------- the whole run

def test_exactly_the_positives(found):
    assert failures(found) == []


def test_fields_are_well_formed(found):
    for p in found:
        assert p.kind in KINDS and p.property == PROPERTY[p.kind]
        assert p.file.startswith("pat/") and p.file.endswith(".py") and p.line > 0
        assert p.evidence and p.evidence.endswith(".") and "\n" not in p.evidence


def test_every_kind_has_a_positive(found):
    assert {p.kind for p in found} == set(KINDS)


def test_every_kind_has_a_positive_and_a_negative_fixture(found, index):
    check_fixture_pairs(found, index)


# ----------------------------------------------------------------------------- per kind

def test_wait_without_loop(found):
    [p] = by(found, "wait-without-predicate-loop", "pat.waits.Result.bad_factory_wait")
    assert p.line == line_of("waits", "self._cond.wait(timeout)")
    assert p.state == "pat.waits.Result._cond"
    assert "condition_factory" in p.evidence and "threading.Condition" in p.evidence
    quiet = {"good_factory_wait", "good_while_wait", "good_wait_for", "good_event_wait", "good_not_a_condition"}
    assert not [p for p in found if p.function.rsplit(".", 1)[-1] in quiet]


def test_late_binding_closure(found):
    [p] = by(found, "late-binding-closure-in-loop", "pat.closures.Async.bad_set")
    assert p.line == line_of("closures", "self._queue.put(lambda: callback(self))")
    assert p.state == "pat.closures.Async._callbacks"
    assert "`callback`" in p.evidence and "self._queue.put" in p.evidence
    quiet = {"good_set_partial", "good_set_default", "good_called_now", "good_sorted_key", "good_returned",
             "good_no_loop_name"}
    assert not [p for p in found if p.function.rsplit(".", 1)[-1] in quiet]


def test_create_without_cleanup(found):
    [p] = by(found, "create-without-cleanup", "pat.cleanup.Queue.bad_take")
    assert p.line == line_of("cleanup", "except (NoNodeError, NodeExistsError):") + 1   # the return
    assert p.state == "pat.cleanup.Queue._lock_path"
    assert "self.client.delete" in p.evidence
    [q] = by(found, "create-without-cleanup", "pat.cleanup.bad_early_return")
    assert q.line == line_of("cleanup", "if not work:") + 1
    quiet = {"good_take", "good_create_only", "good_finally", "good_with", "good_every_exit", "good_nonblocking",
             "good_unpaired", "release", "good_unrelated_delete", "purge",
             "good_closed_before_return", "good_handler_closes"}
    assert not [p for p in found if p.function.rsplit(".", 1)[-1] in quiet]


def test_create_without_cleanup_reads_the_handler_that_covers_a_raise(found):
    """A raise inside a ``try`` whose handler catches it and closes
    the resource is cleaned up; a raise of a class the releasing handler does not catch is still a finding, and
    the evidence names what the handler catches."""
    assert not by(found, "create-without-cleanup", "pat.cleanup.good_handler_closes")
    [p] = by(found, "create-without-cleanup", "pat.cleanup.bad_handler_misses")
    assert p.line == line_of("cleanup", 'raise ValueError("bad contents")')
    assert "catches only `DeviceError`" in p.evidence and "`ValueError` is not among them" in p.evidence


def test_lock_order_cycle(found):
    [p] = [p for p in found if p.kind == "lock-order-cycle"]
    assert p.state == "pat.lockorder.Bank._accounts_lock"
    assert "_touch_accounts" in p.evidence and "pat.lockorder.Bank._audit_lock" in p.evidence
    assert not [p for p in found if ".Ordered." in p.function]
    # pat/trylock.py: two cycles that close only through acquire(False) / acquire(blocking=False)
    assert not [p for p in found if ".Pipe." in p.function or "trylock" in p.file]


def test_non_blocking_acquisitions_are_recognised():
    from deixon_engine.index.patterns import _non_blocking
    call = lambda src: ast.parse(src).body[0].value  # noqa: E731
    assert _non_blocking(call("l.acquire(False)")) and _non_blocking(call("l.acquire(0)"))
    assert _non_blocking(call("l.acquire(blocking=False)"))
    assert not _non_blocking(call("l.acquire()")) and not _non_blocking(call("l.acquire(True, 5)"))
    assert not _non_blocking(call("l.acquire(timeout=1)")) and not _non_blocking(call("l.acquire(None)"))
    # a mark from the concurrency layer wins
    assert _non_blocking(call("l.acquire()"), ("acquire", ["L"], True))
    assert not _non_blocking(call("l.acquire(False)"), ("acquire", ["L"], {"try": False}))


def test_join_own_thread(found):
    [p] = by(found, "join-own-thread", "pat.joins.Loop.bad_stop")
    assert p.line == line_of("joins", "        self._thread.join()") and p.state == "pat.joins.Loop._thread"
    assert "pat.joins.Loop._dispatch" in p.evidence and "`cb(self)`" in p.evidence     # the user callback
    assert "pat/joins.py:" + str(line_of("joins", "self._thread = threading.Thread(target=self._main)")) in p.evidence
    assert "trigger unconfirmed" in p.evidence and "no registrations" in p.evidence
    [q] = by(found, "join-own-thread", "pat.joins.Worker.bad_join")
    assert "pat.joins.Worker._loop" in q.evidence and "pat.joins.Worker._shutdown" in q.evidence   # the path
    [i] = by(found, "join-own-thread", "pat.joins.Registered.bad_stop")
    assert "trigger unconfirmed" in i.evidence
    assert "via pat.joins.Registered.on_event: 1 registration audited" in i.evidence
    [g] = by(found, "join-own-thread", "pat.joins.Loop.bad_guarded_stop")
    assert g.line == line_of("joins", "if threading.current_thread() is not self._thread:")
    assert "skips the cleanup" in g.evidence and "`_thread`" in g.evidence
    quiet = {"good_guarded_stop", "good_wait", "_main", "_dispatch", "start", "go", "begin"}
    assert not [p for p in found if p.kind == "join-own-thread" and p.function.rsplit(".", 1)[-1] in quiet]


def test_join_trigger_audits_installed_callbacks(tmp_path):
    from deixon_engine.index.concurrency import _Analysis
    (tmp_path / "tj.py").write_text(
        "class Svc:\n"
        "    def __init__(self):\n"
        "        self.handlers = {}\n"
        "    def on_event(self, name, func):\n"
        "        self.handlers[name] = func\n"
        "    def setup(self):\n"
        '        self.on_event("ev", self._stopper)\n'
        "        self.on_event(\"log\", self._logger)\n"
        "    def _stopper(self):\n"
        "        self.stop()\n"
        "    def _logger(self):\n"
        "        pass\n"
        "    def stop(self):\n"
        "        pass\n")
    d = patterns_mod._Detectors(_Analysis(build_index(tmp_path)))
    cb, path = d.join_trigger("tj.Svc.handlers", "tj.Svc.stop")
    assert cb == "tj.Svc._stopper" and path.startswith("tj.Svc._stopper:") and path.endswith(" -> tj.Svc.stop")
    assert d.join_trigger("tj.Svc.handlers", "tj.Svc.setup") == (
        None, 2, 0, 0, ["tj.Svc.on_event"])
    assert d.join_trigger("", "tj.Svc.stop") is None
    assert d.join_trigger("tj.Svc.no_such_store", "tj.Svc.stop") is None


def test_blocking_under_lock(found):
    [p] = by(found, "blocking-under-lock", "pat.blocking.Dispatcher.bad_dispatch_loop")
    assert p.line == line_of("blocking", "event = self._queue.get()") and p.state == "pat.blocking.Dispatcher._lock"
    assert "parks on a queue" in p.evidence and "caller" in p.evidence
    # held on entry: the sleep is in a helper the thread calls under the lock
    [q] = by(found, "blocking-under-lock", "pat.blocking.Poller._pause")
    assert "held on entry in thread:pat.blocking.Poller._run" in q.evidence
    # a wait on one condition while holding another lock; the other context is a thread
    [c] = by(found, "blocking-under-lock", "pat.blocking.Pipeline.bad_consume")
    assert c.state == "pat.blocking.Pipeline._lock" and "parks on a Condition" in c.evidence
    [g] = by(found, "blocking-under-lock", "pat.blocking.Gate.bad_wait_ready")
    assert "pat.blocking.Gate._open" in g.evidence and "thread:pat.blocking.Gate._open" in g.evidence
    quiet = {"good_get_outside", "good_nowait", "good_timeout_zero", "good_sleep_zero", "good_same_condition",
             "good_condition_over_the_lock", "good_wait_unlocked", "good_only_callers", "schedule", "push",
             "good_same_path"}
    assert not [p for p in found if p.kind == "blocking-under-lock" and p.function.rsplit(".", 1)[-1] in quiet]


def test_stop_without_join(found):
    [e] = by(found, "stop-without-join", "pat.stops.Emitter.bad_stop")
    assert e.line == line_of("stops", "        self._stopped.set()") and e.state == "pat.stops.Emitter._source"
    assert "calls `_source.close()`" in e.evidence and "pat.stops.Emitter.run" in e.evidence
    [h] = by(found, "stop-without-join", "pat.stops.Hub.bad_shutdown")
    assert "`w.stop()`" in h.evidence and "clears `handlers`" in h.evidence and h.state == "pat.stops.Hub.handlers"
    # the teardown is in the caller of the stop: reported there, at the call
    [s] = by(found, "stop-without-join", "pat.stops.Service.bad_close")
    assert s.line == line_of("stops", "        self._signal()") and "pat.stops.Service._signal signals" in s.evidence
    assert "sets `_conn` to None" in s.evidence
    # a join of another thread (the helper) is not a join of the signalled pump
    [r] = by(found, "stop-without-join", "pat.stops.Relay.bad_stop")
    assert "sets `_sink` to None" in r.evidence and "pat.stops.Relay._pump" in r.evidence
    quiet = {"good_stop_joined", "good_stop_signal_only", "good_teardown_before_signal", "good_shutdown",
             "good_unused_state", "good_close", "good_locked_teardown", "stop", "_signal", "run"}
    assert not [p for p in found if p.kind == "stop-without-join" and p.function.rsplit(".", 1)[-1] in quiet]


def test_callback_under_lock(found):
    [p] = by(found, "callback-under-lock", "pat.callbacks.Emitter.bad_emit")
    assert p.state == "pat.callbacks.Emitter._listeners" and "add_listener" in p.evidence
    [q] = by(found, "callback-under-lock", "pat.callbacks.Emitter._notify_close")
    assert "pat.callbacks.Emitter._lock" in q.evidence          # held on entry, from bad_close
    quiet = {"good_emit", "good_param_after", "good_own_method", "_helper", "add_listener", "good_project_callable"}
    assert not [p for p in found if p.function.rsplit(".", 1)[-1] in quiet]
    # a function passed to a receiver that queues it (a hand-off) does not run under the lock held at the site
    assert not [p for p in found if ".Resolver." in p.function or ".Loop." in p.function and "callbacks" in p.file]
    assert not [p for p in found if ".Watcher." in p.function]      # forwarded on, never called by the receiver
    # a receiver that calls its parameter at once does: the passed function runs under the caller's lock
    [g] = by(found, "callback-under-lock", "pat.callbacks.Guarded._fire")
    assert "pat.callbacks.Guarded._lock" in g.evidence


def test_callback_under_lock_uses_hand_off_edges_from_the_facts(index, monkeypatch):
    """An edge the concurrency layer marks as a hand-off carries no lock, whatever its receiver does."""
    d = patterns_mod._Detectors(patterns_mod._Analysis(index))
    guarded = d.e.fns["pat.callbacks.Guarded.change"]
    guarded.calls = [(t, line, held, "handoff:" + status if status.startswith("arg:") else status, text, span)
                     for t, line, held, status, text, span in guarded.calls]
    assert not [p for p in d.callbacks_under_lock() if p.function == "pat.callbacks.Guarded._fire"]


def test_process_global_state(found):
    sites = by(found, "process-global-state", "pat.globalstate._encode")
    assert [p.line for p in sites] == [line_of("globalstate", "with warnings.catch_warnings():"),
                                       line_of("globalstate", 'warnings.simplefilter("ignore")')]
    assert "thread:pat.globalstate.Publisher._send_loop" in sites[0].evidence and "caller" in sites[0].evidence
    assert sites[0].property == "mutual exclusion" and sites[0].state == ""
    conf = by(found, "process-global-state", "pat.globalstate.Pool.bad_configure")
    assert {p.line for p in conf} == {line_of("globalstate", "locale.setlocale(locale.LC_ALL, \"C\")"),
                                      line_of("globalstate", 'os.environ["POOL_MODE"] = "fast"')}
    assert all("thread-safety intent" in p.evidence and "multiple threads" in p.evidence for p in conf)
    [q] = by(found, "process-global-state", "pat.globalstate.Pool.bad_quiet")      # imported by name
    assert "catch_warnings()" in q.evidence
    [s] = by(found, "process-global-state", "pat.globalstate.Spawner._work")
    assert "ValueError" in s.evidence and s.line == line_of("globalstate", "signal.signal(signal.SIGTERM")
    [b] = by(found, "process-global-state", "pat.globalstate.Batch._one")     # one executor, several workers
    assert "pool:" in b.evidence and "two of its tasks at once" in b.evidence
    quiet = {"good_setlocale", "good_chdir", "good_main_signal", "good_local_name", "publish", "_send_loop"}
    assert not [p for p in found if p.kind == "process-global-state" and p.function.rsplit(".", 1)[-1] in quiet]
    assert not [p for p in found if ".Serial." in p.function]                 # max_workers=1: one at a time


def test_thread_safety_intent_and_claims(index):
    from deixon_engine.index.patterns import claims_thread_safety, intent_of, thread_safety_intent
    an = patterns_mod._Analysis(index)
    intent = thread_safety_intent(an)
    assert "multiple threads" in intent["pat.globalstate.Pool"]
    assert "pat.globalstate.Plain" not in intent                 # "Not thread-safe." is not a claim
    assert "threading.Lock" in intent["pat.callbacks.Emitter"] and "threading.Thread" in intent["pat.globalstate.Spawner"]
    assert "takes pat.lockorder" in intent["pat.lockorder.Bank"] or "Lock" in intent["pat.lockorder.Bank"]
    assert "threading.Lock" in intent_of(an.e, "pat.callbacks.Resolver", intent)
    assert claims_thread_safety("This class is thread-safe.") and claims_thread_safety("Call it from any thread.")
    assert not claims_thread_safety("Connections are not thread-safe.")
    assert not claims_thread_safety("It isn't safe to share across threads; not threadsafe.")


# ----------------------------------------------------------------------------- strictly static

def test_never_imports_the_analysed_code(index, monkeypatch):
    real = builtins.__import__

    def guard(name, *a, **k):
        if name == "pat" or name.startswith("pat."):
            raise AssertionError(f"the detectors imported {name}")
        return real(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", guard)
    found = bug_patterns(index)
    assert not [m for m in sys.modules if m == "pat" or m.startswith("pat.")]
    # boom.py raises on import, and it was still read: its closure is reported
    assert by(found, "late-binding-closure-in-loop", "pat.boom.bad_closure")


def test_conditional_store_unconditional_read(found):
    [p] = by(found, "conditional-store-unconditional-read", "pat.attrinits.Stepper.bad_motor_enable")
    assert p.line == line_of("attrinits", "if self.mcu_enable is not None:")
    assert p.state == "pat.attrinits.Stepper.mcu_enable"
    assert "`__init__`" in p.evidence and "AttributeError" in p.evidence
    [q] = by(found, "conditional-store-unconditional-read", "pat.attrinits.Fallback.bad_use")
    assert q.state == "pat.attrinits.Fallback.conn"
    [r] = by(found, "conditional-store-unconditional-read", "pat.attrinits.Collector.bad_last")
    assert r.state == "pat.attrinits.Collector.last"
    quiet = {"good_caught", "good_read"}
    assert not [p for p in found if p.function.rsplit(".", 1)[-1] in quiet]


def test_loop_else_settles_the_store(found):
    """A loop whose ``else`` stores the attribute and whose every break follows a store of it."""
    cs = {p.function for p in found if p.kind == "conditional-store-unconditional-read"}
    for good in ("Lookup.good_phases", "WhileLookup.good_found", "NoBreak.good_seen", "NestedGood.good_row"):
        assert f"pat.attrinits.{good}" not in cs, good
    for bad in ("EarlyBreak.bad_first", "ElseSkips.bad_pick", "SiblingStore.bad_choice", "NestedBreak.bad_cell"):
        assert f"pat.attrinits.{bad}" in cs, bad


def test_a_base_class_store_refutes_the_conditional_store(found):
    """``BasePool.__init__`` stores ``_open_implicit`` unconditionally and the subclass only overrides it under
    a condition, so the read cannot raise. A check that reads one ``__init__`` on its own reports the read."""
    assert not by(found, "conditional-store-unconditional-read", "pat.typedstores.Pool.good_open_mode")


def test_a_sibling_branch_store_through_a_helper_refutes_the_conditional_store(found):
    """``_own_state`` set in ``clear()``: the ``if`` branch stores it, the ``else`` branch calls the helper
    that stores it, and the analyzer followed neither the branch nor the call."""
    assert not by(found, "conditional-store-unconditional-read", "pat.typedstores.Registry.good_state")


def test_a_class_attribute_refutes_the_conditional_store(found):
    """``_re_format`` is a class attribute of the type; the ``if`` in ``__init__`` only overrides it. An
    attribute the class body defines is found on every instance whose dict has none."""
    assert not by(found, "conditional-store-unconditional-read", "pat.typedstores.TimestampLoader.good_format")


def test_a_scope_that_frees_what_is_registered_on_it_releases_it(found):
    """``with DefaultSelector() as sel:`` closes the selector on every exit path, the early ``return`` out of the
    body included, so no registration survives it; the pairing ``unregister`` is the fd-change path. A project
    class whose ``close`` calls the pairing release is the same case. An object whose end frees *something else*
    -- a session whose ``close`` does not undo a ``put`` -- is not that release: its skipped ``delete`` stands."""
    assert not by(found, "create-without-cleanup", "pat.scopes.good_scope_managed")
    assert not by(found, "create-without-cleanup", "pat.scopes.good_project_scope")
    [p] = by(found, "create-without-cleanup", "pat.scopes.bad_scope_kept")
    assert p.line == line_of("scopes", "    if not sel.select(timeout):") + 1
    assert "sel.register" in p.evidence and "leaves before that release" in p.evidence
    for shape in ("pat.scopes.bad_remote_scope", "pat.scopes.bad_close_not_called", "pat.scopes.bad_del_only"):
        got = by(found, "create-without-cleanup", shape)
        assert len(got) == 1, (shape, got)
    assert "s.put" in by(found, "create-without-cleanup", "pat.scopes.bad_remote_scope")[0].evidence


def test_a_scope_that_frees_on_only_some_exit_paths_is_not_a_release(found):
    """A scope releases on every exit path or it is not a release-by-scope. ``PartialScope.__exit__`` releases
    under an ``if`` and ``EarlyReturnScope.__exit__`` returns before it on the exception path: the path they walk
    past leaves the registration behind, so the skipped ``unregister`` in the body is a finding. Both branches of
    an ``if`` reaching the release skip nothing, and ``good_branching_scope`` stays clean."""
    for shape in ("pat.scopes.bad_partial_scope", "pat.scopes.bad_early_exit_scope"):
        got = by(found, "create-without-cleanup", shape)
        assert len(got) == 1, (shape, got)
        assert "leaves before that release" in got[0].evidence
    assert not by(found, "create-without-cleanup", "pat.scopes.good_branching_scope")


def test_a_loop_that_jumps_past_the_release_is_not_that_release(found):
    """A release loop frees whatever is registered whenever it runs at all, but a ``break``/``continue`` written
    ahead of the release in the loop's body leaves the turn before the release runs: that turn frees nothing, so
    the scope is the partially-releasing kind and the skipped ``unregister`` in the body is a finding. A loop
    with no jump in it is still the release (``good_unconditional_loop_scope``, and ``Watched.close`` behind
    ``good_project_scope``)."""
    for shape in ("pat.scopes.bad_continue_skip_scope", "pat.scopes.bad_break_skip_scope"):
        got = by(found, "create-without-cleanup", shape)
        assert len(got) == 1, (shape, got)
        assert "w.unregister" in got[0].evidence and "leaves before that release" in got[0].evidence
    for shape in ("pat.scopes.good_unconditional_loop_scope", "pat.scopes.good_project_scope"):
        assert not by(found, "create-without-cleanup", shape), shape


def test_a_jump_of_a_nested_loop_is_not_a_skip_of_the_release(found):
    """The skip is the jump that leaves the loop holding the release. A ``break``/``continue`` of a loop nested
    ahead of the release leaves that inner loop only, and the turn carries on to the release: the scope frees every
    registration on every exit path, so the skipped ``unregister`` in the body is clean. (The review of the fix that
    counted every jump found it over-firing here: the nested inner ``continue`` reported the clean scope.) A jump
    written after the release is no skip either: no turn leaves before the release runs."""
    for shape in ("pat.scopes.good_nested_loop_continue_scope", "pat.scopes.good_nested_loop_break_scope",
                  "pat.scopes.good_jump_after_release_scope"):
        got = by(found, "create-without-cleanup", shape)
        assert not got, (shape, [p.evidence for p in got])


def test_the_scope_owns_an_object_and_not_a_name(found):
    """The ``with`` binds an object; the receiver is read as that binding, not as its text. ``w = other`` before
    the registration makes it one the scope does not own, so the skipped release is a finding; the same name
    rebound after its last use changes nothing, and ``sc = w`` is still the scope's own object."""
    got = by(found, "create-without-cleanup", "pat.scopes.bad_rebound_before_use")
    assert len(got) == 1, got
    assert "w.register" in got[0].evidence and "leaves before that release" in got[0].evidence
    for shape in ("pat.scopes.good_rebinding_after_use", "pat.scopes.good_alias_of_the_scope"):
        assert not by(found, "create-without-cleanup", shape), shape


def test_only_an_init_the_construction_runs_refutes_the_conditional_store(found):
    """A base ``__init__``'s unconditional store refutes the subclass's conditional one only when building the
    subclass runs it. ``OwnInit`` never calls it and ``BranchSuper`` calls it on one branch: the attribute is
    unset on the objects their readers are called on, so the read is reported. ``ChainSuper`` calls it on every
    path, and its read is quiet."""
    for shape in ("pat.typedstores.OwnInit.bad_conn", "pat.typedstores.BranchSuper.bad_conn"):
        got = by(found, "conditional-store-unconditional-read", shape)
        assert len(got) == 1, (shape, got)
        assert "AttributeError" in got[0].evidence
    assert not by(found, "conditional-store-unconditional-read", "pat.typedstores.ChainSuper.good_conn")


def test_a_conditional_before_super_does_not_hide_the_base_store(found):
    """A conditional before ``super().__init__()`` (including a nested validation raise, a loop and a ``try``)
    does not hide the base store that runs on every instance; but a returning branch before the call leaves a
    live instance without it, and a base that never stores the field still leaves the read raising."""
    for good in ("GuardedBeforeSuper.good_route", "LoopedBeforeSuper.good_loop_route"):
        assert not by(found, "conditional-store-unconditional-read", f"pat.typedstores.{good}"), good
    for bad in ("ConditionalBeforeSuper.bad_token", "ReturnBeforeSuper.bad_return_route"):
        got = by(found, "conditional-store-unconditional-read", f"pat.typedstores.{bad}")
        assert len(got) == 1, (bad, got)
        assert "AttributeError" in got[0].evidence


def test_a_helper_that_calls_itself_in_a_branch_terminates(found):
    """The review of this fix found the mutual recursion unbounded (_helper_stores -> _conditional_store ->
    _branch_stores -> _helper_stores, with the depth reset at each turn): a method that calls itself in a branch
    ran it forever, and the whole Python pattern pass with it. The set of functions already followed bounds it,
    and the store stays conditional because nothing guarantees it."""
    [p] = by(found, "conditional-store-unconditional-read", "pat.typedstores.Conn.bad_read")


def test_a_bare_annotation_is_not_a_class_attribute(found):
    """``_conn: object`` in a class body defines nothing: a conditional store in ``__init__`` still leaves the
    read raising."""
    [p] = by(found, "conditional-store-unconditional-read", "pat.typedstores.Annotated.bad_conn")


def test_a_helper_settles_the_store_only_when_the_call_always_runs(found):
    """A helper that calls the storing method under an ``if`` does not settle the store: the read is still
    reported. (The review of the first version of this fix found the recursion following every self-call.)"""
    assert len(by(found, "conditional-store-unconditional-read", "pat.typedstores.Cache.bad_slot")) == 1
    early = by(found, "conditional-store-unconditional-read", "pat.typedstores.EarlyReturnHelper.bad_slot")
    assert len(early) == 1, early            # the helper returns before it calls the storing method


def test_a_store_after_an_early_return_settles_nothing(found):
    """A base ``__init__`` that returns before it stores leaves the attribute unset on that path, so it does not
    refute the subclass's conditional store: the read is still reported."""
    assert len(by(found, "conditional-store-unconditional-read", "pat.typedstores.FastChild.bad_slug")) == 1


def test_a_validation_raise_in_init_is_not_a_skipped_store(found):
    """``if not url: raise ValueError`` and then the store: when the raise fires no instance exists, so the store
    sets the attribute on every object that reaches a reader."""
    assert not by(found, "conditional-store-unconditional-read", "pat.typedstores.Validated.good_conn")


def test_a_helper_that_raises_before_it_stores_settles_nothing(found):
    """A raise in a helper leaves the object alive, and the store may not have run: the read is reported."""
    assert len(by(found, "conditional-store-unconditional-read", "pat.typedstores.HelperRaises.bad_slot")) == 1


def test_a_store_on_another_object_is_not_a_store_here(found):
    """``else: peer.reset()`` stores the peer's state: the sibling branch stores nothing on this object, so the
    read of this one still raises."""
    [p] = by(found, "conditional-store-unconditional-read", "pat.typedstores.Node.bad_state")


def test_restore_skipped_on_error(found):
    [p] = by(found, "restore-skipped-on-error", "pat.saverestore.Calibrator.bad_handler_returns")
    assert p.line == line_of("saverestore", "return None")
    assert "returns without restoring" in p.evidence
    [q] = by(found, "restore-skipped-on-error", "pat.saverestore.Calibrator.bad_swallow")
    assert "swallows the exception and carries on" in q.evidence
    [r] = by(found, "restore-skipped-on-error", "pat.saverestore.Calibrator.bad_early_return")
    assert r.line == line_of("saverestore", "return False")
    assert "leaves before that restore" in r.evidence
    [s] = by(found, "restore-skipped-on-error", "pat.saverestore.Calibrator.bad_save_in_try")
    assert s.line == line_of("saverestore", "return 0")
    quiet = {"good_finally", "good_handler_restores", "good_reraise", "good_no_try"}
    assert not [p for p in found if p.function.rsplit(".", 1)[-1] in quiet]


def test_terminate_under_guard(found):
    [p] = by(found, "terminate-under-guard", "pat.guards.Pool.bad_stop")
    assert p.line == line_of("guards", "self.p.terminate()")
    assert "shield(...)" in p.evidence and "watcher" in p.evidence and "thread entry" in p.evidence
    assert not by(found, "terminate-under-guard", "pat.guards.Pool.good_stop")


def test_blocking_under_guard(found):
    [p] = by(found, "blocking-under-guard", "pat.guards.Pool.bad_push")
    assert p.line == line_of("guards", "channel.send(item)")
    assert "may park" in p.evidence and "watcher" in p.evidence
    [s] = by(found, "blocking-under-guard", "pat.guards.Pool.bad_sleep")
    assert s.line == line_of("guards", "time.sleep(1)")
    assert "parks on a timer" in s.evidence and "watcher" in s.evidence
    [p2] = by(found, "blocking-under-guard", "pat.guards.PPool.bad_push")
    assert "p_watch" in p2.evidence and "process entry" in p2.evidence
    [p3] = by(found, "blocking-under-guard", "pat.guards.Pool.bad_pipe")
    assert p3.line == line_of("guards", "reader.recv()")
    assert "parks on a pipe" in p3.evidence and "watcher" in p3.evidence
    [p4] = by(found, "blocking-under-guard", "pat.guards.Pool.bad_via")
    assert "which parks in `pat.guards.sleeper`" in p4.evidence and "watcher" in p4.evidence
    [p5] = by(found, "blocking-under-guard", "pat.guards.p_loop")
    assert "several workers run" in p5.evidence and "p_loop" in p5.evidence
    assert not by(found, "blocking-under-guard", "pat.guards.Pool.good_pipe")
    assert not by(found, "blocking-under-guard", "pat.guards.Pool.good_bare")
    assert not by(found, "blocking-under-guard", "pat.guards.Pool.good_sleep")
    assert not by(found, "blocking-under-guard", "pat.guards.TypedPool.good_push")


def test_discarded_task(found):
    [p] = by(found, "discarded-task", "pat.tasks.Conn.bad_nested_cancel")
    assert p.line == line_of("tasks", "self._loop.create_task(cancel())") and p.state == ""
    assert p.property == "ordering" and p.functions == ("pat.tasks.Conn.bad_nested_cancel.cancel",)
    assert "drops it" in p.evidence and "no promised order" in p.evidence
    [q] = by(found, "discarded-task", "pat.tasks.Conn.bad_module")
    assert q.functions == ("pat.tasks.work",)
    assert not [p for p in found if p.function.startswith("pat.tasks.Conn.good_")]


def test_reentrant_protocol_mutates_shared_resource(found):
    [p] = by(found, "reentrant-protocol-mutates-shared-resource", "pat.reentrant.BadLoader.__iter__")
    # the first store in BadLoader.__iter__ (the unguarded reset of the epoch)
    assert p.line == 26
    assert p.state == "pat.reentrant.BadLoader._epoch"
    assert p.property == "exactly-once" and "reentrant protocol method" in p.evidence
    assert not by(found, "reentrant-protocol-mutates-shared-resource", "pat.reentrant.GoodLoader.__iter__")


def test_module_has_no_dynamic_import_or_exec():
    tree = ast.parse(SRC.read_text())
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | \
            {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not names & {"__import__", "import_module", "exec", "eval", "run_path", "spec_from_file_location"}
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | \
               {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert imported <= {"__future__", "ast", "dataclasses", "re", "concurrency", "python",
                           "process_sharing"}


# ----------------------------------------------------------------------------- mutation checks

MUTANTS = {
    # 1. the enclosing-while test: without it, a correct `while not ready: wait()` is reported
    "wait: no while check": (
        "if any(isinstance(a, ast.While) for a in _ancestors(c, par, fn.node)):",
        "if False:"),
    # 1. the condition test: without it, Event.wait and unknown objects are reported
    "wait: any receiver": ("        if not how:\n                    continue\n                keys, _ = self.e.state_keys(c.func.value, fn)",
                           "        if False:\n                    continue\n                keys, _ = self.e.state_keys(c.func.value, fn)"),
    # 2. default-argument binding: without subtracting the closure's parameters, lambda cb=cb is reported
    "closure: parameters not subtracted": ("return loads - params - stores", "return loads - stores"),
    # 2. the escape test: without it, closures called at once or given to sorted() are reported
    "closure: everything escapes": ("        how = self.escapes_def(d, loop, par)\n                if not how:",
                                    "        how = self.escapes_def(d, loop, par) or 'x'\n                if not how:"),
    # 3. later calls in the try: without it, a try holding only the create is reported
    "cleanup: no later-call check": ("            if not later:\n                continue",
                                     "            if False:\n                continue"),
    # 3. the release-on-the-path test: without it, a release before the early return is ignored
    "cleanup: no released-before": ("            if self.released_before(ex, acq, rel_ids, par, fn):",
                                    "            if False:"),
    # 3. the pairing requirement: a release on the same receiver must share an argument, else a delete
    #    of an unrelated path pairs with the create
    "cleanup: receiver alone pairs": (
        'elif subj["recv"] and recv == subj["recv"] and (not mine or not refs or (mine & refs)):',
        'elif subj["recv"] and recv == subj["recv"]:'),
    "lock-order-cycle-detector-removed": (
        "    out = d.waits() + d.closures() + d.cleanup() + d.lock_cycles() + d.callbacks_under_lock() + d.own_joins() \\\n",
        "    out = d.waits() + d.closures() + d.cleanup() + d.callbacks_under_lock() + d.own_joins() \\\n"),
    # 4. interprocedural acquisitions: without the call edges, the Bank cycle disappears
    "lock order: no call edges": ("                if not held or status.startswith((\"arg:\", \"drain:\")):\n                    continue\n                for g in targets:",
                                  "                if True:\n                    continue\n                for g in targets:"),
    # 5. the lock-held test: without it, callbacks called after the release are reported
    "callback: no held check": ("| set(held_at.get(span, frozenset()))",
                                "| set(held_at.get(span, frozenset())) | {'mutant-lock'}"),
    # 5. entry locksets: without them, the helper called under bad_close's lock is missed
    "callback: no entry lockset": ("held = set(entry.get(fn.q, frozenset())) | ", "held = "),
    # 5. project callees: without the resolution check, a stored object of a project class is foreign code
    "callback: project callee counts": ('if res.status == "proj" and res.targets:', "if False:"),
    # 4. try-locks: an acquire(False) edge treated as blocking closes the pat/trylock.py cycles
    "lock order: try-locks block": ("            if val[3]:\n                continue",
                                    "            if False:\n                continue"),
    # 6. reachability: a join reported whatever runs on the thread flags Plain.good_wait
    "join: no reachability": ("                    else:\n                        continue\n                    out.append(self.pat(\n                        \"join-own-thread\"",
                              "                    else:\n                        how = 'x'\n                    out.append(self.pat(\n                        \"join-own-thread\""),
    # 6. the user-callback route: without it, Loop.bad_stop (reached only through a callback) is missed
    "join: no callback route": ("                    elif cb is not None and fn.q in centry:",
                                "                    elif False:"),
    # 6. the same-thread guard: without it, the guarded joins are reported as self-joins
    "join: guard ignored": ("                if not keys or any(any(_inside(c, x) for x in region) for _, region, _ in guarded):",
                            "                if not keys:"),
    # 6. skipped cleanup: without subtracting the thread's own path, good_guarded_stop's shape is reported
    "join: cleanup on both paths": ("set(self.stored_state(region, fn)) - set(self.stored_state(other, fn))",
                                    "set(self.stored_state(region, fn) + self.stored_state(other, fn) + ['x'])"),
    # 3. the release before an early exit at function-body level (the virtualenv false positive)
    # 5. hand-offs: an argument-passing edge that carries the caller's locks flags Resolver._dispatch_result
    "callback: hand-offs carry locks": ("        return not any(self.calls_a_param(r) for r in s[4:].split(\",\") if r)",
                                        "        return False"),
    # 5. a receiver that calls its parameter at once: without the check, Guarded._fire is missed
    "callback: synchronous receivers ignored": (
        "return any(isinstance(c.func, ast.Name) and c.func.id in params for c in _calls(fn.node))",
        "return False"),
    # 7. two contexts: one context (the caller alone) would flag Plain.good_setlocale
    "global: one context suffices": ("                if weight >= 2:", "                if weight >= 1:"),
    # 7. executor workers: an executor counted once misses Batch._one
    "global: pools count once": ('weight = sum(2 if getattr(c, "handoff", "") == "pool"', 'weight = sum(1 if getattr(c, "handoff", "") == "pool"'),
    # 7. the negation test: "Not thread-safe." read as a claim gives Plain intent
    "global: negation ignored": ("if m and not _NEGATION.search(sent[:m.start()]):", "if m:"),
    # 7. resolution through imports: a local object named `warnings` matches by its text
    "global: names by text": ("                en = self.e.ext_name(n.func, fn)\n", "                en = _text(n.func)\n"),
    # 7. signal.signal off the main thread only: without it, the caller's main-thread install is flagged
    "global: signal anywhere": ("off = [(c, p) for c, p in ctxs if c.kind not in _NOT_CONCURRENT_KINDS]",
                                "off = list(ctxs)"),
    # 8. other contexts: without excluding the blocking call's own context, Solo.good_only_callers is reported
    "blocking: own context counts": ("for o, v in takers.get(lock, {}).items() if o != cid}",
                                     "for o, v in takers.get(lock, {}).items()}"),
    # 8. a Condition's wait releases its own lock (and the lock it was built over)
    "blocking: condition releases nothing": ("held = (set(entry[fn.q]) | set(local)) - released",
                                             "held = set(entry[fn.q]) | set(local)"),
    # 8. entry locksets: without them, Poller._pause (blocking in a helper called under the lock) is missed
    "blocking: no entry lockset": ("held = (set(entry[fn.q]) | set(local)) - released",
                                   "held = set(local) - released"),
    # 8. a zero wait does not park: without the check, good_timeout_zero and good_sleep_zero are reported
    "blocking: zero waits park": ("            if c is not None and self.zero_wait(c, b[\"op\"]):",
                                  "            if False:"),
    # 9. joins: without the join check, good_stop_joined and good_close are reported
    "stop: joins ignored": ("    def joins_in(self, q: str, threads, after: int = -1) -> bool:\n",
                            "    def joins_in(self, q: str, threads, after: int = -1) -> bool:\n        return False\n"),
    # 9. a join of another thread is not a join of the signalled one: Relay.bad_stop joins only its helper
    "stop: any join counts": ("                if joined is None or joined & set(threads):",
                              "                if True:"),
    # 8. the same code from two contexts: without the path test, Twice.good_same_path is reported
    "blocking: same path counts": ("others = {o: [t for t in v if fn.q not in self.calls_reach(t[0])]",
                                   "others = {o: [t for t in v]"),
    # 9. the thread must use the torn-down item: without it, good_unused_state is reported
    "stop: any teardown": ("                unguarded = [u for u in uses if not (u[2] & held)]",
                           "                unguarded = [u for u in uses if not (u[2] & held)] or [(where.q, 0, 0)]"),
    # 9. after the signal: without the line order, good_teardown_before_signal is reported
    "stop: teardown before the signal": ("            if a.line <= after or a.rw != \"write\" or a.construction:",
                                         "            if a.rw != \"write\" or a.construction:"),
    # 9. a common lock: without it, Locked.good_locked_teardown is reported
    "stop: locks ignored": ("unguarded = [u for u in uses if not (u[2] & held)]", "unguarded = list(uses)"),
    # 9. caller chains: without them, Service.bad_close (teardown in the caller) is missed
    "stop: no callers": ("            for p, pline in self.callers(fn.q):", "            for p, pline in []:"),
    "cleanup: body level not searched": ("for a in list(_ancestors(ex, par, fn.node)) + [fn.node]:",
                                         "for a in _ancestors(ex, par, fn.node):"),
    # the both-branches exemption: without it, Either.good_read (stored on both paths) is reported
    "attr: no both-branches exemption": (
        "                if not self._branch_stores(sib, fn, attr, seen):\n                    return True",
        "                if True:\n                    return True"),
    # the caught-read exemption: without it, the good_caught readers are reported
    "attr: no caught-read exemption": ('                    if caught is None or bool(caught & {"BaseException", "Exception", "AttributeError"}):',
                                     "                    if False:"),
    # the finally exemption: without it, good_finally is reported
    "restore: no finally exemption": ("            if any(id(c) in rel_ids for c in _calls(t.finalbody)):",
                                    "            if False:"),
    # the swallow exemption: always applied, bad_swallow (restored only inside the try) is missed
    "restore: swallow always excused": ("                    if any(_pos(r) > _end(t) for r in restores):",
                                      "                    if True:"),
    # The trigger audit has no mutant: the trigger audit enriches evidence but never gates firing, so no membership
    # mutant can catch it; the per-kind trigger assertions and test_join_trigger_audits_installed_callbacks
    # cover it instead.
    # guard containment: without it, terminate-under-guard never fires
    "terminate: no guard containment": ("                for h, first, last in guards.get(fn.q, ()):",
                                        "                for h, first, last in []:"),
    # guard containment: without it, blocking-under-guard never fires
    "blocking-guard: no guard containment": ("                for h, first, last in here:",
                                            "                for h, first, last in []:"),
    # the resolution check: without it, bad_stop's ext terminate/join are unknown calls
    "blocking-guard: resolved calls count": ('                if res.status in ("proj", "ext") or res.targets:',
                                           "                if False:"),
    # the World's process starts: without them, the PPool push (a process entry's guard) is missed
    "blocking-guard: no process starts": ("            starts, pooled = process_start_entries(self.e, w)",
                                        "            starts, pooled = [], set()"),
    # the pooled exception: without it, the pooled p_loop's own-path sleep is missed
    "blocking-guard: no pooled exception": ("                            if selfpath and not (parks and q in pooled):",
                                          "                            if selfpath:"),
    # the via: without it, the call reaching sleeper's sleep is missed
    "blocking-guard: no via": ("                        for g in sorted(self.calls_reach(t)):\n"
                             "                            if g != fn.q and g in park:",
                             "                        for g in []:\n"
                             "                            if g != fn.q and g in park:"),
    # the dropped-result test: without it, kept, awaited, returned and chained tasks are reported
    "discarded-task: any parent": ("if not isinstance(par.get(id(c)), ast.Expr) or not isinstance(arg, ast.Call):",
                                   "if not isinstance(arg, ast.Call):"),
    # the coroutine-call test: without it, ensure_future of an existing future is reported
    "discarded-task: any argument": ("or not isinstance(arg, ast.Call):", "or arg is None:"),
    # the task-group test: without it, a task group's create_task is reported
    "discarded-task: task groups ignored": ("c.func.value.id in groups:", "c.func.value.id in ():"),
    # the pipe receivers: without them, the Connection recv is missed
    "blocking: pipe receivers ignored": ('                    and "Connection" in _Walk(self.e, fn)._ext_classes(c.func.value) \\',
                                       '                    and False \\'),
    # 10. the suspension-inside-lock test: without it, the sync-lock-across-await positives are missed
    "async: no suspension inside the lock": (
        "                inside = [s for s in sus if start <= s[0] <= end]",
        "                inside = []"),
    # 11. the thread-local hits: without them, the thread-local-across-await positives are missed
    "async: no thread-local hits": (
        "            for line, k, a, how, sline, what in sorted(hits, key=lambda h: (h[4], h[0], h[1], h[2])):",
        "            for line, k, a, how, sline, what in []:"),
    # 17. the Django db-rmw sites: without them, db-read-modify-write never fires
    "db: no db-rmw sites": ('    for s in index.of("db-rmw"):', '    for s in []:'),
    # 18. the raw-SQL write sites: without them, sql-shared-write never fires
    "sql: no sql-write sites": ('    for s in index.of("sql-write"):', '    for s in []:'),
    # the fixture pair row: one negative half removed from a copy of the fixture tree leaves the positive
    # firing and must redden the pair check
    "fixture-pair-reduced-to-one": (FIXTURE_PAIR_OLD, ""),
}


# Each fix of a refuted shape, the one line that carries it, and the test that must go red when it is reverted:
# a fix nobody has seen reverting is a fix assumed, not known (GOVERNANCE.md Rule 2).
REVERSIONS = {
    "a base class's unconditional store": (
        "                if self._stored_elsewhere_in_type(owner.cls, attr, fn):\n                    continue",
        "                if False:\n                    continue",
        "test_a_base_class_store_refutes_the_conditional_store"),
    "a class attribute": (
        "            if any(name == attr and value is not None for name, value, _ann in k.class_values):\n                return True",
        "            if False:\n                return True",
        "test_a_class_attribute_refutes_the_conditional_store"),
    "a sibling branch's store through a helper call": (
        "        return any(self._helper_stores(c, fn, attr, seen) for c in self._prefix_calls(stmts))",
        "        return False",
        "test_a_sibling_branch_store_through_a_helper_refutes_the_conditional_store"),
    "a with scope's own release": (
        "                if self.scope_managed(acq, fn, par):\n                    continue",
        "                if False:\n                    continue",
        "test_a_scope_that_frees_what_is_registered_on_it_releases_it"),
    "the scope's object must free what it holds": (
        "                        and self._scope_frees(_last_name(acq.func), item.context_expr, fn):",
        "                        and True:",
        "test_a_scope_that_frees_what_is_registered_on_it_releases_it"),
    "a project class's __exit__ frees it through the pairing release": (
        '            q = self.e.lookup(t, "__exit__")',
        "            q = None",
        "test_a_scope_that_frees_what_is_registered_on_it_releases_it"),
    "a raise inside __init__ is not a skipped store": (
        '        exits = (ast.Return,) if fn.node.name == "__init__" else (ast.Return, ast.Raise)',
        "        exits = (ast.Return, ast.Raise)",
        "test_a_validation_raise_in_init_is_not_a_skipped_store"),
    "a raise in a helper is a skipped store": (
        '        exits = (ast.Return,) if fn.node.name == "__init__" else (ast.Return, ast.Raise)',
        "        exits = (ast.Return,)",
        "test_a_helper_that_raises_before_it_stores_settles_nothing"),
    "a store after an early return": (
        "        return self._exit_before(target, fn, par)",
        "        return False",
        "test_a_store_after_an_early_return_settles_nothing"),
    "the straight-line prefix": (
        "            if isinstance(s, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.Match)):\n"
        "                if _Detectors._prefix_barrier(s, construct):\n"
        "                    break\n"
        "                continue",
        "            if isinstance(s, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.Match)):\n"
        "                if _Detectors._prefix_barrier(s, construct):\n"
        "                    break\n"
        "                out += _calls([s])",
        "test_a_helper_settles_the_store_only_when_the_call_always_runs"),
    "a conditional before super() does not hide it": (
        "            if isinstance(s, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.Match)):\n"
        "                if _Detectors._prefix_barrier(s, construct):\n"
        "                    break\n"
        "                continue",
        "            if isinstance(s, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try, ast.Match)):\n"
        "                break",
        "test_a_conditional_before_super_does_not_hide_the_base_store"),
    "a helper call that always runs": (
        "            if any(self._helper_stores(x, g, attr, deeper) for x in self._prefix_calls(g.node.body)):",
        "            if any(self._helper_stores(x, g, attr, deeper) for x in _calls(g.node)):",
        "test_a_helper_settles_the_store_only_when_the_call_always_runs"),
    "a scope's release runs on every exit path": (
        "                   and self._always_runs(c, g, par,\n"
        "                                         lambda a, sib: self._release_in(sib, g, par, names, seen, a),\n"
        "                                         ignore)",
        "                   and True",
        "test_a_scope_that_frees_on_only_some_exit_paths_is_not_a_release"),
    "a loop that jumps past the release is a skip": (
        "        return not _Detectors._exit_before(node, fn, par, loop_jumps=True)",
        "        return not _Detectors._exit_before(node, fn, par)",
        "test_a_loop_that_jumps_past_the_release_is_not_that_release"),
    "a jump counts only in the loop that holds the release": (
        "                                                         or _leaves_loop_around(n, target, par, fn.node)):",
        "                                                         or True):",
        "test_a_jump_of_a_nested_loop_is_not_a_skip_of_the_release"),
    "the scope's object is the binding, not the name": (
        "                        and recv in self._scope_names(item, a, acq, fn, par) \\",
        "                        and _text(item.optional_vars) == recv \\",
        "test_the_scope_owns_an_object_and_not_a_name"),
    "only an __init__ the construction runs": (
        "        for g in self._init_chain(cls):",
        "        for g in [x for x in (self.e.fns.get(self.e.classes[c].methods.get(\"__init__\"))\n"
        "                               for c in self.e.mro(cls)) if x is not None]:",
        "test_only_an_init_the_construction_runs_refutes_the_conditional_store"),
}
MUTANTS.update({f"fix reverted: {k}": (v[0], v[1]) for k, v in REVERSIONS.items()})
# reentrant-protocol-mutates-shared-resource: without the re-entry guard check, the guarded
# GoodLoader.__iter__ is reported (the positive is held by the guard, not by the fixture).
MUTANTS["reentrant: guard check deleted"] = (
    "            if self._reentrant_guard(fn):\n                continue",
    "            if False:\n                continue")


def load_mutant(source: str):
    name = "deixon_engine.index._patterns_mutant"
    mod = types.ModuleType(name)
    mod.__package__ = "deixon_engine.index"
    sys.modules[name] = mod
    try:
        exec(compile(source, str(SRC) + " (mutant)", "exec"), mod.__dict__)
    finally:
        sys.modules.pop(name, None)
    return mod


@pytest.mark.parametrize("label", sorted(MUTANTS))
def test_mutant_is_caught(label, index, tmp_path):
    old, new = MUTANTS[label]
    if label == FIXTURE_ROW:
        assert (FIX / FIXTURE_PAIR_FILE).read_text().count(old) == 1, "fixture-pair site not found exactly once"
        reduced = tmp_path / "reduced"
        shutil.copytree(FIX, reduced)
        target = reduced / FIXTURE_PAIR_FILE
        text = target.read_text()
        assert text.count(old) == 1, "fixture-pair site not found exactly once in the copy"
        target.write_text(text.replace(old, new))
        mutant_index = build_index(reduced)
        mutant_found = bug_patterns(mutant_index)
        assert failures(mutant_found) == [], "the positive still fires after the pair is reduced"
        with pytest.raises(AssertionError):
            check_fixture_pairs(mutant_found, mutant_index)
        return
    source = SRC.read_text()
    assert source.count(old) == 1, f"mutation site for {label!r} not found exactly once"
    mutant = load_mutant(source.replace(old, new))
    assert failures(mutant.bug_patterns(index)), f"mutant {label!r} survived"


@pytest.mark.parametrize("label", sorted(REVERSIONS))
def test_reverting_a_fix_reddens_its_named_test(label, index):
    """Put the wrong shape back, and the test that named it must fail: the negative is held by the fix, not by
    the fixture. The mutant's findings are run through the named test itself, so the reddening is measured."""
    old, new, named = REVERSIONS[label]
    source = SRC.read_text()
    assert source.count(old) == 1, f"reversion site for {label!r} not found exactly once"
    mutant = load_mutant(source.replace(old, new))
    with pytest.raises(AssertionError):
        globals()[named](mutant.bug_patterns(index))


def test_lock_order_cycle_detector_removed_reddens_its_named_test(index):
    """The row deletes the lock-order-cycle detector; the named positive test must pass healthy and fail patched."""
    label = "lock-order-cycle-detector-removed"
    assert label in MUTANTS and len(MUTANTS) == len(REVERSIONS) + 56
    old, new = MUTANTS[label]
    source = SRC.read_text()
    assert source.count(old) == 1, f"mutation site for {label!r} not found exactly once"
    test_exactly_the_positives(load_mutant(source).bug_patterns(index))
    with pytest.raises(AssertionError):
        test_exactly_the_positives(load_mutant(source.replace(old, new)).bug_patterns(index))


def test_unmutated_copy_passes(index):
    """Control for the mutation checks: the loader itself does not break the detectors."""
    assert failures(load_mutant(SRC.read_text()).bug_patterns(index)) == []


def test_the_bug_patterns_tool_returns_the_hits(tmp_path):
    import shutil

    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.mcp.server import build_server
    work = tmp_path / "basic"
    shutil.copytree(FIX, work)
    note_stateless(str(work), "pattern tests run outside a run")
    tool = build_server(prerequisite_problems=[])._tool_manager._tools["bug_patterns"].fn
    out = tool(root=str(work))
    assert out["patterns"] and {"kind", "function", "file", "line", "state", "property", "evidence"} <= set(out["patterns"][0])


def _mcp_bug_pattern_hits(root) -> set[tuple[str, str]]:
    """The registered ``bug_patterns`` MCP tool driven in-process: the surface the protocol serves."""
    from deixon_engine.refine.begin import note_stateless
    from deixon_engine.mcp.server import build_server
    note_stateless(str(root), "pattern tests run outside a run")
    tool = build_server(prerequisite_problems=[])._tool_manager._tools["bug_patterns"].fn
    return {(p["kind"], p["function"]) for p in tool(root=str(root))["patterns"]}


def test_mcp_bug_patterns_reports_and_guards_the_conditional_store_family(tmp_path):
    """MCP surface (the ``bug_patterns`` tool): the conditional-store-unconditional-read positive fires and its
    guarded negative stays silent."""
    import shutil

    work = tmp_path / "basic"
    shutil.copytree(FIX, work)
    hits = _mcp_bug_pattern_hits(work)
    assert ("conditional-store-unconditional-read", "pat.attrinits.Stepper.bad_motor_enable") in hits
    assert ("conditional-store-unconditional-read", "pat.attrinits.Stepper.good_caught") not in hits


def test_mcp_bug_patterns_reports_and_guards_the_cleanup_family(tmp_path):
    """MCP surface (the ``bug_patterns`` tool): the create-without-cleanup positive fires and its guarded
    negative stays silent."""
    import shutil

    work = tmp_path / "basic"
    shutil.copytree(FIX, work)
    hits = _mcp_bug_pattern_hits(work)
    assert ("create-without-cleanup", "pat.cleanup.Queue.bad_take") in hits
    assert ("create-without-cleanup", "pat.cleanup.Queue.good_take") not in hits
