"""Dispatch resolution through module indirection.

Two shapes leave real registrations unresolved, so their callbacks never reach any context
(``_get_clock_event`` via ``register_timer``, say). Both fixes are by structure: imports, loops and
module assignments; names never decide.

1. *Module-iteration dispatch* (``for m in [pins, mcu]:
   m.add_printer_objects(config)``): a loop variable bound only from list/tuple
   literals whose every element names a project module holds those modules, so
   ``m.setup(v)`` resolves to each module's ``setup`` and binds ``v``. One
   non-module element (or a non-literal iterable) leaves the call unresolved,
   as before.
2. *Module class aliases* (``try: ...; Reactor = PollReactor`` /
   ``except: Reactor = SelectReactor``): a module attribute assigned only
   project classes resolves to those classes, so ``reactor.Reactor(...)``
   constructs each. Any non-class value leaves the call unresolved, as before.

The positive tests fail without these rules and pass
now; the negative tests pass on both. Fixtures are written to ``tmp_path`` and
read statically, never run."""

import ast
import textwrap
from pathlib import Path

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index


def _write(root, files):
    files = {"pkg/__init__.py": "", **files}
    for rel, text in files.items():
        p = Path(root) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    return build_index(str(root))


def _eng(root, files):
    return concurrency_facts(_write(root, files))._engine.e


def _calls(e, q, attr):
    fn = e.fns[q]
    return [c for c in fn.call_nodes
            if isinstance(c.func, ast.Attribute) and c.func.attr == attr]


# ---------------------------------------------------------------- 1. module iteration

MODS = {
    "pkg/moda.py": """\
        class HoldA:
            pass
        def setup(x):
            HoldA.seen = x
    """,
    "pkg/modb.py": """\
        class HoldB:
            pass
        def setup(x):
            HoldB.seen = x
    """,
    "pkg/main.py": """\
        from pkg import moda, modb
        class Cfg:
            pass
        def run(v):
            for m in [moda, modb]:
                m.setup(v)
        run(Cfg())
    """,
}


def test_module_iteration_resolves_each_module(tmp_path):
    e = _eng(tmp_path, MODS)
    (c,) = _calls(e, "pkg.main.run", "setup")
    res = e.resolve_call(c, e.fns["pkg.main.run"])
    assert res.status == "proj", res.status
    assert res.targets == ["pkg.moda.setup", "pkg.modb.setup"], res.targets


def test_module_iteration_binds_arguments(tmp_path):
    e = _eng(tmp_path, MODS)
    assert e.param_types.get(("pkg.moda.setup", "x")) == {"pkg.main.Cfg"}
    assert e.param_types.get(("pkg.modb.setup", "x")) == {"pkg.main.Cfg"}


def test_module_iteration_tuple_counts(tmp_path):
    files = dict(MODS)
    files["pkg/main.py"] = MODS["pkg/main.py"].replace("[moda, modb]", "(moda, modb)")
    e = _eng(tmp_path, files)
    (c,) = _calls(e, "pkg.main.run", "setup")
    assert e.resolve_call(c, e.fns["pkg.main.run"]).targets == ["pkg.moda.setup", "pkg.modb.setup"]


def test_module_iteration_non_module_element_stays_unresolved(tmp_path):
    files = dict(MODS)
    files["pkg/main.py"] = """\
        from pkg import moda
        class Cfg:
            pass
        def run(v, other):
            for m in [moda, other]:
                m.setup(v)
        run(Cfg(), None)
    """
    e = _eng(tmp_path, files)
    (c,) = _calls(e, "pkg.main.run", "setup")
    res = e.resolve_call(c, e.fns["pkg.main.run"])
    assert res.targets == [], res.targets


def test_module_iteration_name_iterable_stays_unresolved(tmp_path):
    files = dict(MODS)
    files["pkg/main.py"] = """\
        from pkg import moda, modb
        class Cfg:
            pass
        MODS = [moda, modb]
        def run(v):
            for m in MODS:
                m.setup(v)
        run(Cfg())
    """
    e = _eng(tmp_path, files)
    (c,) = _calls(e, "pkg.main.run", "setup")
    res = e.resolve_call(c, e.fns["pkg.main.run"])
    assert res.targets == [], res.targets


def test_module_iteration_assigned_var_stays_unresolved(tmp_path):
    files = dict(MODS)
    files["pkg/main.py"] = """\
        from pkg import moda, modb
        class Cfg:
            pass
        def run(v):
            m = moda
            for m in [moda, modb]:
                m.setup(v)
        run(Cfg())
    """
    e = _eng(tmp_path, files)
    (c,) = _calls(e, "pkg.main.run", "setup")
    res = e.resolve_call(c, e.fns["pkg.main.run"])
    assert res.targets == [], res.targets


