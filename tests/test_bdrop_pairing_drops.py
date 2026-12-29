"""B-drop: pairing and proposal drops named, kept where readers look (0.8.0 W2-03..W2-08).

The §5 battery and §6.2 goldens of the accepted B-drop design (tool branch
``work/fm-w2-bdrop-design`` at ``6512a35``): every row below mirrors the design's §5 table,
and each item fails if its own clause is removed (§6.1). Fixtures are constructed ``fx.*``
packages written to ``tmp_path``, read statically and never run. Wording-shape rows for
W2-03…W2-06 ride beside the D9 rows in ``test_proposal_drop_notes.py``.
"""

import textwrap
from pathlib import Path

import pytest

import deixon_engine.index.concurrency as conc
from deixon_engine.index.concurrency import (
    Access, Candidate, ConcurrencyFacts, Context, concurrency_facts)
from deixon_engine.index.python import build_index
from deixon_engine.survey import slices as S
from deixon_engine.survey.slices import propose_slices


def _write(root: Path, files: dict) -> Path:
    root = Path(root)
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    return root


def _facts(root: Path):
    return concurrency_facts(build_index(str(root)))


def _cand(facts, state: str):
    return next(c for c in facts.candidates if c.state == state)


def _propose(root: Path, facts=None):
    idx = build_index(str(root))
    kw = {} if facts is None else {"facts": facts}
    return propose_slices(idx, root=str(root), patterns=None, history_root=None, limit=None, **kw)


def _pair_fnlines(c) -> set:
    return {(a.function, a.line, a.rw) for p in c.pairs for a in p}


def _cpair_fnlines(c) -> set:
    return {(a.function, a.line, a.rw) for p in c.caller_pairs for a in p}


# ---------------------------------------------------------------- W2-03 fixtures

SESSION = '''\
import threading


class Session:
    def __init__(self):
        self.ready = False

    def _touch(self, v):
        self.ready = v


class Service:
    def __init__(self):
        self.shared = Session()
        self._a = threading.Thread(target=self._run_a)
        self._b = threading.Thread(target=self._run_b)
        self._a.start()
        self._b.start()

    def _run_a(self):
        s = Session()
        s._touch(True)
        self.shared._touch(True)

    def _run_b(self):
        s = Session()
        s._touch(False)
        self.shared._touch(False)
'''


def session_tree(root: Path) -> Path:
    """Two threads fresh-fill their own ``fx.Session`` and share one: the fresh fills drop
    (private owners across contexts) while the shared puts survive with the drop named."""
    return _write(root, {"fx/__init__.py": "", "fx/session.py": SESSION})


SESSION_LONELY = '''\
import threading


class Session:
    def __init__(self):
        self.ready = False

    def _touch(self, v):
        self.ready = v


class Service:
    def __init__(self):
        self._a = threading.Thread(target=self._run_a)
        self._b = threading.Thread(target=self._run_b)
        self._a.start()
        self._b.start()

    def _run_a(self):
        s = Session()
        s._touch(True)

    def _run_b(self):
        s = Session()
        s._touch(False)
'''


def session_lonely_tree(root: Path) -> Path:
    """Fresh fills only: every pair drops, no candidate survives, the facts result names it."""
    return _write(root, {"fx/__init__.py": "", "fx/session.py": SESSION_LONELY})


SESSION_SAME_CTX = '''\
class Session:
    def __init__(self):
        self.ready = False

    def touch_a(self, v):
        self.ready = v

    def touch_b(self, v):
        self.ready = v


def fill_a(v):
    s = Session()
    s.touch_a(v)


def fill_b(v):
    s = Session()
    s.touch_b(v)
'''


def session_same_ctx_tree(root: Path) -> Path:
    """One context (caller only): two writers through fresh locals pair as unknown does."""
    return _write(root, {"fx/__init__.py": "", "fx/session.py": SESSION_SAME_CTX})


def session_wide_tree(root: Path, touches: int = 3) -> Path:
    """Two threads calling ``touches`` fresh-held methods each, plus a shared survivor: many
    dropped access pairs aggregate to one naming per (owner, context pair)."""
    meths = "".join(f"    def _touch{i}(self, v):\n        self.ready = v\n"
                        for i in range(touches))
    touch_a = "\n".join(f"        s._touch{i}({i})" for i in range(touches))
    touch_b = "\n".join(f"        s._touch{i}({i})" for i in range(touches))
    src = ("import threading\n\n\nclass Session:\n    def __init__(self):\n"
           "        self.ready = False\n" + meths + "\n\nclass Service:\n"
           "    def __init__(self):\n        self.shared = Session()\n"
           "        self._a = threading.Thread(target=self._run_a)\n"
           "        self._b = threading.Thread(target=self._run_b)\n"
           "        self._a.start()\n        self._b.start()\n"
           "    def _run_a(self):\n        s = Session()\n" + touch_a
           + "\n        self.shared._touch0(True)\n"
           "    def _run_b(self):\n        s = Session()\n" + touch_b
           + "\n        self.shared._touch0(False)\n")
    return _write(root, {"fx/__init__.py": "", "fx/session.py": src})


PP_PLAIN = '''\
"""Plain parent-parent pairs across caller and thread contexts (B6 direct-test base)."""
import multiprocessing
import threading

SPAWN = multiprocessing.get_context("spawn")


def child_touch(v):
    v.value += 1


def helper(v):
    v.value = 2


def run_pp():
    v = multiprocessing.Value("i", 0)
    p = SPAWN.Process(target=child_touch, args=(v,))
    p.start()

    def _worker():
        v.value = 3

    t = threading.Thread(target=_worker)
    t.start()
    v.value = 1
    helper(v)
    t.join()
    p.join()
'''


def pp_plain_tree(root: Path) -> Path:
    """A process-shared counter with concurrent caller and thread parent writes."""
    return _write(root, {"fx/__init__.py": "", "fx/pp.py": PP_PLAIN})


# ------------------------------------------------------------------ W2-03 rows

def test_w2_03_private_owner_drop_named_on_the_survivor(tmp_path):
    c = _cand(_facts(session_tree(tmp_path / "t")), "fx.session.Session.ready")
    assert c.kind == "cross-context"
    assert _pair_fnlines(c) == {("fx.session.Session._touch", 9, "write")}
    assert c.pairs_total == 1 and c.score == 5 and c.gil == "no-window"
    a, b = "thread:fx.session.Service._run_a", "thread:fx.session.Service._run_b"
    assert c.notes == [
        "every conflicting pair is the same code reached from two contexts",
        f"private owner fresh:fx.session.Session@fx/session.py:21 in two contexts ({a}, {b}): "
        f"2 pair(s) dropped (an object only one context can reach)",
        f"private owner fresh:fx.session.Session@fx/session.py:26 in two contexts ({a}, {b}): "
        f"2 pair(s) dropped (an object only one context can reach)",
    ]


