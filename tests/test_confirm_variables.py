"""Every spec variable is classified and checked by its kind (src/deixon_engine/confirm.py, effects).

The four kinds (deixon_engine/skills/model-slice.md, "Classifying variables"): Python state (``@code``), external
state (``@external <call> ...``), checker-only bookkeeping (``@ghost``) and the author's own kind
(``@unclassifiable: <why>``, which leaves the verdict uncertain and never passes); anything else is unclassified.
Every confirmation here runs real TLC on a spec over tests/fixtures/confirm/extapp, whose code is never
imported or run. The spec's ``node`` is a value held in another system (a ZooKeeper node); its Write step
writes it, and its Read step only reads it (``node' = node`` is no write), so Read is not checked against it.

    Registry   the write calls ZkClient.set on a receiver of known class      confirmed (resolved)
    Loose      the same call on a receiver of unknown class                   confirmed, "matched by method name"
    Forgetful  the write calls nothing                                         refuted (abstraction mismatch)
    Cache      redis.Redis.set on a receiver of known class (library call)    confirmed; another class: refuted
"""

import shutil
import sys
from pathlib import Path

import pytest

from deixon_engine.compose.check import check_module_spec
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.errors import LintRejected
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index
from deixon_engine.lints.tla import lint_variable_kinds
from deixon_engine.tla.cfg import TlcConfig
from deixon_engine.tla.text import read_module
from deixon_engine.trace.tags import parse_tags

FIX = Path(__file__).resolve().parent / "fixtures" / "confirm" / "extapp"
ZK_SET = "extapp.zk.ZkClient.set"
READ = 'v = self.client.get("/n")'
WRITE = 'self.client.set("/n", v + 1)'

CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n"


def spec_text(name: str, cls: str, *, node_tag=f"@external {ZK_SET}", read=READ, write=WRITE,
              count_tag: str | None = None) -> str:
    """A lost update on ``node`` (two threads read it, then write it plus one). ``count_tag``: add a
    ``count`` variable the Write step increments, its declaration comment being this text."""
    c = count_tag is not None
    return f"""---- MODULE {name} ----
EXTENDS Naturals

VARIABLES
    \\* {node_tag}
    node,
    \\* @code {cls}.register.v
    tmp,
{f"    \\* {count_tag}{chr(10)}    count," + chr(10) if c else ""}    pc

Threads == {{"a", "b"}}

vars == <<node, tmp, pc{", count" if c else ""}>>

TypeOK == /\\ node \\in 0..2
          /\\ tmp \\in [Threads -> 0..2]
          /\\ pc \\in [Threads -> {{"read", "write", "done"}}]{chr(10) + "          /" + chr(92) + " count " + chr(92) + "in 0..2" if c else ""}

Init == /\\ node = 0
        /\\ tmp = [t \\in Threads |-> 0]
        /\\ pc = [t \\in Threads |-> "read"]{chr(10) + "        /" + chr(92) + " count = 0" if c else ""}

\\* @at extapp/store.py: {read} within {cls}.register
Read(t) == /\\ pc[t] = "read"
           /\\ tmp' = [tmp EXCEPT ![t] = node]
           /\\ pc' = [pc EXCEPT ![t] = "write"]
           /\\ node' = node{chr(10) + "           /" + chr(92) + " UNCHANGED count" if c else ""}

\\* @at extapp/store.py: {write} within {cls}.register
Write(t) == /\\ pc[t] = "write"
            /\\ node' = tmp[t] + 1
            /\\ pc' = [pc EXCEPT ![t] = "done"]
            /\\ UNCHANGED tmp{chr(10) + "            /" + chr(92) + " count' = count + 1" if c else ""}

\\* @saturation
Done == /\\ \\A t \\in Threads : pc[t] = "done"
        /\\ UNCHANGED vars

Next == \\/ \\E t \\in Threads : Read(t) \\/ Write(t)
        \\/ Done

Spec == Init /\\ [][Next]_vars

NoLostUpdate == (\\A t \\in Threads : pc[t] = "done") => node = 2
====
"""


@pytest.fixture(scope="module")
def app(tmp_path_factory) -> Path:
    root = tmp_path_factory.mktemp("confirmvars") / "extapp"
    shutil.copytree(FIX, root)
    (root / "extapp" / ".deixon").mkdir()
    return root


@pytest.fixture(scope="module")
def index(app):
    return build_index(app)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


