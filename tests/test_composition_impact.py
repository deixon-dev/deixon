"""Composition impact: which composition specs a code change reaches and whether their check changed.

The fixtures are the repository's own composition and counterapp cases. ``MUTATIONS`` at the bottom
replays a break of each main gate through a copy of the engine.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from deixon_engine.errors import Refusal
from deixon_engine.guard import composition_impact as ci

FIX = Path(__file__).resolve().parent / "fixtures"
HERE = Path(__file__).resolve()
ROOT = HERE.parents[1]


def _git(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise AssertionError(r.stderr)
    return r.stdout.strip()


def _init_commit(repo: Path, message: str) -> str:
    if not (repo / ".git").exists():
        _git(repo, "init", "-q")
        _git(repo, "config", "user.email", "t@t")
        _git(repo, "config", "user.name", "t")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", message)
    return _git(repo, "rev-parse", "HEAD")


def _counterapp_repo(tmp_path: Path) -> tuple[Path, str, str]:
    repo = tmp_path / "counterapp"
    shutil.copytree(FIX / "defects_compose" / "counterapp", repo)
    base = _init_commit(repo, "base")
    code = repo / "counterapp" / "counter.py"
    code.write_text(code.read_text().replace("self.val = v + 1", "self.val = v + 2"))
    head = _init_commit(repo, "change counter")
    return repo, base, head


def _shop_repo(tmp_path: Path) -> tuple[Path, str, str]:
    repo = tmp_path / "shop"
    shutil.copytree(FIX / "composition", repo)
    shutil.copyfile(FIX / "registry" / "two-repo" / "payments" / "payments.py",
                    repo / "payments" / "payments.py")
    shutil.copyfile(FIX / "registry" / "two-repo" / "orders" / "orders.py",
                    repo / "orders" / "orders.py")
    iface = repo / ".deixon" / "interfaces" / "payments" / "Payments_Iface.tla"
    old = "PCharge(o) == /\\ o \\in checked\n"
    fixed = old + '              /\\ status[o] = "reserved"\n'
    iface.write_text(iface.read_text().replace(old, fixed, 1))
    base = _init_commit(repo, "fixed interface")
    iface.write_text(iface.read_text().replace(fixed, old, 1))
    pay = repo / "payments" / "payments.py"
    pay.write_text(pay.read_text().replace('return ("charge", order_id)', 'return ("paid", order_id)'))
    orders = repo / "orders" / "orders.py"
    orders.write_text(orders.read_text().replace('return ("cancel", order_id)', 'return ("cancelled", order_id)'))
    head = _init_commit(repo, "revert the check and change the code")
    return repo, base, head


def test_discovery_is_composition_specs_only(tmp_path, monkeypatch):
    monkeypatch.setattr(ci, "_toolchain_problem", lambda: "TLC unavailable: test control")
    repo = tmp_path / "composition"
    shutil.copytree(FIX / "composition", repo)
    sha = _init_commit(repo, "fixture")
    out = ci.composition_impact(repo, sha, sha, ".")
    assert [d["spec"] for d in out["discovered"]] == ["system/ShopSystem.tla"]
    assert out["discovered"][0]["instances"] == {"O": "Orders_Iface", "P": "Payments_Iface"}
    assert out["compositions"] == []


def test_code_change_maps_through_declared_links_to_composition(tmp_path, monkeypatch):
    monkeypatch.setattr(ci, "_toolchain_problem", lambda: "TLC unavailable: test control")
    repo, base, head = _counterapp_repo(tmp_path)
    out = ci.composition_impact(repo, base, head, "counterapp")
    assert [f["name"] for f in out["changed"]["functions"]] == ["counterapp.counter.Counter.incr"]
    assert [d["spec"] for d in out["discovered"]] == [".deixon/compositions/Counting.tla"]
    [comp] = out["compositions"]
    assert comp["spec"] == ".deixon/compositions/Counting.tla"
    assert comp["own_text_changed"] is False
    [link] = comp["links"]
    assert link["changed"]["name"] == "counterapp.counter.Counter.incr"
    assert link["module_spec"] == {
        "path": "counterapp/.deixon/Counter.tla", "definition": "Incr",
        "tag": "@code", "ref": "Counter.incr"}
    assert link["interface"]["path"] == ".deixon/interfaces/counterapp/Counter_Iface.tla"
    assert link["interface"]["module"] == "Counter_Iface"
    assert link["composition"] == {
        "spec": ".deixon/compositions/Counting.tla", "cfg": ".deixon/compositions/Counting.cfg",
        "alias": "C", "instance": "Counter_Iface"}
    assert comp["check"]["base"]["state"] == "not modelled"
    assert comp["check"]["head"]["state"] == "not modelled"
    assert any("Counter.incr" in line and "Counting.tla" in line for line in comp["lines"])


def test_at_tag_cites_changed_code(tmp_path, monkeypatch):
    monkeypatch.setattr(ci, "_toolchain_problem", lambda: "TLC unavailable: test control")
    repo = tmp_path / "counterapp"
    shutil.copytree(FIX / "defects_compose" / "counterapp", repo)
    spec = repo / "counterapp" / ".deixon" / "Counter.tla"
    spec.write_text(spec.read_text().replace(
        "\\* @code Counter.incr\nIncr(t) ==",
        "\\* @at counterapp/counter.py: v = self.val within Counter.incr\nIncr(t) ==", 1))
    base = _init_commit(repo, "base with an @at tag")
    code = repo / "counterapp" / "counter.py"
    code.write_text(code.read_text().replace("self.val = v + 1", "self.val = v + 2"))
    head = _init_commit(repo, "change counter")
    out = ci.composition_impact(repo, base, head, "counterapp")
    [comp] = out["compositions"]
    [link] = comp["links"]
    assert link["module_spec"]["tag"] == "@at"
    assert link["module_spec"]["ref"] == "counterapp/counter.py: v = self.val"
    assert link["changed"]["name"] == "counterapp.counter.Counter.incr"


def test_comparison_labels():
    clean = {"state": "checked", "outcome": "clean"}
    violated = {"state": "checked", "outcome": "violated", "violated": "P"}
    deadlock = {"state": "checked", "outcome": "deadlock"}
    not_modelled = {"state": "not modelled", "reason": "no cfg"}
    timeout = {"state": "checked", "outcome": "timeout", "detail": "stopped"}
    assert ci._comparison(clean, violated)[0] == "held before, fails now"
    assert ci._comparison(violated, clean)[0] == "restores"
    assert ci._comparison(deadlock, clean)[0] == "restores"
    assert ci._comparison(clean, clean)[0] == "unchanged"
    assert ci._comparison(violated, violated)[0] == "unchanged"
    assert ci._comparison(clean, not_modelled)[0] == "not modelled"
    assert ci._comparison(not_modelled, clean)[0] == "not modelled"
    assert ci._comparison(clean, timeout)[0] == "not modelled"


def test_not_modelled_when_tlc_cannot_run(tmp_path, monkeypatch):
    monkeypatch.setattr(ci, "_toolchain_problem", lambda: "TLC unavailable: test control")
    repo, base, head = _counterapp_repo(tmp_path)
    out = ci.composition_impact(repo, base, head, "counterapp")
    [comp] = out["compositions"]
    assert comp["comparison"] == "not modelled"
    assert "TLC unavailable" in comp["comparison_detail"]
    assert comp["check"]["base"]["reason"] == "TLC unavailable: test control"
    assert comp["check"]["head"]["reason"] == "TLC unavailable: test control"
    assert any("not modelled" in line and "TLC unavailable" in line for line in comp["lines"])


def test_missing_cfg_is_not_modelled_not_passed(tmp_path, monkeypatch):
    monkeypatch.setattr(ci, "_toolchain_problem", lambda: None)
    repo = tmp_path / "counterapp"
    shutil.copytree(FIX / "defects_compose" / "counterapp", repo)
    (repo / ".deixon" / "compositions" / "Counting.cfg").unlink()
    base = _init_commit(repo, "base")
    code = repo / "counterapp" / "counter.py"
    code.write_text(code.read_text().replace("self.val = v + 1", "self.val = v + 2"))
    head = _init_commit(repo, "change counter")
    out = ci.composition_impact(repo, base, head, "counterapp")
    [comp] = out["compositions"]
    assert comp["comparison"] == "not modelled"
    assert comp["check"]["base"]["state"] == "not modelled"
    assert "cfg is missing" in comp["check"]["base"]["reason"]


def test_own_text_change_marks_composition_affected(tmp_path, monkeypatch):
    monkeypatch.setattr(ci, "_toolchain_problem", lambda: "TLC unavailable: test control")
    repo = tmp_path / "composition"
    shutil.copytree(FIX / "composition", repo)
    base = _init_commit(repo, "base")
    spec = repo / "system" / "ShopSystem.tla"
    spec.write_text(spec.read_text() + "\\* a note for the next reader\n")
    head = _init_commit(repo, "edit composition")
    out = ci.composition_impact(repo, base, head, ".")
    [comp] = out["compositions"]
    assert comp["spec"] == "system/ShopSystem.tla"
    assert comp["own_text_changed"] is True
    assert comp["text"] == {"spec_changed": True, "cfg_changed": False, "files": ["spec"]}
    assert comp["links"] == []
    assert any("own text changed yes" in line for line in comp["lines"])


def test_worked_example_held_before_fails_now_on_fixtures(tmp_path):
    repo, base, head = _shop_repo(tmp_path)
    out = ci.composition_impact(repo, base, head, ".", timeout=120)
    [comp] = out["compositions"]
    assert comp["spec"] == "system/ShopSystem.tla"
    assert comp["own_text_changed"] is False
    assert comp["comparison"] == "held before, fails now"
    assert comp["check"]["base"]["state"] == "checked" and comp["check"]["base"]["outcome"] == "clean"
    assert comp["check"]["head"]["state"] == "checked" and comp["check"]["head"]["outcome"] == "violated"
    assert comp["check"]["head"]["violated"] == "CancelledNeverCharged"
    assert any(link["interface"]["module"] == "Payments_Iface"
               and link["composition"]["instance"] == "Payments_Iface" for link in comp["links"])
    assert any("held before, fails now" in line and "ShopSystem.tla" in line for line in out["lines"])


def test_composition_owed_without_covering_spec(tmp_path):
    repo = tmp_path / "multi"
    shutil.copytree(FIX / "slices" / "multi", repo)
    base = _init_commit(repo, "base")
    ledger = repo / "store" / "ledger.py"
    ledger.write_text(ledger.read_text().replace("self.total = v + n", "self.total = v + n + 1"))
    head = _init_commit(repo, "change ledger")
    out = ci.composition_impact(repo, base, head, ".")
    assert out["compositions"] == []
    [owed] = out["owed"]
    assert owed["modules"] == ["store", "worker"]
    assert owed["needs_composition"] is True
    assert "store.ledger.Ledger.add" in owed["touched_by"]
    assert "without a composition spec covering" in owed["reason"]
    assert any(line.startswith("owed:") and "store" in line and "worker" in line for line in out["lines"])


def test_composition_covering_the_slice_is_not_owed(tmp_path, monkeypatch):
    monkeypatch.setattr(ci, "_toolchain_problem", lambda: "TLC unavailable: test control")
    repo = tmp_path / "multi"
    shutil.copytree(FIX / "slices" / "multi", repo)
    ifaces = repo / ".deixon" / "interfaces"
    for bundle in ("store", "worker"):
        d = ifaces / bundle
        d.mkdir(parents=True)
        (d / f"{bundle.capitalize()}_Iface.tla").write_text(
            f"---- MODULE {bundle.capitalize()}_Iface ----\nVARIABLES x\n====\n")
    comp = repo / ".deixon" / "compositions"
    comp.mkdir(parents=True)
    (comp / "System.tla").write_text(
        "---- MODULE System ----\nS == INSTANCE Store_Iface\nW == INSTANCE Worker_Iface\n====\n")
    (comp / "System.cfg").write_text("SPECIFICATION S\n")
    base = _init_commit(repo, "base")
    ledger = repo / "store" / "ledger.py"
    ledger.write_text(ledger.read_text().replace("self.total = v + n", "self.total = v + n + 1"))
    head = _init_commit(repo, "change ledger")
    out = ci.composition_impact(repo, base, head, ".")
    assert [d["spec"] for d in out["discovered"]] == [".deixon/compositions/System.tla"]
    assert out["owed"] == []


def test_output_is_sorted_capped_and_deterministic(tmp_path, monkeypatch):
    monkeypatch.setattr(ci, "_toolchain_problem", lambda: "TLC unavailable: test control")
    monkeypatch.setattr(ci, "MAX_ITEMS", 1)
    monkeypatch.setattr(ci, "MAX_LINKS", 1)
    monkeypatch.setattr(ci, "MAX_LINES", 2)
    repo, base, head = _shop_repo(tmp_path)
    first = ci.composition_impact(repo, base, head, ".")
    second = ci.composition_impact(repo, base, head, ".")
    assert first == second
    assert len(first["changed"]["functions"]) == 1
    assert first["truncated"]["changed_functions"] == 1
    [comp] = first["compositions"]
    assert len(comp["links"]) == 1 and first["truncated"][f"links:{comp['spec']}"] > 0
    assert first["changed"]["functions"] == sorted(
        first["changed"]["functions"], key=lambda e: (e["name"], e["file"]))
    assert len(first["lines"]) == 2 and first["truncated"]["lines"] > 0


def test_bad_revision_is_refused(tmp_path):
    repo = tmp_path / "composition"
    shutil.copytree(FIX / "composition", repo)
    _init_commit(repo, "fixture")
    with pytest.raises(Refusal):
        ci.composition_impact(repo, "NO_SUCH_REVISION", "HEAD", ".")


# ------------------------------------------------------------------ the replay rows

#: (module path under deixon_engine, exact old text, replacement, test that must fail).
MUTATIONS = {
    "instance_hop_dropped": (
        "guard/composition_impact.py",
        "                if inst != interface_name:\n                    continue\n",
        "                if True:  # mutation: instance hop dropped\n                    continue\n",
        "test_code_change_maps_through_declared_links_to_composition",
    ),
    "not_modelled_becomes_unchanged": (
        "guard/composition_impact.py",
        '    if base_res.get("state") != "checked" or head_res.get("state") != "checked":\n'
        '        return "not modelled", _not_modelled_reason(base_res, head_res)\n',
        '    if base_res.get("state") != "checked" or head_res.get("state") != "checked":\n'
        '        return "unchanged", "silently treated an unchecked composition as unchanged"\n',
        "test_not_modelled_when_tlc_cannot_run",
    ),
    "held_before_fails_now_dropped": (
        "guard/composition_impact.py",
        '    if bo == "clean" and ho in FAILED_OUTCOMES:\n',
        "    if False:  # mutation: held-before-fails-now dropped\n",
        "test_comparison_labels",
    ),
    "own_text_change_ignored": (
        "guard/composition_impact.py",
        "            own_changed = spec_changed or cfg_changed\n",
        "            own_changed = False  # mutation: own text change ignored\n",
        "test_own_text_change_marks_composition_affected",
    ),
    "owed_dropped": (
        "guard/composition_impact.py",
        '        if not proposal.get("needs_composition"):\n',
        '        if True:  # mutation: composition owed dropped\n',
        "test_composition_owed_without_covering_spec",
    ),
}


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: {old!r}"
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


def _pytest(test_name: str, mutant: Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(HERE), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def test_mutations_replay(tmp_path):
    survived = []
    for name, (rel, old, new, test_name) in sorted(MUTATIONS.items()):
        source = (ROOT / "src" / "deixon_engine" / rel).read_text()
        assert source.count(old) == 1, f"stale mutation anchor in {rel}: {old!r}"
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest("test_comparison_labels", _mutant(tmp_path / "control", {}))
    assert control.returncode == 0, (
        f"the harness fails the control without a mutation: {_summary(control.stdout)}"
        f"\n{control.stdout[-3000:]}")
    assert survived == [], survived
