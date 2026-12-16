"""Change review — the stop rule, client re-checks, deployment changes, the edit gate."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from deixon_engine.compose.interfaces import bind_client, publish_interface
from deixon_engine.index.python import build_index
from deixon_engine.review.diff import ReviewRefused, _review, gate_spec_edits, review, review_git, spec_diff
from deixon_engine.skeleton.tla import generate

FIX = Path(__file__).resolve().parent / "fixtures"
ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"

SERVICE = "shop/inventory/service.py"
INV = "shop/inventory/.deixon/Inventory.tla"
INV_CFG = "shop/inventory/.deixon/Inventory.cfg"
IFACE = ".deixon/interfaces/shop.inventory/Inventory_Iface.tla"


def _edit(root: Path, rel: str, old: str, new: str) -> None:
    p = root / rel
    text = p.read_text()
    assert text.count(old) == 1, (rel, old)
    p.write_text(text.replace(old, new))


@pytest.fixture
def trees(tmp_path):
    base = tmp_path / "base"
    shutil.copytree(FIX / "shop", base)
    publish_interface(build_index(base), ("shop.inventory",), base / IFACE, module_spec=base / INV)
    bind_client(base, "shop.inventory", "shop.notify+shop.orders")
    bind_client(base, "shop.inventory", "shop.reports")            # a client outside this clone
    head = tmp_path / "head"
    shutil.copytree(base, head)
    return base, head


# ---------------------------------------------------------------- the scenarios

def _fix_the_lost_update(head: Path) -> None:
    """Code: one conditional UPDATE instead of read-then-write. Spec: one atomic action."""
    _edit(head, SERVICE, '''            row = self.conn.execute("SELECT qty FROM stock WHERE sku = ?", (sku,)).fetchone()
            if row is None or row[0] < qty:
                return False
            self.conn.execute("UPDATE stock SET qty = ? WHERE sku = ?", (row[0] - qty, sku))''',
          '''            cur = self.conn.execute("UPDATE stock SET qty = qty - ? WHERE sku = ? AND qty >= ?", (qty, sku, qty))
            if cur.rowcount == 0:
                return False''')
    text = (head / INV).read_text()
    start, end = text.index("\\* Thread t runs in copy"), text.index("TypeOK ==")
    text = text[:start] + text[end:]
    start, end = text.index("\\* @code InventoryService.reserve\n\\* Takes"), text.index("\\* @saturation")
    text = text[:start] + '''\\* @code InventoryService.reserve
\\* One conditional UPDATE: the database checks and decrements in one statement.
Reserve(t) == /\\ pc[t] = "idle"
              /\\ IF db["stock"] >= 1
                    THEN /\\ Db!DbWrite(t, "stock", db["stock"] - 1)
                         /\\ sold' = sold + 1
                    ELSE UNCHANGED <<db, valid, rowlock, sold>>
              /\\ pc' = [pc EXCEPT ![t] = "done"]
              /\\ UNCHANGED <<seen, lockedBy>>

''' + text[end:]
    (head / INV).write_text(text.replace("\\E t \\in Txn : Read(t) \\/ Write(t)", "\\E t \\in Txn : Reserve(t)"))


def test_a_fix_names_the_property_it_restores_and_stops_at_the_unchanged_interface(trees):
    base, head = trees
    _fix_the_lost_update(head)
    r = review(base, head, service="shop", profile="prod")
    assert r["touched"]["symbols"] == ["shop.inventory.service.InventoryService",
                                       "shop.inventory.service.InventoryService.reserve"]
    assert r["restores"] == ["NoOversell"] and r["breaks"] == []
    inv = next(m for m in r["modules"] if m["bundle"] == "shop.inventory")
    assert "action Read removed" in inv["specs"][INV] and "action Write removed" in inv["specs"][INV]
    assert any(s.startswith("new action Reserve") for s in inv["specs"][INV])
    assert inv["interface"]["changed"] is False and inv["interface"]["refined"] is True
    assert r["stop_rule"] == ["shop.inventory: interface unchanged and still refined; clients unaffected"]
    assert r["client_rechecks"] == [] and r["out_of_clone_clients"] == []


def test_a_change_inside_the_interface_triggers_no_client_recheck(trees):
    base, head = trees
    _edit(head, SERVICE, "        return 0 if row is None else row[0]", "        return row[0] if row else 0")
    r = review(base, head, service="shop", profile="dev")
    assert r["touched"]["symbols"] == ["shop.inventory.service.InventoryService",
                                       "shop.inventory.service.InventoryService.available"]
    assert r["stop_rule"] and r["client_rechecks"] == []
    assert r["unmodelled"] == ["shop.inventory.service.InventoryService.available (shop.inventory): no spec cites it"]
    assert r["drift"] == []


def test_refinement_is_checked_under_the_profile(trees):
    """The same harmless change under prod: two copies lose an update, which IReserve forbids,
    so the module no longer refines its interface and the client is re-checked."""
    base, head = trees
    _edit(head, SERVICE, "        return 0 if row is None else row[0]", "        return row[0] if row else 0")
    r = review(base, head, service="shop", profile="prod")
    inv = next(m for m in r["modules"] if m["bundle"] == "shop.inventory")
    assert inv["interface"]["changed"] is False and inv["interface"]["refined"] is False
    assert r["stop_rule"] == []
    assert [c["because"] for c in r["client_rechecks"]] == ["shop.inventory: module no longer refines its interface"]


def test_an_interface_breaking_change_rechecks_the_client_and_catches_it(trees):
    base, head = trees
    # code: reserve now takes stock even when there is none (a backorder)
    _edit(head, SERVICE, '''            if row is None or row[0] < qty:
                return False
            self.conn.execute("UPDATE stock SET qty = ? WHERE sku = ?", (row[0] - qty, sku))''',
          '''            if row is None:
                return False
            self.conn.execute("UPDATE stock SET qty = ? WHERE sku = ?", (max(row[0] - qty, 0), sku))''')
    _edit(head, INV, '''            /\\ IF seen[t] >= 1 /\\ Db!DbCanWrite(t, "stock")
                  THEN /\\ Db!DbWrite(t, "stock", seen[t] - 1)''',
          '''            /\\ IF Db!DbCanWrite(t, "stock")
                  THEN /\\ Db!DbWrite(t, "stock", IF seen[t] >= 1 THEN seen[t] - 1 ELSE 0)''')
    _edit(head, INV, 'NoOversell == db["stock"] + sold = InitialStock', 'TakenWasSold == InitialStock - db["stock"] <= sold')
    _edit(head, INV_CFG, "INVARIANT NoOversell", "INVARIANT TakenWasSold")
    _edit(head, IFACE, '''IReserve == /\\ db["stock"] >= 1
            /\\ db' = [db EXCEPT !["stock"] = @ - 1]''', '''IReserve == /\\ db' = [db EXCEPT !["stock"] = IF @ >= 1 THEN @ - 1 ELSE 0]''')
    _edit(head, IFACE, "/\\ sold \\in 0..InitialStock", "/\\ sold \\in Nat")
    r = review(base, head, service="shop", profile="dev")
    inv = next(m for m in r["modules"] if m["bundle"] == "shop.inventory")
    assert inv["interface"]["changed"] is True and inv["interface"]["refined"] is True
    assert r["stop_rule"] == []
    [client] = r["client_rechecks"]
    assert client["client"] == "shop.notify+shop.orders" and client["because"] == "shop.inventory: interface changed"
    assert client["head"]["outcome"] == "violated" and client["head"]["violated"] == "SoldWithinStock"
    assert r["out_of_clone_clients"] == ["shop.reports (pins " + json.loads(
        (base / ".deixon/interfaces/shop.inventory/interface.json").read_text())["version"]
        + ") is not in this clone and needs re-checking against shop.inventory's new interface"]


def test_an_interface_only_change_is_reviewed_without_code_changes(trees):
    base, head = trees
    # weaken sold's bound: the module still refines, the client still checks, but
    # clients were promised the bound, so no stop rule may claim them unaffected
    _edit(head, IFACE, "/\\ sold \\in 0..InitialStock", "/\\ sold \\in Nat")
    r = review(base, head, service="shop", profile="dev")
    inv = next(m for m in r["modules"] if m["bundle"] == "shop.inventory")
    assert inv["interface"]["changed"] is True and inv["interface"]["refined"] is True
    assert r["stop_rule"] == []
    [client] = r["client_rechecks"]
    assert client["client"] == "shop.notify+shop.orders" and client["because"] == "shop.inventory: interface changed"
    assert client["head"]["outcome"] == "clean"
    assert r["out_of_clone_clients"] == ["shop.reports (pins " + json.loads(
        (base / ".deixon/interfaces/shop.inventory/interface.json").read_text())["version"]
        + ") is not in this clone and needs re-checking against shop.inventory's new interface"]


def test_a_comment_only_interface_edit_counts_as_changed_like_specs(trees):
    base, head = trees
    # byte comparison, exactly like module specs: conservative, never silently stale
    with open(head / IFACE, "a") as f:
        f.write("\\* a note for the next reader\n")
    r = review(base, head, service="shop", profile="dev")
    inv = next(m for m in r["modules"] if m["bundle"] == "shop.inventory")
    assert inv["interface"]["changed"] is True
    assert r["stop_rule"] == []


def test_a_deleted_interface_is_reviewed_as_broken(trees):
    base, head = trees
    (head / IFACE).unlink()
    (head / ".deixon/interfaces/shop.inventory/interface.json").unlink()
    r = review(base, head, service="shop", profile="dev")
    inv = next(m for m in r["modules"] if m["bundle"] == "shop.inventory")
    assert inv["interface"]["changed"] is True and inv["interface"]["deleted"] is True
    assert r["stop_rule"] == []
    [client] = r["client_rechecks"]
    assert client["client"] == "shop.notify+shop.orders" and client["because"] == "shop.inventory: interface deleted"


def test_a_cfg_less_client_survives_a_changed_interface_recheck(trees):
    base, head = trees
    (head / "shop/orders/.deixon/Orders.cfg").unlink()
    with open(head / IFACE, "a") as f:
        f.write("\\* a note for the next reader\n")
    r = review(base, head, service="shop", profile="dev")
    inv = next(m for m in r["modules"] if m["bundle"] == "shop.inventory")
    assert inv["interface"]["changed"] is True
    assert r["client_rechecks"] == []


def test_a_cfg_less_client_survives_a_deleted_interface_recheck(trees):
    base, head = trees
    (head / "shop/orders/.deixon/Orders.cfg").unlink()
    (head / IFACE).unlink()
    (head / ".deixon/interfaces/shop.inventory/interface.json").unlink()
    r = review(base, head, service="shop", profile="dev")
    inv = next(m for m in r["modules"] if m["bundle"] == "shop.inventory")
    assert inv["interface"]["deleted"] is True
    assert r["client_rechecks"] == []


def test_a_missing_pin_registry_refuses_with_restore_first_guidance(trees):
    base, head = trees
    (head / ".deixon/interfaces/shop.inventory/interface.json").unlink()
    with pytest.raises(ReviewRefused, match="shop.inventory: interface.json is missing") as exc:
        review(base, head, service="shop", profile="dev")
    assert "do not re-publish, which would drop the pins" in str(exc.value)


def test_a_corrupt_or_schema_wrong_registry_refuses_cleanly(trees):
    base, head = trees
    (head / ".deixon/interfaces/shop.inventory/interface.json").write_text("{nope")
    with pytest.raises(ReviewRefused, match="unreadable"):
        review(base, head, service="shop", profile="dev")
    (head / ".deixon/interfaces/shop.inventory/interface.json").write_text('{"foo": 1}')
    with pytest.raises(ReviewRefused, match="not a pin record"):
        review(base, head, service="shop", profile="dev")


def test_pins_only_changes_route_and_recheck_with_pins_because(trees):
    from deixon_engine.compose.interfaces import bind_client
    base, head = trees
    bind_client(head, "shop.inventory", "shop.audit")
    r = review(base, head, service="shop", profile="dev")
    inv = next(m for m in r["modules"] if m["bundle"] == "shop.inventory")
    assert inv["interface"]["changed"] is True
    assert [c["because"] for c in r["client_rechecks"]] == ["shop.inventory: interface pins changed"]


def test_a_deleted_interface_with_base_pins_missing_flags_unknown(trees):
    base, head = trees
    (base / ".deixon/interfaces/shop.inventory/interface.json").unlink()
    (head / IFACE).unlink()
    (head / ".deixon/interfaces/shop.inventory/interface.json").unlink()
    r = review(base, head, service="shop", profile="dev")
    assert r["out_of_clone_clients"] == ["shop.inventory: base pin registry unavailable; out-of-clone "
                                         "clients unknown"]


def test_a_deleted_interface_with_corrupt_base_pins_flags_unknown(trees):
    base, head = trees
    (base / ".deixon/interfaces/shop.inventory/interface.json").write_text("{nope")
    (head / IFACE).unlink()
    (head / ".deixon/interfaces/shop.inventory/interface.json").unlink()
    r = review(base, head, service="shop", profile="dev")
    assert r["out_of_clone_clients"] == ["shop.inventory: base pin registry unavailable; out-of-clone "
                                         "clients unknown"]


def test_non_dict_clients_refuses_cleanly(trees):
    base, head = trees
    jp = head / ".deixon/interfaces/shop.inventory/interface.json"
    data = json.loads(jp.read_text())
    data["clients"] = ["shop.audit"]
    jp.write_text(json.dumps(data))
    with pytest.raises(ReviewRefused, match="not a pin record"):
        review(base, head, service="shop", profile="dev")


def test_null_registry_refuses_cleanly(trees):
    base, head = trees
    (head / ".deixon/interfaces/shop.inventory/interface.json").write_text("null")
    with pytest.raises(ReviewRefused, match="not a pin record"):
        review(base, head, service="shop", profile="dev")


def test_unknown_key_registry_refuses_cleanly(trees):
    base, head = trees
    jp = head / ".deixon/interfaces/shop.inventory/interface.json"
    data = json.loads(jp.read_text())
    data["zzz"] = 1
    jp.write_text(json.dumps(data))
    with pytest.raises(ReviewRefused, match="not a pin record"):
        review(base, head, service="shop", profile="dev")


def test_interface_pair_reads_tree_copies_under_a_registry(tmp_path):
    from deixon_engine.registry.folder import create_registry
    reg = create_registry(tmp_path / "reg")
    base = tmp_path / "base"
    shutil.copytree(FIX / "shop", base)
    (base / ".deixon").mkdir(exist_ok=True)
    (base / ".deixon" / "policy.yaml").write_text(f"registry: {reg.root}\n")
    publish_interface(build_index(base), ("shop.inventory",), base / IFACE, module_spec=base / INV)
    head = tmp_path / "head"
    shutil.copytree(base, head)
    jp = head / ".deixon/interfaces/shop.inventory/interface.json"
    data = json.loads(jp.read_text())
    data["clients"]["shop.audit"] = data["version"]
    jp.write_text(json.dumps(data, indent=1, sort_keys=True))
    r = review(base, head, service="shop", profile="dev")
    inv = next(m for m in r["modules"] if m["bundle"] == "shop.inventory")
    assert inv["interface"]["changed"] is True
    assert [c["because"] for c in r["client_rechecks"]] == ["shop.inventory: interface pins changed"]


def test_a_deployment_only_change_is_reviewed_and_catches_what_code_review_cannot(trees):
    base, head = trees
    one = ("  replicas: 3", "  replicas: 1")
    for root in (base, head):
        p = root / "deploy/prod/shop.yaml"
        text = p.read_text().replace('"--workers", "2", "--threads", "4"', '"--workers", "1"')
        p.write_text(text[:text.index("---")])                    # no autoscaler
    _edit(base, "deploy/prod/shop.yaml", *one)
    r = review(base, head, service="shop", profile="prod")
    assert r["touched"]["symbols"] == [] and r["modules"] == []      # nothing for a code review to re-check
    assert r["touched"]["deployment_files"] == ["deploy/prod/shop.yaml"]
    prod = r["deployment"]["prod"]
    assert "instances: 1 -> 3" in prod["changes"] and prod["confirmation"].startswith("owed")
    inv = prod["rechecks"][INV]
    assert inv["base"]["outcome"] == "clean" and inv["head"]["outcome"] == "violated"
    assert inv["breaks"] == "NoOversell"
    assert prod["rechecks"]["shop/orders/.deixon/Orders.tla"]["breaks"] is None


def test_the_same_diff_reviewed_twice_gives_the_same_review(trees):
    base, head = trees
    _fix_the_lost_update(head)
    a = review(base, head, service="shop", profile="prod")
    b = review(base, head, service="shop", profile="prod")
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


# ---------------------------------------------------------------- the gate

def test_a_spec_only_body_edit_is_classified_not_refused(trees):
    """A body-only edit to an existing hand-written element is a spec-only change: the review
    re-checks both sides and reports the plain-words diff, rather than refusing the edit just
    because none of the element's @code symbols moved in the code diff."""
    base, head = trees
    _edit(head, "shop/orders/.deixon/Orders.tla", '''Place(o) == /\\ status[o] = "new"''',
          '''Place(o) == /\\ status[o] \\in {"new", "rejected"}''')
    r = review(base, head, service="shop", profile="dev")
    inv = "shop/orders/.deixon/Orders.tla"
    mod = next(m for m in r["modules"] if inv in m["specs"])
    assert mod["checks"][inv]["outcome"] == "clean" and mod["base_checks"][inv]["outcome"] == "clean"
    assert any("action Place no longer requires: status[o] = \"new\"" in s for s in mod["specs"][inv]), \
        mod["specs"][inv]
    assert r["touched"]["symbols"] == [] and r["breaks"] == [] and r["restores"] == []


