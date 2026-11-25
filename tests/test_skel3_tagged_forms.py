"""Skeleton item 3: state users could not tag.

No spec with an untagged user-added variable could be confirmed. Such variables have five
shapes, and each now has a citable ``@code`` form (``skeleton/tagged_forms.py``). Confirm classifies the variable
(it is no longer "unclassified") and checks each step's write of it against the code, as for ``@code``:

    1  ``<collection>:iter``: an iteration's snapshot or position. Written by a ``for`` over the collection, a
       comprehension, or ``list(...)``/``sorted(...)``, also through a local bound to a snapshot;
    2  ``<state>:tmp``: the ``+=`` temporary. Written by the read-modify-write statement, or by its load half when
       the thread's next step is anchored at it;
    3  ``<function>.<name>.<attr>``: a parameter's or local's attribute (a monkey-patched ``q._put``). Written by a
       store, ``delattr``, a mutating call, or ``with`` on it;
    4  ``<function>.<local>`` holding a lock or Condition. Matched by ``with``/``acquire``/``wait`` on it (it was a
       mismatch: "never writes lock");
    5  ``<library.Class.method> ...``: a Timer/Thread/Future's life. Matched by those calls.

Controls:
- a tagged variable whose step's code makes no such write stays a mismatch;
- an iteration over an attribute of that name on a receiver whose class the facts do not know stays uncertain;
- the same variable untagged stays unclassified, so its confirmation stays uncertain.

Also: ``_untyped_writes`` reported a write chosen by set order, so the confirmation id depended on
PYTHONHASHSEED. It is now sorted.

Every case runs real TLC over a small package written here, and ``confirm_counterexample`` over it. The code is
never imported.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from deixon_engine.checker.tlc import run_tlc
from deixon_engine.confirm import confirm_counterexample
from deixon_engine.index.concurrency import concurrency_facts
from deixon_engine.index.python import build_index

CODE = '''"""Skeleton item 3 shapes (tests/test_skel3_tagged_forms.py). Never imported or run by the tests."""
import threading


class Registry:
    def __init__(self):
        self._d = {}
        self.count = 0
        self._timer = None

    def add(self, k):
        self._d[k] = 1

    def sweep(self):
        for k in self._d:
            print(k)

    def sweep_snapshot(self):
        keys = list(self._d)
        for k in keys:
            print(k)

    def bump(self):
        step = 1
        self.count += step

    def schedule(self):
        self._timer = threading.Timer(1.0, self.sweep)
        self._timer.start()

    def cancel(self):
        self._timer.cancel()


def patch(q, hook):
    q._old = q._put
    q._put = hook


def unpatch(q):
    q._put = q._old
    delattr(q, "_old")


def wait_on(timeout):
    lock = threading.Condition(threading.Lock())
    with lock:
        lock.wait(timeout)


class Box:
    def __init__(self):
        self.v = 0


def touch_a(o):
    o.v = 1


def touch_b(o):
    o.v = 2


def helper(o):
    touch_b(o)
    touch_a(o)


class User:
    def run(self, x):
        helper(x)


def drain(reg):
    for k in reg._d:
        print(k)


def forget(q):
    delattr(q, "_tag")
'''


def one_step(name: str, tag: str | None, var: str, at: str, func: str) -> str:
    """One thread writes ``var`` in one step; the invariant says it never changes."""
    decl = f"    \\* @code {tag}\n" if tag else "    \\* left unclassified on purpose\n"
    return rf'''---------------------------- MODULE {name} ----------------------------
EXTENDS Naturals

VARIABLES
{decl}    {var},
    pc

vars == <<{var}, pc>>

Init == /\ {var} = 0
        /\ pc = [t \in {{"s"}} |-> "go"]

\* @at skelapp/cases.py: {at} within {func}
Go(t) == /\ pc[t] = "go"
         /\ {var}' = 1
         /\ pc' = [pc EXCEPT ![t] = "done"]

\* @saturation
Done == /\ \A t \in {{"s"}} : pc[t] = "done"
        /\ UNCHANGED vars

Next == (\E t \in {{"s"}} : Go(t)) \/ Done

Spec == Init /\ [][Next]_vars

Unchanged == {var} = 0
=============================================================================
'''


def two_steps(name: str, tag: str, var: str, at1: str, at2: str, func: str) -> str:
    """Step ``first`` writes ``var`` (the invariant fails there); the thread's next step, ``second``, is anchored
    at ``at2``, so the first step's region ends before that line."""
    return rf'''---------------------------- MODULE {name} ----------------------------
EXTENDS Naturals

VARIABLES
    \* @code {tag}
    {var},
    pc

vars == <<{var}, pc>>

Init == /\ {var} = 0
        /\ pc = [t \in {{"s"}} |-> "first"]

\* @at skelapp/cases.py: {at1} within {func}
First(t) == /\ pc[t] = "first"
            /\ {var}' = 1
            /\ pc' = [pc EXCEPT ![t] = "second"]

\* @at skelapp/cases.py: {at2} within {func}
Second(t) == /\ pc[t] = "second"
             /\ pc' = [pc EXCEPT ![t] = "done"]
             /\ UNCHANGED {var}

\* @saturation
Done == /\ \A t \in {{"s"}} : pc[t] = "done"
        /\ UNCHANGED vars

Next == (\E t \in {{"s"}} : First(t) \/ Second(t)) \/ Done

Spec == Init /\ [][Next]_vars

Unchanged == {var} = 0
=============================================================================
'''