def test_module_iteration_missing_attr_stays_unresolved(tmp_path):
    files = dict(MODS)
    files["pkg/modb.py"] = "class HoldB:\n    pass\n"
    e = _eng(tmp_path, files)
    (c,) = _calls(e, "pkg.main.run", "setup")
    res = e.resolve_call(c, e.fns["pkg.main.run"])
    assert res.targets == [], res.targets


# ---------------------------------------------------------------- 2. module class aliases

ALIAS = {
    "pkg/factory.py": """\
        class ImplA:
            def __init__(self, x):
                self.x = x
        class ImplB:
            def __init__(self, x):
                self.x = x
        try:
            import select
            select.poll
            Impl = ImplA
        except Exception:
            Impl = ImplB
    """,
    "pkg/main.py": """\
        from pkg import factory
        class Cfg:
            pass
        def run(v):
            return factory.Impl(v)
        run(Cfg())
    """,
}


def test_class_alias_constructs_each_class(tmp_path):
    e = _eng(tmp_path, ALIAS)
    (c,) = _calls(e, "pkg.main.run", "Impl")
    res = e.resolve_call(c, e.fns["pkg.main.run"])
    assert res.status == "proj", res.status
    assert res.targets == ["pkg.factory.ImplA.__init__", "pkg.factory.ImplB.__init__"], res.targets
    assert set(res.ctors) == {"pkg.factory.ImplA", "pkg.factory.ImplB"}, res.ctors


def test_class_alias_call_types_and_binds(tmp_path):
    e = _eng(tmp_path, ALIAS)
    fn = e.fns["pkg.main.run"]
    (c,) = _calls(e, "pkg.main.run", "Impl")
    assert set(e.types(c, fn)) == {"pkg.factory.ImplA", "pkg.factory.ImplB"}
    assert e.param_types.get(("pkg.factory.ImplA.__init__", "x")) == {"pkg.main.Cfg"}
    assert e.param_types.get(("pkg.factory.ImplB.__init__", "x")) == {"pkg.main.Cfg"}


def test_class_alias_plain_assign_counts(tmp_path):
    files = dict(ALIAS)
    files["pkg/factory.py"] = """\
        class ImplA:
            def __init__(self, x):
                self.x = x
        Impl = ImplA
    """
    e = _eng(tmp_path, files)
    (c,) = _calls(e, "pkg.main.run", "Impl")
    res = e.resolve_call(c, e.fns["pkg.main.run"])
    assert res.targets == ["pkg.factory.ImplA.__init__"], res.targets


def test_class_alias_cross_module_counts(tmp_path):
    files = dict(ALIAS)
    files["pkg/other.py"] = """\
        from pkg import factory
        Impl = factory.ImplA
    """
    files["pkg/main.py"] = """\
        from pkg import other
        class Cfg:
            pass
        def run(v):
            return other.Impl(v)
        run(Cfg())
    """
    e = _eng(tmp_path, files)
    (c,) = _calls(e, "pkg.main.run", "Impl")
    res = e.resolve_call(c, e.fns["pkg.main.run"])
    assert res.targets == ["pkg.factory.ImplA.__init__"], res.targets


def test_class_alias_without_init_types_call(tmp_path):
    files = dict(ALIAS)
    files["pkg/factory.py"] = """\
        class ImplA:
            pass
        Impl = ImplA
    """
    files["pkg/main.py"] = """\
        from pkg import factory
        def run():
            return factory.Impl()
        run()
    """
    e = _eng(tmp_path, files)
    fn = e.fns["pkg.main.run"]
    (c,) = _calls(e, "pkg.main.run", "Impl")
    res = e.resolve_call(c, fn)
    assert res.status == "proj", res.status
    assert res.targets == [], res.targets
    assert set(e.types(c, fn)) == {"pkg.factory.ImplA"}


def test_class_alias_non_class_value_stays_unresolved(tmp_path):
    files = dict(ALIAS)
    files["pkg/factory.py"] = """\
        class ImplA:
            def __init__(self, x):
                self.x = x
        Impl = 1
        Impl = ImplA
    """
    e = _eng(tmp_path, files)
    (c,) = _calls(e, "pkg.main.run", "Impl")
    res = e.resolve_call(c, e.fns["pkg.main.run"])
    assert res.targets == [], res.targets
    assert res.status == "ext", res.status


def test_class_alias_non_class_name_stays_unresolved(tmp_path):
    files = dict(ALIAS)
    files["pkg/factory.py"] = """\
        OTH = 1
        class ImplA:
            def __init__(self, x):
                self.x = x
        Impl = ImplA
        Impl = OTH
    """
    e = _eng(tmp_path, files)
    (c,) = _calls(e, "pkg.main.run", "Impl")
    res = e.resolve_call(c, e.fns["pkg.main.run"])
    assert res.targets == [], res.targets
    assert res.status == "unresolved", res.status
