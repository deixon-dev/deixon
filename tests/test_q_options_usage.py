"""Deployment questions, step 2: F1, the options checklist
(``deploy/options.py``), and F2, the usage and lifecycle contract per public object (``deploy/usage.py``).

F1 lists the options a branch test or a wait in project code reads -- a keyword default of a public entry point, a
command-line flag, an environment variable, a settings constant -- with the code default, ``file:line`` and the
race state under the branch (``reach``). Controls: an option no branch reads, and an enum-like constant compared by
``==``, are not options.

F2 groups the per-class sharing questions under the public object a user holds; an answer for the object settles the
questions of the classes it reaches. Controls: a class no public object reaches stays a per-class question, and with
no answer the proposals are byte-identical.
"""

import textwrap

import pytest

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.mcp.server import build_server
from deixon_engine.survey.slices import propose_slices

EL = {"action": "accept", "request_id": "t-2", "client": "pytest"}

FILES = {
    "optapp/__init__.py": "from .pool import Pool\n",
    "optapp/settings.py": """\
        class Config:
            linger_seconds = 30.0
            verbose = False


        def lingers():
            if Config.linger_seconds > 0:
                return True
            return False
        """,
    "optapp/pool.py": """\
        import argparse
        import os

        FAST = os.environ.get("OPTAPP_FAST", "0")
        NEW = "new"
        MODE_A = 1
        SERVER_KIND = "thread"
        FLAG_ONEWAY = 4


        def dispatch(flags):
            if SERVER_KIND == "thread":
                return 1
            if flags & FLAG_ONEWAY:
                return 2
            return 0


        class _Worker:
            def __init__(self):
                self.pending = {}
                self.state = NEW

            def step(self, k):
                if k in self.pending:
                    del self.pending[k]
                else:
                    self.pending[k] = 1
                if self.state == NEW:
                    self.state = "used"


        class _Ledger:
            def __init__(self):
                self.entries = {}

            def record(self, k):
                if k not in self.entries:
                    self.entries[k] = 0


        _LEDGER = _Ledger()


        def _note(k):
            _LEDGER.record(k)


        class Pool:
            def __init__(self, workers=1, cleanup_closed=False, unused_flag=True):
                self._worker = _Worker()
                self._cleanup_disabled = not cleanup_closed
                self.unused_flag = unused_flag

            def submit(self, k, mode=0):
                if not self._cleanup_disabled:
                    self._worker.step(k)
                _note(k)
                if mode == MODE_A:
                    return 1
                return 0

            def close(self):
                self._worker = None


        def main(argv=None):
            parser = argparse.ArgumentParser()
            parser.add_argument("--journal-file", dest="journal_file", default="")
            args = parser.parse_args(argv)
            if args.journal_file:
                return 1
            if FAST == "1":
                return 2
            return 0
        """,
    "optapp/_internal.py": """\
        class Registry:
            def __init__(self):
                self.items = {}

            def put(self, k):
                if k not in self.items:
                    self.items[k] = 1


        REG = Registry()


        def register(k):
            REG.put(k)
        """,
}


@pytest.fixture(scope="module")
def root(tmp_path_factory):
    from deixon_engine.refine.begin import note_stateless
    r = tmp_path_factory.mktemp("q2") / "q2"
    for rel, text in FILES.items():
        p = r / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    note_stateless(str(r), "options tests run outside a run")
    return r


@pytest.fixture(scope="module")
def facts(root):
    return concurrency_facts(build_index(str(root)))


def _opts(facts):
    from deixon_engine.deploy.options import option_checklist   # new in step 2: each test fails alone without it
    return {o["name"]: o for o in option_checklist(facts)["options"]}


def usage_questions(facts):
    from deixon_engine.deploy.usage import usage_questions as u
    return u(facts)


def derived_sharing(facts, answers):
    from deixon_engine.deploy.usage import derived_sharing as d
    return d(facts, answers)


def test_keyword_default_guarding_modelled_state(facts):
    o = _opts(facts)["cleanup_closed"]
    assert o["kind"] == "keyword" and o["default"] == "False" and o["entry"] == "optapp.pool.Pool", o
    assert o["defined_at"].startswith("optapp/pool.py:")
    assert any(g["function"] == "optapp.pool.Pool.submit" and "_cleanup_disabled" in g["test"] for g in o["guards"])
    assert "optapp.pool._Worker.pending" in o["reach"]["items"], o["reach"]


def test_flag_env_and_settings_options(facts):
    opts = _opts(facts)
    j = opts["journal_file"]
    assert j["kind"] == "cli" and j["flag"] == "--journal-file" and j["default"] == "''"
    f = opts["FAST"]
    assert f["kind"] == "env" and f["env"] == "OPTAPP_FAST" and f["default"] == "'0'"
    g = opts["linger_seconds"]
    assert g["kind"] == "config" and g["default"] == "30.0" and g["entry"] == "optapp.settings.Config.linger_seconds"


def test_options_no_branch_reads_and_enum_values_are_not_options(facts):
    opts = _opts(facts)
    assert "unused_flag" not in opts and "verbose" not in opts      # stored or declared, never tested
    assert "NEW" not in opts and "MODE_A" not in opts               # enum values compared by ==
    assert "FLAG_ONEWAY" not in opts                                # a bit flag masked with &
    assert opts["SERVER_KIND"]["default"] == "'thread'"             # a setting compared with a literal stays