def test_w2_03_no_survivor_recorded_on_the_facts_result(tmp_path):
    facts = _facts(session_lonely_tree(tmp_path / "t"))
    assert facts.candidates == []
    a, b = "thread:fx.session.Service._run_a", "thread:fx.session.Service._run_b"
    assert facts.process_facts.get("private_owner_dropped") == [
        {"state": "fx.session.Session.ready", "owner": "fresh:fx.session.Session@fx/session.py:20",
         "contexts": [a, b], "count": 1},
        {"state": "fx.session.Session.ready", "owner": "fresh:fx.session.Session@fx/session.py:24",
         "contexts": [a, b], "count": 1},
    ]


def test_w2_03_same_context_control_pairs_as_unknown(tmp_path):
    facts = _facts(session_same_ctx_tree(tmp_path / "t"))
    (c,) = facts.candidates
    assert c.kind == "caller-caller" and c.contexts == ["caller", "caller"]
    assert _pair_fnlines(c) == {("fx.session.Session.touch_a", 6, "write"),
                                ("fx.session.Session.touch_b", 9, "write")}
    assert c.notes == [] and c.score == 1 and c.gil == "no-window"
    assert c.caller_caller and _cpair_fnlines(c) == _pair_fnlines(c)
    assert (c.pairs_total, c.caller_pairs_total, c.accesses_total) == (1, 1, len(c.accesses))
    assert facts.process_facts.get("private_owner_dropped", []) == []


def test_w2_03_b6_reason_split_direct(tmp_path):
    """No fixture routes private owners to the B6 path (a fresh: owner needs ``recv == self``
    while a process-shared touch goes through the held object), so the split is proved
    directly: real B6 parent accesses with private owners injected take the new reason."""
    root = pp_plain_tree(tmp_path / "t")
    an = conc._Analysis(build_index(str(root)))
    facts = an.run(None)
    assert facts.process_facts.get("parent_parent_dropped", []) == []
    xs = [x for x in an.raw_process_shared["fx.pp.run_pp.v@17"] if x[1].sharing[0] == "parent"]
    by_ctx: dict = {}
    for x in xs:
        by_ctx.setdefault(x[0].id, []).append(x)
    assert {"caller", "thread:fx.pp.run_pp._worker"} <= set(by_ctx)
    x = next(x for x in by_ctx["caller"] if x[1].rw == "write")
    y = next(y for y in by_ctx["thread:fx.pp.run_pp._worker"] if y[1].rw == "write")
    assert an._pair_kind(x, y) == "hard"
    site = "fresh:fx.pp.Box@fx/pp.py:99"
    xp = x[:5] + (frozenset({site}),) + x[6:]
    yp = y[:5] + (frozenset({site}),) + y[6:]
    assert an._pair_kind(xp, yp) == "private"
    out: list = []
    an._parent_parent_pairs("fx.pp.run_pp.v@17", xs, [(xp, yp)], False, "a shared-memory object",
                            None, out)
    assert out == []
    (rec,) = an._pp_drops
    assert rec == {"state": "fx.pp.run_pp.v@17", "functions": sorted({x[2], y[2]}),
                   "contexts": ["caller", "thread:fx.pp.run_pp._worker"],
                   "reason": "private owners across contexts"}


def test_w2_03_wide_state_names_once_per_owner_and_context_pair(tmp_path):
    c = _cand(_facts(session_wide_tree(tmp_path / "t")), "fx.session.Session.ready")
    priv = [n for n in c.notes if n.startswith("private owner ")]
    assert len(priv) == 2                               # two owners x one context pair
    tail = "12 pair(s) dropped (an object only one context can reach)"
    assert all(n.endswith(tail) for n in priv)
    assert "fresh:fx.session.Session@fx/session.py:" in priv[0]
    # one naming per owner, never per access pair
    assert priv[0] != priv[1]


# ---------------------------------------------------------------- W2-04 fixtures

WIDGET_PROTO = '''\
class Widget:
    def __init__(self):
        self.level = 0

    def poke(self, d):
        self.level = self.level + d

    def reset(self):
        if self.level:
            self._log()
            self.level = 0

    def _log(self):
        return 1
'''

WIDGET_THREADED = '''\
import threading

from fx.proto import Widget


class Holder:
    def __init__(self, widget):
        self.widget = widget

    def start(self):
        threading.Thread(target=self.reader).start()
        threading.Thread(target=self.writer).start()

    def reader(self):
        while True:
            self.widget.poke(1)

    def writer(self):
        while True:
            self.widget.poke(2)


def connect():
    w = Widget()
    return Holder(w)
'''


def widget_tree(root: Path) -> Path:
    """Hard thread pairs plus escaped caller pairs: the caller pokes and resets directly
    while two threads share one holder. The thread windows never switch; only the
    caller-only ``reset`` does, so folding the kept sample back would flip the verdict."""
    return _write(root, {"fx/__init__.py": "", "fx/proto.py": WIDGET_PROTO,
                         "fx/threaded.py": WIDGET_THREADED})


SCRIPT_LIB = '''\
import threading


class Counter:
    def __init__(self):
        self.n = 0

    def bump(self):
        self.n = self.n + 1

    def calibrate(self):
        if self.n:
            self._log()
            self.n = 0

    def _log(self):
        return 1

    def start(self):
        threading.Thread(target=self._run_a).start()
        threading.Thread(target=self._run_b).start()

    def _run_a(self):
        self.bump()

    def _run_b(self):
        self.bump()
'''

SCRIPT_BENCH = '''\
"""A benchmark outside the package. Never imported or run."""
import threading

from fx.lib import Counter


def main():
    c = Counter()
    t = threading.Thread(target=c.calibrate)
    t.start()
    t.join()
'''


def script_tree(root: Path) -> Path:
    """Package threads race hard while a script thread calibrates: the script-side pairs
    drop from the record into the kept script sample."""
    return _write(root, {"fx/__init__.py": "", "fx/lib.py": SCRIPT_LIB,
                         "bench/run_bench.py": SCRIPT_BENCH})


SCRIPT_ONLY_LIB = '''\
class Counter:
    def __init__(self):
        self.n = 0

    def bump(self):
        self.n = self.n + 1

    def read(self):
        return self.n
'''

SCRIPT_ONLY_BENCH = '''\
"""A benchmark outside the package. Never imported or run."""
import threading

from fx.lib import Counter


def main():
    c = Counter()
    t = threading.Thread(target=c.bump)
    t.start()
    t.join()
'''


def script_only_tree(root: Path) -> Path:
    """Only the script's thread conflicts with the caller: script_only, kept samples empty."""
    return _write(root, {"fx/__init__.py": "", "fx/lib.py": SCRIPT_ONLY_LIB,
                         "bench/run_bench.py": SCRIPT_ONLY_BENCH})


