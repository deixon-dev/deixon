"""No skeleton generation path drops something silently (wave 3, item 9: C2, C3, C4).

C2: an extracted Alloy op left out a ``pass``, a ``return`` (and its value) and a print/logging call with no
word (three ``continue`` branches in ``extract_method``), and the TLA+ generator dropped a guarded transition
(the one action body it writes in full) whose function or field it could not tie to a declared status field.
Each is now named, with its line or function and the reason, in the skeleton header (Alloy ``-- omitted:``,
TLA+ ``guarded transition not generated:``) and in the slice info (``dropped_transitions``).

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
    from deixon_engine.skeleton import alloy, extract, tla
    return {"deixon_engine.skeleton.tla": tla, "deixon_engine.mcp.server": server,
            "deixon_engine.skeleton.extract": extract, "deixon_engine.skeleton.alloy": alloy}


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


# -- C2: what an extraction or a guarded transition leaves out is named --------------------------------------

def _method(src: str):
    import ast
    import textwrap
    return ast.parse(textwrap.dedent(src)).body[0]


FXF = {"fx_items": "set Elem", "fx_n": "Int"}


def _probe_extract_names_each_dropped_statement(mods, tmp, monkeypatch):
    extract = mods["deixon_engine.skeleton.extract"]
    fn = _method('''\
        def fx_add(self, x):
            LOGGER.debug("fx %s", x)
            self.fx_items.append(x)
            pass
            print(x)
            return self.fx_n
        ''')
    e = extract.extract_method(fn, FXF)
    assert e is not None and e.lines == ["s2.fx_items = s.fx_items + x"]
    assert e.dropped == [
        "line 2: LOGGER.debug(...) call not modelled (touches no modelled state)",
        "line 4: pass, no effect to model",
        "line 5: print(...) call not modelled (touches no modelled state)",
        "line 6: return self.fx_n not modelled (an op models the state transition only)",
    ], e.dropped


def test_an_extracted_op_names_each_statement_it_leaves_out(tmp_path, monkeypatch):
    _probe_extract_names_each_dropped_statement(_mods(), tmp_path, monkeypatch)


def test_an_op_that_leaves_nothing_out_names_nothing():
    from deixon_engine.skeleton.extract import extract_method
    e = extract_method(_method("def fx_add(self, x):\n    self.fx_items.append(x)\n"), FXF)
    assert e is not None and e.dropped == []


FXBAG = '''import logging


class FxBag:
    def __init__(self):
        self.fx_items = set()
        self.fx_n = 0

    def fx_put(self, x):
        logging.info("fx put")
        self.fx_items.add(x)
        return x

    def fx_bump(self):
        self.fx_n += 1
'''


def _probe_alloy_header_names_dropped_statements(mods, tmp, monkeypatch):
    alloy = mods["deixon_engine.skeleton.alloy"]
    root = _write(tmp / "fxb", {"fxb/__init__.py": "", "fxb/bag.py": FXBAG})
    sk = alloy.generate(build_index(str(root)), "fxb.bag.FxBag", pattern="consistency-coherence")
    assert "-- omitted: fx_put: line 10: logging.info(...) call not modelled (touches no modelled state)" in sk.text
    assert "-- omitted: fx_put: line 12: return x not modelled (an op models the state transition only)" in sk.text
    assert not any(n.startswith("fx_bump:") for n in sk.skipped), sk.skipped


def test_the_alloy_header_names_what_an_op_leaves_out(tmp_path, monkeypatch):
    _probe_alloy_header_names_dropped_statements(_mods(), tmp_path, monkeypatch)


FXGATE = '''class FxGate:
    def __init__(self):
        self.mode = "a"
        self.state = "idle"

    def fx_flip(self):
        if self.mode == "a":
            self.mode = "b"

    def fx_poke(self, other):
        if other.state == "idle":
            other.state = "busy"

    def fx_run(self):
        if self.state == "idle":
            self.state = "busy"


def fx_outer():
    def fx_inner(obj):
        if obj.state == "idle":
            obj.state = "done"
    return fx_inner
'''
FXG_FUNCS = ["fxg.gate.FxGate.fx_flip", "fxg.gate.FxGate.fx_poke", "fxg.gate.FxGate.fx_run"]
NOT_GEN = "\\* guarded transition not generated: "


def _fxg(tmp: Path) -> Path:
    return _write(tmp / "fxg", {"fxg/__init__.py": "", "fxg/gate.py": FXGATE})


def _probe_slice_names_dropped_transitions(mods, tmp, monkeypatch):
    tla = mods["deixon_engine.skeleton.tla"]
    sk = tla.generate(build_index(_fxg(tmp)), ("fxg",), functions=FXG_FUNCS, module="FxG")
    flip = ("fxg.gate.FxGate.fx_flip (mode: a -> b): the code index records no status write of 'b' to .mode in it")
    poke = ("fxg.gate.FxGate.fx_poke (fxg.gate.?.state: idle -> busy): fxg.gate.?.state is not declared in this "
            "skeleton")
    assert sk.slice.get("dropped_transitions") == [flip, poke], sk.slice.get("dropped_transitions")
    assert NOT_GEN + flip in sk.text and NOT_GEN + poke in sk.text
    # the transition it can write is written, and not named as dropped
    assert "FxRunBusy(e) == /\\ FxGate_state[e] = \"idle\"" in sk.text
    assert "fx_run (" not in sk.text


def test_a_slice_names_the_guarded_transitions_it_cannot_write(tmp_path, monkeypatch):
    _probe_slice_names_dropped_transitions(_mods(), tmp_path, monkeypatch)


def _probe_nested_transition_is_its_functions_alone(mods, tmp, monkeypatch):
    tla = mods["deixon_engine.skeleton.tla"]
    sk = tla.generate(build_index(_fxg(tmp)), ("fxg",))
    assert "FxInnerDone(e) ==" in sk.text
    # the nested function's transition is not also its enclosing function's (which has no status write of its own)
    assert [ln for ln in sk.text.splitlines() if ln.startswith(NOT_GEN)] == [
        NOT_GEN + "fxg.gate.FxGate.fx_flip (mode: a -> b): the code index records no status write of 'b' to .mode "
                  "in it"]


def test_a_bundle_skeleton_names_its_dropped_transitions_once(tmp_path, monkeypatch):
    _probe_nested_transition_is_its_functions_alone(_mods(), tmp_path, monkeypatch)


def test_no_transition_note_when_every_guarded_transition_is_written(tmp_path):
    from deixon_engine.skeleton.tla import generate
    sk = generate(build_index(_fxg(tmp_path)), ("fxg",), functions=["fxg.gate.FxGate.fx_run"], module="FxG")
    assert "FxRunBusy(e) ==" in sk.text
    assert "guarded transition not generated" not in sk.text
    assert "dropped_transitions" not in sk.slice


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
    "c2-extract-return-unnamed": {
        "module": "deixon_engine.skeleton.extract",
        "patches": [('            dropped.append(f"line {s.lineno}: {what} not modelled (an op models the state '
                     'transition only)")\n', "            pass\n")],
        "test": "test_an_extracted_op_names_each_statement_it_leaves_out",
        "probe": _probe_extract_names_each_dropped_statement,
    },
    "c2-extract-pass-unnamed": {
        "module": "deixon_engine.skeleton.extract",
        "patches": [('            dropped.append(f"line {s.lineno}: pass, no effect to model")\n', "            pass\n")],
        "test": "test_an_extracted_op_names_each_statement_it_leaves_out",
        "probe": _probe_extract_names_each_dropped_statement,
    },
    "c2-extract-log-unnamed": {
        "module": "deixon_engine.skeleton.extract",
        "patches": [('            dropped.append(f"line {s.lineno}: {_src(s.value.func)}(...) call not modelled '
                     '(touches no modelled "\n                           f"state)")\n', "            pass\n")],
        "test": "test_an_extracted_op_names_each_statement_it_leaves_out",
        "probe": _probe_extract_names_each_dropped_statement,
    },
    "c2-alloy-header-silent": {
        "module": "deixon_engine.skeleton.alloy",
        "patches": [("            notes += [f\"{m}: {d}\" for d in ex.dropped]", "            pass")],
        "test": "test_the_alloy_header_names_what_an_op_leaves_out",
        "probe": _probe_alloy_header_names_dropped_statements,
    },
    "c2-guarded-no-status-write-silent": {
        "module": "deixon_engine.skeleton.tla",
        "patches": [("        if key is None:\n            dropped_transitions.append(",
                     "        if key is None:\n            continue\n            dropped_transitions.append(")],
        "test": "test_a_slice_names_the_guarded_transitions_it_cannot_write",
        "probe": _probe_slice_names_dropped_transitions,
    },
    "c2-guarded-undeclared-silent": {
        "module": "deixon_engine.skeleton.tla",
        "patches": [("transition cites it\n            dropped_transitions.append(",
                     "transition cites it\n            continue\n            dropped_transitions.append(")],
        "test": "test_a_slice_names_the_guarded_transitions_it_cannot_write",
        "probe": _probe_slice_names_dropped_transitions,
    },
    "c2-nested-transition-twice": {
        "module": "deixon_engine.skeleton.tla",
        "patches": [("            for node in _own_nodes(fn):", "            for node in ast.walk(fn):")],
        "test": "test_a_bundle_skeleton_names_its_dropped_transitions_once",
        "probe": _probe_nested_transition_is_its_functions_alone,
    },
    "c3-transition-writes-another-variable": {
        "module": "deixon_engine.skeleton.tla",
        "patches": [("        var = status_var[key]\n", "        var = ident(\".\".join(key.split(\".\")[-2:]))\n")],
        "test": "test_colliding_status_fields_are_namespaced_with_a_note",
        "probe": _probe_colliding_status_fields_are_namespaced,
    },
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