def test_an_unjustified_code_retarget_refuses_the_inner_review(trees):
    """Rule 2 still refuses an element whose @code symbols change without touched code: the
    spec-only allowance is for a body edit, not for re-targeting the element to other code."""
    base, head = trees
    _edit(head, "shop/orders/.deixon/Orders.tla",
          '''\\* @code shop.orders.service.place_order
Place(o) == /\\ status[o] = "new"''',
          '''\\* @code shop.orders.service.cancel_order
Place(o) == /\\ status[o] = "new" /\\ TRUE''')
    with pytest.raises(ReviewRefused) as exc:
        _review(base, head, service="shop", profile="dev")
    assert "Place changed its @code symbols" in str(exc.value)


def test_a_hand_edited_generated_element_is_refused(trees):
    base, head = trees
    for root in (base, head):
        sk = generate(build_index(root), ("shop.payments",))
        d = root / "shop/payments/.deixon"
        d.mkdir()
        (d / f"{sk.name}.tla").write_text(sk.text)
    _edit(head, "shop/payments/.deixon/Payments.tla", "Charge(t) == FALSE", "Charge(t) == TRUE")
    with pytest.raises(ReviewRefused) as exc:
        review(base, head, service="shop", profile="dev")
    assert "generated element Charge differs" in str(exc.value)
    # the same edit marked as the agent's, with the code under it changed, is allowed
    head_spec = head / "shop/payments/.deixon/Payments.tla"
    text = head_spec.read_text().replace("\\* @origin generated\n\\* @code shop.payments.service.charge",
                                         "\\* @origin agent\n\\* @code shop.payments.service.charge")
    head_spec.write_text(text)
    with pytest.raises(ReviewRefused):
        review(base, head, service="shop", profile="dev")     # still refused: charge's code did not change
    _edit(head, "shop/payments/service.py", "    for attempt in range(MAX_ATTEMPTS):",
          "    for attempt in range(MAX_ATTEMPTS + 1):")
    assert gate_spec_edits((base / "shop/payments/.deixon/Payments.tla").read_text(), head_spec.read_text(),
                           {"shop.payments.service.charge"}, build_index(head), ("shop.payments",)) == []


