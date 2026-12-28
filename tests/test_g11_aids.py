"""G1-1 authoring-time TLC-ism mapping aids — deterministic gates (§6.1).

The aids are two surfaces: a full cfg-forms block (C1–C8, the D4-eyeballed W1–W4 byte-identical) in each
of the five model-slice skill files, and a condensed C1/C2/C3-decision/C4/C7 clause appended to
``generate_skeleton``'s ``next``. These tests pin the exact bytes (N1 full-block byte-identity chosen,
N4 markdown serialization frozen as constants), scope the taxonomy bijection per surface (N2), prove
Layer A/Layer B seeded failures in both directions, prove the vacuity chain with legs A/B/C, prove the
delivery test with a named Java leg, and gate the per-surface size bounds.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import pytest

from deixon_engine import gates
from deixon_engine.errors import LintRejected, SpecError
from deixon_engine.index.java import JAR
from deixon_engine.mcp import server as srv
from deixon_engine.mcp import skills

# ---------------------------------------------------------------- frozen pins (N4: markdown serialization)

#: The four D4-eyeballed W texts, byte-identical to build paper v2 §5, backticks included. Each occurs
#: exactly once per skill surface; any rewording, merge or value substitution is a pin failure.
W1 = r"Write `Init` as one conjunct per `VARIABLE`, joined by `/\`; a per-thread variable is assigned the whole function at once: `<var> = [t \in <Threads> |-> <value>]`."
W2 = r"Never write the per-thread conjunct as a bare `\A t \in <Threads> : <var>[t] = <value>` line inside `Init`."
W3 = r"`Done` names the terminal state; it is declared by being used (in `Next` or `Fairness`), not by listing it as an `INVARIANT`."
W4 = r"`Threads == <Threads-set>` in the module, or `CONSTANT Threads = <Threads-set>` in the cfg-facing form."

AID_HEADING = "### The cfg and the first check (forms)"
AID_LAST_LINE = ("- Actions carry their location as `@at <file>: <fragment> [within <Class.method>] "
                 "[occurrence N]`, exactly one line per action — the full form is §5 of the model-slice skill.")

SURFACES = ["model-slice-python", "model-slice-java", "model-slice-go", "model-slice-node", "model-slice"]

#: C1–C8 markers in the full skill block, each occurring exactly once per surface (bijection).
CLASS_MARKERS = {
    "C1": "`SPECIFICATION <spec-definition-name>`",
    "C2": "Every `INVARIANT <name>` / `PROPERTY <name>` entry is the bare definition name",
    "C3": 'When a definition is reported orphaned, "declare it"',
    "C4": "`Spec` is never listed as an `INVARIANT`",
    "C5": "Write `Init` as one conjunct per `VARIABLE`",
    "C6": "Value any declared constant the cfg must set",
    "C7": "`tla_check(module=<path>, cfg=<path>)`",
    "C8": "`@at <file>: <fragment> [within <Class.method>] [occurrence N]`",
}

#: The condensed ``next`` clause's declared subset (N2: not all C1–C8).
CLAUSE_C1 = "`SPECIFICATION <spec-definition-name>`"
CLAUSE_C2 = "`INVARIANT`/`PROPERTY` entries are bare names"
CLAUSE_C3 = "declare each definition by its kind or by use"
CLAUSE_C4 = "`Spec` is never an `INVARIANT`"
CLAUSE_C7 = "`tla_check` takes file paths for `module` and `cfg`"


# ---------------------------------------------------------------- helpers

def _block(text: str) -> str:
    """The full aid block, delimited by its heading and its (byte-identical) last line."""
    lines = text.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln == AID_HEADING)
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == AID_LAST_LINE)
    return "\n".join(lines[start:end + 1])


def _remove_block(text: str) -> str:
    lines = text.splitlines()
    start = next(i for i, ln in enumerate(lines) if ln == AID_HEADING)
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == AID_LAST_LINE)
    return "\n".join(lines[:start] + lines[end + 1:])


def _nonblank(text: str) -> int:
    return sum(1 for ln in text.splitlines() if ln.strip())


def _expected_next(lang: str | None) -> str:
    return ("read the run's modelling card before refining the skeleton: "
            f"read_skill(\"{srv._model_slice_card(lang)}\")  " + srv.SKELETON_NEXT_CFG_FORMS
            + " " + srv._CADENCE_NEXT)


def _tools():
    return srv.build_server(prerequisite_problems=[])._tool_manager._tools


# ---------------------------------------------------------------- (1) taxonomy↔aid bijection, scoped per surface

def _assert_block_bijection(text: str, note: str = ""):
    assert text.count(AID_HEADING) == 1, (note, "heading count")
    block = _block(text)
    for cls, marker in CLASS_MARKERS.items():
        assert block.count(marker) == 1, (note, cls)
    assert "C9" not in block, (note, "unobserved-class creep")


def _assert_clause_bijection(clause: str, note: str = ""):
    for marker in (CLAUSE_C1, CLAUSE_C2, CLAUSE_C3, CLAUSE_C4, CLAUSE_C7):
        assert clause.count(marker) == 1, (note, marker)
    for absent in (W1, W2, W3, W4, "`Init`", "`Done`", "`Next`", "`Fairness`", "Threads", "@at"):
        assert absent not in clause, (note, "forbidden in clause", absent)


def test_taxonomy_bijection_per_skill_surface():
    for name in SURFACES:
        _assert_block_bijection(skills.skill_text(name), name)


def test_taxonomy_bijection_scoped_on_next_clause():
    _assert_clause_bijection(srv.SKELETON_NEXT_CFG_FORMS, "next clause")


def test_bijection_seeded_failure_dummy_class_reddens():
    text = skills.skill_text("model-slice-java")
    mutated = text.replace(AID_HEADING, AID_HEADING + "\n- `C9 <invented>`: never observed in the PoC.\n", 1)
    assert mutated != text
    with pytest.raises(AssertionError):
        _assert_block_bijection(mutated, "seeded dummy class")


# ---------------------------------------------------------------- (2) Layer A pin + Layer B negative scan

FILLED_VALUE = re.compile(r"(?:=|\|->) +(?:TRUE|FALSE|[0-9]|\"[^\"]*\")")


def _assert_w_pin(text: str, note: str = ""):
    for w in (W1, W2, W3, W4):
        assert text.count(w) == 1, (note, w[:36])


def _assert_negative_scan(block: str, note: str = ""):
    assert "Init ==" not in block, (note, "concrete Init body")
    assert "UNCHANGED" not in block, (note, "guard example")
    assert not FILLED_VALUE.search(block), (note, "literal initial value")
    for line in block.splitlines():
        if "Init" in line:
            assert "<" in line, (note, "Init prose without a placeholder", line)


def test_w_pin_each_surface_exactly_once_byte_identical():
    for name in SURFACES:
        _assert_w_pin(skills.skill_text(name), name)


def test_negative_forbidden_content_scan_all_surfaces():
    for name in SURFACES:
        _assert_negative_scan(_block(skills.skill_text(name)), name)
    _assert_negative_scan(srv.SKELETON_NEXT_CFG_FORMS, "next clause")


def test_seeded_failure_concrete_value_in_w1_reddens():
    text = skills.skill_text("model-slice-java")
    assert text.count(W1) == 1
    filled = W1.replace("<value>", "0")
    mutated = text.replace(W1, filled, 1)
    assert mutated != text
    with pytest.raises(AssertionError):
        _assert_w_pin(mutated, "seeded concrete W1")
    with pytest.raises(AssertionError):
        _assert_negative_scan(_block(mutated), "seeded concrete W1 (layer B)")


def test_seeded_failure_delete_w2_reddens():
    text = skills.skill_text("model-slice-java")
    assert text.count(W2) == 1
    mutated = text.replace(W2, "", 1)
    assert mutated != text
    with pytest.raises(AssertionError):
        _assert_w_pin(mutated, "seeded deleted W2")


def test_seeded_failure_alter_w3_reddens():
    text = skills.skill_text("model-slice-java")
    assert text.count(W3) == 1
    altered = text.replace(W3, W3.replace("terminal", "final", 1), 1)
    assert altered != text
    with pytest.raises(AssertionError):
        _assert_w_pin(altered, "seeded altered W3")


def test_seeded_failure_filled_init_inserted_reddens():
    text = skills.skill_text("model-slice-java")
    mutated = text.replace(AID_HEADING, AID_HEADING + "\n\n`Init == pc = 0`\n", 1)
    assert mutated != text
    with pytest.raises(AssertionError):
        _assert_negative_scan(_block(mutated), "seeded filled Init")


# ---------------------------------------------------------------- (3) vacuity still bites — legs A/B/C

def _pkg_skeleton(tmp: Path) -> str:
    from test_placeholders_ceiling import bundle_text, job_tree
    return bundle_text(job_tree(tmp))


def _put(tmp: Path, text: str, name: str = "Pkg"):
    from test_placeholders_ceiling import CFG, put_spec
    return put_spec(tmp, name, text, CFG)


def test_base_unfilled_skeleton_typeok_true_is_lint_rejected(tmp_path):
    """The verbatim aid's target: an unfilled skeleton (TypeOK == TRUE) is refused by layer 1."""
    path, cfg = _put(tmp_path, _pkg_skeleton(tmp_path))
    with pytest.raises(LintRejected) as exc:
        gates._check_tla(path, cfg, profile="none", neighbours={})
    assert "TLA-NO-TYPE-INVARIANT" in {f.code for f in exc.value.findings}


