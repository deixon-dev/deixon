"""Rule-12 replay rows for the temporal track (TLA+ detection, confirmation and determinism).

The structural track has its ``MUTANTS``/``REVERSIONS`` tables (tests/test_patterns.py); the temporal
track had none: its catalogue examples, TLA+ lints, skeleton generator, confirmation oracle, the
three anti-vacuity refusals and the verdict-deciding boundary classes (one vs two worker contexts, lock
before vs after the write, GIL vs free-threaded, unknown runtime) were only tested by assertions a
weaker implementation would still pass.

Every row here is a mutation of the shipped source (the anchor is asserted to match the source
exactly once), the test that must redden with it, and a fresh-copy replay: the engine tree is mirrored
with symlinks and only the patched file is a real copy, then the named test runs in a subprocess that
imports the engine from that copy and never from the worktree. An unpatched control runs every named
test first. Each row was chosen to remove one behaviour a temporal test exists to pin:

- oracle: the ambiguous ``@at`` cite is refused, the catalogue's falsification record proves each
  property can fail, and the confirmation oracle reads a trace write against the code;
- anti-vacuity: an unattributable step is refused, a single-thread-only pause is refuted, an
  abstraction mismatch stays a mismatch, and a one-state Good model is not clean-but-vacuous;
- boundaries: two execution contexts confirm, a lock held across the pause refutes, the
  free-threaded runtime says it can switch, and an unknown runtime exposes both verdicts;
- fault classes: every TLA+ catalogue entry's Bad model violates its named property, every TLA+
  lint rejects its corpus exemplar, and the skeleton defect classes S1-S8 and S10 keep their
  refutations (S9's shipped surface was the shell CLI's ``BrokenPipeError`` handler, deleted in the
  MCP-only migration; the surviving "reader stops early" behaviour is the stdio server's EOF exit,
  covered by tests/test_mcp_stdio_exit.py with its own break-verification, and not drivable here: its
  named test spawns ``python -m deixon_engine.mcp`` against the worktree ``src``, not the mutant);
- generator/abstraction faults: the early-write order pass, its mismatch twin, a wrong init, a
  lock-holder mismatch, and the generator faults dropped-guard and state-variable-freed-early keep
  their verdicts.
"""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()
SRC = ROOT / "src" / "deixon_engine"