def test_spec_diff_in_plain_words():
    base = "---- MODULE M ----\nVARIABLES x, l\nA == /\\ l = 0\n     /\\ x' = x + 1\n     /\\ UNCHANGED l\nP == x <= 3\n====\n"
    head = "---- MODULE M ----\nVARIABLES x, l\nA == /\\ x' = x + 1\n     /\\ UNCHANGED l\nP == x <= 4\n====\n"
    assert spec_diff(base, head, "INVARIANT P\n", "INVARIANT P\nCONSTANT N = 2\n") == [
        "action A no longer requires: l = 0", "property P changed: x <= 3 -> x <= 4", "constant N: None -> 2"]


def test_review_of_two_git_commits(trees, tmp_path):
    base, head = trees
    repo = tmp_path / "repo"
    shutil.copytree(base, repo)
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-qm", "base"], check=True)
    _fix_the_lost_update(repo)
    subprocess.run(git + ["commit", "-qam", "fix"], check=True)
    r = review_git(repo, "HEAD~1", "HEAD", service="shop", profile="prod")
    assert r["restores"] == ["NoOversell"] and r["base"].endswith("@HEAD~1")
    with pytest.raises(ReviewRefused):
        review_git(repo, "no-such-ref", "HEAD", service="shop")


def test_a_fixed_deadlock_is_named_as_restoring_deadlock_freedom(tmp_path):
    """The lost-wakeup shape: base deadlocks, head (code and spec fixed) completes."""
    base, head = tmp_path / "base", tmp_path / "head"
    for root, fixed in ((base, False), (head, True)):
        pkg = root / "lib"
        (pkg / ".deixon").mkdir(parents=True)
        (pkg / "__init__.py").write_text("")
        src = (FIX.parent.parent / "tests/fixtures/hang/lostwakeup.py").read_text()
        (pkg / "result.py").write_text(src if not fixed else src.replace("# fixed", "# fixed") + "\n# fix applied\n")
        spec = (FIX / "hang" / "Wait.tla").read_text().replace("MODULE Wait ", "MODULE Wait ")
        spec = spec.replace("@code AsyncResult.wait", "@code Result.wait").replace("@code AsyncResult.set", "@code Result.set")
        spec = spec[:spec.index("\\* Catalogue property (lost wakeup)")] + "====\n"   # the deadlock alone
        if fixed:
            spec = spec.replace("""Wait(t) == /\\ t = "waiter"
           /\\ pc[t] = "start"
           /\\ waiting' = TRUE
           /\\ pc' = [pc EXCEPT ![t] = "waiting"]
           /\\ UNCHANGED ready""", """Wait(t) == /\\ t = "waiter"
           /\\ pc[t] = "start"
           /\\ waiting' = ~ready
           /\\ pc' = [pc EXCEPT ![t] = IF ready THEN "done" ELSE "waiting"]
           /\\ UNCHANGED ready""")
            (pkg / "result.py").write_text(src.replace("    def wait(self):", "    def wait(self):  # fixed"))
        (pkg / ".deixon" / "Wait.tla").write_text(spec)
        (pkg / ".deixon" / "Wait.cfg").write_text("SPECIFICATION Spec\nINVARIANT TypeOK\n")
    r = review(base, head, service="lib")
    assert r["restores"] == ["deadlock-freedom"], r


