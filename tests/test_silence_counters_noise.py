"""No-noise and neutrality (0.8.0 D2, §5 items 8-9).

Item 8: on small fixtures, where no cap binds, records carry no counter notes, no "more"
signals and empty ``kin_dropped_ids``, and every total equals the length kept (the erased
triple excepted: its total is the disclosed pre-erase count). Item 9: the full-record
pre/post diff over every fixture below — each attribute compared, not a named field list —
against goldens captured on the base engine, identical except the §2 allowlist (the new
counter fields/notes/signals, and ``eligible``/``eligible_why`` on item 4's dropped kin).
"""

import json
import re
from dataclasses import asdict, is_dataclass
from pathlib import Path

import pytest
import silence_counters_fixtures as fx

GOLDENS = Path(__file__).parent / "fixtures" / "silence_counters"

_COUNTER_NOTE = re.compile(r"^(caller-vs-caller: )?(\d+ of \d+ (conflicting pairs|accesses|"
                           r"caller-step pairs|pairs) shown( \(ranked sample\))?; \d+ unlisted)$")
_D2_MORE = re.compile(r"^\d+ more (kin|claims) not shown ")
_NEW_FIELDS = {"pairs_total", "caller_pairs_total", "accesses_total", "readers_total",
               "step_pairs_total", "kin_dropped_ids"}
# 0.8.0 B-drop (W2-03…W2-08): the kept-sample fields and the drop-naming notes join the allowlist
# (pinned instead by tests/test_bdrop_pairing_drops.py): the golden keeps comparing every other
# attribute byte for byte. The W2-04 "kept in escaped_pairs" rewording is NOT stripped: it replaces
# compared text, so a golden fixture showing it is a value move, not allowlist noise.
_BDROP_FIELDS = {"escaped_pairs", "escaped_pairs_total", "script_pairs", "script_pairs_total"}
_BDROP_NOTE = re.compile(r"^(private owner \S+ in two contexts \([^)]*\): \d+ pair\(s\) dropped "
                         r"\(an object only one context can reach\)"
                         r"|caller pairs erased from scoring \(GIL verdict unreachable\): \d+ pair\(s\) "
                         r"dropped; caller_pairs_total is the pre-erase count"
                         r"|\d+ start-shared pair\(s\) dropped \(.*\))$")


# ----------------------------------------------------------------- §5 item 8: no noise

def _assert_facts_quiet(facts):
    for c in list(facts.candidates) + list(facts.loop_candidates):
        assert not [n for n in c.notes if "unlisted" in n], c.state   # no counter wording at all
        assert c.pairs_total == len(c.pairs), c.state
        assert c.accesses_total == len(c.accesses), c.state
        if c.caller_pairs == [] and c.caller_gil == "unreachable":
            assert not [n for n in c.notes if n.startswith("caller-vs-caller")], c.state
        else:
            assert c.caller_pairs_total == len(c.caller_pairs), c.state
        if hasattr(c, "step_pairs"):
            assert c.step_pairs_total == len(c.step_pairs), c.state


def _assert_proposals_quiet(res):
    for p in list(res) + list(res.structural):
        assert p.kin_dropped_ids == [], p.id
        assert not [s for s in p.signals if s.kind == "more"], p.id


def test_small_race_tree_is_quiet(tmp_path):
    root = fx.small_race_tree(tmp_path / "t")
    _assert_facts_quiet(fx.facts_of(root))
    _assert_proposals_quiet(fx.propose_of(root))


def test_small_sched_tree_is_quiet(tmp_path):
    _assert_facts_quiet(fx.facts_of(fx.sched_small_tree(tmp_path / "t")))


def test_small_project_loop_tree_is_quiet(tmp_path):
    _assert_facts_quiet(fx.facts_of(fx.ploop_small_tree(tmp_path / "t")))


def test_small_process_tree_is_quiet(tmp_path):
    _assert_facts_quiet(fx.facts_of(fx.small_process_tree(tmp_path / "t")))


def test_small_kin_tree_is_quiet(tmp_path):
    root = fx.bank_tree(tmp_path / "t", 3)
    fx.bank_policy(root)
    _assert_proposals_quiet(fx.propose_of(root))


# ------------------------------------------------- §5 item 9: the neutrality diff

def _canon(o):
    if is_dataclass(o):
        return _canon(asdict(o))
    if isinstance(o, dict):
        return {k: _canon(o[k]) for k in sorted(o, key=str)}
    if isinstance(o, (list, tuple)):
        return [_canon(x) for x in o]
    if isinstance(o, (set, frozenset)):
        return sorted((_canon(x) for x in o), key=lambda x: json.dumps(x, sort_keys=True))
    return o


def _cand_dict(c):
    d = _canon(c)
    d["_all_windows"] = _canon(getattr(c, "_all_windows", None) or [])
    return d


