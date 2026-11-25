"""The builtin ``open()`` could not be named as a client call.

A step at ``f = open(filename, 'wb', buffering=0)`` whose variable is tagged
``@external builtins.open ...`` got "abstraction mismatch: ... never calls builtins.open": the facts read the
call as ``open``, never ``builtins.open``; ``io.open`` failed the same way, and a bare ``@external open`` is refused
by TAG-EXTERNAL-NAME (not dotted) without saying what to write instead. Now a call of a builtin is named
``builtins.<name>``, ``io.open`` is an alias of ``builtins.open``, a write through the file object ``open()``
returned (``f.write``) counts for ``@external builtins.open``, and the lint names ``builtins.open``.

The package is written here and never imported: confirm.py reads it with ast. TLC runs for real.
"""

import re

import pytest

from deixon_engine.compose.check import check_module_spec
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.lints.tla import lint_variable_kinds
from deixon_engine.tla.cfg import TlcConfig
from deixon_engine.tla.text import read_module

CORE = '''"""File-transport shapes: a queue kept as files. Never imported or run."""

import io
import os
import shutil


class Chan:
    def __init__(self, d):
        self.d = d

    def put(self, name, data):
        f = open(os.path.join(self.d, name), 'wb', buffering=0)
        f.write(data)
        f.close()

    def put_io(self, name, data):
        g = io.open(os.path.join(self.d, name), 'wb')
        g.write(data)
        g.close()

    def get(self, name):
        shutil.move(name, name + '.p')

    def peek(self, name):
        fh = open(name, 'rb')
        return fh.read()
'''

CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT Unfinished\n"


def scheduled(name, variables, init, actions, order, pcs, types_of):
    """A spec whose one behaviour runs ``order`` (thread names), each thread's actions in turn (as in
    tests/test_confirm_0e07.py)."""
    decl = "".join(f"    \\* {tag}\n    {v},\n" for v, tag in variables)
    names = [v for v, _ in variables] + ["sched", "pc"]
    acts, nxt = [], []
    for act, at, frm, body in actions:
        acts.append(f"""\\* @at fsapp/core.py: {at}
{act}(t) == sched /= <<>> /\\ Head(sched) = t /\\ pc[t] = "{frm}" /\\ sched' = Tail(sched) {body}
""")
        nxt.append(f"(\\E t \\in Threads : {act}(t))")
    pc_init = "(" + " @@ ".join(f'"{t}" :> "{p}"' for t, p in pcs.items()) + ")"
    labels = sorted({frm for _, _, frm, _ in actions} | {x for *_, body in actions for x in re.findall(r'"(\w+)"', body)})
    types = [f"{v} \\in {types_of[v]}" for v, _ in variables]
    return f"""---- MODULE {name} ----
EXTENDS Naturals, Sequences, TLC, FiniteSets

VARIABLES
{decl}    \\* @ghost
    sched,
    pc

Threads == {{{", ".join(f'"{t}"' for t in pcs)}}}

vars == <<{", ".join(names)}>>

Init == /\\ sched = <<{", ".join(f'"{t}"' for t in order)}>>
        /\\ pc = {pc_init}
{"".join(f"        /{chr(92)} {i}{chr(10)}" for i in init)}
{"".join(acts)}
Next == {" \\/ ".join(nxt)}

Spec == Init /\\ [][Next]_vars

TypeOK == /\\ Len(sched) <= {len(order)} /\\ \\A i \\in 1..Len(sched) : sched[i] \\in Threads
          /\\ pc \\in [Threads -> {{{", ".join(f'"{x}"' for x in labels)}}}]
{"".join(f"          /{chr(92)} {x}{chr(10)}" for x in types)}
Unfinished == sched /= <<>>
====
"""


@pytest.fixture
def app(tmp_path):
    root = tmp_path / "fsapp"
    (root / "fsapp" / ".deixon").mkdir(parents=True)
    (root / "fsapp" / "__init__.py").write_text("")
    (root / "fsapp" / "core.py").write_text(CORE)
    return root


def _confirm(app, name, open_tag, data_tag, func="put", var="f", opener="open"):
    index = build_index(app)
    facts = concurrency_facts(index)
    path = "os.path.join(self.d, name)"
    mode = "'wb', buffering=0" if opener == "open" else "'wb'"
    text = scheduled(
        name, [("loc", f"@external {open_tag} shutil.move"), ("data", f"@external {data_tag}")],
        ['loc = "none"', 'data = "empty"'],
        [("Open", f"{var} = {opener}({path}, {mode}) within Chan.{func}", "open",
          "/\\ loc' = \"in\" /\\ pc' = [pc EXCEPT ![t] = \"write\"] /\\ UNCHANGED data"),
         ("Write", f"{var}.write(data) within Chan.{func}", "write",
          "/\\ data' = \"full\" /\\ pc' = [pc EXCEPT ![t] = \"done\"] /\\ UNCHANGED loc"),
         ("Move", "shutil.move(name, name + '.p') within Chan.get", "move",
          "/\\ loc' = \"proc\" /\\ pc' = [pc EXCEPT ![t] = \"done\"] /\\ UNCHANGED data")],
        ["a", "b", "a"], {"a": "open", "b": "move"},
        {"loc": '{"none", "in", "proc"}', "data": '{"empty", "full"}'})
    d = app / "fsapp" / ".deixon"
    (d / f"{name}.tla").write_text(text)
    (d / f"{name}.cfg").write_text(CFG)
    _, run, _ = check_module_spec(index, ("fsapp",), d / f"{name}.tla", d / f"{name}.cfg", None, falsify=False)
    return confirm_counterexample(index, run, d / f"{name}.tla", d / f"{name}.cfg", runtime="cpython-gil",
                                  facts=facts)