P = "skelapp.cases"
SPECS = {
    # 1 iteration state
    "IterFor": one_step("IterFor", f"{P}.Registry._d:iter", "it", "for k in self._d:", "Registry.sweep"),
    "IterSnapshot": one_step("IterSnapshot", f"{P}.Registry._d:iter", "it", "keys = list(self._d)",
                             "Registry.sweep_snapshot"),
    "IterViaLocal": two_steps("IterViaLocal", f"{P}.Registry._d:iter", "it", "for k in keys:", "print(k)",
                              "Registry.sweep_snapshot"),
    "IterMiss": one_step("IterMiss", f"{P}.Registry._d:iter", "it", "self._d[k] = 1", "Registry.add"),
    "IterUntagged": one_step("IterUntagged", None, "it", "for k in self._d:", "Registry.sweep"),
    # 2 the += temporary
    "Tmp": one_step("Tmp", f"{P}.Registry.count:tmp", "tmp", "self.count += step", "Registry.bump"),
    "TmpLoadHalf": two_steps("TmpLoadHalf", f"{P}.Registry.count:tmp", "tmp", "step = 1", "self.count += step",
                             "Registry.bump"),
    "TmpUntagged": one_step("TmpUntagged", None, "tmp", "self.count += step", "Registry.bump"),
    # 3 a parameter's attribute
    "Path": one_step("Path", f"{P}.patch.q._put", "hooked", "q._put = hook", "patch"),
    "PathDelattr": one_step("PathDelattr", f"{P}.unpatch.q._old", "saved", 'delattr(q, "_old")', "unpatch"),
    "PathMiss": two_steps("PathMiss", f"{P}.patch.q._put", "hooked", "q._old = q._put", "q._put = hook", "patch"),
    # 4 a Condition held in a local
    "LocalLock": two_steps("LocalLock", f"{P}.wait_on.lock", "holder", "with lock:", "lock.wait(timeout)", "wait_on"),
    # 5 a Timer's life
    "Timer": one_step("Timer", "threading.Timer.start threading.Timer.cancel", "tstate", "self._timer.start()",
                      "Registry.schedule"),
    "TimerMiss": two_steps("TimerMiss", "threading.Timer.start threading.Timer.cancel", "tstate",
                           "self._timer = threading.Timer(1.0, self.sweep)", "self._timer.start()",
                           "Registry.schedule"),
    "TimerUntagged": one_step("TimerUntagged", None, "tstate", "self._timer.start()", "Registry.schedule"),
    "IterUntyped": one_step("IterUntyped", f"{P}.Registry._d:iter", "it", "for k in reg._d:", "drain"),
    # determinism of _untyped_writes
    "Loose": one_step("Loose", f"{P}.Box.v", "v", "helper(x)", "User.run"),
}


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    root = tmp_path_factory.mktemp("skel3") / "skel3"
    pkg = root / "skelapp"
    d = pkg / ".deixon"
    d.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "cases.py").write_text(CODE)
    for name, spec in SPECS.items():
        (d / f"{name}.tla").write_text(spec)
        (d / f"{name}.cfg").write_text("SPECIFICATION Spec\nINVARIANT Unchanged\n")
    return root


@pytest.fixture(scope="module")
def index(app):
    return build_index(app)


@pytest.fixture(scope="module")
def facts(index):
    return concurrency_facts(index)


def confirm(app, index, facts, name):
    d = app / "skelapp" / ".deixon"
    spec, cfg = d / f"{name}.tla", d / f"{name}.cfg"
    run = run_tlc(spec, cfg)
    assert run.outcome == "invariant", (name, run.outcome, run.message)
    return confirm_counterexample(index, run, spec, cfg, runtime="cpython-gil", facts=facts, library=[])


