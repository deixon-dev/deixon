"""Engine defects in deployment reading, lock naming and related facts. Fixtures are synthetic, written to ``tmp_path`` and read statically, never run."""

import sys
import textwrap

from deixon_engine.deploy.infer import library_reading, no_deployment, propose
from deixon_engine.index.concurrency import concurrency_facts, interpreter
from deixon_engine.index.python import build_index
from deixon_engine.survey.census import clone_boundary, python_target, removed_name_uses


def _write(root, files: dict) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))


SETUP = """\
    from setuptools import setup
    setup(name='bar', packages=['bar'], entry_points={'console_scripts': ['bar=bar.cli:main']})
    """


# ----------------------------------------------------------------------------------------------
def test_a_librarys_cli_dockerfile_does_not_make_it_a_service(tmp_path):
    """Console scripts only, and a Dockerfile whose entrypoint is the package's own CLI. Nothing is
    proposed (was a ``default`` profile from the image's runtime), and the Dockerfile is noted, not deciding."""
    _write(tmp_path, {"setup.py": SETUP, "bar/__init__.py": "", "bar/cli.py": "def main():\n    pass\n",
                      "Dockerfile": 'FROM python:3.7-alpine\nCOPY bar bar/\nRUN pip install ./bar\nENTRYPOINT ["bar"]\n'})
    assert propose(tmp_path, "bar") == {}
    out = no_deployment(tmp_path, "bar")
    assert [q["profile"] for q in out["questions"]] == ["library", "library", "library"]
    [noted] = out["noted"]
    assert noted.startswith("Dockerfile (FROM python:3.7-alpine") and "console script `bar`" in noted
    assert "noted, not deciding" in out["note"] and "console scripts only (bar)" in out["note"]


def test_a_dev_or_test_image_of_a_library_is_noted_too(tmp_path):
    _write(tmp_path, {"setup.py": SETUP, "bar/__init__.py": "",
                      "Dockerfile": 'FROM python:3.12\nCOPY . .\nCMD ["python", "-m", "pytest"]\n'})
    assert propose(tmp_path, "bar") == {}
    assert "test/development image" in library_reading(tmp_path)["noted"][0]


def test_real_services_keep_their_deployment_reading(tmp_path):
    """A web server, an exposed port, a program of unknown role, a Procfile or a non-script entry-point group:
    still a deployed service, profile ``default`` with the image's runtime."""
    cases = {
        "gunicorn": ('FROM python:3.12-slim\nCMD ["gunicorn", "-w", "4", "bar.wsgi:app"]\n', {}),
        "expose": ('FROM python:3.12-slim\nEXPOSE 8000\nENTRYPOINT ["bar"]\n', {}),
        "program": ('FROM python:3.12-slim\nCMD ["python", "server.py"]\n', {}),
        "procfile": ('FROM python:3.12-slim\nENTRYPOINT ["bar"]\n', {"Procfile": "web: gunicorn bar.wsgi\n"}),
        "paste": ('FROM python:3.12-slim\nENTRYPOINT ["bar"]\n',
                  {"setup.py": "from setuptools import setup\nsetup(name='bar', entry_points={'console_scripts': "
                               "['bar=bar.cli:main'], 'paste.app_factory': ['main=bar:make']})\n"}),
    }
    for name, (docker, extra) in cases.items():
        root = tmp_path / name
        _write(root, {"setup.py": SETUP, "bar/__init__.py": "", "Dockerfile": docker, **extra})
        models = propose(root, "bar")
        assert list(models) == ["default"], name
        assert models["default"].get("python_runtime") == "cpython-gil", name
        assert library_reading(root) is None, name


# ----------------------------------------------------------------------------------------------
MONITOR = """\
    import sys
    from threading import Thread


    class Monitor(Thread):
        def __init__(self):
            # the 2017 tqdm line: the inner getattr has no default and is evaluated first
            getattr(sys, 'setswitchinterval',
                    getattr(sys, 'setcheckinterval'))(100)
            Thread.__init__(self)
    """