def test_publish_refuses_a_second_tla_beside_the_published_one(trees):
    from deixon_engine.compose.interfaces import PublishRefused
    base, _head = trees
    (base / ".deixon/interfaces/shop.inventory/Old_Iface.tla").write_text((base / IFACE).read_text())
    staged = base / "Restaged_Iface.tla"
    staged.write_text((base / IFACE).read_text().replace("MODULE Inventory_Iface", "MODULE Restaged_Iface"))
    with pytest.raises(PublishRefused, match="Old_Iface.tla") as exc:
        publish_interface(build_index(base), ("shop.inventory",), staged, module_spec=base / INV)
    assert "remove the stale file" in str(exc.value)


def test_in_place_publish_with_a_stale_sibling_refuses(trees):
    from deixon_engine.compose.interfaces import PublishRefused
    base, _head = trees
    (base / ".deixon/interfaces/shop.inventory/Old_Iface.tla").write_text((base / IFACE).read_text())
    with pytest.raises(PublishRefused, match="Old_Iface.tla"):
        publish_interface(build_index(base), ("shop.inventory",), base / IFACE, module_spec=base / INV)


def test_review_refuses_an_interface_dir_with_two_specs(trees):
    base, head = trees
    (head / ".deixon/interfaces/shop.inventory/Old_Iface.tla").write_text((head / IFACE).read_text())
    with pytest.raises(ReviewRefused, match="several specs") as exc:
        review(base, head, service="shop", profile="dev")
    assert "Old_Iface.tla" in str(exc.value) and "Inventory_Iface.tla" in str(exc.value)


