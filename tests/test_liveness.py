"""Terminate-under-guard (a pool-stop hang).

Terminating a worker under a ``@contextmanager`` guard (or a named lock) while a
thread/process entry also runs under it strands whatever the guard protects: a
killed process releases no lock. Fixtures are written to ``tmp_path`` and read
statically, never run."""

import textwrap
from pathlib import Path

from deixon_engine.index.patterns import bug_patterns
from deixon_engine.index.python import build_index


def _write(root, files):
    files = {"pkg/__init__.py": "", **files}
    for rel, text in files.items():
        p = Path(root) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    return build_index(str(root))


def _pats(root, files):
    return bug_patterns(_write(root, files))


def _by(found, kind, function):
    return [p for p in found if p.kind == kind and p.function == function]


GUARD = {
    "pkg/pool.py": """\
        import multiprocessing
        import threading
        from contextlib import contextmanager

        @contextmanager
        def guard(res):
            res.lock.acquire()
            try:
                yield res
            finally:
                res.lock.release()

        class Res:
            def __init__(self):
                self.lock = threading.Lock()
                self.data = 0

        def monitor(res):
            with guard(res):
                res.data += 1

        def run_worker(res):
            res.data += 2

        class Pool:
            def __init__(self, res):
                self.res = res
                self.t = threading.Thread(target=monitor, args=(res,))
                self.t.start()
                self.p = multiprocessing.Process(target=run_worker, args=(res,))
                self.p.start()

            def stop(self):
                with guard(self.res):
                    self.p.terminate()

            def stop_bare(self):
                self.p.terminate()
    """,
}


def test_terminate_under_a_shared_guard_fires(tmp_path):
    found = _pats(tmp_path, GUARD)
    [p] = _by(found, "terminate-under-guard", "pkg.pool.Pool.stop")
    assert "guard(...)" in p.evidence and "monitor" in p.evidence and "thread entry" in p.evidence
    assert _by(found, "terminate-under-guard", "pkg.pool.Pool.stop_bare") == []


LOCKARM = {
    "pkg/pool.py": """\
        import multiprocessing
        import threading

        BIG = threading.Lock()

        def w2():
            with BIG:
                pass

        def run_worker():
            pass

        class Pool:
            def __init__(self):
                self.t = threading.Thread(target=w2)
                self.t.start()
                self.p = multiprocessing.Process(target=run_worker)
                self.p.start()
                self.lock = threading.Lock()

            def stop_held(self):
                with BIG:
                    self.p.terminate()

            def stop_other_lock(self):
                with self.lock:
                    self.p.terminate()
    """,
}


def test_terminate_holding_a_named_lock_the_entry_takes_fires(tmp_path):
    found = _pats(tmp_path, LOCKARM)
    [p] = _by(found, "terminate-under-guard", "pkg.pool.Pool.stop_held")
    assert p.state == "pkg.pool.BIG" and "w2" in p.evidence
    assert _by(found, "terminate-under-guard", "pkg.pool.Pool.stop_other_lock") == []


NOGUARD_ENTRY = {
    "pkg/pool.py": """\
        import multiprocessing
        import threading
        from contextlib import contextmanager

        @contextmanager
        def guard(res):
            yield res

        def worker(res):
            res.data += 1

        def run_worker(res):
            res.data += 2

        class Pool:
            def __init__(self, res):
                self.res = res
                self.t = threading.Thread(target=worker, args=(res,))
                self.t.start()
                self.p = multiprocessing.Process(target=run_worker, args=(res,))
                self.p.start()

            def stop(self):
                with guard(self.res):
                    self.p.terminate()
    """,
}


INDIRECT = {
    "pkg/pool.py": """\
        import multiprocessing
        import threading
        from contextlib import contextmanager

        @contextmanager
        def guard(res):
            yield res

        def stop_worker(worker):
            worker.terminate()

        def monitor(res):
            with guard(res):
                res.data += 1

        def run_worker(res):
            res.data += 2

        class Pool:
            def __init__(self, res):
                self.res = res
                self.t = threading.Thread(target=monitor, args=(res,))
                self.t.start()
                self.p = multiprocessing.Process(target=run_worker, args=(res,))
                self.p.start()

            def stop(self):
                with guard(self.res):
                    stop_worker(self.p)
    """,
}


def test_terminate_through_a_helper_call_fires(tmp_path):
    found = _pats(tmp_path, INDIRECT)
    [p] = _by(found, "terminate-under-guard", "pkg.pool.Pool.stop")
    assert "stop_worker" in p.evidence and "terminate" in p.evidence


def test_no_entry_under_the_guard_is_quiet(tmp_path):
    found = _pats(tmp_path, NOGUARD_ENTRY)
    assert [p for p in found if p.kind == "terminate-under-guard"] == []
