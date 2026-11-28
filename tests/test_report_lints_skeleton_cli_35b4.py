"""Engine defects users hit: the first-look
report (deadlock explanations, the profile argument, control specs, owed slices beyond the budget), an
``@external`` naming a ctypes foreign function, ``CHECK_DEADLOCK FALSE`` in a control cfg, tags inside
explanatory comment lines, per-slice skeleton variables and tag lines, and CLI help.

Every fixture is synthetic: the shop fixture and small packages written into ``tmp_path``.
"""

from __future__ import annotations

import ast
import json
import shutil
from pathlib import Path

import pytest

from deixon_engine.index.python import build_index
from deixon_engine.lints.tla import (_module_ctypes_globals, is_ctypes_target, lint_deadlock_check,
                                        lint_static, lint_variable_kinds, run_warnings)
from deixon_engine.mcp import cli
from deixon_engine.mcp.server import build_server
from deixon_engine.repro import FindingLog
from deixon_engine.skeleton.tla import generate
from deixon_engine.survey.policy import Policy
from deixon_engine.survey.report import _named_profile, first_look, is_control_spec, obligation
from deixon_engine.tla.cfg import read_cfg
from deixon_engine.tla.text import read_module, tag_lines, tla_tags

FIX = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def shop(tmp_path) -> Path:
    from deixon_engine.refine.begin import note_stateless
    dest = tmp_path / "shop"
    shutil.copytree(FIX / "shop", dest)
    note_stateless(str(dest), "report tests run outside a run")
    return dest


# ================================================================ tags only where a line starts with one

def test_a_tag_inside_an_explanatory_line_is_prose():
    assert tla_tags("\\* kq is not @external here: os.read blocks, so it is Python state").external == []
    assert tla_tags("\\* @external os.read os.close").external == [["os.read", "os.close"]]
    assert tla_tags("(* @code pkg.m.f *)").code == ["pkg.m.f"]
    # every tag on a line that starts with one counts; none on a line that starts with prose
    t = tla_tags("\\* @origin agent  @code pkg.m.f\n\\* see the @code tag above and @req R9")
    assert t.origin == "agent" and t.code == ["pkg.m.f"] and t.req == []
    assert tag_lines("\\* prose @ghost\n\\* @ghost g").split("\n") == ["", "\\* @ghost g"]
    mod = read_module("""---- MODULE M ----
VARIABLES
    \\* Classifying: kq is @external because the kernel holds it; read and close change it
    \\* @external os.read os.close
    kq
Init == kq = 0
Next == kq' = kq
====
""")
    assert mod.variable_kinds() == {"kq": ["external"]}
    assert not [f for f in lint_variable_kinds(mod, read_cfg("INIT Init\nNEXT Next\n")) if f.code.startswith("TAG-")]


# ================================================================ CHECK_DEADLOCK FALSE in a control cfg

def test_deadlock_off_is_refused_unless_the_cfg_is_a_control_with_a_reason():
    mod = read_module("---- MODULE M ----\nVARIABLES x\nInit == x = 0\nNext == x' = x\n====\n")
    plain = read_cfg("INIT Init\nNEXT Next\nCHECK_DEADLOCK FALSE\n")
    bare = read_cfg("\\* @control\nINIT Init\nNEXT Next\nCHECK_DEADLOCK FALSE\n")
    ctl = read_cfg("\\* @control a blocking read with no completing step\nINIT Init\nNEXT Next\nCHECK_DEADLOCK FALSE\n")
    [f] = lint_deadlock_check(mod, plain)
    assert f.code == "TLA-DEADLOCK-OFF" and "@control <reason>" in f.message
    [f] = lint_deadlock_check(mod, bare)
    assert "gives no reason" in f.message
    assert lint_deadlock_check(mod, ctl) == []
    assert "TLA-DEADLOCK-OFF" not in {f.code for f in lint_static(mod, ctl)}

    class Run:                  # run_warnings reads only these
        complete, coverage = False, {}
    [w] = run_warnings(Run(), mod, ctl)
    assert w.code == "TLA-DEADLOCK-OFF" and w.message.startswith("warning (control cfg")
    assert run_warnings(Run(), mod, plain) == []


# ================================================================ @external names a ctypes foreign function

