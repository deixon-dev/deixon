"""Python 2 target detection in the clone boundary (survey/census.py ``python_target``).

The switch-point analysis assumes CPython 3.12-3.14, so the boundary (and with it census_report and
clone_boundary_report) says when the code targets Python 2. Fixtures are synthetic files written into
tmp_path, read statically and never run."""

import json
import textwrap

import pytest

from deixon_engine.index.python import build_index
from deixon_engine.survey.census import census, clone_boundary, python_target


def _tree(tmp_path, files: dict[str, str]):
    root = tmp_path / "t"
    for rel, text in files.items():
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(textwrap.dedent(text))
    return root


def _target(tmp_path, files):
    return python_target(build_index(_tree(tmp_path, files)))


CLEAN = {"pk/__init__.py": "", "pk/a.py": """
    import sys
    from collections.abc import MutableSet
    if sys.version_info >= (3, 8):
        X = 1
    def f():
        '''A docstring quoting old code: except OSError, e:'''
        print("x")
    """}


def test_python_3_code_says_3x(tmp_path):
    target, ev = _target(tmp_path, CLEAN)
    assert target == "3.x (no Python 2 evidence found); switch-point analysis assumes CPython 3.12-3.14" and ev == []


def test_python_2_syntax_in_an_unparsed_file(tmp_path):
    target, ev = _target(tmp_path, {**CLEAN, "pk/old.py": """
        import os
        def g():
            try:
                os.remove("x")
            except OSError, e:
                print "failed", e
            print
        """})
    assert target.startswith("2.x (pk/old.py:6 `except OSError, e:` (Python 2 except syntax)")
    assert "pk/old.py:7 `print` statement" in ev and "pk/old.py:8 `print` statement" in ev
    assert "switch-point analysis assumes CPython 3.12-3.14" in target


def test_removed_aliases_modules_and_builtins(tmp_path):
    target, ev = _target(tmp_path, {"pk/__init__.py": "", "pk/b.py": """
        import collections
        import cPickle
        class S(collections.MutableSet):
            pass
        def total(xs):
            return reduce(lambda a, b: a + b, xs)
        """})
    assert target.startswith("2.x (")
    assert ev == ["pk/b.py:3 `import cPickle` (a Python 2 module)",
                  "pk/b.py:4 `collections.MutableSet` at module level (removed in Python 3)",
                  "pk/b.py:7 the Python 2 builtin `reduce`"]


def test_compatibility_code_is_not_python_2_evidence(tmp_path):
    target, ev = _target(tmp_path, {"pk/__init__.py": "", "pk/c.py": """
        import sys
        try:
            from collections.abc import MutableSet
        except ImportError:
            from collections import MutableSet
        try:
            import cPickle as pickle
        except ImportError:
            import pickle
        try:
            unicode
        except NameError:
            unicode = str
        from functools import reduce
        PY2 = sys.version_info[0] == 2
        def h(x):
            if PY2:
                return isinstance(x, basestring)
            if sys.version_info < (3,):
                return xrange(3)
            return reduce(max, x)
        def collections_in_a_function():
            import collections
            return collections.Mapping
        """})
    # only the version checks remain: code that also supports Python 2
    assert target.startswith("2.x and 3.x (version checks: pk/c.py:16 `sys.version_info[0] == 2`; "
                             "pk/c.py:20 `sys.version_info < (3,)`)")
    assert ev == ["pk/c.py:16 `sys.version_info[0] == 2`", "pk/c.py:20 `sys.version_info < (3,)`"]


def test_a_python_2_minor_version_test_does_not_guard_the_alias(tmp_path):
    """``if sys.version_info >= (2, 6):`` is true on Python 3 too: the alias under it still runs there."""
    _, ev = _target(tmp_path, {"pk/__init__.py": "", "pk/d.py": """
        import sys, collections
        if sys.version_info >= (2, 6, 0):
            class S(collections.MutableSet):
                pass
        """})
    assert "pk/d.py:4 `collections.MutableSet` at module level (removed in Python 3)" in ev


def test_the_boundary_and_both_reports_carry_it(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    root = _tree(tmp_path, {"pk/__init__.py": "", "pk/old.py": "def g():\n    print 'x'\n"})
    note_stateless(str(root), "census tests run outside a run")
    index = build_index(root)
    b = clone_boundary(index)
    assert b.python_target.startswith("2.x (pk/old.py:2 `print` statement)") and b.python2_evidence
    c = json.loads(census(index).to_json())
    assert c["python_target"] == b.python_target and c["boundary"]["python_target"] == b.python_target
    from deixon_engine.mcp.server import build_server
    tools = build_server(prerequisite_problems=[])._tool_manager._tools
    assert tools["clone_boundary_report"].fn(root=str(root))["python_target"] == b.python_target
    assert tools["census_report"].fn(root=str(root))["python_target"] == b.python_target


@pytest.mark.parametrize("line,expected", [
    ("sys.version_info < (3,)", True), ("sys.version_info >= (3, 0)", True), ("sys.version_info[0] == 2", True),
    ("sys.version_info.major == 3", True), ("sys.version_info >= (2, 6)", True),
    ("sys.version_info >= (3, 8)", False), ("sys.version_info[1] == 2", False), ("x < (3,)", False)])
def test_version_compares(line, expected):
    import ast
    from deixon_engine.survey.census import _version_compare
    assert _version_compare(ast.parse(line, mode="eval").body) is expected


def test_an_except_comma_binding_that_python_3_14_parses_is_still_python_2(tmp_path):
    """PEP 758 makes ``except OSError, e:`` parse as a tuple; the handler using ``e`` gives it away."""
    from deixon_engine.survey.census import _py2_except_tuples
    import ast
    src = "import os\ndef f():\n    try:\n        os.stat('x')\n    except OSError, e:\n        return e.errno\n"
    try:
        tree = ast.parse(src)
    except SyntaxError:
        import pytest
        pytest.skip("this Python does not parse unparenthesised except tuples")
    found = _py2_except_tuples("m.py", tree, src)
    assert found and "except syntax" in found[0]
    ok = "class Custom(Exception): pass\ntry:\n    pass\nexcept OSError, Custom:\n    pass\n"
    assert _py2_except_tuples("m.py", ast.parse(ok), ok) == []
    # a parenthesised tuple is a real tuple of types, even when the body uses its last name
    paren = "import os\ndef f():\n    try:\n        os.stat('x')\n    except (OSError, err):\n        return err\n"
    assert _py2_except_tuples("m.py", ast.parse(paren), paren) == []
