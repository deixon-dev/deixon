"""Python target from the package's own code (survey/census.py ``python_target``).

A census once said "2.x" from vendored copies (``six.py``, ``socketpair.py``, ``selectors34.py`` under
``vendor/``) and a ``benchmarks/`` script, while the library was dual-target and ran on CPython 3.14. Vendored copies and scripts outside the package are no evidence about the
library; a package with Python 2 names and a check that tells 2 from 3 is "2.x and 3.x". Fixtures are synthetic
files under tmp_path, read statically and never run."""

import textwrap

from deixon_engine.index.python import build_index
from deixon_engine.survey.census import python_target

SWITCH = "switch-point analysis assumes CPython 3.12-3.14"


def _tree(tmp_path, files: dict[str, str]):
    root = tmp_path / "t"
    for rel, text in files.items():
        f = root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(textwrap.dedent(text))
    return root


def _target(tmp_path, files):
    return python_target(build_index(_tree(tmp_path, files)))


SIX_LIKE = """
    import sys
    PY2 = sys.version_info[0] == 2
    def print_(*args, **kwargs):
        fp = kwargs.pop("file", sys.stdout)
        def write(data):
            if not isinstance(data, basestring):
                data = str(data)
            if isinstance(fp, file) and isinstance(data, unicode):
                data = data.encode("utf-8")
            fp.write(data)
        for a in args:
            write(a)
    """

LIBRARY = {
    "kfk/__init__.py": "",
    "kfk/client.py": """
        import threading
        from kfk.vendor import six
        class Client:
            def __init__(self):
                self._lock = threading.Lock()
            def send(self, x):
                with self._lock:
                    return six.text_type(x)
        """,
    "kfk/vendor/__init__.py": "",
    "kfk/vendor/six.py": SIX_LIKE,
    "kfk/vendor/selectors34.py": "from collections import Mapping\n",
    "kfk/_vendor/compat.py": "import cPickle\n",
    "kfk/extern/old.py": "def f():\n    print 'x'\n",
    "benchmarks/load_example.py": "import sys\nprint 'loaded'\nN = long(3)\n",
    "setup.py": "import sys\nif sys.version_info < (2, 7):\n    raise SystemExit\n",
}


def test_vendored_code_and_scripts_outside_the_package_are_not_python_2_evidence(tmp_path):
    target, ev = _target(tmp_path, LIBRARY)
    assert target == (
        "3.x (no Python 2 evidence in the package; Python 2 evidence excluded from vendored code "
        "kfk/_vendor/compat.py, kfk/extern/old.py, kfk/vendor/selectors34.py, kfk/vendor/six.py; scripts outside "
        "the package benchmarks/load_example.py, setup.py); " + SWITCH)
    assert ev == []
    from deixon_engine.survey.census import python2_scope
    scope = python2_scope(build_index(tmp_path / "t"))
    assert scope["kfk/vendor/six.py"] == "vendored" and scope["setup.py"] == "script outside the package"
    assert "kfk/client.py" not in scope


def test_python_2_code_in_the_package_itself_still_says_2x(tmp_path):
    files = {**LIBRARY, "kfk/conn.py": "import socket\ndef recv(s):\n    try:\n        return s.recv(1)\n"
                                       "    except socket.error, e:\n        return e.errno\n"}
    target, ev = _target(tmp_path, files)
    assert target.startswith("2.x (kfk/conn.py:5 ")
    assert all(not e.startswith(("kfk/vendor", "benchmarks", "setup.py")) for e in ev)


def test_python_2_names_beside_a_check_that_tells_2_from_3_is_dual_target(tmp_path):
    files = {**LIBRARY,
             "kfk/compat.py": "import sys\nPY2 = sys.version_info[0] < 3\n",
             "kfk/codec.py": "def is_int(x):\n    return isinstance(x, (int, long))\n"}
    target, ev = _target(tmp_path, files)
    assert target.startswith("2.x and 3.x (version checks: kfk/compat.py:2 `sys.version_info[0] < 3`; "
                             "Python 2 code: kfk/codec.py:2 the Python 2 builtin `long`)")
    assert "kfk/codec.py:2 the Python 2 builtin `long`" in ev


def test_python_2_syntax_beside_a_version_check_is_not_dual_target(tmp_path):
    """A file Python 3 cannot run (a print statement) is Python 2 whatever else the package checks."""
    files = {**LIBRARY, "kfk/compat.py": "import sys\nPY2 = sys.version_info[0] < 3\n",
             "kfk/old.py": "def g():\n    print 'x'\n"}
    target, _ = _target(tmp_path, files)
    assert target.startswith("2.x (kfk/old.py:2 `print` statement")


def test_version_guarded_python_2_code_in_the_package_is_not_evidence(tmp_path):
    files = {**LIBRARY, "kfk/compat.py": """
        import six
        import sys
        if six.PY2:
            text = unicode
        if sys.version_info < (3,):
            rng = xrange
        try:
            string_types = basestring
        except NameError:
            string_types = str
        """}
    target, ev = _target(tmp_path, files)
    assert target.startswith("2.x and 3.x (version checks: kfk/compat.py:6 `sys.version_info < (3,)`)")
    assert not any("builtin" in e for e in ev)


def test_a_tree_of_scripts_alone_keeps_its_evidence(tmp_path):
    """With no package, the scripts are the code: a Python 2 script still says 2.x."""
    target, _ = _target(tmp_path, {"tool.py": "print 'hello'\n"})
    assert target.startswith("2.x (tool.py:1 `print` statement)")


def test_a_src_layout_module_is_the_library_not_a_script(tmp_path):
    target, _ = _target(tmp_path, {"src/one.py": "def f(x):\n    return unicode(x)\n",
                                   "src/pk/__init__.py": ""})
    assert target.startswith("2.x (src/one.py:2 the Python 2 builtin `unicode`)")
