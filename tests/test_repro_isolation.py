"""Replay classification with an explicit control schedule, and replays that must not hang the tool.

Defects fixed here:
- with an explicit [thread, step] control that failed as every replay did, the tool said "the failure does
  not depend on the interleaving" but set deterministic=false and ran no serial order;
- a reproduced deadlock among the code's own non-daemon threads kept the process from exiting, and its
  generated failing test hung pytest at exit;
- tool output once carried the code's log lines before the JSON (stdout discipline now lives with the
  headless client, which parses the protocol result instead of a byte stream).

Every fixture is synthetic: a tiny package in a src layout under tmp_path and a counterexample built by hand.
"""

import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

from deixon_engine.repro import (INCONCLUSIVE, FindingLog, FindingRefused, _hangs, failing_test,
                                    reproduce, scheduling_label)
from test_repro_controls import PUBLISH_FIRST, _run, app  # noqa: F401  (the fixture)

ROOT = Path(__file__).resolve().parent.parent
GIVEN = [["caller", "publish"], ["net", "connect"]]          # the counterexample's own order, as a schedule


def _always(h: Path, message: str = "wrong in every order") -> Path:
    h.write_text(h.read_text().replace('return "; ".join(ctx["c"].errors) or None', f'return {message!r}'))
    return h


# ---------------------------------------------------------------- an explicit control schedule that fails

def test_a_failing_control_schedule_with_every_serial_order_failing_is_a_race(app):
    root, _, harness = app
    rep = reproduce(_run(PUBLISH_FIRST, ["caller", "net"]), _always(harness()), root=root, copies=1,
                    subject="Conn", runs=2, control=GIVEN)
    assert rep.control_ran.startswith("schedule, given:")
    assert [o["order"] for o in rep.serial_orders] == [["caller", "net"], ["net", "caller"]]
    assert [o["outcome"] for o in rep.serial_orders] == ["fails", "fails"]
    # every whole-call order fails, yet two threads take part
    assert rep.reproduced and not rep.deterministic and not rep.order_dependent and not rep.control_inconclusive
    assert rep.error is None and rep.kind == "race"
    assert rep.label.startswith("race: fails in every serial order of whole calls (2 run)")
    log = FindingLog(root)
    log.record_reproduction(rep)
    f = log.report(status="bug", title="t", subject="Conn", property="ConnectedFirst",
                   catalogue="data-consistency", reproduction_id=rep.id)
    assert f["evidence"] == "reproduced on the code" and f["kind"] == "race"
    with pytest.raises(FindingRefused, match="reproduced as a race"):
        log.report(status="deterministic defect", title="t", subject="Conn", property="ConnectedFirst",
                   catalogue="data-consistency", reproduction_id=rep.id)


def test_a_failing_control_schedule_with_a_serial_order_that_holds_is_order_dependent(app):
    root, _, harness = app
    # the control schedule is the failing interleaving itself; serial net-then-caller holds
    rep = reproduce(_run(PUBLISH_FIRST, ["caller", "net"]), harness(), root=root, copies=1, subject="Conn", runs=2,
                    control=GIVEN)
    assert [o["outcome"] for o in rep.serial_orders] == ["fails", "holds"]
    assert rep.reproduced and rep.order_dependent and rep.passing_order == ["net", "caller"] and not rep.deterministic
    assert rep.control is None and rep.control_ran.startswith("serial, order net, caller: held (the schedule, given:")
    assert rep.error is None


def test_a_failing_control_schedule_whose_serial_orders_cannot_complete_is_inconclusive(app):
    root, _, harness = app
    # caller, net fails; net, caller never completes (the network loop runs until a publisher stops it)
    rep = reproduce(_run(PUBLISH_FIRST, ["caller", "net"]), harness(hold=3.0), root=root, copies=1, subject="Conn",
                    runs=2, timeout=0.5, control=GIVEN)
    assert [o["outcome"] for o in rep.serial_orders] == ["fails", "did not complete"]
    assert not rep.deterministic and not rep.reproduced and rep.control_inconclusive.startswith(INCONCLUSIVE)
    assert rep.error.startswith(INCONCLUSIVE) and "the control schedule" in rep.error
    assert "does not depend on the interleaving" not in rep.error


def test_a_one_thread_trace_with_a_failing_control_schedule_is_deterministic(app):
    root, _, harness = app
    rep = reproduce(_run([("caller", "publish")], ["caller"]), harness(), root=root, copies=1, subject="Conn",
                    runs=2, control=[["caller", "publish"]])
    assert rep.deterministic and [o["outcome"] for o in rep.serial_orders] == ["fails"]
    assert "every serial order (1 order run)" in rep.error


