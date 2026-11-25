"""Dual-target signals from the package itself (survey/census.py ``python_target``).

Vendored copies and scripts outside the package do not count as Python 2 evidence. With only that rule, a
package read ``3.x (no Python 2 evidence found)`` though the package branches on ``six.PY2``, keeps a
``MakeFile_PY2`` class, and its ``setup.cfg`` says ``python_requires >=2.7`` beside Python 2 classifiers. A Python 2
branch in the package, or package metadata that admits 2.x, now says ``2.x and 3.x`` and is named. A version check
alone does not: one that only guards Python 3 code, or whose Python 2 arm only rejects Python 2, says ``3.x``.
Fixtures are synthetic files under tmp_path, read statically and never run."""

import ast
import textwrap

import pytest

from deixon_engine.index.python import build_index
from deixon_engine.survey.census import _py2_branches, package_metadata, python_target, requires_admits_python2

SWITCH = "switch-point analysis assumes CPython 3.12-3.14"
DUAL_TAIL = f"); {SWITCH}: on Python 2 its switch points and GIL verdicts may not hold"


def _tree(tmp_path, files: dict[str, str]):
    root = tmp_path / "t"
    for rel, text in files.items():
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(textwrap.dedent(text))
    return root


def _target(tmp_path, files):
    return python_target(build_index(_tree(tmp_path, files)))


# a dual-target shape: six branches both ways, a Python 2 class chosen in the else arm
CHEROOT_LIKE = {
    "chr/__init__.py": "",
    "chr/makefile.py": """
        import socket
        import six
        class MakeFile_PY2(getattr(socket, '_fileobject', object)):
            def write(self, data):
                return len(data)
        class StreamWriter(object):
            pass
        if not six.PY2:
            MakeFile = StreamWriter
        else:
            MakeFile = MakeFile_PY2
        """,
    "chr/wsgi.py": """
        import six
        def env(v):
            if six.PY2:
                return v.decode('ISO-8859-1')
            return v
        def mv(m):
            return bytes(m) if six.PY2 else m.tobytes()
        def flag(sock):
            return six.PY2 and hasattr(sock, '_sock')
        """,
}


def test_six_branches_in_the_package_say_dual_target(tmp_path):
    target, ev = _target(tmp_path, CHEROOT_LIKE)
    assert target == (
        "2.x and 3.x (Python 2 branches: chr/makefile.py:9 `if not six.PY2: ... else:` (a Python 2 branch); "
        "chr/wsgi.py:4 `if six.PY2:` (a Python 2 branch); chr/wsgi.py:8 `... if six.PY2 else ...` (a Python 2 "
        "branch); chr/wsgi.py:10 `six.PY2 and ...` (a Python 2 branch)" + DUAL_TAIL)
    assert ev == ["chr/makefile.py:9 `if not six.PY2: ... else:` (a Python 2 branch)",
                  "chr/wsgi.py:4 `if six.PY2:` (a Python 2 branch)",
                  "chr/wsgi.py:8 `... if six.PY2 else ...` (a Python 2 branch)",
                  "chr/wsgi.py:10 `six.PY2 and ...` (a Python 2 branch)"]


def test_an_or_chain_whose_tail_runs_only_on_python_2(tmp_path):
    target, ev = _target(tmp_path, {"pk/__init__.py": "", "pk/h.py": """
        import six
        def skip(k, v):
            return not six.PY2 or not isinstance(v, bytes)
        """})
    assert ev == ["pk/h.py:4 `not six.PY2 or ...` (a Python 2 branch)"]
    assert target.startswith("2.x and 3.x (Python 2 branches: pk/h.py:4 ")


@pytest.mark.parametrize("test", ["PY2", "not PY3", "IS_PY2", "compat.PY2", "six.PY2", "sys.version_info[0] == 2",
                                  "sys.version_info.major < 3", "sys.version_info[:2] < (3, 0)",
                                  "(3,) > sys.version_info", "PY2 and x"])
def test_the_version_tests_a_python_2_branch_is_read_from(test):
    tree = ast.parse(f"def f(x):\n    if {test}:\n        return x.encode('utf-8')\n    return x\n")
    assert _py2_branches("pk/c.py", tree) == [f"pk/c.py:2 `if {test}:` (a Python 2 branch)"]


