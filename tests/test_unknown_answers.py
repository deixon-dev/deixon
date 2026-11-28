"""Explicit unknown answers (2026-11-22 plan): the worst case the user accepts, as a choice.

`unknown` (deployment dims: the `'worst case'` literal) closes the question and
behaves as the worst case the engine would assume without an answer; every
label says `assumed (person unsure)`, never a firm positive. Rule 2: each new
refusal below carries its negative test.
"""

import asyncio
import types

import pytest
import yaml

from answers_helper import person_froze
from deixon_engine.deploy.answers import (QuestionAnswers, file_subjects, load_answers_file, validate, yes_no,
                                             yes_no_unknown)
from deixon_engine.deploy.temporal import enabled, failure_value, progress_value
from deixon_engine.elicitations import is_answered
from deixon_engine.errors import Refusal
from deixon_engine.mcp.server import (LoopThreadAnswer, ProgressAnswer, ScopeAnswer, SharingAnswer,
                                         SigtermAnswer, StartMethodAnswer, UsageAnswer, YesNoAnswer,
                                         YesNoUnknownAnswer, headless_answer)
from deixon_engine.mcp.text_forms import elicit_text
from deixon_engine.sharing import SharingAnswers

ELICITATION = {"action": "accept", "request_id": "test", "client": "test-client"}


class _Ctx:
    """A context whose person types the given answers, one per form; records each form."""

    def __init__(self, *typed):
        self.typed, self.forms = list(typed), []

    async def elicit(self, message, schema):
        from deixon_engine.mcp.text_forms import TextAnswer
        self.forms.append(message)
        return types.SimpleNamespace(action="accept", data=TextAnswer(answer=self.typed.pop(0)))


def test_yes_no_stays_pure_bool_and_unknown_has_its_own_helper():
    assert (yes_no("yes"), yes_no("no"), yes_no("unknown")) is not None
    assert yes_no("yes") is True and yes_no("no") is False and yes_no("unknown") is None
    assert yes_no_unknown("unknown") == "unknown"
    assert yes_no_unknown("YES") is True and yes_no_unknown("n") is False
    assert yes_no_unknown("maybe") is None


@pytest.mark.parametrize("subject", ["process_lock:pkg.mod.c", "loop:pkg.Loop", "lifecycle:pkg.Pool"])
def test_yes_no_subjects_accept_unknown(subject):
    assert validate(subject, "unknown") == "unknown"
    assert validate(subject, "yes") is True and validate(subject, "no") is False
    with pytest.raises(Refusal):
        validate(subject, "maybe")


@pytest.mark.parametrize("subject,value", [("usage:pkg.Pool", "unknown"), ("usage:pkg.Pool", "both"),
                                           ("loop_thread:pkg.Pool", "unknown"),
                                           ("loop_thread:pkg.Pool", "caller_thread"),
                                           ("start_method:pkg.mod.fn", "unknown"),
                                           ("start_method:pkg.mod.fn", "spawn"),
                                           ("scope:pkg.mod", "unknown"), ("scope:pkg.mod", "used")])
def test_pick_subjects_accept_unknown_and_keep_their_words(subject, value):
    assert validate(subject, value) == value
    with pytest.raises(Refusal):
        validate(subject, "maybe")


def test_progress_value_takes_unknown_but_no_bound_with_it():
    assert progress_value("unknown") == {"expects_return": "unknown", "within_s": None}
    assert progress_value({"expects_return": "unknown"}) == {"expects_return": "unknown", "within_s": None}
    assert progress_value({"expects_return": "unknown", "within_s": 5}) is None
    assert progress_value("yes") == {"expects_return": True, "within_s": None}
    with pytest.raises(Refusal):
        validate("progress:pkg.Pool.close", {"expects_return": "unknown", "within_s": 5})


def test_failure_value_takes_unknown_including_sigterm():
    assert failure_value("worker_kill", "unknown") == "unknown"
    assert failure_value("sigterm", "unknown") == "unknown"
    assert failure_value("sigterm", "drain") == "drain"
    assert validate("failure:worker_kill", "unknown") == "unknown"
    with pytest.raises(Refusal):
        validate("failure:worker_kill", "maybe")


def test_unknown_enables_no_failure():
    assert enabled("worker_kill", "unknown") is False
    assert enabled("sigterm", "unknown") is False
    assert enabled("worker_kill", True) is True


def test_only_if_takes_a_value_for_literal_gates():
    from deixon_engine.mcp.text_forms import _only_if_met
    assert _only_if_met("a", {"a": True}) is True
    assert _only_if_met("a", {"a": False}) is False
    assert _only_if_met("a=yes", {"a": "yes"}) is True
    assert _only_if_met("a=yes", {"a": "no"}) is False
    assert _only_if_met("a=yes", {"a": "unknown"}) is False
    assert _only_if_met("a=yes", {}) is False


