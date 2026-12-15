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
                   "functions": p.functions,
                   "signals": [[s.source, s.detail, s.effect] for s in p.signals]} for p in res]))
'''


def _tree(tmp_path: Path) -> Path:
    root = tmp_path / "lp"
    (root / "lp").mkdir(parents=True)
    (root / "lp" / "__init__.py").write_text("")
    (root / "lp" / "core.py").write_text(CORE)
    return root


def _ranked(root: Path, seed: int, extra: dict | None = None) -> list:
    src = os.environ.get("DX_DETERMINISM_SRC") or str(REPO / "src")
    env = {**os.environ, "PYTHONHASHSEED": str(seed),
           "PYTHONPATH": os.pathsep.join([src, str(REPO / "shims" / "python")]), **(extra or {})}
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


LOCALE_CORE = '''import threading


class Sink:
    def __init__(self):
        self._path = None
        self._t = threading.Thread(target=self.Beta)
        self._t.start()

    def alpha(self):
        self._path = "a"

    def Beta(self):
        self._path = "b"
'''


def _locale_tree(tmp_path: Path) -> Path:
    root = tmp_path / "locale"
    (root / "lp").mkdir(parents=True)
    (root / "lp" / "__init__.py").write_text("")
    (root / "lp" / "core.py").write_text(LOCALE_CORE)
    return root


def test_the_ranked_list_is_the_same_under_timezone_and_locale(tmp_path):
    """The same tree under TZ=UTC/Asia/Tokyo and LC_ALL=C/en_US.UTF-8 leaves the ranked list byte-identical."""
    root = _locale_tree(tmp_path)
    runs = {}
    for tz in ("UTC", "Asia/Tokyo"):
        for loc in ("C", "en_US.UTF-8"):
            runs[(tz, loc)] = _ranked(root, 0, {"TZ": tz, "LC_ALL": loc})
    first = runs[("UTC", "C")]
    assert first, "the fixture yields no proposal"
    for (tz, loc), got in runs.items():
        assert got == first, f"TZ={tz} LC_ALL={loc} gives another ranked list than TZ=UTC LC_ALL=C"


def test_a_write_write_caller_pair_has_one_orientation_whatever_the_raw_order(tmp_path):
    eng = _engine(tmp_path)
    xs = [x for x in eng.raw["lp.core.Handler._count"] if x[0].id == "caller" and not x[1].construction]
    got = [sorted((p[0][2], p[0][1].line, p[1][2], p[1][1].line) for p in eng._caller_pairs(order))
           for order in (xs, xs[::-1])]
    assert got[0] and got[0] == got[1]
    assert got[0] == [("lp.core.Handler.bump", 34, "lp.core.Handler.reset", 31)]


# ------------------------------------------------------------------- rule 12: mutation rows and replay

ROOT = REPO
HERE = Path(__file__).resolve()

MUTATIONS = {
    "locale-collation-reaches-a-sort": (
        "survey/slices.py",
        '        funcs = sorted(set().union(*(m["functions"] for m in members)))\n',
        '        import locale as _locale; _locale.setlocale(_locale.LC_COLLATE, ""); funcs = sorted(set().union'
        '(*(m["functions"] for m in members)), key=_locale.strxfrm)  # mutation: locale collation reaches a sort\n',
        "test_the_ranked_list_is_the_same_under_timezone_and_locale",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"locale-collation-reaches-a-sort"}
    assert len(MUTATIONS) == 1
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (ROOT / "src" / "deixon_engine" / rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file(s), which are real patched copies."""
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times: {old!r}"
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir()
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    """A whole engine under ``dest``, symlinked to the worktree's with only ``patches`` differing."""
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    """One test of ``path``, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    env["DX_DETERMINISM_SRC"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """Every row makes its named test fail; an unpatched copy passes the control first."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest(" or ".join(row[3] for row in MUTATIONS.values()), _mutant(tmp_path / "control", {}))
    print(f"\n[mutation] control -> {' or '.join(row[3] for row in MUTATIONS.values())}: "
          f"{_summary(control.stdout)}")
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived
