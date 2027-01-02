"""Answers-file deployment: four behaviours of an answers file written ahead of the run.

    A  the answers file's python_runtime (its whole deployment model) reaches confirm_counterexample without
          service/profile: ``mcp.server._model_basis`` resolves the file's profile, else the only confirmed stored
          model; several -> none, said; ``runtime_judged`` says which runtime(s) and why
    B  ``options: {_unlisted: default}``: every unlisted option is answered "default"; the effects module acts on it
          only for a real setting with one unambiguous default, and records undecided guards for the spec author
    C  headless answer_question resolves subjects without facts, and facts ids from a fingerprinted cache (process
          and ``.deixon/cache/questions.json``)
    D  the answers file's deployment.profile corrects a proposed profile ("profile corrected by <client>"); a
          person's elicited answer or confirmation of the proposed profile wins

Every case sits beside its control: no answers file and no stored model leave every output as before.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import textwrap
from pathlib import Path

import pytest
from answers_helper import person_froze  # the person's file, frozen when placed

from deixon_engine.deploy.model import DeploymentModel, Value
from deixon_engine.deploy.store import DeploymentStore
from deixon_engine.errors import Refusal
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.mcp.headless import call_tool
from deixon_engine.mcp import server as srv
from deixon_engine.mcp.server import build_server

HERE = Path(__file__).resolve().parent
FIX = HERE / "fixtures" / "confirm" / "confapp"
CLIENT = "client-a"
EL = {"action": "accept", "request_id": "t-r100", "client": "pytest", "client_version": "0", "at": 0.0}


def _tool(name):
    return build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def _answers(root: Path, body: str) -> None:
    (root / ".deixon").mkdir(parents=True, exist_ok=True)
    (root / ".deixon" / "answers.yaml").write_text(
        f'decided_by: {{client: {CLIENT}, by: maintainer, at: "2026-10-11"}}\n' + textwrap.dedent(body))
    person_froze(root)


def _lib(runtime: str, profile: str = "library", extra: str = "") -> str:
    return (f"deployment:\n  profile: {profile}\n  dimensions: {{python_runtime: {runtime}, "
            f"library_usage: several threads, gil_specialisation: warmed{extra}}}\n  confirm: true\n")


# ============================================================================ A: the runtime reaches confirm

@pytest.fixture()
def app(tmp_path) -> Path:
    from deixon_engine.refine.begin import note_stateless
    root = tmp_path / "confapp"
    shutil.copytree(FIX, root)
    note_stateless(str(root), "answers-deployment tests run outside a run")
    d = root / "confapp" / ".deixon"
    text = (d / "Counter.tla").read_text().replace("MODULE Counter", "MODULE TightCounter").replace(
        "Counter.", "TightCounter.")
    (d / "TightCounter.tla").write_text(text)
    (d / "TightCounter.cfg").write_text((d / "Counter.cfg").read_text())
    (d / "TightCounter.points.json").write_text((d / "Counter.points.json").read_text().replace(
        "Counter.", "TightCounter."))
    return root


def _args(root: Path, **kw) -> dict:
    d = root / "confapp" / ".deixon"
    return {"root": str(root), "bundle": "confapp", "module": str(d / "TightCounter.tla"),
            "cfg": str(d / "TightCounter.cfg"), **kw}


def _confirm(root: Path, **kw) -> dict:
    return _tool("confirm_counterexample")(**_args(root, **kw))


def _store_model(root: Path, service: str, profile: str, runtime: str, confirm: bool) -> None:
    st = DeploymentStore(root)
    m = DeploymentModel(service, profile, {d: Value("n/a", "inferred from a test", "inferred")
                                           for d in DeploymentModel(service, profile).dimensions()})
    m.values["python_runtime"] = Value(runtime, "inferred from a test", "inferred")
    m.values["instances"] = Value("1", "inferred from a test", "inferred")
    m.values["processes"] = Value("1", "inferred from a test", "inferred")
    st.save_proposal(m)
    if confirm:
        st.confirm(service, profile, shown=st.load_stored(service, profile).text_for_confirmation(),
                   via="elicitation", elicitation=dict(EL))


def test_control_no_answers_no_model_keeps_the_output(app, admitting_pool):
    out = _confirm(app)
    c = out["confirmation"]
    assert c["runtime"] == "unknown" and c["verdict"] == "uncertain"
    assert c["by_runtime"] == {"cpython-gil": "refuted", "cpython-free-threaded": "confirmed"}
    assert "runtime_judged" not in out and out["verdict"]["profile"].startswith("none")
    assert sorted(out) == ["branch_conditions", "confirmation", "evidence", "finding_kind", "verdict"]


@pytest.mark.parametrize("runtime,verdict", [("cpython-free-threaded", "confirmed"), ("cpython-gil", "refuted")])
def test_answers_file_runtime_reaches_confirm_without_service_or_profile(app, runtime, verdict, admitting_pool):
    _answers(app, _lib(runtime))
    out = _confirm(app)
    c = out["confirmation"]
    assert (c["runtime"], c["verdict"]) == (runtime, verdict), c["reasons"]
    rj = out["runtime_judged"]
    assert rj["runtimes"] == [runtime] and rj["chosen"] == "answers-file"
    assert f"answered by {CLIENT}" in rj["why"] and "library" in rj["model"] and "confirmed;" in rj["why"]
    assert "library (confirmed)" in out["verdict"]["profile"]


def test_passed_service_and_profile_still_win_over_the_file(app, admitting_pool):
    _answers(app, _lib("cpython-free-threaded"))
    _store_model(app, "confapp", "prod", "cpython-gil", confirm=False)
    out = _confirm(app, service="confapp", profile="prod")
    assert out["confirmation"]["runtime"] == "cpython-gil" and out["confirmation"]["verdict"] == "refuted"
    rj = out["runtime_judged"]
    assert "chosen" not in rj and "passed service/profile" in rj["why"] and rj["model"] == "confapp/prod"


def test_the_only_confirmed_stored_model_is_used(app, admitting_pool):
    _store_model(app, "confapp", "prod", "cpython-free-threaded", confirm=True)
    _store_model(app, "confapp", "staging", "cpython-gil", confirm=False)       # unconfirmed: never chosen
    out = _confirm(app)
    assert out["confirmation"]["runtime"] == "cpython-free-threaded"
    assert out["runtime_judged"]["chosen"] == "only confirmed model" and out["runtime_judged"]["model"] == "confapp/prod"


def test_several_confirmed_models_choose_none_and_say_so(app, admitting_pool):
    _store_model(app, "confapp", "prod", "cpython-free-threaded", confirm=True)
    _store_model(app, "confapp", "staging", "cpython-gil", confirm=True)
    out = _confirm(app)
    assert out["confirmation"]["runtime"] == "unknown" and out["confirmation"]["verdict"] == "uncertain"
    rj = out["runtime_judged"]
    assert rj["chosen"] == "several" and rj["candidates"] == ["confapp/prod", "confapp/staging"]
    assert rj["runtimes"] == ["cpython-gil", "cpython-free-threaded"] and "pass service and profile" in rj["why"]


def test_only_unconfirmed_models_choose_none(app, admitting_pool):
    _store_model(app, "confapp", "prod", "cpython-free-threaded", confirm=False)
    out = _confirm(app)
    assert out["confirmation"]["runtime"] == "unknown"
    assert out["runtime_judged"]["chosen"] == "none" and "unconfirmed" in out["runtime_judged"]["why"]


def test_a_file_profile_with_no_stored_model_is_built_from_the_file(app, admitting_pool):
    _answers(app, _lib("cpython-free-threaded", profile="server").replace(", library_usage: several threads", ""))
    m, basis = srv._model_basis(str(app), None, None)
    assert basis["how"] == "answers-file" and basis["stored"] is False and m.profile == "server"
    assert m.get("python_runtime") == "cpython-free-threaded"
    assert not (app / ".deixon" / "deployment").exists()            # nothing written
    out = _confirm(app)
    assert out["confirmation"]["runtime"] == "cpython-free-threaded"


def test_module_check_names_the_chosen_model(app, admitting_pool):
    d = app / "confapp" / ".deixon"
    args = {"root": str(app), "bundle": "confapp", "module": str(d / "TightCounter.tla"),
            "cfg": str(d / "TightCounter.cfg")}
    assert "deployment_model" not in _tool("module_check")(**args)       # control: nothing to choose from
    _answers(app, _lib("cpython-gil"))
    out = _tool("module_check")(**args)
    assert out["deployment_model"]["how"] == "answers-file" and "library (confirmed)" in out["profile"]


# ============================================================================ D: the file's profile corrects

def _server(root: Path):
    st = DeploymentStore(root)
    m = DeploymentModel("svc", "server", {d: Value("n/a", "inferred from a test", "inferred")
                                          for d in DeploymentModel("svc", "server").dimensions()})
    m.values["threads"] = Value("", "nothing read says", "unknown")
    st.save_proposal(m)
    return st


def _hconfirm(root: Path, profile="server"):
    return srv.headless_answer("confirm_deployment_model", {"root": str(root), "service": "svc", "profile": profile},
                               elicitable=False)


def test_the_files_profile_corrects_a_proposed_one(tmp_path):
    st = _server(tmp_path)
    _answers(tmp_path, _lib("cpython-gil"))
    out = _hconfirm(tmp_path)
    assert out["status"] == "confirmed" and out["profile_correction"] == "library" and out["corrected_by"] == CLIENT
    assert out["label"].endswith(f"; profile corrected by {CLIENT}, was server (proposed) (answers.yaml)"), out
    assert "pass profile='library'" in out["note"]
    assert st.load_stored("svc", "library").confirmed and not st.load_stored("svc", "server").confirmed
    # headless returns it too, instead of refusing
    assert call_tool("confirm_deployment_model", {"root": str(tmp_path), "service": "svc",
                                                  "profile": "server"})["profile_correction"] == "library"
    # and a confirmation without service/profile now uses the file's profile
    m, basis = srv._model_basis(str(tmp_path), None, None)
    assert (m.profile, basis["how"]) == ("library", "answers-file")


def test_control_same_profile_or_no_file_changes_nothing(tmp_path):
    _server(tmp_path)
    assert _hconfirm(tmp_path) is None                                    # no answers file: refused as before
    _answers(tmp_path, "deployment: {profile: server, dimensions: {threads: '4'}}\n")
    out = _hconfirm(tmp_path)
    assert out is None or "profile_correction" not in out


def test_a_persons_elicited_answer_wins_over_the_files_profile(tmp_path):
    st = _server(tmp_path)
    st.record_answer("svc", "server", "threads", "8", via="elicitation", elicitation=dict(EL))
    _answers(tmp_path, _lib("cpython-gil"))
    out = _hconfirm(tmp_path)
    assert out is None or "profile_correction" not in out
    from deixon_engine.deploy.store import file_profile
    assert file_profile(tmp_path, "svc", "server") is None


def test_another_service_in_the_file_corrects_nothing(tmp_path):
    _server(tmp_path)
    _answers(tmp_path, _lib("cpython-gil").replace("  profile: library\n", "  profile: library\n  service: other\n"))
    out = _hconfirm(tmp_path)
    assert out is None or "profile_correction" not in out


# ============================================================================ B: unlisted options are default

HQ = {
    "hq/__init__.py": "from .server import serve\n",
    "hq/adjustments.py": '''\
        class Adjustments:
            _params = (("lookahead", int), ("expose_errors", bool), ("in_use", bool))
            lookahead = 0
            expose_errors = False
            in_use = False

            def __init__(self, **kw):
                for k, v in kw.items():
                    setattr(self, k, v)

            def mark(self):
                self.in_use = True
        ''',
    "hq/channel.py": '''\
        import threading


        class Channel:
            def __init__(self, server, adj):
                self.server = server
                self.adj = adj
                self.requests = []
                self.will_close = False
                self.closing = False
                self.sent = 0
                self.lock = threading.Lock()

            def readable(self):
                return not (
                    self.will_close
                    or self.closing
                    or len(self.requests) > self.adj.lookahead
                )

            def received(self, req):
                with self.lock:
                    self.requests.append(req)
                    if len(self.requests) == 1:
                        self.server.add_task(self)

            def service(self):
                if self.adj.expose_errors:
                    self._report()
                if self.adj.in_use:
                    self.sent = 0
                self.closing = True
                self.requests = []

            def _report(self):
                self.sent = self.sent + 1
        ''',
    "hq/server.py": '''\
        import threading

        from .adjustments import Adjustments
        from .channel import Channel


        class Server:
            def __init__(self, adj):
                self.adj = adj
                self.tasks = []

            def add_task(self, channel):
                self.tasks.append(channel)
                threading.Thread(target=channel.service).start()


        def serve(app, threads=4, **kw):
            adj = Adjustments(**kw)
            if threads > 1:
                adj.mark()
            return Server(adj)
        ''',
}


def _hq(base: Path, options: str | None = None) -> Path:
    base.mkdir(parents=True, exist_ok=True)
    for rel, text in HQ.items():
        p = base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    if options is not None:
        _answers(base, f"options: {options}\n")
    return base


def _dep(root: Path) -> dict:
    return getattr(concurrency_facts(build_index(str(root))), "deployment", None) or {}


def _fjson(root: Path, as_root: Path) -> str:
    d = json.loads(concurrency_facts(build_index(str(root))).to_json(detail=True).replace(str(root), str(as_root)))
    d.pop("seconds")
    return json.dumps(d, sort_keys=True)


def test_loader_accepts_unlisted_default_and_refuses_other_values(tmp_path):
    from deixon_engine.deploy.answers import AnswersFileError, file_subjects, load_answers_file, unlisted_default
    _answers(tmp_path, "options: {_unlisted: default, expose_errors: 'True'}\n")
    af = load_answers_file(tmp_path)
    assert file_subjects(af) == {"option:expose_errors": "True"}                 # _unlisted is no option
    rec = unlisted_default(tmp_path)
    assert rec["answer"] == "default" and rec["unlisted"] and rec["elicitation"]["client"] == CLIENT
    _answers(tmp_path, "options: {_unlisted: yes}\n")
    with pytest.raises(AnswersFileError, match="_unlisted takes only 'default'"):
        load_answers_file(tmp_path)
    _answers(tmp_path, "options: {expose_errors: 'True'}\n")
    assert unlisted_default(tmp_path) is None


def test_control_without_unlisted_the_facts_keep_their_bytes(tmp_path):
    plain = _hq(tmp_path / "plain")
    base = _fjson(plain, plain)
    assert '"deployment"' not in base
    assert _fjson(_hq(tmp_path / "empty", "{}"), plain) == base


def test_an_unlisted_setting_makes_its_excluded_branch_inactive(tmp_path):
    dep = _dep(_hq(tmp_path / "u", "{_unlisted: default}"))
    ina = {(r["function"], r["kind"]): r for r in dep["inactive"]}
    r = ina[("hq.channel.Channel.service", "if body")]
    assert r["option"] == "expose_errors" and r["unlisted"] and r["value"] == "default"
    assert f"answered by {CLIENT} (options._unlisted: default)" in r["why"] and "False" in r["why"]
    assert ina[("hq.channel.Channel._report", "callee")]["option"] == "expose_errors"
    assert dep["options_unlisted"]["acted_on"] == ["expose_errors"]
    assert {"subject": "option:_unlisted", "answer": "default",
            "by": f"answered by {CLIENT}"} in dep["answers"]
    # the confirmation reads it: a step in _report is refuted, citing the answer
    from deixon_engine.deploy.effects import step_check
    rep = ina[("hq.channel.Channel._report", "callee")]
    st = step_check(dep, "hq.channel.Channel._report", rep["file"], rep["lines"][1])
    assert st[0] == "refuted" and "expose_errors" in st[1]


def test_the_lookahead_predicate_shape_is_answered_but_never_a_region(tmp_path):
    """A server guard shape (``readable()``: ``return not (... or len(self.requests) > self.adj.X ...)``).
    The answered default 0 does not decide the predicate (``len(self.requests)`` is state), and no code is dead: the
    request-after-close interleaving stays reachable through the predicate's own window (B8c), so marking
    ``received`` or ``service`` inactive would refute a real finding. The value is recorded with the guard and the
    skeleton header names it."""
    dep = _dep(_hq(tmp_path / "u", "{_unlisted: default}"))
    assert not [r for r in dep["inactive"] if r["option"] == "lookahead"]
    assert not [r for r in dep["inactive"] if r["function"] in ("hq.channel.Channel.received",
                                                                  "hq.channel.Channel.readable")]
    (u,) = [x for x in dep["options_unlisted"]["undecided"] if x["option"] == "lookahead"]
    assert u["code_default"] == "0" and u["guards"][0]["function"] == "hq.channel.Channel.readable"
    from deixon_engine.deploy.effects import skeleton_notes
    notes = skeleton_notes(dep, ["hq.channel.Channel.readable"])
    assert notes and "reads lookahead = default (0," in notes[0] and "model it at that value" in notes[0]


def test_runtime_state_and_keyword_defaults_are_not_read_as_defaults(tmp_path):
    dep = _dep(_hq(tmp_path / "u", "{_unlisted: default}"))
    acted = set(dep["options_unlisted"]["acted_on"])
    why = {x["option"]: x["why"] for x in dep["options_unlisted"]["not_settings"]}
    # in_use is a settings attribute the code writes at run time (Adjustments.mark): not a setting
    assert "in_use" not in acted and "runtime state" in why["in_use"]
    # threads is a keyword default: serve's callers may pass it
    assert "threads" not in acted and "keyword" in why["threads"]
    assert not [r for r in dep["inactive"] if r["option"] in ("in_use", "threads")]
    # control: an explicit answer of the same keyword option still acts (the HEAD rule for named options)
    exp = _dep(_hq(tmp_path / "e", "{threads: '1'}"))
    assert [r for r in exp["inactive"] if r["option"] == "threads"]


def test_an_explicit_answer_wins_over_unlisted(tmp_path):
    dep = _dep(_hq(tmp_path / "u", "{_unlisted: default, expose_errors: 'True'}"))
    assert not [r for r in dep["inactive"] if r["option"] == "expose_errors" and r["kind"] == "if body"]
    assert "expose_errors" not in dep["options_unlisted"]["acted_on"]


def test_an_ambiguous_default_stays_not_stated(tmp_path):
    root = _hq(tmp_path / "amb", "{_unlisted: default}")
    (root / "hq" / "modes.py").write_text(textwrap.dedent('''\
        class Config:
            flavour = "a"


        class Settings:
            flavour = "b"


        def pick(cfg):
            if cfg.flavour == "a":
                return 1
            return 2
        '''))
    dep = _dep(root)
    assert "flavour" in dep["options_unlisted"]["ambiguous_not_answered"]
    assert not [r for r in dep["inactive"] + dep["ambiguous"] if r["option"] == "flavour"]
    # control: an explicit "default" of the same option is recorded ambiguous (named by the person)
    _answers(root, "options: {flavour: default}\n")
    assert [r for r in _dep(root)["ambiguous"] if r["option"] == "flavour"]


def test_tools_read_an_unlisted_option_as_default_answered(tmp_path, admitting_pool):
    root = _hq(tmp_path / "u", "{_unlisted: default}")
    out = _tool("option_checklist")(root=str(root))
    a = out["answered"]["lookahead"]
    assert (a["value"], a["code_default"], a["unlisted"]) == ("default", "0", True)
    assert "not 'not stated'" in out["unlisted"]["note"] and out["unlisted"]["acted_on"] == ["expose_errors"]
    h = srv.headless_answer("answer_question", {"root": str(root), "question_id": "option:lookahead"},
                            elicitable=False)
    assert h["answer"] == "default" and h["unlisted"] and h["answered_by"] == CLIENT
    assert not (root / ".deixon" / "answers.json").exists()          # never stored as an explicit answer
    # control: without _unlisted the option is unanswered (the CLI refuses and records the question)
    plain = _hq(tmp_path / "p", "{expose_errors: 'True'}")
    assert srv.headless_answer("answer_question", {"root": str(plain), "question_id": "option:lookahead"},
                               elicitable=False) is None
    assert "unlisted" not in _tool("option_checklist")(root=str(plain))


# ============================================================================ C: no re-indexing per question

def _typed_mod():
    spec = importlib.util.spec_from_file_location("_tq_r102", HERE / "test_q_typed_questions.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def qroot(tmp_path) -> Path:
    tq = _typed_mod()
    root = tq._loop_root(tq._pkg(tmp_path / "q"))
    (root / ".deixon").mkdir(exist_ok=True)
    srv._TABLES.clear()
    srv._FACTS_CACHE.clear()
    return root


def _either(fn, *a):
    try:
        return ("ok", tuple(fn(*a)))
    except Refusal as exc:
        return ("refused", str(exc))


IDS = ["QP1", "QP2", "QP3", "QL1", "QL2", "QP99", "loop:pkg.loop.hub.Hub", "loop:nope.Loop", "option:x",
       "usage:pkg.loop.hub.Hub", "F2:pkg.loop.hub.Hub", "progress:a.b", "F5:sigterm", "failure:nope", "scope:pkg.loop",
       "bogus", "option:"]


def test_fast_resolution_equals_the_facts_resolution(qroot):
    from deixon_engine.deploy.answers import resolve_typed
    from deixon_engine.sharing import resolve_question
    facts = concurrency_facts(build_index(str(qroot)))
    assert any(i.startswith("QP") for i in facts._question_subjects) and facts.project_loops
    for qid in IDS + list(facts.project_loops):
        assert _either(srv.resolve_typed_fast, str(qroot), qid) == _either(resolve_typed, facts, qid), qid
    for qid in [q.id for q in facts.questions] + ["Q999", "loop:pkg.loop.hub.Hub", "loop:nope", "sharing:pkg.loop.hub.Hub",
                                                  "sharing:no.Such", "nonsense"]:
        assert _either(srv.resolve_question_fast, str(qroot), qid) == _either(resolve_question, facts, qid), qid


def test_subjects_never_build_the_index(qroot, monkeypatch):
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(qroot), "answers-file tests run outside a run")

    def boom(*a, **k):
        raise AssertionError("the index was built")
    monkeypatch.setattr(srv, "build_index", boom)
    for qid in ("option:x", "usage:pkg.loop.hub.Hub", "progress:a.b", "bogus"):
        _either(srv.resolve_typed_fast, str(qroot), qid)
    out = call_tool("answer_question", {"root": str(qroot), "question_id": "option:x"})
    assert out["recorded_as_open"] is True
    from deixon_engine.elicitations import open_questions
    assert open_questions(str(qroot))[0]["about"] == {"subject": "option:x"}


def test_a_new_process_reads_the_table_from_disk(qroot, monkeypatch):
    want = srv.resolve_typed_fast(str(qroot), "QP1")
    assert (qroot / ".deixon" / "cache" / "questions.json").is_file()
    srv._TABLES.clear()
    srv._FACTS_CACHE.clear()

    def boom(*a, **k):
        raise AssertionError("the index was built")
    monkeypatch.setattr(srv, "build_index", boom)
    assert srv.resolve_typed_fast(str(qroot), "QP1") == want
    assert _either(srv.resolve_typed_fast, str(qroot), "QP99")[0] == "refused"


def test_the_cache_follows_code_and_answers(qroot):
    from deixon_engine.deploy.answers import QuestionAnswers
    before = _either(srv.resolve_typed_fast, str(qroot), "QL1")
    assert before[0] == "ok"
    # an answer removes the question: the table must not serve the stale id
    QuestionAnswers(qroot).record(before[1][0], "q", "yes", via="elicitation", elicitation=dict(EL))
    fresh = concurrency_facts(build_index(str(qroot)))
    from deixon_engine.deploy.answers import resolve_typed
    assert _either(srv.resolve_typed_fast, str(qroot), "QL1") == _either(resolve_typed, fresh, "QL1")
    # a code change adds a process start: a new QP id appears
    n = len([i for i in fresh._question_subjects if i.startswith("QP")])
    cases = qroot / "qapp" / "cases.py"
    cases.write_text(cases.read_text() + textwrap.dedent('''

        def another():
            p = multiprocessing.Process(target=work)
            p.start()
        '''))
    new = f"QP{n + 1}"
    assert _either(srv.resolve_typed_fast, str(qroot), new) == \
        _either(resolve_typed, concurrency_facts(build_index(str(qroot))), new)
    assert _either(srv.resolve_typed_fast, str(qroot), new)[0] == "ok"


def test_an_unknown_loop_id_is_refused_not_a_crash_beside_ambiguous_receivers():
    """``project_loops`` also carries ``ambiguous_receivers`` (a list): an unknown ``loop:`` id crashed with an
    AttributeError. It is a refusal naming the detected loops."""
    from deixon_engine.deploy.answers import loop_question

    class F:
        project_loops = {"loop:a.Hub": {"aliases": ["loop:a.Alias"], "question": "q?"},
                         "ambiguous_receivers": [{"function": "a.f"}]}
    with pytest.raises(Refusal, match=r"detected: loop:a\.Hub\)"):
        loop_question(F(), "loop:x.Y")
    assert loop_question(F(), "loop:a.Alias")[0] == "loop:a.Hub"
