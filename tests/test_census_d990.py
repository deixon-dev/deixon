"""``python_target`` and the boundary (survey/census.py, index/python.py, index/py2.py).

Four defects, one test group each:

1. A package declaring ``requires-python >=3.7`` read ``2.x and 3.x``, because its ``lib/compat.py`` keeps
   a dead Python 2 ``else:``. Metadata that excludes Python 2 now overrides branches and version checks (not
   Python 2 syntax).
2. An older package uses ``async`` as a module and a function name, so it cannot run on CPython 3.7+; the target
   line did not say so.
3. A ``print`` statement inside a docstring was cited as Python 2 evidence.
4. A module renamed to ``async_`` was listed as a missing import.

Fixtures are synthetic files under tmp_path, read statically and never run."""

import textwrap

from deixon_engine.index.python import build_index
from deixon_engine.survey.census import _py2_syntax, clone_boundary, python_target

SWITCH = "switch-point analysis assumes CPython 3.12-3.14"


def _tree(tmp_path, files: dict[str, str]):
    root = tmp_path / "t"
    for rel, text in files.items():
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(textwrap.dedent(text))
    return root


def _target(tmp_path, files):
    return python_target(build_index(_tree(tmp_path, files)))[0]


# ----------------------------------------------------------------------------- 1. metadata excludes Python 2

COMPAT = """
    import sys
    is_py_3k = (sys.version_info[0] >= 3)
    if is_py_3k:
        maxint = sys.maxsize
    else:
        maxint = sys.maxint
    """
MODERN_RPYC = {"pyproject.toml": '[project]\nname = "rp"\nrequires-python = ">=3.7"\n',
               "rp/__init__.py": "", "rp/compat.py": COMPAT}


def test_metadata_excluding_python2_overrides_dead_branches(tmp_path):
    t = _target(tmp_path, MODERN_RPYC)
    assert t == ("3.x (package metadata excludes Python 2: pyproject.toml requires-python `>=3.7`; dead Python 2 "
                 "branches: rp/compat.py:4 `if is_py_3k: ... else:` (a Python 2 branch); version checks: "
                 f"rp/compat.py:3 `sys.version_info[0] >= 3`); {SWITCH}")


def test_metadata_exclusion_names_the_classifiers_it_overrides(tmp_path):
    files = dict(MODERN_RPYC, **{"setup.py": "from setuptools import setup\nsetup(name='rp', python_requires='>=3.6', "
                                             "classifiers=['Programming Language :: Python :: 2.7'])\n"})
    files.pop("pyproject.toml")
    t = _target(tmp_path, files)
    assert t.startswith("3.x (package metadata excludes Python 2: setup.py python_requires `>=3.6`;")
    assert "Python 2 metadata overridden: setup.py classifier `Programming Language :: Python :: 2.7`" in t


def test_metadata_exclusion_controls(tmp_path):
    # a requirement that admits 2.x is not overridden: still dual
    admits = dict(MODERN_RPYC, **{"pyproject.toml": '[project]\nname = "rp"\nrequires-python = ">=2.7"\n'})
    assert _target(tmp_path / "a", admits).startswith("2.x and 3.x (")
    from deixon_engine.survey.census import metadata_excluding_python2
    # an unreadable requirement excludes nothing
    assert metadata_excluding_python2(_tree(tmp_path / "b", {"setup.cfg": "[options]\npython_requires = banana\n"})) == []
    assert metadata_excluding_python2(_tree(tmp_path / "c", {"pyproject.toml": '[project]\nrequires-python = ">=3.8"\n'})) \
        == ["pyproject.toml requires-python `>=3.8`"]
    # Python 2 syntax says 2.x whatever the metadata declares
    syntax = dict(MODERN_RPYC, **{"rp/old.py": "def f(x):\n    print x\n"})
    assert _target(tmp_path / "d", syntax).startswith("2.x (rp/old.py:2 `print` statement")


# ----------------------------------------------------------------------------- 2. cannot run on CPython 3.7+

OLD_RPYC = {
    "rp/__init__.py": "from rp.helpers import async, timed\n",
    "rp/core/__init__.py": "from rp.core.async import AsyncResult\n",
    "rp/core/async.py": "class AsyncResult(object):\n    pass\n",
    "rp/helpers.py": '''
        def timed(f):
            return f

        def async(proxy):
            """Example::

                async(f)(5)
            """
            return proxy
        ''',
}