GUARDED = """\
    import sys


    def a():
        try:
            sys.setswitchinterval(1)
        except AttributeError:
            sys.setcheckinterval(100)


    def b():
        if hasattr(sys, 'setcheckinterval'):
            sys.setcheckinterval(100)


    def c():
        getattr(sys, 'setcheckinterval', lambda n: None)(100)


    def d():
        try:
            sys.setcheckinterval(100)
        except AttributeError:
            pass


    def e():
        return sys.version_info < (3, 9) and sys.getcheckinterval()
    """


def test_eager_use_of_a_name_removed_in_39_says_the_code_cannot_run_there(tmp_path):
    _write(tmp_path, {"mon/__init__.py": "", "mon/_monitor.py": MONITOR})
    target, _ = python_target(build_index(tmp_path))
    assert "(cannot run on CPython ≥ 3.9: sys.setcheckinterval at mon/_monitor.py:9)" in target
    assert "a runtime this code cannot run on" in target


def test_guarded_uses_of_removed_names_are_not_evidence(tmp_path):
    _write(tmp_path, {"mon/__init__.py": "", "mon/guarded.py": GUARDED})
    idx = build_index(tmp_path)
    assert removed_name_uses(idx, ["mon/guarded.py"]) == []
    assert "cannot run" not in python_target(idx)[0]


# ----------------------------------------------------------------------------------------------
def test_the_interpreter_version_is_stated_as_an_assumption(tmp_path):
    _write(tmp_path, {"mon/__init__.py": "", "mon/_monitor.py": MONITOR})
    idx = build_index(tmp_path)
    note = clone_boundary(idx).switch_note
    assert interpreter() in note and "may differ on other Python versions" in note and "WeakSet" in note
    facts = concurrency_facts(idx)
    if (3, 12) <= sys.version_info[:2] <= (3, 14):
        assert facts.switch_analysis.endswith(note)     # what every verdict's assumptions quote


# ----------------------------------------------------------------------------------------------
BARS = """\
    from threading import RLock


    class Bar(object):
        _lock = RLock()
        _instances = set()
        monitor = None

        def __new__(cls, *args):
            instance = object.__new__(cls)
            with cls._lock:
                cls._instances.add(instance)
            return instance

        def __init__(self):
            self.pos = 0

        @classmethod
        def _decr_instances(cls, instance):
            with cls._lock:
                cls._instances.remove(instance)
                for inst in cls._instances:
                    inst.clear()
                if not cls._instances and cls.monitor:
                    cls.monitor = None

        @classmethod
        def make(cls):
            return cls()

        def clear(self):
            self.pos = 0


    class SubBar(Bar):
        pass
    """


def test_cls_in_a_classmethod_is_typed_as_its_class(tmp_path):
    """A classmethod ``_decr_instances``: ``with cls._lock:`` was ``?cls._lock@...``, so lock steps gave mismatch."""
    _write(tmp_path, {"bars/__init__.py": "", "bars/core.py": BARS})
    f = concurrency_facts(build_index(tmp_path))
    d = f.functions["bars.core.Bar._decr_instances"]
    assert [a["lock"] for a in d["acquires"]] == ["bars.core.Bar._lock"]
    writes = {(a["state"], tuple(a["locks"])) for a in d["accesses"] if a["rw"] == "write"}
    assert ("bars.core.Bar._instances", ("bars.core.Bar._lock",)) in writes
    assert ("bars.core.Bar.monitor", ("bars.core.Bar._lock",)) in writes
    # the set's elements come from ``object.__new__(cls)``: instances of Bar (or SubBar), so inst.clear() resolves
    [clear] = [c for c in d["calls"] if c["text"] == "inst.clear"]
    assert clear["status"] == "proj" and "bars.core.Bar.clear" in clear["targets"]
    # calling cls constructs, it does not call an instance
    [mk] = f.functions["bars.core.Bar.make"]["calls"]
    assert mk["status"] == "proj" and "bars.core.Bar.__init__" in mk["targets"]