NATIVE = '''import ctypes
import platform
from ctypes import CFUNCTYPE, c_int

if platform.system() == "Linux":
    libc = ctypes.CDLL("libc.so.6", use_errno=True)
    rm_watch = ctypes.CFUNCTYPE(c_int, c_int, c_int, use_errno=True)(("inotify_rm_watch", libc))
    try:
        init1 = CFUNCTYPE(c_int, c_int)(("inotify_init1", libc))
    except AttributeError:
        init1 = None
    add_watch = libc.inotify_add_watch
    getpid = ctypes.CDLL(None).getpid

plain = len


class Watcher:
    def close(self, fd, wd):
        rm_watch(fd, wd)
'''


@pytest.fixture
def native(tmp_path) -> Path:
    root = tmp_path / "nat"
    (root / "npkg").mkdir(parents=True)
    (root / "npkg" / "__init__.py").write_text("")
    (root / "npkg" / "native.py").write_text(NATIVE)
    return root


def test_ctypes_globals_are_read_from_module_level_blocks():
    got = _module_ctypes_globals(ast.parse(NATIVE), "npkg.native")
    assert got == {"npkg.native.rm_watch", "npkg.native.init1", "npkg.native.add_watch", "npkg.native.getpid"}


def test_external_accepts_a_ctypes_global_and_still_refuses_a_plain_global(native):
    index = build_index(native)
    assert is_ctypes_target(index, "npkg.native.rm_watch") and not is_ctypes_target(index, "npkg.native.plain")
    mod = read_module("""---- MODULE W ----
VARIABLES
    \\* @external npkg.native.rm_watch npkg.native.add_watch npkg.native.init1
    kq,
    \\* @external npkg.native.plain
    other
Init == kq = 0 /\\ other = 0
Next == UNCHANGED <<kq, other>>
====
""")
    found = lint_variable_kinds(mod, read_cfg("INIT Init\nNEXT Next\n"), code_index=index)
    assert [f.code for f in found] == ["TAG-EXTERNAL-UNRESOLVED"] and "npkg.native.plain" in found[0].message


# ================================================================ the first-look report

STUCK = """---- MODULE {name} ----
EXTENDS Naturals
VARIABLES x
TypeOK == x \\in 0..1
Init == x = 0
Step == x < 1 /\\ x' = x + 1
Next == Step
Spec == Init /\\ [][Next]_x
====
"""


def _spec_dir(shop: Path) -> Path:
    return shop / "shop" / "inventory" / ".deixon"


def _stuck(shop: Path, name: str = "Stuck", cfg: str = "SPECIFICATION Spec\nINVARIANT TypeOK\n") -> None:
    (_spec_dir(shop) / f"{name}.tla").write_text(STUCK.format(name=name))
    (_spec_dir(shop) / f"{name}.cfg").write_text(cfg)


def _checked(r: dict) -> dict:
    return {c["cfg"].rsplit("/", 1)[-1]: c for c in r["depth"]["checked"]}


def test_deadlock_property_names_normalise():
    for p in ("deadlock", "deadlock freedom", "deadlock freedom (TLC deadlock check)", "no deadlock", "DeadlockFree"):
        assert obligation(p) == "deadlock"
    assert obligation(None, "deadlock") == "deadlock" and obligation("NoOversell") == "NoOversell"


def test_a_deadlock_is_explained_by_a_finding_naming_it_or_citing_its_record(shop):
    _stuck(shop)
    p = Policy(depth_slices=1, checker_seconds=600)
    # nothing records it: a model-level counterexample, never silently unexplained
    r = first_look(shop, "shop", policy=p)
    c = _checked(r)["Stuck.cfg"]
    assert c["outcome"] == "deadlock" and "explained_by" not in c
    assert any(m.get("cfg", "").endswith("Stuck.cfg") for m in r["sections"]["2_model_level_findings"])
    # a deterministic defect whose property says deadlock, through the confirmation it cites (subject differs)
    log = FindingLog(shop)
    log._append("confirmations.jsonl", {"id": "c-dl", "subject": "Stuck", "violated": None, "outcome": "deadlock",
                                         "verdict": "confirmed"})
    log._append("findings.jsonl", {"title": "self-deadlock", "status": "deterministic defect",
                                   "subject": "the stuck slice", "property": "deadlock freedom (TLC deadlock check)",
                                   "catalogue": "x", "reproduction": None, "confirmation": "c-dl", "profile": "none",
                                   "evidence": "statically confirmed"})
    r = first_look(shop, "shop", policy=p)
    assert "deterministic defect" in _checked(r)["Stuck.cfg"]["explained_by"]
    assert not any(m.get("cfg", "").endswith("Stuck.cfg") for m in r["sections"]["2_model_level_findings"])