def effect(c, var):
    got = [e for e in c.effects if e.detail.get("variable") == var]
    assert len(got) == 1, [e.reason for e in c.effects]
    return got[0]


def kind(c, var):
    return next(v["kind"] for v in c.variables if v["name"] == var)


def test_the_package_is_never_imported(app, index, facts):
    confirm(app, index, facts, "IterFor")
    assert "skelapp" not in sys.modules and not any(m.startswith("skelapp.") for m in sys.modules)


@pytest.mark.parametrize("name,var,needle", [
    ("IterFor", "it", "iterates `self._d`"),
    ("IterSnapshot", "it", "iterates `self._d`"),
    ("IterViaLocal", "it", "iterates `keys`"),
    ("Tmp", "tmp", "loads self.count in `self.count += step`"),
    ("Path", "hooked", "writes `q._put = hook`"),
    ("PathDelattr", "saved", "calls `delattr(q, '_old')`"),
])
def test_skel3_a_tagged_form_is_classified_and_its_write_passes(app, index, facts, name, var, needle):
    c = confirm(app, index, facts, name)
    assert kind(c, var) == "python-state"
    e = effect(c, var)
    assert e.status == "pass", e.reason
    assert needle in e.reason, e.reason
    assert not any("unclassified" in r for r in c.reasons), c.reasons
    assert c.verdict == "confirmed", c.reasons


def test_skel3_the_load_half_of_a_read_modify_write_at_the_next_anchor(app, index, facts):
    """``tmp' = count`` in a step whose next step is anchored at ``self.count += step``: the load is that
    statement's first half, before the store the next step makes (gunicorn WorkerNr's split)."""
    c = confirm(app, index, facts, "TmpLoadHalf")
    e = effect(c, "tmp")
    assert e.status == "pass" and e.detail.get("boundary"), e.reason
    assert any("load half" in a for a in c.assumptions), c.assumptions
    assert c.verdict == "confirmed", c.reasons


def test_skel3_a_lock_held_in_a_local_is_matched_by_with(app, index, facts):
    """It was ``mismatch``: "never writes lock" (WaitQueues)."""
    c = confirm(app, index, facts, "LocalLock")
    e = effect(c, "holder")
    assert e.status == "pass", e.reason
    assert "enters a with block on it" in e.reason and "skelapp.cases.wait_on:lock" in e.reason, e.reason
    assert c.verdict == "confirmed", c.reasons


def test_skel3_a_library_objects_life_is_matched_by_its_methods(app, index, facts):
    c = confirm(app, index, facts, "Timer")
    assert kind(c, "tstate") == "python-state"
    e = effect(c, "tstate")
    assert e.status == "pass", e.reason
    assert "state inside a library object" in e.reason and "threading.Timer.start" in e.reason, e.reason
    assert c.verdict == "confirmed", c.reasons


@pytest.mark.parametrize("name,var", [("IterMiss", "it"), ("PathMiss", "hooked"), ("TimerMiss", "tstate")])
def test_skel3_control_no_matching_access_stays_a_mismatch(app, index, facts, name, var):
    c = confirm(app, index, facts, name)
    e = effect(c, var)
    assert e.status == "mismatch", e.reason
    assert c.verdict == "mismatch", c.reasons


def test_skel3_control_an_iteration_on_an_untyped_receiver_stays_uncertain(app, index, facts):
    """``for k in reg._d`` with ``reg`` a parameter nothing types: it may be a Registry's ``_d`` or another
    object's, so the write is neither a pass nor a mismatch."""
    c = confirm(app, index, facts, "IterUntyped")
    e = effect(c, "it")
    assert e.status == "uncertain", e.reason
    assert "on a receiver whose class the static facts do not know" in e.reason, e.reason
    assert c.verdict == "uncertain", c.reasons


@pytest.mark.parametrize("name,var", [("IterUntagged", "it"), ("TmpUntagged", "tmp"), ("TimerUntagged", "tstate")])
def test_skel3_control_an_untagged_variable_stays_unclassified(app, index, facts, name, var):
    c = confirm(app, index, facts, name)
    assert kind(c, var) == "unclassified"
    assert effect(c, var).status == "uncertain"
    assert any(r.startswith(f"unclassified variable(s) {var}") for r in c.reasons), c.reasons
    assert c.verdict == "uncertain", c.reasons


