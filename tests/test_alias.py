"""Call resolution through module-global class aliases.

``mod.Alias(...)`` (a module attribute assigned only classes) resolves as a
constructor. The same alias read as a bare global -- a shape like ``IOLoop =
Epoll | Kqueue | ...`` under ``if`` -- resolved nothing: ``IOLoop.instance()``
stayed unresolved and ``instance()`` had zero inbound call edges, so the
double-checked ``_instance`` never paired. Now a bare-global call resolves
through the alias the same way: ``Alias(...)`` constructs each class and
``Alias.m(...)`` calls the method on each (bound only when every target is a
classmethod). Any non-class value still leaves the call unresolved, as before.

The positive tests fail without bare-global alias resolution and pass now; the
negative tests pass on both. Fixtures are written to ``tmp_path`` and read statically,
never run."""

import textwrap
from pathlib import Path

from deixon_engine.index.concurrency import _Engine, concurrency_facts
from deixon_engine.index.python import build_index


def _write(root, files):
    files = {"pkg/__init__.py": "", **files}
    for rel, text in files.items():
        p = Path(root) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))
    return build_index(str(root))


def _eng(root, files):
    e = _Engine(_write(root, files))
    e.infer()
    return e


def _calls(e, q, text):
    from deixon_engine.index.concurrency import _text
    fn = e.fns[q]
    return [c for c in fn.call_nodes if text in _text(c.func)]


ALIAS = {
    "pkg/factory.py": """\
        import sys

        class Base:
            _instance = None

            @classmethod
            def instance(cls):
                if cls._instance is None:
                    cls._instance = cls()
                return cls._instance

            def run(self):
                return self._instance

        class ImplA(Base):
            pass

        class ImplB(Base):
            pass

        if sys.platform == "linux":
            Impl = ImplA
        else:
            Impl = ImplB

        def get():
            return Impl.instance()

        def make(v):
            return Impl(v)
    """,
}


def test_global_alias_method_call_resolves_inherited_classmethod(tmp_path):
    e = _eng(tmp_path, ALIAS)
    fn = e.fns["pkg.factory.get"]
    (c,) = _calls(e, "pkg.factory.get", "instance")
    res = e.resolve_call(c, fn)
    assert res.status == "proj", res.status
    assert res.targets == ["pkg.factory.Base.instance"], res.targets
    assert res.bound is True


def test_global_alias_constructor_constructs_each_class(tmp_path):
    e = _eng(tmp_path, ALIAS)
    fn = e.fns["pkg.factory.make"]
    (c,) = _calls(e, "pkg.factory.make", "Impl")
    res = e.resolve_call(c, fn)
    assert res.status == "proj", res.status
    assert res.targets == [], res.targets           # neither subclass defines __init__
    assert set(res.ctors) == {"pkg.factory.ImplA", "pkg.factory.ImplB"}, res.ctors
    assert set(e.types(c, fn)) == {"pkg.factory.ImplA", "pkg.factory.ImplB"}


def test_global_alias_cross_module_method_call_resolves(tmp_path):
    files = dict(ALIAS)
    files["pkg/user.py"] = """\
        from pkg.factory import Impl

        def get():
            return Impl.instance()
    """
    e = _eng(tmp_path, files)
    fn = e.fns["pkg.user.get"]
    (c,) = _calls(e, "pkg.user.get", "instance")
    res = e.resolve_call(c, fn)
    assert res.targets == ["pkg.factory.Base.instance"], res.targets


def test_global_alias_instance_method_call_is_unbound(tmp_path):
    files = dict(ALIAS)
    files["pkg/factory.py"] += """\

        def drive(obj):
            return Impl.run(obj)
    """
    e = _eng(tmp_path, files)
    fn = e.fns["pkg.factory.drive"]
    (c,) = _calls(e, "pkg.factory.drive", "run")
    res = e.resolve_call(c, fn)
    assert res.targets == ["pkg.factory.Base.run"], res.targets
    assert res.bound is False


def test_global_alias_mixed_values_stay_unresolved(tmp_path):
    files = dict(ALIAS)
    files["pkg/factory.py"] = files["pkg/factory.py"].replace("Impl = ImplB", "Impl = 1")
    e = _eng(tmp_path, files)
    (c,) = _calls(e, "pkg.factory.get", "instance")
    res = e.resolve_call(c, e.fns["pkg.factory.get"])
    assert res.targets == [], res.targets
    assert res.status == "ext", res.status          # the ``1`` value types it outside the project (as for module attributes)


def test_global_holding_instance_still_resolves_through_types(tmp_path):
    files = {"pkg/hold.py": """\
        class Core:
            def ping(self):
                return 1

        H = Core()

        def go():
            return H.ping()
    """}
    e = _eng(tmp_path, files)
    (c,) = _calls(e, "pkg.hold.go", "ping")
    res = e.resolve_call(c, e.fns["pkg.hold.go"])
    assert res.targets == ["pkg.hold.Core.ping"], res.targets   # via the instance, not the alias


def test_aliased_singleton_is_reached_by_its_callers(tmp_path):
    index = _write(tmp_path, ALIAS)
    facts = concurrency_facts(index)
    reaching = facts.contexts_reaching("pkg.factory.Base.instance")
    assert reaching, "instance() has no inbound call edges"
    states = {a.state for a in facts.accesses("pkg.factory.Base._instance")}
    assert states == {"pkg.factory.Base._instance"}