#: name -> (path relative to src/deixon_engine, exact old anchor, replacement, test nodeid)
MUTATIONS = {
    # ------------------------------------------------------------------ oracle (C1a.2)
    "oracle-at-cite-ambiguity-not-refused": (
        "trace/points.py",
        r'''    if len(hits) > 1:
        raise PointError(f"{fragment!r} is ambiguous in {where}: lines {', '.join(map(str, hits))} match; "
                         "add 'within <function>' or 'occurrence <n>'")
''',
        r'''    if False:
        raise PointError(f"{fragment!r} is ambiguous in {where}: lines {', '.join(map(str, hits))} match; "
                         "add 'within <function>' or 'occurrence <n>'")
''',
        "tests/test_confirm.py::test_resolve_point_finds_one_line_and_refuses_the_rest",
    ),
    "oracle-catalogue-falsification-recorded": (
        "gates.py",
        r'''    falsified, unrefuted = {}, ()
    if falsify and outcome == "clean":
        from .falsify import falsify_tla
        results = falsify_tla(mod, conf, timeout=min(timeout, 30), library=library)
        falsified = {r.obligation: r.by for r in results if r.refuted}
''',
        r'''    falsified, unrefuted = {}, ()
    if falsify and outcome == "clean":
        from .falsify import falsify_tla
        results = falsify_tla(mod, conf, timeout=min(timeout, 30), library=library)
        falsified = {}
''',
        "tests/test_catalogue_examples_tla.py::test_good_is_clean_and_every_instantiated_property_can_fail[mutual-exclusion]",
    ),
    "oracle-confirm-never-written-mismatch": (
        "confirm.py",
        r'''            effects.append(Check("effects", "mismatch", f"abstraction mismatch: step {st.k} ({st.thread} {st.step}) "
                                 f"writes {v}, but the code from {region} never writes "
                                 f"{', '.join(target or [n for _, n in m.locals] or [a for _, a in m.attrs])} "
                                 f"({how})", {"step": st.k, "variable": v}))
''',
        r'''            effects.append(Check("effects", "pass", f"abstraction mismatch: step {st.k} ({st.thread} {st.step}) "
                                 f"writes {v}, but the code from {region} never writes "
                                 f"{', '.join(target or [n for _, n in m.locals] or [a for _, a in m.attrs])} "
                                 f"({how})", {"step": st.k, "variable": v}))
''',
        "tests/test_confirm.py::test_a_step_that_writes_what_its_code_never_writes_is_an_abstraction_mismatch",
    ),

    # ------------------------------------------------------------------ anti-vacuity (C1a.4)
    "anti-vacuity-unattributable-step-refused": (
        "confirm.py",
        r'''            if len(moved) != 1:
                raise ConfirmRefused(f"step {state.index} ({state.action}) changed the pc of {moved or 'no'} "
                                     f"thread(s); it cannot be attributed to one thread of {pc_var!r}")
            thread = moved[0]
''',
        r'''            if len(moved) != 1:
                continue
            thread = moved[0]
''',
        "tests/test_confirm.py::test_a_step_that_moves_no_single_thread_is_refused",
    ),
    "anti-vacuity-single-thread-pause-refuted": (
        "confirm.py",
        r'''        return Check("contexts", "refuted", f"both run only on {c}, a single thread ({why}): one thread cannot "
                     "interrupt itself", {"context": c, "single": True})
''',
        r'''        return Check("contexts", "pass", f"both run only on {c}, a single thread ({why}): one thread cannot "
                     "interrupt itself", {"context": c, "single": True})
''',
        "tests/test_confirm.py::test_steps_that_run_only_on_one_worker_thread_are_refuted",
    ),
    "anti-vacuity-single-state-good-model": (
        "gates.py",
        r'''    verdict = Verdict(tool="tlc", outcome=outcome, subject=mod.name, bounds=dict(conf.constants),
                      profile=profile, neighbours=dict(neighbours), violated=run.violated,
                      detail=run.message, distinct_states=run.distinct_states,
                      artefacts=(artefact,) if artefact else (), falsified=falsified, unrefuted=unrefuted)
''',
        r'''    verdict = Verdict(tool="tlc", outcome=outcome, subject=mod.name, bounds=dict(conf.constants),
                      profile=profile, neighbours=dict(neighbours), violated=run.violated,
                      detail=run.message, distinct_states=1,
                      artefacts=(artefact,) if artefact else (), falsified=falsified, unrefuted=unrefuted)
''',
        "tests/test_catalogue_examples_tla.py::test_good_is_clean_and_every_instantiated_property_can_fail[mutual-exclusion]",
    ),

    # ------------------------------------------------------------------ verdict boundaries (C1a.1)
    "boundary-two-worker-contexts-confirm": (
        "confirm.py",
        r'''            return Check("contexts", "pass", f"different execution contexts can run at once: {x} and {y}",
                         {"a": x, "b": y})
''',
        r'''            return Check("contexts", "uncertain", f"different execution contexts can run at once: {x} and {y}",
                         {"a": x, "b": y})
''',
        "tests/test_confirm.py::test_an_unlocked_lost_update_across_two_contexts_with_a_call_between_is_confirmed",
    ),
    "boundary-lock-before-vs-after-write": (
        "confirm.py",
        r'''                    checks.append(Check("locks", "refuted", f"thread {x.thread} would block on {', '.join(both)} at "
                                        f"{locs[x.step].file}:{locs[x.step].line} ({x.step}): thread {st.thread} holds "
                                        f"it from {p[0]}:{p[1]} until "
                                        f"{f'{q[0]}:{q[1]}' if q else 'it runs again'} (assuming both use one object, "
                                        "as the model's shared state implies)", {"locks": both, "with": x.thread}))
''',
        r'''                    checks.append(Check("locks", "pass", f"thread {x.thread} would block on {', '.join(both)} at "
                                        f"{locs[x.step].file}:{locs[x.step].line} ({x.step}): thread {st.thread} holds "
                                        f"it from {p[0]}:{p[1]} until "
                                        f"{f'{q[0]}:{q[1]}' if q else 'it runs again'} (assuming both use one object, "
                                        "as the model's shared state implies)", {"locks": both, "with": x.thread}))
''',
        "tests/test_confirm.py::test_two_threads_under_one_lock_are_refuted",
    ),
    "boundary-gil-vs-free-threaded": (
        "confirm.py",
        r'''    if runtime == "cpython-free-threaded":
        return Check("switch", "pass", "free-threaded CPython can switch threads at any point",
                     {"model": model, "switch": found, "gil": why})
''',
        r'''    if False:
        return Check("switch", "pass", "free-threaded CPython can switch threads at any point",
                     {"model": model, "switch": found, "gil": why})
''',
        "tests/test_confirm.py::test_a_window_with_no_switch_point_is_refuted_under_the_gil_and_confirmed_free_threaded",
    ),
    "boundary-unknown-runtime-both-verdicts": (
        "confirm.py",
        r'''        per = {rt: verdict_for(rt) for rt in ("cpython-gil", "cpython-free-threaded")}
''',
        r'''        per = {rt: verdict_for(rt) for rt in ("cpython-gil",)}
''',
        "tests/test_confirm.py::test_an_unknown_runtime_gives_both_verdicts_and_depends_on_the_runtime_question",
    ),

    # ------------------------------------------------------------------ generator/abstraction fault classes (C1a.3)
    "fault-confirm-early-write-order-pass": (
        "confirm.py",
        r'''                    if not touch:
                        effects.append(Check("effects", "pass", f"step {st.k} ({st.thread} {st.step}) writes {v}: "
''',
        r'''                    if False:
                        effects.append(Check("effects", "pass", f"step {st.k} ({st.thread} {st.step}) writes {v}: "
''',
        "tests/test_confirm_fixes.py::test_a_write_just_before_the_steps_anchor_is_the_models_order_when_nobody_touches_it_between",
    ),
    "fault-confirm-early-write-order-mismatch": (
        "confirm.py",
        r'''                    effects.append(Check("effects", "mismatch", f"abstraction mismatch: step {st.k} ({st.thread} "
                                         f"{st.step}) writes {v}, but the code writes {', '.join(early)} earlier, "
''',
        r'''                    effects.append(Check("effects", "pass", f"abstraction mismatch: step {st.k} ({st.thread} "
                                         f"{st.step}) writes {v}, but the code writes {', '.join(early)} earlier, "
''',
        "tests/test_confirm_fixes.py::test_a_write_just_before_the_anchor_is_a_mismatch_when_another_thread_touches_it_between",
    ),
    "fault-confirm-wrong-init-mismatch": (
        "confirm.py",
        r'''        elif got_empty is not None and want is not None:
''',
        r'''        elif False:
''',
        "tests/test_confirm_init.py::test_wrong_starts_are_mismatches_citing_the_store",
    ),
    "fault-confirm-lock-holder-mismatch": (
        "confirm.py",
        r'''            if m.locks:
                effects.append(Check("effects", "mismatch", f"abstraction mismatch: step {st.k} ({st.thread} "
                                     f"{st.step}) writes {v}, which stands for who holds the lock "
''',
        r'''            if m.locks:
                effects.append(Check("effects", "pass", f"abstraction mismatch: step {st.k} ({st.thread} "
                                     f"{st.step}) writes {v}, which stands for who holds the lock "
''',
        "tests/test_confirm_fixes_e185.py::test_a_lock_holder_step_whose_code_does_not_touch_the_lock_is_a_mismatch",
    ),

    # generator faults (the skeleton generator's own translation, C1a.3)
    "fault-generator-dropped-guard": (
        "skeleton/tla.py",
        r'''f"/\\ {var}[e] = \"{before}\"\n/\\ {var}' = [{var} EXCEPT ![e] = \"{after}\"]"''',
        r'''f"/\\ {var}' = [{var} EXCEPT ![e] = \"{after}\"]"''',
        "tests/test_code_index_and_census.py::test_skeleton_content_parses_and_cannot_reach_a_verdict",
    ),
    "fault-generator-state-variable-freed-early": (
        "skeleton/tla.py",
        r'''if k == kw and n not in have and (n in used or any(parse_tags(x).origin == "agent" for x in c))''',
        r'''if k == kw and n not in have and any(parse_tags(x).origin == "agent" for x in c)''',
        "tests/test_skeleton_a6be.py::test_s6_a_generated_variable_the_agent_built_on_survives_a_narrower_regeneration",
    ),

    # ------------------------------------------------------------------ TLA+ lints (C1a.3, 8 classes)
    "fault-lint-TLA-CONSTRAINT": (
        "lints/tla.py",
        r'''def lint_constraints(mod: TlaModule, cfg: TlcConfig) -> list[Finding]:
    found = []
''',
        r'''def lint_constraints(mod: TlaModule, cfg: TlcConfig) -> list[Finding]:
    return []
    found = []
''',
        "tests/test_lints_tla.py::test_corpus_exemplar_is_rejected[TLA-CONSTRAINT]",
    ),
    "fault-lint-TLA-DEADLOCK-OFF": (
        "lints/tla.py",
        r'''    if cfg.check_deadlock is not False:
        return []
''',
        r'''    if True:
        return []
''',
        "tests/test_lints_tla.py::test_corpus_exemplar_is_rejected[TLA-DEADLOCK-OFF]",
    ),
    "fault-lint-TLA-UNGUARDED-STUTTER": (
        "lints/tla.py",
        r'''        if _is_unguarded_stutter(body):
''',
        r'''        if False:
''',
        "tests/test_lints_tla.py::test_corpus_exemplar_is_rejected[TLA-UNGUARDED-STUTTER]",
    ),
    "fault-lint-TLA-ORPHAN": (
        "lints/tla.py",
        r'''        if not _referenced_anywhere(mod, name):
''',
        r'''        if False:
''',
        "tests/test_lints_tla.py::test_corpus_exemplar_is_rejected[TLA-ORPHAN]",
    ),
    "fault-lint-TLA-FROZEN": (
        "lints/tla.py",
        r'''        if refs and len(frozen) == len(refs):
''',
        r'''        if False:
''',
        "tests/test_lints_tla.py::test_corpus_exemplar_is_rejected[TLA-FROZEN]",
    ),
    "fault-lint-TLA-NO-TYPE-INVARIANT": (
        "lints/tla.py",
        r'''    if mod.variables and not type_invs:
''',
        r'''    if False:
''',
        "tests/test_lints_tla.py::test_corpus_exemplar_is_rejected[TLA-NO-TYPE-INVARIANT]",
    ),
    "fault-lint-TLA-UNBOUNDED": (
        "lints/tla.py",
        r'''                if not lenbound:
''',
        r'''                if False:
''',
        "tests/test_lints_tla.py::test_corpus_exemplar_is_rejected[TLA-UNBOUNDED]",
    ),
    "fault-lint-TLA-INIT-ONLY": (
        "lints/tla.py",
        r'''        if re.search(r"=>\s*(<>|\[\])", body) and "~>" not in body:
''',
        r'''        if False:
''',
        "tests/test_lints_tla.py::test_corpus_exemplar_is_rejected[TLA-INIT-ONLY]",
    ),

    # ------------------------------------------------------------------ skeleton S1-S8, S10 (C1a.3)
    "fault-skeleton-s1-racing-state": (
        "skeleton/tla.py",
        r'''            if len(touched) >= 2:
''',
        r'''            if len(touched) >= 1:
''',
        "tests/test_skeleton_a6be.py::test_s1_a_slice_skeleton_declares_racing_state_and_names_the_rest",
    ),
    "fault-skeleton-s2-proposal-state": (
        "skeleton/tla.py",
        r'''    for s in state or []:
''',
        r'''    for s in []:
''',
        "tests/test_skeleton_a6be.py::test_s2_the_proposals_state_is_declared_even_with_one_writer",
    ),
    "fault-skeleton-s3-lock-attribute": (
        "skeleton/tla.py",
        r'''            for acq in fns[k].get("acquires", []):
                locks.setdefault(canon(acq["lock"]), set()).add(f)
''',
        r'''            for acq in []:
                locks.setdefault(canon(acq["lock"]), set()).add(f)
''',
        "tests/test_skeleton_a6be.py::test_s3_the_lock_variable_is_the_attribute_the_listed_functions_acquire",
    ),
    "fault-skeleton-s4-unread-constant": (
        "skeleton/tla.py",
        r'''        if bounds_read is not None and s.target not in bounds_read:
''',
        r'''        if False:
''',
        "tests/test_skeleton_a6be.py::test_s4_only_constants_a_listed_function_reads_are_bounds",
    ),
    "fault-skeleton-s5-bundle-mode": (
        "skeleton/tla.py",
        r'''        lines.append("\\* Per-slice skeleton: candidate actions for the chosen functions only, and the state they race on.")
''',
        r'''        lines.append("\\* Bundle skeleton: candidate actions for the chosen functions only, and the state they race on.")
''',
        "tests/test_skeleton_a6be.py::test_s5_bundle_mode_says_per_slice_is_the_default",
    ),
    "fault-skeleton-s6-merge-overwrite": (
        "skeleton/tla.py",
        r'''    for n in sorted((set(gen.constants) | set(gen.variables)) & (agent_defs | agent_decls)):
''',
        r'''    for n in []:
''',
        "tests/test_skeleton_a6be.py::test_s6_merge_keeps_the_agents_spec_and_adds_no_variable_it_did_not_declare",
    ),
    "fault-skeleton-s7-standard-operator-name": (
        "skeleton/tla.py",
        r'''    while name in taken or name in TLA_KEYWORDS or name in STANDARD_OPERATORS:
''',
        r'''    while name in taken or name in TLA_KEYWORDS:
''',
        "tests/test_skeleton_a6be.py::test_s7_no_action_takes_a_standard_operator_name_and_integers_is_extended",
    ),
    "fault-skeleton-s8-line-suffix": (
        "skeleton/tla.py",
        r'''    return re.sub(r"#\d+$", "", name.strip())
''',
        r'''    return name.strip()
''',
        "tests/test_skeleton_a6be.py::test_s8_a_proposer_site_suffix_is_accepted_and_stripped",
    ),
    "fault-skeleton-s10-inline-helper": (
        "skeleton/tla.py",
        r'''            inlined = {h: sorted(hosts(h)) for h in helpers if hosts(h)}
''',
        r'''            inlined = {}
''',
        "tests/test_skeleton_a6be.py::test_s10_a_helper_only_listed_functions_call_is_inlined_into_their_actions",
    ),

    # ------------------------------------------------------------------ TLA+ catalogue (C1a.3, 14 classes)
    "fault-catalogue-mutual-exclusion": (
        "catalogue/examples/mutual-exclusion/Bad.tla",
        r'''MutualExclusion == \A a, b \in Procs : a # b => ~(InCritical(a) /\ InCritical(b))
''',
        r'''MutualExclusion == (\A a, b \in Procs : a # b => ~(InCritical(a) /\ InCritical(b))) \/ TRUE
''',
        "tests/test_catalogue_examples_tla.py::test_bad_violates_the_property[mutual-exclusion]",
    ),
    "fault-catalogue-data-consistency": (
        "catalogue/examples/data-consistency/Bad.tla",
        r'''NoLostUpdate == AllDone => shared = ExpectedFromEveryUpdate
''',
        r'''NoLostUpdate == (AllDone => shared = ExpectedFromEveryUpdate) \/ TRUE
''',
        "tests/test_catalogue_examples_tla.py::test_bad_violates_the_property[data-consistency]",
    ),
    "fault-catalogue-ordering-causality": (
        "catalogue/examples/ordering-causality/Bad.tla",
        r'''CausalOrder == \A e1, e2 \in Events : CausedBy(e2, e1) /\ Applied(e2) => Applied(e1)
''',
        r'''CausalOrder == (\A e1, e2 \in Events : CausedBy(e2, e1) /\ Applied(e2) => Applied(e1)) \/ TRUE
''',
        "tests/test_catalogue_examples_tla.py::test_bad_violates_the_property[ordering-causality]",
    ),
    "fault-catalogue-termination": (
        "catalogue/examples/termination/Bad.tla",
        r'''Termination == <>(\A t \in Workers : Finished(t))
''',
        r'''Termination == <>(\A t \in Workers : Finished(t) \/ TRUE)
''',
        "tests/test_catalogue_examples_tla.py::test_bad_violates_the_property[termination]",
    ),
    "fault-catalogue-progress": (
        "catalogue/examples/progress/Bad.tla",
        r'''Progress == \A x \in Waiters : Waiting(x) ~> Served(x)
''',
        r'''Progress == \A x \in Waiters : Waiting(x) ~> (Served(x) \/ TRUE)
''',
        "tests/test_catalogue_examples_tla.py::test_bad_violates_the_property[progress]",
    ),
    "fault-catalogue-responsiveness": (
        "catalogue/examples/responsiveness/Bad.tla",
        r'''Bounded == \A r \in Requests : Requested(r) => StepsSince(r) <= Bound
''',
        r'''Bounded == \A r \in Requests : Requested(r) => (StepsSince(r) <= Bound) \/ TRUE
''',
        "tests/test_catalogue_examples_tla.py::test_bad_violates_the_property[responsiveness]",
    ),
    "fault-catalogue-consensus": (
        "catalogue/examples/consensus/Bad.tla",
        r'''Agreement == \A a, b \in Nodes : Decided(a) /\ Decided(b) => Value(a) = Value(b)
''',
        r'''Agreement == (\A a, b \in Nodes : Decided(a) /\ Decided(b) => Value(a) = Value(b)) \/ TRUE
''',
        "tests/test_catalogue_examples_tla.py::test_bad_violates_the_property[consensus]",
    ),
    "fault-catalogue-replication": (
        "catalogue/examples/replication/Bad.tla",
        r'''Converges == <>[](\A r1, r2 \in Replicas : State[r1] = State[r2])
''',
        r'''Converges == <>[](\A r1, r2 \in Replicas : (State[r1] = State[r2]) \/ TRUE)
''',
        "tests/test_catalogue_examples_tla.py::test_bad_violates_the_property[replication]",
    ),
    "fault-catalogue-atomicity": (
        "catalogue/examples/atomicity/Bad.tla",
        r'''NoTornState == \A t \in Transfers : MidOperation(t) => ~ObservedByOthers(PartialState(t))
''',
        r'''NoTornState == (\A t \in Transfers : MidOperation(t) => ~ObservedByOthers(PartialState(t))) \/ TRUE
''',
        "tests/test_catalogue_examples_tla.py::test_bad_violates_the_property[atomicity]",
    ),
    "fault-catalogue-interleaving": (
        "catalogue/examples/interleaving/Bad.tla",
        r'''StockNonNegative == stock >= 0
''',
        r'''StockNonNegative == (stock >= 0) \/ TRUE
''',
        "tests/test_catalogue_examples_tla.py::test_bad_violates_the_property[interleaving]",
    ),
    "fault-catalogue-async-ordering": (
        "catalogue/examples/async-ordering/Bad.tla",
        r'''CallbackInOrder == \A c1, c2 \in Callbacks : RegisteredBefore(c1, c2) /\ Ran(c2) => Ran(c1)
''',
        r'''CallbackInOrder == (\A c1, c2 \in Callbacks : RegisteredBefore(c1, c2) /\ Ran(c2) => Ran(c1)) \/ TRUE
''',
        "tests/test_catalogue_examples_tla.py::test_bad_violates_the_property[async-ordering]",
    ),
    "fault-catalogue-deadlock": (
        "catalogue/examples/deadlock/Bad.tla",
        r'''                 /\ \A k \in Locks \ Held(t) : IF t = 1 THEN l <= k ELSE l >= k
''',
        r'''                 /\ \A k \in Locks \ Held(t) : l <= k
''',
        "tests/test_catalogue_examples_tla.py::test_bad_violates_the_property[deadlock]",
    ),
    "fault-catalogue-livelock": (
        "catalogue/examples/livelock/Bad.tla",
        r'''NoLivelock == []<>(SomeoneCompletes)
''',
        r'''NoLivelock == []<>(SomeoneCompletes \/ TRUE)
''',
        "tests/test_catalogue_examples_tla.py::test_bad_violates_the_property[livelock]",
    ),
    "fault-catalogue-sequential-invariant": (
        "catalogue/examples/sequential-invariant/Bad.tla",
        r'''ShippedOnlyIfPaid == status = "shipped" => paid /\ items > 0
''',
        r'''ShippedOnlyIfPaid == (status = "shipped" => paid /\ items > 0) \/ TRUE
''',
        "tests/test_catalogue_examples_tla.py::test_bad_violates_the_property[sequential-invariant]",
    ),
}

