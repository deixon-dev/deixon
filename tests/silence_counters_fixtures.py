"""Constructed fixtures for the 0.8.0 D2 silence counters (``test_silence_counters_*.py``).

Every builder writes a small synthetic package to a directory and returns the root; nothing is
imported or run. The project-loop ``HUB``/``TRANSPORT`` strings and the caller-step ``IOLOOP`` shape
are reused from their committed tests rather than duplicated. Builders stay on the
pre-D2 engine API only, so the item-9 golden capture can run them against the base engine.
"""

import textwrap
from pathlib import Path

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.survey.policy import write_first_look
from deixon_engine.survey.slices import propose_slices
from test_detect_eab8 import CALLS, IOLOOP, SERVER
from test_project_loops_204a import HUB, TRANSPORT
from test_sched import TWO_CB


def write_tree(root, files: dict) -> Path:
    root = Path(root)
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    return root


def facts_of(root) -> object:
    return concurrency_facts(build_index(str(root)))


def propose_of(root, **kw) -> object:
    kw.setdefault("patterns", None)
    kw.setdefault("history_root", None)
    return propose_slices(build_index(str(root)), root=str(root), **kw)


def table_tree(root) -> Path:
    """25 accessors on one state plus a multi-window method (items 1-3, 7): pairs, accesses."""
    gets = "".join(f"    def get{i:02d}(self, k):\n        return self.rows.get(k)\n" for i in range(13))
    puts = "".join(f"    def put{i:02d}(self, k, v):\n        self.rows[k] = v\n" for i in range(12))
    multi = "".join(f"        if k in self.rows:\n            self.rows[k] = {i}\n        v{i} = self.rows.get(k)\n"
                    f"        self.rows[k] = v{i}\n" for i in range(8))
    src = ("import threading\n\n\nclass Table:\n    def __init__(self):\n        self.rows = {}\n"
           "        self._t = threading.Thread(target=self._bg)\n        self._t.start()\n"
           "    def _bg(self):\n        self.rows.clear()\n" + gets + puts +
           "    def multi(self, k):\n" + multi + "        return self.rows.get(k)\n")
    return write_tree(root, {"pkg/__init__.py": "", "pkg/table.py": src})


def caller_rmw_tree(root) -> Path:
    """8 read-call-write methods plus a thread reader (item 2): caller pairs stay reachable."""
    rmw = "".join(f"    def bump{i}(self):\n        n = self.count + {i}\n        self._note(n)\n"
                 f"        self.count = n\n" for i in range(8))
    src = ("import threading\n\n\nclass Gen:\n    def __init__(self):\n        self.count = 0\n"
           "        self._t = threading.Thread(target=self._net)\n        self._t.start()\n"
           "    def _net(self):\n        return self.count\n    def _note(self, n):\n        return n\n" + rmw)
    return write_tree(root, {"pkg/__init__.py": "", "pkg/gen.py": src})


def caller_erase_tree(root) -> Path:
    """8 atomic ``+=`` writers plus a thread reader (item 2 erasure companion): the caller pairs
    are sampled, then erased as GIL-unreachable on a surviving cross-context record."""
    ticks = "".join(f"    def tick_{c}(self):\n        self.ticks += {i}\n" for i, c in enumerate("abcdefgh"))
    src = ("import threading\n\n\nclass Gen:\n    def __init__(self):\n        self.ticks = 0\n"
           "        self._t = threading.Thread(target=self._net)\n        self._t.start()\n"
           "    def _net(self):\n        return self.ticks\n" + ticks)
    return write_tree(root, {"pkg/__init__.py": "", "pkg/gen.py": src})


def caller_vanish_tree(root) -> Path:
    """4 double-store writers, no thread (C-A3): a caller-caller-kind record erased whole."""
    meths = "".join(f"    def set_{c}(self):\n        self.mode = {i}\n        self.mode = {i + 100}\n"
                   for i, c in enumerate("abcd"))
    src = "class Gen:\n    def __init__(self):\n        self.mode = 0\n" + meths
    return write_tree(root, {"pkg/__init__.py": "", "pkg/gen.py": src})