def test_a_deadlock_bug_on_the_spec_subject_explains_it(shop):
    _stuck(shop)
    FindingLog(shop)._append("findings.jsonl", {"title": "hang", "status": "bug", "subject": "Stuck",
                                                "property": "no deadlock", "catalogue": "x", "reproduction": None,
                                                "profile": "none", "evidence": "reproduced on the code"})
    r = first_look(shop, "shop", policy=Policy(depth_slices=1, checker_seconds=600))
    assert _checked(r)["Stuck.cfg"]["explained_by"] == "a recorded bug (section 1)"


def test_control_specs_and_control_cfgs_are_listed_as_controls(shop):
    _stuck(shop)
    # <Spec>Control.tla beside <Spec>.tla, its deadlock checking off under a control marker: clean, with a warning
    _stuck(shop, "StuckControl", "\\* @control the defect removed: no completing step is modelled\n"
                                 "SPECIFICATION Spec\nINVARIANT TypeOK\nCHECK_DEADLOCK FALSE\n")
    # a deadlock under a control cfg is the control's expected one
    (_spec_dir(shop) / "Stuck_ctl.cfg").write_text("\\* @control expected to deadlock\nSPECIFICATION Spec\n"
                                                    "INVARIANT TypeOK\n")
    # a control spec's unmarked cfg is a control's check too (its deadlock is not an expected one)
    (_spec_dir(shop) / "StuckControl_b.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\n")
    r = first_look(shop, "shop", policy=Policy(depth_slices=1, checker_seconds=600))
    controls = {c["cfg"].rsplit("/", 1)[-1]: c for c in r["depth"]["controls"]}
    assert set(controls) == {"StuckControl.cfg", "Stuck_ctl.cfg", "StuckControl_b.cfg"}
    assert controls["StuckControl_b.cfg"]["outcome"] == "deadlock"
    assert controls["StuckControl_b.cfg"]["control_spec"] == "control spec of Stuck.tla"
    assert "explained_by" not in _checked(r)["StuckControl_b.cfg"]
    assert controls["StuckControl.cfg"]["outcome"] == "clean"
    assert controls["StuckControl.cfg"]["control_spec"] == "control spec of Stuck.tla"
    assert any("TLA-DEADLOCK-OFF" in w for w in _checked(r)["StuckControl.cfg"]["warnings"])
    assert "expected deadlock" in _checked(r)["Stuck_ctl.cfg"]["explained_by"]
    d = _spec_dir(shop)
    assert is_control_spec(d / "StuckControl.tla", [d / "StuckControl.cfg"]) is not None
    assert is_control_spec(d / "Stuck.tla", [d / "Stuck.cfg", d / "Stuck_ctl.cfg"]) is None
    assert is_control_spec(d / "Stuck.tla", [d / "Stuck_ctl.cfg"]) == "every cfg of this spec is a control cfg"


def test_the_profile_argument_binds_the_depth_checks(shop):
    r = first_look(shop, "shop", profile="library", policy=Policy(depth_slices=1, checker_seconds=600))
    [c] = r["depth"]["checked"]
    assert "library" in c["strength"]
    from deixon_engine.errors import Refusal
    with pytest.raises(Refusal, match="no deployment model shop/staging"):
        first_look(shop, "shop", profile="staging", policy=Policy(depth_slices=1, checker_seconds=600))
    with pytest.raises(Refusal, match="stored profiles are none"):
        _named_profile(shop, "shop", [], "staging")
    fn = build_server(prerequisite_problems=[])._tool_manager._tools["first_look_report"].fn
    out = fn(root=str(shop), service="shop", profile="nope")
    assert "no deployment model" in json.dumps(out)