#: the catalogue ids and lint codes the table must cover (C1a.3): one replay row each.
CATALOGUE_IDS = {
    "mutual-exclusion", "data-consistency", "ordering-causality", "termination", "progress",
    "responsiveness", "consensus", "replication", "atomicity", "interleaving", "async-ordering",
    "deadlock", "livelock", "sequential-invariant",
}
LINT_CODES = {
    "TLA-CONSTRAINT", "TLA-DEADLOCK-OFF", "TLA-UNGUARDED-STUTTER", "TLA-ORPHAN", "TLA-FROZEN",
    "TLA-UNBOUNDED", "TLA-NO-TYPE-INVARIANT", "TLA-INIT-ONLY",
}


def _split_nodeid(test_id: str) -> tuple[Path, str]:
    path, _, name = test_id.partition("::")
    return ROOT / path, name.split("[", 1)[0]


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert any(name.startswith("oracle-") for name in MUTATIONS)
    assert any(name.startswith("anti-vacuity-") for name in MUTATIONS)
    assert any(name.startswith("boundary-") for name in MUTATIONS)
    assert {m for n in MUTATIONS if n.startswith("fault-catalogue-") for m in [n.removeprefix("fault-catalogue-")]} == CATALOGUE_IDS
    assert {c for n in MUTATIONS if n.startswith("fault-lint-") for c in [n.removeprefix("fault-lint-")]} == LINT_CODES
    for name, (rel, old, new, test_id) in MUTATIONS.items():
        text = (SRC / rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        path, func = _split_nodeid(test_id)
        assert path.is_file(), (name, test_id)
        tree = ast.parse(path.read_text())
        assert any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == func
                   for n in ast.walk(tree)), (name, test_id)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file(s), which are real patched copies."""
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times: {old!r}"
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir(parents=True, exist_ok=True)
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    """A whole engine under ``dest``, symlinked to the worktree's with only ``patches`` differing.

    The catalogue package's ``__init__.py`` is a real copy when a catalogue example is patched: the
    catalogue test resolves ``Path(catalogue.__file__).resolve()`` and a symlinked module would resolve
    back into the worktree, hiding the patched example."""
    dest.mkdir(parents=True, exist_ok=True)
    _link(SRC, dest / "deixon_engine", "", patches)
    if any(rel.startswith("catalogue/") for rel in patches):
        target = dest / "deixon_engine" / "catalogue" / "__init__.py"
        target.unlink()
        target.write_text((SRC / "catalogue" / "__init__.py").read_text())
    return dest


def _pytest(test_ids: list[str], mutant: Path) -> subprocess.CompletedProcess:
    """Named tests, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = os.pathsep.join([str(mutant), str(ROOT / "shims" / "python")])
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", *test_ids, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """Every row fails the test it names; an unpatched copy passes every named test."""
    survived = []
    for name, (rel, old, new, test_id) in MUTATIONS.items():
        result = _pytest([test_id], _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_id}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_id} did not fail ({_summary(out) or result.returncode})")
    control = _pytest(sorted({row[3] for row in MUTATIONS.values()}), _mutant(tmp_path / "control", {}))
    print(f"\n[mutation] control -> {len({row[3] for row in MUTATIONS.values()})} named tests: "
          f"{_summary(control.stdout)}")
    assert control.returncode == 0, (f"the harness fails the control without any mutation: "
                                     f"{_summary(control.stdout)}\n{control.stdout[-3000:]}")
    assert survived == [], survived