def caller_vanish_twin_tree(root) -> Path:
    """The vanish shape with a call between the stores: reachable, so it survives (C-A3 control)."""
    meths = "".join(f"    def set_{c}(self):\n        self.mode = {i}\n        self._note()\n"
                   f"        self.mode = {i + 100}\n" for i, c in enumerate("abcd"))
    src = ("class Gen:\n    def __init__(self):\n        self.mode = 0\n    def _note(self):\n        return 0\n" + meths)
    return write_tree(root, {"pkg/__init__.py": "", "pkg/gen.py": src})


def sched_wide_tree(root, n: int = 12) -> Path:
    """A ``sched:`` loop with ``n`` callbacks (items 1-3 loop companions): pairs, accesses and
    caller steps all bind."""
    ticks = "".join(f"    def tick{i}(self):\n        self.n += {i}\n" for i in range(n))
    regs = "".join(f"        sched.register(self.tick{i})\n" for i in range(n))
    work = ("from pkg.sched import Sched\n\n\nclass Box:\n    def __init__(self):\n        self.n = 0\n" + ticks +
            "\n    def arm(self, sched):\n" + regs +
            "\n    def teardown(self, sched):\n        sched.reset()\n        self.n = 0\n\n\ndef setup():\n"
            "    s = Sched()\n    b = Box()\n    b.arm(s)\n")
    return write_tree(root, {"pkg/__init__.py": "", "pkg/sched.py": TWO_CB["pkg/sched.py"],
                             "pkg/work.py": work})


def sched_small_tree(root) -> Path:
    """Two callbacks on a ``sched:`` loop (item 8): every loop counter quiet."""
    return write_tree(root, {"pkg/__init__.py": "", **TWO_CB})


def ploop_wide_tree(root, n: int = 12) -> Path:
    """The Hub loop with ``n`` reader callbacks (items 1-3 loop companions): pairs and accesses
    bind; no caller steps, so the step counter stays quiet here."""
    reads = "".join(f"        def on_readable{i}(self, fd):\n            chan = self._fd_to_chan[fd]\n"
                    f"            other = self._fd_to_chan[fd]\n            chan.read(other)\n" for i in range(n))
    regs = "".join(f"                    add_reader(fd, self.on_read{i}, fd)\n" for i in range(n))
    treads = "".join(f"        def on_read{i}(self, fd):\n            self.cycle.on_readable{i}(fd)\n"
                    for i in range(n))
    transport = ("    class Poller:\n        def __init__(self):\n            self._fd_to_chan = {}\n"
                 "            self._chans = []\n        def _register(self, chan, fd):\n"
                 "            self._fd_to_chan[fd] = chan\n        def on_poll_start(self):\n"
                 "            for chan in self._chans:\n                self._register(chan, chan.fd)\n" + reads +
                 "\n    class Transport:\n        def __init__(self):\n            self.cycle = Poller()\n"
                 "        def register_with_event_loop(self, connection, loop):\n"
                 "            cycle = self.cycle\n            cycle_poll_start = cycle.on_poll_start\n"
                 "            add_reader = loop.add_reader\n            def on_poll_start():\n"
                 "                cycle_poll_start()\n                for fd in (3, 4):\n" + regs +
                 "            loop.on_tick.add(on_poll_start)\n" + treads)
    return write_tree(root, {"pkg/__init__.py": "", "pkg/loop/__init__.py": "",
                             "pkg/transport/__init__.py": "", "pkg/loop/hub.py": HUB,
                             "pkg/transport/redis.py": transport})


def ploop_small_tree(root) -> Path:
    """The Hub loop with two callbacks (item 8): every loop counter quiet."""
    return write_tree(root, {"pkg/__init__.py": "", "pkg/loop/__init__.py": "",
                             "pkg/transport/__init__.py": "", "pkg/loop/hub.py": HUB,
                             "pkg/transport/redis.py": TRANSPORT})


def costop_tree(root, n: int = 8) -> Path:
    """A caller-only loop candidate with ``n`` + 1 steps (C-A2): the kept sample IS the step
    head, so the pairs note covers it and no step note fires."""
    stops = "".join(f"        def stop{i}(self):\n            for fd in list(self.sockets):\n"
                    f"                self.loop.remove_handler(fd)\n" for i in range(n))
    server = SERVER.format(call=CALLS).rstrip("\n") + "\n" + stops
    return write_tree(root, {"pkg/__init__.py": "", "pkg/loop/__init__.py": "", "pkg/app/__init__.py": "",
                             "pkg/loop/ioloop.py": IOLOOP, "pkg/app/server.py": server})


