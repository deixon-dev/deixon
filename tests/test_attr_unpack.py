"""Attribute tuple-unpacks gain types.

``self.pool_channel, self.workers_channel = channels(...)`` recorded the
attribute value as None, so ``self.workers_channel`` typed as
``ext:NoneType`` and ``WorkerChannel.lock`` (a @contextmanager guard) never
resolved: the terminate-under-guard finding for pool-stop under the channel
lock stayed latent. Locals already type unpacks (``fn.unpacks``); attributes
now mirror them. Fixtures are written to ``tmp_path`` and read statically,
never run."""

import ast
import textwrap
from pathlib import Path

from deixon_engine.index.concurrency import _Analysis
from deixon_engine.index.patterns import bug_patterns
from deixon_engine.index.python import build_index


def _write(root, files):
    files = {"pkg/__init__.py": "", **files}
    for rel, text in files.items():
        p = Path(root) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    return build_index(str(root))


CHAN = '''\
    import multiprocessing
    from contextlib import contextmanager

    def channels(mp_context):
        return (Channel(), WorkerChannel())

    class Channel:
        pass

    class WorkerChannel(Channel):
        @contextmanager
        def lock(self, block=True):
            yield True

    CH = WorkerChannel()

    def helper():
        with CH.lock():
            pass

    def stop_process(worker):
        worker.terminate()
    '''

POOL = '''\
    import multiprocessing
    from pkg.chan import channels, helper, stop_process

    def worker_main():
        helper()

    class Manager:
        def __init__(self, mp_context):
            self.mp_context = mp_context
            self.workers_channel = None
            self.workers = {}

        def setup(self):
            self.pool_channel, self.workers_channel = channels(self.mp_context)

        def spawn(self):
            p = multiprocessing.Process(target=worker_main)
            p.start()

        def maybe_stop_worker(self, worker_id):
            with self.workers_channel.lock(block=False) as locked:
                if locked:
                    worker = self.workers.pop(worker_id, None)
                    if worker is not None:
                        stop_process(worker)
                return locked
    '''


def _by(found, kind, function):
    return [p for p in found if p.kind == kind and p.function == function]


def test_terminate_under_guard_fires_through_the_unpack(tmp_path):
    found = bug_patterns(_write(tmp_path, {"pkg/chan.py": CHAN, "pkg/pool.py": POOL}))
    [p] = _by(found, "terminate-under-guard", "pkg.pool.Manager.maybe_stop_worker")
    assert "WorkerChannel" in p.evidence or "lock" in p.evidence


def test_the_unpacked_attribute_types_as_the_element_class(tmp_path):
    e = _Analysis(_write(tmp_path, {"pkg/chan.py": CHAN, "pkg/pool.py": POOL})).e
    assert e.attr_types.get(("pkg.pool.Manager", "workers_channel")) >= {"pkg.chan.WorkerChannel"}
    assert e.attr_types.get(("pkg.pool.Manager", "pool_channel")) == {"pkg.chan.Channel"}


def test_no_finding_without_a_shared_entry(tmp_path):
    noseed = POOL.replace("        def spawn(self):\n            p = multiprocessing.Process(target=worker_main)\n"
                          "            p.start()\n", "")
    found = bug_patterns(_write(tmp_path, {"pkg/chan.py": CHAN, "pkg/pool.py": noseed}))
    assert _by(found, "terminate-under-guard", "pkg.pool.Manager.maybe_stop_worker") == []


def test_unpack_from_a_non_tuple_is_quiet(tmp_path):
    flat = CHAN.replace("        return (Channel(), WorkerChannel())", "        return 0")
    found = bug_patterns(_write(tmp_path, {"pkg/chan.py": flat, "pkg/pool.py": POOL}))
    assert _by(found, "terminate-under-guard", "pkg.pool.Manager.maybe_stop_worker") == []
    e = _Analysis(_write(tmp_path, {"pkg/chan.py": flat, "pkg/pool.py": POOL})).e
    assert "pkg.chan.WorkerChannel" not in e.attr_types.get(("pkg.pool.Manager", "workers_channel"), set())
