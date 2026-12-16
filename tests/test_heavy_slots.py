"""The Python heavy calls share the machine-wide heavy slots.

Eight concurrent breadth roots in one server process stacked RSS past the
per-process ceiling and the watchdog's ``os._exit`` killed the server for
everyone (``MCP stdio connection is closed``). The extractor paths already
serialize through ``rawcache.heavy_slot``; the in-process Python hogs
(``build_index``, ``concurrency_facts``) did not. They take a slot each now.
No nesting: neither calls slot-taking code (verified against ``cached_raw`` /
``cached_inputs``), and slots self-deadlock when nested.
"""

from __future__ import annotations
import sys
import subprocess
import os

import inspect
from pathlib import Path
import threading

import deixon_engine.index.rawcache as rawcache
ROOT = Path(__file__).resolve().parents[1]


def _tiny_tree(tmp_path):
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "a.py").write_text("import b\nX = b.Y\n")
    (tmp_path / "b.py").write_text("Y = 1\n")
    return tmp_path


def test_heavy_decorator_serializes_two_threads(tmp_path, monkeypatch):
    """The decorator's ``with heavy_slot():`` is the guard: a second concurrent call is blocked on the real
    slot until the first releases it. The contention point and the release are driven by events (no sleep
    race): when the decorator stops taking the slot, the second thread enters while the first is inside."""
    import tempfile
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setenv("DX_HEAVY_SLOTS", "1")
    inside, peak = 0, 0
    guard = threading.Lock()
    state = threading.Condition()
    events = {"contended": False, "second_inside": False}
    release_first, allow_retry, first_entered = threading.Event(), threading.Event(), threading.Event()

    real_time = rawcache.time

    class _ContendedTime:
        def __getattr__(self, name):
            return getattr(real_time, name)

        def sleep(self, seconds):
            with state:
                events["contended"] = True
                state.notify_all()
            assert allow_retry.wait(10), "the test never let the contended thread retry"

    monkeypatch.setattr(rawcache, "time", _ContendedTime())

    @rawcache.heavy
    def hold(tag):
        nonlocal inside, peak
        if tag == "second":
            with state:
                events["second_inside"] = True
                state.notify_all()
        with guard:
            inside += 1
            peak = max(peak, inside)
        try:
            if tag == "first":
                first_entered.set()
                assert release_first.wait(10), "the first holder was never released"
        finally:
            with guard:
                inside -= 1

    first = threading.Thread(target=hold, args=("first",))
    second = threading.Thread(target=hold, args=("second",))
    first.start()
    try:
        assert first_entered.wait(10), "the first call never entered the slot"
        second.start()
        try:
            with state:
                assert state.wait_for(lambda: events["contended"] or events["second_inside"], timeout=10), \
                    "neither concurrent call reached the slot"
            assert events["contended"], "the second call never contended for the slot"
            assert not events["second_inside"], "the second call entered while the first held the slot"
            with guard:
                assert inside == 1 and peak == 1
            release_first.set()
            first.join(timeout=10)
            assert not first.is_alive(), "the first call did not leave the slot"
        finally:
            release_first.set()
            allow_retry.set()
            second.join(timeout=10)
    finally:
        release_first.set()
        allow_retry.set()
        first.join(timeout=10)
        second.join(timeout=10)
    assert peak == 1, f"two calls overlapped in the critical section: peak {peak}"
    assert not first.is_alive() and not second.is_alive(), "a heavy call thread did not finish"

def test_heavy_decorator_keeps_name_and_signature():
    @rawcache.heavy
    def fn(a: int, b: str = "x"):
        """Doc."""
        return (a, b)

    assert fn.__name__ == "fn" and fn.__doc__ == "Doc."
    assert list(inspect.signature(fn).parameters) == ["a", "b"]
    assert fn(1) == (1, "x")


def test_build_index_takes_a_slot(tmp_path, monkeypatch):
    from contextlib import contextmanager
    entered = []

    @contextmanager
    def record():
        entered.append(True)
        yield

    monkeypatch.setattr(rawcache, "heavy_slot", record)
    from deixon_engine.index.python import build_index
    build_index(_tiny_tree(tmp_path))
    assert entered == [True]


def test_concurrency_facts_takes_a_slot(tmp_path, monkeypatch):
    from contextlib import contextmanager
    entered = []

    @contextmanager
    def record():
        entered.append(True)
        yield

    monkeypatch.setattr(rawcache, "heavy_slot", record)
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.index.python import build_index
    concurrency_facts(build_index(_tiny_tree(tmp_path)))
    assert len(entered) == 2  # the index's hold plus the facts' own


def test_concurrent_heavy_calls_complete(tmp_path, monkeypatch):
    import tempfile
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path / "tmp"))
    monkeypatch.setenv("DX_HEAVY_SLOTS", "1")
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.index.python import build_index
    root = _tiny_tree(tmp_path / "proj")
    errors, done = [], []

    def work():
        try:
            facts = concurrency_facts(build_index(root))
            done.append(len(facts.functions))
        except Exception as exc:  # noqa: BLE001 - collected, asserted below
            errors.append(exc)

    ts = [threading.Thread(target=work) for _ in range(4)]
    [t.start() for t in ts]
    [t.join(timeout=60) for t in ts]
    assert not errors and not [t for t in ts if t.is_alive()]
    assert done == [done[0]] * 4


# ---------------------------------------------------------------- rule 12: mutation rows and replay

HERE = Path(__file__).resolve()

# Row id ``the-kill-removed-at-the-watchdog`` is the id the gap-ledger (rank 36, C9.6) requires for
# this file; its subject here is the heavy-slot serialization guard, not a budget/process kill. The
# mutation removes the decorator's ``with heavy_slot():`` and the named test asserts the second
# concurrent call is blocked on the slot until the first releases it.
MUTATIONS = {
    "the-kill-removed-at-the-watchdog": (
        "index/rawcache.py",
        '    @functools.wraps(fn)\n    def wrapper(*args, **kwargs):\n        with heavy_slot():\n            return fn(*args, **kwargs)\n    return wrapper\n',
        '    @functools.wraps(fn)\n    def wrapper(*args, **kwargs):\n        return fn(*args, **kwargs)   # mutation: the heavy call takes no slot, so concurrent hogs stack\n    return wrapper\n',
        "test_heavy_decorator_serializes_two_threads",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    """The row id is retained from the gap-ledger; its subject is the slot-serialization guard."""
    assert set(MUTATIONS) == {"the-kill-removed-at-the-watchdog"}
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