ESCAPED_ONLY_PROTO = '''\
class Widget:
    def __init__(self):
        self.level = 0

    def poke(self, d):
        self.level = self.level + d
'''

ESCAPED_ONLY_THREADED = '''\
import threading

from fx.proto import Widget


class Holder:
    def __init__(self, widget):
        self.widget = widget

    def start(self):
        threading.Thread(target=self.reader).start()

    def reader(self):
        while True:
            self.widget.poke(1)


def connect():
    w = Widget()
    return Holder(w)
'''


def escaped_only_tree(root: Path) -> Path:
    """Caller pokes directly against one owned thread: owner_only, kept samples empty."""
    return _write(root, {"fx/__init__.py": "", "fx/proto.py": ESCAPED_ONLY_PROTO,
                         "fx/threaded.py": ESCAPED_ONLY_THREADED})


PLAIN_LIB = '''\
import threading


class Counter:
    def __init__(self):
        self.n = 0

    def _bump(self, d):
        self.n = self.n + d

    def start(self):
        threading.Thread(target=self._run_a).start()
        threading.Thread(target=self._run_b).start()

    def _run_a(self):
        self._bump(1)

    def _run_b(self):
        self._bump(2)
'''


def plain_tree(root: Path) -> Path:
    """Two threads, no owners and no scripts: nothing escapes, nothing is kept."""
    return _write(root, {"fx/__init__.py": "", "fx/lib.py": PLAIN_LIB})


# ------------------------------------------------------------------ W2-04 rows

def test_w2_04_escaped_pairs_kept_with_counts(tmp_path):
    c = _cand(_facts(widget_tree(tmp_path / "t")), "fx.proto.Widget.level")
    assert c.kind == "cross-context" and not c.owner_only and not c.depends_on_sharing
    assert len(c.pairs) == c.pairs_total == 1          # the hard pair, intact
    assert len(c.escaped_pairs) == c.escaped_pairs_total == 3
    assert {(a.function, a.line, a.rw) for p in c.escaped_pairs for a in p} == {
        ("fx.proto.Widget.poke", 6, "read"), ("fx.proto.Widget.poke", 6, "write"),
        ("fx.proto.Widget.reset", 9, "read"), ("fx.proto.Widget.reset", 11, "write")}
    assert c.owners == ["fx.threaded.Holder.widget"]
    assert c.script_pairs == [] and c.script_pairs_total == 0
    assert ("12 more pair(s) need an object used outside its owner "
            "(fx.threaded.Holder.widget): kept in escaped_pairs (3 total)") in c.notes
    assert not any(n.endswith(": not counted") for n in c.notes)


def test_w2_04_readers_consume_the_kept_sample_as_a_rank_signal(tmp_path):
    root = widget_tree(tmp_path / "t")
    facts = _facts(root)
    c = _cand(facts, "fx.proto.Widget.level")
    # verdicts pinned: folding the kept sample back in would move every one of these
    assert c.gil == "unreachable"
    assert c.contexts == ["thread:fx.threaded.Holder.reader", "thread:fx.threaded.Holder.writer"]
    assert c.score == 2 and c.question == "" and facts.questions == []
    assert [(w.function, w.switch) for w in c._all_windows] == [("fx.proto.Widget.poke", False)]
    (p,) = _propose(root)
    assert p.state == ["fx.proto.Widget.level"] and p.score == 0.843
    assert sorted(p.functions) == ["fx.proto.Widget.poke", "fx.proto.Widget.reset"]
    assert p.properties == ["lost update"] and p.status == "open" and not p.eligible
    [race] = [s for s in p.signals if s.kind == "race"]
    assert race.detail.endswith("; kept escaped pairs: 3 of 3 shown (sharing-gated rank signal: "
                                "they race only if code uses an owner's object outside it)")


def test_w2_04_no_escaped_pair_control_is_byte_identical(tmp_path):
    root = plain_tree(tmp_path / "t")
    facts = _facts(root)
    (c,) = facts.candidates
    assert (c.state, c.kind) == ("fx.lib.Counter.n", "cross-context")
    assert c.escaped_pairs == [] and c.escaped_pairs_total == 0
    assert c.script_pairs == [] and c.script_pairs_total == 0
    assert c.notes == ["every conflicting pair is the same code reached from two contexts",
                       "every read-then-write of this item has no switch point in between"]
    assert (c.pairs_total, c.accesses_total, c.score) == (1, 4, 2) and c.gil == "unreachable"
    (p,) = _propose(root)
    assert p.score == 0.739 and p.functions == ["fx.lib.Counter._bump"]
    assert "kept escaped pairs" not in p.signals[0].detail
    assert "kept script-side pairs" not in p.signals[0].detail


def test_w2_04_mixed_script_pairs_kept_keyed_to_their_entry(tmp_path):
    facts = _facts(script_tree(tmp_path / "t"))
    assert facts.script_files == ["bench/run_bench.py"]
    c = _cand(facts, "fx.lib.Counter.n")
    assert not c.script_only and not c.depends_on_sharing
    assert len(c.pairs) == c.pairs_total == 1          # the package pairs, intact
    assert len(c.script_pairs) == c.script_pairs_total == 2
    assert {(a.function, a.line, a.rw) for p in c.script_pairs for a in p} == {
        ("fx.lib.Counter.bump", 9, "read"), ("fx.lib.Counter.bump", 9, "write"),
        ("fx.lib.Counter.calibrate", 12, "read"), ("fx.lib.Counter.calibrate", 14, "write")}
    assert c.script_contexts == ["thread:fx.lib.Counter.calibrate"]
    for p in c.script_pairs:                           # keyed to the script_contexts entry
        assert {a.context for a in p} & set(c.script_contexts)
    assert ("script threads not counted (started outside the package): "
            "thread:fx.lib.Counter.calibrate") in c.notes
    (p,) = _propose(script_tree(tmp_path / "t2"))
    assert "fx.lib.Counter.calibrate" in p.functions
    assert p.signals[0].detail.endswith("; kept script-side pairs: 2 of 2 shown "
                                        "(sharing-gated rank signal: script threads "
                                        "thread:fx.lib.Counter.calibrate)")


def test_w2_04_script_only_control_is_byte_identical(tmp_path):
    facts = _facts(script_only_tree(tmp_path / "t"))
    (c,) = facts.candidates
    assert c.script_only and c.depends_on_sharing
    assert len(c.pairs) == c.pairs_total == 1
    assert c.escaped_pairs == [] and c.script_pairs == []
    assert c.script_contexts == ["thread:fx.lib.Counter.bump"]
    assert c.notes == ["script thread: every conflicting pair has a thread started "
                       "outside the package on one side (thread:fx.lib.Counter.bump); it races "
                       "the package only if the script shares the object with another thread",
                       "every read-then-write of this item has no switch point in between"]
    assert (c.score, c.gil) == (0, "unreachable")