def test_interface_path_names_both_specs_when_ambiguous(trees):
    from deixon_engine.review.diff import _interface_path
    base, _head = trees
    (base / ".deixon/interfaces/shop.inventory/Old_Iface.tla").write_text((base / IFACE).read_text())
    with pytest.raises(ReviewRefused, match="several specs") as exc:
        _interface_path(base, ("shop.inventory",))
    assert "Old_Iface.tla" in str(exc.value) and "Inventory_Iface.tla" in str(exc.value)


def test_review_ignores_identical_stale_siblings_with_no_changes(trees):
    base, head = trees
    for root in (base, head):
        d = root / ".deixon/interfaces/shop.inventory"
        (d / "Old_Iface.tla").write_text((d / "Inventory_Iface.tla").read_text())
    r = review(base, head, service="shop", profile="dev")
    assert r["modules"] == []

# ---------------------------------------------------------------- the replay row

_RUN_REVIEW = """import json, sys
from deixon_engine.review.diff import review
out = review(sys.argv[1], sys.argv[2], service="shop", profile="dev")
print(json.dumps(out["touched_proposals"], sort_keys=True))
"""


def _touch_several_proposals(head: Path) -> None:
    """Touch code behind ten proposals and drift two skeletons: classes to order and capped diffs to compare."""
    _edit(head, "shop/orders/service.py",
          '    if self.status == "reserved":\n            self.status = "paid"',
          '    if self.status == "reserved":\n            self.status = "paid"\n            return True\n'
          '        return False')
    _edit(head, "shop/payments/service.py",
          '    conn.execute("UPDATE orders SET status = \'paid\' WHERE id = ?", (order_id,))\n',
          '    conn.execute("UPDATE orders SET status = \'paid\' WHERE id = ?", (order_id,))\n'
          '    conn.execute("UPDATE payments SET amount = amount WHERE order_id = ?", (order_id,))\n')
    _edit(head, "shop/inventory/service.py", "        with self._lock:\n", "        if True:\n")


