"""No skeleton generation path drops something silently (wave 3, item 9: C2, C3, C4).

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


#: each row removes one fix (an exact, once-occurring anchor); its probe passes on the shipped module and fails
#: with AssertionError on the patched copy
MUTATIONS = {
    "c4-generator-swallows-cause": {
        "module": "deixon_engine.skeleton.tla",
        "old": '                facts, facts_error = None, f"{type(exc).__name__}: {exc}"\n',
        "new": "                facts = None\n",
        "test": "test_a_facts_failure_in_the_generator_is_named",
        "probe": _probe_generator_names_facts_failure,
    },
    "c4-tool-swallows-cause": {
        "module": "deixon_engine.mcp.server",
        "old": '                        facts, facts_error = None, f"{type(exc).__name__}: {exc}"',
        "new": "                        facts = None",
        "test": "test_a_facts_failure_in_the_tool_is_named",
        "probe": _probe_tool_names_facts_failure,
    },
}

_SERIAL = itertools.count()


def _mutant_module(qualname: str, needle: str, replacement: str, workspace: Path):
    """``qualname``'s module with one textual patch, loaded under a unique in-package name."""
    source = Path(importlib.import_module(qualname).__file__).read_text(encoding="utf-8")
    assert source.count(needle) == 1, f"the row patches {qualname} {source.count(needle)} times, not once"
    package, _, leaf = qualname.rpartition(".")
    unique = f"{package}._mutant_{leaf}_{next(_SERIAL)}"
    folder = workspace / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source.replace(needle, replacement, 1), encoding="utf-8")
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
    """The probe passes on the shipped modules and fails with AssertionError with the row's module patched."""
    row = MUTATIONS[name]
    assert row["test"] in globals(), f"{name} names no test in this file: {row['test']}"
    row["probe"](_mods(), tmp_path / "healthy", monkeypatch)
    mutant = _mutant_module(row["module"], row["old"], row["new"], tmp_path)
    try:
        with pytest.raises(AssertionError):
            row["probe"]({**_mods(), row["module"]: mutant}, tmp_path / "mutant", monkeypatch)
    finally:
        sys.modules.pop(mutant.__name__, None)