@pytest.mark.parametrize("schema,field", [(YesNoUnknownAnswer, "yes"), (SharingAnswer, "shared")])
def test_yes_no_forms_offer_unknown_as_a_third_numbered_choice(schema, field):
    ctx = _Ctx("3")
    r = asyncio.run(elicit_text(ctx, "Sharing?", schema))
    assert r.action == "accept" and getattr(r.data, field) == "unknown"
    assert "1) yes; 2) no; 3) unknown" in ctx.forms[0]


def test_governance_yes_no_stays_a_strict_bool():
    r = asyncio.run(elicit_text(_Ctx("1"), "Withdraw?", YesNoAnswer))
    assert r.data.yes is True
    r = asyncio.run(elicit_text(_Ctx("2"), "Withdraw?", YesNoAnswer))
    assert r.data.yes is False


@pytest.mark.parametrize("typed,field,value", [("1", "yes", "yes"), ("2", "yes", "no"),
                                               ("YES", "shared", "yes"), ("no", "shared", "no")])
def test_numbers_one_and_two_still_mean_yes_and_no(typed, field, value):
    schema = YesNoUnknownAnswer if field == "yes" else SharingAnswer
    r = asyncio.run(elicit_text(_Ctx(typed), "Sharing?", schema))
    assert getattr(r.data, field) == value


@pytest.mark.parametrize("schema,field,n", [(UsageAnswer, "use", 5), (ScopeAnswer, "status", 3),
                                            (SigtermAnswer, "on_sigterm", 4),
                                            (LoopThreadAnswer, "who", 4), (StartMethodAnswer, "method", 4)])
def test_pick_forms_offer_unknown_last(schema, field, n):
    ctx = _Ctx("unknown")
    r = asyncio.run(elicit_text(ctx, "Which?", schema))
    assert r.action == "accept" and getattr(r.data, field) == "unknown"
    assert f"{n}) unknown" in ctx.forms[0]


def test_progress_asks_a_bound_only_after_yes():
    r = asyncio.run(elicit_text(_Ctx("no"), "Return?", ProgressAnswer))
    assert (r.data.expects_return, r.data.within_s) == ("no", 0)
    ctx = _Ctx("unknown")
    r = asyncio.run(elicit_text(ctx, "Return?", ProgressAnswer))
    assert (r.data.expects_return, r.data.within_s) == ("unknown", 0) and len(ctx.forms) == 1
    ctx = _Ctx("yes", "5")
    r = asyncio.run(elicit_text(ctx, "Return?", ProgressAnswer))
    assert (r.data.expects_return, r.data.within_s) == ("yes", 5.0) and len(ctx.forms) == 2


def test_sharing_record_stores_unknown(tmp_path):
    rec = SharingAnswers(tmp_path).record("pkg.C", "Shared?", "unknown", "", via="elicitation",
                                          elicitation=dict(ELICITATION))
    assert rec["shared"] == "unknown"
    assert SharingAnswers(tmp_path).get("pkg.C")["shared"] == "unknown"
    with pytest.raises(Refusal):
        SharingAnswers(tmp_path).record("pkg.C", "Shared?", "maybe", "", via="elicitation",
                                        elicitation=dict(ELICITATION))


@pytest.mark.parametrize("subject,answer", [("usage:pkg.Pool", "unknown"), ("lifecycle:pkg.Pool", "unknown"),
                                            ("progress:pkg.Pool.close", "unknown"),
                                            ("failure:worker_kill", "unknown"), ("scope:pkg.mod", "unknown"),
                                            ("process_lock:pkg.mod.c", "unknown"),
                                            ("start_method:pkg.mod.fn", "unknown")])
def test_typed_record_stores_unknown_and_closes_the_question(tmp_path, subject, answer):
    QuestionAnswers(tmp_path).record(subject, "Q?", answer, "", via="elicitation",
                                     elicitation=dict(ELICITATION))
    assert QuestionAnswers(tmp_path).get(subject)["answer"] in ("unknown", {"expects_return": "unknown",
                                                                            "within_s": None})
    assert is_answered(tmp_path, "question", {"subject": subject}) is True


def _write(root, body):
    p = root / ".deixon" / "answers.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump({"decided_by": {"client": "file-client"}, **body}))


