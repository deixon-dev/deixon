"""Static-fact gaps: attributes typed by agreeing construction sites, and class-level registries. Fixtures are synthetic, written to ``tmp_path`` and read statically, never run."""

import textwrap

from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index


def _write(root, files: dict) -> None:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text))


def _facts(root):
    return concurrency_facts(build_index(str(root)))


def _summary(f, state):
    return sorted((a.function.rsplit(".", 1)[-1], a.rw, a.via, tuple(a.locks)) for a in f.accesses(state))


def _locks(f, func):
    return sorted({a[0] for a in f.acquisitions(func)})


# ----------------------------------------------------------------------------------------------
CORE = """\
    import threading


    class Core:
        def __init__(self):
            self.lock = threading.Lock()
            self.handlers = {}


    class Other:
        def __init__(self):
            self.lock = threading.Lock()
            self.handlers = {}


    class Logger:
        def __init__(self, core, depth):
            self._core = core
            self._depth = depth

        def add(self, k, h):
            with self._core.lock:
                handlers = self._core.handlers.copy()
                handlers[k] = h
                self._core.handlers = handlers

        def log(self):
            for h in self._core.handlers.values():
                h()

        def opt(self, depth):
            return Logger(self._core, depth)
    """

# a logging library's shape: the one logger is built in module-level code, by keyword, from an aliased import
INIT = textwrap.dedent("""\
    from .core import Core as _Core
    from .core import Logger as _Logger

    logger = _Logger(core=_Core(), depth=0)
    """)


def test_attribute_typed_by_agreeing_construction_sites_resolves_chained_receivers(tmp_path):
    """``self._core = core`` where every construction site passes a ``Core`` (a module-level keyword site, and
    ``Logger(self._core, depth)`` inside the class): ``self._core.handlers`` is ``Core.handlers`` for reads,
    writes, ``.copy()`` and ``.values()``, and ``with self._core.lock`` takes ``Core.lock``. The
    ``for`` over ``.values()`` also records an ``iter`` read (the iteration is a multi-step access of its own)."""
    _write(tmp_path, {"pkg/__init__.py": INIT, "pkg/core.py": CORE})
    f = _facts(tmp_path)
    assert _summary(f, "pkg.core.Core.handlers") == [
        ("__init__", "write", "construction", ()),
        ("add", "read", "attribute", ("pkg.core.Core.lock",)),
        ("add", "write", "attribute", ("pkg.core.Core.lock",)),
        ("log", "read", "attribute", ()),
        ("log", "read", "iter", ()),
    ]
    assert _locks(f, "pkg.core.Logger.add") == ["pkg.core.Core.lock"]


def test_construction_site_of_unknown_class_leaves_the_receiver_unresolved(tmp_path):
    """Refuting control: one more site passes a value of no known class (a parameter nobody types). The
    parameter is disputed, so ``self._core`` has no class: nothing is attributed to ``Core.handlers`` beyond its
    own ``__init__``, and the lock stays unresolved (``?self._core.lock@...``)."""
    _write(tmp_path, {"pkg/__init__.py": INIT, "pkg/core.py": CORE,
                      "pkg/make.py": "from .core import Logger\n\n\ndef make(x):\n    return Logger(x, 1)\n"})
    f = _facts(tmp_path)
    assert _summary(f, "pkg.core.Core.handlers") == [("__init__", "write", "construction", ())]
    [lock] = _locks(f, "pkg.core.Logger.add")
    assert lock.startswith("?self._core.lock@")


def test_construction_site_passing_a_library_value_leaves_the_receiver_unresolved(tmp_path):
    """Refuting control: a site passes a ``dict`` beside the ``Core`` of the other sites (a test double would
    do the same): disputed, unresolved."""
    _write(tmp_path, {"pkg/__init__.py": INIT + "other = _Logger({}, 1)\n", "pkg/core.py": CORE})
    f = _facts(tmp_path)
    assert _summary(f, "pkg.core.Core.handlers") == [("__init__", "write", "construction", ())]
    assert _locks(f, "pkg.core.Logger.add")[0].startswith("?")


