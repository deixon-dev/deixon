"""Golden JIT approval store, cache hits, advisory exit (deixon_engine.guard.jit)."""

import subprocess
import sys
import textwrap
from pathlib import Path


from deixon_engine.guard import jit  # noqa: E402

CODE = """\
    import threading


    class Counter:
        def __init__(self):
            self.val = 0
            self._t = threading.Thread(target=self.incr)
            self._u = threading.Thread(target=self.incr)

        def start(self):
            self._t.start()
            self._u.start()

        def incr(self):
            v = self.val
            self.val = v + 1

        def reset(self):
            self.val = 0
    """


def _repo(tmp_path: Path) -> Path:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "c.py").write_text(textwrap.dedent(CODE))

    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True,
                       capture_output=True, text=True)

    git("init", "-q")
    git("add", "-A")
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "one")
    return tmp_path


def test_approve_then_unchanged_run_is_silent_with_full_cache(tmp_path):
    repo = _repo(tmp_path)
    store = tmp_path / "golden.json"
    data = jit.approve(str(repo), "HEAD", "pkg", store)
    assert data["slices"], "expected slices in the store"
    code, report, stats = jit.run(str(repo), "HEAD", "HEAD", "pkg", store)
    assert code == 0
    assert "no temporal or structural change" in report
    # an unchanged package is not re-derived at all, so there is nothing to count
    assert stats["rederived"] is False and stats["cache_hits"] is None


SPEC = """\
    ---------------------------- MODULE Counter ----------------------------
    EXTENDS Naturals

    VARIABLES
        \\* @code Counter.val
        val,
        \\* @code Counter.incr.v
        tmp,
        \\* per-thread program counter
        pc

    Threads == {"a", "b"}
    vars == <<val, tmp, pc>>

    TypeOK == /\\ val \\in 0..2
              /\\ tmp \\in [Threads -> 0..2]
              /\\ pc \\in [Threads -> {"read", "write", "done"}]

    Init == /\\ val = 0
            /\\ tmp = [t \\in Threads |-> 0]
            /\\ pc = [t \\in Threads |-> "read"]

    \\* @code Counter.incr
    \\* @at pkg/c.py: v = self.val within Counter.incr
    Read(t) == /\\ pc[t] = "read"
               /\\ tmp' = [tmp EXCEPT ![t] = val]
               /\\ pc' = [pc EXCEPT ![t] = "write"]
               /\\ UNCHANGED val

    \\* @code Counter.incr
    \\* @at pkg/c.py: self.val = v + 1 within Counter.incr
    Write(t) == /\\ pc[t] = "write"
                /\\ val' = tmp[t] + 1
                /\\ pc' = [pc EXCEPT ![t] = "done"]
                /\\ UNCHANGED tmp

    \\* @saturation
    Done == /\\ \\A t \\in Threads : pc[t] = "done"
            /\\ UNCHANGED vars

    Next == \\/ \\E t \\in Threads : Read(t) \\/ Write(t)
            \\/ Done

    Spec == Init /\\ [][Next]_vars

    NoLostUpdate == (\\A t \\in Threads : pc[t] = "done") => val = 2
    =========================================================================
    """

FIXED = """\
    import threading


    def note(v):
        return v


    class Counter:
        def __init__(self):
            self.val = 0
            self._lock = threading.Lock()
            self._t = threading.Thread(target=self._run)

        def start(self):
            self._t.start()

        def _run(self):
            self.incr()

        def incr(self):
            with self._lock:
                v = self.val
                note(v)
                self.val = v + 1
    """

BUGGY = FIXED.replace("            with self._lock:\n                v = self.val\n                note(v)\n                self.val = v + 1",
                      "            v = self.val\n            note(v)\n            self.val = v + 1")


def _commit(repo: Path, msg: str):
    subprocess.run(["git", "-C", str(repo), "commit", "-qam", msg], check=True,
                   capture_output=True, text=True,
                   env={"PATH": "/usr/bin:/bin", "GIT_AUTHOR_NAME": "t",
                        "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t"})


def test_curated_property_blocks_a_regression_under_gate(tmp_path):
    repo = tmp_path
    (repo / "pkg").mkdir()
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "c.py").write_text(textwrap.dedent(FIXED))
    d = repo / "pkg" / ".deixon"
    d.mkdir()
    # approve takes only reviewed properties, and review accepts only
    # a property with an English claim comment
    (d / "Counter.tla").write_text(textwrap.dedent(SPEC.replace(
        "    NoLostUpdate ==",
        "    \\* No lost update: when both threads finish, every increment is counted.\n"
        "    NoLostUpdate ==")))
    (d / "Counter.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")

    def git(*args):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)

    git("init", "-q")
    git("add", "-A")
    _commit(repo, "fixed")
    store = repo / "golden.json"
    jit.review(str(repo), "HEAD", "pkg", store, [("Counter.tla", "Counter.cfg")], "accept", accept_decided_by={"action": "accept", "request_id": "t"})
    data = jit.approve(str(repo), "HEAD", "pkg", store, [("Counter.tla", "Counter.cfg")])
    assert data["properties"][0]["verdict_at_approve"] != "confirmed", data["properties"]
    (repo / "pkg" / "c.py").write_text(textwrap.dedent(BUGGY))
    _commit(repo, "regression")
    code, report, stats = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store, gate=True)
    assert stats["blocking"] == 1, report
    assert "BLOCKING" in report and code == 1
    code2, _, _ = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store, gate=False)
    assert code2 == 0  # advisory exit still reports but does not fail


def test_changed_head_reports_and_gate_stays_advisory_without_properties(tmp_path):
    repo = _repo(tmp_path)
    store = tmp_path / "golden.json"
    jit.approve(str(repo), "HEAD", "pkg", store)
    (repo / "pkg" / "c.py").write_text(textwrap.dedent(CODE).replace(
        "self.val = v + 1", "self.val = v + 2"))
    subprocess.run(["git", "-C", str(repo), "commit", "-qam", "two"], check=True,
                   capture_output=True, text=True,
                   env={"PATH": "/usr/bin:/bin", "GIT_AUTHOR_NAME": "t",
                        "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t"})
    code, report, stats = jit.run(str(repo), "HEAD~1", "HEAD", "pkg", store, gate=True)
    # literal-only change: the shape id stands, the strict id moves the slice
    # hash and the delta names the function; with no curated property nothing blocks.
    assert code == 0 and stats["blocking"] == 0
    assert "shape unchanged, literal/identifier changed in function" in report, report
    # the package changed, so slices are re-derived, and the moved hash is not a cache hit
    assert stats["rederived"] is True and stats["slices"] > 0 and stats["cache_hits"] == 0, stats