def test_answers_file_accepts_unknown_per_family(tmp_path):
    _write(tmp_path, {"sharing": {"pkg.C": "unknown"}, "process_lock": {"pkg.mod.c": "unknown"},
                      "loop": {"pkg.Loop": "unknown"},
                      "usage": {"pkg.Pool": {"use": "unknown", "close_concurrent": "unknown",
                                             "loop": "unknown"}},
                      "progress": {"pkg.Pool.close": "unknown"},
                      "failure": {"worker_kill": "unknown", "sigterm": "unknown"}})
    person_froze(tmp_path)
    af = load_answers_file(tmp_path)
    subs = file_subjects(af)
    assert subs["process_lock:pkg.mod.c"] == "unknown" and subs["loop:pkg.Loop"] == "unknown"
    assert subs["usage:pkg.Pool"] == "unknown" and subs["lifecycle:pkg.Pool"] == "unknown"
    assert subs["loop_thread:pkg.Pool"] == "unknown"
    assert subs["progress:pkg.Pool.close"] == {"expects_return": "unknown", "within_s": None}
    assert subs["failure:worker_kill"] == "unknown" and subs["failure:sigterm"] == "unknown"


def test_headless_typed_returns_the_files_unknown(tmp_path):
    _write(tmp_path, {"usage": {"pkg.Pool": "unknown"}})
    person_froze(tmp_path)
    out = headless_answer("answer_question", {"root": str(tmp_path), "question_id": "usage:pkg.Pool"},
                          elicitable=False)
    assert out["status"] == "answered" and out["answered_by"] == "file-client"
    assert QuestionAnswers(tmp_path).get("usage:pkg.Pool")["answer"] == "unknown"


def test_every_touched_form_fits_one_form_limit_with_realistic_names():
    from deixon_engine.deploy.answers import QUESTION_TEXT, _question_text
    from deixon_engine.deploy.model import GO_QUESTIONS, NODE_QUESTIONS, QUESTIONS
    from deixon_engine.refine.questions import FORM_LIMIT
    from deixon_engine.mcp.server import CHOICE_DIMENSIONS, StartMethodAnswer
    from deixon_engine.mcp.text_forms import _form, _plan

    def fits(message, schema):
        return len(_form(message, _plan(schema)[0], True, 1, 1)) <= FORM_LIMIT

    x = "pkg.Pool"
    pairs = [(QUESTION_TEXT["usage"].format(x=x), UsageAnswer),
             (QUESTION_TEXT["lifecycle"].format(x=x), YesNoUnknownAnswer),
             (QUESTION_TEXT["scope"].format(x="pkg.mod"), ScopeAnswer),
             (QUESTION_TEXT["progress"].format(x="pkg.Pool.close"), ProgressAnswer),
             (QUESTION_TEXT["start_method"].format(x="pkg.mod.fn"), StartMethodAnswer),
             (QUESTION_TEXT["loop_thread"].format(x=x), LoopThreadAnswer),
             (_question_text("failure", "worker_kill"), YesNoUnknownAnswer),
             (_question_text("failure", "sigterm"), SigtermAnswer),
             ("Is one `pkg.Pool` object used by several threads at once?", SharingAnswer),
             ("Are pkg.Loop's callbacks called only from the loop's thread? No if some other thread calls them.",
              YesNoUnknownAnswer),
             ("Is `m.lock` one object in both processes, held around both accesses? Threading locks copy on fork; "
              "spawn/forkserver make new ones; name matches may differ.",
              YesNoUnknownAnswer)]
    for message, schema in pairs:
        assert fits(message, schema), (message, schema)
    for dim, text in list(QUESTIONS.items()) + list(GO_QUESTIONS.items()) + list(NODE_QUESTIONS.items()):
        if dim in CHOICE_DIMENSIONS:
            schema, _, short = CHOICE_DIMENSIONS[dim]
            assert fits(f"shop (prod): {short}", schema), dim
        else:
            assert len(f"shop (prod): {text}") <= FORM_LIMIT, dim   # free text: message only


def _pool_pkg(root):
    pkg = root / "u"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text('"""pool and worker."""\n')
    (pkg / "pool.py").write_text(
        '"""A pool whose callers touch one counter two ways."""\n'
        "class Worker:\n"
        "    def __init__(self):\n"
        "        self.n = 0\n\n"
        "    def read(self):\n"
        "        return self.n\n\n\n"
        "class Pool:\n"
        "    def __init__(self):\n"
        "        self.w = Worker()\n\n"
        "    def value(self):\n"
        "        return self.w.read()\n\n"
        "    def bump(self):\n"
        "        self.w.n += 1\n\n"
        "    def close(self):\n"
        "        self.w = None\n")
    return root


def _pool_facts(root):
    from deixon_engine.index.concurrency import concurrency_facts
    from deixon_engine.index.python import build_index
    return concurrency_facts(build_index(str(root)))


