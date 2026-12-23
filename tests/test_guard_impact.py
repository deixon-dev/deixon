"""Coverage and declared-link impact of a base..head change (deixon_engine.guard.impact).

The fixtures are real git repositories built in ``tmp_path``: one compact package with a guarded
state, a spec, a curated golden property, an exported function and a published interface; and a
copy of ``tests/fixtures/shop`` for the multi-bundle slice and companion-group links.

``MUTATIONS`` at the end is the executable break-verification list: each row patches one anchor
in the module's source (which must match exactly once), checks the probe passes on the shipped
source and fails with an ``AssertionError`` on the patched source.
"""

from __future__ import annotations

import importlib.util
import itertools
import json
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import pytest

from deixon_engine.guard.impact import impact

ROOT = Path(__file__).resolve().parents[1]
SHOP = ROOT / "tests" / "fixtures" / "shop"
MODULE = "deixon_engine.guard.impact"
_SERIAL = itertools.count()


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


BASE_CODE = """\
import threading
import app.helper as helper


class Counter:
    def __init__(self):
        self.val = 0
        self._t = threading.Thread(target=self.incr)
        self._u = threading.Thread(target=self.incr)

    def start(self):
        self._t.start()
        self._u.start()

    def incr(self):
        helper.note(self.val)
        v = self.val
        self.val = v + 1

    def reset(self):
        self.val = 0


def drive(c: Counter):
    c.incr()
    return helper.note
"""

HEAD_CODE = BASE_CODE.replace("self.val = v + 1", "self.val = v + 2") + (
    "\n\ndef orphan(x):\n    return x * 3\n"
    "\n\ndef orphan_two(x):\n    return x - 1\n"
)

SPEC = """\
---------------------------- MODULE Counter ----------------------------
EXTENDS Naturals
VARIABLES val
\\* @code Counter.val
Init == val = 0
\\* @code Counter.incr
Act == val' = 0
====
"""

IFACE = """\
---------------------------- MODULE Iface ----------------------------
EXTENDS Naturals
VARIABLES val
\\* @code Counter.incr
Go == val' = 0
====
"""

STORE = {"version": 1, "properties": [{
    "id": "Counter.tla", "spec": "Counter.tla", "cfg": "Counter.cfg", "lang": "tla",
    "verdict_at_approve": "holds", "claim": "the counter stays at zero"}], "slices": {}}


@pytest.fixture
def counter_repo(tmp_path: Path) -> dict:
    repo = tmp_path / "repo"
    (repo / "pkg" / "app").mkdir(parents=True)
    (repo / "pkg" / ".deixon").mkdir(parents=True)
    (repo / ".deixon" / "interfaces" / "app").mkdir(parents=True)
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "app" / "__init__.py").write_text("")
    (repo / "pkg" / "app" / "counter.py").write_text(BASE_CODE)
    (repo / "pkg" / "app" / "helper.py").write_text("def note(v):\n    return v\n")
    (repo / "pkg" / ".deixon" / "Counter.tla").write_text(SPEC)
    (repo / "pkg" / ".deixon" / "Counter.cfg").write_text("SPECIFICATION Spec\n")
    (repo / ".deixon" / "interfaces" / "app" / "Iface.tla").write_text(IFACE)
    (repo / ".deixon" / "interfaces" / "app" / "interface.json").write_text(json.dumps({
        "bundle": "app", "module": "Iface", "version": "v1", "partial": True,
        "operations": ["app.counter.Counter.incr"], "unmodelled": [],
        "clients": {"client.lib": "v1"}}))
    (repo / "store.json").write_text(json.dumps(STORE))
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    (repo / "pkg" / "app" / "counter.py").write_text(HEAD_CODE)
    _git(repo, "commit", "-qam", "head")
    return {"repo": str(repo), "base": "HEAD~1", "head": "HEAD", "pkg": "pkg",
            "store": str(repo / "store.json"), "root": repo}


def _shop_repo(tmp_path: Path) -> dict:
    repo = tmp_path / "shop-repo"
    shutil.copytree(SHOP, repo)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    service = repo / "shop" / "inventory" / "service.py"
    text = service.read_text().replace("self.reserved += qty", "self.reserved += qty + 0")
    text += "\n\ndef audit(sku):\n    return sku\n"
    service.write_text(text)
    _git(repo, "commit", "-qam", "head")
    return {"repo": str(repo), "base": "HEAD~1", "head": "HEAD", "pkg": "."}


