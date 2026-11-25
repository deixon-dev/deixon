"""Engine defects: ``@loop`` thread sets over cfg constants, and example deployments.

1. An ``@loop`` tag naming a thread set defined over cfg constants (``Tasks == Closers \\cup Readers``,
``Tasks == 1..Threads``) was unreadable, so confirm was ``uncertain``; it is now evaluated with the cfg's constant
assignments, and what the evaluator cannot read is asked of TLC; what neither resolves stays ``uncertain`` with a
reason naming the expression.

2. A library's example deployment (``example/deployment/kubernetes``) made ``propose`` propose a service profile;
deployment files under example, docs, test-suite ... directories never decide a profile now.

Fixtures are synthetic, written to ``tmp_path``; the code is read statically, never run.
"""

import textwrap

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import _loop_decls, _tlc_loop_ids, confirm_counterexample
from deixon_engine.deploy.infer import library_reading, no_deployment, propose
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.tla.cfg import read_cfg
from deixon_engine.tla.text import read_module

from test_asyncio_confirm_093c import CODE, DEADLOCK


# ---------------------------------------------------------------------------------------------- the evaluator
def _decls(defs: str, cfg: str, threads, tag: str = "Tasks", tlc=None):
    mod = read_module(f"---- MODULE M ----\nEXTENDS Naturals\n{defs}\n\\* @loop L: {tag}\n====\n")
    return _loop_decls(mod, read_cfg(cfg), {str(t) for t in threads}, tlc=tlc)


def test_a_definition_over_cfg_constants_with_cup_resolves():
    """Tasks == Closers \\cup Writers \\cup Readers, each a cfg constant."""
    decl, problems = _decls("CONSTANTS Closers, Writers, Readers\nTasks == Closers \\cup Writers \\cup Readers",
                            "CONSTANT Closers = {1, 2}\nCONSTANT Writers = {11, 12}\nCONSTANT Readers = {}\n",
                            [1, 2, 11, 12, 3])
    assert problems == [] and decl == {"1": "L", "2": "L", "11": "L", "12": "L"}, (decl, problems)


def test_a_range_over_a_cfg_constant_resolves():
    """Tasks == 1..Threads with Threads = 2 in the cfg; bounds may be arithmetic."""
    decl, problems = _decls("CONSTANT Threads\nTasks == 1..Threads", "CONSTANT Threads = 2\n", [1, 2])
    assert problems == [] and decl == {"1": "L", "2": "L"}, problems
    decl, problems = _decls("CONSTANT N\nTasks == 0..(N + 1) \\ {0}", "CONSTANT N = 2\n", [1, 2, 3])
    assert problems == [] and sorted(decl) == ["1", "2", "3"], problems


def test_a_cfg_constant_named_directly_resolves_with_model_values():
    decl, problems = _decls("CONSTANT Tasks", "CONSTANT Tasks = {t1, t2}\n", ["t1", "t2"])
    assert problems == [] and decl == {"t1": "L", "t2": "L"}, problems
    # the tag may also hold the expression itself
    decl, problems = _decls("CONSTANTS A, B", "CONSTANT A = {1}\nCONSTANT B = {1, 2, 3}\n", [1, 2, 3],
                            tag="B \\ A, 1")
    assert problems == [] and sorted(decl) == ["1", "2", "3"], problems


def test_a_nested_definition_with_cap_and_setminus_resolves():
    defs = ("CONSTANTS N, Main\nWorkers == 1..N\nAll == Workers \\union {Main}\n"
            "Tasks == (All \\setminus {2}) \\intersect (0..10)")
    decl, problems = _decls(defs, "CONSTANT N = 3\nCONSTANT Main = 0\n", [0, 1, 2, 3])
    assert problems == [] and sorted(decl) == ["0", "1", "3"], problems


@pytest.mark.parametrize("defs, cfg, named", [
    ("CONSTANTS Closers\nPick(S) == S\nTasks == Pick(Closers)", "CONSTANT Closers = {1}\n", "Pick applied to arguments"),
    ("CONSTANTS Closers, Readers\nTasks == Closers \\cup Readers", "CONSTANT Closers = {1}\n",
     "Readers (a CONSTANT the cfg does not assign)"),
    ("CONSTANT Closers\nTasks == {c + 10 : c \\in Closers}", "CONSTANT Closers = {1}\n",
     "`{c + 10 : c \\in Closers}` (a set-builder) in the definition of Tasks"),
])
def test_an_unresolvable_expression_is_uncertain_and_named(defs, cfg, named):
    decl, problems = _decls(defs, cfg, [1])
    assert decl == {} and len(problems) == 1, problems
    assert "the @loop L tag lists 'Tasks', which could not be resolved to thread ids" in problems[0] \
        and named in problems[0], problems[0]
    # TLC's answer, when asked, is taken; its failure is added to the reason
    decl, problems = _decls(defs, cfg, [1, 11], tlc=lambda what: (["11"], ""))
    assert problems == [] and decl == {"11": "L"}, problems
    decl, problems = _decls(defs, cfg, [1], tlc=lambda what: (None, "TLC could not evaluate it (error: boom)"))
    assert named in problems[0] and problems[0].endswith("; TLC could not evaluate it (error: boom)"), problems