def test_w2_04_escaped_only_control_is_byte_identical(tmp_path):
    facts = _facts(escaped_only_tree(tmp_path / "t"))
    (c,) = facts.candidates
    assert c.owner_only and c.depends_on_sharing and c.owners == ["fx.threaded.Holder.widget"]
    assert len(c.pairs) == c.pairs_total == 1
    assert c.escaped_pairs == [] and c.script_pairs == []
    assert c.notes == [
        "every conflicting pair is the same code reached from two contexts",
        "owner: every pair has, on one side, an object held by its owner "
        "(fx.threaded.Holder.widget) that the project builds itself, and on the other the caller "
        "using such an object directly or an owner fed by user code: this races only if code uses "
        "an owner's object outside it",
        "every read-then-write of this item has no switch point in between",
        "own threads: every context touching it is a thread the project starts and hands the "
        "object to (`thread:fx.threaded.Holder.reader` (started at fx/threaded.py:11)), and the "
        "caller context reaches its accesses only through functions those threads run "
        "(fx.proto.Widget.poke); one run of that thread, so the sharing question stays",
    ]
    assert (c.score, c.gil) == (-2, "unreachable")
    (q,) = facts.questions
    assert q.id == c.question and "fx.threaded.Holder.widget" in q.question


# ---------------------------------------------------------------- W2-05 fixtures

def flag_tree(root: Path) -> Path:
    """Eight atomic writers plus a thread reader: caller pairs erased, thread pairs survive."""
    ticks = "\n".join(f"    def tick{i:02d}(self):\n        self.ticks += {i}" for i in range(8))
    src = ("import threading\n\n\nclass Flag:\n    def __init__(self):\n"
           "        self.ticks = 0\n" + ticks
           + "\n    def start(self):\n        threading.Thread(target=self._net).start()\n"
           "    def _net(self):\n        while True:\n            _ = self.ticks\n")
    return _write(root, {"fx/__init__.py": "", "fx/flag.py": src})


def flag_vanish_tree(root: Path) -> Path:
    """Four double-stores, no thread: the caller-caller candidate vanishes whole."""
    src = ("class Flag:\n    def __init__(self):\n        self.mode = 0\n"
           + "\n".join(f"    def set_{c}(self, v):\n        self.mode = v\n"
                           f"        self.mode = v + 1" for c in "abcd"))
    return _write(root, {"fx/__init__.py": "", "fx/flag.py": src})


def flag_twin_tree(root: Path) -> Path:
    """The vanish twin with a call: reachable windows, nothing erased."""
    src = ("class Flag:\n    def __init__(self):\n        self.mode = 0\n"
           "    def _note(self, v):\n        return v\n"
           + "\n".join(f"    def set_{c}(self, v):\n        self.mode = v\n"
                           f"        self.mode = self._note(v) + 1" for c in "abcd"))
    return _write(root, {"fx/__init__.py": "", "fx/flag.py": src})


FLAG_ITER = '''\
import threading


class Tasks:
    def __init__(self):
        self.jobs = {}
        self._lock = threading.Lock()

    def outstanding(self):
        return [fut for fut in self.jobs.values() if not fut.done()]

    def submit(self, job):
        with self._lock:
            self.jobs[job] = job
'''


def flag_iter_tree(root: Path) -> Path:
    """An iteration read raced with a locked write: the iteration rescue keeps the pairs."""
    return _write(root, {"fx/__init__.py": "", "fx/tasks.py": FLAG_ITER})


# ------------------------------------------------------------------ W2-05 rows

def test_w2_05_survivor_names_the_erase_with_its_count(tmp_path):
    c = _cand(_facts(flag_tree(tmp_path / "t")), "fx.flag.Flag.ticks")
    assert c.kind == "cross-context" and c.caller_gil == "unreachable" and not c.caller_caller
    assert c.caller_pairs == [] and c.caller_pairs_total == 64
    assert len(c.pairs) == 6 and c.pairs_total == 8          # the thread pairs, intact
    assert not any(n.startswith("caller-vs-caller") for n in c.notes)
    assert ("caller pairs erased from scoring (GIL verdict unreachable): 64 pair(s) dropped; "
            "caller_pairs_total is the pre-erase count") in c.notes


def test_w2_05_dropped_candidate_named_on_the_facts_result(tmp_path):
    facts = _facts(flag_vanish_tree(tmp_path / "t"))
    assert facts.candidates == []
    assert facts.process_facts.get("caller_caller_dropped") == [
        {"state": "fx.flag.Flag.mode",
         "functions": ["fx.flag.Flag.set_a", "fx.flag.Flag.set_b", "fx.flag.Flag.set_c",
                       "fx.flag.Flag.set_d"],
         "caller_pairs_total": 28}]


def test_w2_05_reachable_twin_control_is_byte_identical(tmp_path):
    facts = _facts(flag_twin_tree(tmp_path / "t"))
    (c,) = facts.candidates
    assert (c.state, c.kind) == ("fx.flag.Flag.mode", "caller-caller")
    assert (c.gil, c.caller_gil, c.caller_caller, c.score) == ("reachable", "reachable", True, 5)
    assert len(c.pairs) == len(c.caller_pairs) == 6
    assert (c.pairs_total, c.caller_pairs_total) == (28, 28)
    assert c.notes == ["6 of 28 conflicting pairs shown (ranked sample); 22 unlisted",
                       "caller-vs-caller: 6 of 28 pairs shown (ranked sample); 22 unlisted"]
    assert "caller_caller_dropped" not in facts.process_facts


def test_w2_05_iteration_rescue_control_is_byte_identical(tmp_path):
    facts = _facts(flag_iter_tree(tmp_path / "t"))
    (c,) = facts.candidates
    assert (c.state, c.kind) == ("fx.tasks.Tasks.jobs", "caller-caller")
    assert (c.gil, c.caller_gil, c.caller_caller, c.score) == ("reachable", "reachable", True, 5)
    assert len(c.pairs) == len(c.caller_pairs) == c.pairs_total == c.caller_pairs_total == 1
    assert c.notes == ["every write holds fx.tasks.Tasks._lock; only unlocked reads lack it",
                       "every read-then-write of this item has no switch point in between",
                       "iteration of fx.tasks.Tasks.jobs spans switch points (mutation during "
                       "iteration raises): the caller pairs stay although no single-access window "
                       "switches"]
    assert not any("erased" in n for n in c.notes)
    assert "caller_caller_dropped" not in facts.process_facts


# ---------------------------------------------------------------- W2-06 fixtures

COUNTER = '''\
import threading


class Counter:
    def __init__(self):
        self.n = 0
        self._t = threading.Thread(target=self._bg)
        self._t.start()

    def _bg(self):
        self.n = self.n

    def get(self):
        return self.n

    def set(self, v):
        self.n = v
'''