def test_the_message_never_claims_no_interleaving_unless_deterministic(app):
    # a check that fails on alternate runs: not every replay fails, so the serial orders are not run
    root, _, harness = app
    h = harness()
    h.write_text(h.read_text().replace(
        'def check(ctx, results):\n    return "; ".join(ctx["c"].errors) or None',
        'import itertools\n_N = itertools.count()\n\n\ndef check(ctx, results):\n'
        '    return "odd" if next(_N) % 2 == 0 else None'))
    rep = reproduce(_run(PUBLISH_FIRST, ["caller", "net"]), h, root=root, copies=1, subject="Conn", runs=2,
                    control=GIVEN, isolate=False)
    assert not rep.deterministic and rep.serial_orders == []
    assert "only 1 of 2" in rep.error and "does not depend on the interleaving" not in rep.error


def test_a_control_schedule_that_holds_is_still_a_plain_reproduction(app):
    root, _, harness = app
    rep = reproduce(_run(PUBLISH_FIRST, ["caller", "net"]), harness(), root=root, copies=1, subject="Conn", runs=2,
                    control=[["net", "connect"], ["caller", "publish"]])
    # the control held at once; the serial orders then show publish-before-connect fails as whole calls
    assert rep.reproduced and rep.error is None and rep.kind == "race" and rep.order_dependent
    assert rep.serial_orders[0] == {"order": ["caller", "net"], "outcome": "fails",
                                    "message": "published before connect"}
    assert rep.label == scheduling_label(["caller", "net"], rep.passing_order, rep.control_ran)
    assert rep.failing_order == ["caller", "net"] and rep.gil_reachable is True


# ---------------------------------------------------------------- a replay never hangs the tool

STUCK = '''
import threading
from concurrent.futures import ThreadPoolExecutor


class Pool:
    """Two non-daemon threads that wait on each other for good, as an executor worker and a loop thread can."""

    def __init__(self):
        self.a, self.b = threading.Lock(), threading.Lock()
        self.threads = []

    def close(self):
        self.go = True                      # @step close
        ready = threading.Barrier(2)

        def one(first, second):
            with first:
                ready.wait()
                with second:
                    pass

        # an executor worker (joined at interpreter exit) and the code's own non-daemon loop thread
        self.pool = ThreadPoolExecutor(1, thread_name_prefix="pool-worker")
        self.pool.submit(one, self.a, self.b)
        loop = threading.Thread(target=one, args=(self.b, self.a), name="pool-loop", daemon=False)
        loop.start()
        self.threads = [loop] + list(self.pool._threads)
'''

STUCK_HARNESS = '''
import inspect

from {pkg} import stuck


def setup(copies):
    return {{"p": stuck.Pool()}}


def workers(ctx, threads):
    return {{t: ctx["p"].close for t in threads}}


def points():
    path = inspect.getsourcefile(stuck)
    lines = open(path).read().splitlines()
    return {{(path, i): m.split("@step ")[1].strip() for i, m in enumerate(lines, start=1) if "@step" in m}}


def check(ctx, results):
    {check}
'''


def _stuck(app, check):
    root, pkg, _ = app
    (root / "src" / pkg / "stuck.py").write_text(STUCK)
    h = root / ".deixon" / "harness_stuck.py"
    h.write_text(STUCK_HARNESS.format(pkg=pkg, check=check))
    return root, h


def test_a_check_that_blocks_on_the_codes_deadlocked_threads_is_a_hang_with_every_threads_stack(app):
    # the check joins the code's own threads, which deadlock: only the hard timeout ends the replay
    root, h = _stuck(app, 'for t in ctx["p"].threads:\n        t.join()\n    return None')
    start = time.monotonic()
    rep = reproduce(_run([("closer", "close")], ["closer"]), h, root=root, copies=1, subject="Pool", runs=2,
                    hard_timeout=2.0)
    assert time.monotonic() - start < 30
    assert len(rep.failures) == 2 and rep.hard_timeout == 2.0
    for f in rep.failures:
        assert f.startswith("hang (timeout 2s): ")
        assert "--- pool-worker_0" in f and "--- pool-loop:" in f and "--- MainThread:" in f
        assert "in one" in f and "in check" in f                 # where each thread is stuck
    # a hang in counterexample order counts as the run failing; in the serial control, it did not complete
    assert rep.serial_orders[0]["outcome"] == "did not complete"
    assert rep.control_inconclusive and not rep.deterministic and not rep.reproduced
    assert _hangs(rep)