def facts_artifact(facts):
    """Every facts record, canonically: candidates, loop candidates, questions, contexts, counts,
    per-function detail and the loop overlay."""
    return {"candidates": [_cand_dict(c) for c in facts.candidates],
            "loop_candidates": [_cand_dict(c) for c in facts.loop_candidates],
            "questions": _canon(facts.questions),
            "contexts": _canon(facts.contexts),
            "counts": _canon(facts.counts()),
            "functions": _canon(facts.functions),
            "project_loops": _canon(facts.project_loops),
            "unresolved_accesses": facts.unresolved_accesses,
            "limits": list(facts.limits)}


def propose_artifact(res):
    return _canon(res.to_dict())


def scrub(artifact, root):
    """Machine/run-varying values out (kept out of the goldens too): tmp paths, the interpreter
    identity and elapsed seconds. Everything else compares byte for byte."""
    text = json.dumps(artifact, sort_keys=True).replace(str(root), "<root>")
    out = json.loads(text)
    for section in (out.get("facts") or {}, out.get("proposals") or {}):
        section.pop("seconds", None)
        section.pop("interpreter", None)
        section.pop("switch_analysis", None)
        if isinstance(section.get("sources"), dict):
            section["sources"].pop("seconds", None)
    return out


def strip_allowlist(artifact, dropped_kin):
    """The §2 allowlist out of both sides: the new counter fields, the counter notes, the D2
    "more" signals, and eligibility on item 4's dropped kin ids."""
    def _proposal(p):
        for k in _NEW_FIELDS & set(p):
            del p[k]
        if p.get("id") in dropped_kin:
            p.pop("eligible", None)
            p.pop("eligible_why", None)
        p["signals"] = [s for s in p.get("signals", []) if not _D2_MORE.match(s.get("detail", ""))]

    def _candidate(c):
        for k in (_NEW_FIELDS | _BDROP_FIELDS) & set(c):
            del c[k]
        c["notes"] = [n for n in c.get("notes", [])
                      if not _COUNTER_NOTE.match(n) and not _BDROP_NOTE.match(n)]

    for section in (artifact.get("facts") or {}, artifact.get("proposals") or {}):
        for c in section.get("candidates", []) + section.get("loop_candidates", []):
            _candidate(c)
        for key in ("scored_proposals", "pattern_proposals", "sequential_proposals",
                    "structural_proposals"):
            for p in section.get(key, []):
                _proposal(p)
    return artifact


def _bank14(root):
    root = fx.bank_tree(root, 14)
    fx.bank_policy(root)
    return root


def _bank3(root):
    root = fx.bank_tree(root, 3)
    fx.bank_policy(root)
    return root


CASES = [("table", "facts", fx.table_tree), ("caller_rmw", "facts", fx.caller_rmw_tree),
         ("caller_erase", "facts", fx.caller_erase_tree),
         ("caller_vanish", "facts", fx.caller_vanish_tree),
         ("caller_vanish_twin", "facts", fx.caller_vanish_twin_tree),
         ("sched_wide", "facts", fx.sched_wide_tree), ("ploop_wide", "facts", fx.ploop_wide_tree),
         ("costop", "facts", fx.costop_tree), ("bank14", "propose", _bank14),
         ("bank3", "propose", _bank3), ("pool15", "propose", fx.pool_tree),
         ("struct15", "propose", fx.struct_tree), ("small_race", "both", fx.small_race_tree),
         ("small_sched", "facts", fx.sched_small_tree),
         ("small_loop", "facts", fx.ploop_small_tree),
         ("small_process", "facts", fx.small_process_tree)]


def build_case(name, root):
    for case, kind, builder in CASES:
        if case == name:
            tree = builder(root / name)
            out = {}
            if kind in ("facts", "both"):
                out["facts"] = facts_artifact(fx.facts_of(tree))
            if kind in ("propose", "both"):
                out["proposals"] = propose_artifact(fx.propose_of(tree))
            return out, tree
    raise KeyError(name)


@pytest.mark.parametrize("name", [c[0] for c in CASES])
def test_neutrality_against_base_goldens(tmp_path, name):
    artifact, tree = build_case(name, tmp_path)
    current = scrub(artifact, tree)
    dropped = set()
    for p in current.get("proposals", {}).get("scored_proposals", []):
        dropped.update(p.get("kin_dropped_ids", []))
    current = strip_allowlist(current, dropped)
    golden = strip_allowlist(json.loads((GOLDENS / f"{name}.json").read_text()), dropped)
    if current != golden:
        import difflib
        want = json.dumps(golden, indent=1, sort_keys=True).splitlines()
        got = json.dumps(current, indent=1, sort_keys=True).splitlines()
        diff = "\n".join(list(difflib.unified_diff(want, got, "base", "current"))[:60])
        pytest.fail(f"{name}: records moved outside the §2 allowlist:\n{diff}")