def counter_tree(root: Path) -> Path:
    """A plain read in one caller function and a write in another, plus a thread."""
    return _write(root, {"fx/__init__.py": "", "fx/counter.py": COUNTER})


COUNTER_LONELY = '''\
class Counter:
    def __init__(self):
        self.n = 0

    def get(self):
        return self.n

    def set(self, v):
        self.n = v
'''


def counter_lonely_tree(root: Path) -> Path:
    """Get and set with no thread: the pair surfaces a caller-caller candidate."""
    return _write(root, {"fx/__init__.py": "", "fx/counter.py": COUNTER_LONELY})


LONE = '''\
import threading


class Counter:
    def __init__(self):
        self.n = 0
        self._t = threading.Thread(target=self._bg)
        self._t.start()

    def _bg(self):
        while True:
            self.n = 1

    def get_a(self):
        return self.n

    def get_b(self):
        return self.n
'''


def lone_tree(root: Path) -> Path:
    """Caller reads only (no writer anywhere in the caller): no caller pair, no note."""
    return _write(root, {"fx/__init__.py": "", "fx/counter.py": LONE})


LOCKEDSPLIT = '''\
import threading


class Counter:
    def __init__(self):
        self.n = 0
        self._lock = threading.Lock()

    def get(self):
        with self._lock:
            return self.n

    def set(self, v):
        with self._lock:
            self.n = v
'''


def lockedsplit_tree(root: Path) -> Path:
    """The get/set split under one common lock: admitted to the sides, dropped in pairing."""
    return _write(root, {"fx/__init__.py": "", "fx/counter.py": LOCKEDSPLIT})


RACE = '''\
import threading


class Counter:
    def __init__(self):
        self.n = 0
        self._t = threading.Thread(target=self._net)
        self._t.start()

    def _net(self):
        while True:
            _ = self.n

    def _note(self, n):
        return n

    def bump_a(self, i):
        n = self.n + i
        self._note(n)
        self.n = n

    def bump_b(self, i):
        n = self.n + i
        self._note(n)
        self.n = n
'''


def race_tree(root: Path) -> Path:
    """Same-function read-then-writes: the pre-W2-06 pairing, unchanged."""
    return _write(root, {"fx/__init__.py": "", "fx/counter.py": RACE})


# ------------------------------------------------------------------ W2-06 rows

def test_w2_06_cross_function_read_write_pair_forms(tmp_path):
    c = _cand(_facts(counter_tree(tmp_path / "t")), "fx.counter.Counter.n")
    assert c.kind == "cross-context" and c.caller_caller and c.caller_gil == "no-window"
    (pair,) = c.caller_pairs
    assert [(a.function, a.rw) for a in pair] == [("fx.counter.Counter.get", "read"),
                                                  ("fx.counter.Counter.set", "write")]
    assert c.caller_pairs_total == 1
    assert ("caller-vs-caller: two user threads in the caller context also conflict on this item "
            "(caller_pairs); that part depends on one object being shared between them") in c.notes
    (p,) = _propose(counter_tree(tmp_path / "t2"))
    assert any(s.kind == "race" and s.source.startswith("concurrency_facts caller-vs-caller")
               for s in p.signals)


def test_w2_06_lone_reader_control_has_no_pair_and_no_note(tmp_path):
    (c,) = _facts(lone_tree(tmp_path / "t")).candidates
    assert c.kind == "cross-context" and not c.caller_caller
    assert c.caller_pairs == [] and c.caller_pairs_total == 0 and c.caller_gil == ""
    assert c.notes == [] and (c.pairs_total, c.score) == (2, 7)


def test_w2_06_common_lock_control_has_no_pair(tmp_path):
    root = lockedsplit_tree(tmp_path / "t")
    assert _facts(root).candidates == []
    an = conc._Analysis(build_index(str(root)))
    an.run(None)
    live = [x for x in an.raw["fx.counter.Counter.n"] if not x[1].construction]
    by_ctx: dict = {}
    for x in live:
        by_ctx.setdefault(x[0].id, []).append(x)
    assert {x[2] for x in by_ctx["caller"]} == {"fx.counter.Counter.get", "fx.counter.Counter.set"}
    assert an._caller_pairs(by_ctx["caller"]) == []


def test_w2_06_same_function_rmw_control_pairs_as_before(tmp_path):
    c = _cand(_facts(race_tree(tmp_path / "t")), "fx.counter.Counter.n")
    assert (c.gil, c.caller_gil, c.caller_caller, c.score) == ("reachable", "reachable", True, 10)
    assert _cpair_fnlines(c) == {("fx.counter.Counter.bump_a", 18, "read"),
                                 ("fx.counter.Counter.bump_a", 20, "write"),
                                 ("fx.counter.Counter.bump_b", 23, "read"),
                                 ("fx.counter.Counter.bump_b", 25, "write")}
    assert c.caller_pairs_total == 5


# ---------------------------------------------------------------- W2-07 fixtures

NODE_FIX7 = Path(__file__).parent / "fixtures" / "node" / "async"

_S7 = "fx.store.slot"


@pytest.fixture(autouse=True)
def _node_cache_off(monkeypatch):
    monkeypatch.setenv("DX_NODE_CACHE", "0")


def _acc7(fn, rw, line, ctx="caller"):
    return Access(_S7, rw, fn, "store.js", line, [], "attribute", context=ctx, path=[])


def _cand7(caller_gil):
    r, w = _acc7("store.getIt", "read", 5), _acc7("store.setIt", "write", 7)
    t1, t2 = _acc7("store.getIt", "read", 5, ctx="thread"), _acc7("store.setIt", "write", 7,
                                                                 ctx="thread")
    return Candidate(state=_S7, kind="cross-context", contexts=["caller", "thread"],
                     pairs=[[t1, t2]], accesses=[t1, t2, r, w], common_lockset=[], windows=[],
                     gil="reachable", gil_note="", depends_on_sharing=False, caller_caller=True,
                     caller_pairs=[[r, w]], caller_gil=caller_gil)


def _facts7(caller_gil):
    ctxs = [Context("caller", "caller", "threads", ["store.getIt"], []),
            Context("thread", "thread", "threads", ["store.setIt"], [])]
    return ConcurrencyFacts(str(NODE_FIX7), None, "node", "none: node (no interpreter lock)", ctxs,
                            [_cand7(caller_gil)], [], {"resolved": 0}, 0, 0.0, [],
                            runtime="node", functions={})


def _propose7(caller_gil):
    from deixon_engine.index.node import node_inputs
    res = propose_slices(node_inputs(NODE_FIX7).index, root=str(NODE_FIX7),
                         facts=_facts7(caller_gil), patterns=None, history_root=None,
                         limit=None).to_dict()
    return res["scored_proposals"] + res["pattern_proposals"]