def test_sites_passing_two_project_classes_attribute_to_each(tmp_path):
    """Two project classes at two sites do not dispute: as for a local assigned in two branches, the receiver
    may be either, so each class's item gets the access (a may-set, not a guess of one)."""
    _write(tmp_path, {"pkg/__init__.py": INIT + "from .core import Other as _Other\nother = _Logger(_Other(), 1)\n",
                      "pkg/core.py": CORE})
    f = _facts(tmp_path)
    for c in ("Core", "Other"):
        assert ("log", "read", "attribute", ()) in _summary(f, f"pkg.core.{c}.handlers"), c
    assert _locks(f, "pkg.core.Logger.add") == ["pkg.core.Core.lock", "pkg.core.Other.lock"]


def test_attribute_assigned_from_a_constructor_call_resolves_chained_receivers(tmp_path):
    """``self._core = Core()``: ``self._core.handlers[k] = v`` under ``with self._core.lock`` is a locked item
    write of ``Core.handlers``."""
    _write(tmp_path, {"pkg/__init__.py": "", "pkg/core.py": textwrap.dedent(CORE) + textwrap.dedent("""\


        class Service:
            def __init__(self):
                self._core = Core()

            def put(self, k, v):
                with self._core.lock:
                    self._core.handlers[k] = v
        """)})
    f = _facts(tmp_path)
    assert ("put", "write", "item", ("pkg.core.Core.lock",)) in _summary(f, "pkg.core.Core.handlers")
    assert _locks(f, "pkg.core.Service.put") == ["pkg.core.Core.lock"]


# ----------------------------------------------------------------------------------------------
REG = """\
    import threading


    class Registry:
        _enabled = {}
        _order = []
        _lock = threading.Lock()

        class Inner:
            pass

        def enable(self, items):
            with Registry._lock:
                for n in Registry._enabled:
                    Registry._enabled[n] = True
                Registry._order[:] = items

        def check(self, name):
            try:
                return Registry._enabled[name]
            except KeyError:
                Registry._enabled[name] = False
                return False

        def via_self(self):
            return self._enabled.get("x")

        def via_type(self):
            type(self)._order.append(1)
            return Registry.Inner, Registry.enable

        @classmethod
        def via_cls(cls):
            cls._enabled.clear()
    """


def test_class_attributes_through_the_class_name_are_state(tmp_path):
    """An older ``Logger``: ``Registry._enabled[n] = ...``, ``for n in Registry._enabled``, a slice
    assignment, and ``with Registry._lock``, all one state item with ``self._enabled`` / ``cls._enabled`` /
    ``type(self)._order``. The unlocked insert in ``check`` races the locked iteration in ``enable``."""
    _write(tmp_path, {"pkg/__init__.py": "", "pkg/reg.py": REG})
    f = _facts(tmp_path)
    lock = ("pkg.reg.Registry._lock",)
    en = _summary(f, "pkg.reg.Registry._enabled")
    assert ("enable", "read", "attribute", lock) in en
    assert ("enable", "write", "item", lock) in en
    assert ("check", "read", "attribute", ()) in en
    assert ("check", "write", "item", ()) in en
    assert ("via_self", "read", "attribute", ()) in en
    assert ("via_cls", "write", "clear", ()) in en
    order = _summary(f, "pkg.reg.Registry._order")
    assert ("enable", "write", "item", lock) in order           # Registry._order[:] = items
    assert ("via_type", "write", "append", ()) in order
    assert _locks(f, "pkg.reg.Registry.enable") == ["pkg.reg.Registry._lock"]
    c = {c.state: c for c in f.candidates}
    assert c["pkg.reg.Registry._enabled"].kind == "caller-read-then-write"
    # a method or a nested class read through the class name is not state
    assert not f.accesses("pkg.reg.Registry.Inner") and not f.accesses("pkg.reg.Registry.enable")


def test_class_attribute_through_a_module_qualified_class_name(tmp_path):
    """``reg.Registry._enabled[k] = v`` from another module names the same item."""
    _write(tmp_path, {"pkg/__init__.py": "", "pkg/reg.py": REG,
                      "pkg/use.py": "from . import reg\n\n\ndef touch(k):\n    with reg.Registry._lock:\n"
                                    "        reg.Registry._enabled[k] = 1\n"})
    f = _facts(tmp_path)
    assert ("touch", "write", "item", ("pkg.reg.Registry._lock",)) in _summary(f, "pkg.reg.Registry._enabled")