def test_f2_groups_sharing_questions_under_the_public_object(facts):
    sq = {q.about: q.id for q in facts.questions if q.id[1:].isdigit()}
    assert "optapp.pool._Worker" in sq and "optapp._internal.Registry" in sq, sq
    u = usage_questions(facts)
    objs = {o["object"]: o for o in u["objects"]}
    assert "optapp.pool.Pool" in objs, objs
    pool = objs["optapp.pool.Pool"]
    assert sq["optapp.pool._Worker"] in pool["covers"]            # held in an attribute of Pool
    assert sq["optapp.pool._Ledger"] in pool["covers"]            # reached only through calls (the closure)
    assert [q["kind"] for q in pool["questions"]] == ["usage", "lifecycle"]
    assert "close" in pool["questions"][1]["text"]
    # control: Registry lives in a private module no public object reaches: still asked per class
    assert sq["optapp._internal.Registry"] in u["residual"]
    assert u["sharing_questions"] == len(sq)


@pytest.mark.parametrize("use,shared", [("threads", True), ("both", True), ("none", False), ("loop", False)])
def test_f2_answer_settles_the_classes_it_reaches(facts, use, shared):
    d = derived_sharing(facts, {"usage:optapp.pool.Pool": {"answer": use, "elicitation": EL}})
    assert d["optapp.pool._Worker"]["shared"] is shared
    assert d["optapp.pool._Worker"]["derived_from"] == ["usage:optapp.pool.Pool"]
    assert "optapp._internal.Registry" not in d                   # control: not reached from Pool


def test_f2_lifecycle_answer_is_derived_too(facts):
    d = derived_sharing(facts, {"lifecycle:optapp.pool.Pool": {"answer": False, "elicitation": EL}})
    assert d["optapp.pool._Worker"]["lifecycle"] is False and "shared" not in d["optapp.pool._Worker"]


F2SELF = {
    "two/__init__.py": "",
    "two/a.py": '''\
        class A:
            def __init__(self):
                self.x = 0

            def bump(self):
                self.x += 1

            def read(self):
                return self.x
    ''',
    "two/b.py": '''\
        from two.a import A

        class B:
            def __init__(self):
                self.a = A()
                self.y = 0

            def poke(self):
                self.a.bump()

            def tick(self):
                self.y += 1
    ''',
}


@pytest.fixture(scope="module")
def facts2(tmp_path_factory):
    r = tmp_path_factory.mktemp("f2self") / "f2self"
    for rel, text in F2SELF.items():
        p = r / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    return concurrency_facts(build_index(str(r)))


@pytest.mark.parametrize("use,shared", [("threads", True), ("both", True), ("none", False), ("loop", False)])
def test_f2_answer_settles_the_answered_object_itself(facts2, use, shared):
    # B reaches A's state, so the transitive False rule wants both answered;
    # the answer about A still settles A's own question by identity.
    # (threads/both already settle transitively, A reaching its own state.)
    d = derived_sharing(facts2, {"usage:two.a.A": {"answer": use, "elicitation": EL}})
    assert d["two.a.A"]["shared"] is shared
    assert d["two.a.A"]["derived_from"] == ["usage:two.a.A"]
    assert "two.b.B" not in d


def test_transitive_shared_wins_over_self_not_shared(facts2):
    d = derived_sharing(facts2, {"usage:two.a.A": {"answer": "none", "elicitation": EL},
                                 "usage:two.b.B": {"answer": "threads", "elicitation": EL}})
    # B is used from several threads and reaches A's state on the caller's
    # thread: A's state is shared even though A's own use is single-threaded
    assert d["two.a.A"]["shared"] is True


def _norm(d):
    """The proposals with their timings removed."""
    if isinstance(d, dict):
        return {k: _norm(v) for k, v in d.items() if k != "seconds"}
    if isinstance(d, list):
        return [_norm(x) for x in d]
    return d


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def test_proposals_marked_answered_only_with_an_answer(root, tmp_path):
    out = _tool("propose_slices")(root=str(root), limit=50)
    plain = propose_slices(build_index(str(root)), root=str(root)).to_dict(limit=50)
    assert out["owed_due"] == []     # the tool's own key, at its value here: no earlier run recorded a choice
    assert _norm({k: v for k, v in out.items() if k not in ("saved", "next", "owed_due", "cost")}) == _norm(plain)   # control: no answer, nothing added
    from deixon_engine.deploy.answers import QuestionAnswers
    from deixon_engine.mcp.server import _sharing_answers
    QuestionAnswers(root).record("usage:optapp.pool.Pool", "q", "none", via="elicitation", elicitation=dict(EL))
    try:
        out = _tool("propose_slices")(root=str(root), limit=50)
        # answered-not-shared proposals move to the closed_by_answers appendix, marks kept
        listed = out["scored_proposals"] + out.get("closed_by_answers", [])
        marks = [q for p in listed for q in p.get("sharing_questions") or [] if "answered" in q]
        assert marks and all(m["answered"]["shared"] is False and "via usage:optapp.pool.Pool" in m["answered"]["by"]
                             for m in marks), marks
        answers, _ = _sharing_answers(str(root), build_index(str(root)))
        assert answers["optapp.pool._Worker"]["shared"] is False
    finally:
        (root / ".deixon" / "answers.json").unlink()


def test_tools_and_first_look_questions(root):
    oc = _tool("option_checklist")(root=str(root))
    assert oc["question"]["id"] == "F1" and "cleanup_closed = False" in oc["question"]["question"]
    uq = _tool("usage_questions")(root=str(root))
    assert any(o["object"] == "optapp.pool.Pool" for o in uq["objects"])
    pd = _tool("propose_deployment_model")(root=str(root), service="optapp")
    flq = pd["first_look_questions"]
    assert flq["F1"]["id"] == "F1" and flq["F2"]["id"] == "F2"
    assert any(o["object"] == "optapp.pool.Pool" for o in flq["F2"]["objects"])