def test_coverage_reports_changed_functions_and_uncovered_absence(counter_repo):
    out = impact(counter_repo["repo"], counter_repo["base"], counter_repo["head"],
                 counter_repo["pkg"], store=counter_repo["store"])
    changes = {c["function"]: c["change"] for c in out["coverage"]["changed_functions"]}
    assert changes["app.counter.Counter.incr"] == "changed"
    assert changes["app.counter.orphan"] == "added"
    assert changes["app.counter.orphan_two"] == "added"
    assert "changed function app.counter.orphan is in no candidate slice" in out["coverage"]["uncovered"]
    assert "changed function app.counter.orphan_two is in no candidate slice" in out["coverage"]["uncovered"]
    assert len(out["coverage"]["candidate_slices"]) == 1
    assert "app.counter.Counter.incr" in out["coverage"]["candidate_slices"][0]["changed_functions"]


def test_every_impact_line_names_its_link(counter_repo):
    out = impact(counter_repo["repo"], counter_repo["base"], counter_repo["head"],
                 counter_repo["pkg"], store=counter_repo["store"])
    lines = out["impact"]["lines"]
    assert lines, "expected impact lines for the changed slice"
    assert all("(link: " in line for line in lines)
    joined = "\n".join(lines)
    assert "state app.counter.Counter.val is read by app.counter.Counter.incr" in joined
    assert "function app.counter.Counter.incr is called directly by app.counter.drive" in joined
    assert "binds state app.counter.Counter.val via @code Counter.val" in joined
    assert "binds function app.counter.Counter.incr via @code Counter.incr" in joined
    assert "curated property Counter.tla:Counter.cfg rests on state" in joined
    assert "curated property Counter.tla:Counter.cfg rests on function" in joined
    assert "bound by published interface app" in joined
    assert "has dependant client.lib pinning v1" in joined
    assert out["impact"]["unavailable"] == []


def test_output_is_deterministic_sorted_and_free_of_temp_paths(counter_repo):
    first = impact(counter_repo["repo"], counter_repo["base"], counter_repo["head"],
                   counter_repo["pkg"], store=counter_repo["store"])
    second = impact(counter_repo["repo"], counter_repo["base"], counter_repo["head"],
                    counter_repo["pkg"], store=counter_repo["store"])
    assert first == second
    assert first["impact"]["lines"] == sorted(first["impact"]["lines"])
    assert first["coverage"]["uncovered"] == sorted(first["coverage"]["uncovered"])
    for row in first["impact"]["slices"]:
        assert row["lines"] == sorted(row["lines"])
    assert str(counter_repo["root"]) not in json.dumps(first)


def test_lists_are_capped_with_a_more_marker(counter_repo):
    out = impact(counter_repo["repo"], counter_repo["base"], counter_repo["head"],
                 counter_repo["pkg"], store=counter_repo["store"], cap=1)
    assert len(out["impact"]["lines"]) == 2
    assert out["impact"]["lines"][-1].startswith("(") and out["impact"]["lines"][-1].endswith(" more)")
    assert len(out["coverage"]["uncovered"]) == 2
    assert out["coverage"]["uncovered"][-1].startswith("(") and \
        out["coverage"]["uncovered"][-1].endswith(" more)")
    for row in out["impact"]["slices"]:
        assert len(row["lines"]) == 2
        assert row["lines"][-1].startswith("(") and row["lines"][-1].endswith(" more)")