def test_skel3_the_forms_resolve_for_the_lint(index):
    """compose/check.py cites a form only when it names something in the code (``TAG-CODE-UNKNOWN`` otherwise)."""
    from deixon_engine.skeleton import tagged_forms
    good = [f"{P}.Registry._d:iter", f"{P}.Registry.count:tmp", f"{P}.patch.q._put", f"{P}.unpatch.q._old",
            "threading.Timer.cancel", f"{P}.Registry.sweep_snapshot.keys:iter",
            f"{P}.forget.q._tag"]                             # named only by delattr (a reset_tasks)
    bad = [f"{P}.Registry._nope:iter", f"{P}.patch.q._nope", "threading.Timer.nope", "threading.nope.start",
           f"{P}.nope.q._put", f"{P}.Registry._d"]           # the last is an ordinary reference, not a form
    assert [r for r in good if not tagged_forms.resolves(index, r)] == []
    assert [r for r in bad if tagged_forms.resolves(index, r)] == []


def test_skel3_the_skeleton_emits_pre_tagged_variables(index):
    from deixon_engine.skeleton import tagged_forms
    chosen = [f"{P}.Registry.sweep", f"{P}.Registry.add", f"{P}.Registry.bump", f"{P}.Registry.schedule"]
    declared = {f"{P}.Registry._d": "racing", f"{P}.Registry.count": "racing"}
    got = tagged_forms.tagged_variables(index, chosen, declared, {"d"})
    tags = {n: [ln for ln in c.split("\n") if ln.startswith("@code ")] for n, c in got}
    assert tags == {"count_tmp": [f"@code {P}.Registry.count:tmp"],
                    "d_iter": [f"@code {P}.Registry._d:iter"],
                    "timer_life": ["@code threading.Timer.start threading.Timer.cancel"]}, tags
    # each emitted tag is one the lint accepts
    assert all(tagged_forms.resolves(index, r) for t in tags.values() for r in t[0].split()[1:])
    # nothing for state the slice does not declare
    assert [n for n, _ in tagged_forms.tagged_variables(index, chosen, {}, set())] == ["timer_life"]


def test_skel3_the_skeleton_offers_the_forms_as_candidates_without_declaring_them(index, facts):
    """The skeleton names each form as a candidate in its header; it declares none, so the relevance cap and the
    declared set (items 1-2) are unchanged, and no tag reader takes the line for a tag."""
    from deixon_engine.skeleton.tla import generate
    from deixon_engine.tla.text import read_module
    sk = generate(index, ("skelapp",), functions=[f"{P}.Registry.sweep", f"{P}.Registry.add", f"{P}.Registry.bump",
                                               f"{P}.Registry.schedule"], module="Cand", facts=facts)
    cand = [ln for ln in sk.text.splitlines() if ln.startswith("\\* candidate variable:")]
    assert any(f"`@code {P}.Registry._d:iter`" in ln for ln in cand), cand
    assert any("`@code threading.Timer.start threading.Timer.cancel`" in ln for ln in cand), cand
    mod = read_module(sk.text)
    assert not any(v.endswith(("_iter", "_tmp", "_life")) for v in mod.variables), mod.variables
    assert not any(":iter" in r or ":tmp" in r for _, t in mod.declaration_tags.values() for r in t.code)


def test_skel3_the_reported_untyped_write_does_not_depend_on_the_hash_seed(app, tmp_path):
    """``_untyped_writes`` took the first loose write in set order (``{t} | callees(t)``): touch_a or touch_b by
    PYTHONHASHSEED, and the reason text enters the confirmation id (Leases)."""
    script = tmp_path / "loose.py"
    script.write_text(
        "import json, sys\n"
        "from deixon_engine.checker.tlc import run_tlc\n"
        "from deixon_engine.confirm import confirm_counterexample\n"
        "from deixon_engine.index.python import build_index\n"
        "root = sys.argv[1]; d = root + '/skelapp/.deixon/'\n"
        "run = run_tlc(d + 'Loose.tla', d + 'Loose.cfg')\n"
        "c = confirm_counterexample(build_index(root), run, d + 'Loose.tla', d + 'Loose.cfg', runtime='cpython-gil',"
        " library=[])\n"
        "e = [x for x in c.effects if x.detail.get('variable') == 'v'][0]\n"
        "print(json.dumps([c.id, e.status, e.reason]))\n")
    seen = set()
    for seed in range(8):
        env = dict(os.environ, PYTHONHASHSEED=str(seed),
                   PYTHONPATH=os.pathsep.join(sys.path))
        out = subprocess.run([sys.executable, str(script), str(app)], capture_output=True, text=True, env=env,
                             timeout=300)
        assert out.returncode == 0, out.stderr[-2000:]
        cid, status, reason = json.loads(out.stdout.strip().splitlines()[-1])
        assert status == "uncertain" and "touch_a" in reason, reason
        seen.add(cid)
    assert len(seen) == 1, seen