def confirm(app, index, facts, name, text, runtime="cpython-free-threaded"):
    d = app / "extapp" / ".deixon"
    (d / f"{name}.tla").write_text(text)
    (d / f"{name}.cfg").write_text(CFG)
    _, run, _ = check_module_spec(index, ("extapp",), d / f"{name}.tla", d / f"{name}.cfg", None, falsify=False)
    assert run.outcome == "invariant" and run.violated == "NoLostUpdate"
    return confirm_counterexample(index, run, d / f"{name}.tla", d / f"{name}.cfg", runtime=runtime, facts=facts)


def effects(c, var):
    return [e for e in c.effects if e.detail.get("variable") == var]


def variable(c, name):
    return next(v for v in c.variables if v["name"] == name)


# ----------------------------------------------------------------------------- external state

def test_an_external_variable_whose_step_calls_the_listed_method_is_confirmed(app, index, facts):
    c = confirm(app, index, facts, "Reg", spec_text("Reg", "Registry"))
    assert c.verdict == "confirmed", c.reasons
    # both Write steps write node (the second with the value it already has: the lost update); Read's
    # node' = node is no write, so Read, which only reads node, is not checked against it
    ws = effects(c, "node")
    assert len(ws) == 2 and all(w.status == "pass" and w.detail["matched"] == "resolved" and ZK_SET in w.reason
                                for w in ws)
    assert not any("matched by method name" in a for a in c.assumptions)
    v = variable(c, "node")
    assert v["kind"] == "external" and v["calls"] == [{"name": ZK_SET, "kind": "project", "target": ZK_SET}]
    assert sorted(x["status"] for x in v["checked"]) == ["not checked", "not checked", "pass", "pass"]
    assert all("reads it only" in x["reason"] for x in v["checked"] if x["status"] == "not checked")
    assert variable(c, "tmp")["kind"] == "python-state" and variable(c, "pc")["kind"] == "program-counter"
    assert not [m for m in sys.modules if m == "extapp" or m.startswith("extapp.")]


def test_an_external_variable_whose_step_makes_no_listed_call_is_an_abstraction_mismatch(app, index, facts):
    c = confirm(app, index, facts, "Forget", spec_text("Forget", "Forgetful", write="self.last = v + 1"))
    assert c.verdict == "mismatch"
    w = effects(c, "node")[0]
    assert w.status == "mismatch" and w.reason.startswith("abstraction mismatch") and ZK_SET in w.reason
    assert "(external state)" in w.reason


def test_a_receiver_of_unknown_class_is_matched_by_method_name_and_says_so(app, index, facts):
    c = confirm(app, index, facts, "LooseReg", spec_text("LooseReg", "Loose"))
    assert c.verdict == "confirmed", c.reasons
    w = effects(c, "node")[0]
    assert w.status == "pass" and w.detail["matched"] == "by-name"
    assert any(a.startswith("node: matched by method name") and ZK_SET in a for a in c.assumptions)


def test_a_receiver_typed_only_as_none_is_matched_by_method_name(app, index, facts):
    c = confirm(app, index, facts, "OpaqueReg", spec_text("OpaqueReg", "Opaque"))
    assert c.verdict == "confirmed", c.reasons
    w = effects(c, "node")[0]
    assert w.status == "pass" and w.detail["matched"] == "by-name"
    assert any(a.startswith("node: matched by method name") and ZK_SET in a for a in c.assumptions)


def test_a_library_call_matches_on_a_receiver_of_known_class_and_only_that_class(app, index, facts):
    read, write = 'v = self.r.get("n")', 'self.r.set("n", v + 1)'
    c = confirm(app, index, facts, "CacheReg", spec_text("CacheReg", "Cache", node_tag="@external redis.Redis.set",
                                                         read=read, write=write))
    assert c.verdict == "confirmed", c.reasons
    w = effects(c, "node")[0]
    assert w.detail["matched"] == "resolved" and not any("matched by method name" in a for a in c.assumptions)
    assert variable(c, "node")["calls"][0]["kind"] == "library"
    # the receiver is a redis.Redis: a call of another library's set is not this one
    c = confirm(app, index, facts, "CacheOther", spec_text("CacheOther", "Cache",
                                                           node_tag="@external memcache.Client.set",
                                                           read=read, write=write))
    assert c.verdict == "mismatch" and effects(c, "node")[0].reason.startswith("abstraction mismatch")


# ----------------------------------------------------------------------------- ghosts and the unclassified

def test_a_ghost_counter_is_not_compared_and_is_listed_as_an_assumption(app, index, facts):
    c = confirm(app, index, facts, "RegGhost", spec_text("RegGhost", "Registry", count_tag="@ghost"))
    assert c.verdict == "confirmed", c.reasons
    assert not effects(c, "count")
    assert "ghost variables not compared to the code: count" in c.assumptions
    v = variable(c, "count")
    assert v["kind"] == "ghost" and v["checked"] == [] and "not compared" in v["note"]