def bank_tree(root, n: int = 14) -> Path:
    """One class with ``n`` racy attributes (item 4): ``n`` same-subsystem proposals, the top one
    collecting every other as kin."""
    attrs = "".join(f"        self.a{i:02d} = 0\n" for i in range(n))
    reads = "".join(f"        x{i} = self.a{i:02d}\n" for i in range(n))
    writes = "".join(f"    def set{i:02d}(self, v):\n        self.a{i:02d} = v\n" for i in range(n))
    src = ("import threading\n\n\nclass Bank:\n    def __init__(self):\n" + attrs +
           "        self._t = threading.Thread(target=self._run)\n        self._t.start()\n"
           "    def _run(self):\n" + reads + "        return x00\n" + writes)
    return write_tree(root, {"pkg/__init__.py": "", "pkg/bank.py": src})


def bank_policy(root, *, depth_threshold: float = 3.0, screen_slices: int = 4) -> None:
    """The person's tighter first look for the kin tests (both values weaker than default)."""
    write_first_look(Path(root), decided_by={"action": "accept", "request_id": "d2-test",
                                             "client": "d2-test"},
                     depth_threshold=depth_threshold, screen_slices=screen_slices)


_CLAIM_SENTS = ["Adds the entry in a thread-safe way.", "Blocks until the write lands.",
                "Empties the staging buffer atomically.", "Guarantees exactly-once delivery.",
                "At least once per call the indexes sync."]


def pool_tree(root) -> Path:
    """A pool whose involved functions state 15 thread-safety sentences (item 5)."""
    doc = '"""' + " ".join(_CLAIM_SENTS) + '"""'
    meths = "".join(f"    def worker{i}(self, k):\n        {doc}\n        return self.items.get(k)\n"
                   for i in range(3))
    src = ("import threading\n\n\nclass Pool:\n    def __init__(self):\n        self.items = {}\n"
           "        self._t = threading.Thread(target=self._reap)\n        self._t.start()\n"
           "    def _reap(self):\n        self.items.clear()\n" + meths +
           "    def store(self, k, v):\n        self.items[k] = v\n")
    return write_tree(root, {"pkg/__init__.py": "", "pkg/pool.py": src})


def struct_tree(root) -> Path:
    """A co-write class whose writers state 15 thread-safety sentences (item 6). None matches
    ``index/structure.py`` ``INV`` (no always/never/every/...), so ``structural_hints`` keeps all."""
    doc = '"""' + " ".join(_CLAIM_SENTS) + '"""'
    writers = "".join(f"    def add{i}(self, uid, name):\n        {doc}\n"
                      f"        self.by_id[uid] = name\n        self.by_name[name] = uid\n" for i in range(3))
    src = ("class Users:\n    def __init__(self):\n        self.by_id = {}\n        self.by_name = {}\n" + writers)
    return write_tree(root, {"pkg/__init__.py": "", "pkg/users.py": src})


def small_race_tree(root) -> Path:
    """Two read-then-write methods plus a thread reader (item 8): main and caller paths quiet."""
    src = ("import threading\n\n\nclass Gen:\n    def __init__(self):\n        self.count = 0\n"
           "        self._t = threading.Thread(target=self._net)\n        self._t.start()\n"
           "    def _net(self):\n        return self.count\n    def _note(self, n):\n        return n\n"
           "    def bump_a(self):\n        n = self.count + 1\n        self._note(n)\n        self.count = n\n"
           "    def bump_b(self):\n        n = self.count + 2\n        self._note(n)\n        self.count = n\n")
    return write_tree(root, {"pkg/__init__.py": "", "pkg/gen.py": src})


def small_process_tree(root) -> Path:
    """A parent/child counter (item 8): the ``ProcessCandidate`` copy path quiet."""
    src = ('"""Minimal process sharing. Never imported or run."""\nimport multiprocessing\n\n'
           'SPAWN = multiprocessing.get_context("spawn")\n\n\ndef bump(counter):\n'
           "    counter.value += 1\n\n\ndef main():\n"
           '    counter = multiprocessing.Value("i", 0)\n'
           "    p = SPAWN.Process(target=bump, args=(counter,))\n    p.start()\n"
           "    counter.value += 1\n    p.join()\n")
    return write_tree(root, {"pkg/__init__.py": "", "pkg/cli.py": src})
