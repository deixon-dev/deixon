"""Code index (src/deixon_engine/index/python.py): ctypes foreign functions bound at module level are external
call targets of kind "ctypes", so an ``@external <module>.<global>`` tag can name one."""

import textwrap

import pytest

from deixon_engine.index.python import build_index

LIB = '''
import ctypes
import ctypes.util as cu
from ctypes import CDLL, CFUNCTYPE, c_int

libc = CDLL(cu.find_library("c"))
k32 = ctypes.windll.kernel32 if False else None

try:
    add_watch = CFUNCTYPE(c_int, c_int)(("inotify_add_watch", libc))
except AttributeError:
    add_watch = None
getpid = getattr(libc, "getpid")
by_index = libc["write"]
NOT_FFI = libc._name
'''

OTHER = '''
from .lib import libc

rm_watch = libc.inotify_rm_watch
'''


@pytest.fixture(scope="module")
def index(tmp_path_factory):
    root = tmp_path_factory.mktemp("ix_ctypes")
    pkg = root / "cx"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "lib.py").write_text(textwrap.dedent(LIB))
    (pkg / "other.py").write_text(textwrap.dedent(OTHER))
    return build_index(root)


def test_library_globals_and_their_foreign_functions(index):
    ct = index.ctypes_targets()
    assert set(ct["libs"]) == {"cx.lib.libc"}
    t = ct["targets"]
    assert {k for k, v in t.items() if v["global"]} == {"cx.lib.add_watch", "cx.lib.getpid", "cx.lib.by_index",
                                                         "cx.other.rm_watch"}
    assert t["cx.lib.add_watch"]["foreign"] == "inotify_add_watch" and t["cx.lib.add_watch"]["how"] == "prototype"
    assert t["cx.lib.by_index"]["foreign"] == "write"
    assert t["cx.other.rm_watch"]["lib"] == "cx.lib.libc"           # a library imported from another module


def test_external_call_accepts_a_ctypes_target_and_still_refuses_other_globals(index):
    assert index.external_call("cx.lib.add_watch")[0] == "ctypes"           # bound inside a try block
    kind, sym = index.external_call("cx.lib.getpid")
    assert kind == "ctypes" and sym is not None and sym.name == "cx.lib.getpid"
    assert index.external_call("cx.other.rm_watch")[0] == "ctypes"
    assert index.external_call("cx.lib.libc.inotify_init") == ("ctypes", None)     # lib.name used directly
    assert index.external_call("cx.lib.NOT_FFI")[0] == "unresolved"
    assert index.external_call("cx.lib.libc._name")[0] == "unresolved"
    assert index.external_call("redis.Redis.set") == ("library", None)