def test_unknown_usage_derives_assumed_shared_not_not_shared(tmp_path):
    from deixon_engine.deploy.usage import derived_sharing
    facts = _pool_facts(_pool_pkg(tmp_path))
    assert any(q.about == "u.pool.Worker" for q in facts.questions)      # control: asked per class
    d = derived_sharing(facts, {"usage:u.pool.Pool": {"answer": "unknown", "elicitation": dict(ELICITATION)}})
    rec = d["u.pool.Worker"]
    assert rec["shared"] == "unknown" and rec["derived_from"] == ["usage:u.pool.Pool"]
    assert "person unsure" in rec["comment"] and "assumed shared" in rec["comment"]
    assert "answered" not in rec["comment"] or "unsure" in rec["comment"]


def test_unknown_lifecycle_derives_assumed_concurrent_never_not(tmp_path):
    from deixon_engine.deploy.usage import derived_sharing
    facts = _pool_facts(_pool_pkg(tmp_path))
    d = derived_sharing(facts, {"lifecycle:u.pool.Pool": {"answer": "unknown", "elicitation": dict(ELICITATION)}})
    assert d["u.pool.Worker"]["lifecycle"] == "unknown"
    assert "lifecycle:u.pool.Pool" in d["u.pool.Worker"]["derived_from"]