# ---------------------------------------------------------------- W2-08 fixtures

POOL_BUFFER = '''\
"""Two tasks of one pool writing a start-shared buffer. Never imported or run."""
from concurrent.futures import ThreadPoolExecutor


def push(buf, v):
    buf.append(v)
    buf.append(v + 1)


def pooled_writes():
    buf = [1, 2, 3]
    ex = ThreadPoolExecutor(max_workers=2)
    f1 = ex.submit(push, buf, 4)
    f2 = ex.submit(push, buf, 5)
    buf.append(6)
    f1.result()
    f2.result()
    ex.shutdown()
'''


def pool_buffer_tree(root: Path) -> Path:
    return _write(root, {"fx/__init__.py": "", "fx/buf.py": POOL_BUFFER})


STARTER = '''\
"""Two starter writes beside a started thread. Never imported or run."""
import threading


def total(data):
    n = 0
    for v in data:
        n += v
    return n


def written_twice():
    data = [1, 2, 3]
    t = threading.Thread(target=total, args=(data,))
    t.start()
    data.append(4)
    data.append(5)
    t.join()
'''


def starter_tree(root: Path) -> Path:
    return _write(root, {"fx/__init__.py": "", "fx/cases.py": STARTER})


WINDOW = '''\
"""A starter write concurrent with the second of two waves. Never imported or run."""
import threading


def total_a(data):
    n = 0
    for v in data:
        n += v
    return n


def total_b(data):
    n = 0
    for v in data:
        n += v
    return n


def two_waves():
    data = [1, 2, 3]
    t1 = threading.Thread(target=total_a, args=(data,))
    t1.start()
    t1.join()
    t2 = threading.Thread(target=total_b, args=(data,))
    t2.start()
    data.append(4)
    t2.join()
'''


def window_tree(root: Path) -> Path:
    return _write(root, {"fx/__init__.py": "", "fx/cases.py": WINDOW})


CLOSEAFTER = '''\
"""A starter write after the join: excluded from the start's uses. Never imported or run."""
import threading


def total(data):
    n = 0
    for v in data:
        n += v
    return n


def closed_before_join():
    data = [1, 2, 3]
    t = threading.Thread(target=total, args=(data,))
    t.start()
    t.join()
    data.append(4)
'''


def closeafter_tree(root: Path) -> Path:
    return _write(root, {"fx/__init__.py": "", "fx/cases.py": CLOSEAFTER})


SSLOCK = '''\
"""Starter and thread under one lock. Never imported or run."""
import threading

_LOCK = threading.Lock()


def total(data):
    with _LOCK:
        n = 0
        for v in data:
            n += v
        return n


def written_locked():
    data = [1, 2, 3]
    t = threading.Thread(target=total, args=(data,))
    t.start()
    with _LOCK:
        data.append(4)
    t.join()
'''


def sslock_tree(root: Path) -> Path:
    return _write(root, {"fx/__init__.py": "", "fx/cases.py": SSLOCK})


SSTHREAD = '''\
"""One starter write beside a started thread. Never imported or run."""
import threading


def total(data):
    n = 0
    for v in data:
        n += v
    return n


def written_once():
    data = [1, 2, 3]
    t = threading.Thread(target=total, args=(data,))
    t.start()
    data.append(4)
    t.join()
'''


def ssthread_tree(root: Path) -> Path:
    return _write(root, {"fx/__init__.py": "", "fx/cases.py": SSTHREAD})


NOWRITE = '''\
"""Starter and thread read only. Never imported or run."""
import threading


def total(data):
    n = 0
    for v in data:
        n += v
    return n


def read_only():
    data = [1, 2, 3]
    t = threading.Thread(target=total, args=(data,))
    t.start()
    _ = total(data)
    t.join()
'''


def nowrite_tree(root: Path) -> Path:
    return _write(root, {"fx/__init__.py": "", "fx/cases.py": NOWRITE})


NOPAIRS = '''\
"""The started thread never touches what it is handed. Never imported or run."""
import threading


def ignore(data):
    return 0


def written_alone():
    data = [1, 2, 3]
    t = threading.Thread(target=ignore, args=(data,))
    t.start()
    data.append(4)
    t.join()
'''


def nopairs_tree(root: Path) -> Path:
    return _write(root, {"fx/__init__.py": "", "fx/cases.py": NOPAIRS})


SAMEACC = '''\
"""Two tasks running the same write. Never imported or run."""
from concurrent.futures import ThreadPoolExecutor


def push(buf, v):
    buf.append(v)


def pooled_same():
    buf = [1, 2, 3]
    ex = ThreadPoolExecutor(max_workers=2)
    f1 = ex.submit(push, buf, 4)
    f2 = ex.submit(push, buf, 5)
    buf.append(6)
    f1.result()
    f2.result()
    ex.shutdown()
'''


def sameacc_tree(root: Path) -> Path:
    return _write(root, {"fx/__init__.py": "", "fx/buf.py": SAMEACC})


READREAD = '''\
"""Two tasks reading what the starter writes. Never imported or run."""
from concurrent.futures import ThreadPoolExecutor


def total(buf):
    n = 0
    for v in buf:
        n += v
    return n


def pooled_reads():
    buf = [1, 2, 3]
    ex = ThreadPoolExecutor(max_workers=2)
    f1 = ex.submit(total, buf)
    f2 = ex.submit(total, buf)
    buf.append(4)
    f1.result()
    f2.result()
    ex.shutdown()
'''


def readread_tree(root: Path) -> Path:
    return _write(root, {"fx/__init__.py": "", "fx/buf.py": READREAD})


TWOREADS = '''\
"""Two tasks reading through different functions. Never imported or run."""
from concurrent.futures import ThreadPoolExecutor


def total_a(buf):
    n = 0
    for v in buf:
        n += v
    return n


def total_b(buf):
    n = 0
    for v in buf:
        n += v
    return n


def pooled_tworeads():
    buf = [1, 2, 3]
    ex = ThreadPoolExecutor(max_workers=2)
    f1 = ex.submit(total_a, buf)
    f2 = ex.submit(total_b, buf)
    buf.append(4)
    f1.result()
    f2.result()
    ex.shutdown()
'''


def tworeads_tree(root: Path) -> Path:
    return _write(root, {"fx/__init__.py": "", "fx/buf.py": TWOREADS})


def sswide_tree(root: Path, appends: int = 5) -> Path:
    """Many starter writes beside one thread: one naming per (state, reason)."""
    puts = "\n".join(f"    data.append({i})" for i in range(appends))
    src = ('"""Many starter writes beside a started thread. Never imported or run."""\n'
           'import threading\n\n\ndef total(data):\n    n = 0\n    for v in data:\n        n += v\n'
           '    return n\n\n\ndef written_many():\n    data = [1, 2, 3]\n'
           '    t = threading.Thread(target=total, args=(data,))\n    t.start()\n'
           + puts + '\n    t.join()\n')
    return _write(root, {"fx/__init__.py": "", "fx/cases.py": src})