def test_async_as_a_name_cannot_run_on_37(tmp_path):
    t = _target(tmp_path, OLD_RPYC)
    assert t == ("3.x (no Python 2 evidence found) (cannot run on CPython ≥ 3.7: `async` used as a name at "
                 f"rp/core/async.py, rp/helpers.py:5); {SWITCH}, a runtime this code cannot run on, so its switch "
                 "points and GIL verdicts are about an interpreter it does not run on")


def test_async_uses_are_named_when_nothing_defines_it(tmp_path):
    t = _target(tmp_path, {"pk/__init__.py": "", "pk/f.py": "import lib\n\ndef close(h):\n    h.close(async=True)\n"})
    assert "(cannot run on CPython ≥ 3.7: `async` used as a name at pk/f.py:4)" in t


def test_async_controls(tmp_path):
    # a modern package: ``async.py`` is a shim that parses, nothing uses the name: no clause
    modern = {"rp/__init__.py": "", "rp/core/__init__.py": "from rp.core.async_ import AsyncResult\n",
              "rp/core/async_.py": "class AsyncResult(object):\n    pass\n",
              "rp/core/async.py": "from rp.core.async_ import *\n"}
    assert "cannot run" not in _target(tmp_path / "a", modern)
    # a script outside the package says nothing about the package
    script = {"rp/__init__.py": "", "demo.py": "def async(x):\n    return x\n"}
    assert "cannot run" not in _target(tmp_path / "b", script)
    # Python 2 syntax already runs on no Python 3: no 3.7 clause on its 2.x
    syntax = dict(OLD_RPYC, **{"rp/old.py": "def f(x):\n    print x\n"})
    t = _target(tmp_path / "c", syntax)
    assert t.startswith("2.x (rp/old.py:2 `print` statement") and "cannot run" not in t


def test_name_lines_skips_strings_and_comments():
    from deixon_engine.index.py2 import name_lines
    text = 'x = "async"  # async\ndef async(a):\n    return a.async\n'
    assert name_lines(text, {"async"}) == {"async": [2, 3]}


# ----------------------------------------------------------------------------- 3. strings are not evidence

# does not parse even through the rewrite (a dedent to no outer level), so the census reads it line by line
UNPARSED_DOCSTRING = '''
    def buffiter(obj):
        """Example::

            for id, name in buffiter(rows):
                print id, name
        """
        # print commented, out
            x = 1
      y = 2
    '''


def test_docstring_print_is_not_python2_evidence(tmp_path):
    root = _tree(tmp_path, {"rp/__init__.py": "", "rp/helpers.py": UNPARSED_DOCSTRING})
    index = build_index(root)
    assert index.of("unparsed-file")
    t, ev = python_target(index)
    assert t == f"3.x (no Python 2 evidence found); {SWITCH}" and ev == []


def test_code_print_beside_a_docstring_is_still_evidence(tmp_path):
    text = UNPARSED_DOCSTRING + "print 'real'\n"
    assert _py2_syntax("m.py", textwrap.dedent(text)) == ["m.py:11 `print` statement"]


def test_literal_lines():
    from deixon_engine.index.py2 import literal_lines
    text = 'a = 1\n"""\nprint x\n"""\n# print y\nb = """x\nprint z"""\n'
    assert literal_lines(text) == {2, 3, 4, 5, 7}
    assert literal_lines('s = "unterminated\n') is None


# ----------------------------------------------------------------------------- 4. rewrite artefacts

def test_rewrite_artefact_is_not_a_missing_import(tmp_path):
    root = _tree(tmp_path, dict(OLD_RPYC, **{"rp/core/protocol.py": "from rp.core import async\nimport rp.core.async\n"}))
    index = build_index(root)
    assert index.py2_files["rp/core/__init__.py"]["renames"] == {"async": "async_"}
    assert clone_boundary(index).missing_imports == []
    assert [s for s in index.of("missing-import")] == []


def test_a_renamed_import_that_is_missing_is_reported_by_its_original_name(tmp_path):
    root = _tree(tmp_path, {"rp/__init__.py": "", "rp/core/__init__.py": "from rp.core.await import x\n"})
    assert clone_boundary(build_index(root)).missing_imports == ["rp.core.await"]


def test_a_real_async_underscore_module_still_resolves(tmp_path):
    # the file has ``async`` renamed, and the clone holds a real ``async_`` module too: the import that names
    # ``async_`` in the original text resolves to it
    root = _tree(tmp_path, {"rp/__init__.py": "", "rp/async_.py": "x = 1\n",
                            "rp/m.py": "from rp.async_ import x\n\ndef async(a):\n    return a\n"})
    index = build_index(root)
    assert index.py2_files["rp/m.py"]["renames"] == {"async": "async_"}
    assert clone_boundary(index).missing_imports == []