def test_a_replay_that_leaves_deadlocked_non_daemon_threads_returns_and_lists_them(app):
    # the replay itself finishes (the check sees the stuck threads), but they would keep the process alive
    root, h = _stuck(app, 'import time\n    time.sleep(0.3)\n'
                          '    return "deadlocked" if any(t.is_alive() for t in ctx["p"].threads) else None')
    rep = reproduce(_run([("closer", "close")], ["closer"]), h, root=root, copies=1, subject="Pool", runs=2)
    assert rep.failures == ["deadlocked"] * 2 and rep.deterministic
    assert rep.threads_left == ["pool-loop", "pool-worker_0"] and _hangs(rep)


def test_the_tool_process_exits_after_reproducing_a_deadlock_among_the_codes_threads(app, tmp_path):
    root, h = _stuck(app, 'import time\n    time.sleep(0.3)\n'
                          '    return "deadlocked" if any(t.is_alive() for t in ctx["p"].threads) else None')
    script = tmp_path / "drive.py"
    script.write_text(textwrap.dedent(f'''
        import json, sys
        sys.path[:0] = [{str(ROOT / "tests")!r}, {str(ROOT / "src")!r}]
        from test_repro_controls import _run
        from deixon_engine.repro import reproduce
        rep = reproduce(_run([("closer", "close")], ["closer"]), {str(h)!r}, root={str(root)!r}, copies=1,
                        subject="Pool", runs=1)
        print(json.dumps({{"failures": rep.failures, "threads_left": rep.threads_left}}))
    '''))
    r = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    import json
    assert json.loads(r.stdout) == {"failures": ["deadlocked"], "threads_left": ["pool-loop", "pool-worker_0"]}


def test_the_generated_failing_test_of_a_hanging_reproduction_runs_the_replay_in_a_child(app, tmp_path):
    root, h = _stuck(app, 'import time\n    time.sleep(0.3)\n'
                          '    return "deadlocked" if any(t.is_alive() for t in ctx["p"].threads) else None')
    rep = reproduce(_run([("closer", "close")], ["closer"]), h, root=root, copies=1, subject="Pool", runs=1)
    src = failing_test(rep, h, root)
    assert "subprocess.Popen" in src and "HARD_TIMEOUT" in src and "record" not in src
    test = tmp_path / "test_hanging_repro.py"
    test.write_text(src)
    start = time.monotonic()
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(test)],
                       capture_output=True, text=True, cwd=tmp_path, timeout=120)
    assert r.returncode == 1 and "1 failed" in r.stdout and "deadlocked" in r.stdout, r.stdout
    assert time.monotonic() - start < 60


def test_the_generated_test_of_a_replay_that_hangs_times_out_instead_of_hanging(app, tmp_path):
    root, h = _stuck(app, 'for t in ctx["p"].threads:\n        t.join()\n    return None')
    rep = reproduce(_run([("closer", "close")], ["closer"]), h, root=root, copies=1, subject="Pool", runs=1,
                    hard_timeout=2.0)
    test = tmp_path / "test_hung_repro.py"
    test.write_text(failing_test(rep, h, root))
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(test)],
                       capture_output=True, text=True, cwd=tmp_path, timeout=120)
    assert r.returncode == 1 and "the replay hung: no outcome within 2.0s" in r.stdout, r.stdout


def test_a_reproduction_that_does_not_hang_keeps_the_in_process_failing_test(app):
    root, _, harness = app
    h = harness()
    rep = reproduce(_run(PUBLISH_FIRST, ["caller", "net"]), h, root=root, copies=1, subject="Conn", runs=1)
    assert rep.reproduced and rep.threads_left == [] and not _hangs(rep)
    assert "subprocess" not in failing_test(rep, h, root)


def test_a_harness_error_in_the_replay_process_is_raised_in_the_caller(app):
    root, _, harness = app
    h = harness()
    h.write_text(h.read_text().replace('def setup(copies):\n', 'def setup(copies):\n    raise KeyError("no broker")\n'))
    with pytest.raises(RuntimeError, match="KeyError: 'no broker'"):
        reproduce(_run(PUBLISH_FIRST, ["caller", "net"]), h, root=root, copies=1, subject="Conn", runs=1)
