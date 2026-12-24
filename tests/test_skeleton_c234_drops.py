"""No skeleton generation path drops something silently (wave 3, item 9: C2, C3, C4).

C3: a status field whose variable name another item already held was skipped with no note (``if not any(x
== v ...)``), dodging ``_require_unique``: two classes' ``FxBox.state`` became one variable, and the second
class's transitions wrote the first's. The name is now qualified by more of the field's dotted path, with a
note, and one still taken with no path left is declared twice, so ``_require_unique`` refuses.

C4: a concurrency-facts failure was swallowed (``except Exception: facts = None``) in the skeleton generator
and in the generate_skeleton tool; the slice skeleton then scoped its state by the ast rule and said so only as
``state_from: "ast"``. The cause (``Type: message``) now reads in the header and in the result.

Constructed fixtures (``fx*`` packages, our own names). Every probe takes the modules under test, so the
MUTATIONS rows below replay each fix's removal over the same fixtures and must see the probe fail.
"""

from __future__ import annotations

import importlib
import importlib.util
import itertools
import sys
from pathlib import Path

import pytest

from deixon_engine.index.python import build_index


def _write(root: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return root


def _mods():
    from deixon_engine.mcp import server
    from deixon_engine.skeleton import extract, tla
    return {"deixon_engine.skeleton.tla": tla, "deixon_engine.mcp.server": server,
            "deixon_engine.skeleton.extract": extract}


# -- C4: facts failures keep their cause ---------------------------------------------------------------------

FXCOUNTER = '''class FxCounter:
    def __init__(self):
        self.fx_count = 0

    def fx_bump(self):
        self.fx_count += 1

    def fx_reset(self):
        self.fx_count = 0
'''
FX_FUNCS = ["fxc.counter.FxCounter.fx_bump", "fxc.counter.FxCounter.fx_reset"]


def _fxc(tmp: Path) -> Path:
    from deixon_engine.refine.begin import note_stateless
    root = _write(tmp / "fxc", {"fxc/__init__.py": "", "fxc/counter.py": FXCOUNTER})
    note_stateless(str(root), "skeleton tests run outside a run")
    return root


def _boom(monkeypatch, calls: list | None = None):
    """Facts that fail; ``calls`` counts the builds (a failed build is not retried, so the tool's own cause
    is the one reported)."""
    from deixon_engine.index import concurrency

    def fx_facts_fail(index):
        if calls is not None:
            calls.append(1)
        raise RuntimeError("fx facts exploded\nsecond line")
    monkeypatch.setattr(concurrency, "concurrency_facts", fx_facts_fail)


def _probe_generator_names_facts_failure(mods, tmp, monkeypatch):
    tla = mods["deixon_engine.skeleton.tla"]
    root = _fxc(tmp)
    with monkeypatch.context() as m:
        _boom(m)
        sk = tla.generate(build_index(root), ("fxc",), functions=FX_FUNCS, module="FxC")
    assert sk.slice["source"] == "ast"
    assert sk.slice.get("facts_error") == "RuntimeError: fx facts exploded\nsecond line"
    assert ("\\* concurrency facts failed (RuntimeError: fx facts exploded second line): the slice's state is "
            "scoped by the ast rule instead (state_from ast)") in sk.text


def test_a_facts_failure_in_the_generator_is_named(tmp_path, monkeypatch):
    _probe_generator_names_facts_failure(_mods(), tmp_path, monkeypatch)


def test_no_facts_note_when_the_facts_build(tmp_path):
    from deixon_engine.skeleton.tla import generate
    sk = generate(build_index(_fxc(tmp_path)), ("fxc",), functions=FX_FUNCS, module="FxC")
    assert sk.slice["source"] == "facts"
    assert "facts_error" not in sk.slice
    assert "concurrency facts failed" not in sk.text


def _tool(server, name):
    return server.build_server(prerequisite_problems=[])._tool_manager._tools[name].fn


def _probe_tool_names_facts_failure(mods, tmp, monkeypatch):
    server = mods["deixon_engine.mcp.server"]
    root = _fxc(tmp)
    with monkeypatch.context() as m:
        m.setenv("DEIXON_NATIVE_PYTHON", "1")        # the direct pipeline: the tool builds the facts itself
        calls: list = []
        _boom(m, calls)
        out = _tool(server, "generate_skeleton")(root=str(root), bundle="fxc", functions=FX_FUNCS, module="FxC")
    assert len(calls) == 1, f"the facts were built {len(calls)} times: the tool's failure was not handed on"
    assert out.get("state_from") == "ast", out
    assert out.get("facts_error") == "RuntimeError: fx facts exploded\nsecond line", out
    assert "\\* concurrency facts failed (RuntimeError: fx facts exploded second line)" in out["text"]


def test_a_facts_failure_in_the_tool_is_named(tmp_path, monkeypatch, admitting_pool):
    _probe_tool_names_facts_failure(_mods(), tmp_path, monkeypatch)


def test_the_tool_carries_no_facts_error_when_the_facts_build(tmp_path, monkeypatch, admitting_pool):
    from deixon_engine.mcp import server
    monkeypatch.setenv("DEIXON_NATIVE_PYTHON", "1")
    out = _tool(server, "generate_skeleton")(root=str(_fxc(tmp_path)), bundle="fxc", functions=FX_FUNCS,
                                             module="FxC")
    assert out.get("state_from") == "facts", out
    assert "facts_error" not in out
    assert "concurrency facts failed" not in out["text"]


# -- C3: a status field's variable is unique or refused, never skipped ---------------------------------------

FXBOX = '''class FxBox:
    def __init__(self):
        self.state = "idle"

    def fx_open(self):
        if self.state == "idle":
            self.state = "open"

    def fx_close(self):
        self.state = "idle"
'''
FXA_FUNCS = [f"fxa.{m}.FxBox.{f}" for m in ("one", "two") for f in ("fx_open", "fx_close")]
FXA_STATE = ["fxa.one.FxBox.state", "fxa.two.FxBox.state"]


def _variables(text: str) -> list[str]:
    block = text[text.index("VARIABLES"):text.index("vars ==")]
    return [ln.strip().rstrip(",") for ln in block.splitlines()[1:] if ln.strip() and not ln.strip().startswith("\\*")]


def _probe_colliding_status_fields_are_namespaced(mods, tmp, monkeypatch):
    tla = mods["deixon_engine.skeleton.tla"]
    root = _write(tmp / "fxa", {"fxa/__init__.py": "", "fxa/one.py": FXBOX, "fxa/two.py": FXBOX})
    sk = tla.generate(build_index(root), ("fxa",), functions=FXA_FUNCS, module="FxA", state=FXA_STATE)
    assert {"FxBox_state", "two_FxBox_state"} <= set(_variables(sk.text)), _variables(sk.text)
    assert "\\* status field; named two_FxBox_state, as FxBox_state is declared for another item" in sk.text
    # each class's guarded transition writes its own variable
    assert "FxOpenOpenOp(e) == /\\ two_FxBox_state[e] = \"idle\"" in sk.text
    assert "FxOpenOpen(e) == /\\ FxBox_state[e] = \"idle\"" in sk.text


def test_colliding_status_fields_are_namespaced_with_a_note(tmp_path, monkeypatch):
    _probe_colliding_status_fields_are_namespaced(_mods(), tmp_path, monkeypatch)


def test_a_lone_status_field_keeps_its_short_name(tmp_path):
    from deixon_engine.skeleton.tla import generate
    root = _write(tmp_path / "fxa", {"fxa/__init__.py": "", "fxa/one.py": FXBOX})
    sk = generate(build_index(root), ("fxa",), functions=["fxa.one.FxBox.fx_open", "fxa.one.FxBox.fx_close"],
                  module="FxA", state=["fxa.one.FxBox.state"])
    assert "FxBox_state" in _variables(sk.text)
    assert "named " not in sk.text and "declared for another item" not in sk.text


# a class ``fxbox`` in module ``fxm`` whose status field ``fxm.fxbox.state`` would take ``fxbox_state`` and then
# ``fxm_fxbox_state``: both are SQL columns (tables fxbox and fxm_fxbox) declared first, and no path is left
FXM = '''class fxbox:
    def __init__(self, db):
        self.db = db
        self.state = "idle"

    def fx_open(self):
        if self.state == "idle":
            self.state = "open"
        self.db.execute("UPDATE fxbox SET state = 'open'")

    def fx_close(self):
        self.state = "idle"
        self.db.execute("UPDATE fxm_fxbox SET state = 'idle'")
'''


def _probe_an_unqualifiable_status_field_is_refused(mods, tmp, monkeypatch):
    from deixon_engine.errors import Refusal
    tla = mods["deixon_engine.skeleton.tla"]
    root = _write(tmp / "fxm", {"fxm.py": FXM})
    with pytest.raises(Refusal, match="would declare fxm_fxbox_state more than once"):
        tla.generate(build_index(root), ("fxm",), functions=["fxm.fxbox.fx_open", "fxm.fxbox.fx_close"],
                     module="FxM", state=["fxm.fxbox.state"])


def test_an_unqualifiable_status_field_is_refused(tmp_path, monkeypatch):
    _probe_an_unqualifiable_status_field_is_refused(_mods(), tmp_path, monkeypatch)


#: each row removes one fix (an exact, once-occurring anchor); its probe passes on the shipped module and fails
#: with AssertionError on the patched copy
MUTATIONS = {
    "c3-taken-name-skipped": {
        "module": "deixon_engine.skeleton.tla",
        "patches": [
            ("        while v in taken and k < len(parts):\n", "        while False:\n"),
            ("        variables.append((v, var_note(note, f)))\n",
             "        if v not in taken:\n            variables.append((v, var_note(note, f)))\n"),
        ],
        "test": "test_colliding_status_fields_are_namespaced_with_a_note",
        "probe": _probe_colliding_status_fields_are_namespaced,
    },
    "c3-exhausted-name-skipped": {
        "module": "deixon_engine.skeleton.tla",
        "patches": [("        variables.append((v, var_note(note, f)))\n",
                     "        if v not in taken:\n            variables.append((v, var_note(note, f)))\n")],
        "test": "test_an_unqualifiable_status_field_is_refused",
        "probe": _probe_an_unqualifiable_status_field_is_refused,
    },
    "c4-generator-swallows-cause": {
        "module": "deixon_engine.skeleton.tla",
        "patches": [('                facts, facts_error = None, f"{type(exc).__name__}: {exc}"\n',
                     "                facts = None\n")],
        "test": "test_a_facts_failure_in_the_generator_is_named",
        "probe": _probe_generator_names_facts_failure,
    },
    "c4-tool-swallows-cause": {
        "module": "deixon_engine.mcp.server",
        "patches": [('                        facts, facts_error = None, f"{type(exc).__name__}: {exc}"',
                     "                        facts = None")],
        "test": "test_a_facts_failure_in_the_tool_is_named",
        "probe": _probe_tool_names_facts_failure,
    },
}

_SERIAL = itertools.count()


def _mutant_module(qualname: str, patches: list[tuple[str, str]], workspace: Path):
    """``qualname``'s module with textual patches (each anchor occurring once), loaded under a unique
    in-package name."""
    source = Path(importlib.import_module(qualname).__file__).read_text(encoding="utf-8")
    for needle, replacement in patches:
        assert source.count(needle) == 1, f"the row patches {qualname} {source.count(needle)} times, not once"
        source = source.replace(needle, replacement, 1)
    package, _, leaf = qualname.rpartition(".")
    unique = f"{package}._mutant_{leaf}_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(unique, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[unique] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(unique, None)
        raise
    finally:
        path.unlink(missing_ok=True)
    return module


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_every_mutation_row_bites(name, tmp_path, monkeypatch, admitting_pool):
    """The probe passes on the shipped modules and fails (an AssertionError, or pytest.raises seeing no
    refusal) with the row's module patched."""
    row = MUTATIONS[name]
    assert row["test"] in globals(), f"{name} names no test in this file: {row['test']}"
    row["probe"](_mods(), tmp_path / "healthy", monkeypatch)
    mutant = _mutant_module(row["module"], row["patches"], tmp_path)
    try:
        with pytest.raises((AssertionError, pytest.fail.Exception)):
            row["probe"]({**_mods(), row["module"]: mutant}, tmp_path / "mutant", monkeypatch)
    finally:
        sys.modules.pop(mutant.__name__, None)
