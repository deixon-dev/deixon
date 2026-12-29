"""Item B bundle sources for the R-05 build-1 overlay traces.

Tiny constructed Python packages, one per §1.2 site, plus the §5 controls.
This module imports no engine code, so the mutation probe can reuse it
against copied engine trees. All sources are dedented on write.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

PLAIN_BOX = """\
    class Box:
        def __init__(self):
            self.n = 0

        def tick(self):
            self.n += 1

        def tock(self):
            self.n += 2
"""

#: P-E2: slot-call sites exist (``arm`` calls ``call_soon``) but the
#: backlog-shaped ``run`` loop leaves no drain.
BACKLOG_HUB = """\
    class Hub:
        def __init__(self):
            self._ready = []

        def call_soon(self, cb):
            self._ready.append(cb)

        def run(self):
            while self._ready:
                cb = self._ready.pop()
                cb()
"""

#: The emitting project loop: ``while 1`` is not a backlog loop, so the
#: popped drain counts, and ``call_soon`` fills the slot.
LOOP_HUB = """\
    class Hub:
        def __init__(self):
            self._ready = []

        def call_soon(self, cb):
            self._ready.append(cb)

        def run(self):
            while 1:
                cb = self._ready.pop()
                cb()
"""

#: P-E3: the while-pop drain with nothing ever filling the slot.
NOFILL_HUB = """\
    class Hub:
        def __init__(self):
            self._ready = []

        def run(self):
            while 1:
                cb = self._ready.pop()
                cb()
"""

#: The emitting scheduler: ``register`` stores, ``poll`` dispatches.
PUMP = """\
    class Pump:
        def __init__(self):
            self.cbs = []

        def register(self, cb):
            self.cbs.append(cb)

        def poll(self):
            for cb in self.cbs:
                cb()
"""

#: S-E2: ``register`` stores, nothing dispatches.
NODISP_PUMP = """\
    class Pump:
        def __init__(self):
            self.cbs = []

        def register(self, cb):
            self.cbs.append(cb)
"""

#: S-E3, Thread-run pruning: the dispatch runs under ``Thread.run``.
THREAD_PUMP = """\
    import threading


    class TPump(threading.Thread):
        def __init__(self):
            super().__init__()
            self.cbs = []

        def register(self, cb):
            self.cbs.append(cb)

        def poll(self):
            for cb in self.cbs:
                cb()

        def run(self):
            self.poll()
"""

#: S-E3, fires-once pruning: the dispatch nulls its slot.
ONCE_PUMP = """\
    class OPump:
        def __init__(self):
            self.cbs = []

        def register(self, cb):
            self.cbs.append(cb)

        def poll(self):
            for cb in self.cbs:
                cb()
            self.cbs = None
"""

#: S-E3, one-shot pruning: the take sits outside any loop.
SHOT_PUMP = """\
    class SPump:
        def __init__(self):
            self.cbs = []

        def register(self, cb):
            self.cbs.append(cb)

        def poll(self):
            cb = self.cbs.pop()
            cb()
"""

#: Sched-only control: ``poll`` and ``tick`` share ``Hub.count``, which the
#: project loop never covers, so the sched candidate survives the merge.
MERGE_HUB = """\
    class Hub:
        def __init__(self):
            self._ready = []
            self.count = 0

        def call_soon(self, cb):
            self._ready.append(cb)

        def poll(self):
            for cb in self._ready:
                cb()
            self.count += 1

        def run(self):
            while 1:
                cb = self._ready.pop()
                cb()
"""

WORK = """\
    from fx.hub import Hub


    class Box:
        def __init__(self):
            self.n = 0

        def tick(self):
            self.n += 1

        def tock(self):
            self.n += 2

        def arm(self, hub):
            hub.call_soon(self.tick)
            hub.call_soon(self.tock)


    def setup():
        h = Hub()
        b = Box()
        b.arm(h)
        h.run()
"""

PWORK = """\
    from fx.pump import Pump


    class Tank:
        def __init__(self):
            self.level = 0

        def fill(self):
            self.level += 1

        def drain(self):
            self.level -= 1

        def arm(self, pump):
            pump.register(self.fill)
            pump.register(self.drain)


    def setup():
        p = Pump()
        t = Tank()
        t.arm(p)
"""

MERGE_WORK = """\
    from fx.hub import Hub


    class Box:
        def __init__(self, hub):
            self.n = 0
            self.hub = hub

        def tick(self):
            self.n += 1
            self.hub.count += 1

        def tock(self):
            self.n += 2

        def arm(self, hub):
            hub.call_soon(self.tick)
            hub.call_soon(self.tock)


    def setup():
        h = Hub()
        b = Box(h)
        b.arm(h)
        h.run()
"""

#: The loop structure deleted (§6.1 structure row): ``run`` keeps its name
#: but no longer loops, so the control cannot emit on the loop.
NO_LOOP_HUB = LOOP_HUB.replace(
    "        def run(self):\n            while 1:\n"
    "                cb = self._ready.pop()\n                cb()\n",
    "        def run(self):\n            pass\n")

#: The dispatch structure deleted (§6.1 structure row): ``poll`` keeps its
#: name but no longer dispatches, so the control cannot emit on it.
NO_DISPATCH_PUMP = PUMP.replace(
    "        def poll(self):\n            for cb in self.cbs:\n"
    "                cb()\n",
    "        def poll(self):\n            pass\n")

assert "while 1" not in NO_LOOP_HUB and "def run" in NO_LOOP_HUB
assert "for cb in" not in NO_DISPATCH_PUMP and "def poll" in NO_DISPATCH_PUMP

BUNDLES = {
    "plain": {"fx/__init__.py": "", "fx/box.py": PLAIN_BOX},
    "backlog": {"fx/__init__.py": "", "fx/hub.py": BACKLOG_HUB,
                "fx/work.py": WORK},
    "hub2": {"fx/__init__.py": "", "fx/hub.py": LOOP_HUB, "fx/work.py": WORK},
    "nofill": {"fx/__init__.py": "", "fx/hub.py": NOFILL_HUB},
    "pump": {"fx/__init__.py": "", "fx/pump.py": PUMP, "fx/pwork.py": PWORK},
    "nodisp": {"fx/__init__.py": "", "fx/pump.py": NODISP_PUMP},
    "thread": {"fx/__init__.py": "", "fx/pump.py": THREAD_PUMP},
    "once": {"fx/__init__.py": "", "fx/pump.py": ONCE_PUMP},
    "shot": {"fx/__init__.py": "", "fx/pump.py": SHOT_PUMP},
    "hubm": {"fx/__init__.py": "", "fx/hub.py": MERGE_HUB,
             "fx/work.py": MERGE_WORK},
    "pkg2hub": {"fxa/__init__.py": "", "fxa/hub.py": LOOP_HUB,
                "fxb/__init__.py": "",
                "fxb/work.py": WORK.replace("from fx.hub import Hub",
                                            "from fxa.hub import Hub")},
    "pkg2pump": {"pxa/__init__.py": "", "pxa/pump.py": PUMP,
                 "pxb/__init__.py": "",
                 "pxb/pwork.py": PWORK.replace("from fx.pump import Pump",
                                               "from pxa.pump import Pump")},
    "noloop": {"fx/__init__.py": "", "fx/hub.py": NO_LOOP_HUB,
               "fx/work.py": WORK},
    "nodisp-pump": {"fx/__init__.py": "", "fx/pump.py": NO_DISPATCH_PUMP,
                    "fx/pwork.py": PWORK},
}


def write_bundle(root: Path, files: dict) -> None:
    for rel, text in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(textwrap.dedent(text))
