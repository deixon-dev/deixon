"""The dxfacts contract (``facts/contract.py``) round-trips the inputs ``propose_slices`` takes, and refuses what
it does not know."""
import dataclasses
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from deixon_engine.facts.contract import (_CLASSES, ContractError, Inputs, dump, dumps, from_python, load,
                                             loads)
from deixon_engine.index.concurrency import LoopCandidate
from deixon_engine.index.python import build_index
from deixon_engine.survey.slices import propose_slices

FIX = Path(__file__).parent / "fixtures"
TREES = [FIX / "concurrency" / "registration", FIX / "concurrency" / "start_join", FIX / "concurrency" / "basic"]   # basic: locks, asyncio


@pytest.fixture(scope="module", params=TREES, ids=lambda p: p.name)
def inputs(request):
    return from_python(build_index(str(request.param)))


def test_round_trip_gives_equal_objects(inputs):
    back = loads(dumps(inputs))
    assert back.index == inputs.index
    assert back.facts == inputs.facts
    assert back.facts.functions == inputs.facts.functions
    assert back.patterns == inputs.patterns and back.census_risk == inputs.census_risk
    assert back.facts._derived == inputs.facts._derived
    assert dumps(back) == dumps(inputs)                      # deterministic, and stable over a second trip


def test_round_trip_gives_the_same_proposals(inputs):
    def run(i):
        d = propose_slices(i.index, facts=i.facts, patterns=lambda ix: i.patterns, census_risk=i.census_risk,
                           root=inputs.index.root, history_root=None).to_dict()
        d.get("sources", {}).pop("seconds", None)
        d.pop("seconds", None)
        return json.dumps(d, sort_keys=True, default=str)
    assert run(loads(dumps(inputs))) == run(inputs)


def test_candidate_subclasses_survive():
    from deixon_engine.index.concurrency import Access, ConcurrencyFacts
    a = Access("m.C.x", "write", "m.C.f", "m.py", 3, [], "attribute", context="caller")
    lc = LoopCandidate("m.C.x", "cross-context", ["caller"], [[a, a]], [a], [], [], "unknown", "", False,
                       project_loop="loop:m.L")
    facts = ConcurrencyFacts("/r", None, "py", "none", [], [lc], [], {}, 0, 0.0, [], loop_candidates=[lc])
    ix = build_index(str(TREES[0]))
    back = load(json.loads(json.dumps(dump(Inputs("python", ix, facts)))))
    assert type(back.facts.candidates[0]) is LoopCandidate and back.facts.loop_candidates == [lc]


def test_every_field_of_every_contract_type_is_written(inputs):
    seen: dict[str, set] = {}

    def walk(v):
        if isinstance(v, dict):
            if "__t" in v:
                seen.setdefault(v["__t"], set()).update(k for k in v if k != "__t")
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(dump(inputs))
    for name, keys in seen.items():
        want = {f.name for f in dataclasses.fields(_CLASSES[name]) if f.compare or not f.name.startswith("_")}
        assert keys == want, name


@pytest.mark.parametrize("change, msg", [
    (lambda d: d.update(dxfacts=2), "version"),
    (lambda d: d.update(language="cobol"), "language"),
    (lambda d: d["facts"].update({"__t": "Popen"}), "unknown type"),
    (lambda d: d["facts"].update(surprise=1), "unknown fields"),
    (lambda d: d["extras"].update(_engine={}), "unknown extra"),
])
def test_refuses_what_it_does_not_know(inputs, change, msg):
    d = json.loads(dumps(inputs))
    change(d)
    with pytest.raises(ContractError, match=msg):
        load(d)


def test_access_direction_is_written_and_read_back_as_its_hand_written_row():
    """The dxfacts codec keeps each Access row's direction polar: ``read`` stays read and ``write`` stays
    write through dump and load, so a flipped direction cannot turn a read/write pair into its mirror."""
    from deixon_engine.index.concurrency import Access, ConcurrencyFacts, LoopCandidate
    read = Access("m.C.x", "read", "m.C.g", "m.py", 5, [], "attribute", context="caller")
    write = Access("m.C.x", "write", "m.C.f", "m.py", 3, [], "attribute", context="caller")
    lc = LoopCandidate("m.C.x", "cross-context", ["caller"], [[read, write]], [read, write], [],
                       [], "unknown", "", False, project_loop="loop:m.L")
    facts = ConcurrencyFacts("/r", None, "py", "none", [], [lc], [], {}, 0, 0.0, [], loop_candidates=[lc])
    ix = build_index(str(TREES[0]))
    doc = json.loads(json.dumps(dump(Inputs("python", ix, facts))))
    expected = [("m.C.x", "read", "m.C.g", 5), ("m.C.x", "write", "m.C.f", 3)]
    got = [(a["state"], a["rw"], a["function"], a["line"])
           for a in doc["facts"]["loop_candidates"][0]["accesses"]]
    assert got == expected, got
    assert [(p[0]["rw"], p[1]["rw"]) for p in doc["facts"]["loop_candidates"][0]["pairs"]] == [("read", "write")]
    back = load(doc)
    assert [(a.state, a.rw, a.function, a.line)
            for a in back.facts.loop_candidates[0].accesses] == expected


ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()

#: Rule 12's replay: (file under the engine package, exact old text, replacement, named test that must fail).
#: Flipping ``Access.rw`` in the encoder makes every written access row change direction, which the hand-written
#: row in the named test catches.
MUTATIONS = {
    "access-direction-flipped": (
        "facts/contract.py",
        "                d[f.name] = _enc(getattr(v, f.name))\n",
        "                field_value = getattr(v, f.name)\n"
        "                if name == \"Access\" and f.name == \"rw\":\n"
        "                    field_value = {\"read\": \"write\", \"write\": \"read\"}.get(field_value, field_value)\n"
        "                d[f.name] = _enc(field_value)  # mutation: the access direction is flipped\n",
        "test_access_direction_is_written_and_read_back_as_its_hand_written_row",
    ),
}


def test_mutations_are_one_row_with_a_unique_anchor_and_a_named_test():
    assert set(MUTATIONS) == {"access-direction-flipped"}
    assert len(MUTATIONS) == 1
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        source = (ROOT / "src" / "deixon_engine" / rel).read_text(encoding="utf-8")
        assert source.count(old) == 1, f"{name}: anchor matches {source.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file(s), which are real patched copies."""
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times: {old!r}"
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir()
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    """A whole engine under ``dest``, symlinked to the worktree's with only ``patches`` differing."""
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    """One test of ``path``, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """The row flips the written access direction and fails its test; an unpatched copy passes the control."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control_name = next(iter(MUTATIONS.values()))[3]
    control = _pytest(control_name, _mutant(tmp_path / "control", {}))
    print(f"\n[mutation] control -> {control_name}: {_summary(control.stdout)}")
    assert control.returncode == 0, (
        f"the harness fails the control without any mutation: {_summary(control.stdout)}\n"
        f"{control.stdout[-3000:]}\n{control.stderr[-2000:]}")
    assert survived == [], survived