def _review_touched_across_seeds(src_root: Path, base: Path, head: Path, seeds=(0, 1, 2)):
    """``review``'s touched proposal classes and skeleton diffs, one fresh interpreter per hash seed."""
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONHASHSEED", "PYTHONPATH")}
    env["PYTHONPATH"] = os.pathsep.join([str(src_root), str(ROOT / "shims" / "python")])
    runs = []
    for seed in seeds:
        env["PYTHONHASHSEED"] = str(seed)
        proc = subprocess.run([sys.executable, "-c", _RUN_REVIEW, str(base), str(head)],
                              capture_output=True, text=True, env=env, timeout=300, cwd=ROOT)
        assert proc.returncode == 0, f"review under PYTHONHASHSEED={seed} failed: {proc.stderr[-2000:]}"
        runs.append((seed, json.loads(proc.stdout)))
    return runs


def _probe_review_classes_across_seeds(src_root: Path, base: Path, head: Path) -> None:
    from deixon_engine.review.baseline import DIFF_CAP
    runs = _review_touched_across_seeds(src_root, base, head)
    first_seed, first = runs[0]
    ids = [e["id"] for e in first.get("proposals") or []]
    assert len(ids) >= 2, f"the fixture yields {len(ids)} touched proposal(s), not several classes"
    drifted = [e for e in first["proposals"] if (e.get("skeleton") or {}).get("shape") == "drifted"]
    assert drifted, "the fixture yields no drifted skeleton diff to compare"
    for e in drifted:
        diff = e["skeleton"]["diff"]
        assert len(diff) <= DIFF_CAP + 1, f"the skeleton diff is not capped: {len(diff)} lines"
        assert any(ln.startswith(("+", "-")) and not ln.startswith(("+++", "---")) for ln in diff), diff
    for seed, got in runs[1:]:
        assert got == first, (f"PYTHONHASHSEED={seed} gives another class order or capped diff than "
                              f"PYTHONHASHSEED={first_seed}")