@pytest.mark.parametrize("test", ["PY3", "sys.version_info >= (3, 8)", "sys.version_info >= (2, 6)", "x", "PY2 or x",
                                  "sys.version_info[1] == 2", "3 > 2"])
def test_tests_whose_true_arm_also_runs_on_python_3(test):
    tree = ast.parse(f"if {test}:\n    y = 1\n")
    assert _py2_branches("pk/c.py", tree) == []


def test_package_metadata_alone_says_dual_target(tmp_path):
    files = {"pk/__init__.py": "", "pk/a.py": "def f():\n    return 1\n",
             "setup.cfg": """
                 [metadata]
                 name = pk
                 classifiers =
                     Programming Language :: Python :: 2
                     Programming Language :: Python :: 2.7
                     Programming Language :: Python :: 3
                 [options]
                 python_requires = >=2.7,!=3.0.*,!=3.1.*
                 """}
    target, ev = _target(tmp_path, files)
    assert target == ("2.x and 3.x (package metadata: setup.cfg python_requires `>=2.7,!=3.0.*,!=3.1.*` (admits "
                      "2.x); setup.cfg classifier `Programming Language :: Python :: 2`; setup.cfg classifier "
                      "`Programming Language :: Python :: 2.7`" + DUAL_TAIL)
    assert len(ev) == 3


def test_setup_py_and_pyproject_are_parsed_never_run(tmp_path):
    root = _tree(tmp_path, {
        "pk/__init__.py": "",
        "setup.py": """
            import pathlib
            pathlib.Path(__file__).with_name('RAN').write_text('setup.py was executed')
            CLASSIFIERS = ['Programming Language :: Python :: 2.6', 'Programming Language :: Python :: 3']
            from setuptools import setup
            setup(name='pk', classifiers=CLASSIFIERS, python_requires='>=2.6')
            """,
        "pyproject.toml": """
            [project]
            name = "pk"
            classifiers = ["Programming Language :: Python :: 2 :: Only"]
            [tool.poetry.dependencies]
            python = "^2.7 || ^3.5"
            """})
    meta = package_metadata(root)
    assert meta == ["setup.py python_requires `>=2.6` (admits 2.x)",
                    "setup.py classifier `Programming Language :: Python :: 2.6`",
                    "pyproject.toml tool.poetry python `^2.7 || ^3.5` (admits 2.x)",
                    "pyproject.toml classifier `Programming Language :: Python :: 2 :: Only`"]
    assert not (root / "RAN").exists()
    assert python_target(build_index(root))[0].startswith("2.x and 3.x (package metadata: setup.py python_requires")
    assert not (root / "RAN").exists()


def test_python_3_metadata_and_unreadable_metadata_say_nothing(tmp_path):
    root = _tree(tmp_path, {"pk/__init__.py": "",
                            "pyproject.toml": '[project]\nrequires-python = ">=3.8"\n'
                                              'classifiers = ["Programming Language :: Python :: 3.8"]\n',
                            "setup.cfg": "this is [not an ini\n", "setup.py": "def broken(:\n"})
    assert package_metadata(root) == []
    assert python_target(build_index(root))[0] == f"3.x (no Python 2 evidence found); {SWITCH}"


@pytest.mark.parametrize("spec, admits", [
    (">=2.7", True), (">=2.7,!=3.0.*,!=3.1.*,!=3.2.*,!=3.3.*", True), (">=2.6, <4", True), ("==2.7.*", True),
    ("~=2.7", True), ("^2.7 || ^3.5", True), (">2.7", True), ("<3", True),
    (">=3.6", False), (">=3", False), ("~=3.8", False), ("^3.8", False), ("==3.*", False), (">= 3.8", False),
    ("garbage", False), ("", False)])
def test_requires_admits_python2(spec, admits):
    assert requires_admits_python2(spec) is admits


def test_a_check_that_only_guards_python_3_code_is_not_dual_target(tmp_path):
    """No else arm: Python 2 runs nothing here, so the check says nothing about Python 2 support."""
    target, ev = _target(tmp_path, {"pk/__init__.py": "", "pk/a.py": """
        import sys
        import six
        if sys.version_info >= (3, 0):
            import asyncio
        if six.PY3:
            import selectors
        """})
    assert target == (f"3.x (no Python 2 evidence in the package; version checks with no Python 2 branch: "
                      f"pk/a.py:4 `sys.version_info >= (3, 0)`); {SWITCH}")
    assert ev == []