def test_an_unclassified_variable_leaves_the_verdict_uncertain_and_says_how_to_classify_it(app, index, facts):
    c = confirm(app, index, facts, "RegCount", spec_text("RegCount", "Registry", count_tag="how many writes"))
    assert c.verdict == "uncertain"
    line = next(u for u in c.uncertain if u.startswith("unclassified variable(s) count"))
    assert "@code" in line and "@external" in line and "@ghost" in line and "Classifying variables" in line
    assert [e.status for e in effects(c, "count")] == ["uncertain", "uncertain"]
    assert variable(c, "count")["kind"] == "unclassified"


def test_an_unclassified_variable_no_step_writes_still_leaves_the_verdict_uncertain(app, index, facts):
    text = spec_text("RegIdle", "Registry", count_tag="how many writes").replace(
        "count' = count + 1", "UNCHANGED count")
    c = confirm(app, index, facts, "RegIdle", text)
    assert not effects(c, "count")
    assert c.verdict == "uncertain" and any(u.startswith("unclassified variable(s) count") for u in c.uncertain)


# ----------------------------------------------------------------------------- the lint

def _lint(index, decls: str, defs: str = "") -> list[str]:
    mod = read_module(f"---- MODULE M ----\nVARIABLES\n{decls}\n{defs}Init == TRUE\n====\n")
    return [f.code for f in lint_variable_kinds(mod, TlcConfig(), code_index=index)]


def test_the_lint_accepts_each_kind_and_a_library_call(index):
    assert _lint(index, "    \\* @external extapp.zk.ZkClient.set extapp.zk.ZkClient.get\n    node,\n"
                        "    \\* @external redis.Redis.set, psycopg.Cursor.execute\n    row,\n"
                        "    \\* @code Registry.client\n    client,\n"
                        "    \\* @ghost\n    count,\n"
                        "    \\* not yet classified\n    other") == []


def test_the_lint_refuses_an_external_tag_naming_no_call_or_not_a_dotted_name(index):
    assert _lint(index, "    \\* @external\n    node") == ["TAG-EXTERNAL-EMPTY"]
    assert _lint(index, "    \\* @external set\n    node") == ["TAG-EXTERNAL-NAME"]
    assert set(_lint(index, "    \\* @external redis.Redis.set (the write)\n    node")) == {"TAG-EXTERNAL-NAME"}


def test_the_lint_refuses_a_project_call_that_does_not_resolve_or_is_not_qualified(index):
    assert _lint(index, "    \\* @external extapp.zk.ZkClient.put\n    node") == ["TAG-EXTERNAL-UNRESOLVED"]
    assert _lint(index, "    \\* @external extapp.zk.ZkClient\n    node") == ["TAG-EXTERNAL-UNRESOLVED"]
    assert _lint(index, "    \\* @external ZkClient.set\n    node") == ["TAG-EXTERNAL-UNQUALIFIED"]
    # without the code at hand only the shape is checked
    mod = read_module("---- MODULE M ----\nVARIABLES\n    \\* @external extapp.zk.ZkClient.put\n    node\n====\n")
    assert lint_variable_kinds(mod, TlcConfig()) == []


@pytest.mark.parametrize("decls", [
    "    \\* @code Registry.client\n    \\* @external extapp.zk.ZkClient.set\n    node",
    "    \\* @code Registry.client\n    \\* @ghost\n    node",
    "    \\* @external extapp.zk.ZkClient.set\n    node\n\\* @ghost node\n",
])
def test_the_lint_refuses_a_variable_with_two_kinds(index, decls):
    assert _lint(index, decls) == ["TAG-KIND-CONFLICT"]


def test_the_lint_refuses_external_on_a_definition(index):
    assert _lint(index, "    node", "B == 1\n\\* @external extapp.zk.ZkClient.set\nA == node' = 1\n") == \
        ["TAG-EXTERNAL-MISPLACED"]


def test_a_module_check_refuses_a_variable_with_two_kinds(app, index):
    d = app / "extapp" / ".deixon"
    (d / "Two.tla").write_text(spec_text("Two", "Registry", node_tag=f"@external {ZK_SET}\n    \\* @ghost"))
    (d / "Two.cfg").write_text(CFG)
    with pytest.raises(LintRejected, match="TAG-KIND-CONFLICT"):
        check_module_spec(index, ("extapp",), d / "Two.tla", d / "Two.cfg", None, falsify=False)


