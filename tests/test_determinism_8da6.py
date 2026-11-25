"""The slice proposer's ranked list does not depend on PYTHONHASHSEED.

Found while measuring the diversity re-rank: on some trees the same code gave different
proposal ids, ranks and scores from one process to the next. The concurrency layer's worklists started from a set of
context entries (hash order), and two choices followed that order: which of several owner-node copies of one access
a candidate kept (and so whether "one write lacks a lock another write holds"), and the orientation of a
write-write caller pair (and so which pairs were sampled, and the caller pairs' GIL verdict). Each subprocess below
runs the proposer on a synthetic tree, read statically and never run, under its own hash seed."""

import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

# a sink written under the handler's lock (Handler.emit), without it (Sink.write called directly) and from the
# handler's thread: one access, Sink._open's write, reached through two owner nodes with different locksets
CORE = '''import threading


class Sink:
    def __init__(self):
        self._path = None

    def write(self, m):
        if self._path is None:
            self._open()

    def _open(self):
        self._path = "p"


class Handler:
    def __init__(self):
        self._lock = threading.Lock()
        self._sink = Sink()
        self._t = threading.Thread(target=self._worker)
        self._t.start()

    def emit(self, m):
        with self._lock:
            self._sink.write(m)

    def _worker(self):
        self._sink.write("x")

    def reset(self):
        self._count = 0

    def bump(self):
        self._count = 1
'''

RUN = '''import json, sys, warnings
warnings.filterwarnings("ignore")
from deixon_engine.index.python import build_index
from deixon_engine.survey.slices import propose_slices
res = propose_slices(build_index(sys.argv[1]), root=sys.argv[1], patterns=None, history_root=None)
print(json.dumps([{"rank": p.rank, "id": p.id, "score": p.score, "score_raw": p.score_raw, "state": p.state,
                   "signals": [[s.source, s.detail, s.effect] for s in p.signals]} for p in res]))
'''


def _tree(tmp_path: Path) -> Path:
    root = tmp_path / "lp"
    (root / "lp").mkdir(parents=True)
    (root / "lp" / "__init__.py").write_text("")
    (root / "lp" / "core.py").write_text(CORE)
    return root


def _ranked(root: Path, seed: int) -> list:
    env = {**os.environ, "PYTHONHASHSEED": str(seed),
           "PYTHONPATH": os.pathsep.join([str(REPO / "src"), str(REPO / "shims" / "python")])}
    out = subprocess.run([sys.executable, "-c", RUN, str(root)], capture_output=True, text=True, env=env,
                         timeout=300, check=True)
    return json.loads(out.stdout)


def test_the_ranked_list_is_the_same_under_every_hash_seed(tmp_path):
    root = _tree(tmp_path)
    # before the fix, seeds 0, 1 and 6 gave one output and seeds 2, 3, 4, 5 and 7 another
    runs = {seed: _ranked(root, seed) for seed in (0, 1, 2, 3)}
    first = runs[0]
    assert first, "the fixture yields no proposal"
    for seed, got in runs.items():
        assert got == first, f"PYTHONHASHSEED={seed} gives another ranked list than PYTHONHASHSEED=0"
    # and the kept facts are the faithful ones: the locked and the unlocked write of Sink._path are both kept
    [p] = [p for p in first if p["state"] == ["lp.core.Sink._path"]]
    [race] = [s for s in p["signals"] if s[0] == "concurrency_facts candidate lp.core.Sink._path"]
    assert "one write lacks a lock another write holds" in race[1]


# ----------------------------------------------------------------------------- the two choices, in process

def _engine(tmp_path):
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.index.python import build_index
    return concurrency_facts(build_index(_tree(tmp_path)))._engine


def test_a_candidate_keeps_the_same_accesses_whatever_the_raw_order(tmp_path):
    eng = _engine(tmp_path)
    live = [x for x in eng.raw["lp.core.Sink._path"] if not x[1].construction]
    writes = [x for x in live if x[1].rw == "write"]
    pairs = [(x, y) for x in writes for y in writes if x[0].id < y[0].id]
    seen = []
    for order in (live, live[::-1], sorted(live, key=lambda x: str(x[6]), reverse=True)):
        c = eng._candidate("lp.core.Sink._path", "cross-context", pairs, order)
        seen.append([(a.context, a.function, a.line, a.rw, sorted(a.locks)) for a in c.accesses])
    assert seen[0] == seen[1] == seen[2]
    # the write in Sink._open is kept twice in the caller context: once under Handler._lock, once without it
    opens = [a for a in seen[0] if a[1] == "lp.core.Sink._open" and a[0] == "caller" and a[3] == "write"]
    assert [a[4] for a in opens] == [[], ["lp.core.Handler._lock"]]


def test_a_write_write_caller_pair_has_one_orientation_whatever_the_raw_order(tmp_path):
    eng = _engine(tmp_path)
    xs = [x for x in eng.raw["lp.core.Handler._count"] if x[0].id == "caller" and not x[1].construction]
    got = [sorted((p[0][2], p[0][1].line, p[1][2], p[1][1].line) for p in eng._caller_pairs(order))
           for order in (xs, xs[::-1])]
    assert got[0] and got[0] == got[1]
    assert got[0] == [("lp.core.Handler.bump", 34, "lp.core.Handler.reset", 31)]