def test_review_classes_and_capped_diff_are_identical_across_hash_seeds(tmp_path):
    """The same pair reviewed in two interpreters keeps the same touched classes and capped diffs."""
    base = tmp_path / "base"
    shutil.copytree(FIX / "shop", base)
    publish_interface(build_index(base), ("shop.inventory",), base / IFACE, module_spec=base / INV)
    bind_client(base, "shop.inventory", "shop.notify+shop.orders")
    bind_client(base, "shop.inventory", "shop.reports")
    head = tmp_path / "head"
    shutil.copytree(base, head)
    _touch_several_proposals(head)
    _probe_review_classes_across_seeds(SRC, base, head)


#: Rule 12's replay: the row makes the touched proposal class order read the hash seed (the deterministic
#: track_rank then id tie-break replaced by hash(id)). The anchor occurs exactly once in the shipped module.
MUTATIONS = {
    "review-class-order-reads-the-hash-seed": {
        "file": "deixon_engine/review/touched.py",
        "old": ('    out.sort(key=lambda x: (x["status"] != "unscreened", _ORDER[x["how"]], x["track_rank"], '
                'x["id"]))\n'),
        "new": ('    out.sort(key=lambda x: (x["status"] != "unscreened", _ORDER[x["how"]], hash(x["id"])))   '
                '# mutation: the class order reads the hash seed\n'),
        "test": "test_review_classes_and_capped_diff_are_identical_across_hash_seeds",
    },
}