_QCASES = '''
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


def _qapp(root):
    pkg = root / "qapp"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text('"""typed questions."""\n')
    (pkg / "cases.py").write_text(_QCASES)
    return root


def _record(root, subject, answer):
    return QuestionAnswers(root).record(subject, "q", answer, via="elicitation", elicitation=dict(ELICITATION))


def test_unknown_start_method_keeps_code_methods_and_notes_unsure(tmp_path):
    facts = _pool_facts(_qapp(tmp_path))
    assert [q for q in facts.questions if q.id.startswith("QP") and q.about == "qapp.cases.unknown_method"]
    _record(tmp_path, "start_method:qapp.cases.unknown_method", "unknown")
    after = _pool_facts(tmp_path)
    s = next(x for x in after.process_facts["starts"] if x["function"] == "qapp.cases.unknown_method")
    assert s["methods"] == ["default"] and "person unsure" in s["how"], s
    assert not [q for q in after.questions if q.id.startswith("QP") and q.about == "qapp.cases.unknown_method"]


def test_unknown_lock_maps_to_no_with_an_unsure_note(tmp_path):
    facts = _pool_facts(_qapp(tmp_path))
    c0 = next(c for c in facts.candidates if c.state.startswith("qapp.cases.lock_around_value.")
              and ".counter@" in c.state)
    assert c0.lock_question
    _record(tmp_path, f"process_lock:{c0.state}", "unknown")
    after = _pool_facts(tmp_path)
    c1 = next(c for c in after.candidates if c.state == c0.state)
    assert not c1.lock_question and c1.score == c0.score + 2              # as no: excludes nothing
    assert any("it excludes nothing" in n and "unsure" in n for n in c1.notes), c1.notes
    assert not [q for q in after.questions if q.id.startswith("QL") and q.about == c1.state]


def test_unknown_progress_scaffolds_no_fairness_with_an_unsure_line():
    from deixon_engine.skeleton.tla import _progress_note
    temporal = {"progress:pkg.Pool.close": {"answer": {"expects_return": "unknown", "within_s": None},
                                           "elicitation": dict(ELICITATION)}}
    fair: list = []
    [line] = _progress_note("pkg.Pool.close", "Close", temporal, fair)
    assert fair == [] and "unsure" in line and "no fairness" in line


def test_unknown_failure_emits_no_placeholder():
    from deixon_engine.skeleton.tla import _failure_defs
    temporal = {"failure:worker_kill": {"answer": "unknown", "elicitation": dict(ELICITATION)},
                "failure:sigterm": {"answer": "unknown", "elicitation": dict(ELICITATION)}}
    assert _failure_defs(temporal, set()) == []


def test_unknown_scope_acts_on_nothing():
    from deixon_engine.deploy.effects import scope_answers
    assert scope_answers({"scope:pkg.mod": {"answer": "unknown"}}) == {}


def test_loop_unknown_becomes_an_assumption_not_a_dependency():
    from deixon_engine.confirm import _loop_answer_tail
    assumptions, depends = _loop_answer_tail("pkg.Loop", "loop:pkg.Loop",
                                             {"question": "Q?", "answer": {"only_loop_thread": "unknown"}})
    assert depends == [] and len(assumptions) == 1 and "person unsure" in assumptions[0]
    assumptions, depends = _loop_answer_tail("pkg.Loop", "loop:pkg.Loop", {"question": "Q?"})
    assert assumptions == [] and len(depends) == 1 and "until it is answered" in depends[0]


def test_sharing_depends_on_unknown_says_assumed_not_unanswered():
    import types
    from deixon_engine.confirm import _sharing_dep_assumption
    facts = types.SimpleNamespace(questions=[types.SimpleNamespace(id="Q7", about="pkg.C")])
    out = _sharing_dep_assumption(facts, {"pkg.C": {"shared": "unknown"}}, "Q7", "Shared?")
    assert out == "assumed yes (person unsure): Shared?"
    out = _sharing_dep_assumption(facts, {"pkg.C": {"shared": "unknown", "derived_from": ["usage:pkg.Pool"]}},
                                  "Q7", "Shared?")
    assert out == "assumed yes (person unsure via usage:pkg.Pool): Shared?"
    out = _sharing_dep_assumption(facts, {}, "Q7", "Shared?")
    assert out == "unanswered sharing question Q7, assumed yes: Shared?"


def _dmodel(**answered):
    from deixon_engine.deploy.model import DeploymentModel, Value
    m = DeploymentModel("svc", "prod")
    for dim, value in answered.items():
        m.values[dim] = Value(value, "test", "answered")
    return m


def test_unsure_marks_worst_case_answers_only():
    m = _dmodel(db_isolation="worst case", threads="2")
    assert m.unsure("db_isolation") is True
    assert m.unsure("threads") is False and m.unsure("cache") is False
    assert _dmodel(db_isolation="UNKNOWN").unsure("db_isolation") is True


def test_worst_case_isolation_models_read_committed():
    assert "Db_ReadCommitted" in _dmodel(db_isolation="worst case", db_engine="postgres").platform_modules()


def test_worst_case_cache_and_messaging_add_no_modules():
    mods = _dmodel(cache="worst case", messaging="worst case").platform_modules()
    assert [x for x in mods if x.startswith(("Cache_", "Queue_"))] == []


def test_checked_copies_names_the_unsure_answer():
    n, why = _dmodel(instances="worst case").checked_copies()
    assert n == 2 and "person unsure" in why and "worst case" in why


def _fake_index(**signals):
    import types
    return types.SimpleNamespace(of=lambda kind: signals.get(kind, []))


def _site(**kw):
    import types
    d = {"module": "m", "target": "t", "note": "", "function": "f", "file": "m.py", "line": 1}
    d.update(kw)
    return types.SimpleNamespace(**d)


def test_worst_case_messaging_keeps_an_open_mismatch():
    from deixon_engine.survey.census import deployment_mismatches
    index = _fake_index(consumer=[_site(note="unkeyed redelivery")])
    [mismatch] = [m for m in deployment_mismatches(index, _dmodel(messaging="worst case"))
                  if m.kind.startswith("at-least-once")]
    assert mismatch.status == "open" and "person unsure" in mismatch.depends_on


def test_worst_case_threads_keeps_check_then_act_open():
    from deixon_engine.survey.census import deployment_mismatches
    index = _fake_index(**{"check-then-act": [_site(target="a -> b")]})
    [mismatch] = [m for m in deployment_mismatches(index, _dmodel(threads="worst case", instances="1"))
                  if m.kind == "check-then-act on in-process state"]
    assert mismatch.status == "open" and "person unsure" in mismatch.depends_on


def test_worst_case_isolation_keeps_db_check_then_act_open():
    from deixon_engine.survey.census import deployment_mismatches
    index = _fake_index(**{"check-then-act": [_site(target="orders.status")]})
    [mismatch] = [m for m in deployment_mismatches(
        index, _dmodel(threads="8", instances="1", db_isolation="worst case"))
        if m.kind.startswith("check-then-act under")]
    assert mismatch.status == "open" and "person unsure" in mismatch.depends_on


def test_worst_case_answers_unblock_confirmation(tmp_path):
    from deixon_engine.deploy.model import DeploymentModel
    from deixon_engine.deploy.store import DeploymentStore
    store = DeploymentStore(str(tmp_path))
    store.save_proposal(DeploymentModel("svc", "prod"))
    for dim in DeploymentModel("svc", "prod").dimensions():
        store.record_answer("svc", "prod", dim, "worst case", via="elicitation", elicitation=dict(ELICITATION))
    m = store.load_stored("svc", "prod")
    assert m.unknown() == []
    out = store.confirm("svc", "prod", shown=m.text_for_confirmation(), via="elicitation",
                        elicitation=dict(ELICITATION))
    assert out.confirmed is True