def test_external_tags_parse_only_where_they_lead_the_line():
    t = parse_tags("\\* @external a.B.c, d.E.f\n\\* @external g.H.i")
    assert t.external == [["a.B.c", "d.E.f"], ["g.H.i"]] and t.external_calls() == ["a.B.c", "d.E.f", "g.H.i"]
    assert parse_tags("\\* the old @external tag").external == []
    assert parse_tags("\\* @ghost").ghost_bare and not parse_tags("\\* @ghost n").ghost_bare


def test_a_module_global_is_python_state_matched_exactly(app, index, facts):
    sym = index.resolve("extapp.store._seen")
    assert sym is not None and sym.kind == "global"
    c = confirm(app, index, facts, "RegSeen", spec_text("RegSeen", "Registry", count_tag="@code extapp.store._seen"))
    assert c.verdict == "confirmed", c.reasons
    assert [e.status for e in effects(c, "count")] == ["pass", "pass"]
    assert "extapp.store._seen" in effects(c, "count")[0].reason and variable(c, "count")["kind"] == "python-state"


# ----------------------------------------------------------------------------- the skeleton and the skills

def test_the_skeleton_tags_python_state_and_leaves_the_rest_to_classify():
    from deixon_engine.skeleton.tla import generate
    idx = build_index(Path(__file__).resolve().parent / "fixtures" / "shop")
    inv = read_module(generate(idx, ("shop.inventory",)).text)
    kinds = inv.variable_kinds()
    assert inv.declaration_tags["InventoryService_lock"][1].code == ["shop.inventory.service.InventoryService._lock"]
    assert kinds["InventoryService_lock"] == ["python-state"] and kinds["Db_db"] == [] and kinds["pc"] == []
    text = generate(idx, ("shop.notify", "shop.orders")).text
    assert read_module(text).declaration_tags["outbox"][1].code == ["shop.notify.sender._outbox"]
    assert text.count("TODO(agent): classify this variable") == 3            # Db_db, Db_valid, Db_rowlock
    assert lint_variable_kinds(read_module(text), TlcConfig(), code_index=idx) == []


def test_the_classification_rules_have_one_home():
    skills = Path(__file__).resolve().parent.parent / "src" / "deixon_engine" / "skills"
    texts = {p.name: p.read_text() for p in skills.glob("*.md")}
    homes = [n for n, t in texts.items() if "## Classifying variables" in t]
    assert homes == ["model-slice.md"]
    section = texts["model-slice.md"].split("## Classifying variables", 1)[1]
    for must in ("@code", "@external", "@ghost", "Never mark real state `@ghost`"):
        assert must in section
    assert "Classifying variables" in texts["first-look.md"]


def test_the_skeleton_marks_a_variable_it_cannot_tag_for_classification(tmp_path):
    from deixon_engine.skeleton.tla import generate
    pkg = tmp_path / "tiny" / "tiny"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    # a status written on a parameter: the generator cannot name the attribute's class
    (pkg / "close.py").write_text('def close(order):\n    order.status = "closed"\n')
    idx = build_index(tmp_path / "tiny")
    text = generate(idx, ("tiny",)).text
    mod = read_module(text)
    [v] = [v for v in mod.variables if v != "pc"]
    assert mod.variable_kinds()[v] == []
    block = text[text.index("VARIABLES"):text.index(f"    {v}")]
    assert block.rstrip().endswith('classify this variable as Python state, external state, ghost or unclassifiable: '
                                   'a variable the code does not write is unclassifiable, with a reason (its verdict '
                                   'is then uncertain), and never ghost, which is bookkeeping the spec itself keeps '
                                   '(deixon_engine/skills/model-slice.md, "Classifying variables")')


# ------------------------------------------------------------------ confirm guard


TODO_SPEC = """---- MODULE Todo ----
EXTENDS Naturals
VARIABLES
    \\* TODO(agent): classify this variable as Python state, external state, ghost or unclassifiable: a variable the code does not write is unclassifiable, with a reason (its verdict is then uncertain), and never ghost, which is bookkeeping the spec itself keeps (deixon_engine/skills/model-slice.md, "Classifying variables")
    x
Init == x = 0
Next == x' = x + 1
====
"""


def _spec(tmp_path, text=TODO_SPEC):
    p = tmp_path / "Todo.tla"
    p.write_text(text)
    return p


def test_confirm_refuses_todo_marked_unclassified(tmp_path):
    from deixon_engine.skeleton.tla import ClassificationRefused, require_classified
    with pytest.raises(ClassificationRefused, match="\\bx\\b"):
        require_classified(_spec(tmp_path))


