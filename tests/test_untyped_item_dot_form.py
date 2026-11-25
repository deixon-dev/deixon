"""The skeleton names untyped items in the lint-clean dot form.

A skeleton header named the items ``Manager._fire:event.cause`` and
``Manager._fire:event.effects``; tagging a VARIABLE with exactly that name is
refused (``TAG-CODE-UNKNOWN``), and the user worked around it with the
parameter-attribute form (``Manager._fire.event.cause``). The skeleton now emits
the dot form, which the lint accepts, everywhere it names such an item.
"""

from pathlib import Path

from deixon_engine.index.python import build_index
from deixon_engine.skeleton.tagged_forms import names_code
from deixon_engine.skeleton.tla import generate

CHANNEL = "class Channel:\n    def __init__(self):\n        self.release = None\n"

RES = '''from . import memory, redis


class Resource:
    def __init__(self):
        self._dirty = set()

    def new(self, kind):
        if kind == 1:
            return redis.Channel()
        return memory.Channel()

    def acquire(self, kind):
        R = self.new(kind)
        self._dirty.add(R)

        def release():
            self.release(R)
        R.release = release
        return R

    def release(self, resource):
        self._dirty.discard(resource)

    def borrow(self):
        return self.acquire(1)
'''

COLON = "rpkg.res.Resource.acquire:R.release"
DOTTED = "rpkg.res.Resource.acquire.R.release"


def _pkg(tmp_path: Path) -> Path:
    root = tmp_path / "r113"
    (root / "rpkg").mkdir(parents=True)
    (root / "rpkg" / "__init__.py").write_text("")
    (root / "rpkg" / "redis.py").write_text(CHANNEL)
    (root / "rpkg" / "memory.py").write_text(CHANNEL)
    (root / "rpkg" / "res.py").write_text(RES)
    return root


def test_not_declared_names_the_dot_form_the_lint_accepts(tmp_path):
    root = _pkg(tmp_path)
    index = build_index(root)
    sk = generate(index, ("rpkg",), functions=["rpkg.res.Resource.acquire", "rpkg.res.Resource.release"],
                  module="Res2")
    assert DOTTED in sk.slice["not_declared"] and COLON not in sk.slice["not_declared"]
    assert f"\\* not declared: {DOTTED} (written by" in sk.text
    assert COLON not in sk.text
    assert names_code(index, DOTTED)


def test_declared_untyped_variable_is_tagged_with_the_dot_form(tmp_path):
    root = _pkg(tmp_path)
    sk = generate(build_index(root), ("rpkg",),
                  functions=["rpkg.res.Resource.acquire", "rpkg.res.Resource.release",
                             "rpkg.res.Resource.borrow"],
                  module="Res", state=[COLON])
    assert DOTTED in sk.slice["declared"] and COLON not in sk.slice["declared"]
    assert f"@code {DOTTED}" in sk.text


def test_control_the_colon_form_is_still_refused(tmp_path):
    assert not names_code(build_index(_pkg(tmp_path)), COLON)