def test_links_that_cannot_be_computed_are_named(counter_repo, tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    out = impact(counter_repo["repo"], counter_repo["base"], counter_repo["head"],
                 counter_repo["pkg"], store=bad)
    assert any("curated golden properties: store could not be read" in u
               for u in out["unavailable"]), out["unavailable"]

    missing = tmp_path / "missing.json"
    missing.write_text(json.dumps({"version": 1, "properties": [{
        "id": "Absent.tla", "spec": "Absent.tla", "cfg": "Absent.cfg", "lang": "tla"}],
        "slices": {}}))
    out2 = impact(counter_repo["repo"], counter_repo["base"], counter_repo["head"],
                  counter_repo["pkg"], store=missing)
    assert any("spec file Absent.tla is not in the head tree" in u for u in out2["unavailable"]), \
        out2["unavailable"]


def test_shop_tree_reports_needs_composition_and_companion_groups(tmp_path):
    fx = _shop_repo(tmp_path)
    out = impact(fx["repo"], fx["base"], fx["head"], fx["pkg"])
    assert any(c["function"] == "shop.inventory.service.InventoryService.reserve"
               for c in out["coverage"]["changed_functions"])
    assert "changed function shop.inventory.service.audit is in no candidate slice" in \
        out["coverage"]["uncovered"]
    joined = "\n".join(out["impact"]["lines"])
    assert "needs_composition across modules" in joined
    assert "companion group with" in joined
    assert "published interface shop.inventory" in joined
    assert "spec shop/inventory/.deixon/Inventory.tla binds function" in joined
    assert all("(link: " in line for line in out["impact"]["lines"])


# -- break verification: every row patches the shipped source once ---------------------------

def _probe_uncovered(module, fx: dict) -> None:
    out = module.impact(fx["repo"], fx["base"], fx["head"], fx["pkg"], store=fx.get("store"))
    assert any("is in no candidate slice" in line for line in out["coverage"]["uncovered"]), \
        out["coverage"]["uncovered"]


def _probe_links_named(module, fx: dict) -> None:
    out = module.impact(fx["repo"], fx["base"], fx["head"], fx["pkg"], store=fx.get("store"))
    assert out["impact"]["lines"]
    assert all("(link: " in line for line in out["impact"]["lines"]), out["impact"]["lines"][:3]


def _probe_cap_marker(module, fx: dict) -> None:
    out = module.impact(fx["repo"], fx["base"], fx["head"], fx["pkg"], store=fx.get("store"), cap=1)
    assert any(" more)" in item for item in out["impact"]["lines"]), out["impact"]["lines"]


def _probe_reader_link(module, fx: dict) -> None:
    out = module.impact(fx["repo"], fx["base"], fx["head"], fx["pkg"], store=fx.get("store"))
    assert any("is read by app.counter.Counter.incr" in line and "head concurrency facts" in line
               for line in out["impact"]["lines"]), out["impact"]["lines"]


def _probe_map_reader_link(module, fx: dict) -> None:
    out = module.impact(fx["repo"], fx["base"], fx["head"], fx["pkg"], store=fx.get("store"))
    assert any("is read by app.counter.Counter.incr" in line and "slice readers map" in line
               for line in out["impact"]["lines"]), out["impact"]["lines"]


@dataclass(frozen=True)
class Mutation:
    name: str
    old: str
    new: str
    probe: Callable
    note: str = ""


MUTATIONS = [
    Mutation(
        name="uncovered-silenced",
        old=(
            '            uncovered = [f"changed function {c[\'function\']} is in no candidate slice"\n'
            '                         for c in changed if c["function"] not in covered]\n'
        ),
        new="            uncovered = []\n",
        probe=_probe_uncovered,
        note="a changed function outside every candidate slice disappears from coverage",
    ),
    Mutation(
        name="line-link-dropped",
        old='    return f"slice {slice_id}: {text} (link: {link})"\n',
        new='    return f"slice {slice_id}: {text}"\n',
        probe=_probe_links_named,
        note="impact lines no longer name the link that produced them",
    ),
    Mutation(
        name="cap-marker-dropped",
        old='        return items[:max(cap, 0)] + [f"({len(items) - max(cap, 0)} more)"]\n',
        new="        return items\n",
        probe=_probe_cap_marker,
        note="a capped list silently overflows instead of ending with '(N more)'",
    ),
    Mutation(
        name="reader-link-dropped",
        old='                    fact_readers = {a.function for a in accesses if a.rw == "read"}\n',
        new="                    fact_readers = set()\n",
        probe=_probe_reader_link,
        note="readers of a state are no longer reported from the concurrency facts",
    ),
    Mutation(
        name="map-reader-link-dropped",
        old=(
            '                prop_readers = (p.get("readers") or {}).get(st) or []\n'
            "                if prop_readers:\n"
            "                    readers.update(prop_readers)\n"
            '                    sources.append("slice readers map")\n'
        ),
        new="                prop_readers = []\n",
        probe=_probe_map_reader_link,
        note="readers of a state are no longer reported from the slice readers map",
    ),
]


def _source_of() -> str:
    spec = importlib.util.find_spec(MODULE)
    return Path(spec.origin).read_text(encoding="utf-8")


def _load(source: str, workspace: Path):
    package, _dot, leaf = MODULE.rpartition(".")
    unique = f"{package}._{leaf}_mutant_{next(_SERIAL)}"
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


def _unload(module) -> None:
    sys.modules.pop(getattr(module, "__name__", ""), None)


def test_mutations_replay_and_anchors_match_shipped_source_once(tmp_path, counter_repo):
    source = _source_of()
    for row in MUTATIONS:
        matches = source.count(row.old)
        assert matches == 1, f"{row.name}: anchor matched {matches} times, not once"
        healthy = _load(source, tmp_path / "healthy")
        try:
            row.probe(healthy, counter_repo)
        finally:
            _unload(healthy)
        mutant = _load(source.replace(row.old, row.new), tmp_path / "mutant")
        try:
            with pytest.raises(AssertionError):
                row.probe(mutant, counter_repo)
        finally:
            _unload(mutant)