# ------------------------------------------------------------------ W2-07 rows

def _cc_detail(ps):
    for p in ps:
        for s in p["signals"]:
            if s["kind"] == "race" and s["source"].startswith("concurrency_facts caller-vs-caller"):
                return s["detail"]
    raise AssertionError("no caller-vs-caller signal")


def test_w2_07_fallback_names_the_substitution_in_why():
    ps = _propose7("")
    assert _cc_detail(ps).endswith("; no caller verdict was computed for these pairs (caller_gil "
                                   "missing), so the score used the general verdict (reachable)")
    assert [p["score"] for p in ps] == [p["score"] for p in _propose7("reachable")]


def test_w2_07_computed_verdict_control_is_byte_identical():
    (p,) = _propose7("reachable")
    assert p["score"] == 4.25
    assert p["why"] == ("`store.slot` is written by 0 functions and reached from 2 "
                        "contexts with no lock in common; no interpreter lock: worker threads run "
                        "on separate heaps (only SharedArrayBuffers cross them); on one event loop "
                        "another task can run at a suspension (await) inside the window (1 more "
                        "signal merged).; also read by store.getIt (linked readers)")
    assert _cc_detail([p]) == ("caller-vs-caller on fx.store.slot: the loop re-enters "
                               "through awaits with no lock in common; GIL: reachable "
                               "(node-loop windows); S=1.000")


def test_w2_07_fallback_moves_only_the_signal_sentence():
    before, after = _propose7("reachable"), _propose7("")

    def walk(a, b, path, out):
        if a == b:
            return
        if isinstance(a, dict) and isinstance(b, dict) and set(a) == set(b):
            for k in a:
                walk(a[k], b[k], f"{path}.{k}", out)
        elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
            for i, (x, y) in enumerate(zip(a, b)):
                walk(x, y, f"{path}[{i}]", out)
        else:
            out.append(path)

    out: list = []
    walk(before, after, "proposals", out)
    assert out == ["proposals[0].signals[1].detail"]


# ------------------------------------------------------------------ W2-08 rows

def test_w2_08_same_context_drop_named_with_reason(tmp_path):
    facts = _facts(pool_buffer_tree(tmp_path / "t"))
    c = _cand(facts, "fx.buf.pooled_writes.buf@11")
    assert facts.process_facts.get("start_shared_dropped") == [
        {"state": "fx.buf.pooled_writes.buf@11", "functions": ["fx.buf.push"],
         "contexts": ["pool:fx.buf.pooled_writes.ex"],
         "reason": "same context (two tasks of one pool)", "count": 1}]
    assert ("1 start-shared pair(s) dropped (same context (two tasks of one pool))" in c.notes)
    assert (c.pairs_total, c.gil, c.score) == (2, "reachable", 10)


def test_w2_08_starter_starter_drop_named_with_reason(tmp_path):
    facts = _facts(starter_tree(tmp_path / "t"))
    c = _cand(facts, "fx.cases.written_twice.data@13")
    assert facts.process_facts.get("start_shared_dropped") == [
        {"state": "fx.cases.written_twice.data@13", "functions": ["fx.cases.written_twice"],
         "contexts": ["caller"], "reason": "starter–starter", "count": 1}]
    assert "1 start-shared pair(s) dropped (starter–starter)" in c.notes
    assert (c.pairs_total, c.gil, c.score) == (2, "reachable", 10)


def test_w2_08_outside_window_drop_named_with_reason(tmp_path):
    facts = _facts(window_tree(tmp_path / "t"))
    c = _cand(facts, "fx.cases.two_waves.data@20")
    assert facts.process_facts.get("start_shared_dropped") == [
        {"state": "fx.cases.two_waves.data@20",
         "functions": ["fx.cases.total_a", "fx.cases.two_waves"],
         "contexts": ["caller", "thread:fx.cases.total_a"],
         "reason": "starter use outside the start's parallel window",
         "count": 1}]
    assert ("1 start-shared pair(s) dropped "
            "(starter use outside the start's parallel window)") in c.notes
    assert (c.pairs_total, c.contexts) == (1, ["caller", "thread:fx.cases.total_b"])


def test_w2_08_common_lock_drop_named_with_locks(tmp_path):
    facts = _facts(sslock_tree(tmp_path / "t"))
    assert facts.candidates == []
    assert facts.process_facts.get("start_shared_dropped") == [
        {"state": "fx.cases.written_locked.data@16",
         "functions": ["fx.cases.total", "fx.cases.written_locked"],
         "contexts": ["caller", "thread:fx.cases.total"],
         "reason": "lock in common: fx.cases._LOCK", "count": 1, "locks": ["fx.cases._LOCK"]}]


def test_w2_08_started_thread_control_is_byte_identical(tmp_path):
    facts = _facts(ssthread_tree(tmp_path / "t"))
    (c,) = facts.candidates
    assert (c.state, c.kind) == ("fx.cases.written_once.data@13", "cross-context")
    assert c.contexts == ["caller", "thread:fx.cases.total"]
    assert (c.pairs_total, c.gil, c.score) == (1, "no-window", 7)
    assert c.notes == ["a container shared with a started thread or pool task "
                       "(fx/cases.py:14; reachable from the arguments of fx.cases.total); the "
                       "starter's uses counted lie between the start and the matching join"]
    assert facts.process_facts.get("start_shared_dropped", []) == []


def test_w2_08_no_write_control_stays_silent(tmp_path):
    root = nowrite_tree(tmp_path / "t")
    an = conc._Analysis(build_index(str(root)))
    facts = an.run(None)
    assert an.raw_start_shared["fx.cases.read_only.data@13"] != []      # the uses exist
    assert facts.candidates == [] and facts.process_facts.get("start_shared_dropped", []) == []


def test_w2_08_no_pairs_control_stays_silent(tmp_path):
    for builder, state in [(nopairs_tree, "fx.cases.written_alone.data@10"),
                           (closeafter_tree, "fx.cases.closed_before_join.data@13")]:
        root = builder(tmp_path / state.split(".")[2])
        an = conc._Analysis(build_index(str(root)))
        facts = an.run(None)
        assert an.raw_start_shared[state] != []                         # the uses exist
        assert facts.candidates == [] and facts.process_facts.get("start_shared_dropped", []) == []