def test_a_python_2_arm_that_only_rejects_python_2_is_not_dual_target(tmp_path):
    target, _ = _target(tmp_path, {"pk/__init__.py": "", "pk/a.py": """
        import sys
        import six
        if sys.version_info < (3,):
            raise ImportError("pk needs Python 3")
        if six.PY2:
            sys.exit(1)
        if six.PY2:
            pass
        x = 1 if six.PY3 else None
        """})
    assert target.startswith("3.x (no Python 2 evidence in the package; version checks with no Python 2 branch: "
                             "pk/a.py:4 `sys.version_info < (3,)`)")


def test_the_same_check_with_python_2_metadata_is_dual_target(tmp_path):
    target, ev = _target(tmp_path, {"pk/__init__.py": "", "pk/a.py": """
        import sys
        if sys.version_info >= (3, 0):
            import asyncio
        """, "setup.cfg": "[options]\npython_requires = >=2.7\n"})
    assert target == ("2.x and 3.x (version checks: pk/a.py:3 `sys.version_info >= (3, 0)`; package metadata: "
                      "setup.cfg python_requires `>=2.7` (admits 2.x)" + DUAL_TAIL)
    assert ev == ["pk/a.py:3 `sys.version_info >= (3, 0)`", "setup.cfg python_requires `>=2.7` (admits 2.x)"]


def test_branches_in_vendored_code_and_scripts_outside_the_package_do_not_count(tmp_path):
    target, ev = _target(tmp_path, {
        "pk/__init__.py": "", "pk/a.py": "def f():\n    return 1\n",
        "pk/vendor/six.py": "import sys\nPY2 = sys.version_info[0] == 2\nif PY2:\n    text_type = str\n",
        "benchmarks/run.py": "import six\nif six.PY2:\n    range = xrange\n"})
    assert target == (f"3.x (no Python 2 evidence in the package; Python 2 evidence excluded from vendored code "
                      f"pk/vendor/six.py; scripts outside the package benchmarks/run.py); {SWITCH}")
    assert ev == []


def test_python_2_syntax_with_python_2_metadata_is_still_plain_2x(tmp_path):
    target, _ = _target(tmp_path, {"pk/__init__.py": "", "pk/old.py": "def g():\n    print 'x'\n",
                                   "setup.cfg": "[options]\npython_requires = >=2.6\n"})
    assert target.startswith("2.x (pk/old.py:2 `print` statement)")


def test_metadata_or_branches_alone_never_say_plain_2x(tmp_path):
    target, _ = _target(tmp_path, {**CHEROOT_LIKE, "setup.cfg": "[options]\npython_requires = >=2.7\n"})
    assert target.startswith("2.x and 3.x (")


def test_python_2_names_beside_python_2_metadata_are_dual_target(tmp_path):
    """The vendored-copy rule needed a check that tells 2 from 3 beside the names; a Python 2 branch or metadata now does too."""
    target, ev = _target(tmp_path, {"pk/__init__.py": "", "pk/codec.py": "def is_int(x):\n"
                                                                       "    return isinstance(x, (int, long))\n",
                                    "setup.cfg": "[options]\npython_requires = >=2.7\n"})
    assert target == ("2.x and 3.x (Python 2 code: pk/codec.py:2 the Python 2 builtin `long`; package metadata: "
                      "setup.cfg python_requires `>=2.7` (admits 2.x)" + DUAL_TAIL)
    assert ev == ["pk/codec.py:2 the Python 2 builtin `long`", "setup.cfg python_requires `>=2.7` (admits 2.x)"]


def test_python_2_names_beside_a_python_2_branch_are_dual_target(tmp_path):
    target, _ = _target(tmp_path, {**CHEROOT_LIKE, "chr/codec.py": "def is_int(x):\n"
                                                                     "    return isinstance(x, (int, long))\n"})
    assert target.startswith("2.x and 3.x (Python 2 branches: chr/makefile.py:9 ")
    assert "Python 2 code: chr/codec.py:2 the Python 2 builtin `long`" in target
