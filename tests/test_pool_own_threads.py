"""Sharing questions about state only the project's own
threads use (``concurrency.py`` header, "Sharing questions").

Users met sharing questions ("Is one X object used by several threads at once?") about objects a
pool hands to the threads it starts itself: the code answers them -- the object is shared by construction. The
facts now answer such a question when every context touching the item, other than the caller, is a thread the
project starts and hands the object to (the object, or an owner it is reached through, is reachable from the start's
arguments or bound target), and the caller context reaches the accesses only through functions those threads run:

1. With several runs of those threads (a start in a loop, several start sites, two contexts, a pool with several
   workers) the question is not raised; the candidate keeps its pairs and verdict, ``depends_on_sharing`` and
   ``owner_only`` are False, and a note says why.
2. With one run the question stays (answering it "no" could refute something) and its text says what the code
   shows.

Nothing here refutes: an answered question only removes a dependency. The controls keep their question: user code
reaching the item outside the threads' code, and an object no start hands over (a module global). Coverage tests
fail on engine ca03856 and pass now; the controls pass on both. Fixtures are read statically, never run."""

import re
import textwrap

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index


def _facts(root, text):
    (root / "pkg").mkdir(parents=True, exist_ok=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "mod.py").write_text(textwrap.dedent(text))
    return concurrency_facts(build_index(str(root)))


HEAD = """\
    import threading


    class Manager:
        def __init__(self):
            self.pending = {}

        def step(self, k):
            if k in self.pending:
                del self.pending[k]
            else:
                self.pending[k] = 1


    class Ctx:
        def __init__(self):
            self.tm = Manager()
            self.alive = True


    class Pool:
        def __init__(self, n):
            self._ctx = Ctx()
            self._n = n

        def _work(self):
            while self._ctx.alive:
                self._ctx.tm.step(1)
"""

SEVERAL = HEAD + """\

        def start(self):
            for _ in range(self._n):
                t = threading.Thread(target=self._work)
                t.start()
"""

ONCE = HEAD + """\

        def start(self):
            t = threading.Thread(target=self._work)
            t.start()
"""

USER_TOO = SEVERAL + """\


    def peek(m: Manager):
        return m.pending.get(1)
"""

GLOBAL = """\
    import threading


    class Manager:
        def __init__(self):
            self.pending = {}

        def step(self, k):
            if k in self.pending:
                del self.pending[k]
            else:
                self.pending[k] = 1


    class Ctx:
        def __init__(self):
            self.tm = Manager()


    _REG = Ctx()


    def _work():
        while True:
            _REG.tm.step(1)


    def start(n):
        for _ in range(n):
            threading.Thread(target=_work).start()
"""

STATE = "pkg.mod.Manager.pending"


def _cand(f):
    return next(c for c in f.candidates if c.state == STATE)


def _q(f):
    return next((q for q in f.questions if q.about == "pkg.mod.Manager"), None)


def test_several_runs_of_the_projects_threads_answer_the_question(tmp_path):
    f = _facts(tmp_path, SEVERAL)
    c = _cand(f)
    assert _q(f) is None, [q.question for q in f.questions]
    assert c.question == "" and not c.depends_on_sharing and not c.owner_only
    assert c.kind == "cross-context" and set(c.contexts) == {"caller", "thread:pkg.mod.Pool._work"}
    assert c.pairs                                  # the pairs and the verdict stay: nothing is refuted
    note = next(n for n in c.notes if n.startswith("sharing answered by the code"))
    assert re.search(r"`thread:pkg\.mod\.Pool\._work` \(started at pkg/mod\.py:\d+, several runs\)", note), note
    assert "only through functions those threads run (pkg.mod.Manager.step)" in note
    assert not any(n.startswith("owner: every pair has") for n in c.notes)


def test_one_run_keeps_the_question(tmp_path):
    f = _facts(tmp_path, ONCE)
    c = _cand(f)
    assert c.depends_on_sharing and c.question and _q(f) is not None


def test_one_run_question_says_what_the_code_shows(tmp_path):
    f = _facts(tmp_path, ONCE)
    q = _q(f)
    assert "The code shows only the project's own thread using it" in q.question, q.question
    assert re.search(r"`thread:pkg\.mod\.Pool\._work` \(started at pkg/mod\.py:\d+\)", q.question), q.question
    assert any(n.startswith("own threads: ") and "the sharing question stays" in n for n in _cand(f).notes)


def test_control_user_code_outside_the_threads_keeps_the_question(tmp_path):
    f = _facts(tmp_path, USER_TOO)
    c = _cand(f)
    assert c.depends_on_sharing and c.owner_only and _q(f) is not None
    assert "pkg.mod.peek" in {a.function for p in c.pairs for a in p}
    assert not any(n.startswith(("sharing answered by the code", "own threads: ")) for n in c.notes)


def test_control_object_no_start_hands_over_keeps_the_question(tmp_path):
    f = _facts(tmp_path, GLOBAL)
    c = _cand(f)
    assert c.depends_on_sharing and c.owner_only and _q(f) is not None
    assert not any(n.startswith(("sharing answered by the code", "own threads: ")) for n in c.notes)