def test_tlc_evaluates_a_set_builder_with_the_cfg_constants(tmp_path):
    (tmp_path / "SB.tla").write_text("---- MODULE SB ----\nEXTENDS Naturals\nCONSTANT Closers\nVARIABLE x\n"
                                     "Writers == {c + 10 : c \\in Closers}\nTasks == Closers \\cup Writers\n"
                                     "Init == x = 0\nNext == x' = x\nSpec == Init /\\ [][Next]_x\n====\n")
    (tmp_path / "SB.cfg").write_text("SPECIFICATION Spec\nCONSTANT Closers = {1, 2}\n")
    assert _tlc_loop_ids(tmp_path / "SB.tla", tmp_path / "SB.cfg", "Tasks", library=[]) == \
        (["1", "2", "11", "12"], "")
    # TLC prints 1..3 for a run of integers
    assert _tlc_loop_ids(tmp_path / "SB.tla", tmp_path / "SB.cfg", "1..3, Closers", library=[]) == \
        (["1", "2", "3", "1", "2"], "")
    ids, why = _tlc_loop_ids(tmp_path / "SB.tla", tmp_path / "SB.cfg", "Nope(1)", library=[])
    assert ids is None and why.startswith("TLC could not evaluate it"), why


# ---------------------------------------------------------------------------------------------- end to end
FORMS = {
    # the forms spec authors write: a definition over cfg constants, a range over one, a set-builder (TLC)
    "Union": ("CONSTANTS Closers, Others\nTasks == Closers \\cup Others",
              "CONSTANT Closers = {1}\nCONSTANT Others = {2}\n"),
    "Range": ("CONSTANT Threads\nTasks == 1..Threads", "CONSTANT Threads = 2\n"),
    "Builder": ("CONSTANT Base\nTasks == {b + 1 : b \\in Base}", "CONSTANT Base = {0, 1}\n"),
    "Literal": ("Tasks == {1, 2}", ""),
    # beyond the evaluator (an operator applied to arguments): TLC gives the value
    "Operator": ("CONSTANTS Closers, Others\nPick(S) == S\nTasks == Pick(Closers) \\cup Others",
                 "CONSTANT Closers = {1}\nCONSTANT Others = {2}\n"),
    # beyond both: a set over a VARIABLE is no constant (TLC refuses it in an ASSUME)
    "Variable": ("Tasks == {1, 2}\nActive == {t \\in Tasks : pc[t] # \"done\"}", "", "Active"),
}


@pytest.fixture(scope="module")
def loop_app(tmp_path_factory):
    root = tmp_path_factory.mktemp("loopsets") / "r10"
    pkg = root / "r9loop"
    d = pkg / ".deixon"
    d.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "app.py").write_text(CODE)
    for name, (defs, consts, *tag) in FORMS.items():
        mod = f"LoopForm{name}"
        text = DEADLOCK.replace("MODULE LoopDeadlock ", f"MODULE {mod} ")
        text = text.replace("LOOPTAG", rf"\* @loop L: {tag[0] if tag else 'Tasks'}")
        text = text.replace("Tasks == {1, 2}", defs)
        (d / f"{mod}.tla").write_text(text)
        (d / f"{mod}.cfg").write_text("SPECIFICATION Spec\n" + consts)
    index = build_index(root)
    return root, index, concurrency_facts(index)


def _confirm_form(loop_app, name):
    root, index, facts = loop_app
    d = root / "r9loop" / ".deixon"
    spec, cfg = d / f"LoopForm{name}.tla", d / f"LoopForm{name}.cfg"
    run = run_tlc(spec, cfg, deadlock=True)
    assert run.outcome == "deadlock", (name, run.outcome, run.message)
    return confirm_counterexample(index, run, spec, cfg, facts=facts, library=[])


@pytest.mark.parametrize("name", ["Union", "Range", "Builder", "Operator"])
def test_each_original_form_confirms_like_literal_ids(loop_app, name):
    ref = _confirm_form(loop_app, "Literal")
    c = _confirm_form(loop_app, name)
    assert ref.verdict == "confirmed", ref.reasons
    assert (c.verdict, c.kind) == (ref.verdict, ref.kind), (name, c.reasons)
    assert any("threads 1, 2 are assumed to run as tasks on one event loop (@loop L)" in a for a in c.assumptions)


