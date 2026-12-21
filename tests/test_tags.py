"""@code and @bound read as tags only, for every reader of spec comments (TLA+, Alloy, coverage)."""
import os
import subprocess
import sys
from pathlib import Path

from deixon_engine.trace.tags import parse_tags


def test_alloy_comment_tag_stops_at_prose():
    t = parse_tags("-- @origin generated  @code shop.payments.refund_order  (reads one row per order)")
    assert t.code == ["shop.payments.refund_order"] and t.origin == "generated"


def test_a_tag_mentioned_mid_sentence_is_not_a_tag():
    assert parse_tags("// the old @code tag was removed").code == []
    assert parse_tags("\\* declares it with @bound.").bound == []


def test_tags_that_lead_their_line_still_parse():
    t = parse_tags("\\* @bound MaxQ q r\n\\* @code a.b.C.f sql:orders.status")
    assert t.bound == [("MaxQ", ["q", "r"])] and t.code == ["a.b.C.f", "sql:orders.status"]
    assert parse_tags("(* @code kazoo.client.KazooClient._call *)").code == ["kazoo.client.KazooClient._call"]


def test_actor_tag_parses_who_per_word():
    t = parse_tags("\\* @actor client")
    assert t.actor == ["client"]
    assert parse_tags("see the old @actor client here").actor == []


def test_merged_keeps_every_field_in_its_place():
    from deixon_engine.trace.tags import Tags
    a = Tags(req=["R1"], actor=["client"], carried_from=["x"], grounded=["I:op"])
    b = Tags(req=["R2"], actor=["timer"], unclassifiable=["why"])
    m = a.merged(b)
    assert m.req == ["R1", "R2"] and m.actor == ["client", "timer"]
    assert m.carried_from == ["x"] and m.grounded == ["I:op"] and m.unclassifiable == ["why"]


def test_assume_tag_parses_callee_spec_and_anchor():
    t = parse_tags("\\* @assume pkg.Mod.f: Billing_Iface @ pkg/mod.py: def f within pkg.Mod.f")
    [a] = t.assume
    assert a.callee == "pkg.Mod.f" and a.spec == "Billing_Iface" and a.error is None
    assert a.at.file == "pkg/mod.py" and a.at.fragment == "def f" and a.at.within == "pkg.Mod.f"
    assert not t.empty()
    # prose mentioning the tag names nothing, and a tag with no anchor separator is an error the lint reports
    assert parse_tags("the old @assume tag").assume == []
    [bad] = parse_tags("\\* @assume pkg.Mod.f: Billing_Iface").assume
    assert bad.error and "expected '@assume" in bad.error
    from deixon_engine.trace.tags import Tags
    m = Tags(assume=[a]).merged(Tags())
    assert m.assume == [a]


# ---------------------------------------------------------------- rule 12: mutation replay

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()

MUTATIONS = {
    "assume-tag-dropped": (
        "trace/tags.py",
        '                t.assume.append(parse_assume(full[len("@assume"):].strip()))\n',
        '                pass  # mutation: @assume tags are dropped instead of parsed\n',
        "test_assume_tag_parses_callee_spec_and_anchor",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"assume-tag-dropped"}
    assert len(MUTATIONS) == 1
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        source = (ROOT / "src" / "deixon_engine" / rel).read_text(encoding="utf-8")
        assert source.count(old) == 1, f"{name}: anchor matches {source.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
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
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = f"{mutant}:{ROOT / 'shims' / 'python'}"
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
    """Each row fails its named test; an unpatched copy passes it."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _mutant(tmp_path / "control", {})
    for control_name in sorted({row[3] for row in MUTATIONS.values()}):
        healthy = _pytest(control_name, control)
        print(f"\n[mutation] control -> {control_name}: {_summary(healthy.stdout)}")
        assert healthy.returncode == 0, (
            f"the harness fails the control without any mutation: {_summary(healthy.stdout)}\n"
            f"{healthy.stdout[-3000:]}\n{healthy.stderr[-2000:]}")
    assert survived == [], survived
