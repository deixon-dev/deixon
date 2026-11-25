"""The code index's own resolver (``CodeIndex.import_target`` and ``build_index``) applies Python 2's
implicit relative import only where it would work (the facts side is
``ConcurrencyFacts._check_implicit``, tests/test_facts_contexts_c590.py).

``from threading import Thread`` in ``pkg/worker.py`` named the sibling ``pkg/threading.py`` although that
module binds no ``Thread``: under Python 2 the import would raise, so the file is Python 3 code and the import is the
standard library's. Same for ``import threading`` when the file uses ``threading.Thread`` and the sibling binds no
``Thread``. A sibling that binds the imported name (a Python 2 package) keeps the implicit reading, and so does a
star import in the sibling (unknowable).

Each rule test fails without this rule and passes now; the controls pass on both. Fixtures are our own packages,
written to ``tmp_path`` and read statically."""

import textwrap

from deixon_engine.index.python import build_index

PY2 = 'print "python 2"\n'           # a Python 2 statement: the package is Python 2 code


def _index(root, files):
    files = {"pkg/__init__.py": "", **files}
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    return build_index(str(root))


def _target(idx, name, rel, names=None):
    """``import_target`` for ``from name import <names>`` (or ``import name`` with no names); HEAD's two-argument
    signature reads every statement as before, so a rule test fails there by value, not by signature."""
    try:
        return idx.import_target(name, rel, names) if names is not None else idx.import_target(name, rel, bare=True)
    except TypeError:                                   # HEAD: no ``names`` / ``bare`` parameter
        return idx.import_target(name, rel)


# -- from threading import Thread ------------------------------------------------------------------------------

def test_from_import_sibling_without_the_name_is_the_stdlib(tmp_path):
    idx = _index(tmp_path, {
        "pkg/threading.py": "def helper():\n    return 1\n",
        "pkg/worker.py": "from threading import Thread\n\nclass Worker(Thread):\n    pass\n",
    })
    assert _target(idx, "threading", "pkg/worker.py", ["Thread"]) == "threading"


def test_from_import_sibling_binding_the_name_in_a_python2_package_keeps_the_implicit_reading(tmp_path):
    idx = _index(tmp_path, {
        "pkg/threading.py": PY2 + "class Thread(object):\n    pass\n",
        "pkg/worker.py": PY2 + "from threading import Thread\n\nclass Worker(Thread):\n    pass\n",
    })
    assert idx.py2_files                                  # control: the package is read as Python 2
    assert _target(idx, "threading", "pkg/worker.py", ["Thread"]) == "pkg.threading"


def test_from_import_star_in_the_sibling_keeps_the_implicit_reading(tmp_path):
    idx = _index(tmp_path, {
        "pkg/threading.py": "from os.path import *\n",
        "pkg/worker.py": "from threading import Thread\n",
    })
    assert _target(idx, "threading", "pkg/worker.py", ["Thread"]) == "pkg.threading"


def test_from_import_of_a_sibling_submodule_keeps_the_implicit_reading(tmp_path):
    idx = _index(tmp_path, {
        "pkg/handlers/__init__.py": "",
        "pkg/handlers/threading.py": "x = 1\n",
        "pkg/worker.py": "from handlers import threading\n",
    })
    assert _target(idx, "handlers", "pkg/worker.py", ["threading"]) == "pkg.handlers"


# -- import threading ------------------------------------------------------------------------------------------

def test_import_using_an_attribute_the_sibling_lacks_is_the_stdlib(tmp_path):
    idx = _index(tmp_path, {
        "pkg/threading.py": "def helper():\n    return 1\n",
        "pkg/worker.py": "import threading\n\nt = threading.Thread(target=print)\n",
    })
    assert _target(idx, "threading", "pkg/worker.py") == "threading"


def test_import_using_only_attributes_the_sibling_binds_keeps_the_implicit_reading(tmp_path):
    idx = _index(tmp_path, {
        "pkg/threading.py": PY2 + "def helper():\n    return 1\n",
        "pkg/worker.py": PY2 + "import threading\n\nx = threading.helper()\n",
    })
    assert _target(idx, "threading", "pkg/worker.py") == "pkg.threading"


# -- build_index: the module graph and external names use the same rule -----------------------------------------

def test_build_index_from_import_sibling_without_the_name_is_external(tmp_path):
    idx = _index(tmp_path, {
        "pkg/sub/__init__.py": "def helper():\n    return 1\n",
        "pkg/worker.py": "from sub import Session\n",
    })
    # ``sub`` (a subpackage: its own module) binds no ``Session``: a third-party ``sub``, not pkg.sub
    assert "sub" in idx.external["pkg"]
    assert "pkg.sub" not in idx.imports["pkg"]


def test_build_index_from_import_sibling_binding_the_name_is_local(tmp_path):
    idx = _index(tmp_path, {
        "pkg/sub/__init__.py": PY2 + "class Session(object):\n    pass\n",
        "pkg/worker.py": PY2 + "from sub import Session\n",
    })
    assert "pkg.sub" in idx.imports["pkg"]
    assert "sub" not in idx.external["pkg"]


def test_build_index_import_using_an_attribute_the_sibling_lacks_is_external(tmp_path):
    idx = _index(tmp_path, {
        "pkg/sub/__init__.py": "def helper():\n    return 1\n",
        "pkg/worker.py": "import sub\n\ns = sub.Session()\n",
    })
    assert "sub" in idx.external["pkg"]
    assert "pkg.sub" not in idx.imports["pkg"]


def test_build_index_import_using_bound_attributes_is_local(tmp_path):
    idx = _index(tmp_path, {
        "pkg/sub/__init__.py": PY2 + "def helper():\n    return 1\n",
        "pkg/worker.py": PY2 + "import sub\n\nx = sub.helper()\n",
    })
    assert "pkg.sub" in idx.imports["pkg"]


def test_import_target_without_a_statement_leaves_the_check_to_the_caller(tmp_path):
    # ``ConcurrencyFacts`` asks without ``names`` / ``bare`` and checks each bound name itself (_check_implicit):
    # the index answers as before, so the facts' per-statement rule is the only one applied there
    idx = _index(tmp_path, {
        "pkg/threading.py": "def helper():\n    return 1\n",
        "pkg/worker.py": "import threading\nfrom threading import local\n\nt = threading.Thread(target=print)\n",
    })
    assert idx.import_target("threading", "pkg/worker.py") == "pkg.threading"
