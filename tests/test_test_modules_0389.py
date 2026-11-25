"""Test modules are not indexed as the program.

A project that keeps its tests in ``t/unit/test_*.py`` was misread: the index skipped only directories named
``tests`` / ``test``, so about a third of its indexed files were tests and most of its slice proposals had only test
writers. A test
module is now known by its file name (``test_*.py``, ``*_test.py``, ``conftest.py``), and a directory is skipped
when it holds only tests (and package markers) or is named ``t`` and holds tests. A package with its tests beside
its code keeps its code, and a test-named module the program imports (a ``test_utils``) stays.
"""
from pathlib import Path

from deixon_engine.index.python import build_index


def _w(root: Path, rel: str, text: str = "") -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


WRITER = "class Pool:\n    def put(self, x):\n        self.items = x\n"


def _tree(root: Path) -> None:
    _w(root, "pool/__init__.py")
    _w(root, "pool/core.py", WRITER)
    _w(root, "pool/test_core.py", "def test_put():\n    from pool.core import Pool\n    Pool().items = 1\n")
    _w(root, "pool/core_test.py", "def test_other():\n    pass\n")
    _w(root, "conftest.py", "def fixture():\n    pass\n")
    # a ``t/`` layout: t/ holds the test tree and its helpers
    _w(root, "t/__init__.py")
    _w(root, "t/mocks.py", "class Transport:\n    def drain(self):\n        self.events = []\n")
    _w(root, "t/unit/__init__.py")
    _w(root, "t/unit/conftest.py", "def x():\n    pass\n")
    _w(root, "t/unit/test_pool.py", "class test_Pool:\n    def test_put(self):\n        self.items = 2\n")
    # a directory holding only tests and an empty package marker
    _w(root, "checks/__init__.py")
    _w(root, "checks/test_more.py", "def test_more():\n    pass\n")
    # a package whose __init__ is code, beside one test: the code stays
    _w(root, "codeinit/__init__.py", "def helper():\n    return 1\n")
    _w(root, "codeinit/test_helper.py", "def test_helper():\n    pass\n")
    # a test-named module the program imports (aiohttp.test_utils, by aiohttp.pytest_plugin)
    _w(root, "pool/test_utils.py", "class Client:\n    def start(self):\n        self.started = True\n")
    _w(root, "pool/plugin.py", "from .test_utils import (\n    Client,\n)\n")


def test_test_module_names():
    from deixon_engine.index.python import is_test_module
    assert all(map(is_test_module, ["test_x.py", "x_test.py", "conftest.py"]))
    assert not any(map(is_test_module, ["testing.py", "contest.py", "x_tests.py", "test.py", "latest_x.py"]))


def test_test_files_and_test_only_directories_are_not_indexed(tmp_path):
    _tree(tmp_path)
    idx = build_index(tmp_path)
    files = {s.file for s in idx.symbols.values()}
    assert "pool/core.py" in files and "codeinit/__init__.py" in files
    for rel in ("pool/test_core.py", "pool/core_test.py", "conftest.py", "t/mocks.py", "t/unit/test_pool.py",
                "t/unit/conftest.py", "checks/test_more.py", "codeinit/test_helper.py"):
        assert rel not in files, rel
    assert not any(q.startswith(("t.", "checks")) for q in idx.symbols)
    assert "pool.core.Pool.put" in idx.symbols and "codeinit.helper" in idx.symbols
    assert "pool.test_utils.Client.start" in idx.symbols


def test_a_directory_named_t_without_tests_is_kept(tmp_path):
    _w(tmp_path, "t/__init__.py")
    _w(tmp_path, "t/engine.py", WRITER)
    assert "t.engine.Pool.put" in build_index(tmp_path).symbols