def test_owed_slices_beyond_a_spent_budget_are_owed_to_the_next_sweep(shop):
    p = Policy(depth_slices=2, checker_seconds=600)
    r = first_look(shop, "shop", policy=p)
    assert r["depth"]["owed"] and all(o["beyond_budget"] is False for o in r["depth"]["owed"])
    choices = shop / ".deixon" / "slices" / "choices.jsonl"
    choices.parent.mkdir(parents=True, exist_ok=True)
    choices.write_text(json.dumps({"chosen": [{"id": "a"}, {"id": "b"}], "own_slices": 0,
                                   "budget": {"depth_slices": 2, "slots": 2}}) + "\n")
    r = first_look(shop, "shop", policy=p)
    [o, *_] = r["depth"]["owed"]
    assert o["beyond_budget"] is True and "owed to the next sweep (budget spent" in o["reason"]


# ================================================================ per-slice skeleton

KQ = '''import threading


class DescriptorSet:
    def __init__(self):
        self._lock = threading.Lock()
        self._descriptors = set()

    def remove(self, d):
        with self._lock:
            self._descriptors.remove(d)


class Emitter:
    def __init__(self):
        self._lock = threading.Lock()
        self._descriptors = DescriptorSet()
        self._pending = []

    def unregister(self, d):
        with self._lock:
            self._descriptors.remove(d)
            self._pending.append(d)


class Buffer:
    def __init__(self):
        self._lock = threading.Lock()
        self._not_empty = threading.Condition(self._lock)
        self._queue = []

    def put(self, x):
        with self._lock:
            self._queue.append(x)
'''


@pytest.fixture
def kq(tmp_path) -> Path:
    root = tmp_path / "kqroot"
    (root / "kpkg").mkdir(parents=True)
    (root / "kpkg" / "__init__.py").write_text("")
    (root / "kpkg" / "kq.py").write_text(KQ)
    return root


def test_a_method_called_on_a_project_object_is_not_a_variable_and_tags_name_attributes(kq):
    index = build_index(kq)
    sk = generate(index, ("kpkg",), functions=["kpkg.kq.Emitter.unregister", "kpkg.kq.DescriptorSet.remove",
                                               "kpkg.kq.Buffer.put"], module="KqSlice")
    mod = read_module(sk.text)
    # Emitter._descriptors holds a DescriptorSet: its remove() is DescriptorSet's write, not Emitter's
    assert "Emitter_descriptors" not in mod.variables and "descriptors" in mod.variables
    # _pending and _queue have one listed writer each and are named as not declared; the locks
    # are those the listed functions acquire (Buffer._not_empty is never acquired here)
    assert {"Emitter_lock", "DescriptorSet_lock", "Buffer_lock"} <= set(mod.variables)
    assert {"kpkg.kq.Emitter._pending", "kpkg.kq.Buffer._queue"} <= set(sk.slice["not_declared"])
    tags = {v: t.code for v, (_, t) in mod.declaration_tags.items()}
    assert tags["descriptors"] == ["kpkg.kq.DescriptorSet._descriptors"]
    assert tags["Buffer_lock"] == ["kpkg.kq.Buffer._lock"]
    for v in mod.variables:
        for ref in tags.get(v, []):
            sym = index.resolve(ref)
            assert sym is not None and sym.kind != "class", (v, ref)
    # every generated tag sits on its own comment line; prose is on lines of its own
    for line in sk.text.splitlines():
        body = line.strip()
        if body.startswith("\\*") and "@" in body:
            rest = body[2:].strip()
            assert rest.startswith("@"), line
            if rest.startswith("@origin"):
                assert rest in ("@origin generated",), line
            if rest.startswith("@code"):
                assert len(rest.split()) == 2, line


# ================================================================ CLI help

def test_cli_tool_help_lists_parameters_and_the_description():
    code, text = cli._call(["first_look_report", "--help"])
    assert code == 0 and isinstance(text, str)
    assert text.splitlines()[0] == "first_look_report(root, service=None, profile=None)"
    assert "root" in text and "(required)" in text and "str | None" in text and "The first look" in text
    code, listing = cli._call(["--list"])
    assert code == 0 and "first_look_report: The first look" in listing
    assert "\n    first_look_report(root, service=None, profile=None)\n" in listing
    code, err = cli._call(["first_look_report", "{not json"])
    assert code == 2 and "--help" in err["error"]
    code, err = cli._call(["first_look_report", json.dumps({"root": "x", "bogus": 1})])
    assert code == 2 and "bogus" in err["error"] and {p["name"] for p in err["parameters"]} == {"root", "service",
                                                                                                "profile"}