def _overlay(tmp_path: Path, row: dict) -> Path:
    """A copy of ``src`` of symlinks with the row's file rewritten: the real package, one patched module."""
    source = ROOT / "src"
    dst = tmp_path / "src"
    for path in sorted(source.rglob("*")):
        rel = path.relative_to(source)
        target = dst / rel
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(path)
    path = dst / row["file"]
    text = (source / row["file"]).read_text(encoding="utf-8")
    assert text.count(row["old"]) == 1, f"{row['test']}: the row patches text that is not there exactly once"
    path.unlink()
    path.write_text(text.replace(row["old"], row["new"]), encoding="utf-8")
    return dst


def test_every_mutation_row_bites(tmp_path):
    """The probe passes on the shipped src and fails with AssertionError on the patched overlay."""
    assert set(MUTATIONS) == {"review-class-order-reads-the-hash-seed"}
    base = tmp_path / "trees" / "base"
    shutil.copytree(FIX / "shop", base)
    publish_interface(build_index(base), ("shop.inventory",), base / IFACE, module_spec=base / INV)
    bind_client(base, "shop.inventory", "shop.notify+shop.orders")
    bind_client(base, "shop.inventory", "shop.reports")
    head = tmp_path / "trees" / "head"
    shutil.copytree(base, head)
    _touch_several_proposals(head)
    for name, row in sorted(MUTATIONS.items()):
        assert row["test"] in globals(), f"{name} names no test in this file: {row['test']}"
        _probe_review_classes_across_seeds(SRC, base, head)
        overlay = _overlay(tmp_path / name, row)
        with pytest.raises(AssertionError):
            _probe_review_classes_across_seeds(overlay, base, head)
