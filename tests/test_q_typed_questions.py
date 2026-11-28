"""Deployment questions, step 1: the start-method (QP), process-target
(QP, kind target), cross-process-lock (QL) and project-loop questions get typed answers, stored by their
stable subject, and the concurrency facts read them.

Before: QP/QT/QL were stored through a yes/no schema keyed by function name and never read; the loop question could
not be asked at all (``answer_sharing_question("loop:<class>")`` was refused). Each test sits beside its control:
the same fixture unanswered keeps today's facts.
"""

import asyncio
import json
import textwrap

import mcp.types as mt
import pytest
from mcp.client import Client

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.mcp.server import build_server
from deixon_engine.sharing import resolve_question

EL = {"action": "accept", "request_id": "t-1", "client": "pytest", "client_version": "0", "at": 0.0}

CASES = '''
"""QP/QL shapes. Never imported or run."""
import multiprocessing
import threading

LOCK = threading.Lock()
SPAWN = multiprocessing.get_context("spawn")


def work():
    return 0


def unknown_method():
    p = multiprocessing.Process(target=work)
    p.start()
    p.join()


def run_given(fn):
    p = multiprocessing.Process(target=fn)
    p.start()
    return p.exitcode


def locked_bump(counter):
    with LOCK:
        counter.value += 1


def lock_around_value():
    counter = multiprocessing.Value("i", 0)
    p = SPAWN.Process(target=locked_bump, args=(counter,))
    p.start()
    with LOCK:
        counter.value += 1
    p.join()
'''

HUB = """\
    import threading
    from copy import copy


    class Hub:
        def __init__(self):
            self.readers = {}
            self.writers = {}
            self.on_tick = set()
            self._ready = set()
            self._ready_lock = threading.Lock()

        def call_soon(self, callback):
            with self._ready_lock:
                self._ready.add(callback)
            return callback

        def add(self, fd, callback, flags, args=()):
            dest = self.readers if flags & 1 else self.writers
            dest[fd] = callback, args

        def add_reader(self, fd, callback, *args):
            return self.add(fd, callback, 1, args)

        def remove(self, fd):
            self.readers.pop(fd, None)

        def _pop_ready(self):
            with self._ready_lock:
                ready = self._ready
                self._ready = set()
                return ready

        def create_loop(self, poll):
            readers, writers = self.readers, self.writers
            while 1:
                todo = self._pop_ready()
                for item in todo:
                    item()
                for tick_callback in copy(self.on_tick):
                    tick_callback()
                for fd in poll():
                    cb, cbargs = readers[fd]
                    cb(*cbargs)
                yield
"""

TRANSPORT = """\
    class Poller:
        def __init__(self):
            self._fd_to_chan = {}
            self._chans = []

        def _register(self, chan, fd):
            self._fd_to_chan[fd] = chan

        def on_poll_start(self):
            for chan in self._chans:
                self._register(chan, chan.fd)

        def on_readable(self, fd):
            chan = self._fd_to_chan[fd]
            chan.read()


    class Transport:
        def __init__(self):
            self.cycle = Poller()

        def register_with_event_loop(self, connection, loop):
            cycle = self.cycle
            cycle_poll_start = cycle.on_poll_start
            add_reader = loop.add_reader

            def on_poll_start():
                cycle_poll_start()
                for fd in (3, 4):
                    add_reader(fd, self.on_readable, fd)
            loop.on_tick.add(on_poll_start)

        def on_readable(self, fd):
            self.cycle.on_readable(fd)
"""
LOOP = "loop:pkg.loop.hub.Hub"


def _pkg(root):
    from deixon_engine.refine.begin import note_stateless
    pkg = root / "qapp"
    pkg.mkdir(parents=True)
    note_stateless(str(root), "typed-question tests run outside a run")
    (pkg / "__init__.py").write_text('"""typed questions."""\n')
    (pkg / "cases.py").write_text(textwrap.dedent(CASES))
    return root


def _facts(root):
    return concurrency_facts(build_index(str(root)))


def _qa(root):
    from deixon_engine.deploy.answers import QuestionAnswers   # new in step 1: imported here so each test fails alone
    return QuestionAnswers(root)


def _record(root, subject, answer):
    return _qa(root).record(subject, "q", answer, via="elicitation", elicitation=dict(EL))


def _start(facts, fn):
    return next(s for s in facts.process_facts["starts"] if s["function"] == f"qapp.cases.{fn}")


def _locked(facts):
    return next(c for c in facts.candidates if c.state.startswith("qapp.cases.lock_around_value.")
                and ".counter@" in c.state)


def test_start_method_answer_sets_the_process_context_method(tmp_path):
    root = _pkg(tmp_path)
    before = _facts(root)
    qp = [q for q in before.questions if q.id.startswith("QP") and q.about == "qapp.cases.unknown_method"]
    assert qp and _start(before, "unknown_method")["methods"] == ["default"]          # control: a question
    assert before._question_subjects[qp[0].id] == ("start_method", "start_method:qapp.cases.unknown_method")
    _record(root, "start_method:qapp.cases.unknown_method", "spawn")
    after = _facts(root)
    s = _start(after, "unknown_method")
    assert s["methods"] == ["spawn"] and "answered by a person" in s["how"], s
    assert not [q for q in after.questions if q.id.startswith("QP") and q.about == "qapp.cases.unknown_method"]
    ctx = next(c for c in after.process_contexts if c.id == "process:qapp.cases.work")
    assert "start method spawn" in ctx.note, ctx.note
    # the other start, unanswered, keeps its question
    assert [q for q in after.questions if q.id.startswith("QP") and q.about == "qapp.cases.run_given"]