def test_w2_08_same_access_and_read_read_control_stays_silent(tmp_path):
    for builder, state, npairs in [(sameacc_tree, "fx.buf.pooled_same.buf@10", 1),
                                   (readread_tree, "fx.buf.pooled_reads.buf@13", 1),
                                   (tworeads_tree, "fx.buf.pooled_tworeads.buf@20", 2)]:
        facts = _facts(builder(tmp_path / state.split(".")[2]))
        c = _cand(facts, state)                                         # the survivor pairs
        assert (c.pairs_total, c.gil, c.score) == (npairs, "no-window", 7)
        assert len(c.notes) == 1 and facts.process_facts.get("start_shared_dropped", []) == []


def test_w2_08_wide_state_names_once_per_state_and_reason(tmp_path):
    facts = _facts(sswide_tree(tmp_path / "t"))
    c = _cand(facts, "fx.cases.written_many.data@13")
    assert [n for n in c.notes if "start-shared pair(s)" in n] == [
        "10 start-shared pair(s) dropped (starter–starter)"]
    assert facts.process_facts.get("start_shared_dropped") == [
        {"state": "fx.cases.written_many.data@13", "functions": ["fx.cases.written_many"],
         "contexts": ["caller"], "reason": "starter–starter", "count": 10}]


# ------------------------------------------------------- §6.2 rank-movement golden

def _base_caller_pairs(self, xs):
    """Pre-B-drop ``_caller_pairs`` (base 1d7375c), frozen as the golden baseline: the gate
    without cross-function reads, the sides without plain reads. ``"private"`` reads as
    None (what base ``_pair_kind`` returned there), so the baseline differs from the base
    engine only where W2-06 fires."""
    if not xs:
        return []
    rmw = self._read_then_write(xs)
    writers = {x[2] for x in xs if x[1].rw == "write" and not x[1].sync}
    iters = [x for x in xs if x[1].via == "iter"]
    if not rmw and len(writers) < 2 and not iters:
        return []
    rmw_reads = {id(r[1]) for r, _ in rmw}
    sides = [x for x in xs if x[1].rw == "write" or id(x[1]) in rmw_reads or x[1].via == "iter"]
    out = []
    for i, x in enumerate(sides):
        for y in sides[i:]:
            if x[1] is y[1] or (x[1].rw != "write" and y[1].rw != "write"):
                continue
            if conc._quiet(x[1], y[1]):
                continue
            if x[3] & y[3] or self._pair_kind(x, y) in (None, "private"):
                # a lock in common, or owners that never hold one object
                continue
            if x[1].rw == "write" and y[1].rw == "write":
                r, w = sorted((x, y), key=conc._raw_order)
            else:
                r, w = (x, y) if x[1].rw == "read" else (y, x)
            out.append((r, w))
    return out


def _snapshot(root):
    facts = _facts(root)
    res = _propose(root, facts=facts)
    cands = {c.state: {"kind": c.kind, "contexts": c.contexts, "score": c.score,
                       "gil": c.gil, "pairs": sorted(_pair_fnlines(c)),
                       "totals": (c.pairs_total, c.accesses_total),
                       "cpairs": sorted(_cpair_fnlines(c)), "ctotal": c.caller_pairs_total,
                       "cgil": c.caller_gil, "notes": list(c.notes)}
             for c in facts.candidates}
    props = {tuple(p.state): {"score": p.score, "rank": p.rank, "functions": sorted(p.functions),
                              "properties": list(p.properties), "status": p.status,
                              "eligible": p.eligible,
                              "signals": [(s.source, s.contribution, s.detail) for s in p.signals]}
             for p in res}
    return cands, props


def _diff_moves(off, on):
    """Every proposal id whose snapshot differs, with the fields that moved."""
    moves = {}
    for sid in sorted(set(off) | set(on), key=str):
        if sid not in off:
            moves[sid] = {"surfaced": True}
        elif sid not in on:
            moves[sid] = {"gone": True}
        else:
            moved = sorted(k for k in off[sid] if off[sid][k] != on[sid][k])
            if moved:
                moves[sid] = {"fields": moved}
    return moves


def test_rank_movement_golden_enumerates_every_move(tmp_path, monkeypatch):
    battery = {"widget": widget_tree, "script": script_tree, "counter": counter_tree,
               "lonely": counter_lonely_tree, "race": race_tree, "plain": plain_tree}
    roots = {name: builder(tmp_path / name) for name, builder in battery.items()}
    on = {name: _snapshot(root) for name, root in roots.items()}
    monkeypatch.setattr(conc._Analysis, "_caller_pairs", _base_caller_pairs)
    monkeypatch.setattr(S, "_kept_pairs", lambda c: [])
    off = {name: _snapshot(root) for name, root in roots.items()}

    assert _diff_moves(off["race"][0], on["race"][0]) == {}
    assert _diff_moves(off["race"][1], on["race"][1]) == {}
    assert _diff_moves(off["plain"][0], on["plain"][0]) == {}
    assert _diff_moves(off["plain"][1], on["plain"][1]) == {}

    assert _diff_moves(off["widget"][0], on["widget"][0]) == {
        "fx.proto.Widget.level": {"fields": ["ctotal", "notes"]}}
    assert _diff_moves(off["widget"][1], on["widget"][1]) == {
        ("fx.proto.Widget.level",): {"fields": ["functions"]}}
    assert _diff_moves(off["script"][0], on["script"][0]) == {}
    assert _diff_moves(off["script"][1], on["script"][1]) == {
        ("fx.lib.Counter.n",): {"fields": ["functions"]}}

    assert _diff_moves(off["counter"][0], on["counter"][0]) == {
        "fx.counter.Counter.n": {"fields": ["cgil", "cpairs", "ctotal", "notes"]}}
    assert _diff_moves(off["counter"][1], on["counter"][1]) == {
        ("fx.counter.Counter.n",): {"fields": ["score", "signals"]}}
    assert _diff_moves(off["lonely"][0], on["lonely"][0]) == {
        "fx.counter.Counter.n": {"surfaced": True}}
    assert _diff_moves(off["lonely"][1], on["lonely"][1]) == {
        ("fx.counter.Counter.n",): {"surfaced": True}}

    (wsid,) = [s for s in on["widget"][1] if s == ("fx.proto.Widget.level",)]
    assert on["widget"][1][wsid]["score"] == off["widget"][1][wsid]["score"] == 0.843
    (ssid,) = [s for s in on["script"][1] if s == ("fx.lib.Counter.n",)]
    assert on["script"][1][ssid]["score"] == off["script"][1][ssid]["score"] == 0.843
    (csid,) = [s for s in on["counter"][1] if s == ("fx.counter.Counter.n",)]
    assert (off["counter"][1][csid]["score"], on["counter"][1][csid]["score"]) == (1.686, 5.527)
    assert any(src.startswith("concurrency_facts caller-vs-caller")
               for src, _, _ in on["counter"][1][csid]["signals"])
    assert not any(src.startswith("concurrency_facts caller-vs-caller")
                   for src, _, _ in off["counter"][1][csid]["signals"])