def test_leg_a_remove_layer1_spec_error_bites(tmp_path):
    """Valid TypeOK + Init == FALSE untouched → layer 2: SpecError "trivially false"."""
    from test_placeholders_ceiling import checkable
    text = checkable(_pkg_skeleton(tmp_path)).replace('Init == Job_status = [e \\in JobIds |-> "new"]',
                                                      "Init == FALSE")
    path, cfg = _put(tmp_path, text)
    with pytest.raises(SpecError, match="trivially false"):
        gates._check_tla(path, cfg, profile="none", neighbours={})


def test_leg_b_remove_layer2_placeholder_refused_bites(tmp_path):
    """Init filled concretely (W1 form with values) + no agent action, clean → layer 4: PlaceholderRefused."""
    from deixon_engine.refine.begin import note_stateless
    from test_placeholders_ceiling import checkable
    path, cfg = _put(tmp_path, checkable(_pkg_skeleton(tmp_path)))
    note_stateless(str(tmp_path), "g11 aids vacuity")
    out = _tools()["module_check"].fn(root=str(tmp_path), bundle="pkg", module=str(path), cfg=str(cfg))
    assert out.get("refused") == "PlaceholderRefused", out


def test_leg_c_filled_mutant_reddens_the_rejection(tmp_path):
    """One genuine agent action written: the Leg B rejection assertion reddens (clean, not refused)."""
    from deixon_engine.refine.begin import note_stateless
    from test_placeholders_ceiling import written
    path, cfg = _put(tmp_path, written(_pkg_skeleton(tmp_path)))
    note_stateless(str(tmp_path), "g11 aids vacuity")
    out = _tools()["module_check"].fn(root=str(tmp_path), bundle="pkg", module=str(path), cfg=str(cfg))
    assert out.get("refused") is None, out
    assert out.get("outcome") == "clean", out