def test_confirm_passes_classified_and_excused(tmp_path):
    from deixon_engine.skeleton.tla import require_classified
    coded = TODO_SPEC.replace("    x\n", "    \\* @code pkg.mod.attr\n    x\n")
    require_classified(_spec(tmp_path, coded))
    excused = TODO_SPEC.replace("    x\n", "    \\* @unclassifiable: value held in another system\n    x\n")
    require_classified(_spec(tmp_path, excused))


def test_confirm_refuses_empty_excuse_and_ignores_handwritten(tmp_path):
    from deixon_engine.skeleton.tla import ClassificationRefused, require_classified
    empty = TODO_SPEC.replace("    x\n", "    \\* @unclassifiable:\n    x\n")
    with pytest.raises(ClassificationRefused, match="\\bx\\b"):
        require_classified(_spec(tmp_path, empty))
    handwritten = TODO_SPEC.replace("    \\* TODO(agent): classify this variable as Python state, external state, ghost or unclassifiable: a variable the code does not write is unclassifiable, with a reason (its verdict is then uncertain), and never ghost, which is bookkeeping the spec itself keeps (deixon_engine/skills/model-slice.md, \"Classifying variables\")\n", "")
    require_classified(_spec(tmp_path, handwritten))   # no TODO: grandfathered


def test_unclassifiable_tag_parses_and_lints_clean():
    from deixon_engine.lints.tla import lint_tags
    from deixon_engine.tla.cfg import TlcConfig
    from deixon_engine.trace.tags import parse_tags
    assert parse_tags("\\* @unclassifiable: held elsewhere").unclassifiable == ["held elsewhere"]
    mod = read_module(TODO_SPEC.replace("    x\n", "    \\* @unclassifiable: held elsewhere\n    x\n"))
    assert [f for f in lint_tags(mod, TlcConfig()) if "unclassifiable" in f.code.lower()] == []


# ------------------------------------------------------------------ ghost detector


GHOST_SPEC = """---- MODULE G ----
EXTENDS Naturals
VARIABLES
    \\* TODO(agent): classify this variable
    h
    \\* TODO(agent): classify this variable
    n
Init == h = 0 /\\ n = 0
Next == h' = n /\\ n' = n + 1
Inv == h >= 0
====
"""

GHOST_CFG = "SPECIFICATION Spec\nINIT Init\nNEXT Next\nINVARIANT Inv\n"


def _ghost_pair(tmp_path):
    spec = tmp_path / "G.tla"
    cfg = tmp_path / "G.cfg"
    spec.write_text(GHOST_SPEC)
    cfg.write_text(GHOST_CFG)
    return spec, cfg


def test_ghost_detector_flags_history_variables(tmp_path):
    from deixon_engine.tla.cfg import load_cfg
    from deixon_engine.tla.text import ghost_candidates
    spec, cfg = _ghost_pair(tmp_path)
    cands = ghost_candidates(spec.read_text(), load_cfg(cfg))
    assert set(cands) == {"h"}
    assert "Next" in cands["h"] and "Inv" in cands["h"]


def test_ghost_detector_skips_classified_and_real_state(tmp_path):
    from deixon_engine.tla.cfg import load_cfg
    from deixon_engine.tla.text import ghost_candidates
    spec, cfg = _ghost_pair(tmp_path)
    coded = GHOST_SPEC.replace("    h\n", "    \\* @code pkg.mod.attr\n    h\n", 1)
    spec.write_text(coded)
    assert ghost_candidates(spec.read_text(), load_cfg(cfg)) == {}


def test_ghost_detector_conservative_on_binder_shadowing(tmp_path):
    from deixon_engine.tla.cfg import load_cfg
    from deixon_engine.tla.text import ghost_candidates
    spec, cfg = _ghost_pair(tmp_path)
    shadowed = GHOST_SPEC.replace("Next == h' = n /\\ n' = n + 1",
                                  "Next == (\\E h \\in {1} : h > 0) /\\ h' = n /\\ n' = n + 1")
    spec.write_text(shadowed)
    assert ghost_candidates(spec.read_text(), load_cfg(cfg)) == {}


def test_require_classified_hints_checking_only(tmp_path):
    from deixon_engine.skeleton.tla import ClassificationRefused, require_classified
    spec, cfg = _ghost_pair(tmp_path)
    with pytest.raises(ClassificationRefused, match="looks checking-only.*@ghost"):
        require_classified(spec, cfg)