def _effects(c):
    return {(ch.detail or {}).get("step"): ch for ch in c.effects}


def test_builtins_open_names_the_builtin_open_call(app):
    c = _confirm(app, "FsPut", "builtins.open", "builtins.open")
    eff = _effects(c)
    assert not [ch for ch in c.effects if ch.status == "mismatch"], [ch.reason for ch in c.effects]
    assert eff[0].status == "pass" and "calls builtins.open (open() at fsapp/core.py:13)" in eff[0].reason, \
        eff[0].reason
    # the write through the file object open() returned is a change to the file it opened
    assert eff[2].status == "pass" and "writes through the file object open() returned" in eff[2].reason \
        and "f.write() at fsapp/core.py:14" in eff[2].reason, eff[2].reason


def test_io_open_is_an_alias_of_builtins_open(app):
    # the tag spells it io.open and the code calls open(); and the tag says builtins.open and the code io.open()
    c = _confirm(app, "FsPutIo", "io.open", "io.FileIO.write")
    eff = _effects(c)
    assert eff[0].status == "pass" and "calls io.open (open() at fsapp/core.py:13)" in eff[0].reason, eff[0].reason
    # f.write on the object open() returned is io.FileIO.write's call, not a guess by method name
    assert eff[2].status == "pass" and "calls io.FileIO.write (f.write() at fsapp/core.py:14)" in eff[2].reason, \
        eff[2].reason
    assert not any("matched by method name" in a for a in c.assumptions), c.assumptions
    c = _confirm(app, "FsPutIo2", "builtins.open", "builtins.open", func="put_io", var="g", opener="io.open")
    eff = _effects(c)
    assert eff[0].status == "pass" and "calls builtins.open (io.open() at fsapp/core.py:18)" in eff[0].reason, \
        eff[0].reason
    assert eff[2].status == "pass" and "g.write() at fsapp/core.py:19" in eff[2].reason, eff[2].reason


def test_a_write_through_another_object_is_not_a_write_through_open(app):
    # control: shutil.move is not a file object's write; a step at shutil.move tagged only builtins.open mismatches
    index = build_index(app)
    facts = concurrency_facts(index)
    text = scheduled("FsCtl", [("loc", "@external builtins.open")], ['loc = "none"'],
                     [("Move", "shutil.move(name, name + '.p') within Chan.get", "move",
                       "/\\ loc' = \"proc\" /\\ pc' = [pc EXCEPT ![t] = \"done\"]")],
                     ["b"], {"b": "move"}, {"loc": '{"none", "proc"}'})
    d = app / "fsapp" / ".deixon"
    (d / "FsCtl.tla").write_text(text)
    (d / "FsCtl.cfg").write_text(CFG)
    _, run, _ = check_module_spec(index, ("fsapp",), d / "FsCtl.tla", d / "FsCtl.cfg", None, falsify=False)
    c = confirm_counterexample(index, run, d / "FsCtl.tla", d / "FsCtl.cfg", runtime="cpython-gil", facts=facts)
    eff = _effects(c)
    assert eff[0].status == "mismatch" and "never calls builtins.open" in eff[0].reason, eff[0].reason


def test_bare_builtin_external_name_is_told_to_use_builtins(app):
    text = scheduled("FsLint", [("loc", "@external open")], ['loc = "none"'],
                     [("Open", "f = open(os.path.join(self.d, name), 'wb', buffering=0) within Chan.put", "open",
                       "/\\ loc' = \"in\" /\\ pc' = [pc EXCEPT ![t] = \"done\"]")],
                     ["a"], {"a": "open"}, {"loc": '{"none", "in"}'})
    found = [f for f in lint_variable_kinds(read_module(text), TlcConfig(), code_index=build_index(app))
             if f.code == "TAG-EXTERNAL-NAME"]
    assert found and "'@external builtins.open'" in found[0].message, [f.message for f in found]


def test_an_open_that_only_reads_is_not_a_write(app):
    # a read-mode open() once made a write step pass (a write step matched open(p, 'rb')).
    # A step that writes external state at an open(p, 'rb') tagged builtins.open mismatches: opening to read
    # changes no file
    index = build_index(app)
    facts = concurrency_facts(index)
    text = scheduled("FsPeek", [("loc", "@external builtins.open")], ['loc = "none"'],
                     [("Peek", "fh = open(name, 'rb') within Chan.peek", "peek",
                       "/\\ loc' = \"proc\" /\\ pc' = [pc EXCEPT ![t] = \"done\"]")],
                     ["b"], {"b": "peek"}, {"loc": '{"none", "proc"}'})
    d = app / "fsapp" / ".deixon"
    (d / "FsPeek.tla").write_text(text)
    (d / "FsPeek.cfg").write_text(CFG)
    _, run, _ = check_module_spec(index, ("fsapp",), d / "FsPeek.tla", d / "FsPeek.cfg", None, falsify=False)
    c = confirm_counterexample(index, run, d / "FsPeek.tla", d / "FsPeek.cfg", runtime="cpython-gil", facts=facts)
    eff = _effects(c)
    assert eff[0].status == "mismatch" and "never calls builtins.open" in eff[0].reason, eff[0].reason