def test_an_unresolved_form_end_to_end_is_uncertain_naming_the_expression(loop_app):
    c = _confirm_form(loop_app, "Variable")
    why = " | ".join(c.uncertain + c.reasons)
    assert c.verdict == "uncertain", why
    assert "the @loop L tag lists 'Active', which could not be resolved to thread ids" in why, why
    assert "(a set-builder) in the definition of Active" in why and "TLC could not evaluate it" in why, why


# ----------------------------------------------------------------------------------------------
def _write(root, files: dict) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))


PYPROJECT = """\
    [project]
    name = "bar"
    [project.scripts]
    bar = "bar.cli:main"
    """
K8S = """\
    apiVersion: apps/v1
    kind: Deployment
    metadata: {{name: app}}
    spec:
      replicas: {n}
      template: {{spec: {{containers: [{{name: app, image: app}}]}}}}
    """


def test_a_librarys_example_deployment_is_noted_not_deciding(tmp_path):
    """Console scripts only, and an example application's Kubernetes manifest, Dockerfile and
    Procfiles under example/. Nothing is proposed (was ``default``: 1 replica, runtime from the example image)."""
    _write(tmp_path, {"pyproject.toml": PYPROJECT, "src/bar/__init__.py": "",
                      "example/deployment/kubernetes/deployment.yaml": K8S.format(n=1),
                      "example/deployment/kubernetes/Dockerfile": 'FROM python:3.13-alpine\nCMD ["python", "app.py"]\n',
                      "example/deployment/heroku/Procfile": "web: python app.py\n",
                      "docs/howto/compose.yml": "services:\n  bar:\n    image: bar\n    deploy: {replicas: 4}\n"})
    assert propose(tmp_path, "bar") == {}
    lib = library_reading(tmp_path)
    assert lib is not None
    out = no_deployment(tmp_path, "bar")
    assert [q["profile"] for q in out["questions"]] == ["library", "library", "library"]
    assert out["noted"] == [
        "docs/howto/compose.yml (example deployment under docs/, not this project's)",
        "example/deployment/heroku/Procfile (example deployment under example/, not this project's)",
        "example/deployment/kubernetes/Dockerfile (example deployment under example/, not this project's)",
        "example/deployment/kubernetes/deployment.yaml (example deployment under example/, not this project's)"]
    assert "noted, not deciding" in out["note"]


def test_control_a_service_with_deploy_and_examples_gets_its_profile_from_deploy_only(tmp_path):
    _write(tmp_path, {"pyproject.toml": PYPROJECT, "bar/__init__.py": "",
                      "deploy/k8s/deployment.yaml": K8S.format(n=3),
                      "examples/k8s/deployment.yaml": K8S.format(n=1),
                      "examples/Dockerfile": 'FROM pypy:3\nCMD ["python", "demo.py"]\n'})
    models = propose(tmp_path, "bar")
    assert list(models) == ["default"]
    m = models["default"]
    assert m.get("instances") == "3" and m.values["instances"].source.startswith("deploy/k8s/deployment.yaml")
    assert m.values["python_runtime"].status == "unknown"           # the example's pypy image does not decide
    assert all(not v.source.startswith("examples/") for v in m.values.values())


def test_control_a_test_environment_is_a_profile_but_a_test_suite_is_not(tmp_path):
    """``deploy/test/`` (manifests only) is the ``test`` environment and decides; ``tests/`` holding Python files is
    a test suite, whose manifests do not."""
    _write(tmp_path, {"pyproject.toml": PYPROJECT, "bar/__init__.py": "",
                      "deploy/test/deployment.yaml": K8S.format(n=2),
                      "tests/test_bar.py": "def test_x():\n    pass\n",
                      "tests/k8s/deployment.yaml": K8S.format(n=9)})
    models = propose(tmp_path, "bar")
    assert list(models) == ["test"] and models["test"].get("instances") == "2"


def test_control_only_an_example_deployment_and_no_library_reading_proposes_nothing(tmp_path):
    """No package metadata (no library reading): the example still does not decide; it is noted."""
    _write(tmp_path, {"app.py": "print(1)\n", "examples/k8s/deployment.yaml": K8S.format(n=2)})
    assert library_reading(tmp_path) is None
    assert propose(tmp_path, "app") == {}
    assert no_deployment(tmp_path, "app")["noted"] == [
        "examples/k8s/deployment.yaml (example deployment under examples/, not this project's)"]


def test_control_a_real_procfile_still_reads_as_a_service(tmp_path):
    _write(tmp_path, {"pyproject.toml": PYPROJECT, "bar/__init__.py": "", "Procfile": "web: gunicorn bar:app\n",
                      "example/Procfile": "web: python demo.py\n"})
    assert library_reading(tmp_path) is None