# ---------------------------------------------------------------- (4) delivery test — named Java leg

def _assert_card_delivery(text: str, note: str = ""):
    assert AID_HEADING in text and AID_LAST_LINE in text, (note, "full block present")
    assert text.count(W3) == 1, (note, "W3 byte-identical")
    assert "`SPECIFICATION <spec-definition-name>`" in text, (note, "C1")
    assert 'When a definition is reported orphaned' in text, (note, "C3")
    assert "`Spec` is never listed as an `INVARIANT`" in text, (note, "C4")


def _assert_reply_delivery(nxt: str, lang: str):
    assert nxt == _expected_next(lang), (lang, "next byte-exact")
    for marker in (CLAUSE_C1, CLAUSE_C2, CLAUSE_C3, CLAUSE_C4, CLAUSE_C7):
        assert marker in nxt, (lang, marker)


@pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                    reason="needs java and the Java extractor jar")
def test_delivery_named_java_leg(tmp_path):
    """A Java tree's stage entry (next reply + model-slice-java card) surfaces C1/C3/C4."""
    from deixon_engine.refine.begin import note_stateless
    src = Path(__file__).parent / "fixtures" / "java" / "v0"
    root = tmp_path / "v0"
    shutil.copytree(src, root)
    note_stateless(str(root), "g11 aids delivery test")
    out = _tools()["generate_skeleton"].fn(root=str(root), bundle="fx",
                                           functions=["fx.Volatiles.Counter.inc",
                                                      "fx.Volatiles.Counter.start$lambda@56:24"],
                                           module="Counter")
    _assert_reply_delivery(out["next"], "java")
    _assert_card_delivery(skills.skill_text("model-slice-java"), "model-slice-java")
    _assert_card_delivery(skills.skill_text("model-slice"), "model-slice")


