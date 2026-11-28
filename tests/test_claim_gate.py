"""The claim gate: no check without an English claim over each property.

Every INVARIANT/PROPERTY the cfg names (except TypeOK) needs one plain
sentence in the comment block directly above its definition. Refusals land
before any checker starts.
"""

import shutil
from pathlib import Path

import pytest

from deixon_engine.mcp.server import build_server
from deixon_engine.skeleton.tla import ClaimRefused, require_claims

FIX = Path(__file__).resolve().parent / "fixtures" / "confirm" / "confapp"

SPEC = """---- MODULE M ----
EXTENDS Integers
VARIABLES x
Init == x = 0
Next == x' = 1
Spec == Init /\\ [][Next]_x
\\* Every run counts every increment exactly once.
Counted == x >= 0
====
"""

CFG = "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT Counted\n"


def _write(tmp_path, spec=SPEC, cfg=CFG):
    mod = tmp_path / "M.tla"
    mod.write_text(spec)
    cf = tmp_path / "M.cfg"
    cf.write_text(cfg)
    return mod, cf


def test_claim_present_and_typeok_only_pass(tmp_path):
    mod, cfg = _write(tmp_path)
    require_claims(mod, cfg)                        # Counted has its sentence
    typeok = tmp_path / "T.cfg"
    typeok.write_text("SPECIFICATION Spec\nINVARIANT TypeOK\n")
    require_claims(mod, typeok)                      # TypeOK needs none
    empty = tmp_path / "E.cfg"
    empty.write_text("SPECIFICATION Spec\n")
    require_claims(mod, empty)                       # nothing named: nothing owed
    require_claims(mod, tmp_path / "Missing.cfg")    # unreadable cfg: caller's error


def test_missing_claim_names_the_property(tmp_path):
    mod, cfg = _write(tmp_path, SPEC.replace("\\* Every run counts every increment exactly once.\n", ""))
    with pytest.raises(ClaimRefused, match="no English claim.*Counted"):
        require_claims(mod, cfg)


def test_tags_are_not_a_claim_and_a_detached_sentence_does_not_count(tmp_path):
    tagged = SPEC.replace("\\* Every run counts",
                          "\\* @code pkg.mod.Counter.incr\n\\* Every run counts")
    mod, cfg = _write(tmp_path, tagged)
    require_claims(mod, cfg)                        # prose beside tags: fine
    only_tags = SPEC.replace("\\* Every run counts every increment exactly once.",
                             "\\* @code pkg.mod.Counter.incr")
    mod, cfg = _write(tmp_path, only_tags)
    with pytest.raises(ClaimRefused, match="Counted"):
        require_claims(mod, cfg)
    detached = SPEC.replace("\\* Every run counts every increment exactly once.\nCounted",
                            "\\* Every run counts every increment exactly once.\n\nCounted")
    mod, cfg = _write(tmp_path, detached)
    with pytest.raises(ClaimRefused, match="Counted"):
        require_claims(mod, cfg)


def test_a_named_property_the_spec_does_not_define_is_refused_as_undefined(tmp_path):
    mod = tmp_path / "M.tla"
    mod.write_text(SPEC)
    cfg = tmp_path / "M.cfg"
    cfg.write_text("SPECIFICATION Spec\nINVARIANT Counted\nPROPERTY Eventual\n")
    with pytest.raises(ClaimRefused, match="not defined in the spec: Eventual"):
        require_claims(mod, cfg)


def test_module_check_refuses_a_claimless_property_before_any_checker_runs(tmp_path):
    root = tmp_path / "confapp"
    shutil.copytree(FIX, root)
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(root), "claim tests run outside a run")
    d = root / "confapp" / ".deixon"
    require_claims(d / "Counter.tla", d / "Counter.cfg")     # the fixture claims NoLostUpdate
    stripped = (d / "Counter.tla").read_text().replace(
        "\\* Catalogue: lost update. Once both threads finished, both increments are counted.\n", "")
    assert stripped != (d / "Counter.tla").read_text()
    (d / "Counter.tla").write_text(stripped)
    fn = build_server(prerequisite_problems=[])._tool_manager._tools["module_check"].fn
    out = fn(root=str(root), bundle="confapp", module=str(d / "Counter.tla"), cfg=str(d / "Counter.cfg"))
    assert out["refused"] == "ClaimRefused" and "NoLostUpdate" in out["reason"]
