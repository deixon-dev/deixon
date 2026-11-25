"""A project function a ``python -c`` string runs in a child process is the main thread of that process:
the entry of a ``subprocess:`` context. Contexts in different processes never pair on Python state, and static
confirmation never passes "can run at once" across them."""

import textwrap
import types

from deixon_engine.confirm import _contexts_check
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

PARENT = '''
import subprocess
import sys

CHILD = ("import sys; "
         "from pkg.child import _run; _run(sys.argv[1])")


def launch(job):
    return subprocess.Popen([sys.executable, "-c", CHILD, job])


def launch_literal(job):
    return subprocess.run([sys.executable, "-c", "import pkg.child as c; c._other(1)", job])


def launch_built(name):
    return subprocess.run([sys.executable, "-c", f"from pkg.child import {name}; {name}()"])


def launch_nothing():
    return subprocess.run([sys.executable, "-c", "print(1)"])
'''

CHILD = '''
import threading

COUNT = 0


def _bump():
    global COUNT
    v = COUNT
    COUNT = v + 1


def _run(job):
    threading.Thread(target=_bump).start()
    _bump()


def _other(x):
    return x


def _never():
    return 0


def public_bump():
    global COUNT
    v = COUNT
    COUNT = v + 1
'''


def _facts(tmp_path, parent=PARENT):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "parent.py").write_text(textwrap.dedent(parent))
    (tmp_path / "pkg" / "child.py").write_text(textwrap.dedent(CHILD))
    return concurrency_facts(build_index(str(tmp_path)))


def test_a_private_entry_named_in_a_module_constant_gets_its_own_context(tmp_path):
    f = _facts(tmp_path)
    assert set(f.contexts_reaching("pkg.child._run")) == {"subprocess:pkg.child._run"}
    [ctx] = [c for c in f.contexts if c.id == "subprocess:pkg.child._run"]
    assert ctx.model == "threads" and "python -c in subprocess.Popen in pkg.parent.launch" in ctx.evidence[0]


def test_an_import_alias_in_a_literal_string_is_followed(tmp_path):
    f = _facts(tmp_path)
    assert set(f.contexts_reaching("pkg.child._other")) == {"subprocess:pkg.child._other"}


def test_a_string_built_at_run_time_or_naming_nothing_adds_nothing(tmp_path):
    f = _facts(tmp_path)
    assert f.contexts_reaching("pkg.child._never") == {}
    assert sorted(c.id for c in f.contexts if c.id.startswith("subprocess:")) == [
        "subprocess:pkg.child._other", "subprocess:pkg.child._run"]


def test_a_thread_the_child_starts_pairs_with_the_childs_main_thread_and_never_with_the_parent(tmp_path):
    f = _facts(tmp_path)
    assert f.processes["thread:pkg.child._bump"] == ["subprocess:pkg.child._run"]
    assert f.processes["caller"] == ["main"]
    count = [c for c in f.candidates if c.state == "pkg.child.COUNT"]
    pairs = [set(c.contexts) for c in count]
    assert {"subprocess:pkg.child._run", "thread:pkg.child._bump"} in pairs          # same process: a race
    child = {"subprocess:pkg.child._run", "thread:pkg.child._bump"}
    assert not any("caller" in p and p & child for p in pairs)                       # parent and child: apart


def test_confirmation_never_passes_contexts_in_different_processes(tmp_path):
    f = _facts(tmp_path)
    code = types.SimpleNamespace(facts=f)
    apart = _contexts_check(code, {"caller"}, {"subprocess:pkg.child._run"}, "pkg.child.public_bump",
                            "pkg.child._run", {})
    assert apart.status == "uncertain" and "run in different processes" in apart.reason
    together = _contexts_check(code, {"subprocess:pkg.child._run"}, {"thread:pkg.child._bump"},
                               "pkg.child._run", "pkg.child._bump", {})
    assert together.status == "pass"


def test_without_a_python_c_child_nothing_changes(tmp_path):
    f = _facts(tmp_path, parent="def nothing():\n    return 0\n")
    assert f.processes == {} and '"processes"' not in f.to_json()
    assert not [c for c in f.contexts if c.id.startswith("subprocess:")]