def test_target_answer_resolves_the_child_context(tmp_path):
    root = _pkg(tmp_path)
    before = _facts(root)
    tq = [q for q in before.questions if q.id.startswith("QP") and q.about == "qapp.cases.run_given"
          and "Which function does" in q.question]
    assert tq
    assert before._question_subjects[tq[0].id] == ("process_target", "process_target:qapp.cases.run_given#fn")
    assert not any("in qapp.cases.run_given)" in ev for c in before.process_contexts for ev in c.evidence)
    _record(root, "process_target:qapp.cases.run_given", "qapp.cases.work")
    after = _facts(root)
    assert not [q for q in after.questions if q.id.startswith("QP") and q.about == "qapp.cases.run_given"
                and "Which function" in q.question]
    ctx = next(c for c in after.process_contexts if c.id == "process:qapp.cases.work")
    assert any("in qapp.cases.run_given)" in ev for ev in ctx.evidence), ctx.evidence
    assert "answered by a person" in ctx.note
    assert not any(u.get("function") == "qapp.cases.run_given" for u in after.process_facts.get("unresolved", []))


def test_target_answer_naming_no_project_function_makes_no_context(tmp_path):
    root = _pkg(tmp_path)
    _record(root, "process_target:qapp.cases.run_given#fn", "os.getpid")
    after = _facts(root)
    assert not any("in qapp.cases.run_given)" in ev for c in after.process_contexts for ev in c.evidence)
    assert not [q for q in after.questions if q.id.startswith("QP") and q.about == "qapp.cases.run_given"
                and "Which function" in q.question]
    ns = [x for x in after.process_facts["not_shared"] if "no project function" in x.get("why", "")]
    assert ns and "os.getpid" in ns[0]["why"]


@pytest.mark.parametrize("answer", [False, True])
def test_lock_answer_changes_the_rank_and_note_and_drops_the_question(tmp_path, answer):
    root = _pkg(tmp_path)
    before = _facts(root)
    c0 = _locked(before)
    ql = [q for q in before.questions if q.id.startswith("QL") and q.about == c0.state]
    assert c0.lock_question and ql                                                 # control: asked
    assert before._question_subjects[ql[0].id] == ("process_lock", f"process_lock:{c0.state}")
    _record(root, f"process_lock:{c0.state}", answer)
    after = _facts(root)
    c1 = _locked(after)
    assert not [q for q in after.questions if q.id.startswith("QL") and q.about == c1.state]
    if answer:
        assert c1.lock_question and c1.score == c0.score - 2
        assert any("one object in both processes, held around both accesses (answered by" in n for n in c1.notes)
    else:
        assert not c1.lock_question and c1.score == c0.score + 2
        assert any("it excludes nothing" in n for n in c1.notes)


def _loop_root(root):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "typed-question tests run outside a run")
    for rel, text in {"pkg/__init__.py": "", "pkg/loop/__init__.py": "", "pkg/transport/__init__.py": "",
                      "pkg/loop/hub.py": HUB, "pkg/transport/redis.py": TRANSPORT}.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    return root


def _call(server, tool, args, *, elicit=None):
    async def go():
        async with Client(server, mode="legacy", elicitation_callback=elicit) as c:
            return await c.call_tool(tool, args)
    return json.loads(asyncio.run(go()).content[0].text)


def _answer(content, action="accept"):
    async def elicit(ctx, params):
        return mt.ElicitResult(action=action, content=content)
    return elicit


def test_loop_question_is_answerable_and_stored(tmp_path):
    root = _loop_root(tmp_path)
    facts = _facts(root)
    assert LOOP in facts.project_loops and "answer" not in facts.project_loops[LOOP]
    owner, text = resolve_question(facts, LOOP)                    # before: refused ("neither a class nor a module")
    assert owner == LOOP and "loop's thread" in text
    server = build_server(prerequisite_problems=[])
    out = _call(server, "answer_sharing_question", {"root": str(root), "question_id": LOOP},
                elicit=_answer({"answer": "yes"}))                 # typed
    assert out["status"] == "answered" and out["subject"] == LOOP and out["answer"] is True, out
    after = _facts(root)
    assert after.project_loops[LOOP]["answer"]["only_loop_thread"] is True
    assert "answered by a person" in after.project_loops[LOOP]["answer"]["by"]


def test_answer_question_uses_the_typed_schema(tmp_path):
    root = _pkg(tmp_path)
    facts = _facts(root)
    qid = next(q.id for q in facts.questions if q.id.startswith("QP") and q.about == "qapp.cases.unknown_method")
    server = build_server(prerequisite_problems=[])
    seen = {}

    async def elicit(ctx, params):
        seen["schema"] = params.requested_schema
        seen["message"] = params.message
        return mt.ElicitResult(action="accept", content={"answer": "3"})          # typed, "3" is forkserver
    out = _call(server, "answer_question", {"root": str(root), "question_id": qid}, elicit=elicit)
    assert out["status"] == "answered" and out["answer"] == "forkserver", out
    assert set(seen["schema"]["properties"]) == {"answer"} and "1) fork; 2) spawn; 3) forkserver" in seen["message"]
    assert _qa(root).get("start_method:qapp.cases.unknown_method")["answer"] == "forkserver"
    # a value outside the schema's enum is refused by the store too
    with pytest.raises(Exception):
        _qa(root).record("start_method:x", "q", "thread", via="elicitation", elicitation=dict(EL))
    # without elicitation: open, recorded as a question the person owes
    out = _call(server, "answer_question", {"root": str(root), "question_id": "usage:qapp.cases.Pool"})
    assert out["status"] == "open" and out["recorded_as_open"]
    oq = _call(server, "open_questions", {"root": str(root)})["open"]
    assert any(q["kind"] == "question" and q["about"] == {"subject": "usage:qapp.cases.Pool"}
               and q["tool"] == "answer_question" for q in oq)