def test_delivery_python_reply_names_python_card(tmp_path):
    from deixon_engine.refine.begin import note_stateless
    from test_placeholders_ceiling import job_tree
    job_tree(tmp_path)
    note_stateless(str(tmp_path), "g11 aids delivery test")
    out = _tools()["generate_skeleton"].fn(root=str(tmp_path), bundle="pkg",
                                           functions=["pkg.jobs.Job.bump", "pkg.jobs.Job.reset"],
                                           module="JobSlice")
    _assert_reply_delivery(out["next"], "python")


def test_delivery_node_reply_names_node_card(tmp_path, monkeypatch):
    from deixon_engine.index.node import node_inputs
    from deixon_engine.refine.begin import note_stateless
    monkeypatch.setenv("DX_NODE_CACHE", "0")
    src = Path(__file__).parent / "fixtures" / "node" / "access"
    root = tmp_path / "access"
    shutil.copytree(src, root)
    note_stateless(str(root), "g11 aids delivery test")
    bundle = "+".join(node_inputs(root).index.bundles[0])
    out = _tools()["generate_skeleton"].fn(root=str(root), bundle=bundle,
                                           functions=["loads.Slots.put", "loads.Slots.get"],
                                           module="SlotsSlice")
    _assert_reply_delivery(out["next"], "node")


def test_delivery_all_cards_surface_the_full_block():
    for lang, card in {"python": "model-slice-python", "java": "model-slice-java",
                       "go": "model-slice-go", "node": "model-slice-node"}.items():
        assert srv._model_slice_card(lang) == card
        _assert_card_delivery(skills.skill_text(card), card)
        _assert_reply_delivery(_expected_next(lang), lang)
    # unmapped/router fallback: the router card carries the same block, and next names it
    assert srv._model_slice_card("lisp") == "model-slice"
    _assert_card_delivery(skills.skill_text("model-slice"), "model-slice")


def test_delivery_seeded_proof_block_removed_reddens():
    text = skills.skill_text("model-slice-java")
    stripped = _remove_block(text)
    assert AID_HEADING not in stripped
    with pytest.raises(AssertionError):
        _assert_card_delivery(stripped, "seeded removed java block")


# ---------------------------------------------------------------- (5) size bounds

def test_size_bound_per_surface():
    for name in SURFACES:
        n = _nonblank(_block(skills.skill_text(name)))
        assert n <= 30, (name, n)
    assert _nonblank(srv.SKELETON_NEXT_CFG_FORMS) <= 6


# ---------------------------------------------------------------- (N1) full-block byte-identity

def test_full_block_byte_identity_across_five_surfaces():
    blocks = {name: _block(skills.skill_text(name)) for name in SURFACES}
    ref = blocks["model-slice"]
    for name, block in blocks.items():
        assert block == ref, name
